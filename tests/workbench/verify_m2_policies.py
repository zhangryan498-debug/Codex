"""Exercise M2-P via real M1 binding, K variants and profile-local custody."""

from copy import deepcopy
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

from m2_case import M2Case, FIRST, m1, m1_draft
from verify_m1_draft_route import ACTIVE_WRITES, record_writes, snapshot
from verify_m2_sources import ORIGIN, SELLER_BYTES
from verify_m2_variants import VariantsTest, make_offer, matrix
from workflow_lead_weekly import encode
from workflow_live_rehearsal import stamp
from workflow_m1_seller_mapping import digest
from workflow_m2_context import BindingError
from workflow_m2_sources import SourceStore
import workflow_m2_policies as policies
import workflow_m2_variants as variants


FIXTURE = json.loads((Path(__file__).parent / "fixtures/m2/ph-policies.json").read_bytes())
STORAGE, ELECTRICAL = FIXTURE["policy_sets"]
SLOTS = ("cod_fulfilment", "returns_policy", "warranty_policy", "delivery_sla",
         "category_certification")


def ref(option):
    return {key: option[key] for key in ("id", "version")}


def choose(values):
    return {
        slot: {"inapplicability_ref": ref(rule["inapplicability"])}
        if rule["inapplicability"] else ref(rule["choices"][0])
        for slot, rule in values["slots"].items()
    }


def seal(values):
    content = {key: value for key, value in values.items() if key != "source_sha256"}
    values["source_sha256"] = digest(encode(content))
    return values


