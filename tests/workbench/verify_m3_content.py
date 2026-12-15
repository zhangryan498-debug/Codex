"""Exercise both content lines, durable custody and OPTION_A offline."""

import ast
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

import verify_m3_cn_listing as cn_fixture
import verify_m3_cn_research as cn_research
import verify_m3_key as option
import verify_m3_ph as ph_fixture
from verify_m2_context import block_egress
from workflow_m3_identity import raw_sha256, semantic_sha256
from workflow_m3_sources import open_sources
import workflow_m3_cn_listing as cn_listing
import workflow_m3_ph as ph_listing


MODULE = "workflow_m3_content"
SOURCE = option.PRODUCTION / (MODULE + ".py")
EXPECTED = {"validate_content", "commit_content", "read_content", "reconcile_content",
            "<module>", "complete", "preflight", "cn_anchor", "ph_anchor"}
FLAGS = cn_fixture.FLAGS.keys() - {"listing_publish_allowed", "full_cn_five_action_ui_accepted"}
ACTIVE = False
CALLS = set()
HITS = []
ROOT = None
OWNED = set()
subject = None


def static_scan():
    git = str(option.SYS_GIT) if option.SYS_GIT.is_file() else shutil.which("git")
    assert git
    files = subprocess.check_output([git, "ls-files", "-z", "--", "tools/dt-client-poster-mvp"],
                                    cwd=option.ROOT).decode("utf-8").split("\0")
    python = [option.ROOT / name for name in files if name.endswith(".py")]
    assert SOURCE in python
    banned = option.BLOCKED_NAMES | {"__loader__", "sys", "insert", "run_path", "run_module", "monotonic_ns"}
    for path in python:
        tree = ast.parse(path.read_bytes())
        for node in ast.walk(tree):
            for module, member in option.imports(node):
                name = module.split(".")[0]
                assert name not in {"tests", "scripts"} and (module or member not in {"tests", "scripts"})
                if path == SOURCE:
                    assert (name not in option.BLOCKED_MODULES
                            and (name not in option.EXCLUDED - {'workflow_m3_ph'} or member in option.PURE.get(name, ()))), node.lineno
            if path == SOURCE and isinstance(node, (ast.Name, ast.Attribute)):
                assert getattr(node, "id", getattr(node, "attr", None)) not in banned, node.lineno
            if path == SOURCE and isinstance(node, ast.Constant) and isinstance(node.value, str):
                assert not {"tests", "scripts", "fixtures"}.intersection(node.value.replace("\\", "/").split("/"))
    print(f"OPTION_A static_files={len(python)} static_hits=0")


def attributed(frame):
    while frame:
        if frame.f_globals.get("__name__") == MODULE:
            return True
        frame = frame.f_back
    return False


def deny(reason):
    HITS.append(reason)
    raise AssertionError(reason)


def profile(frame, event, _arg):
    if event != "call":
        return
    name, call = frame.f_globals.get("__name__"), frame.f_code.co_name
    if name == MODULE:
        CALLS.add(call)
    if name in option.EXCLUDED - {"workflow_m3_ph"} and call not in option.PURE.get(name, ()):
        if attributed(frame.f_back):
            deny(f"forbidden delegated call {name}.{call}")


def audit(event, args):
    if not ACTIVE or not (event in {"open", "exec", "os.listdir", "os.scandir", "os.system",
                                    "os.exec", "os.spawn", "os.startfile", "ctypes.dlopen"}
                          or event.startswith(("subprocess.", "socket."))):
        return
    if not attributed(sys._getframe(1)):
        return
    if event == "open":
        if type(args[0]) is int:
            return
        path = Path(os.fsdecode(args[0])).absolute()
        if path != SOURCE and not any(path.is_relative_to(root) for root in OWNED):
            deny("forbidden indirect open")
    if event in ("os.listdir", "os.scandir") and not any(
        Path(args[0]).absolute().is_relative_to(root) for root in OWNED
    ):
        deny("forbidden indirect directory access")
    if event == "exec" and Path(args[0].co_filename) != SOURCE:
        deny("forbidden delegated execution")
    if event.startswith(("subprocess.", "socket.")) or event in (
        "os.system", "os.exec", "os.spawn", "os.startfile", "ctypes.dlopen",
    ):
        deny("forbidden external action")


@contextmanager
def traced():
    global ACTIVE
    previous = sys.getprofile()
    sys.setprofile(profile)
    ACTIVE = True
    try:
        yield
    finally:
        ACTIVE = False
        sys.setprofile(previous)


