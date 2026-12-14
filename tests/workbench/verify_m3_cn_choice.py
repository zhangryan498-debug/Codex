"""Verify synthetic CN choices, journal recovery, and OPTION_A isolation."""
import ast
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import verify_m3_cn_research as research
import verify_m3_key as option
import workflow_m3_cn_research

research.cn = workflow_m3_cn_research
MODULE = "workflow_m3_cn_choice"
SOURCE = option.PRODUCTION / (MODULE + ".py")
PARENTS = {"workflow_m3_cn_research", "workflow_m3_identity", "workflow_m3_sources",
           "workflow_m3_journal"}
PUBLIC = {"evaluate_cn_rate", "preview_cn_choice", "record_cn_choice", "record_cn_system_stop",
          "read_cn_choices", "reconcile_cn_choice"}
ACTIVE = STARTUP = False
ATTRIBUTION = True
CALLS, HITS = set(), []
ROOT = None


def static_scan():
    files = subprocess.check_output(
        [str(option.SYS_GIT), "--no-optional-locks", "ls-files", "-z", "--",
         "tools/dt-client-poster-mvp"], cwd=option.ROOT,
    ).decode("utf-8").split("\0")
    paths = {option.ROOT / name for name in files if name.endswith(".py")}
    assert SOURCE in paths
    for path in sorted(paths):
        for node in ast.walk(ast.parse(path.read_bytes(), filename=str(path))):
            for module, member in option.imports(node):
                name = module.split(".")[0]
                assert name not in {"tests", "scripts"} and member not in {"tests", "scripts"}
                if path == SOURCE:
                    assert not getattr(node, "level", 0)
                    assert name in PARENTS or (name in sys.stdlib_module_names
                                               and name not in option.BLOCKED_MODULES)
            if path == SOURCE:
                name = getattr(node, "id", getattr(node, "attr", ""))
                assert name not in option.BLOCKED_NAMES - {"read", "write"}, (node.lineno, name)
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    assert not set(node.value.replace("\\", "/").split("/")) & {
                        "tests", "scripts", "fixtures",
                    }
    print(f"OPTION_A static_files={len(paths)} static_hits=0 excluded_modules={len(option.EXCLUDED)}")


def attributed(frame):
    while ATTRIBUTION and frame is not None:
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
    module = frame.f_globals.get("__name__")
    if module == MODULE:
        CALLS.add(frame.f_code.co_name)
    if module in option.EXCLUDED and (STARTUP or attributed(frame.f_back)):
        deny("forbidden delegated call")


_WATCHED = {"exec", "open", "os.listdir", "os.scandir", "os.mkdir", "os.remove", "os.rmdir",
            "os.rename", "os.link", "os.symlink", "os.chmod", "os.truncate", "os.utime"}


def audit(event, args):
    if not ACTIVE:
        return
    if event.startswith(("socket.", "subprocess.", "os.exec", "os.spawn")) or event in {
        "os.system", "os.startfile", "ctypes.dlopen",
    }:
        deny("forbidden process or egress")
    if event not in _WATCHED:
        return
    if not STARTUP and not attributed(sys._getframe(1)):
        return
    if event == "exec" and (not STARTUP or Path(args[0].co_filename) != SOURCE):
        deny("forbidden dynamic execution")
    if event not in {"open", "os.listdir", "os.scandir", "os.mkdir", "os.remove", "os.rmdir",
                     "os.rename", "os.link", "os.symlink", "os.chmod", "os.truncate", "os.utime"}:
        return
    targets = args[:2] if event in {"os.rename", "os.link", "os.symlink"} else args[:1]
    for target in targets:
        if event == "open" and type(target) is int:
            continue
        path = Path(os.fsdecode(target))
        if STARTUP and (path == SOURCE or path == SOURCE.parent):
            continue
        if STARTUP and path == SOURCE.parent / "__pycache__" / f"{MODULE}.{sys.implementation.cache_tag}.pyc":
            assert not path.exists()
            continue
        if (path.is_relative_to(ROOT) and ".." not in path.parts
                and (path.name in {"m3-sources", "m3-journal", "m3-cn-choice"}
                     or path.parent.name in {"m3-sources", "m3-journal", "m3-cn-choice"}
                     or path.name.startswith((".m3-journal-", ".m3-cn-choice-")))):
            continue
        deny("forbidden indirect filesystem access")


