"""Offline acceptance checks for the M1 research-to-screening adapter."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "tools/dt-client-poster-mvp"))


class ResearchScreeningTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import m1_evidence_pair as fixture
        import workflow_competitor_supplier as supplier
        import workflow_m1_research_screening as adapter

        cls.fixture = fixture
        cls.supplier = supplier
        cls.adapter = adapter

    def setUp(self):
        tmp = TemporaryDirectory(prefix="m1-s-", dir=HERE)
        self.addCleanup(tmp.cleanup)
        self.workspace = Path(tmp.name)
        self.records = {
            row["task_id"]: (row, self.fixture.predecessor_pin(row))
            for row in self.fixture.predecessors()
        }

    def research(self, revision, *, omit_supply=False):
        fixture, supplier = self.fixture, self.supplier
        request = fixture.research_input(revision)
        if omit_supply:
            request["suppliers"] = [row for row in request["suppliers"] if row["candidate_id"] != "clip"]

        def load(task_id, site, tool):
            result, pin = self.records[task_id]
            self.assertEqual((result["task_id"], result["site"], result["tool_id"]), (task_id, site, tool))
            return result, pin

        task_id = fixture.RESEARCH_TASKS[revision - 1]
        folder = self.workspace / task_id
        folder.mkdir()
        _, paths = supplier.run_workflow(
            ROOT, "PH", supplier.TOOL, request, folder, (), None,
            linked=supplier.bind("PH", request, load),
        )
        files = {kind: path.read_bytes() for kind, path in paths.items()}
        pin = fixture.artifact_pin(task_id, files["json"], files["receipt"])
        self.records[task_id] = (json.loads(files["json"]), pin)
        return files, pin

    def screen(self, revision, *, request=None, site="PH", artifacts=None):
        if request is None:
            request = self.fixture.selection_input(revision)
        files, pin = artifacts if artifacts is not None else self.research(revision)
        folder = self.workspace / "screening"
        folder.mkdir(exist_ok=True)
        result, paths = self.adapter.run_workflow(
            ROOT, site, request, folder, research_files=files, research_pin=pin,
        )
        self.assertEqual(json.loads(paths["json"].read_bytes()), result)
        self.assertEqual(json.loads(paths["receipt"].read_bytes())["upstream"], {"research": pin})
        self.assertFalse(result["execution_authorized"])
        return result

    def assert_not_created(self):
        self.assertEqual(list((self.workspace / "screening").iterdir()), [])

    def test_pass_1_qualifies_exact_current_a_grade_supply(self):
        files, pin = self.research(1)
        exact = json.loads(files["json"])["products"][0]
        self.assertEqual({row["grade"] for row in exact["suppliers"]}, {"A_SYNTHETIC_EXACT_SKU"})
        result = self.screen(1, artifacts=(files, pin))
        row = result["candidates"][0]
        self.assertEqual((row["match_state"], row["state"]), ("EXACT_SKU", "READY_FOR_OFFLINE_TRIAL_REVIEW"))
        self.assertTrue(row["source_current"])
        self.assertEqual({gate["review_state"] for gate in row["gates"].values()}, {"CLEARED_FIXTURE"})
        self.assertEqual(result["ranking"], [{"score": 30, "identities": [list(self.fixture.EXACT)]}])

    def test_near_is_reference_even_with_complete_screening_evidence(self):
        request = self.fixture.selection_input(1)
        candidate = request["candidates"][0]
        candidate["identity"] = list(self.fixture.NEAR)
        for observation in candidate["evidence"].values():
            observation["identity"] = list(self.fixture.NEAR)
        result = self.screen(1, request=request)
        self.assertEqual(result["candidates"][0]["state"], "NEAR_REFERENCE_ONLY")
        self.assertEqual(result["ranking"], [])

    def test_missing_a_grade_supply_fails_before_writing(self):
        with self.assertRaisesRegex(self.adapter.WorkflowError, "requires A-grade"):
            self.screen(1, artifacts=self.research(1, omit_supply=True))
        self.assert_not_created()

    def test_missing_gate_source_stays_pending(self):
        request = self.fixture.selection_input(1)
        candidate = request["candidates"][0]
        candidate["evidence"].pop(candidate["boolean_gates"]["unstable_supply"]["evidence_id"])
        result = self.screen(1, request=request)
        self.assertEqual(result["candidates"][0]["gates"]["unstable_supply"]["review_state"], "PENDING")
        self.assert_pending(result)

    def test_expired_research_stays_pending_at_validity_boundary(self):
        request = self.fixture.selection_input(1)
        request["as_of"] = self.fixture.REVIEW_AT
        result = self.screen(1, request=request)
        self.assertFalse(result["candidates"][0]["source_current"])
        self.assert_pending(result)

    def test_unresolved_supply_conflict_stays_pending(self):
        request = self.fixture.selection_input(1)
        candidate = request["candidates"][0]
        candidate["evidence"]["supply-conflict"] = self.fixture.observation(
            "supply-conflict", "The merchant disputes the synthetic commitment.",
        )
        candidate["counterevidence"].append({
            "against": "unstable_supply", "evidence_id": "supply-conflict",
            "reason": "Supply commitment is disputed.", "resolution": None, "resolution_evidence_id": None,
        })
        result = self.screen(1, request=request)
        gate = result["candidates"][0]["gates"]["unstable_supply"]
        self.assertEqual(gate["review_state"], "PENDING_CONFLICT")
        self.assert_pending(result)

    def assert_pending(self, result):
        self.assertEqual(result["candidates"][0]["state"], "PENDING_EVIDENCE")
        self.assertEqual(result["ranking"], [])

    def test_pass_2_sourced_unstable_supply_overrides_high_ratings(self):
        _, previous_pin = self.research(1)
        files, pin = self.research(2)
        research = json.loads(files["json"])
        self.assertEqual(research["previous_research_task_id"], previous_pin["task_id"])
        self.assertNotEqual(pin["result_sha256"], previous_pin["result_sha256"])
        result = self.screen(2, artifacts=(files, pin))
        row = result["candidates"][0]
        self.assertEqual(sum(dimension["rating"] for dimension in row["dimensions"].values()), 30)
        self.assertEqual((row["match_state"], row["state"]), ("EXACT_SKU", "ELIMINATE_RED_LINE"))
        self.assertEqual(row["hit_gates"], ["unstable_supply"])
        self.assertIn(row["gates"]["unstable_supply"]["evidence_id"], row["evidence"])
        self.assertIsNone(row["score"])
        self.assertEqual(result["ranking"], [])

    def test_missing_a_grade_supply_does_not_hide_sourced_red_line(self):
        self.research(1)
        result = self.screen(2, artifacts=self.research(2, omit_supply=True))
        self.assertEqual(result["candidates"][0]["state"], "ELIMINATE_RED_LINE")
        self.assertEqual(result["ranking"], [])

    def test_wrong_shop_fails_even_with_same_product_and_sku(self):
        request = self.fixture.selection_input(1)
        candidate = request["candidates"][0]
        candidate["identity"][0] = "SYN-unrelated-shop"
        for observation in candidate["evidence"].values():
            observation["identity"] = candidate["identity"][:]
        with self.assertRaisesRegex(ValueError, "候选商家"):
            self.screen(1, request=request)
        self.assert_not_created()

    def test_cn_site_fails(self):
        with self.assertRaisesRegex(self.adapter.WorkflowError, "requires PH"):
            self.screen(1, site="CN")
        self.assert_not_created()

    def test_altered_artifact_bytes_fail_even_if_json_is_unchanged(self):
        files, pin = self.research(1)
        for kind in files:
            with self.subTest(artifact=kind):
                with self.assertRaisesRegex(self.adapter.WorkflowError, "failed verification"):
                    self.screen(1, artifacts=({**files, kind: files[kind] + b"\n"}, pin))
                self.assert_not_created()


def main():
    if not sys.dont_write_bytecode or not sys.flags.utf8_mode:
        raise SystemExit("Run with python -B -X utf8.")
    attempts = []

    def block_external(event, _args):
        if event.startswith("socket.") or event in {"subprocess.Popen", "os.system", "os.startfile"}:
            attempts.append(event)
            raise AssertionError(f"Unexpected external call: {event}")

    sys.addaudithook(block_external)
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(ResearchScreeningTest)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    caches = sum(path.is_dir() for path in ROOT.rglob("__pycache__"))
    print(f"__pycache__ directories={caches} egress attempts={len(attempts)}")
    return 0 if result.wasSuccessful() and not caches and not attempts else 1


if __name__ == "__main__":
    raise SystemExit(main())