class JournalCheckpoint(cn_fixture.EffectCheckpoint):
    def __init__(self, root):
        super().__init__(root)
        self.path = root / "content-journal-checkpoint"

    def load(self):
        value = super().load()
        return tuple(value[str(index)] for index in range(3)) if value else (None, None, None)

    def save(self, state):
        super().save({str(index): value for index, value in enumerate(state)})


class Case:
    def __init__(self, test, site, *, accepted=True):
        self.site, self.seq, self.refs = site, 0, {}
        if site == "CN":
            fixture = cn_fixture.ListingCase()
            test.addCleanup(fixture.doCleanups)
            fixture.setUp()
            assert len(str(fixture.case.root)) <= 25
            OWNED.add(fixture.case.root)
            print(f"DISPOSABLE_ROOT {fixture.case.root}", flush=True)
            fixture.intake()
            fixture.parent()
            if accepted:
                preview = cn_listing.preview_cn_listing(
                    fixture.case.workbench, cn_fixture.SNAPSHOT, decision_id=fixture.decision,
                    effect_checkpoint_store=fixture.effects_checkpoint, **fixture.custody(),
                )
                cn_listing.record_cn_listing(
                    fixture.case.workbench, preview["request"], idempotency_key="listing",
                    effect_checkpoint_store=fixture.effects_checkpoint, **fixture.custody(),
                )
            self.app, self.root = fixture.case.workbench, fixture.case.root
            self.identity, self.scope, self.decision = fixture.case.identity, fixture.case.scope, fixture.decision
            self.journal = fixture.checkpoint
            self.source = fixture.case.store
            self.base = {"cn": {"context": fixture.case.context, "cutoff": cn_fixture.CUTOFF,
                                "effect_checkpoint_store": fixture.effects_checkpoint}}
            self.clock = cn_fixture.CUTOFF
            self.expiry, self.fact = cn_fixture.EXPIRY, "product_name"
            self.source_decision, self.rule = "b" * 32, "cn-r1"
            self.fixture = fixture
        else:
            fixture = ph_fixture.VerifyPH("test_accept_exact_projection_and_both_digests")
            test.addCleanup(fixture.doCleanups)
            if accepted:
                fixture.accept()
            else:
                fixture.setup_case()
            self.app, self.root = fixture.app, ROOT
            self.identity = self.scope = fixture.identity
            self.decision = self.source_decision = fixture.decision_id
            self.clock, self.expiry = fixture.case.now, ph_fixture.EXPIRES
            self.fact, self.rule = "title-1", "m3-content-r1"
            self.source = open_sources(self.root, identity=self.scope, now=self.clock)
            self.journal = cn_research.Checkpoint()
            self.base = {"ph": {"screening": fixture.screening, "case_bindings": fixture.case_bindings,
                                "request_envelope_sha256": getattr(fixture, "request_pin", None)}}
            self.fixture = fixture
        checkpoint = JournalCheckpoint(self.app.tasks_dir.parent)
        checkpoint.save(self.journal.load())
        self.journal = checkpoint
        self.effects = cn_fixture.EffectCheckpoint(self.app.tasks_dir.parent)

    def args(self, **updates):
        return self.base | dict(workspace_root=self.root, identity=self.identity, now=self.clock,
                                checkpoint_store=self.journal, effect_checkpoint_store=self.effects,
                                source_checkpoint=self.source.checkpoint) | updates

    def add(self, kind, ident, data):
        self.seq += 1
        slot = kind, ident
        revision, previous = self.refs.get(slot, (0, None))
        body = dict(identity=self.scope, flags=subject._FLAGS, event_id=f"{1000 + self.seq:032x}",
                    source_type=kind, source_id=ident, revision=revision + 1, rule_version=self.rule,
                    decision_id=self.source_decision, parent_decision_id=None,
                    previous_source_byte_sha256=previous, receipt_id=ident,
                    receipt_sha256=f"{self.seq:064x}", linked_cutoffs=[],
                    observed_at=self.clock, received_at=self.clock, cutoff=self.clock,
                    valid_until=self.expiry, data={"source_ref": ident, **data})
        raw = json.dumps(body, indent=2, ensure_ascii=False).encode()
        pins = {key: value for key, value in body.items() if key != "data"}
        pins.update(source_byte_sha256=raw_sha256(raw), source_semantic_sha256=semantic_sha256(body))
        record = self.source.put(raw, expected=pins, now=self.clock)
        digest = record["source_byte_sha256"]
        self.refs[slot] = revision + 1, digest
        return digest

    def package(self):
        return {"duration_ms": 15000, "basis": "planned_fixture", "rights": "synthetic_planning_only",
                "synthetic_material": True,
                "hooks": [{"hook_id": f"h-{i + 1}", "fact_ref": self.fact, "template": i} for i in range(3)],
                "shots": [
                    {"shot_id": "first", "from_ms": 0, "to_ms": 5000, "fact_ref": self.fact, "direction": "show"},
                    {"shot_id": "second", "from_ms": 5000, "to_ms": 15000,
                     "fact_ref": self.fact, "direction": "detail"},
                ]}

    def files(self):
        return {path.relative_to(self.root): (path.read_bytes() if path.is_file() else None)
                for path in self.root.rglob("*")}

    def call(self, action, *args, **kwargs):
        with traced():
            result = action(self.app, *args, **kwargs)
        for flag in FLAGS:
            assert result[flag] == cn_fixture.FLAGS[flag]
        return result

    def preview(self, op, choice):
        before = self.files()
        try:
            return self.call(subject.validate_content, op, choice, decision_id=self.decision, **self.args())
        finally:
            assert self.files() == before

    def commit(self, request, key, **updates):
        return self.call(subject.commit_content, request, idempotency_key=key, **self.args(**updates))

    def read(self, ident=None, **updates):
        return self.call(subject.read_content, ident, **self.args(**updates))

    def reconcile(self, ident):
        return self.call(subject.reconcile_content, ident, **self.args())

    def observe(self, ident, version, points=None, basis="same-window"):
        return self.add("content_observation", ident, {
            "version_id": version["creative"]["package_id"], "version_sha256": version["sha256"],
            "basis": basis, "sample_id": ident + "-sample", "points": points or [
                {"offset_ms": 1000, "retained": 8, "viewers": 10},
                {"offset_ms": 7000, "retained": 4, "viewers": 10},
            ],
        })

