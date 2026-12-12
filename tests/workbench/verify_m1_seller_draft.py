"""Run the M1-L acceptance cases with python -B -X utf8."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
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


MATRIX = json.loads((decision_fixture.HERE / "m1a_seller_facts_copy_matrix.json").read_bytes())
CASE = MATRIX["case_pin"]["loop_product_id"]
DOSSIER = decision_fixture.DOSSIER
FIRST, LATER = MATRIX["case_pin"]["as_of"], decision_fixture.LATER
OFFLINE = {"mode": "offline", "now": FIRST}


class SellerDraftTest(unittest.TestCase):
    def setUp(self):
        self.profile = decision_fixture.DecisionTest()
        self.profile.setUp()
        self.addCleanup(self.profile.doCleanups)
        self.copy = {row["copy_id"]: row for row in MATRIX["permitted_copy"]}
        self.seller = MATRIX["case_pin"]["seller_identity"]
        self.catalog_ref = self.copy["PC-TITLE-01"]["seller_source_refs"][0]
        self.spec_ref = self.copy["PC-DIM-DRAFT"]["seller_source_refs"][0]
        supported = {
            self.catalog_ref: {
                "title_terms": [row["text"] for row in self.copy.values() if row["slot"] == "title_term"],
                "search_terms": [self.copy["PC-TITLE-01"]["text"].lower()],
                "hashtags": ["#" + self.copy["PC-TITLE-01"]["text"].replace(" ", "")],
            },
            self.spec_ref: {"dimensions_cm": self.copy["PC-DIM-DRAFT"]["dimensions_cm"]},
        }
        self.sources = {
            ref: {"source_ref": ref, "seller_identity": self.seller, "kind": source["source_kind"],
                  "origin": source["origin"], "observed_at": source["observed_at"],
                  "valid_until": source["valid_until"], "values": values}
            for ref, values in supported.items() for source in (MATRIX["seller_sources"][ref],)
        }
        self.store = self.reader()

    def reader(self, **identity):
        context = {"workspace": self.seller["workspace_id"], "shop": self.seller["seller_shop"], **identity}
        return seller_draft.SellerDraftStore(self.profile.reader(**context), load_seller_source=self.sources.get)

    def dossier(self, *, expires=None, missing=False):
        seller = self.seller
        if expires is not None:
            self.sources[self.spec_ref]["valid_until"] = expires
        catalog, spec = self.sources[self.catalog_ref], self.sources[self.spec_ref]
        terms = deepcopy(catalog["values"])
        if missing:
            terms["hashtags"] = []
        request = next(row["input_example"] for row in listing.public_tools() if row["id"] == listing.DOSSIER)
        sku = {k: seller[k] for k in ("product_id", "sku_id", "sku_revision")}
        request.update(**sku, as_of=FIRST, evidence={
            "source_ref": self.catalog_ref, "kind": catalog["kind"],
            "observed_at": max(catalog["observed_at"], spec["observed_at"]),
            "valid_until": min(catalog["valid_until"], spec["valid_until"]),
            "catalog": {**sku, "source_ref": self.spec_ref, "dimensions_cm": list(spec["values"]["dimensions_cm"])},
            **terms,
        })
        return request

    def save_decision(self, *, choice="prepare", dossier=True, expires=None, missing=False):
        sources = self.profile.evidence()
        if dossier:
            _, digest = self.store.save_dossier(DOSSIER, self.dossier(expires=expires, missing=missing),
                                                self.seller, **OFFLINE)
            sources["dossier"] = (DOSSIER, digest)
        record = self.write_decision(sources, choice=choice)
        return record, sources

    def write_decision(self, sources, *, choice="prepare"):
        mapping = MATRIX["case_pin"]["identity_mapping"]
        sources["mapping"] = self.profile.mapping(CASE, change=lambda row: row.update(
            dossier_task_id=sources.get("dossier", (None,))[0], seller_identity=self.seller,
            source_ref=mapping["source_ref"], observed_at=mapping["observed_at"], valid_until=mapping["valid_until"]))
        request = self.profile.request(sources, case=CASE, choice=choice, cutoff=FIRST)
        return self.store.decisions.save(request, now=FIRST)[0]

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
        self.assertEqual(self.reader().decisions.read_current(CASE, now=FIRST), record)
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
        request = self.dossier()
        original_sources = deepcopy(self.sources)
        other_seller = {**self.seller, "seller_shop": "other"}
        for source in self.sources.values():
            source["seller_identity"] = other_seller
        _, digest = self.reader(shop="other").save_dossier(DOSSIER, request, other_seller, **OFFLINE)
        self.sources.update(original_sources)
        record = self.write_decision({**self.profile.evidence(), "dossier": (DOSSIER, digest)})
        with self.assertRaisesRegex(ValueError, "matching customer decision"):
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

    def test_competitor_source_and_relabelled_competitor_values_are_rejected(self):
        facts = MATRIX["near_match_comparison"]["quarantined_facts"]
        request = self.dossier()
        evidence = request["evidence"]
        rival_ref = facts[0]["source_ref"]
        self.sources[rival_ref] = {**self.sources[self.catalog_ref], "source_ref": rival_ref,
                                   "origin": "competitor_catalog"}
        with self.assertRaisesRegex(ValueError, "ownership"):
            self.store.save_dossier(DOSSIER, {**request, "evidence": {**evidence, "source_ref": rival_ref}},
                                    self.seller, **OFFLINE)
        with self.assertRaisesRegex(ValueError, "term is unsupported"):
            self.store.save_dossier(DOSSIER, {**request, "evidence": {**evidence, "title_terms": [facts[0]["value"]]}},
                                    self.seller, **OFFLINE)
        evidence["catalog"]["dimensions_cm"] = facts[2]["value"]
        with self.assertRaisesRegex(ValueError, "dimensions are unsupported"):
            self.store.save_dossier(DOSSIER, request, self.seller, **OFFLINE)
        self.assertFalse((self.profile.tasks / DOSSIER).exists())

    def test_reconstruct_rejects_forged_dossier_even_with_valid_decision_digest(self):
        request = self.dossier()
        request["evidence"]["catalog"]["dimensions_cm"] = [28, 18, 10]
        _, files = listing.render_workflow("PH", listing.DOSSIER, request, DOSSIER, linked=({}, None),
                                           seller_binding={"seller_identity": self.seller})
        folder = self.profile.tasks / DOSSIER
        folder.mkdir()
        for key, data in files.items():
            (folder / listing.FILES[key]).write_bytes(data)
        record = self.write_decision({**self.profile.evidence(),
                                      "dossier": (DOSSIER, sha256(files["json"]).hexdigest())})
        for operation in (self.store.save, self.store.reload, self.store.reuse):
            with self.assertRaisesRegex(ValueError, "dimensions are unsupported"):
                operation(CASE, record["decision_id"], **OFFLINE)
        self.assertEqual(self.drafts(), [])

    def test_future_source_cannot_be_backdated_in_the_dossier(self):
        request = self.dossier()
        request["as_of"] = decision_fixture.FIRST
        request["evidence"]["observed_at"] = decision_fixture.FIRST
        with self.assertRaisesRegex(ValueError, "original evidence"):
            self.store.save_dossier(DOSSIER, request, self.seller, **OFFLINE)
        self.assertFalse((self.profile.tasks / DOSSIER).exists())

    def test_forged_ready_dossier_with_an_empty_group_cannot_create_a_draft(self):
        dossier, _ = self.store.save_dossier(DOSSIER, self.dossier(missing=True), self.seller, **OFFLINE)
        self.assertEqual(dossier["groups"]["hashtags"], [])
        self.assertEqual(dossier["state"], "INSUFFICIENT_TERM_EVIDENCE")
        folder = self.profile.tasks / DOSSIER
        dossier["state"] = "SYNTHETIC_TERMS_READY"
        raw = encode(dossier)
        report = (folder / listing.FILES["report"]).read_bytes()
        (folder / listing.FILES["json"]).write_bytes(raw)
        (folder / listing.FILES["receipt"]).write_bytes(encode(listing._receipt(dossier, raw, report)))
        record = self.write_decision({**self.profile.evidence(),
                                      "dossier": (DOSSIER, sha256(raw).hexdigest())})
        self.assertEqual(self.store.save(CASE, record["decision_id"], **OFFLINE),
                         {"state": "DRAFT_BLOCKED_MISSING_TERM_EVIDENCE", "draft": None})
        for operation in (self.store.reload, self.store.reuse):
            with self.assertRaisesRegex(ValueError, "DRAFT_BLOCKED_MISSING_TERM_EVIDENCE"):
                operation(CASE, record["decision_id"], **OFFLINE)
        self.assertEqual(self.reader().decisions.read_current(CASE, now=FIRST), record)
        self.assertEqual(self.drafts(), [])

    def test_source_pins_are_rechecked_after_draft_save(self):
        record, _ = self.save_decision()
        ident = record["decision_id"]
        draft = self.store.save(CASE, ident, **OFFLINE)["draft"]
        self.assertEqual(draft["seller_source_sha256"],
                         {ref: sha256(encode(row)).hexdigest() for ref, row in self.sources.items()})
        self.sources[self.catalog_ref]["values"]["hashtags"].append("#AdditionalSellerTag")
        for operation in (self.store.save, self.store.reload, self.store.reuse):
            with self.assertRaisesRegex(ValueError, "changed after dossier save"):
                operation(CASE, ident, **OFFLINE)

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
        stop = self.profile.request({**sources, **self.profile.evidence(2)}, case=CASE, choice=None, key="stop-2",
                                    parent=ident, cutoff=LATER)
        second, _ = self.store.decisions.save(stop, now=LATER)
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
        source_reader = Mock()
        store = seller_draft.SellerDraftStore(decisions, load_seller_source=source_reader)
        for operation, args in ((store.save_dossier, (DOSSIER, {}, {})), (store.save, (CASE, DOSSIER)),
                                (store.reload, (CASE, DOSSIER)), (store.reuse, (CASE, DOSSIER))):
            for mode in ("live", "LIVE", None):
                with self.subTest(operation=operation.__name__, mode=mode), self.assertRaisesRegex(
                        ValueError, "LIVE_MODE_DENIED"):
                    operation(*args, mode=mode, now=FIRST)
        self.assertEqual(decisions.mock_calls, [])
        source_reader.assert_not_called()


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