class PoliciesTest(unittest.TestCase):
    floor_bytes = VariantsTest.floor_bytes

    def start(self, values=STORAGE, count=2):
        category = values["category"]
        profile = self.enterContext(TemporaryDirectory(prefix="dt-m2-policies-"))
        original = m1_draft.SellerDraftTest.dossier

        def dossier(fixture):
            return {**original(fixture), "category": category}

        # Only the test dossier request supplies the alternate synthetic
        # category. The actual binding and store perform all verification.
        with patch.object(m1_draft.SellerDraftTest, "dossier", dossier):
            self.case = M2Case(profile)
        self.addCleanup(lambda: self.case.app.executor.shutdown())
        self.record = self.case.decide(self.case.first)
        self.case.save_draft(self.case.first, self.record)
        self.store = SourceStore(self.case.app)
        self.revision = 1
        self.replace_variants(category, count)

    def replace_variants(self, category, count):
        variant_matrix = matrix(count)
        seller = json.loads(SELLER_BYTES)
        seller["revision"] = self.revision
        seller["values"].update(category_id=category, variant_matrix=variant_matrix)
        self.seller_pin = self.store.intake(self.case.first, encode(seller), origin=ORIGIN)["source"]
        offers = [make_offer(row["seller_identity"], supplemental=True)
                  for row in variant_matrix["rows"][1:]]
        raw = self.floor_bytes(self.seller_pin, supplemental=offers)
        self.floor_pin = variants.intake_variant_floor(self.case.app, self.case.first,
                                                       raw, origin=ORIGIN)["source"]
        return variant_matrix

    def source(self, values=STORAGE, revision=1):
        envelope = json.loads(SELLER_BYTES)
        envelope.update(kind="policy", source_kind="synthetic_offline_shop_ops_fixture",
                        source_ref="SYN-M2-P-POLICIES", revision=revision,
                        references=[self.seller_pin, self.floor_pin], values=deepcopy(values),
                        observed_at=values["observed_at"], valid_until=values["valid_until"])
        return envelope

    def intake(self, values=STORAGE, revision=1):
        raw = encode(self.source(values, revision))
        return policies.intake_policy(self.case.app, self.case.first, raw, origin=ORIGIN)

    def read_only(self, operation, *args, **kwargs):
        before = snapshot(self.case.profile)
        writes = []
        try:
            with patch.dict(ACTIVE_WRITES, {self.case.profile: writes}):
                return operation(*args, **kwargs)
        finally:
            self.assertEqual(writes, [])
            self.assertEqual(snapshot(self.case.profile), before)

    def evaluate(self, selections=None):
        return self.read_only(policies.evaluate_policies, self.case.app, self.case.first,
                              policy_selections=selections)

    def validate(self, selections):
        return self.read_only(policies.validate_policy_selections, self.case.app, self.case.first,
                              selections, decision_id=self.record["decision_id"])

    def assert_code(self, code, operation, *args):
        with self.assertRaises(BindingError) as caught:
            operation(*args)
        self.assertEqual(caught.exception.code, code)

    def rejected(self, raw, code):
        before = self.store.active(self.case.first)
        with patch.object(SourceStore, "intake") as publish:
            with self.assertRaises(BindingError) as caught:
                self.read_only(policies.intake_policy, self.case.app, self.case.first, raw,
                               origin=ORIGIN)
            self.assertEqual(caught.exception.code, code)
            publish.assert_not_called()
        self.assertEqual(self.store.active(self.case.first), before)

    def test_missing_source_and_nonregulated_explicit_selection_survive_restart(self):
        self.start()
        missing = self.evaluate()
        self.assertEqual(missing["status"], "BLOCKED")
        self.assertEqual({row["status"] for row in missing["slots"].values()}, {"UNKNOWN_TERMS"})
        receipt = self.intake()
        self.assertTrue(receipt["created"])
        with patch.object(self.case.app, "m1_clock", wraps=self.case.app.m1_clock) as clock:
            discovery = self.evaluate()
            clock.assert_called_once_with()
        self.assertEqual(tuple(discovery["slots"]), SLOTS)
        self.assertEqual({row["status"] for row in discovery["slots"].values()}, {"SELECTION_REQUIRED"})
        self.assertTrue(all(row["selection"] is None for row in discovery["slots"].values()))
        selections = choose(STORAGE)
        report = self.validate(selections)
        self.assertEqual(report["status"], "VALID")
        self.assertEqual(report["policy_source"], receipt["source"])
        self.assertEqual(report["policy"]["source_sha256"], STORAGE["source_sha256"])
        self.assertIs(report["execution_authorized"], False)
        self.assertIs(report["platform_policy_verified"], False)
        self.assertEqual(report["slots"]["category_certification"]["status"], "INAPPLICABLE")
        self.assertEqual(report["slots"]["delivery_sla"]["choices"][0]["terms"],
                         {"min_days": 4, "max_days": 6})
        self.assertEqual({slot: row["selection"] for slot, row in report["slots"].items()}, selections)
        self.case.close()
        self.case.open()
        self.assertEqual(self.validate(selections), report)
        self.assertFalse(self.read_only(self.intake)["created"])

    def test_regulated_category_requires_explicit_current_certificate(self):
        self.start(ELECTRICAL)
        self.intake(ELECTRICAL)
        selections = choose(ELECTRICAL)
        self.assertEqual(self.validate(selections)["status"], "VALID")
        missing = {key: value for key, value in selections.items() if key != "category_certification"}
        self.assertEqual(self.validate(missing)["slots"]["category_certification"]["status"],
                         "SELECTION_REQUIRED")
        forged = {**selections, "category_certification": choose(STORAGE)["category_certification"]}
        self.assertEqual(self.validate(forged)["slots"]["category_certification"]["status"],
                         "INELIGIBLE_SELECTION")
        values = deepcopy(ELECTRICAL)
        values["slots"]["category_certification"]["choices"][0]["terms"]["certificate_id"] = None
        self.intake(seal(values), revision=2)
        result = self.validate(selections)
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["slots"]["category_certification"]["status"], "MISSING_CERTIFICATE")
        self.assertIsNone(result["slots"]["category_certification"]["choices"][0]["terms"]["certificate_id"])
        values["slots"]["category_certification"]["choices"].clear()
        self.intake(seal(values), revision=3)
        self.assertEqual(self.validate(selections)["slots"]["category_certification"]["status"],
                         "MISSING_CERTIFICATE")
        self.assertEqual(self.evaluate()["slots"]["category_certification"]["status"],
                         "MISSING_CERTIFICATE")

    def test_submit_checks_every_slot_again_and_never_uses_a_default(self):
        self.start()
        self.intake()
        picks = choose(STORAGE)
        self.assertEqual(self.validate(picks)["status"], "VALID")
        for slot in SLOTS:
            with self.subTest(slot=slot):
                result = self.validate({key: value for key, value in picks.items() if key != slot})
                self.assertEqual(result["status"], "BLOCKED")
                self.assertEqual(result["slots"][slot]["status"], "SELECTION_REQUIRED")
        bad = {**picks, "returns_policy": {**picks["returns_policy"], "default": True}}
        self.assertEqual(self.validate(bad)["slots"]["returns_policy"]["status"], "INELIGIBLE_SELECTION")
        for selection in ("policy-bundle", {"bundle_id": "policy-bundle"}, {"preselected": picks}):
            self.assert_code("POLICY_INVALID_SELECTIONS", self.validate, selection)

    def test_swaps_conflicts_and_wrong_inapplicability_reference(self):
        self.start()
        self.intake()
        picks = choose(STORAGE)
        swapped = {**picks, "cod_fulfilment": picks["returns_policy"],
                   "returns_policy": picks["cod_fulfilment"]}
        result = self.validate(swapped)
        for slot in ("cod_fulfilment", "returns_policy"):
            self.assertEqual(result["slots"][slot]["status"], "INELIGIBLE_SELECTION")
        conflicting = {
            **picks, "cod_fulfilment": ref(STORAGE["slots"]["cod_fulfilment"]["choices"][1]),
            "returns_policy": ref(STORAGE["slots"]["returns_policy"]["choices"][1]),
        }
        result = self.validate(conflicting)
        self.assertEqual(result["status"], "BLOCKED")
        for slot in ("cod_fulfilment", "returns_policy"):
            self.assertEqual(result["slots"][slot]["status"], "CONFLICTING_TERMS")
        picks["category_certification"]["inapplicability_ref"]["version"] = "v9"
        self.assertEqual(self.validate(picks)["slots"]["category_certification"]["status"],
                         "INVALID_INAPPLICABILITY_REFERENCE")

    def test_unknown_terms_and_partial_option_coverage_are_visible_and_block(self):
        self.start()
        values = deepcopy(STORAGE)
        values["slots"]["returns_policy"]["choices"][0]["terms"]["window_days"] = None
        values["slots"]["delivery_sla"]["choices"][0]["sku_revisions"].pop()
        self.intake(seal(values))
        report = self.validate(choose(values))
        self.assertEqual(report["status"], "BLOCKED")
        self.assertEqual(report["slots"]["returns_policy"]["status"], "UNKNOWN_TERMS")
        self.assertEqual(report["slots"]["delivery_sla"]["status"], "INCOMPLETE_SKU_COVERAGE")

    def test_intake_rejects_bad_source_and_preserves_all_existing_pins_and_bytes(self):
        self.start()
        self.intake()
        for key, value, code in (
            ("site", "ID", "POLICY_FOREIGN_SCOPE"),
            ("shop", "FOREIGN", "POLICY_FOREIGN_SCOPE"),
            ("category", "FOREIGN", "POLICY_FOREIGN_SCOPE"),
            ("policy_source_kind", "live", "POLICY_UNTRUSTED_SOURCE"),
            ("policy_authority_role", "other", "POLICY_UNTRUSTED_SOURCE"),
            ("platform_policy_verified", True, "POLICY_UNTRUSTED_SOURCE"),
            ("execution_authorized", True, "POLICY_UNTRUSTED_SOURCE"),
            ("sku_revisions", STORAGE["sku_revisions"][:1], "POLICY_INVALID_SKU_COVERAGE"),
            ("sku_revisions", [{**item, "sku_revision": 2} for item in STORAGE["sku_revisions"]],
             "POLICY_INVALID_SKU_COVERAGE"),
            ("preselected", {}, "POLICY_INVALID_SOURCE"),
        ):
            with self.subTest(key=key):
                values = seal({**deepcopy(STORAGE), key: value})
                self.rejected(encode(self.source(values, revision=2)), code)
        altered = {**STORAGE, "source_sha256": "f" * 64}
        self.rejected(encode(self.source(altered, revision=2)), "POLICY_INVALID_DIGEST")
        wrong = self.source(revision=2)
        wrong["references"].pop()
        self.rejected(encode(wrong), "POLICY_VARIANT_SOURCE_MISMATCH")
        default = deepcopy(STORAGE)
        default["slots"]["returns_policy"]["choices"][0]["default"] = True
        self.rejected(encode(self.source(seal(default), revision=2)), "POLICY_INVALID_CHOICE")
        reused_ref = deepcopy(STORAGE)
        reused_ref["slots"]["returns_policy"]["choices"][0].update(
            ref(reused_ref["slots"]["cod_fulfilment"]["choices"][0]))
        self.rejected(encode(self.source(seal(reused_ref), revision=2)), "POLICY_INVALID_CHOICE")
        missing_rule = deepcopy(STORAGE)
        missing_rule["slots"]["category_certification"]["inapplicability"] = None
        self.rejected(encode(self.source(seal(missing_rule), revision=2)),
                      "POLICY_INVALID_INAPPLICABILITY")

    def test_intake_expiry_is_exclusive_and_expired_policy_can_be_replaced(self):
        self.start()
        clock = stamp(FIRST)
        invalid = seal({**STORAGE, "observed_at": (clock - timedelta(minutes=15)).isoformat(),
                        "valid_until": FIRST})
        self.rejected(encode(self.source(invalid)), "SOURCE_EXPIRED")
        future = seal({**STORAGE, "observed_at": (clock + timedelta(minutes=1)).isoformat()})
        self.rejected(encode(self.source(future)), "SOURCE_CLOCK_ROLLBACK")
        old = seal({**STORAGE, "observed_at": FIRST,
                    "valid_until": (clock + timedelta(minutes=1)).isoformat()})
        self.intake(old)
        self.assertEqual(self.validate(choose(old))["status"], "VALID")
        self.case.now = old["valid_until"]
        self.assert_code("SOURCE_EXPIRED", self.validate, choose(old))
        fresh = seal({**STORAGE, "observed_at": self.case.now, "version": "v2"})
        self.intake(fresh, revision=2)
        self.assertEqual(self.validate(choose(fresh))["policy"]["version"], "v2")

    def test_stale_variant_pins_and_legacy_bypass_fail_on_read(self):
        self.start()
        self.intake()
        self.revision += 1
        self.replace_variants("HOME_STORAGE", 2)
        self.assert_code("POLICY_VARIANT_SOURCE_MISMATCH", self.validate, choose(STORAGE))
        malformed = self.source(seal({**STORAGE, "platform_policy_verified": True}), revision=2)
        self.store.intake(self.case.first, encode(malformed), origin=ORIGIN)
        self.assert_code("POLICY_UNTRUSTED_SOURCE", self.validate, choose(STORAGE))

    def test_malformed_json_fails_closed_without_type_errors(self):
        self.start()
        for data in (b"{", b"[]", b'{"key": 1, "key": 2}', b"null"):
            self.rejected(data, "INVALID_SOURCE")
        for key, value, code in (
            ("sku_revisions", [{"sku_id": [], "sku_revision": {}}], "POLICY_INVALID_SKU_COVERAGE"),
            ("slots", [], "POLICY_INVALID_SLOTS"),
            ("exclusions", [[{"slot": [], "id": "x", "version": {}}, {}]], "POLICY_INVALID_EXCLUSIONS"),
            ("id", {}, "POLICY_INVALID_SOURCE"),
        ):
            self.rejected(encode(self.source(seal({**STORAGE, key: value}))), code)
        self.intake()
        for value in ([], {}, {"id": [], "version": {}}, {"id": "cod-available", "version": 1}):
            result = self.validate({**choose(STORAGE), "cod_fulfilment": value})
            self.assertEqual(result["slots"]["cod_fulfilment"]["status"], "INELIGIBLE_SELECTION")

    def test_all_fifty_rows_including_zero_stock_are_covered(self):
        self.start(count=50)
        rows = variants.evaluate_variants(self.case.app, self.case.first)["rows"]
        coverage = [{key: row["seller_identity"][key] for key in ("sku_id", "sku_revision")}
                    for row in rows]
        self.assertEqual(sum(row["stock"] == 0 for row in rows), 49)
        values = deepcopy(STORAGE)
        values["sku_revisions"] = coverage
        for rule in values["slots"].values():
            for choice in rule["choices"]:
                choice["sku_revisions"] = coverage
        self.intake(seal(values))
        self.assertEqual(self.validate(choose(values))["status"], "VALID")
        values["slots"]["warranty_policy"]["choices"][0]["sku_revisions"] = coverage[:-1]
        self.intake(seal(values), revision=2)
        self.assertEqual(self.validate(choose(values))["slots"]["warranty_policy"]["status"],
                         "INCOMPLETE_SKU_COVERAGE")

    def test_selection_rechecks_current_m1_after_an_adverse_observation(self):
        self.start()
        self.intake()
        picks = choose(STORAGE)
        self.assertEqual(self.validate(picks)["status"], "VALID")
        self.case.successor(stop=True)
        self.assert_code("SUPERSEDED_SCREENING", self.validate, picks)


def main():
    if not sys.dont_write_bytecode or not sys.flags.utf8_mode:
        raise SystemExit("Run with python -B -X utf8.")
    sys.addaudithook(record_writes)
    result = unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(PoliciesTest))
    root = Path(m1.ROOT)
    caches = sum(1 for _ in root.rglob("__pycache__"))
    bytecode = sum(1 for _ in root.rglob("*.pyc"))
    print(json.dumps({"tests": result.testsRun, "skipped": len(result.skipped),
                      "failures": len(result.failures) + len(result.errors),
                      "__pycache__": caches, "pyc": bytecode,
                      "outbound_network_calls": len(EGRESS)}, sort_keys=True))
    return int(not result.wasSuccessful() or bool(result.skipped or caches or bytecode or EGRESS))


if __name__ == "__main__":
    raise SystemExit(main())