class VerifyContent(unittest.TestCase):
    def denied(self, code, callback):
        with self.assertRaises(ValueError) as caught:
            callback()
        self.assertEqual(getattr(caught.exception, "code", None), code)

    def exercise_line(self, site):
        draft = Case(self, site, accepted=False)
        first = {"package_id": "v1", "hook_id": "h-1"}
        draft.add("content_package", "v1", draft.package())
        preview = draft.preview("content_v1", first)
        self.assertTrue(preview["draft_only"])
        self.assertFalse(preview["ads_evaluation_eligible"])
        before = draft.files()
        self.denied("M3_CONTENT_ACCEPTED_LISTING_REQUIRED", lambda: draft.commit(preview["request"], "draft"))
        self.assertEqual(draft.files(), before)
        if site == "PH":
            draft.fixture.doCleanups()
            # The second fixture uses the same stable profile name.
            shutil.rmtree(draft.app.tasks_dir.parent)

        case = Case(self, site)
        case.add("content_package", "v1", case.package())
        request = case.preview("content_v1", first)["request"]
        before = case.files()
        for choice in (first | {"text": "caller"}, first | {"hook_id": "ü"}, first | {"hook_id": True}):
            with self.assertRaises(ValueError):
                case.preview("content_v1", choice)
        self.denied("M3_STALE_PREVIEW", lambda: case.commit(request | {"preview_sha256": "0" * 64}, "first"))
        self.assertEqual(case.files(), before)
        calls = []

        def clock():
            calls.append(case.clock)
            return case.clock

        with patch.object(case.app, "m1_clock", clock, create=True):
            result = case.commit(request, "first", now=None)
        self.assertEqual(calls, [case.clock])
        v1 = result["data"]["package"]
        self.assertEqual(len(v1["creative"]["hooks"]), 3)
        self.assertEqual(v1["creative"]["duration_ms"], 15000)
        self.assertEqual(v1["sha256"], semantic_sha256({key: value for key, value in v1.items() if key != "sha256"}))
        self.assertEqual(result["selected_hook_text"], v1["creative"]["hooks"]["h-1"]["text"])
        receipt1 = result["receipt_bytes"]
        before = case.files()
        self.assertEqual(case.read(result["attempt_id"])["receipt_bytes"], receipt1)
        replay = case.commit(request, "first")
        self.assertFalse(replay["created"])
        self.assertEqual(replay["receipt_bytes"], receipt1)
        self.denied("M3_STALE_PREVIEW", lambda: case.commit(request, "fresh"))
        self.assertEqual(case.files(), before)

        evidence = case.observe("obs-1", v1)
        obs1 = {"version_id": "v1", "observation_id": "obs-1"}
        case.commit(case.preview("observe", obs1)["request"], "observe-1")
        factor = {
            "version_id": "v1", "version_sha256": v1["sha256"], "shot_id": "first",
            "from_ms": 500, "to_ms": 1500, "observation_id": "obs-1", "evidence_sha256": evidence,
            "category": "hook", "signal": "retention_sample", "limitation": "synthetic_noncausal",
        }
        factor_sha = case.add("content_factor", "factor", factor)
        change = {
            "version_id": "v1", "version_sha256": v1["sha256"], "factor_id": "factor",
            "factor_sha256": factor_sha, "shot_id": "first", "field_path": "selected_hook_id",
            "before": "h-1", "after": "h-2", "rationale": "compare_planned_hook_variants",
        }
        case.add("content_change", "change", change)
        mutated = case.package()
        mutated["shots"][1]["from_ms"] = 5500
        case.add("content_package", "gap", mutated)
        mutated["shots"][1]["from_ms"] = 4500
        case.add("content_package", "overlap", mutated)
        mutated["shots"][1].update(from_ms=5000, direction="close")
        case.add("content_package", "second-edit", mutated)
        mutated = case.package()
        mutated["hooks"][0]["fact_ref"] = "foreign-title"
        case.add("content_package", "foreign", mutated)
        case.add("content_package", "v2", case.package())
        v2_choice = {"package_id": "v2", "hook_id": "h-2", "factor_id": "factor", "change_id": "change"}
        for package_id, code in (("gap", "M3_INVALID_EVIDENCE"), ("overlap", "M3_INVALID_EVIDENCE"),
                                 ("second-edit", "M3_CONTENT_EDIT_COUNT"),
                                 ("foreign", "M3_CONTENT_SELLER_FACT_REQUIRED")):
            self.denied(code, lambda: case.preview("content_v2", v2_choice | {"package_id": package_id}))
        self.denied("M3_CONTENT_EDIT_COUNT", lambda: case.preview("content_v2", v2_choice | {"hook_id": "h-1"}))
        request = case.preview("content_v2", v2_choice)["request"]
        save = case.effects.save

        def crash_after_effect(pins):
            save(pins)
            raise InterruptedError("response interrupted before journal result")

        with patch.object(case.effects, "save", crash_after_effect):
            self.denied("M3_CORRUPT_HISTORY", lambda: case.commit(request, "edit"))
        # Reconstruct local custody from the same bytes, as on restart.
        case.effects = cn_fixture.EffectCheckpoint(case.app.tasks_dir.parent)
        case.journal = JournalCheckpoint(case.app.tasks_dir.parent)
        pending = next(key for key in case.effects.load() if case.read(key)["status"] == "UNCERTAIN")
        self.denied("M3_IDEMPOTENCY_CONFLICT", lambda: case.commit(request | {
            "choice": v2_choice | {"hook_id": "h-3"},
        }, "edit"))
        self.denied("M3_IDEMPOTENCY_CONFLICT", lambda: case.commit(request, "listing" if site == "CN" else "first"))
        self.denied("M3_UNCERTAIN_RECONCILIATION_REQUIRED", lambda: case.commit(request, "other"))
        recovered = case.reconcile(pending)
        self.assertEqual(recovered["status"], "SETTLED")
        self.assertFalse(case.reconcile(pending)["created"])
        self.assertEqual(case.commit(request, "edit")["receipt_bytes"], recovered["receipt_bytes"])
        v2 = recovered["data"]["package"]
        self.assertEqual(v2["citation"]["change"], change)
        self.assertEqual(v2["creative"]["seller_facts"], v1["creative"]["seller_facts"])
        case.observe("obs-2", v2)
        second = {"version_id": "v2", "observation_id": "obs-2"}
        observed = case.commit(case.preview("observe", second)["request"], "observe-2")
        self.assertEqual(observed["data"]["comparison"]["status"], "COMPARED")
        self.assertEqual(observed["data"]["comparison"]["points"][0], {
            "offset_ms": 1000, "v1_retained": 8, "v1_viewers": 10, "v2_retained": 8, "v2_viewers": 10,
        })
        before = case.files()
        self.denied("M3_STALE_PREVIEW", lambda: case.commit(request, "edit"))
        self.assertEqual(case.files(), before)
        self.assertEqual(len(case.effects.load()), 4)
        rollback = case.args(now="2025-01-01T00:00:00+08:00")
        for action, args, extra in (
            (subject.read_content, (), {}),
            (subject.validate_content, ("content_v1", first), {"decision_id": case.decision}),
            (subject.commit_content, (request,), {"idempotency_key": "edit"}),
            (subject.reconcile_content, (observed["attempt_id"],), {}),
        ):
            self.denied("CLOCK_ROLLBACK", lambda: case.call(action, *args, **(rollback | extra)))
        deleted = case.effects.load()
        del deleted[observed["attempt_id"]]
        with patch.object(case.effects, "load", return_value=deleted):
            self.denied("M3_CORRUPT_HISTORY", case.read)
        case.add("content_package", "v1", {"withdrawn": True})
        history = case.read(result["attempt_id"])
        self.assertEqual(history["status"], "HISTORICAL")
        self.assertFalse(history["reuse_allowed"])
        self.assertEqual(history["receipt_bytes"], receipt1)

    def test_cn(self):
        self.exercise_line("CN")

    def test_ph(self):
        self.exercise_line("PH")

    def test_bare_reservation(self):
        case = Case(self, "CN")
        case.add("content_package", "v1", case.package())
        request = case.preview("content_v1", {"package_id": "v1", "hook_id": "h-1"})["request"]

        def lost(_):
            raise InterruptedError("never published")

        with patch.object(case.effects, "save", lost):
            self.denied("M3_CORRUPT_HISTORY", lambda: case.commit(request, "bare"))
        self.assertEqual(case.effects.load(), {})
        attempt = json.loads(next(reversed(sorted((case.app.tasks_dir.parent / "m3-journal").iterdir())))
                             .read_bytes())["event"]["event_id"]
        before = case.files()
        self.assertEqual(case.reconcile(attempt)["status"], "UNCERTAIN")
        self.assertEqual(case.files(), before)

    def test_sampling_hold(self):
        first = {"sample_id": "orig", "basis": "window-1", "points": [
            {"offset_ms": 1000, "retained": 9, "viewers": 10},
        ]}
        for changes in ({"basis": None}, {"basis": "window-2"},
                        {"points": [{**first["points"][0], "offset_ms": 999}]}):
            self.assertEqual(subject._compare(first, first | {"sample_id": "next"} | changes)["status"], "HELD")
        self.denied("M3_CONTENT_SAMPLE_REUSED", lambda: subject._compare(first, first))

    def test_trap_seed(self):
        case = Case(self, "CN")
        anchor = subject._Content.cn_anchor

        def delegated(state, decision):
            Path(__file__).read_bytes()
            return anchor(state, decision)

        with patch.object(subject._Content, "cn_anchor", delegated):
            with self.assertRaisesRegex(AssertionError, "^forbidden indirect open$"):
                case.read()
        self.assertEqual(HITS.pop(), "forbidden indirect open")
        print("OPTION_A seeded_indirect_open_denied=1")


