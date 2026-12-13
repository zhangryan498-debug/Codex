"""Verify offline 2.1 fields using real M1 bindings and immutable M2 receipts."""

from datetime import timedelta
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from verify_m2_context import EGRESS, block_egress

if __name__ == "__main__":
    sys.addaudithook(block_egress)

from m2_case import EXPIRES, FIRST, M2Case, m1
from verify_m1_draft_route import ACTIVE_WRITES, record_writes, snapshot
from workflow_lead_weekly import encode
from workflow_live_rehearsal import stamp
from workflow_m1_seller_mapping import digest
from workflow_m2_context import BindingError, require_active_binding
import workflow_m2_fields as fields
from workflow_m2_sources import SourceStore


SELLER_BYTES = (Path(__file__).resolve().parent / "fixtures/m2/seller.json").read_bytes()
SOURCE_REF = "SYN-M2-SELLER-PH-DESK-001"
TITLE = "Desk Organizer Pouch | 3 Compartments | 1 Piece"
POLICIES = dict.fromkeys(("certification", "cod", "delivery", "returns"))


class FieldsTest(unittest.TestCase):
    def setUp(self):
        profile = self.enterContext(TemporaryDirectory(prefix="dt-m2-fields-"))
        self.case = M2Case(profile)
        self.addCleanup(self.case.close)
        self.record = self.case.decide(self.case.first)
        self.case.save_draft(self.case.first, self.record)
        self.store = SourceStore(self.case.app)

    def intake(self, *, omit=(), revision=1, **changes):
        row = json.loads(SELLER_BYTES)
        row["revision"] = revision
        row["values"].update(changes)
        for field in omit:
            del row["values"][field]
        return self.store.intake(self.case.first, encode(row), origin="trusted_local_python")

    def stored(self, receipt):
        pin = receipt["source"]
        slot = self.store.root / f"{receipt['binding_sha256']}.seller.{pin['revision']}"
        return slot / f"{pin['sha256']}.receipt"

    def read_only(self, operation):
        before = snapshot(self.case.profile)
        writes = []
        try:
            with patch.dict(ACTIVE_WRITES, {self.case.profile: writes}):
                return operation()
        finally:
            self.assertEqual(writes, [])
            self.assertEqual(snapshot(self.case.profile), before)

    def evaluate(self, screening=None, **kwargs):
        return self.read_only(lambda: fields.evaluate_fields(
            self.case.app, screening or self.case.first, **kwargs,
        ))

    def error(self, code, screening=None, **kwargs):
        with self.assertRaises(BindingError) as raised:
            self.evaluate(screening, **kwargs)
        self.assertEqual(raised.exception.code, code)

    def blocked(self, path, reason):
        result = self.evaluate()
        self.assertEqual(result["status"], "BLOCKED")
        blocked = [row for row in result["fields"] if row["status"] == "BLOCKED"]
        self.assertEqual([(row["path"], row["reason"]) for row in blocked], [(path, reason)])
        self.assertIsNone(blocked[0]["proposed"])
        self.assertIsNone(blocked[0]["returned"])

    def replace_source(self, receipt, **values):
        # Simulate custody finding deliberately rehashed invalid content on reopen.
        original = self.stored(receipt)
        prefix, _, raw = original.read_bytes().partition(b"\n")
        row = json.loads(raw)
        row["values"].update(values)
        self.replace_stored_bytes(original, prefix, row)

    def replace_stored_bytes(self, original, prefix, row):
        raw = encode(row)
        candidate = original.with_name(digest(raw) + ".receipt")
        original.unlink()
        candidate.write_bytes(prefix + b"\n" + raw)
        return candidate

    def test_exact_fields_sources_units_and_nulls(self):
        receipt = self.store.intake(self.case.first, SELLER_BYTES, origin="trusted_local_python")
        result = self.evaluate()
        expected = (
            ("title", TITLE, None),
            ("description", None, None),
            ("search_terms", ["desk organizer pouch"], None),
            ("hashtags", ["#DeskOrganizerPouch"], None),
            ("brand_status", "unbranded", None),
            ("category_id", "HOME_STORAGE", None),
            ("required_attributes", {}, None),
            ("dimensions_cm", [24, 16, 9], "cm"),
            ("packaged_dimensions_cm", None, "cm"),
            ("package_weight_g", 180, "g"),
            ("policy_facts", POLICIES, None),
        )
        self.assertEqual(result["fields"], [
            {"path": path, "source_ref": SOURCE_REF, "unit": unit, "proposed": value,
             "returned": None, "status": "VALID", "reason": None}
            for path, value, unit in expected
        ])
        self.assertEqual(result["status"], "VALID")
        self.assertEqual(result["binding_sha256"], receipt["binding_sha256"])
        self.assertEqual(result["seller_source"], receipt["source"])
        self.assertEqual(result["source_fingerprint_sha256"],
                         self.store.active(self.case.first)["fingerprint_sha256"])
        self.assertEqual(result["title_choices"], {})
        self.assertIsNone(result["title_choice_id"])
        self.error("INVALID_TITLE_CHOICE", edits={"title_choice_id": TITLE})
        self.case.close()
        self.case.open()
        self.assertEqual(self.evaluate(), result)

    def test_valid_sourced_title_and_separate_packaging(self):
        alternate = "Desk Organizer Pouch with 3  Compartments"
        choices = {"desk-pouch": alternate, "three_compartment": TITLE}
        self.intake(description="A pouch with three compartments. 100% cotton.",
                    packaged_dimensions_cm=[27, 19.5, 10], package_weight_g=1,
                    required_attributes={"material": "Woven  cotton", "compartments": 3},
                    title_choices=choices)
        baseline = self.evaluate()
        result = self.evaluate(edits={"title_choice_id": "desk-pouch"})
        self.assertEqual(baseline["status"], "VALID")
        self.assertEqual(baseline["fields"][0]["proposed"], TITLE)
        by_path = {row["path"]: row["proposed"] for row in result["fields"]}
        self.assertEqual(result["status"], "VALID")
        self.assertEqual(result["title_choices"], choices)
        self.assertEqual(result["title_choice_id"], "desk-pouch")
        self.assertEqual(by_path["title"], alternate)
        self.assertEqual(by_path["description"], "A pouch with three compartments. 100% cotton.")
        self.assertEqual(by_path["required_attributes"], {"material": "Woven  cotton", "compartments": 3})
        self.assertEqual(by_path["dimensions_cm"], [24, 16, 9])
        self.assertEqual(by_path["packaged_dimensions_cm"], [27, 19.5, 10])
        self.assertEqual(by_path["package_weight_g"], 1)
        self.assertEqual(result["fields"][1:], baseline["fields"][1:])
        self.assertEqual(result["source_fingerprint_sha256"], baseline["source_fingerprint_sha256"])

    def test_current_seller_revision_controls_title_choices(self):
        self.intake(title_choices={"original": TITLE})
        first = self.evaluate(edits={"title_choice_id": "original"})
        new = self.intake(revision=2, title_choices={"updated": "Desk Organizer Pouch"})
        second = self.evaluate(edits={"title_choice_id": "updated"})
        self.assertEqual(second["seller_source"], new["source"])
        self.assertNotEqual(first["source_fingerprint_sha256"], second["source_fingerprint_sha256"])
        self.assertEqual(second["fields"][0]["proposed"], "Desk Organizer Pouch")
        self.error("INVALID_TITLE_CHOICE", edits={"title_choice_id": "original"})

    def test_optional_omitted_description_and_packaging_survive(self):
        self.intake(omit=("description", "packaged_dimensions_cm"))
        result = self.evaluate()
        self.assertEqual(result["status"], "VALID")
        for row in result["fields"]:
            if row["path"] in {"description", "packaged_dimensions_cm"}:
                self.assertIsNone(row["proposed"])
                self.assertIsNone(row["returned"])

    def test_required_category_and_weight_cannot_be_inferred(self):
        self.intake(omit=("category_id", "package_weight_g"), product_weight_g=180)
        result = self.evaluate()
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual({row["path"]: row["reason"] for row in result["fields"] if row["reason"]}, {
            "category_id": "MISSING_CATEGORY_ID", "package_weight_g": "INVALID_PACKAGE_WEIGHT",
        })

    def test_category_id_is_bound_to_m1_draft(self):
        for value, reason in ((None, "MISSING_CATEGORY_ID"), (" ", "MISSING_CATEGORY_ID"),
                              (True, "MISSING_CATEGORY_ID"), ("OTHER_STORAGE", "CATEGORY_MISMATCH")):
            with self.subTest(value=value):
                self.intake(category_id=value)
                self.blocked("category_id", reason)
                self.clear_seller()

    def clear_seller(self):
        # All test cases and evidence mutations are confined to disposable profiles.
        slot, = self.store.root.iterdir()
        receipt, = slot.iterdir()
        receipt.unlink()
        slot.rmdir()

    def test_package_grams_must_be_explicit_positive_integer(self):
        for value in (None, False, True, 0, -1, 1.0, "180",
                      {"derived_from": "product_weight_g", "value": 180}):
            with self.subTest(value=value):
                self.intake(package_weight_g=value)
                self.blocked("package_weight_g", "INVALID_PACKAGE_WEIGHT")
                self.clear_seller()

    def test_package_dimensions_must_be_null_or_three_positive_numbers(self):
        for value in ([], [1, 2], [1, 2, 3, 4], [False, 2, 3], [1, True, 3], [1, 0, 3],
                      [1, -2.5, 3], [1, "2", 3], {"derived_from": "dimensions_cm", "value": [24, 16, 9]}):
            with self.subTest(value=value):
                self.intake(packaged_dimensions_cm=value)
                self.blocked("packaged_dimensions_cm", "INVALID_DIMENSIONS")
                self.clear_seller()

    def test_m1_product_dimensions_cannot_be_swapped_or_mutated(self):
        for value in (None, [27, 19.5, 10], [24, True, 9], [1, 2], [0, 16, 9]):
            with self.subTest(value=value), self.assertRaisesRegex(BindingError, "^CATALOGUE_DRIFT$"):
                self.intake(dimensions_cm=value)

    def test_unknown_required_attributes_block(self):
        for value, reason in ((None, "MISSING_REQUIRED_ATTRIBUTES"),
                              ({"material": None}, "UNKNOWN_REQUIRED_ATTRIBUTE"),
                              ({"material": True}, "UNKNOWN_REQUIRED_ATTRIBUTE"),
                              ({"material": "Unknown"}, "UNKNOWN_REQUIRED_ATTRIBUTE"),
                              ({"material": "Not  provided"}, "UNKNOWN_REQUIRED_ATTRIBUTE"),
                              ({"material": "  "}, "UNKNOWN_REQUIRED_ATTRIBUTE"),
                              ({" ": "Cloth"}, "INVALID_TEXT")):
            with self.subTest(value=value):
                self.intake(required_attributes=value)
                self.blocked("required_attributes", reason)
                self.clear_seller()

    def test_placeholder_title_is_never_selectable(self):
        for placeholder in ("Unknown", "Not  provided"):
            with self.subTest(placeholder=placeholder):
                self.intake(title_choices={"alt": placeholder})
                self.blocked("title", "UNKNOWN_TITLE")
                self.assertEqual(self.evaluate()["title_choices"], {})
                self.error("INVALID_TITLE_CHOICE", edits={"title_choice_id": "alt"})
                self.clear_seller()

    def test_unsupported_medical_claims_block(self):
        for path, payload in (
            ("description", "Cures arthritis"),
            ("description", "A cure for arthritis"),
            ("description", "Cures for joint pain"),
            ("description", "A permanent cure"),
            ("description", "#CureArthritis"),
            ("description", "Treats joint pain"),
            ("description", "Heals skin irritation"),
            ("description", "Clinically  proven"),
            ("title_choices", {"alt": "Medical-grade desk pouch"}),
            ("brand_status", "Doctor recommended"),
            ("required_attributes", {"material": "Cures arthritis"}),
        ):
            with self.subTest(path=path, payload=payload):
                self.intake(**{path: payload})
                try:
                    self.blocked("title" if path == "title_choices" else path, "UNVERIFIED_CLAIM")
                finally:
                    self.clear_seller()

    def test_unsupported_absolute_claims_block(self):
        for path, payload in (
            ("description", "100% effective"),
            ("description", "100% efficacy"),
            ("description", "100 percent effectiveness"),
            ("description", "Absolute efficacy"),
            ("description", "100% guaranteed"),
            ("description", "#1 best desk pouch"),
            ("description", "Zero risk"),
            ("title_choices", {"alt": "Miracle pouch"}),
            ("required_attributes", {"100% effective": "Woven fabric"}),
        ):
            with self.subTest(path=path, payload=payload):
                self.intake(**{path: payload})
                try:
                    self.blocked("title" if path == "title_choices" else path, "UNVERIFIED_CLAIM")
                finally:
                    self.clear_seller()

    def test_unsupported_claim_title_is_never_selectable(self):
        self.intake(title_choices={"alt": "A cure for arthritis"})
        self.blocked("title", "UNVERIFIED_CLAIM")
        self.assertEqual(self.evaluate()["title_choices"], {})
        self.error("INVALID_TITLE_CHOICE", edits={"title_choice_id": "alt"})

    def test_ph_copy_rejections(self):
        for path, payload, reason in (
            ("description", " \t", "INVALID_TEXT"),
            ("description", True, "INVALID_TEXT"),
            ("description", "Price is PHP 100", "INVALID_PH_COPY"),
            ("description", "Same-day delivery", "UNVERIFIED_CLAIM"),
            ("brand_status", "   ", "INVALID_TEXT"),
            ("brand_status", True, "INVALID_TEXT"),
            ("brand_status", "unknown", "UNKNOWN_BRAND_STATUS"),
            ("brand_status", "NOT  AVAILABLE", "UNKNOWN_BRAND_STATUS"),
            ("brand_status", "FDA approved", "UNVERIFIED_CLAIM"),
            ("brand_status", "\u6536\u7eb3", "INVALID_PH_COPY"),
            ("required_attributes", {"material": "Free returns"}, "UNVERIFIED_CLAIM"),
            ("required_attributes", {"price": "\u20b1100"}, "INVALID_PH_COPY"),
            ("title_choices", {"choice": "Pouch with COD"}, "UNVERIFIED_CLAIM"),
            ("title_choices", {"choice": "Pouch for USD 20"}, "INVALID_PH_COPY"),
            ("title_choices", {"choice": "  "}, "INVALID_TEXT"),
            ("title_choices", {"choice": True}, "INVALID_TEXT"),
            ("title_choices", {"bad key": TITLE}, "INVALID_TITLE_CHOICES"),
        ):
            with self.subTest(path=path, payload=payload):
                self.intake(**{path: payload})
                self.blocked("title" if path == "title_choices" else path, reason)
                self.clear_seller()

    def test_null_product_dimensions_stay_separate_from_explicit_packaging(self):
        seller = json.loads(SELLER_BYTES)
        seller["values"].update(dimensions_cm=None, packaged_dimensions_cm=[12, 10, 2])
        draft = {"category": "HOME_STORAGE", "policy_facts": POLICIES}
        active = {"binding_sha256": "a" * 64, "fingerprint_sha256": "b" * 64}
        result = fields._evaluate(seller, draft, active, {}, {})
        self.assertEqual(result["status"], "VALID")
        by_path = {row["path"]: row["proposed"] for row in result["fields"]}
        self.assertIsNone(by_path["dimensions_cm"])
        self.assertEqual(by_path["packaged_dimensions_cm"], [12, 10, 2])

    def test_copy_checks_for_custody_pinned_terms(self):
        # Real M1-pinned terms refuse these substitutions before 2.1.
        # Also exercise 2.1 itself with malformed terms to fence future sources.
        for key, path, value, reason in (
            ("title_terms", "title", ["Pouch", "Free shipping"], "UNVERIFIED_CLAIM"),
            ("title_terms", "title", ["Pouch", " "], "INVALID_TEXT"),
            ("title_terms", "title", ["Not  provided"], "UNKNOWN_TITLE"),
            ("title_terms", "title", ["Pouch", "Unknown"], "UNKNOWN_TITLE"),
            ("title_terms", "title", ["Not", "provided"], "UNKNOWN_TITLE"),
            ("title_terms", "title", ["Clinically", "proven"], "UNVERIFIED_CLAIM"),
            ("search_terms", "search_terms", ["Pouch IDR 100"], "INVALID_PH_COPY"),
            ("search_terms", "search_terms", [True], "INVALID_TEXT"),
            ("search_terms", "search_terms", ["Cures arthritis"], "UNVERIFIED_CLAIM"),
            ("hashtags", "hashtags", ["#MoneyBack"], "UNVERIFIED_CLAIM"),
            ("hashtags", "hashtags", ["#curesarthritis"], "UNVERIFIED_CLAIM"),
            ("hashtags", "hashtags", ["#CureArthritis"], "UNVERIFIED_CLAIM"),
            ("hashtags", "hashtags", ["#HealJointPain"], "UNVERIFIED_CLAIM"),
            ("hashtags", "hashtags", ["#TreatJointPain"], "UNVERIFIED_CLAIM"),
            ("hashtags", "hashtags", ["#100PercentEffective"], "UNVERIFIED_CLAIM"),
            ("hashtags", "hashtags", ["#Pouch \u6536\u7eb3"], "INVALID_PH_COPY"),
        ):
            with self.subTest(path=path, value=value):
                with self.assertRaisesRegex(BindingError, "^CATALOGUE_DRIFT$"):
                    self.intake(**{key: value})
                row = json.loads(SELLER_BYTES)
                row["values"][key] = value
                draft = {"category": "HOME_STORAGE", "policy_facts": POLICIES}
                active = {"binding_sha256": "a" * 64, "fingerprint_sha256": "b" * 64}
                result = self.read_only(lambda: fields._evaluate(row, draft, active, {}, {}))
                self.assertEqual(result["status"], "BLOCKED")
                match, = [field for field in result["fields"] if field["path"] == path]
                self.assertEqual(match["status"], "BLOCKED")
                self.assertEqual(match["reason"], reason)
                self.assertIsNone(match["proposed"])

    def test_readonly_fields_and_browser_facts_rejected(self):
        self.intake(title_choices={"allowed": TITLE})
        for edit in ([], False, "allowed", {"title": TITLE}, {"description": "Pouch"},
                     {"search_terms": []}, {"hashtags": []}, {"brand_status": "unbranded"},
                     {"category_id": "HOME_STORAGE"}, {"required_attributes": {}},
                     {"dimensions_cm": [1, 2, 3]}, {"packaged_dimensions_cm": [1, 2, 3]},
                     {"package_weight_g": 180}, {"derived_package_weight_g": 180},
                     {"policy_facts": POLICIES}, {"browser_facts": {"package_weight_g": 180}},
                     {"title_choice_id": "allowed", "source_ref": SOURCE_REF},
                     {"mode": "offline"}, {"now": FIRST}):
            with self.subTest(edit=edit):
                self.error("INVALID_FIELD_EDITS", edits=edit)
        for selected in (None, True, 1, {}, "", " allowed ", "ALLOWED", TITLE, "nonmember"):
            with self.subTest(selected=selected):
                self.error("INVALID_TITLE_CHOICE", edits={"title_choice_id": selected})

    def test_browser_facts_in_seller_source_are_denied_on_reopen(self):
        record = self.intake()
        self.replace_source(record, supplement=[{"browser_facts": {"package_weight_g": 180}}])
        self.error("INVALID_SOURCE")

    def test_policy_values_cannot_change_on_intake_or_reopen(self):
        record = self.intake()
        for policy in (None, {}, {**POLICIES, "cod": False}, {**POLICIES, "returns": "accepted"}):
            with self.subTest(policy=policy), self.assertRaisesRegex(BindingError, "^INVALID_SOURCE$"):
                self.intake(policy_facts=policy)
        self.replace_source(record, policy_facts={**POLICIES, "cod": True})
        self.error("INVALID_SOURCE")

    def test_mutated_saved_m1_policy_facts_block_binding(self):
        self.intake()
        binding = require_active_binding(self.case.app, self.case.first)
        draft_file = self.case.app.tasks_dir / binding["draft_task_id"] / m1.listing.FILES["json"]
        draft = json.loads(draft_file.read_bytes())
        draft["policy_facts"]["cod"] = True
        draft_file.write_bytes(encode(draft))
        self.error("INVALID_EVIDENCE")

    def test_missing_and_corrupt_seller_evidence_fail_closed(self):
        self.error("MISSING_SELLER_SOURCE")
        self.assertFalse(self.store.root.exists())
        stored = self.stored(self.intake())
        raw = stored.read_bytes()
        stored.write_bytes(raw + b"\n")
        self.error("INVALID_SOURCE_DIGEST")
        stored.unlink()
        self.error("MISSING_SOURCE_BYTES")

    def test_foreign_seller_evidence_and_decision_fail_closed(self):
        record = self.intake()
        self.error("NONMEMBER_DECISION", decision_id="a" * 32)
        self.error("FOREIGN_BINDING", "a" * 32)
        stored = self.stored(record)
        prefix, _, raw = stored.read_bytes().partition(b"\n")
        row = json.loads(raw)
        row["seller_identity"]["seller_shop"] = "SYN-FOREIGN"
        self.replace_stored_bytes(stored, prefix, row)
        self.error("FOREIGN_SOURCE")

    def test_source_expiry_is_exclusive(self):
        row = json.loads(SELLER_BYTES)
        expiry = stamp(FIRST) + timedelta(seconds=2)
        row["valid_until"] = expiry.isoformat()
        self.store.intake(self.case.first, encode(row), origin="trusted_local_python")
        self.case.now = (expiry - timedelta(microseconds=1)).isoformat()
        self.assertEqual(self.evaluate()["status"], "VALID")
        self.case.now = expiry.isoformat()
        self.error("SOURCE_EXPIRED")

    def test_expired_and_deferred_bindings_reject(self):
        self.intake()
        self.case.now = EXPIRES
        self.error("EXPIRED_EVIDENCE")
        self.case.now = FIRST
        prepared = self.record["decision_id"]
        deferred = self.case.decide(self.case.first, choice="defer", parent=prepared, key="fields-defer")
        self.error("HISTORICAL", decision_id=prepared)
        self.error("INELIGIBLE_DECISION", decision_id=deferred["decision_id"])

    def test_renewal_pending_and_unsaved_prepare_reject(self):
        self.intake()
        second = self.case.successor()
        self.error("RENEWAL_PENDING", second)
        renewed = self.case.decide(second, parent=self.record["decision_id"], key="fields-renew")
        self.error("MISSING_DRAFT", second, decision_id=renewed["decision_id"])

    def test_stopped_and_superseded_bindings_reject(self):
        self.intake()
        decision_id = self.record["decision_id"]
        second = self.case.successor(stop=True)
        self.error("SUPERSEDED_SCREENING")
        self.error("ELIMINATE_RED_LINE", second, decision_id=decision_id)
        stopped, _ = self.case.app.record_m1_system_stop(
            second, parent_decision_id=decision_id, idempotency_key="fields-stop",
            reason="Synthetic supply red line.",
        )
        self.error("HISTORICAL", second, decision_id=decision_id)
        self.error("ELIMINATE_RED_LINE", second, decision_id=stopped["decision_id"])

    def test_single_trusted_clock_forwarded_under_gate(self):
        self.intake()

        def clock():
            self.assertTrue(self.case.app.gate._is_owned())
            return FIRST

        with (
            patch.object(self.case.app, "m1_clock", side_effect=clock) as sample,
            patch.object(fields, "require_active_binding", wraps=require_active_binding) as binding,
            patch.object(SourceStore, "active", autospec=True, side_effect=SourceStore.active) as active,
            patch.object(SourceStore, "read_receipt", autospec=True, side_effect=SourceStore.read_receipt) as read,
        ):
            first = self.evaluate()
            sample.assert_called_once_with()
            for call in (binding, active, read):
                self.assertEqual(call.call_count, 1)
                self.assertEqual(call.call_args.kwargs["now"], FIRST)
            sample.reset_mock()
            with self.case.app.gate:
                self.assertEqual(self.evaluate(now=FIRST), first)
                sample.assert_not_called()


def main():
    if not sys.dont_write_bytecode or not sys.flags.utf8_mode:
        raise SystemExit("Run with python -B -X utf8.")
    sys.addaudithook(record_writes)
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(FieldsTest)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    caches = sum(path.is_dir() for path in Path(m1.ROOT).rglob("__pycache__"))
    print(json.dumps({"tests": result.testsRun, "__pycache__": caches, "outbound_network_calls": len(EGRESS)},
                     sort_keys=True), flush=True)
    return int(not result.wasSuccessful() or bool(caches or EGRESS))


if __name__ == "__main__":
    raise SystemExit(main())
