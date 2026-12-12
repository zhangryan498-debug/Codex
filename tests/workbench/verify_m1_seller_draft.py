"""Run the M1-L acceptance cases with python -B -X utf8."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import sys
from threading import Barrier
import unittest
from unittest.mock import Mock

import verify_m1_decision as decision_fixture

import workflow_m1_seller_draft as seller_draft
from workflow_lead_weekly import encode
from workflow_m1_decision import DecisionError
import workflow_ph_listing_library as listing


CASE = "clip-case"
DOSSIER = decision_fixture.DOSSIER
FIRST, LATER = decision_fixture.FIRST, decision_fixture.LATER
REVIEW_AT = decision_fixture.fixtures.REVIEW_AT
OFFLINE = {"mode": "offline", "now": FIRST}


class SellerDraftTest(unittest.TestCase):
    def setUp(self):
        self.profile = decision_fixture.DecisionTest()
        self.profile.setUp()
        self.addCleanup(self.profile.doCleanups)
        self.store = self.reader()
        matrix = json.loads((decision_fixture.HERE / "m1a_seller_facts_copy_matrix.json").read_bytes())
        self.copy = {row["copy_id"]: row for row in matrix["permitted_copy"]}
        self.seller = {**matrix["case_pin"]["seller_identity"],
                       "workspace_id": decision_fixture.WORKSPACE, "seller_shop": decision_fixture.SHOP}

    def reader(self, **identity):
        return seller_draft.SellerDraftStore(self.profile.reader(**identity))

    def dossier(self, *, expires=REVIEW_AT, missing=False):
        seller = self.seller
        title = [self.copy[key]["text"] for key in ("PC-TITLE-01", "PC-TITLE-02", "PC-TITLE-03")]
        dimensions = self.copy["PC-DIM-DRAFT"]
        request = next(row["input_example"] for row in listing.public_tools() if row["id"] == listing.DOSSIER)
        sku = {k: seller[k] for k in ("product_id", "sku_id", "sku_revision")}
        request.update(**sku, as_of=FIRST, evidence={
            "source_ref": self.copy["PC-TITLE-01"]["seller_source_refs"][0],
            "kind": "synthetic_offline_fixture", "observed_at": FIRST, "valid_until": expires,
            "catalog": {**sku, "source_ref": dimensions["seller_source_refs"][0],
                        "dimensions_cm": dimensions["dimensions_cm"]},
            "search_terms": ["desk organizer pouch"], "title_terms": title,
            "hashtags": [] if missing else ["#DeskOrganizerPouch"],
        })
        return request

    def save_decision(self, *, choice="prepare", dossier=True, expires=REVIEW_AT, missing=False):
        sources = self.profile.evidence()
        if dossier:
            _, digest = self.store.save_dossier(DOSSIER, self.dossier(expires=expires, missing=missing),
                                                self.seller, **OFFLINE)
            sources["dossier"] = (DOSSIER, digest)
        sources["mapping"] = self.profile.mapping(CASE, change=lambda row: row.update(
            dossier_task_id=DOSSIER if dossier else None, seller_identity=self.seller))
        request = self.profile.request(sources, choice=choice)
        record, _ = self.profile.store.save(request, now=FIRST)
        return record, sources

    def drafts(self):
        return [path for path in self.profile.tasks.glob("*/" + listing.FILES["json"])
                if json.loads(path.read_bytes())["tool_id"] == listing.DRAFT]

    def test_prepare_creates_one_immutable_seller_draft_and_reopens(self):
        record, _ = self.save_decision()
        ident = record["decision_id"]
        barrier = Barrier(2)

        def save(_):
            barrier.wait(timeout=5)
            return self.reader().save(CASE, ident, **OFFLINE)

        with ThreadPoolExecutor(2) as pool:
            first, retry = pool.map(save, range(2))
        self.assertEqual(first, retry)
        self.assertEqual(first["state"], "LOCAL_SYNTHETIC_DRAFT")
        draft = first["draft"]
        self.assertEqual(draft["seller_identity"], self.seller)
        self.assertEqual(draft["decision_id"], ident)
        self.assertEqual(draft["decision_sha256"], sha256(self.profile.paths()[0].read_bytes()).hexdigest())
        self.assertEqual(draft["mapping_result_sha256"], record["result_sha256"]["mapping"])
        self.assertEqual(draft["dossier_result_sha256"], record["result_sha256"]["dossier"])
        self.assertEqual(draft["copy"]["title"], self.copy["PC-TITLE-COMPOSED"]["text"])
        self.assertEqual(draft["copy"]["description"], self.copy["PC-DIM-DRAFT"]["text"])
        for key in ("listing_publish_allowed", "execution_authorized", "model_called", "provider_called"):
            self.assertIs(draft[key], False)
        self.assertTrue(all(value is None for value in draft["policy_facts"].values()))
        path, = self.drafts()
        original = path.read_bytes()
        self.assertEqual(self.reader().reload(CASE, ident, **OFFLINE), {"state": "CURRENT", "draft": draft})
        self.assertEqual(self.reader().reuse(CASE, ident, **OFFLINE), draft)
        self.store.save(CASE, ident, mode="offline", now=LATER)
        self.assertEqual(path.read_bytes(), original)

    def test_defer_blocks_draft(self):
        record, _ = self.save_decision(choice="defer")
        with self.assertRaisesRegex(ValueError, "DRAFT_BLOCKED_INELIGIBLE_DECISION"):
            self.store.save(CASE, record["decision_id"], **OFFLINE)
        self.assertEqual(self.drafts(), [])

    def test_missing_terms_block_drafting_only(self):
        record, _ = self.save_decision(missing=True)
        self.assertEqual(self.store.save(CASE, record["decision_id"], **OFFLINE),
                         {"state": "DRAFT_BLOCKED_MISSING_TERM_EVIDENCE", "draft": None})
        self.assertEqual(self.profile.reader().read_current(CASE, now=FIRST), record)
        self.assertEqual(self.drafts(), [])

    def test_unlinked_dossier_blocks_drafting_only(self):
        record, _ = self.save_decision(dossier=False)
        self.assertEqual(self.store.save(CASE, record["decision_id"], **OFFLINE)["state"],
                         "DRAFT_BLOCKED_MISSING_TERM_EVIDENCE")
        self.assertEqual(self.drafts(), [])

    def test_expired_dossier_blocks_save_reload_and_reuse(self):
        record, _ = self.save_decision(expires=LATER)
        ident = record["decision_id"]
        self.store.save(CASE, ident, **OFFLINE)
        for operation in (self.store.save, self.store.reload, self.store.reuse):
            with self.subTest(operation=operation.__name__), self.assertRaisesRegex(DecisionError, "valid interval"):
                operation(CASE, ident, mode="offline", now=LATER)
        self.assertEqual(len(self.drafts()), 1)

    def test_wrong_workspace_shop_or_decision_cannot_reload_or_reuse(self):
        record, _ = self.save_decision()
        ident = record["decision_id"]
        self.store.save(CASE, ident, **OFFLINE)
        for store, requested in ((self.reader(workspace="other"), ident),
                                 (self.reader(shop="other"), ident), (self.reader(), "f" * 32)):
            for operation in (store.save, store.reload, store.reuse):
                with self.subTest(operation=operation.__name__), self.assertRaises(ValueError):
                    operation(CASE, requested, **OFFLINE)
        self.assertEqual(len(self.drafts()), 1)

    def test_dossier_requires_exact_currency_and_sourced_seller_sku(self):
        request = self.dossier()
        for payload, identity in (({**request, "currency": "php"}, self.seller),
                                  (request, {**self.seller, "sku_revision": self.seller["sku_revision"] + 1}),
                                  (request, {**self.seller, "seller_shop": "observed-shop"})):
            with self.subTest(payload=payload, identity=identity), self.assertRaises(ValueError):
                self.store.save_dossier(DOSSIER, payload, identity, **OFFLINE)
        self.assertFalse((self.profile.tasks / DOSSIER).exists())

    def test_dossier_shop_is_rechecked_even_when_all_m1_d_pins_match(self):
        other = self.reader(shop="other")
        _, digest = other.save_dossier(DOSSIER, self.dossier(), {**self.seller, "seller_shop": "other"}, **OFFLINE)
        mapping = self.profile.mapping(CASE, change=lambda row: row.update(
            dossier_task_id=DOSSIER, seller_identity=self.seller))
        sources = {**self.profile.evidence(), "mapping": mapping, "dossier": (DOSSIER, digest)}
        record, _ = self.profile.store.save(self.profile.request(sources), now=FIRST)
        with self.assertRaisesRegex(listing.WorkflowError, "matching customer decision"):
            self.store.save(CASE, record["decision_id"], **OFFLINE)
        self.assertEqual(self.drafts(), [])

    def test_changed_mapping_or_dossier_bytes_block_all_draft_operations(self):
        record, _ = self.save_decision()
        ident = record["decision_id"]
        self.store.save(CASE, ident, **OFFLINE)
        paths = (self.profile.tasks / DOSSIER / listing.FILES["json"],
                 self.profile.tasks / decision_fixture.MAPPING / decision_fixture.decision.MAPPING_FILE)
        for path in paths:
            original = path.read_bytes()
            path.write_bytes(original + b"\n")
            for operation in (self.store.save, self.store.reload, self.store.reuse):
                with self.subTest(path=path.name, operation=operation.__name__), self.assertRaisesRegex(
                        DecisionError, "saved-byte digest mismatch"):
                    operation(CASE, ident, **OFFLINE)
            path.write_bytes(original)

    def test_changed_draft_and_recomputed_receipt_block_reuse(self):
        record, _ = self.save_decision()
        ident = record["decision_id"]
        self.store.save(CASE, ident, **OFFLINE)
        path, = self.drafts()
        data = json.loads(path.read_bytes())
        data["copy"]["title"] = "Changed"
        path.write_bytes(encode(data))
        report = path.with_name(listing.FILES["report"]).read_bytes()
        path.with_name(listing.FILES["receipt"]).write_bytes(encode(listing._receipt(data, path.read_bytes(), report)))
        with self.assertRaisesRegex(ValueError, "Saved draft bytes"):
            self.store.reuse(CASE, ident, **OFFLINE)

    def test_pass_two_stop_makes_pass_one_historical_without_writing_draft(self):
        first, sources = self.save_decision()
        ident = first["decision_id"]
        self.store.save(CASE, ident, **OFFLINE)
        path, = self.drafts()
        originals = {name: path.with_name(name).read_bytes() for name in listing.FILES.values()}
        stop = self.profile.request({**sources, **self.profile.evidence(2)}, choice=None, key="stop-2",
                                    parent=ident, cutoff=LATER)
        second, _ = self.profile.store.save(stop, now=LATER)
        self.assertIsNone(second["actor_choice"])
        self.assertEqual(second["system_block"], "ELIMINATE_RED_LINE")
        now = {"mode": "offline", "now": LATER}
        self.assertEqual(self.reader().reload(CASE, ident, **now)["state"], "HISTORICAL")
        for operation in (self.store.save, self.store.reuse):
            with self.assertRaisesRegex(ValueError, "DRAFT_BLOCKED_HISTORICAL"):
                operation(CASE, ident, **now)
        with self.assertRaisesRegex(ValueError, "DRAFT_BLOCKED_INELIGIBLE_DECISION"):
            self.store.save(CASE, second["decision_id"], **now)
        self.assertEqual(self.drafts(), [path])
        self.assertEqual({name: path.with_name(name).read_bytes() for name in originals}, originals)

    def test_legacy_listing_cannot_use_a_bound_dossier(self):
        result, digest = self.store.save_dossier(DOSSIER, self.dossier(), self.seller, **OFFLINE)
        p = {**{key: result[key] for key in listing.LISTING_IDENTITY}, "as_of": FIRST, "job_id": "legacy",
             "dossier_task_id": DOSSIER, "dossier_version": result["dossier_version"], "dossier_result_sha256": digest}
        pin = {"result_sha256": digest}
        with self.assertRaisesRegex(listing.WorkflowError, "matching customer decision"):
            listing.bind("PH", listing.DRAFT, p, lambda *args: (result, pin), None)
        with self.assertRaisesRegex(listing.WorkflowError, "matching customer decision"):
            listing.render_workflow("PH", listing.DRAFT, p, "e" * 32, linked=({DOSSIER: pin}, result))

    def test_live_modes_are_denied_before_storage_or_transport(self):
        decisions = Mock()
        store = seller_draft.SellerDraftStore(decisions)
        for operation, args in ((store.save_dossier, (DOSSIER, {}, {})), (store.save, (CASE, DOSSIER)),
                                (store.reload, (CASE, DOSSIER)), (store.reuse, (CASE, DOSSIER))):
            for mode in ("live", "LIVE", None):
                with self.subTest(operation=operation.__name__, mode=mode), self.assertRaisesRegex(
                        ValueError, "LIVE_MODE_DENIED"):
                    operation(*args, mode=mode, now=FIRST)
        self.assertEqual(decisions.mock_calls, [])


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
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(SellerDraftTest)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    caches = sum(path.is_dir() for path in decision_fixture.ROOT.rglob("__pycache__"))
    print(f"__pycache__ directories={caches} egress attempts={len(attempts)}")
    return 0 if result.wasSuccessful() and not caches and not attempts else 1


if __name__ == "__main__":
    raise SystemExit(main())