def main():
    global ROOT, subject
    assert sys.flags.utf8_mode and sys.dont_write_bytecode
    assert os.environ["PYTHONDONTWRITEBYTECODE"] == "1"
    static_scan()
    sys.addaudithook(block_egress)
    sys.addaudithook(audit)
    cn_fixture.listing = cn_listing
    zones = [ZoneInfo(name) for name in ("Asia/Manila", "Asia/Shanghai")]
    assert len(zones) == 2
    with TemporaryDirectory(prefix="a7-", dir="C:/tmp") as directory:
        ROOT = Path(directory)
        assert len(str(ROOT)) <= 25
        OWNED.add(ROOT)
        cn_research.ROOT = "C:/tmp"
        ph_fixture.ROOT = ROOT
        print(f"DISPOSABLE_ROOT {ROOT}", flush=True)
        with traced():
            import workflow_m3_content as module
            subject = module
        result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(VerifyContent))
        if not result.wasSuccessful() or result.skipped:
            return 1
        assert EXPECTED <= CALLS, CALLS
        assert HITS == []
        assert not any(path.name == "__pycache__" or path.suffix in {".pyc", ".pyo"} for path in ROOT.rglob("*"))
    assert all(not root.exists() for root in OWNED)
    print(f"OPTION_A runtime_entrypoints={len(EXPECTED)} runtime_hits=0 prod_fixture_reads=0")
    print("ISOLATION owned_root_absent=1")
    return 0


if __name__ == "__main__":
    sys.exit(main())