@contextmanager
def traced(*, startup=False):
    global ACTIVE, STARTUP
    ACTIVE, STARTUP = True, startup
    sys.setprofile(profile)
    try:
        yield
    finally:
        ACTIVE = STARTUP = False
        sys.setprofile(None)


class VerifyChoice(unittest.TestCase):
    def setUp(self):
        self.fixture = research.VerifyCN()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.checkpoint = research.Checkpoint()
        self.fixture.fixture()

    def custody(self, **changes):
        return dict(workspace_root=self.fixture.root, identity=self.fixture.identity,
                    context=self.fixture.context, source_checkpoint=self.fixture.store.checkpoint,
                    checkpoint_store=self.checkpoint, cutoff=research.CUTOFF,
                    now=research.CUTOFF) | changes

    def call(self, method, *args, **kwargs):
        with traced():
            return method(self.fixture.workbench, *args, **kwargs)

    def rate(self, n=50, comparator="gt", source_ref="rate", **pins):
        return self.fixture.add("choice_rate", "rate", {
            "n": n, "d": 250, "rate_limit_bps": 10000, "comparator": comparator,
            "source_ref": source_ref,
        }, **pins)

    def preview(self, choice="prepare", reason="reviewed", **changes):
        return self.call(cn.preview_cn_choice, choice=choice, reason_id=reason,
                         system_stop=choice is None, **self.custody(**changes))

    def commit(self, payload, key="choice-1", *, stop=False, **changes):
        method = cn.record_cn_system_stop if stop else cn.record_cn_choice
        return self.call(method, payload, idempotency_key=key, **self.custody(**changes))

    def inspect(self, **changes):
        return self.call(cn.read_cn_choices, **self.custody(**changes))

    def files(self):
        return {path.relative_to(self.fixture.root).as_posix(): path.read_bytes()
                for path in self.fixture.root.rglob("*") if path.is_file()}

    def denied(self, code, operation, *args, **kwargs):
        before = self.files(), self.checkpoint.load()
        with self.assertRaises(cn.CNChoiceError) as result:
            operation(*args, **kwargs)
        self.assertEqual(result.exception.code, code)
        self.assertEqual((self.files(), self.checkpoint.load()), before)

    def renew(self, hit, source_ref="new-independent-assessment"):
        f = self.fixture
        revised = dict(revision=2, decision_id="c" * 32, parent_decision_id="b" * 32,
                       observed=research.LATE, cutoff=research.LATE,
                       received=research.LATE, recorded=research.LATE)
        def replace(kind, identifier, fields):
            digest = next(d for d, _ in f.store._preflight(research.LATE).records.values()
                          if d["source_id"] == identifier)["source_byte_sha256"]
            f.add(kind, identifier, fields, previous=digest, **revised)

        replace("rubric", "rubric", {"window_end": research.END.isoformat(), "score_floor": 20})
        replace("gate", "ad_eligibility", {"gate": "ad_eligibility", "hit": hit,
                                           "source_ref": source_ref})
        return dict(cutoff=research.LATE, now=research.LATE)

    def test_rate_integer_comparison(self):
        with traced():
            self.assertFalse(cn.evaluate_cn_rate(250, 250, 10000, "gt"))
            self.assertTrue(cn.evaluate_cn_rate(250, 250, 10000, "gte"))
            self.assertTrue(cn.evaluate_cn_rate(300, 250, 10000, "gt"))
            self.assertFalse(cn.evaluate_cn_rate(0, 1, 0, "gt"))
            for args in ((0, 0, 1, "gt"), (1, -1, 1, "gt"), (-1, 1, 1, "gt"),
                         (True, 2, 50, "gt"), (1, False, 50, "gt"), ("1", 2, 50, "gt"),
                         (1, 2.0, 50, "gt"), (1, 2, False, "gt"), (1, 2, 10001, "gt"),
                         (1, 2, -1, "gt"), (1, 2, 50, "ge")):
                with self.assertRaisesRegex(cn.CNChoiceError, "CN_INVALID_RATE"):
                    cn.evaluate_cn_rate(*args)

    def test_preview_opt_out_and_scope(self):
        before = self.files()
        self.assertIsNone(self.call(cn.read_cn_choices))
        self.assertIsNone(self.call(cn.preview_cn_choice, choice="prepare", reason_id="ok"))
        self.assertEqual(self.files(), before)
        self.assertFalse((self.fixture.profile / "m3-journal").exists())
        self.denied("identity_mismatch", self.preview,
                    context=dict(self.fixture.context, workspace_id="foreign"))
        self.denied("invalid_key", self.preview, reason="free text")
        self.denied("CN_RATE_UNKNOWN", self.preview)
        self.rate()
        before = self.files()
        self.assertIsNone(self.preview()["parent_decision_id"])
        self.assertEqual(self.inspect()["history"], [])
        self.assertEqual(self.files(), before)
        self.assertFalse((self.fixture.profile / "m3-journal").exists())

    def test_prepare_idempotency_and_defer(self):
        self.rate()
        preview = self.preview()
        self.denied("M3_STALE_PREVIEW", self.commit, dict(preview, expected_revision=1))
        self.denied("M3_STALE_PREVIEW", self.commit, dict(preview, preview_sha256="d" * 64))
        first = self.commit(preview)
        self.assertTrue(first["created"])
        self.assertTrue(self.inspect()["reuse_allowed"])
        replay = self.commit(preview)
        self.assertFalse(replay["created"])
        self.assertEqual(first["receipt_bytes"], replay["receipt_bytes"])
        self.denied("M3_IDEMPOTENCY_CONFLICT", self.commit, dict(preview, reason_id="changed"))
        self.denied("M3_IDEMPOTENCY_CONFLICT", self.commit, preview, "fresh")
        next_choice = self.preview("defer", "recheck")
        self.assertEqual(next_choice["parent_decision_id"], preview["decision_id"])
        second = self.commit(next_choice, "defer-1")
        self.assertTrue(second["created"])
        self.assertFalse(self.commit(next_choice, "defer-1")["created"])
        history = self.inspect()["history"]
        self.assertEqual([row["state"] for row in history], ["HISTORICAL", "CURRENT"])
        self.assertFalse(history[0]["reuse_allowed"])
        self.assertIsNone(history[1]["data"]["draft"])
        self.assertEqual(history[1]["data"]["listings"], [])
        self.assertEqual(history[1]["data"]["packages"], [])
        self.assertTrue(all(history[0]["flags"][flag] is False for flag in
                            ("listing_publish_allowed", "generation_verified",
                             "full_cn_five_action_ui_accepted", "execution_authorized")))
        self.denied("M3_STALE_PREVIEW", self.commit, preview)
        self.denied("CN_CURRENT_DEFER", self.preview)

    def test_erosion_needs_sourced_gate_for_stop(self):
        self.rate()
        prior = self.commit(self.preview())
        old = self.preview("defer")
        f = self.fixture
        previous = next(pins["source_byte_sha256"] for pins, _ in f.store._preflight(research.CUTOFF).records.values()
                        if pins["source_id"] == "rate")
        self.rate(300, revision=2, previous=previous)
        self.denied("CN_RATE_BREACHED", self.preview)
        self.denied("CN_SOURCED_STOP_REQUIRED", self.preview, None)
        self.denied("M3_STALE_PREVIEW", self.commit, old, "stale")
        self.assertFalse(self.inspect()["reuse_allowed"])
        self.assertIsNone(self.inspect()["system_block"])
        renewed = self.renew(True)
        stop = self.preview(None, "sourced-hit", **renewed)
        saved = self.commit(stop, "stop", stop=True, **renewed)
        self.assertTrue(saved["created"])
        self.assertFalse(self.commit(stop, "stop", stop=True, **renewed)["created"])
        view = self.inspect(**renewed)
        self.assertEqual(view["system_block"], "ELIMINATE_RED_LINE")
        self.assertIsNone(view["history"][-1]["data"]["actor_choice"])
        self.assertEqual(view["history"][0]["state"], "HISTORICAL")
        self.assertEqual(json.loads(prior["receipt_bytes"])["data"], view["history"][0]["data"])
        self.denied("CN_ACTIVE_SYSTEM_STOP", self.preview, "defer", **renewed)

    def test_stop_rejects_predecessor_loss_reference_after_rate_renewal(self):
        original = self.rate(source_ref="initial-rate")
        self.commit(self.preview())
        breach = self.rate(300, revision=2, previous=original)
        renewed = self.renew(True, source_ref="rate")
        f = self.fixture
        self.rate(revision=3, previous=breach, source_ref="new-rate",
                  decision_id="c" * 32, parent_decision_id="b" * 32,
                  observed=research.LATE, received=research.LATE, recorded=research.LATE,
                  cutoff=research.LATE)
        self.denied("CN_SOURCED_STOP_REQUIRED", self.preview, None, **renewed)
        # Construct the confirmation fields to exercise enforcement at commit.
        with patch.object(cn._Choice, "sourced_hit", return_value=True):
            stop = self.preview(None, "shared-source", **renewed)
        self.denied("CN_SOURCED_STOP_REQUIRED", self.commit, stop, "stop", stop=True, **renewed)
        self.assertEqual(len(self.inspect(**renewed)["history"]), 1)
        self.assertEqual(len(list((f.profile / "m3-cn-choice").iterdir())), 1)

    def test_defer_rechecks_supporting_gate_at_confirmation_and_replay(self):
        f = self.fixture
        gate = next(pins["source_byte_sha256"] for pins, _ in f.store._preflight(research.CUTOFF).records.values()
                    if pins["source_id"] == "ad_eligibility")
        f.add("gate", "ad_eligibility", {"gate": "ad_eligibility", "hit": False},
              expiry=research.LATE, revision=2, previous=gate)
        self.rate()
        self.commit(self.preview())
        preview = self.preview("defer")
        self.denied("CN_SCREENING_EXPIRED", self.commit, preview, "defer-1", now=research.LATE)
        self.assertEqual(len(self.inspect(now=research.LATE)["history"]), 1)
        self.assertEqual(len(list((f.profile / "m3-cn-choice").iterdir())), 1)
        self.assertTrue(self.commit(preview, "defer-1", now="2026-12-14T08:59:59+08:00")["created"])
        self.denied("CN_SCREENING_EXPIRED", self.commit, preview, "defer-1", now=research.LATE)
        self.assertEqual(len(self.inspect(now=research.LATE)["history"]), 2)

    def test_cost_driven_defer_and_expiry_at_equality(self):
        self.rate(300)
        preview = self.preview("defer", "erosion")
        self.denied("CN_SCREENING_EXPIRED", self.commit, preview, now=research.EXPIRY)
        self.denied("CLOCK_ROLLBACK", self.commit, preview, now=research.OLD)
        data = json.loads(self.commit(preview)["receipt_bytes"])["data"]
        self.assertEqual(data["actor_choice"], "defer")
        self.assertIsNone(data["system_block"])

    def test_intervening_renewal(self):
        self.rate()
        preview = self.preview()
        renewed = self.renew(False)
        self.denied("CN_SCREENING_SUPERSEDED", self.commit, preview, now=research.LATE)
        self.denied("CN_RATE_UNKNOWN", self.preview, **renewed)

    def test_bare_reservation_blocks_and_reconcile_writes_nothing(self):
        self.rate()
        preview = self.preview()
        with patch.object(cn._Choice, "publish", side_effect=RuntimeError("before effect")):
            with self.assertRaisesRegex(RuntimeError, "before effect"):
                self.commit(preview)
        pending = self.inspect()["pending_attempt_id"]
        self.denied("M3_UNCERTAIN_RECONCILIATION_REQUIRED", self.commit, preview)
        self.denied("M3_UNCERTAIN_RECONCILIATION_REQUIRED", self.commit, preview, "other")
        before = self.files()
        result = self.call(cn.reconcile_cn_choice, pending, **self.custody())
        self.assertEqual(result["status"], "UNCERTAIN")
        self.assertFalse(result["created"])
        self.assertEqual(self.files(), before)

    def test_sourced_stop_preview_denied_during_bare_reservation(self):
        self.rate()
        self.commit(self.preview())
        preview = self.preview("defer")
        with patch.object(cn._Choice, "publish", side_effect=RuntimeError("before effect")):
            with self.assertRaisesRegex(RuntimeError, "before effect"):
                self.commit(preview, "choice-2")
        pending = self.inspect()["pending_attempt_id"]
        self.assertIsNotNone(pending)
        renewed = self.renew(True)
        before = self.files(), self.checkpoint.load()
        view = self.inspect(**renewed)
        self.assertEqual(view["pending_attempt_id"], pending)
        self.assertEqual(view["system_block"], "ELIMINATE_RED_LINE")
        self.assertFalse(view["reuse_allowed"])
        self.assertEqual((self.files(), self.checkpoint.load()), before)
        self.denied("M3_UNCERTAIN_RECONCILIATION_REQUIRED", self.preview, None,
                    reason="sourced-hit", **renewed)

    def test_reservation_failure_and_lost_reply(self):
        self.rate()
        preview = self.preview()
        before = self.files()
        append = cn.JournalStore._append

        def interrupt(store, history, now, stamp, kind, payload):
            if kind == "RESERVED":
                raise RuntimeError("before reservation")
            result = append(store, history, now, stamp, kind, payload)
            if kind == "RESULT":
                raise RuntimeError("after result")
            return result

        with patch.object(cn.JournalStore, "_append", interrupt):
            with self.assertRaisesRegex(RuntimeError, "before reservation"):
                self.commit(preview)
        self.assertEqual(self.files(), before)
        with patch.object(cn.JournalStore, "_append",
                          lambda *args: interrupt(*args) if args[4] == "RESULT" else append(*args)):
            with self.assertRaisesRegex(RuntimeError, "after result"):
                self.commit(preview)
        settled = self.files()
        self.assertFalse(self.commit(preview)["created"])
        self.assertEqual(self.files(), settled)
        self.assertEqual(len(self.inspect()["history"]), 1)

    def test_concurrent_keys_have_one_successor(self):
        self.rate()
        preview = self.preview()

        def submit(key):
            sys.setprofile(profile)
            try:
                return cn.record_cn_choice(self.fixture.workbench, preview, idempotency_key=key,
                                           **self.custody())["created"]
            except cn.CNChoiceError as error:
                return error.code
            finally:
                sys.setprofile(None)

        global ACTIVE
        with ThreadPoolExecutor(max_workers=2) as pool:
            ACTIVE = True
            try:
                results = list(pool.map(submit, ("parallel-1", "parallel-2")))
            finally:
                ACTIVE = False
        self.assertCountEqual(results, [True, "M3_IDEMPOTENCY_CONFLICT"])
        self.assertEqual(len(self.inspect()["history"]), 1)

    def assert_historical_reconciliation(self, first, second, **changes):
        before = self.files(), self.checkpoint.load()
        result = self.call(cn.reconcile_cn_choice, first["attempt_id"], **self.custody(**changes))
        self.assertEqual(result["status"], "SETTLED")
        self.assertFalse(result["created"])
        self.assertEqual(result["block"], "M3_BLOCKED_HISTORICAL")
        self.assertEqual(result["receipt_bytes"], first["receipt_bytes"])
        self.assertEqual((self.files(), self.checkpoint.load()), before)
        view = self.inspect(**changes)
        self.assertTrue(view["reuse_allowed"])
        self.assertEqual([row["state"] for row in view["history"]], ["HISTORICAL", "CURRENT"])
        self.assertEqual(view["history"][-1]["attempt_id"], second["attempt_id"])

    def test_reconcile_superseded_prepare_on_same_screening(self):
        self.rate()
        first = self.commit(self.preview())
        second = self.commit(self.preview(reason="second-review"), "choice-2")
        self.assert_historical_reconciliation(first, second)

    def test_reconcile_superseded_defer_after_renewal(self):
        first = self.commit(self.preview("defer"))
        renewed = self.renew(False)
        self.rate(decision_id="c" * 32, parent_decision_id="b" * 32,
                  observed=research.LATE, received=research.LATE, recorded=research.LATE,
                  cutoff=research.LATE)
        second = self.commit(self.preview(**renewed), "choice-2", **renewed)
        self.assert_historical_reconciliation(first, second, **renewed)

    def assert_settled_reconciliation(self, receipt, block, **changes):
        before = self.files(), self.checkpoint.load()
        result = self.call(cn.reconcile_cn_choice, receipt["attempt_id"], **self.custody(**changes))
        self.assertEqual(result["status"], "SETTLED")
        self.assertFalse(result["created"])
        self.assertEqual(result["block"], block)
        self.assertEqual(result["receipt_bytes"], receipt["receipt_bytes"])
        self.assertEqual((self.files(), self.checkpoint.load()), before)

    def test_reconcile_current_defer_on_active_screening(self):
        receipt = self.commit(self.preview("defer"))
        self.assert_settled_reconciliation(receipt, "CN_CURRENT_DEFER")

    def test_reconcile_current_defer_with_pending_renewal(self):
        receipt = self.commit(self.preview("defer"))
        renewed = self.renew(False)
        self.assert_settled_reconciliation(receipt, "CN_SCREENING_SUPERSEDED", **renewed)
        self.rate(decision_id="c" * 32, parent_decision_id="b" * 32,
                  observed=research.LATE, received=research.LATE, recorded=research.LATE,
                  cutoff=research.LATE)
        preview = self.preview(**renewed)
        with patch.object(cn._Choice, "publish", side_effect=RuntimeError("before effect")):
            with self.assertRaisesRegex(RuntimeError, "before effect"):
                self.commit(preview, "choice-2", **renewed)
        self.assertIsNotNone(self.inspect(**renewed)["pending_attempt_id"])
        self.assert_settled_reconciliation(receipt, "CN_SCREENING_SUPERSEDED", **renewed)

    def test_reconcile_current_prepare_with_pending_renewal_and_no_rate(self):
        self.rate()
        receipt = self.commit(self.preview())
        renewed = self.renew(False)
        self.denied("CN_RATE_UNKNOWN", self.preview, **renewed)
        self.assert_settled_reconciliation(receipt, "CN_SCREENING_SUPERSEDED", **renewed)

    def test_reconcile_pending_defer_once_after_expiry(self):
        preview = self.preview("defer")
        append = cn.JournalStore._append

        def interrupt(store, history, now, stamp, kind, payload):
            if kind == "RESULT":
                raise RuntimeError("after effect")
            return append(store, history, now, stamp, kind, payload)

        with patch.object(cn.JournalStore, "_append", interrupt):
            with self.assertRaisesRegex(RuntimeError, "after effect"):
                self.commit(preview)
        pending = self.inspect()["pending_attempt_id"]
        self.assertIsNotNone(pending)
        resolved = self.call(cn.reconcile_cn_choice, pending, **self.custody(now=research.EXPIRY))
        self.assertEqual(resolved["status"], "SETTLED")
        self.assertTrue(resolved["created"])
        self.assertEqual(resolved["block"], "CN_CURRENT_DEFER")
        view = self.inspect(now=research.EXPIRY)
        self.assertIsNone(view["pending_attempt_id"])
        self.assertEqual([entry["attempt_id"] for entry in view["history"]], [pending])
        self.assert_settled_reconciliation(resolved, "CN_CURRENT_DEFER", now=research.EXPIRY)

    def test_proven_effect_recovers_once_after_expiry(self):
        self.rate()
        preview = self.preview()
        append = cn.JournalStore._append
        def interrupt(store, history, now, stamp, kind, payload):
            if kind == "RESULT":
                raise RuntimeError("after effect")
            return append(store, history, now, stamp, kind, payload)

        with patch.object(cn.JournalStore, "_append", interrupt):
            with self.assertRaisesRegex(RuntimeError, "after effect"):
                self.commit(preview)
        pending = self.inspect()["pending_attempt_id"]
        self.assertFalse(self.inspect()["reuse_allowed"])
        resolved = self.call(cn.reconcile_cn_choice, pending, **self.custody(now=research.EXPIRY))
        self.assertTrue(resolved["created"])
        self.assertEqual(resolved["block"], "CN_SCREENING_EXPIRED")
        current = self.call(cn.reconcile_cn_choice, pending, **self.custody(now=research.EXPIRY))
        self.assertFalse(current["created"])
        self.assertEqual(resolved["receipt_bytes"], current["receipt_bytes"])
        self.assertFalse(self.inspect(now=research.EXPIRY)["reuse_allowed"])
        path, = (self.fixture.profile / "m3-cn-choice").iterdir()
        path.write_bytes(path.read_bytes() + b" ")
        self.denied("M3_CORRUPT_HISTORY", self.call, cn.reconcile_cn_choice, pending,
                    **self.custody(now=research.EXPIRY))


