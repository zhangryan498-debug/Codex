"""Verify 2.3 against real custody and the independent v1.1 handoff oracle."""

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

from m2_case import EXPIRES, FIRST, M2Case, SELLER, m1
from verify_m1_draft_route import ACTIVE_WRITES, record_writes, snapshot
from verify_m2_sources import ORIGIN, SELLER_BYTES, floor_values, price_oracle
from workflow_lead_weekly import encode
from workflow_live_rehearsal import stamp
from workflow_m2_context import BindingError
from workflow_m2_sources import SourceStore
import workflow_m2_variants as variants


def matrix(count=2, axes=2):
    colors = [f"Color {i}" for i in range(max(count, 2))]
    all_axes = [{"name": "Color", "values": colors}, {"name": "Size", "values": ["Small", "Large"]},
                {"name": "Texture", "values": ["Plain"]}][:axes]
    combinations = [[color, ["Small", "Large"][i % 2], "Plain"][:axes]
                    for i, color in enumerate(colors[:count])]
    rows = [
        {"seller_identity": SELLER if i == 0 else {**SELLER, "sku_id": f"SYN-SIBLING-{i}"},
         "axis_values": values.copy(), "package_weight_g": 180 + i,
         "dimensions_cm": [24, 16, 9], "packaged_dimensions_cm": None,
         "price_cents": 1250, "stock": 0 if i else 25}
        for i, values in enumerate(combinations)
    ]
    return {"axes": all_axes, "allowed_tuples": combinations, "rows": deepcopy(rows)}


def oracle(offer, now):
    return price_oracle.validate(offer["authority"], offer["packet"], "tiktok-shop-ops",
                                 now, offer["source_input"], offer["calculation"])


def seal_offer(offer):
    authority, packet, inputs, calculation = (
        offer[key] for key in ("authority", "packet", "source_input", "calculation"))
    calculation["input_sha256"] = authority["input_sha256"] = price_oracle.digest(inputs)
    authority["calculation_sha256"] = price_oracle.digest(calculation)
    packet.update(authority_sha256=price_oracle.digest(authority),
                  input_sha256=authority["input_sha256"], payload=deepcopy(authority))
    offer["receipt"] = oracle(offer, FIRST)
    return offer


def make_offer(identity=SELLER, *, price=1250, discount=50, floor=1200, inclusive=True,
               expires=EXPIRES, lower=None, supplemental=False):
    offer = floor_values(identity, expires)
    inputs = offer["source_input"]
    inputs.update(price_cents=price, discount_cents=discount)
    if supplemental:
        inputs["seller_identity"] = deepcopy(identity)
    offer["authority"].update(floor_cents=floor, floor_inclusive=inclusive)
    for key in ("authority", "calculation"):
        offer[key]["lower_bound_cents"] = price - discount if lower is None else lower
    return seal_offer(offer)


