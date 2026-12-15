"""Exercise both content lines, durable custody and OPTION_A offline."""

import ast
from contextlib import contextmanager
from datetime import datetime, timedelta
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
from workflow_m3_identity import raw_sha256, semantic_json_bytes, semantic_sha256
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
OMIT = object()
FIRST = {"package_id": "v1", "hook_id": "h-1"}
EDIT = {"package_id": "v2", "hook_id": "h-2", "factor_id": "factor", "change_id": "change"}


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
    def __init__(self, test, site, *, accepted=True, readback=None):
        self.site, self.seq, self.refs = site, 0, {}
        if site == "CN":
            fixture = cn_fixture.ListingCase()
            test.addCleanup(fixture.doCleanups)
            fixture.setUp()
            assert len(str(fixture.case.root)) <= 25
            OWNED.add(fixture.case.root)
            print(f"DISPOSABLE_ROOT {fixture.case.root}", flush=True)
            self.listing_pin = fixture.intake(readback=readback)
            fixture.parent()
            if accepted:
                preview = cn_listing.preview_cn_listing(
                    fixture.case.workbench, cn_fixture.SNAPSHOT, decision_id=fixture.decision,
                    effect_checkpoint_store=fixture.effects_checkpoint, **fixture.custody(),
                )
                self.listing_result = cn_listing.record_cn_listing(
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
            test.ph_profiles = getattr(test, "ph_profiles", 0) + 1
            fixture._testMethodName = f"{test._testMethodName}-{test.ph_profiles}"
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

    def add(self, kind, ident, data, *, expires=None, decision=None):
        self.seq += 1
        slot = kind, ident
        revision, previous = self.refs.get(slot, (0, None))
        body = dict(identity=self.scope, flags=subject._FLAGS, event_id=f"{1000 + self.seq:032x}",
                    source_type=kind, source_id=ident, revision=revision + 1, rule_version=self.rule,
                    decision_id=decision or self.source_decision, parent_decision_id=None,
                    previous_source_byte_sha256=previous, receipt_id=ident,
                    receipt_sha256=f"{self.seq:064x}", linked_cutoffs=[],
                    observed_at=self.clock, received_at=self.clock, cutoff=self.clock,
                    valid_until=expires or self.expiry, data={"source_ref": ident, **data})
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
        profile = self.root if self.site == "CN" else self.app.tasks_dir.parent
        return {path.relative_to(profile): (path.read_bytes() if path.is_file() else None)
                for path in profile.rglob("*")}

    def journal_paths(self):
        return sorted((self.app.tasks_dir.parent / "m3-journal").iterdir())

    def pending(self):
        last = json.loads(self.journal_paths()[-1].read_bytes())["event"]
        assert last["kind"] == "RESERVED"
        return last["event_id"]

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

    def observe(self, ident, version, **changes):
        body = {
            "version_id": version["creative"]["package_id"], "version_sha256": version["sha256"],
            "basis": "same-window", "sample_id": ident + "-sample", "points": [
                {"offset_ms": 1000, "retained": 8, "viewers": 10},
                {"offset_ms": 7000, "retained": 4, "viewers": 10},
            ],
        } | changes
        if body["basis"] is OMIT:
            del body["basis"]
        return self.add("content_observation", ident, body)

class VerifyContent(unittest.TestCase):
    def denied(self, code, callback):
        with self.assertRaises(ValueError) as caught:
            callback()
        self.assertEqual(getattr(caught.exception, "code", None), code)

    def unchanged_denial(self, case, code, callback):
        before = case.files()
        self.denied(code, callback)
        self.assertEqual(case.files(), before)

    def deny_all(self, case, code, request, ident, key):
        for action, args, options in (
            (subject.read_content, (ident,), {}),
            (subject.read_content, (), {}),
            (subject.commit_content, (request,), {"idempotency_key": key}),
            (subject.reconcile_content, (ident,), {}),
            (subject.validate_content, (request["operation"], request["choice"]),
             {"decision_id": request["decision_id"]}),
        ):
            with self.subTest(action=action.__name__, code=code):
                with patch.object(case.app, "m1_clock", return_value=case.clock, create=True) as clock:
                    self.unchanged_denial(case, code, lambda: case.call(
                        action, *args, **options, **case.args(now=None),
                    ))
                clock.assert_called_once_with()

    def first(self, case, **window):
        case.add("content_package", "v1", case.package(), **window)
        request = case.preview("content_v1", FIRST)["request"]
        return request, case.commit(request, "first")

    def schema_negatives(self, case, request):
        for operation, choice in (("content_v1", FIRST), ("observe", {
            "version_id": "v1", "observation_id": "obs-1",
        }), ("content_v2", EDIT)):
            field = next(iter(choice))
            for malformed in ({key: value for key, value in choice.items() if key != field},
                              choice | {"text": "caller"}, choice | {field: True},
                              choice | {field: ""}, choice | {field: "a" * 65},
                              choice | {field: chr(252)}):
                self.unchanged_denial(case, "M3_INVALID_EVIDENCE",
                                      lambda: case.preview(operation, malformed))
                self.unchanged_denial(case, "M3_INVALID_EVIDENCE", lambda: case.commit(
                    request | {"operation": operation, "choice": malformed}, "first",
                ))
        for field, invalid in {
            "case_id": ("a" * 31, "A" * 32), "decision_id": ("a" * 33, None),
            "expected_revision": (-1, True, 2**53), "preview_sha256": ("a" * 63, "A" * 64),
        }.items():
            for value in invalid:
                self.unchanged_denial(case, "M3_INVALID_EVIDENCE",
                                      lambda: case.commit(request | {field: value}, "first"))
        self.unchanged_denial(case, "M3_INVALID_EVIDENCE", lambda: case.commit(request, "a" * 65))
        foreign_case = "f" * 32
        self.unchanged_denial(case, "m1_conflict", lambda: case.commit(request | {
            "case_id": foreign_case,
        }, "first"))
        self.unchanged_denial(case, "M3_UNKNOWN_DECISION", lambda: case.call(
            subject.validate_content, "content_v1", FIRST, decision_id=foreign_case, **case.args(),
        ))
        for mutation in ({"synthetic_material": False}, {"rights": "unverified"},
                         {"competitor_claim": "best"}, {"visual_observation": "verified"}):
            case.add("content_package", "invalid", case.package() | mutation)
            self.unchanged_denial(case, "M3_INVALID_EVIDENCE", lambda: case.preview(
                "content_v1", FIRST | {"package_id": "invalid"},
            ))
        case.add("content_package", "foreign-lineage", case.package(), decision=foreign_case)
        self.unchanged_denial(case, "M3_CONTENT_SOURCE_LINEAGE", lambda: case.preview(
            "content_v1", FIRST | {"package_id": "foreign-lineage"},
        ))

    def observation_negatives(self, case, version, choice):
        for changes, code in [
            ({"version_id": "v2"}, "M3_CONTENT_OBSERVATION_VERSION"),
            ({"version_sha256": "0" * 64}, "M3_CONTENT_OBSERVATION_VERSION"),
            ({"unexpected": "claim"}, "M3_INVALID_EVIDENCE"),
            *[({"points": [{"offset_ms": offset, "retained": retained, "viewers": viewers}]},
               "M3_INVALID_EVIDENCE") for offset, retained, viewers in (
                (15000, 1, 1), (0, -1, 1), (0, 2, 1), (0, 0, 0), (0, True, 1), (0, 1, 2**53),
            )],
        ]:
            case.observe("bad-obs", version, **changes)
            self.unchanged_denial(case, code, lambda: case.preview("observe", choice | {
                "observation_id": "bad-obs",
            }))

    def citation_negatives(self, case, factor, change):
        for mutation in ({"from_ms": -1}, {"to_ms": 5001}, {"from_ms": 5000},
                         {"category": "other"}, {"version_sha256": "0" * 64},
                         {"evidence_sha256": "0" * 64}):
            digest = case.add("content_factor", "bad-factor", factor | mutation)
            case.add("content_change", "bad-change", change | {
                "factor_id": "bad-factor", "factor_sha256": digest,
            })
            self.unchanged_denial(case, "M3_CONTENT_CITATION", lambda: case.preview(
                "content_v2", EDIT | {"factor_id": "bad-factor", "change_id": "bad-change"},
            ))
        for mutation in ({"factor_sha256": "0" * 64}, {"version_sha256": "0" * 64},
                         {"before": "h-3"}):
            case.add("content_change", "bad-change", change | mutation)
            self.unchanged_denial(case, "M3_CONTENT_CITATION", lambda: case.preview(
                "content_v2", EDIT | {"change_id": "bad-change"},
            ))

    def citation(self, case, v1, *, negatives=False):
        evidence = case.observe("obs-1", v1)
        obs1 = {"version_id": "v1", "observation_id": "obs-1"}
        if negatives:
            self.observation_negatives(case, v1, obs1)
        case.commit(case.preview("observe", obs1)["request"], "observe-1")
        factor = {
            "version_id": "v1", "version_sha256": v1["sha256"], "shot_id": "first",
            "from_ms": 0, "to_ms": 5000, "observation_id": "obs-1", "evidence_sha256": evidence,
            "category": "hook", "signal": "retention_sample", "limitation": "synthetic_noncausal",
        }
        factor_sha = case.add("content_factor", "factor", factor)
        change = {
            "version_id": "v1", "version_sha256": v1["sha256"], "factor_id": "factor",
            "factor_sha256": factor_sha, "shot_id": "first", "field_path": "selected_hook_id",
            "before": "h-1", "after": "h-2", "rationale": "compare_planned_hook_variants",
        }
        case.add("content_change", "change", change)
        case.add("content_package", "v2", case.package())
        if negatives:
            self.citation_negatives(case, factor, change)
        return change

    def exercise_line(self, site):
        draft = Case(self, site, accepted=False)
        first = FIRST
        draft.add("content_package", "v1", draft.package())
        preview = draft.preview("content_v1", first)
        self.assertTrue(preview["draft_only"])
        self.assertFalse(preview["ads_evaluation_eligible"])
        before = draft.files()
        self.assertTrue(draft.read()["draft_only"])
        self.assertFalse(draft.read()["reuse_allowed"])
        self.denied("M3_CONTENT_ACCEPTED_LISTING_REQUIRED", lambda: draft.commit(preview["request"], "draft"))
        self.assertEqual(draft.files(), before)
        case = Case(self, site)
        case.clock = datetime.fromisoformat(case.clock).replace(microsecond=125000).isoformat()
        case.clock = case.clock.replace(".125000+", ".125+")
        case.add("content_package", "v1", case.package())
        self.schema_negatives(case, case.preview("content_v1", first)["request"])
        request = case.preview("content_v1", first)["request"]
        before = case.files()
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
        self.check_effect_tampering(case, request, result["attempt_id"], "first")
        before = case.files()
        self.assertEqual(case.read(result["attempt_id"])["receipt_bytes"], receipt1)
        replay = case.commit(request, "first")
        self.assertFalse(replay["created"])
        self.assertEqual(replay["receipt_bytes"], receipt1)
        self.denied("M3_STALE_PREVIEW", lambda: case.commit(request, "fresh"))
        for key in ("first", "fresh"):
            for invalid in ({"expected_revision": request["expected_revision"] + 2},
                            {"preview_sha256": "0" * 64}):
                self.unchanged_denial(case, "M3_STALE_PREVIEW",
                                      lambda: case.commit(request | invalid, key))
        self.assertEqual(case.files(), before)

        change = self.citation(case, v1, negatives=True)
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
        v2_choice = EDIT
        for package_id, code in (("gap", "M3_INVALID_EVIDENCE"), ("overlap", "M3_INVALID_EVIDENCE"),
                                 ("second-edit", "M3_CONTENT_EDIT_COUNT"),
                                 ("foreign", "M3_CONTENT_SELLER_FACT_REQUIRED")):
            self.unchanged_denial(case, code, lambda: case.preview(
                "content_v2", v2_choice | {"package_id": package_id},
            ))
        self.unchanged_denial(case, "M3_CONTENT_EDIT_COUNT",
                              lambda: case.preview("content_v2", v2_choice | {"hook_id": "h-1"}))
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
        self.unchanged_denial(case, "M3_IDEMPOTENCY_CONFLICT", lambda: case.commit(request | {
            "choice": v2_choice | {"hook_id": "h-3"},
        }, "edit"))
        self.unchanged_denial(case, "M3_IDEMPOTENCY_CONFLICT",
                              lambda: case.commit(request, "listing" if site == "CN" else "first"))
        for key in ("edit", "other"):
            self.unchanged_denial(case, "M3_UNCERTAIN_RECONCILIATION_REQUIRED",
                                  lambda: case.commit(request, key))
        self.check_effect_tampering(case, request, pending, "edit")
        saved_effects = case.effects.load()
        receipt = json.loads(saved_effects[pending]["payload"])["receipt"]
        expected_receipt = semantic_json_bytes(
            receipt | {"scope": case.scope, "attempt_id": pending}, self_digest_field="receipt_sha256",
        )
        recovered = case.reconcile(pending)
        self.assertEqual(recovered["status"], "SETTLED")
        self.assertTrue(recovered["created"])
        self.assertEqual(recovered["receipt_bytes"], expected_receipt)
        self.assertEqual(case.effects.load(), saved_effects)
        before = case.files()
        self.assertFalse(case.reconcile(pending)["created"])
        self.assertEqual(case.commit(request, "edit")["receipt_bytes"], expected_receipt)
        self.assertEqual(case.files(), before)
        v2 = recovered["data"]["package"]
        self.assertEqual(v2["citation"]["change"], change)
        self.assertEqual(v2["creative"]["seller_facts"], v1["creative"]["seller_facts"])
        case.observe("obs-2", v2, points=[
            {"offset_ms": 1000, "retained": 3, "viewers": 12},
            {"offset_ms": 7000, "retained": 2, "viewers": 11},
        ])
        second = {"version_id": "v2", "observation_id": "obs-2"}
        observed = case.commit(case.preview("observe", second)["request"], "observe-2")
        self.assertEqual(observed["data"]["comparison"]["status"], "COMPARED")
        self.assertEqual(observed["data"]["comparison"]["points"], [
            {"offset_ms": 1000, "v1_retained": 8, "v1_viewers": 10, "v2_retained": 3, "v2_viewers": 12},
            {"offset_ms": 7000, "v1_retained": 4, "v1_viewers": 10, "v2_retained": 2, "v2_viewers": 11},
        ])
        before = case.files()
        self.denied("M3_STALE_PREVIEW", lambda: case.commit(request, "edit"))
        self.assertEqual(case.files(), before)
        self.assertEqual(len(case.effects.load()), 4)
        ident = observed["attempt_id"]
        effects = case.effects.load()
        rollback = json.loads(effects[ident]["payload"])
        rollback["effect_recorded_at"] = (datetime.fromisoformat(case.clock) + timedelta(seconds=1)).isoformat()
        self.save_effect(case, effects, ident, rollback)
        self.deny_all(case, "CLOCK_ROLLBACK", request, ident, "edit")
        case.effects.save({key: value for key, value in effects.items() if key != ident})
        self.deny_all(case, "M3_CORRUPT_HISTORY", request, ident, "edit")
        case.effects.save(effects)

        case.add("content_package", "v1", {"withdrawn": True})
        before = case.files()
        history = case.read(result["attempt_id"])
        self.assertEqual((history["status"], history["block"], history["receipt_bytes"]),
                         ("HISTORICAL", "M3_CONTENT_SOURCE_WITHDRAWN", receipt1))
        current = case.read()
        self.assertEqual((current["status"], current["block"]), ("BLOCKED", "M3_CONTENT_SOURCE_WITHDRAWN"))
        self.assertFalse(history["reuse_allowed"])
        self.assertFalse(current["reuse_allowed"])
        self.assertEqual(case.files(), before)

    def save_effect(self, case, effects, ident, payload):
        raw = payload if isinstance(payload, bytes) else semantic_json_bytes(payload)
        case.effects.save(effects | {ident: {"payload": raw.decode("utf-8"), "sha256": raw_sha256(raw)}})

    def check_effect_tampering(self, case, request, ident, key):
        effects = case.effects.load()
        raw = effects[ident]["payload"]
        payload = json.loads(raw)
        stored = payload["effect_recorded_at"]
        self.assertEqual(stored, datetime.fromisoformat(case.clock).isoformat())
        self.assertNotEqual(stored, case.clock)
        self.assertEqual(datetime.fromisoformat(stored), datetime.fromisoformat(case.clock))
        try:
            for damage, changed in (
                ("same instant", payload | {"effect_recorded_at": case.clock}),
                ("invalid timestamp", payload | {"effect_recorded_at": "2026-12-14T25:00:00+08:00"}),
                ("malformed JSON", raw[:-1].encode("utf-8")),
                ("noncanonical JSON", (raw + " ").encode("utf-8")),
            ):
                with self.subTest(damage=damage, site=case.site, key=key):
                    self.save_effect(case, effects, ident, changed)
                    self.deny_all(case, "M3_CORRUPT_HISTORY", request, ident, key)
            for offset in (False, 1):
                malicious = json.loads(raw)
                malicious["receipt"]["data"]["package"]["creative"]["storyboard"][0]["from_ms"] = offset
                self.save_effect(case, effects, ident, malicious)
                self.deny_all(case, "M3_CORRUPT_HISTORY", request, ident, key)
        finally:
            case.effects.save(effects)

    def test_cn(self):
        self.exercise_line("CN")

    def test_ph(self):
        self.exercise_line("PH")

    def test_receipt_bytes(self):
        for site in ("CN", "PH"):
            with self.subTest(site=site):
                case = Case(self, site)
                request, first = self.first(case)
                path = case.journal_paths()[-1]
                original = path.read_bytes()
                checkpoint = case.journal.load()
                tampered = json.loads(original)["event"]
                self.assertEqual(tampered["kind"], "RESULT")
                tampered["payload"]["receipt"]["data"]["package"]["creative"]["storyboard"][0]["from_ms"] = False
                del tampered["event_id"]
                tampered["event_id"] = semantic_sha256(tampered)[:32]
                raw = semantic_json_bytes({"event": tampered, "event_semantic_sha256": semantic_sha256(tampered)})
                path.write_bytes(raw)
                case.journal.save((raw_sha256(raw), None, None))
                self.deny_all(case, "M3_CORRUPT_HISTORY", request, first["attempt_id"], "first")
                path.write_bytes(original)
                case.journal.save(checkpoint)
                self.assertEqual(case.read(first["attempt_id"])["receipt_bytes"], first["receipt_bytes"])

    def test_complete_checkpoint_readback(self):
        for site in ("CN", "PH"):
            for fault in ("lost", "changed", "unexpected"):
                with self.subTest(site=site, fault=fault):
                    case = Case(self, site)
                    _, first = self.first(case)
                    prior = first["attempt_id"]
                    case.observe("obs-1", first["data"]["package"])
                    request = case.preview("observe", {"version_id": "v1", "observation_id": "obs-1"})["request"]
                    landed = {}
                    save = case.effects.save
                    journal = {path: path.read_bytes() for path in case.journal_paths()}

                    def faulty(checkpoint):
                        landed.update(checkpoint)
                        damaged = dict(checkpoint)
                        if fault == "lost":
                            del damaged[prior]
                        elif fault == "changed":
                            damaged[prior] = damaged[prior] | {"sha256": "0" * 64}
                        else:
                            damaged["f" * 32] = damaged[prior]
                        save(damaged)

                    with patch.object(case.effects, "save", faulty):
                        self.denied("M3_CORRUPT_HISTORY", lambda: case.commit(request, "observation"))
                    self.assertEqual(len(case.journal_paths()), len(journal) + 1)
                    self.assertEqual({path: path.read_bytes() for path in journal}, journal)
                    attempt = case.pending()
                    self.unchanged_denial(case, "M3_CORRUPT_HISTORY", lambda: case.reconcile(attempt))
                    save(landed)
                    recovered = case.reconcile(attempt)
                    self.assertEqual(recovered["status"], "SETTLED")
                    self.assertEqual(len(case.journal_paths()), len(journal) + 2)
                    before = case.files()
                    self.assertEqual(case.read(prior)["receipt_bytes"], first["receipt_bytes"])
                    self.assertEqual(case.commit(request, "observation")["receipt_bytes"],
                                     recovered["receipt_bytes"])
                    self.assertFalse(case.reconcile(attempt)["created"])
                    self.assertEqual(case.files(), before)

    def test_bare_reservation(self):
        for site in ("CN", "PH"):
            with self.subTest(site=site):
                case = Case(self, site)
                original = case.decision
                case.add("content_package", "v1", case.package())
                request = case.preview("content_v1", FIRST)["request"]
                with patch.object(case.effects, "save", side_effect=InterruptedError("never published")):
                    self.denied("M3_CORRUPT_HISTORY", lambda: case.commit(request, "bare"))
                self.assertEqual(case.effects.load(), {})
                attempt = case.pending()
                before = case.files()
                self.assertEqual(case.reconcile(attempt)["status"], "UNCERTAIN")
                self.assertEqual(case.files(), before)
                if site == "CN":
                    # CN choices and content share the same pending journal fence.
                    case.fixture.checkpoint = case.journal
                    self.unchanged_denial(case, "M3_UNCERTAIN_RECONCILIATION_REQUIRED",
                                          lambda: case.fixture.parent("defer", key="defer"))
                    continue
                newer = self.ph_successor(case)
                successor = case.fixture.case.decide(newer, choice="defer", parent=original, key="defer")
                before = case.files()
                historic = case.read(attempt)
                self.assertEqual((historic["decision_id"], historic["attempt_id"], historic["status"],
                                  historic["receipt_bytes"], historic["reuse_allowed"]),
                                 (original, attempt, "HISTORICAL", None, False))
                self.assertEqual({key: historic[key] for key in subject._FLAGS}, subject._FLAGS)
                self.assertNotEqual(historic["decision_id"], successor["decision_id"])
                self.unchanged_denial(case, "M3_BLOCKED_HISTORICAL", lambda: case.reconcile(attempt))
                self.assertEqual(case.files(), before)

    def test_sampling_hold(self):
        for site in ("CN", "PH"):
            for changes in ({"basis": None}, {"basis": OMIT}, {"basis": "window-2"}, {
                "points": [{"offset_ms": 999, "retained": 6, "viewers": 13},
                           {"offset_ms": 7000, "retained": 3, "viewers": 11}],
            }):
                with self.subTest(site=site, changes=changes):
                    case = Case(self, site)
                    _, v1 = self.first(case)
                    self.citation(case, v1["data"]["package"])
                    v2 = case.commit(case.preview("content_v2", EDIT)["request"], "edit")
                    case.observe("obs-2", v2["data"]["package"], **changes)
                    request = case.preview("observe", {"version_id": "v2", "observation_id": "obs-2"})["request"]
                    result = case.commit(request, "observe-2")
                    before = case.files()
                    for view in (result, case.read(result["attempt_id"]), case.read()):
                        self.assertEqual(view["status"], "PARTIAL")
                        self.assertEqual(view["block"], "M3_CONTENT_NONCOMPARABLE_SAMPLE")
                        self.assertEqual(view["data"]["comparison"], {
                            "status": "HELD", "reason": "M3_CONTENT_NONCOMPARABLE_SAMPLE",
                        })
                        self.assertFalse(view["reuse_allowed"])
                    self.assertEqual(case.read(result["attempt_id"])["receipt_bytes"], result["receipt_bytes"])
                    self.assertEqual(case.files(), before)

    def test_dependency_expiry(self):
        for site in ("CN", "PH"):
            with self.subTest(site=site):
                case = Case(self, site)
                expiry = (datetime.fromisoformat(case.clock) + timedelta(minutes=1)).isoformat()
                _, first = self.first(case, expires=expiry)
                case.clock = expiry
                before = case.files()
                current = case.read()
                history = case.read(first["attempt_id"])
                self.assertEqual((current["status"], current["block"]), ("BLOCKED", "invalid_evidence_window"))
                self.assertEqual((history["status"], history["block"]), ("HISTORICAL", "invalid_evidence_window"))
                self.assertFalse(current["reuse_allowed"])
                self.assertFalse(history["reuse_allowed"])
                self.assertEqual(history["receipt_bytes"], first["receipt_bytes"])
                self.assertEqual(case.files(), before)

    def ph_successor(self, case, *, stop=False):
        newer = case.fixture.case.successor(stop=stop)
        case.base["ph"]["case_bindings"][newer] = case.identity
        case.clock = case.fixture.case.now
        return newer

    def blocked_listing(self, case, request, code, *, commit_code=None):
        before = case.files()
        view = case.read()
        self.assertEqual((view["status"], view["block"], view["reuse_allowed"]), ("BLOCKED", code, False))
        self.unchanged_denial(case, commit_code or code, lambda: case.preview("content_v1", FIRST))
        for key in ("first", "new-key"):
            self.unchanged_denial(case, commit_code or code, lambda: case.commit(request, key))
        self.assertEqual(case.files(), before)

    def test_ph_listing_and_lifecycle(self):
        for mode in ("failed", "uncertain", "stale", "renewal", "stop", "defer"):
            with self.subTest(mode=mode):
                case = Case(self, "PH", accepted=mode not in {"failed", "uncertain"})
                fixture = case.fixture
                case.add("content_package", "v1", case.package())
                request = case.preview("content_v1", FIRST)["request"]
                if mode in {"failed", "uncertain"}:
                    fixture.ready()
                    if mode == "failed":
                        simulation = ph_fixture.simulation
                        with patch.object(simulation, "simulate", side_effect=lambda envelope:
                                          simulation.finish_simulation(envelope, {}, completion="terminal")):
                            fixture.journal.submit(fixture.request())
                        self.blocked_listing(case, request, ph_listing.TERMINAL)
                    else:
                        fixture.reservation(fixture.request())
                        self.blocked_listing(case, request, ph_listing.UNCERTAIN)
                elif mode == "stale":
                    active = ph_fixture.simulation._active_preview
                    def stale(*args):
                        data, preview = active(*args)
                        return data | {"source_pins": {}}, preview
                    with patch.object(ph_fixture.simulation, "_active_preview", stale):
                        self.blocked_listing(case, request, ph_listing.STALE)
                else:
                    newer = self.ph_successor(case, stop=mode == "stop")
                    if mode == "defer":
                        deferred = fixture.case.decide(newer, choice="defer", parent=case.decision, key="defer")
                        case.decision = deferred["decision_id"]
                        self.unchanged_denial(case, "M3_BLOCKED_HISTORICAL", lambda: case.commit(request, "first"))
                        self.blocked_listing(case, request | {"decision_id": case.decision},
                                             "M3_BLOCKED_INELIGIBLE_DECISION")
                    else:
                        code = ph_listing.WITHDRAWN if mode == "stop" else ph_listing.HISTORICAL
                        self.blocked_listing(case, request, code)

    def test_cn_listing_and_lifecycle(self):
        case = Case(self, "CN", accepted=False, readback={"status": "FAILED", "returned_fields": None})
        case.add("content_package", "v1", case.package())
        request = case.preview("content_v1", FIRST)["request"]
        self.unchanged_denial(case, "M3_STALE_PREVIEW", case.fixture.preview)
        self.unchanged_denial(case, "M3_CONTENT_ACCEPTED_LISTING_REQUIRED", lambda: case.commit(request, "first"))

        case = Case(self, "CN", readback={"status": "UNCERTAIN", "returned_fields": None})
        self.assertEqual(case.listing_result["status"], "UNCERTAIN")
        request = request | {"decision_id": case.decision, "case_id": case.scope["case_id"]}
        self.blocked_listing(case, request, "CN_LISTING_UNCERTAIN",
                             commit_code="M3_UNCERTAIN_RECONCILIATION_REQUIRED")

        for mode in ("withdraw", "stale", "renewal", "stop", "defer"):
            with self.subTest(mode=mode):
                case = Case(self, "CN")
                request, first = self.first(case)
                if mode == "defer":
                    case.fixture.checkpoint = case.journal
                    case.fixture.parent("defer", key="defer")
                    case.decision = case.fixture.decision
                    before = case.files()
                    history = case.read(first["attempt_id"])
                    self.assertEqual((history["status"], history["receipt_bytes"]),
                                     ("HISTORICAL", first["receipt_bytes"]))
                    self.assertEqual(case.files(), before)
                    self.unchanged_denial(case, "M3_BLOCKED_HISTORICAL", lambda: case.commit(request, "first"))
                    self.blocked_listing(case, request | {"decision_id": case.decision},
                                         "M3_BLOCKED_INELIGIBLE_DECISION")
                elif mode == "withdraw":
                    case.fixture.case.add("listing", cn_fixture.SNAPSHOT["snapshot_id"], {"withdrawn": True},
                                          revision=2, previous=case.listing_pin)
                    self.blocked_listing(case, request, "CN_SCREENING_STALE")
                elif mode == "stale":
                    case.clock = "2026-12-14T08:00:00+08:00"
                    self.blocked_listing(case, request, "CN_COPY_EXPIRED")
                else:
                    stamp = "2026-12-13T09:00:00+08:00"
                    chain = case.source._preflight(case.clock)
                    revised = dict(revision=2, decision_id="c" * 32, parent_decision_id="b" * 32,
                                   observed=stamp, cutoff=stamp, received=stamp, recorded=stamp)
                    for kind, ident, data in (
                        ("rubric", "rubric", {"window_end": "2026-12-13T00:00:00+08:00", "score_floor": 20}),
                        ("gate", "ad_eligibility", {"gate": "ad_eligibility", "hit": mode == "stop",
                                                    "source_ref": "independent-review"}),
                    ):
                        digest = chain.revisions["cn_" + kind, ident][0]["source_byte_sha256"]
                        case.fixture.case.add(kind, ident, data, previous=digest, **revised)
                    case.clock = stamp
                    if mode == "stop":
                        case.base["cn"]["cutoff"] = stamp
                    code = "M3_BLOCKED_INELIGIBLE_DECISION" if mode == "stop" else "M3_CONTENT_RENEWAL_REQUIRED"
                    self.blocked_listing(case, request, code)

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