def run(mode):
    global ROOT, cn, ATTRIBUTION
    assert sys.flags.utf8_mode and sys.dont_write_bytecode
    ATTRIBUTION = mode != "attribution-disabled"
    sys.addaudithook(audit)
    with TemporaryDirectory(prefix="a5cn-", dir="C:/tmp") as tmp:
        ROOT = research.ROOT = Path(tmp).resolve(strict=True)
        assert len(str(ROOT)) <= 25
        print(f"DISPOSABLE_ROOT {ROOT}", flush=True)
        with traced(startup=True):
            import workflow_m3_cn_choice as cn
        if mode == "normal":
            suite = unittest.defaultTestLoader.loadTestsFromTestCase(VerifyChoice)
            result = unittest.TextTestRunner(verbosity=2).run(suite)
            assert result.wasSuccessful() and not result.skipped
            assert PUBLIC | {"<module>"} <= CALLS and not HITS, (CALLS, HITS)
            print(f"OPTION_A runtime_entrypoints={len(PUBLIC)} runtime_hits=0")
        else:
            case = VerifyChoice()
            try:
                case.setUp()
                case.rate()
                original = cn.read_cn_research

                def delegated(*args, **kwargs):
                    Path(__file__).read_bytes()
                    return original(*args, **kwargs)

                with patch.object(cn, "read_cn_research", delegated):
                    try:
                        case.preview()
                    except AssertionError as error:
                        assert HITS == ["forbidden indirect filesystem access"], error
                        print("OPTION_A seeded_indirect_open_denied=1")
                        return 0
                    print("Indirect read missed when attribution was disabled", file=sys.stderr)
                    return 1
            finally:
                case.doCleanups()
    assert not ROOT.exists()
    return 0


if __name__ == "__main__":
    if len(sys.argv) == 2:
        sys.exit(run(sys.argv[1]))
    static_scan()
    for mode, expected in (("normal", 0), ("seed", 0), ("attribution-disabled", 1)):
        result = subprocess.run([sys.executable, "-B", "-X", "utf8", __file__, mode],
                                capture_output=True, text=True, encoding="utf-8", timeout=240)
        print(result.stdout, end="")
        print(result.stderr, end="", file=sys.stderr)
        assert result.returncode == expected, (mode, result.returncode)
        if mode == "attribution-disabled":
            assert "Indirect read missed" in result.stderr
            print("OPTION_A attribution_disabled_child_exit=1")