class VariantsTest(unittest.TestCase):
    def setUp(self):
        profile = self.enterContext(TemporaryDirectory(prefix="dt-m2-variants-"))
        self.case = M2Case(profile)
        self.addCleanup(self.case.close)
        self.record = self.case.decide(self.case.first)
        self.case.save_draft(self.case.first, self.record)
        self.store = SourceStore(self.case.app)
        self.revision = 0

    def publish_seller(self, variant_matrix, expires):
        self.revision += 1
        seller = json.loads(SELLER_BYTES)
        seller.update(revision=self.revision, valid_until=expires)
        seller["values"]["variant_matrix"] = variant_matrix
        return self.store.intake(self.case.first, encode(seller), origin=ORIGIN)["source"]

    def floor_bytes(self, seller_pin, *, primary=None, supplemental, expires=EXPIRES, revision=None):
        floor = deepcopy(make_offer(expires=expires) if primary is None else primary)
        floor["variant_offers"] = supplemental
        source = {**json.loads(SELLER_BYTES), "kind": "floor", "source_kind": "synthetic_offline",
                  "revision": self.revision if revision is None else revision, "valid_until": expires,
                  "source_ref": "SYN-M2-K-FLOOR", "values": floor, "references": [seller_pin]}
        return encode(source)

    def floor_fixture(self, variant_matrix, *, primary=None, supplemental=None, expires=EXPIRES):
        seller_pin = self.publish_seller(variant_matrix, expires)
        if supplemental is None:
            supplemental = [make_offer(row["seller_identity"], supplemental=True)
                            for row in variant_matrix["rows"]
                            if isinstance(row.get("seller_identity"), dict)
                            and row["seller_identity"] != SELLER]
        return seller_pin, self.floor_bytes(seller_pin, primary=primary, supplemental=supplemental,
                                            expires=expires)

    def checked_intake(self, raw, **kwargs):
        return variants.intake_variant_floor(self.case.app, self.case.first, raw, origin=ORIGIN, **kwargs)

    def publish(self, variant_matrix, **kwargs):
        seller_pin, raw = self.floor_fixture(variant_matrix, **kwargs)
        return seller_pin, self.checked_intake(raw)["source"]

    def publish_malformed(self, variant_matrix, **kwargs):
        # Model legacy custody bytes to exercise read-only rejection independently of checked intake.
        seller_pin, raw = self.floor_fixture(variant_matrix, **kwargs)
        return seller_pin, self.store.intake(self.case.first, raw, origin=ORIGIN)["source"]

    def floor_state(self):
        return (self.store.active(self.case.first),
                {path.relative_to(self.store.root): path.read_bytes()
                 for path in self.store.root.glob("*.floor.*/*.receipt")})

    def assert_intake_rejected(self, code, raw):
        before = self.floor_state()
        writes = []
        with patch.dict(ACTIVE_WRITES, {self.case.profile: writes}), patch.object(SourceStore, "intake") as publish:
            with self.assertRaises(BindingError) as caught:
                self.checked_intake(raw)
            publish.assert_not_called()
        self.assertEqual(caught.exception.code, code)
        self.assertEqual(writes, [])
        self.assertEqual(self.floor_state(), before)

    def evaluate(self, screening=None, **kwargs):
        before = snapshot(self.case.profile)
        writes = []
        try:
            with patch.dict(ACTIVE_WRITES, {self.case.profile: writes}):
                return variants.evaluate_variants(self.case.app, screening or self.case.first, **kwargs)
        finally:
            self.assertEqual(writes, [])
            self.assertEqual(snapshot(self.case.profile), before)

    def blocked(self, code, *args, **kwargs):
        with self.assertRaises(BindingError) as caught:
            self.evaluate(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)

    def assert_parity(self, row, offer, now=FIRST):
        receipt = oracle(offer, now)
        self.assertEqual((receipt["field_gate"], receipt["system_receipt"], receipt["errors"]),
                         ("pass", "accepted", []))
        self.assertEqual(row["floor_evidence_sha256"], {
            field: receipt[field] for field in row["floor_evidence_sha256"]})
        self.assertEqual(row["floor_cents"], offer["authority"]["floor_cents"])
        self.assertEqual(row["lower_bound_cents"], offer["source_input"]["price_cents"]
                         - offer["source_input"]["discount_cents"])

    def test_order_exact_rows_no_cartesian_and_preserve_zero(self):
        model = matrix()
        model["rows"].reverse()
        sibling = make_offer(model["rows"][0]["seller_identity"], supplemental=True)
        seller, floor = self.publish(model, supplemental=[sibling])
        result = self.evaluate()
        self.assertEqual(result["axes"], model["axes"])
        self.assertEqual(result["seller_source"], seller)
        self.assertEqual(result["floor_source"], floor)
        rows = result["rows"]
        self.assertEqual(result["status"], "VALID")
        self.assertEqual([row["axis_values"] for row in rows], model["allowed_tuples"])
        self.assertEqual([row["stock"] for row in rows], [25, 0])
        self.assertEqual([row["selected_m1_sku"] for row in rows], [True, False])
        self.assertEqual([row["simulation_only_sibling"] for row in rows], [False, True])
        for row, source in zip(rows, reversed(model["rows"])):
            for key in ("seller_identity", "package_weight_g", "dimensions_cm",
                        "packaged_dimensions_cm", "price_cents"):
                self.assertEqual(row[key], source[key])
            self.assertEqual(row["currency"], "PHP")
            self.assertEqual(row["status"], "VALID")
            self.assertEqual(row["seller_source_sha256"], seller["sha256"])
            self.assertEqual(row["floor_source_sha256"], floor["sha256"])
            self.assertRegex(row["row_ref"], r"^[0-9a-f]{64}$")
        self.assert_parity(rows[0], make_offer())
        self.assert_parity(rows[1], sibling)
        self.case.close()
        self.case.open()
        self.assertEqual(self.evaluate(), result)

    def test_axis_counts(self):
        for count in (0, 1, 2, 3):
            with self.subTest(count=count):
                if count in (1, 2):
                    self.publish(matrix(axes=count))
                    self.assertEqual(len(self.evaluate()["axes"]), count)
                else:
                    self.publish_malformed(matrix(axes=count))
                    self.blocked("VARIANT_AXIS_COUNT")

    def test_row_counts(self):
        for count in (0, 1, 2, 50, 51):
            with self.subTest(count=count):
                if 1 <= count <= 50:
                    self.publish(matrix(count))
                    self.assertEqual(len(self.evaluate()["rows"]), count)
                else:
                    self.publish_malformed(matrix(count))
                    self.blocked("VARIANT_ROW_COUNT")

    def test_complete_50_row_edit(self):
        model = matrix(50)
        options = [make_offer(row["seller_identity"], price=1300, supplemental=True)
                   for row in model["rows"]]
        siblings = [make_offer(row["seller_identity"], supplemental=True) for row in model["rows"][1:]]
        self.publish(model, supplemental=[*siblings, *options])
        rows = self.evaluate()["rows"]
        edits = {row["row_ref"]: 1300 for row in rows}
        self.assertEqual(len(edits), 50)
        self.assertLess(len(encode(edits)), 12288)
        edited = self.evaluate(price_edits=edits)["rows"]
        self.assertEqual([row["price_cents"] for row in edited], [1300] * 50)
        self.assertEqual([row["row_ref"] for row in edited], list(edits))
        for row, offer in zip(edited, options):
            self.assert_parity(row, offer)

    def test_stock_invalid_and_all_zero(self):
        for value in (None, -1, False, 1.5):
            with self.subTest(stock=value):
                model = matrix()
                if value is None:
                    del model["rows"][0]["stock"]
                else:
                    model["rows"][0]["stock"] = value
                self.publish_malformed(model)
                self.blocked("VARIANT_INVALID_STOCK")
        model = matrix()
        model["rows"][0]["stock"] = 0
        self.publish_malformed(model)
        self.blocked("VARIANT_NO_SELLABLE_STOCK")

    def test_packaged_grams_are_required_and_not_derived(self):
        for value in (None, False, 180.0, 0, -180, 181):
            with self.subTest(grams=value):
                model = matrix()
                if value is None:
                    del model["rows"][0]["package_weight_g"]
                else:
                    model["rows"][0]["package_weight_g"] = value
                self.publish_malformed(model)
                self.blocked("VARIANT_INVALID_PACKAGE_WEIGHT")

    def test_dimensions_are_positive_cm_or_null(self):
        model = matrix()
        model["rows"][1]["dimensions_cm"] = None
        model["rows"][1]["packaged_dimensions_cm"] = [21.5, 4, 7]
        self.publish(model)
        row = self.evaluate()["rows"][1]
        self.assertIsNone(row["dimensions_cm"])
        self.assertEqual(row["packaged_dimensions_cm"], [21.5, 4, 7])
        for value in ([True, 4, 7], [0, 4, 7], [4, 7], "21x4x7"):
            with self.subTest(dimensions=value):
                model["rows"][1]["packaged_dimensions_cm"] = value
                self.publish_malformed(model)
                self.blocked("VARIANT_INVALID_DIMENSIONS")

    def test_duplicate_axes_values_skus_and_tuples(self):
        for case in ("axis", "option", "sku", "row tuple", "allowed tuple"):
            with self.subTest(duplicate=case):
                model = matrix()
                expected = "VARIANT_DUPLICATE_LABEL"
                if case == "axis":
                    model["axes"][1]["name"] = " COLOR "
                elif case == "option":
                    model["axes"][0]["values"].append(" cOLOR   0 ")
                elif case == "sku":
                    expected = "VARIANT_DUPLICATE_SKU"
                    model["rows"][1]["seller_identity"]["sku_id"] = SELLER["sku_id"].lower()
                elif case == "row tuple":
                    expected = "VARIANT_DUPLICATE_TUPLE"
                    model["rows"][1]["axis_values"] = [" color  0 ", " SMALL "]
                else:
                    expected = "VARIANT_DUPLICATE_TUPLE"
                    model["allowed_tuples"][1] = [" color  0 ", " SMALL "]
                self.publish_malformed(model, supplemental=[])
                self.blocked(expected)

    def test_missing_or_unknown_combination(self):
        model = matrix()
        model["rows"].pop()
        self.publish_malformed(model)
        self.blocked("VARIANT_TUPLE_COVERAGE")
        for combination, error in (
            (["Color 1"], "VARIANT_INVALID_TUPLE"),
            (["Color 1", "Unknown"], "VARIANT_INVALID_TUPLE"),
            (["Color 0", "Large"], "VARIANT_TUPLE_COVERAGE"),
        ):
            with self.subTest(combination=combination):
                model = matrix()
                model["rows"][1]["axis_values"] = combination
                self.publish_malformed(model)
                self.blocked(error)

    def test_selected_identity_and_sibling_scope(self):
        for key, value, error in (
            ("sku_id", "SYN-OTHER", "VARIANT_SELECTED_SKU_REQUIRED"),
            ("sku_revision", 7, "VARIANT_INVALID_IDENTITY"),
            ("sku_revision", True, "VARIANT_INVALID_IDENTITY"),
            ("seller_shop", "FOREIGN", "VARIANT_FOREIGN_SELLER"),
            ("product_id", "FOREIGN", "VARIANT_FOREIGN_SELLER"),
            ("workspace_id", "FOREIGN", "VARIANT_FOREIGN_SELLER"),
        ):
            with self.subTest(field=key):
                model = matrix()
                row = model["rows"][0 if key.startswith("sku") else 1]
                row["seller_identity"][key] = value
                self.publish_malformed(model, supplemental=[])
                self.blocked(error)

    def test_missing_sources_and_missing_sibling_evidence(self):
        self.blocked("VARIANT_MISSING_SOURCE")
        self.publish(matrix(), supplemental=[])
        self.blocked("VARIANT_MISSING_PRICE_EVIDENCE")

    def test_price_edits_use_evidenced_prices_and_scoped_refs(self):
        edit = make_offer(price=1300, supplemental=True)
        self.publish(matrix(), supplemental=[edit, make_offer(matrix()["rows"][1]["seller_identity"],
                                                               supplemental=True)])
        rows = self.evaluate()["rows"]
        ref = rows[0]["row_ref"]
        self.assertEqual(rows[0]["price_choices_cents"], [1250, 1300])
        self.assert_parity(self.evaluate(price_edits={ref: 1300})["rows"][0], edit)
        for valid_type_unsupported in (1199, 1249, 1400):
            self.blocked("VARIANT_UNSUPPORTED_PRICE", price_edits={ref: valid_type_unsupported})
        for invalid in (False, 0, -1, 1300.0, "1300", None):
            self.blocked("VARIANT_INVALID_PRICE", price_edits={ref: invalid})
        self.blocked("VARIANT_UNKNOWN_ROW_REFERENCE", price_edits={rows[1]["row_ref"]: 1300, "x": 1300})
        self.blocked("VARIANT_INVALID_PRICE_EDITS", price_edits=[ref, 1300])
        self.publish(matrix())
        self.blocked("VARIANT_UNKNOWN_ROW_REFERENCE", price_edits={ref: 1250})

    def test_invalid_source_price_and_unbound_quoted_price(self):
        for value in (False, 0, -1, 1250.0, None, 1300):
            with self.subTest(price=value):
                model = matrix()
                model["rows"][0]["price_cents"] = value
                self.publish_malformed(model)
                code = "VARIANT_MISSING_PRICE_EVIDENCE" if value == 1300 else "VARIANT_INVALID_PRICE"
                self.blocked(code)

    def test_floor_boundary_matches_oracle(self):
        for price, inclusive, accepted in ((1200, True, True), (1200, False, False),
                                          (1201, False, True), (1199, True, False)):
            with self.subTest(price=price, inclusive=inclusive):
                model = matrix()
                sibling = model["rows"][1]
                sibling["price_cents"] = price
                offer = make_offer(sibling["seller_identity"], price=price, discount=0,
                                   inclusive=inclusive, supplemental=True)
                checked = oracle(offer, FIRST)
                self.assertEqual(checked["system_receipt"], "accepted" if accepted else "rejected")
                if accepted:
                    _, floor = self.publish(model, supplemental=[offer])
                    result = self.evaluate()
                    self.assertEqual(result["floor_source"], floor)
                    row = result["rows"][1]
                    self.assertEqual(row["price_cents"], price)
                    self.assertIs(row["floor_inclusive"], inclusive)
                    self.assert_parity(row, offer)
                else:
                    self.assertIn({"field": "authority.lower_bound_cents", "kind": "floor_not_satisfied"},
                                  checked["errors"])
                    # A claimed success still cannot override the arithmetic or floor comparison.
                    offer["receipt"].update(field_gate="pass", system_receipt="accepted", errors=[])
                    self.publish_malformed(model, supplemental=[offer])
                    self.blocked("INVALID_SOURCE")

    def test_intake_rejects_invalid_offers_before_floor_publication(self):
        model = matrix()
        seller_pin, valid_floor = self.publish(model)
        sibling = model["rows"][1]["seller_identity"]
        good = make_offer(sibling, supplemental=True)
        bad_hash = deepcopy(good)
        bad_hash["receipt"]["packet_sha256"] = "0" * 64
        foreign = make_offer({**sibling, "seller_shop": "OTHER"}, supplemental=True)
        unknown_sku = make_offer({**sibling, "sku_id": "UNKNOWN"}, supplemental=True)
        false_bound = make_offer(sibling, price=1300, discount=125, lower=1200, supplemental=True)
        exclusive = make_offer(sibling, price=1300, discount=100, inclusive=False, supplemental=True)
        oracle_result = oracle(exclusive, FIRST)
        self.assertEqual(oracle_result["system_receipt"], "rejected")
        self.assertIn({"field": "authority.lower_bound_cents", "kind": "floor_not_satisfied"},
                      oracle_result["errors"])
        exclusive["receipt"].update(field_gate="pass", system_receipt="accepted", errors=[])
        for code, invalid in (
            ("VARIANT_INVALID_FLOOR", {"lower_bound_verified": True}),
            ("INVALID_SOURCE", bad_hash),
            ("VARIANT_FOREIGN_FLOOR", foreign),
            ("VARIANT_INVALID_FLOOR", unknown_sku),
            ("VARIANT_INVALID_FLOOR_CALCULATION", false_bound),
            ("INVALID_SOURCE", exclusive),
        ):
            with self.subTest(code=code, offer=invalid.get("authority")):
                raw = self.floor_bytes(seller_pin, supplemental=[good, invalid], revision=2)
                self.assert_intake_rejected(code, raw)
                self.assertEqual(self.evaluate()["floor_source"], valid_floor)
        bad_primary = make_offer(discount=75, lower=1200)
        raw = self.floor_bytes(seller_pin, primary=bad_primary, supplemental=[good], revision=2)
        self.assert_intake_rejected("VARIANT_INVALID_FLOOR_CALCULATION", raw)

    def test_intake_rejects_stale_seller_pin(self):
        model = matrix()
        old_seller, _ = self.publish(model)
        self.publish(model)
        sibling = make_offer(model["rows"][1]["seller_identity"], supplemental=True)
        raw = self.floor_bytes(old_seller, supplemental=[sibling], revision=3)
        self.assert_intake_rejected("VARIANT_FLOOR_SELLER_MISMATCH", raw)

    def test_intake_checks_trusted_time_and_can_replace_expired_floor(self):
        model = matrix()
        sibling = model["rows"][1]["seller_identity"]
        expires = (stamp(FIRST) + timedelta(seconds=2)).isoformat()
        seller_pin, _ = self.publish(model)
        self.case.now = expires
        expired_sibling = make_offer(sibling, expires=expires, supplemental=True)
        raw = self.floor_bytes(seller_pin, supplemental=[expired_sibling], revision=2)
        self.assert_intake_rejected("VARIANT_FLOOR_EXPIRED", raw)

        expired_primary = make_offer(expires=expires)
        sibling_offer = make_offer(sibling, supplemental=True)
        self.case.now = FIRST
        raw = self.floor_bytes(seller_pin, primary=expired_primary, supplemental=[sibling_offer], revision=2)
        self.checked_intake(raw)
        self.case.now = expires
        raw = self.floor_bytes(seller_pin, supplemental=[sibling_offer], revision=3)
        app = self.case.app
        with patch.object(app, "m1_clock", wraps=app.m1_clock) as clock:
            replacement = self.checked_intake(raw)["source"]
            clock.assert_called_once_with()
        self.assertEqual(self.evaluate()["floor_source"], replacement)

    def test_independent_arithmetic_catches_a_hash_consistent_false_bound(self):
        sibling = matrix()["rows"][1]["seller_identity"]
        offer = make_offer(sibling, discount=75, lower=1200, supplemental=True)
        self.assertEqual(oracle(offer, FIRST)["system_receipt"], "accepted")
        self.publish_malformed(matrix(), supplemental=[offer])
        self.blocked("VARIANT_INVALID_FLOOR_CALCULATION")

    def test_hashes_and_accepted_receipt_are_checked_per_offer(self):
        sibling = matrix()["rows"][1]["seller_identity"]
        for record, field, value in (
            ("authority", "floor_cents", 1199), ("packet", "packet_id", "REPLACED"),
            ("source_input", "price_cents", 1300), ("calculation", "lower_bound_cents", 1201),
            ("receipt", "field_gate", "fail"), ("receipt", "system_receipt", "rejected"),
            ("receipt", "errors", [{"field": "price"}]), ("receipt", "packet_sha256", "0" * 64),
            ("authority", "lower_bound_verified", False),
        ):
            with self.subTest(record=record, field=field):
                offer = make_offer(sibling, supplemental=True)
                offer[record][field] = value
                self.publish_malformed(matrix(), supplemental=[offer])
                self.blocked("INVALID_SOURCE")
        self.publish_malformed(matrix(), supplemental=[{"lower_bound_verified": True}])
        self.blocked("VARIANT_INVALID_FLOOR")

    def test_resealed_foreign_subjects_and_basis_are_rejected(self):
        sibling = matrix()["rows"][1]["seller_identity"]
        for changed in ({"country": "CN"}, {"currency": "CNY"}, {"revision": 3},
                        {"floor_basis": "merchant_net_per_unit"}, {"floor_scope": "order"}):
            with self.subTest(changed=changed):
                offer = make_offer(sibling, supplemental=True)
                for key in ("authority", "calculation", "source_input"):
                    offer[key].update(changed)
                self.publish_malformed(matrix(), supplemental=[seal_offer(offer)])
                self.blocked("INVALID_SOURCE")
        offer = make_offer(sibling, supplemental=True)
        offer["source_input"]["seller_identity"]["seller_shop"] = "OTHER"
        self.publish_malformed(matrix(), supplemental=[seal_offer(offer)])
        self.blocked("VARIANT_FOREIGN_FLOOR")

    def test_primary_optional_identity_cannot_contradict_custody(self):
        offer = make_offer()
        offer["source_input"]["seller_identity"] = {**SELLER, "product_id": "OTHER"}
        self.publish_malformed(matrix(1), primary=seal_offer(offer))
        self.blocked("VARIANT_FOREIGN_FLOOR")

    def test_floor_input_amounts_are_exact_centavos(self):
        for field, value in (("price_cents", True), ("price_cents", 1250.0),
                             ("discount_cents", False), ("discount_cents", 50.0),
                             ("discount_cents", -1), ("discount_cents", 1251)):
            with self.subTest(field=field, value=value):
                offer = make_offer()
                offer["source_input"][field] = value
                self.publish_malformed(matrix(1), primary=seal_offer(offer))
                self.blocked("VARIANT_INVALID_FLOOR_INPUT")

    def test_duplicate_offer_for_same_price_is_ambiguous(self):
        self.publish_malformed(matrix(1), supplemental=[make_offer(supplemental=True)])
        self.blocked("VARIANT_DUPLICATE_PRICE_EVIDENCE")

    def test_supplemental_floor_expires_at_exclusive_bound(self):
        expires = (stamp(FIRST) + timedelta(seconds=2)).isoformat()
        sibling = matrix()["rows"][1]["seller_identity"]
        offer = make_offer(sibling, expires=expires, supplemental=True)
        self.publish(matrix(), supplemental=[offer])
        self.assert_parity(self.evaluate()["rows"][1], offer)
        self.case.now = (stamp(FIRST) + timedelta(seconds=1)).isoformat()
        self.assert_parity(self.evaluate()["rows"][1], offer, self.case.now)
        self.case.now = expires
        self.assertEqual(oracle(offer, expires)["system_receipt"], "rejected")
        self.blocked("VARIANT_FLOOR_EXPIRED")

    def test_active_custody_interval_is_half_open(self):
        expires = (stamp(FIRST) + timedelta(seconds=2)).isoformat()
        self.publish(matrix(1), expires=expires)
        self.assertEqual(self.evaluate()["status"], "VALID")
        self.case.now = expires
        self.blocked("SOURCE_EXPIRED")

    def test_profile_custody_rejects_changed_bytes(self):
        _, pin = self.publish(matrix())
        active = self.store.active(self.case.first)
        artifact = self.store.root / f"{active['binding_sha256']}.floor.{pin['revision']}" / (
            pin["sha256"] + ".receipt")
        artifact.write_bytes(artifact.read_bytes() + b"\n")
        self.blocked("INVALID_SOURCE_DIGEST")

    def test_clock_is_sampled_once_under_shared_gate(self):
        self.publish(matrix())
        app = self.case.app
        calls = []

        def clock():
            self.assertTrue(app.gate._is_owned())
            calls.append(FIRST)
            self.assertEqual(len(calls), 1)
            return FIRST

        with patch.object(app, "m1_clock", clock):
            self.assertEqual(self.evaluate()["status"], "VALID")
            self.assertEqual(calls, [FIRST])
            calls.clear()
            self.blocked("VARIANT_UNKNOWN_ROW_REFERENCE", price_edits={"unknown": 1250})
            self.assertEqual(calls, [FIRST])
            with app.gate:
                self.assertEqual(self.evaluate(now=FIRST)["status"], "VALID")
            self.assertEqual(calls, [FIRST])

    def test_active_m1_binding_required_after_stop(self):
        self.publish(matrix())
        self.evaluate()
        second = self.case.successor(stop=True)
        self.blocked("SUPERSEDED_SCREENING")
        self.blocked("ELIMINATE_RED_LINE", second)


def main():
    if not sys.dont_write_bytecode or not sys.flags.utf8_mode:
        raise SystemExit("Run with python -B -X utf8.")
    sys.addaudithook(record_writes)
    result = unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(VariantsTest))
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
