"""Verify the M1 evidence pair with the existing local workflows."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT / "tools/dt-client-poster-mvp")]


class EvidencePairTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import m1_evidence_pair as fixture
        import workflow_competitor_supplier as supplier
        import workflow_selection_screen as selection

        cls.fixture = fixture
        cls.supplier = supplier
        cls.selection = selection

    def test_matched_weeks_require_all_three_windows(self):
        fixture, supplier = self.fixture, self.supplier
        research = fixture.research_input(1)
        cutoff = supplier.validate("PH", research)
        full = supplier.trend_for(fixture.EXACT, research, cutoff, fixture.WINDOW_END)
        self.assertEqual(full["state"], "MATCHED_RISING_SAMPLE")
        self.assertEqual([row["same_basis_settled_units"] for row in full["selected_windows"]], [10, 15, 21])
        self.assertEqual(full["deltas_units"], [5, 6])
        self.assertFalse(full["business_trend_confirmed"])

        for omitted in range(3):
            with self.subTest(omitted=omitted):
                partial = {**research, "series": research["series"][:omitted] + research["series"][omitted + 1:]}
                gap = supplier.trend_for(fixture.EXACT, partial, cutoff, fixture.WINDOW_END)
                self.assertEqual(gap["state"], "INSUFFICIENT_MATCHED_WINDOWS")
                self.assertEqual(len(gap["selected_windows"]), 2)
                self.assertEqual(gap["deltas_units"], [])

    def test_research_revisions_separate_matches_and_bind_selection_inputs(self):
        fixture, supplier, selection = self.fixture, self.supplier, self.selection
        records = {
            row["task_id"]: (row, fixture.predecessor_pin(row))
            for row in fixture.predecessors()
        }

        def load(task_id, site, tool):
            row, pin = records[task_id]
            self.assertEqual((row["task_id"], row["site"], row["tool_id"]), (task_id, site, tool))
            return row, pin

        result_hashes = []
        with TemporaryDirectory(prefix="m1-e-", dir=HERE) as tmp:
            for revision, task_id in enumerate(fixture.RESEARCH_TASKS, start=1):
                with self.subTest(revision=revision):
                    research = fixture.research_input(revision)
                    linked = supplier.bind("PH", research, load)
                    folder = Path(tmp) / task_id
                    folder.mkdir()
                    result, paths = supplier.run_workflow(
                        ROOT, "PH", supplier.TOOL, research, folder, (), None, linked=linked,
                    )
                    saved = {kind: path.read_bytes() for kind, path in paths.items()}
                    pin = fixture.artifact_pin(task_id, saved["json"], saved["receipt"])
                    supplier.verify_saved({
                        "id": task_id, "site": "PH", "result": result, "local_files": supplier.FILES,
                        "source": {"tool_id": supplier.TOOL, "supplier_pins": linked[1]},
                    }, saved)
                    records[task_id] = (json.loads(saved["json"]), pin)
                    result_hashes.append(pin["result_sha256"])

                    self.assertEqual(result["revision"], revision)
                    self.assertEqual(result["previous_research_task_id"], research["previous_task_id"])
                    self.assertEqual(result["state"], "RESEARCH_RECORDED")
                    self.assertFalse(result["provider_called"])
                    self.assertFalse(result["outreach_authorized"])

                    products = {tuple(row["identity"]): row for row in result["products"]}
                    exact, near = products[fixture.EXACT], products[fixture.NEAR]
                    self.assertEqual(exact["match"], "EXACT_PRODUCT")
                    self.assertIs(exact["exact_sku"], True)
                    self.assertEqual(exact["trend"]["state"], "MATCHED_RISING_SAMPLE")
                    self.assertEqual(
                        {row["listing_id"]: row["grade"] for row in exact["suppliers"]},
                        {"exact-listing": "A_SYNTHETIC_EXACT_SKU", "duplicate-listing": "A_SYNTHETIC_EXACT_SKU"},
                    )
                    self.assertEqual(near["match"], "NEAR_SAME_USE")
                    self.assertIs(near["exact_sku"], False)
                    self.assertEqual(near["supplier_role"], "REFERENCE_ONLY")
                    self.assertEqual(
                        {row["listing_id"]: row["grade"] for row in near["suppliers"]},
                        {"near-listing": "B_NEAR_QUOTE_REFERENCE"},
                    )
                    self.assertEqual(result["distinct_merchant_count"], 2)
                    self.assertEqual(result["supplier_repeat_rows_skipped_in_count"], 1)
                    self.assertEqual(
                        {row["key"]: (row["appearances"], row["listing_ids"]) for row in result["merchant_groups"]},
                        {"SYN-clip-business": (2, ["duplicate-listing", "exact-listing"]),
                         "SYN-sleeve-business": (1, ["near-listing"])},
                    )

                    screen = fixture.selection_input(revision)
                    self.assertEqual(selection.bind("PH", selection.TOOL, screen, load), ({"research": pin}, result))
                    candidate = screen["candidates"][0]
                    supply_gate = candidate["boolean_gates"]["unstable_supply"]
                    self.assertIs(supply_gate["hit"], revision == 2)
                    self.assertEqual(candidate["evidence"][supply_gate["evidence_id"]]["captured_at"],
                                     research["evaluated_at"])

        self.assertEqual(len(set(result_hashes)), 2)


def main():
    if not sys.dont_write_bytecode:
        raise SystemExit("Run with python -B -X utf8.")

    attempts = []

    def block_external(event, _args):
        if event.startswith("socket.") or event in {"subprocess.Popen", "os.system", "os.startfile"}:
            attempts.append(event)
            raise AssertionError(f"Unexpected external call: {event}")

    # Include the workflow imports in the offline check.
    sys.addaudithook(block_external)
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(EvidencePairTest)
    outcome = unittest.TextTestRunner(verbosity=2).run(suite)
    caches = sum(1 for path in ROOT.rglob("__pycache__") if path.is_dir())
    print(f"__pycache__ directories={caches} external call attempts={len(attempts)}")
    if outcome.wasSuccessful() and not caches and not attempts:
        print("MATCHED_RISING_SAMPLE=10/15/21 INSUFFICIENT_MATCHED_WINDOWS=any one omitted")
        print("merchant listings: exact=2 near=1 distinct merchants=2 duplicate rows=1")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
