"""Verify the offline M2 current and historical binding contract."""

from datetime import timedelta
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


EGRESS = []


def block_egress(event, _args):
    if event.startswith("socket.") or event in {"subprocess.Popen", "os.system", "os.startfile"}:
        EGRESS.append(event)
        raise AssertionError(f"Unexpected I/O: {event}")


if __name__ == "__main__":
    sys.addaudithook(block_egress)

from m2_case import CASE, EXPIRES, FIRST, LATER, M2Case, SELLER, m1
from server import Workbench
from verify_m1_draft_route import ACTIVE_WRITES, record_writes, snapshot
from workflow_lead_weekly import encode
from workflow_m1_decision import STOP
from workflow_m1_seller_mapping import CONTEXT, LINK, PH, digest, publish
from workflow_m2_context import BindingError, inspect_binding, require_active_binding


class M2ContextTest(unittest.TestCase):
    def case(self):
        profile = self.enterContext(TemporaryDirectory(prefix="dt-m2-context-"))
        case = M2Case(profile)
        self.addCleanup(case.close)
        return case

    def rejected(self, case, screening, reason, *, error_code=None, **kwargs):
        before = case.artifact_hashes()
        result = inspect_binding(case.app, screening, **kwargs)
        self.assertEqual(result["reason"], reason)
        self.assertIs(result["eligible"], False)
        self.assertIs(result["can_reuse"], False)
        self.assertIsNone(result["binding"])
        self.assert_error(case.app, screening, error_code or reason, **kwargs)
        self.assertEqual(case.artifact_hashes(), before)
        return result

    def assert_error(self, app, screening, code, *, entrypoint=require_active_binding, **kwargs):
        with self.assertRaises(BindingError) as raised:
            entrypoint(app, screening, **kwargs)
        self.assertEqual(raised.exception.code, code)

    def assert_read_errors(self, app, screening, code, **kwargs):
        for entrypoint in (inspect_binding, require_active_binding):
            with self.subTest(entrypoint=entrypoint.__name__):
                self.assert_error(app, screening, code, entrypoint=entrypoint, **kwargs)

    def test_unconfigured_workspace_rejects_without_writes(self):
        profile = Path(self.enterContext(TemporaryDirectory(prefix="dt-m2-unconfigured-"))).resolve()
        app = Workbench(profile, m1.ROOT, None, None, m1_clock=lambda: FIRST)
        self.addCleanup(app.executor.shutdown)
        self.assertFalse((profile / CONTEXT).exists())
        writes = []
        with patch.dict(ACTIVE_WRITES, {profile: writes}):
            self.assert_read_errors(app, "a" * 32, "M1_WORKSPACE_REQUIRED")
        self.assertEqual(writes, [])
        self.assertFalse((profile / CONTEXT).exists())

    def test_predecision_rollback_and_expired_no_decision(self):
        case = self.case()
        before = case.artifact_hashes()
        link = json.loads((case.app.tasks_dir / case.first / LINK).read_bytes())
        rollback = (m1.decision.stamp(link["cutoff"]) - timedelta(seconds=1)).isoformat()
        self.assert_read_errors(case.app, case.first, "CLOCK_ROLLBACK", now=rollback)
        expired = self.rejected(case, case.first, "NO_DECISION", now=EXPIRES)
        self.assertIs(expired["fresh"], False)
        self.assertIsNone(expired["current_decision_id"])
        self.assertEqual(expired["drafts"], [])
        self.assertEqual(case.artifact_hashes(), before)

    def test_malformed_screening_and_decision_ids(self):
        case = self.case()
        before = case.artifact_hashes()
        for invalid in ("", "not-hex", "a" * 31, "A" * 32, 42):
            with self.subTest(invalid=invalid):
                self.assert_read_errors(case.app, invalid, "INVALID_EVIDENCE")
                self.assert_read_errors(case.app, case.first, "INVALID_EVIDENCE", decision_id=invalid)
        self.assertEqual(case.artifact_hashes(), before)

    def test_optional_clock_sample_for_both_entrypoints(self):
        case = self.case()
        record = case.decide(case.first)
        case.save_draft(case.first, record)
        before = case.artifact_hashes()

        def clock():
            self.assertTrue(case.app.gate._is_owned())
            return FIRST

        for entrypoint in (inspect_binding, require_active_binding):
            with self.subTest(entrypoint=entrypoint.__name__):
                with patch.object(case.app, "m1_clock", side_effect=clock) as sample:
                    implicit = entrypoint(case.app, case.first, decision_id=record["decision_id"])
                    sample.assert_called_once_with()
                    sample.reset_mock()
                    with case.app.gate:
                        explicit = entrypoint(case.app, case.first, decision_id=record["decision_id"], now=FIRST)
                    sample.assert_not_called()
                self.assertEqual(explicit, implicit)
        self.assertEqual(case.artifact_hashes(), before)

    def test_canonical_case_restart_and_expired_stop_history(self):
        observations = []
        for _ in range(2):
            case = self.case()
            self.rejected(case, case.first, "NO_DECISION")
            record = case.decide(case.first)
            self.rejected(case, case.first, "MISSING_DRAFT")
            case.save_draft(case.first, record)
            before = case.artifact_hashes()

            with patch.object(case.app.m1_draft.store, "reuse", wraps=case.app.m1_draft.store.reuse) as reuse:
                binding = require_active_binding(case.app, case.first)
                reuse.assert_called_once_with(CASE, record["decision_id"], mode="offline", now=FIRST)
            self.assertEqual(case.artifact_hashes(), before)
            self.assertEqual(binding["seller_identity"], SELLER)
            self.assertEqual(binding["workspace_id"], SELLER["workspace_id"])
            self.assertEqual(binding["loop_product_id"], CASE)
            self.assertEqual(binding["screening"], case.first)
            for key in ("decision_id", "decision_revision", "mapping_revision", "source_task_ids", "result_sha256"):
                self.assertEqual(binding[key], record[key])
            self.assertEqual(binding["dossier_version"], 1)
            decision_file, = case.app.tasks_dir.glob("*/m1-decision-000000000001.json")
            draft_file = case.app.tasks_dir / binding["draft_task_id"] / m1.listing.FILES["json"]
            self.assertEqual(binding["decision_sha256"], digest(decision_file.read_bytes()))
            self.assertEqual(binding["draft_sha256"], digest(draft_file.read_bytes()))
            sources = {ref: digest(case.app.m1_draft._source_path(ref).read_bytes())
                       for ref in binding["seller_source_sha256"]}
            self.assertEqual(binding["seller_source_sha256"], sources)
            self.assertEqual(len(sources), 2)

            case.close()
            case.open()
            self.assertEqual(require_active_binding(case.app, case.first), binding)
            second = case.successor(stop=True)
            self.rejected(case, second, STOP, decision_id=record["decision_id"])
            stop = case.app.record_m1_system_stop(
                second, parent_decision_id=record["decision_id"], idempotency_key="m2-stop",
                reason="The later synthetic observation withdrew supply.",
            )[0]
            case.close()
            case.open()
            stopped = inspect_binding(case.app, second)
            self.assertEqual(stopped["current_decision_id"], stop["decision_id"])
            self.assertEqual(stopped["drafts"], [{**binding, "draft_state": "HISTORICAL", "reuse_allowed": False}])
            self.rejected(case, second, STOP, decision_id=stop["decision_id"])
            self.rejected(case, second, "HISTORICAL", decision_id=record["decision_id"])
            case.now = EXPIRES
            self.assertIs(stopped["fresh"], True)
            self.assertEqual(inspect_binding(case.app, second), {**stopped, "fresh": False})
            self.rejected(case, second, STOP)
            self.rejected(case, second, "HISTORICAL", decision_id=record["decision_id"])
            self.assert_read_errors(case.app, case.first, "SUPERSEDED_SCREENING")
            after = case.artifact_hashes()
            self.assertEqual({path: after[path] for path in before}, before)
            observations.append(encode({"first": binding, "second": stopped, "artifacts": after}))

        self.assertEqual(observations[0], observations[1])
        print(json.dumps({"canonical_sha256": [digest(raw) for raw in observations],
                          "old_artifacts_unchanged": True}, sort_keys=True), flush=True)

    def test_defer_supersession_and_foreign_decision(self):
        case = self.case()
        prepared = case.decide(case.first)
        case.save_draft(case.first, prepared)
        deferred = case.decide(case.first, choice="defer", parent=prepared["decision_id"], key="m2-defer")
        self.rejected(case, case.first, "INELIGIBLE_DECISION", decision_id=deferred["decision_id"])
        self.rejected(case, case.first, "HISTORICAL", decision_id=prepared["decision_id"])
        expired = self.rejected(case, case.first, "INELIGIBLE_DECISION",
                                decision_id=deferred["decision_id"], now=EXPIRES)
        self.assertIs(expired["fresh"], False)
        self.assert_read_errors(case.app, case.first, "NONMEMBER_DECISION", decision_id="f" * 32)
        self.assert_read_errors(case.app, "f" * 32, "FOREIGN_BINDING")

    def test_foreign_workspace_cannot_reuse_the_same_seller_case(self):
        case = self.case()
        record = case.decide(case.first)
        case.save_draft(case.first, record)
        foreign = Path(self.enterContext(TemporaryDirectory(prefix="dt-m2-foreign-"))).resolve()
        publish(foreign / CONTEXT, encode({
            **PH, "workspace_id": "WS-PH-FOREIGN", "seller_shop": SELLER["seller_shop"],
            "source_ref": "SYN-foreign-profile", "execution_authorized": False,
        }))
        other = type(case.app)(foreign, m1.ROOT, None, None, m1_clock=lambda: FIRST)
        self.addCleanup(other.executor.shutdown)
        writes = []
        with patch.dict(ACTIVE_WRITES, {foreign: writes}):
            self.assert_read_errors(other, case.first, "FOREIGN_BINDING", decision_id=record["decision_id"])

        copied_link = other.tasks_dir / case.first / LINK
        publish(copied_link, (case.app.tasks_dir / case.first / LINK).read_bytes())
        before = snapshot(foreign)
        with patch.dict(ACTIVE_WRITES, {foreign: writes}):
            self.assert_read_errors(other, case.first, "FOREIGN_BINDING", decision_id=record["decision_id"])
        self.assertEqual(writes, [])
        self.assertEqual(snapshot(foreign), before)

    def test_competing_screening_claim_fails_without_writes(self):
        case = self.case()
        record = case.decide(case.first)
        case.save_draft(case.first, record)
        self.assertEqual(require_active_binding(case.app, case.first)["decision_id"], record["decision_id"])

        mapping = case.app.m1
        link, _ = mapping._read_link(case.first)
        competing_screen, competing_pin = mapping._screening(case._screening(2))
        competing_claim = {**link, "screening": competing_pin, "cutoff": competing_screen["as_of"],
                           "research": competing_screen["upstream"]["research"]}
        mapping._claim(link).write_bytes(encode(competing_claim))

        before = case.artifact_hashes()
        writes = []
        with patch.dict(ACTIVE_WRITES, {case.profile: writes}):
            self.assert_read_errors(case.app, case.first, "FOREIGN_BINDING", decision_id=record["decision_id"])
        self.assertEqual(writes, [])
        self.assertEqual(case.artifact_hashes(), before)

    def test_renewal_requires_matching_decision_and_new_saved_draft(self):
        case = self.case()
        prepared = case.decide(case.first)
        case.save_draft(case.first, prepared)
        second = case.successor()
        self.rejected(case, second, "RENEWAL_PENDING")
        historical, = inspect_binding(case.app, second)["drafts"]
        self.assertEqual((historical["draft_state"], historical["reuse_allowed"]), ("HISTORICAL", False))
        expired = self.rejected(case, second, "RENEWAL_PENDING", now=EXPIRES)
        self.assertIs(expired["fresh"], False)
        self.assertEqual(expired["drafts"], [historical])
        self.assert_read_errors(case.app, case.first, "SUPERSEDED_SCREENING")
        renewed = case.decide(second, parent=prepared["decision_id"], key="m2-renew")
        self.rejected(case, second, "MISSING_DRAFT")
        case.save_draft(second, renewed)
        self.assertEqual(require_active_binding(case.app, second)["decision_id"], renewed["decision_id"])

    def test_expiry_and_rollback_fail_closed(self):
        case = self.case()
        case.now = LATER
        prepared = case.decide(case.first)
        self.rejected(case, case.first, "MISSING_DRAFT")
        expired = self.rejected(case, case.first, "HISTORICAL", error_code="EXPIRED_EVIDENCE", now=EXPIRES)
        self.assertIs(expired["fresh"], False)
        self.assertEqual(expired["drafts"], [])
        case.save_draft(case.first, prepared)
        case.now = FIRST  # Still at the link cutoff, but before the recorded decision.
        self.assert_read_errors(case.app, case.first, "CLOCK_ROLLBACK")
        case.now = EXPIRES
        expired = self.rejected(case, case.first, "HISTORICAL", error_code="EXPIRED_EVIDENCE")
        self.assertIs(expired["fresh"], False)
        self.assert_error(case.app, case.first, "EXPIRED_EVIDENCE", decision_id=prepared["decision_id"])
        draft, = expired["drafts"]
        self.assertEqual((draft["draft_state"], draft["reuse_allowed"]), ("HISTORICAL", False))

    def test_corrupt_historical_draft_fails_closed(self):
        case = self.case()
        record = case.decide(case.first)
        case.save_draft(case.first, record)
        pins = require_active_binding(case.app, case.first)
        second = case.successor(stop=True)
        case.now = EXPIRES
        historical, = inspect_binding(case.app, second)["drafts"]
        self.assertEqual((historical["draft_state"], historical["draft_task_id"]),
                         ("HISTORICAL", pins["draft_task_id"]))
        path = case.app.tasks_dir / pins["draft_task_id"] / m1.listing.FILES["report"]
        path.write_bytes(path.read_bytes() + b"\n")
        before = case.artifact_hashes()
        writes = []
        with patch.dict(ACTIVE_WRITES, {case.profile: writes}):
            self.assert_read_errors(case.app, second, "INVALID_EVIDENCE")
        self.assertEqual(writes, [])
        self.assertEqual(case.artifact_hashes(), before)


def main():
    if not sys.dont_write_bytecode or not sys.flags.utf8_mode:
        raise SystemExit("Run with python -B -X utf8.")
    sys.addaudithook(record_writes)
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(M2ContextTest)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    caches = sum(path.is_dir() for path in Path(m1.ROOT).rglob("__pycache__"))
    print(json.dumps({"tests": result.testsRun, "__pycache__": caches, "outbound_network_calls": len(EGRESS)},
                     sort_keys=True), flush=True)
    return int(not result.wasSuccessful() or bool(caches or EGRESS))


if __name__ == "__main__":
    raise SystemExit(main())
