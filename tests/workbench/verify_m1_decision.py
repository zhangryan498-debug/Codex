"""Offline acceptance checks for the M1 local decision writer and reader."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "tools/dt-client-poster-mvp"))

import m1_evidence_pair as fixtures
import workflow_competitor_supplier as supplier
from workflow_lead_weekly import encode
import workflow_m1_decision as decision
import workflow_m1_research_screening as adapter
import workflow_ph_listing_library as listing
import workflow_selection_screen as selection


MAPPING, DOSSIER = "5" * 32, "a" * 32
RESEARCH = (*fixtures.RESEARCH_TASKS, "8" * 32, "9" * 32)
SCREENING = ("6" * 32, "7" * 32, "d" * 32, "e" * 32)
WORKSPACE, SHOP = "SYN-workspace", "SYN-seller-shop"
FIRST, LATER = fixtures.CUTOFFS
FOLLOW_UP = "2026-12-13T12:00:00+08:00"
FINAL = "2026-12-14T08:00:00+08:00"


class DecisionTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="m1-d-", dir=HERE)
        self.addCleanup(temp.cleanup)
        self.tasks = Path(temp.name) / "tasks"
        self.tasks.mkdir()
        self.store = self.reader()
        self.predecessors = {row["task_id"]: (row, fixtures.predecessor_pin(row))
                             for row in fixtures.predecessors()}

    def reader(self, workspace=WORKSPACE, shop=SHOP):
        return decision.DecisionStore(self.tasks, workspace_id=workspace, seller_shop=shop)

    def paths(self):
        return sorted(self.tasks.glob("*/m1-decision-*.json"))

    def evidence(self, revision=1, *, unknown=False, quote_changes=None, cutoff=None,
                 supply_cleared_at=None, claim_cleared_at=None, additional_stop=False):
        def load(ident, site, tool):
            result, pin = self.predecessors[ident]
            self.assertEqual((result["site"], result["tool_id"]), (site, tool))
            return result, pin

        research_id = RESEARCH[revision - 1]
        request = fixtures.research_input(min(revision, 2))
        if cutoff:
            request.update(revision=revision, previous_task_id=RESEARCH[revision - 2], evaluated_at=cutoff)
        folder = self.tasks / research_id
        folder.mkdir()
        result, paths = supplier.run_workflow(
            ROOT, "PH", supplier.TOOL, request, folder, (), None,
            linked=supplier.bind("PH", request, load),
        )
        if quote_changes:
            for row in result["products"][0]["suppliers"]:
                row["quote"].update(quote_changes)
            raw = encode(result)
            paths["json"].write_bytes(raw)
            paths["receipt"].write_bytes(encode(supplier.receipt(result, raw, paths["report"].read_bytes())))
        files = {kind: path.read_bytes() for kind, path in paths.items()}
        research_pin = fixtures.artifact_pin(research_id, files["json"], files["receipt"])
        self.predecessors[research_id] = (result, research_pin)

        screening_id = SCREENING[revision - 1]
        screen_folder = self.tasks / screening_id
        screen_folder.mkdir()
        screen = fixtures.selection_input(min(revision, 2))
        if cutoff:
            screen.update(as_of=cutoff, research_task_id=research_id, screening_id=f"SYN-m1-ph-screen-{revision}")
        if supply_cleared_at is not None:
            candidate = screen["candidates"][0]
            candidate["evidence"]["supply-clearance"] = fixtures.observation(
                "supply-clearance", "Synthetic merchant confirmed its supply commitment.", supply_cleared_at)
            candidate["boolean_gates"]["unstable_supply"] = {"hit": False, "evidence_id": "supply-clearance"}
            if additional_stop:
                candidate["evidence"]["claim-stop"] = fixtures.observation(
                    "claim-stop", "Synthetic listing has an unsupported claim.", cutoff)
                candidate["boolean_gates"]["unsupported_claim"] = {"hit": True, "evidence_id": "claim-stop"}
        if claim_cleared_at is not None:
            candidate = screen["candidates"][0]
            candidate["evidence"]["claim-clearance"] = fixtures.observation(
                "claim-clearance", "Synthetic listing claim was verified.", claim_cleared_at)
            candidate["boolean_gates"]["unsupported_claim"] = {"hit": False, "evidence_id": "claim-clearance"}
        if unknown:
            screen["candidates"][0]["boolean_gates"]["unstable_supply"] = {"hit": None, "evidence_id": None}
            screen["candidates"][0]["boolean_gates"]["unsupported_claim"] = {"hit": False, "evidence_id": None}
        _, paths = adapter.run_workflow(
            ROOT, "PH", screen, screen_folder, research_files=files, research_pin=research_pin,
        )
        return {
            "research": (research_id, research_pin["result_sha256"]),
            "screening": (screening_id, sha256(paths["json"].read_bytes()).hexdigest()),
        }

    def mapping(self, case, ident=MAPPING, *, change=None):
        shop, product, sku = fixtures.EXACT
        mapping = {
            **fixtures.PH_SCOPE, "task_id": ident, "tool_id": decision.MAPPING_TOOL,
            "loop_product_id": case, "mapping_revision": 1, "source_ref": "SYN-seller-catalogue-review",
            "observed_at": fixtures.CAPTURED_AT, "valid_until": fixtures.REVIEW_AT, "dossier_task_id": None,
            "research_identity": {"site": "PH", "observed_shop": shop, "product_id": product, "sku_id": sku},
            "seller_identity": {"workspace_id": WORKSPACE, "seller_shop": SHOP, "site": "PH",
                                "product_id": "SYN-seller-product", "sku_id": "SYN-seller-sku", "sku_revision": 4},
        }
        if change:
            change(mapping)
        folder = self.tasks / ident
        folder.mkdir(exist_ok=True)
        raw = encode(mapping)
        (folder / decision.MAPPING_FILE).write_bytes(raw)
        return ident, sha256(raw).hexdigest()

    def request(self, sources, *, case="clip-case", choice="prepare", key="intent-1", parent=None, cutoff=FIRST):
        return {
            "loop_product_id": case, "idempotency_key": key, "parent_decision_id": parent,
            "source_task_ids": {key: task for key, (task, _) in sources.items()},
            "result_sha256": {key: digest for key, (_, digest) in sources.items()},
            "cutoff": cutoff, "actor_choice": choice, "reason": "Recorded offline review and next action.",
        }

    def fresh_request(self, **evidence_options):
        return self.request({**self.evidence(**evidence_options), "mapping": self.mapping("clip-case")})

    def test_prepare_and_defer_are_independent_and_reopen(self):
        evidence = self.evidence()
        for choice, case, mapping_id in (("prepare", "clip-case", MAPPING), ("defer", "later-case", "b" * 32)):
            with self.subTest(choice=choice):
                request = self.request({**evidence, "mapping": self.mapping(case, mapping_id)},
                                       case=case, choice=choice)
                saved, created = self.store.save(request, now=FIRST)
                self.assertTrue(created)
                self.assertEqual(saved, self.reader().read_current(case, now=FIRST))
                for key in ("source_task_ids", "result_sha256", "cutoff", "reason"):
                    self.assertEqual(saved[key], request[key])
                self.assertEqual((saved["actor_choice"], saved["system_block"]), (choice, None))
                self.assertEqual((saved["decision_revision"], saved["sku_revision"]), (1, 4))
                self.assertEqual(saved["evidence_times"]["screening"]["observed_at"], FIRST)
                self.assertEqual(saved["research_identity"]["observed_shop"], fixtures.EXACT[0])
                self.assertEqual(saved["seller_identity"]["seller_shop"], SHOP)
                self.assertNotEqual(saved["research_identity"]["product_id"], saved["seller_identity"]["product_id"])
        self.assertEqual(len(self.paths()), 2)

    def test_wrong_workspace_seller_shop_observed_shop_or_site(self):
        source = self.evidence()
        for field, value in (("workspace_id", "OTHER"), ("seller_shop", "OTHER"), ("site", "CN")):
            with self.subTest(field=field):
                mapping = self.mapping("clip-case", change=lambda row: row["seller_identity"].update({field: value}))
                with self.assertRaises(decision.DecisionError):
                    self.store.save(self.request({**source, "mapping": mapping}), now=FIRST)
        mapping = self.mapping("clip-case", change=lambda row: row["research_identity"].update(observed_shop="OTHER"))
        with self.assertRaises(decision.DecisionError):
            self.store.save(self.request({**source, "mapping": mapping}), now=FIRST)
        self.assertEqual(self.paths(), [])

    def test_cross_workspace_and_shop_read_are_refused(self):
        request = self.fresh_request()
        self.store.save(request, now=FIRST)
        self.assertIsNone(self.reader(workspace="OTHER").read_current("clip-case", now=FIRST))
        with self.assertRaises(decision.DecisionError):
            self.reader(shop="OTHER").read_current("clip-case", now=FIRST)

    def test_digest_changes_fail_on_save_and_reload(self):
        request = self.fresh_request()
        bad = deepcopy(request)
        bad["result_sha256"]["research"] = "0" * 64
        with self.assertRaisesRegex(decision.DecisionError, "digest mismatch"):
            self.store.save(bad, now=FIRST)
        self.assertEqual(self.paths(), [])
        self.store.save(request, now=FIRST)
        result = self.tasks / SCREENING[0] / selection.FILES["json"]
        result.write_bytes(result.read_bytes() + b"\n")
        with self.assertRaisesRegex(decision.DecisionError, "digest mismatch"):
            self.reader().read_current("clip-case", now=FIRST)

    def test_quote_currency_moq_and_missing_facts(self):
        for invalid in ({"currency": "Php"}, {"currency": "CNY"}, {"moq": 0}, {"moq": -1}):
            with self.subTest(invalid=invalid):
                with TemporaryDirectory(dir=self.tasks.parent) as tmp:
                    original_tasks, original_store = self.tasks, self.store
                    self.tasks = Path(tmp).resolve()
                    self.store = self.reader()
                    try:
                        with self.assertRaises(decision.DecisionError):
                            self.store.save(self.fresh_request(quote_changes=invalid), now=FIRST)
                        self.assertEqual(self.paths(), [])
                    finally:
                        self.tasks, self.store = original_tasks, original_store
        request = self.fresh_request()
        for field in ("reason", "result_sha256", "actor_choice"):
            with self.subTest(field=field):
                with self.assertRaises(ValueError):
                    self.store.save({key: value for key, value in request.items() if key != field}, now=FIRST)
        invalid = self.mapping("clip-case", change=lambda row: row.pop("source_ref"))
        request["result_sha256"]["mapping"] = invalid[1]
        with self.assertRaises(decision.DecisionError):
            self.store.save(request, now=FIRST)
        self.assertEqual(self.paths(), [])

    def test_incomplete_exact_quote_cannot_prepare(self):
        with self.assertRaisesRegex(decision.DecisionError, "complete exact-SKU quote"):
            self.store.save(self.fresh_request(quote_changes={"moq": None}), now=FIRST)
        self.assertEqual(self.paths(), [])

    def test_unknown_survives_and_cannot_be_overridden_or_prepare(self):
        request = self.fresh_request(unknown=True)
        with self.assertRaisesRegex(decision.DecisionError, "ready screening"):
            self.store.save(request, now=FIRST)
        with self.assertRaises(ValueError):
            self.store.save({**request, "actor_choice": "defer", "boolean_gates": {"unstable_supply": False}}, now=FIRST)
        saved, _ = self.store.save({**request, "actor_choice": "defer"}, now=FIRST)
        self.assertIsNone(saved["boolean_gates"]["unstable_supply"])
        self.assertIsNone(saved["boolean_gates"]["unsupported_claim"])
        self.assertIsNone(self.reader().read_current("clip-case", now=FIRST)["boolean_gates"]["unstable_supply"])

    def test_retry_conflict_and_stale_parent_never_add_a_record(self):
        request = self.fresh_request()
        first, _ = self.store.save(request, now=FIRST)
        self.assertEqual(self.store.save(request, now=LATER), (first, False))
        with self.assertRaisesRegex(decision.DecisionConflict, "different request"):
            self.store.save({**request, "reason": "Changed feedback."}, now=FIRST)
        self.assertEqual(len(self.paths()), 1)
        with self.assertRaisesRegex(decision.DecisionConflict, "stale"):
            self.store.save({**request, "idempotency_key": "competing-intent"}, now=FIRST)
        self.assertEqual(self.reader().read_current("clip-case", now=FIRST), first)
        self.assertEqual(len(self.paths()), 1)

    def test_concurrent_children_claim_one_current_revision(self):
        request = self.fresh_request()
        first, _ = self.store.save(request, now=FIRST)
        barrier = Barrier(2)

        def save(key):
            barrier.wait(timeout=5)
            try:
                return self.reader().save({**request, "parent_decision_id": first["decision_id"],
                                           "idempotency_key": key, "actor_choice": "defer"}, now=FIRST)
            except decision.DecisionConflict:
                return None

        with ThreadPoolExecutor(2) as pool:
            pair = list(pool.map(save, ("child-a", "child-b")))
        self.assertEqual(sum(item is None for item in pair), 1)
        self.assertEqual(self.reader().read_current("clip-case", now=FIRST),
                         next(item[0] for item in pair if item is not None))
        self.assertEqual(len(self.paths()), 2)

    def test_pass_two_records_system_stop_and_preserves_first_bytes(self):
        first_request = self.fresh_request()
        first, _ = self.store.save(first_request, now=FIRST)
        first_path = self.paths()[0]
        original = first_path.read_bytes()
        sources = {**self.evidence(2), "mapping": (MAPPING, first["result_sha256"]["mapping"])}
        request = self.request(sources, choice=None, key="system-2", parent=first["decision_id"], cutoff=LATER)
        with self.assertRaisesRegex(decision.DecisionError, "mutually exclusive"):
            self.store.save({**request, "actor_choice": "defer"}, now=LATER)
        blocked, created = self.store.save(request, now=LATER)
        self.assertTrue(created)
        self.assertEqual((blocked["decision_revision"], blocked["sku_revision"]), (2, 4))
        self.assertEqual(blocked["parent_decision_id"], first["decision_id"])
        self.assertEqual(blocked["parent_decision_sha256"], sha256(original).hexdigest())
        self.assertEqual((blocked["actor_choice"], blocked["system_block"]), (None, decision.STOP))
        self.assertEqual(blocked["hit_gates"], ["unstable_supply"])
        self.assertEqual(blocked["system_evidence_refs"], ["SYN-supply-review-2"])
        self.assertEqual(blocked, self.reader().read_current("clip-case", now=LATER))
        self.assertEqual(self.store.save(first_request, now=LATER), (first, False))
        self.assertEqual(first_path.read_bytes(), original)
        with self.assertRaises(decision.DecisionError):
            self.store.save({**first_request, "idempotency_key": "revert-stop", "cutoff": LATER,
                             "parent_decision_id": blocked["decision_id"]}, now=LATER)
        self.assertEqual(len(self.paths()), 2)

    def stop_case(self):
        initial = self.fresh_request()
        first, _ = self.store.save(initial, now=FIRST)
        mapping = (MAPPING, first["result_sha256"]["mapping"])
        later = self.request({**self.evidence(2), "mapping": mapping}, choice=None, key="system-2",
                             parent=first["decision_id"], cutoff=LATER)
        stopped, _ = self.store.save(later, now=LATER)
        return stopped, mapping

    def test_newer_screening_cannot_clear_stop_with_an_older_observation(self):
        stopped, mapping = self.stop_case()
        before = {path: path.read_bytes() for path in self.paths()}
        sources = self.evidence(3, cutoff=FOLLOW_UP, supply_cleared_at=FIRST)
        request = self.request({**sources, "mapping": mapping}, key="stale-clearance",
                               parent=stopped["decision_id"], cutoff=FOLLOW_UP)
        for choice in ("prepare", "defer"):
            with self.subTest(choice=choice):
                with self.assertRaisesRegex(decision.DecisionError, "newer sourced clearance"):
                    self.store.save({**request, "actor_choice": choice, "idempotency_key": f"stale-{choice}"},
                                    now=FOLLOW_UP)
                self.assertEqual({path: path.read_bytes() for path in self.paths()}, before)
                self.assertEqual(self.reader().read_current("clip-case", now=FOLLOW_UP), stopped)

    def test_stop_clears_with_strictly_newer_sourced_observation(self):
        stopped, mapping = self.stop_case()
        sources = self.evidence(3, cutoff=FOLLOW_UP, supply_cleared_at=FOLLOW_UP)
        request = self.request({**sources, "mapping": mapping}, key="new-clearance",
                               parent=stopped["decision_id"], cutoff=FOLLOW_UP)
        saved, created = self.store.save(request, now=FOLLOW_UP)
        self.assertTrue(created)
        self.assertEqual((saved["decision_revision"], saved["system_block"], saved["actor_choice"]), (3, None, "prepare"))
        self.assertEqual(saved["active_system_gates"], {})
        self.assertEqual(saved["evidence_times"]["screening"]["gate_observations"]["unstable_supply"]["captured_at"],
                         FOLLOW_UP)
        self.assertEqual(self.reader().read_current("clip-case", now=FOLLOW_UP), saved)

    def test_another_stop_does_not_discard_uncleared_supply(self):
        stopped, mapping = self.stop_case()
        sources = self.evidence(3, cutoff=FOLLOW_UP, supply_cleared_at=LATER, additional_stop=True)
        request = self.request({**sources, "mapping": mapping}, key="additional-stop", choice=None,
                               parent=stopped["decision_id"], cutoff=FOLLOW_UP)
        other, created = self.store.save(request, now=FOLLOW_UP)
        self.assertTrue(created)
        self.assertEqual(other["hit_gates"], ["unsupported_claim"])
        self.assertEqual(other["active_system_gates"]["unstable_supply"]["captured_at"], LATER)
        sources = self.evidence(4, cutoff=FINAL, supply_cleared_at=LATER, claim_cleared_at=FINAL)
        request = self.request({**sources, "mapping": mapping}, key="equal-time-clearance",
                               parent=other["decision_id"], cutoff=FINAL)
        before = {path: path.read_bytes() for path in self.paths()}
        with self.assertRaisesRegex(decision.DecisionError, r"newer sourced clearance for unstable_supply\.$"):
            self.store.save(request, now=FINAL)
        self.assertEqual({path: path.read_bytes() for path in self.paths()}, before)
        self.assertEqual(self.reader().read_current("clip-case", now=FINAL), other)

    def test_expired_and_backdated_evidence_fail_closed(self):
        request = self.fresh_request()
        with self.assertRaisesRegex(decision.DecisionError, "valid interval"):
            self.store.save(request, now=fixtures.REVIEW_AT)
        self.assertEqual(self.paths(), [])
        first, _ = self.store.save(request, now=LATER)
        with self.assertRaisesRegex(decision.DecisionError, "Read clock"):
            self.store.read_current("clip-case", now=FIRST)
        with self.assertRaisesRegex(decision.DecisionError, "valid interval"):
            self.store.read_current("clip-case", now=fixtures.REVIEW_AT)
        with self.assertRaisesRegex(decision.DecisionError, "Invalid decision transition"):
            self.store.save({**request, "parent_decision_id": first["decision_id"], "idempotency_key": "earlier"},
                            now=FIRST)
        self.assertEqual(len(self.paths()), 1)

    def test_new_mapping_requires_a_revision_while_sku_revision_is_independent(self):
        request = self.fresh_request()
        first, _ = self.store.save(request, now=FIRST)
        new_mapping, digest = self.mapping("clip-case", "c" * 32,
                                           change=lambda row: row.update(source_ref="SYN-catalogue-renewal"))
        follow_up = deepcopy(request)
        follow_up.update(parent_decision_id=first["decision_id"], idempotency_key="update-mapping")
        follow_up["source_task_ids"]["mapping"] = new_mapping
        follow_up["result_sha256"]["mapping"] = digest
        with self.assertRaisesRegex(decision.DecisionError, "Invalid decision transition"):
            self.store.save(follow_up, now=FIRST)
        _, digest = self.mapping("clip-case", new_mapping, change=lambda row: row.update(
            mapping_revision=2, source_ref="SYN-catalogue-renewal"))
        follow_up["result_sha256"]["mapping"] = digest
        next_record, _ = self.store.save(follow_up, now=FIRST)
        self.assertEqual((next_record["decision_revision"], next_record["mapping_revision"],
                          next_record["sku_revision"]), (2, 2, 4))

    def test_dossier_is_pinned_to_the_seller_mapping_and_saved_bytes(self):
        request = self.fresh_request()
        mapping = self.mapping("clip-case", change=lambda row: row.update(dossier_task_id=DOSSIER))
        request["result_sha256"]["mapping"] = mapping[1]
        with self.assertRaisesRegex(decision.DecisionError, "Dossier task"):
            self.store.save(request, now=FIRST)
        self.assertEqual(self.paths(), [])

        dossier = next(row["input_example"] for row in listing.public_tools() if row["id"] == listing.DOSSIER)
        dossier.update(as_of=FIRST, product_id="SYN-seller-product", sku_id="SYN-seller-sku", sku_revision=4)
        dossier["evidence"] = {
            "source_ref": "SYN-terms", "kind": "synthetic_offline_fixture",
            "observed_at": fixtures.CAPTURED_AT, "valid_until": fixtures.REVIEW_AT,
            "catalog": {"product_id": dossier["product_id"], "sku_id": dossier["sku_id"], "sku_revision": 4,
                        "source_ref": "SYN-catalog", "dimensions_cm": [1, 2, 3]},
            "search_terms": ["cable clip"], "title_terms": ["desk clip"], "hashtags": ["desk"],
        }
        folder = self.tasks / DOSSIER
        folder.mkdir()
        _, paths = listing.run_workflow(ROOT, "PH", listing.DOSSIER, dossier, folder, (), None, linked=({}, None))
        request["source_task_ids"]["dossier"] = DOSSIER
        request["result_sha256"]["dossier"] = sha256(paths["json"].read_bytes()).hexdigest()
        saved, _ = self.store.save(request, now=FIRST)
        self.assertEqual(saved["evidence_times"]["dossier"]["observed_at"], fixtures.CAPTURED_AT)
        paths["json"].write_bytes(paths["json"].read_bytes() + b"\n")
        with self.assertRaisesRegex(decision.DecisionError, "dossier saved-byte digest"):
            self.reader().read_current("clip-case", now=FIRST)


def main():
    if not sys.dont_write_bytecode or not sys.flags.utf8_mode:
        raise SystemExit("Run with python -B -X utf8.")
    attempts = []

    def block_external(event, _args):
        if event.startswith("socket.") or event in {"subprocess.Popen", "os.system", "os.startfile"}:
            attempts.append(event)
            print(f"Unexpected external call: {event}", file=sys.stderr)
            raise AssertionError(event)

    sys.addaudithook(block_external)
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(DecisionTest)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    caches = sum(path.is_dir() for path in ROOT.rglob("__pycache__"))
    print(f"__pycache__ directories={caches} egress attempts={len(attempts)}")
    return 0 if result.wasSuccessful() and not caches and not attempts else 1


if __name__ == "__main__":
    raise SystemExit(main())
