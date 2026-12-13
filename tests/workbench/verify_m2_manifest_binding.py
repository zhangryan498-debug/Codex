"""Offline verification of visual custody, readback and the generation hold."""

from copy import deepcopy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zlib import crc32

from verify_m2_context import EGRESS, block_egress

if __name__ == "__main__":
    sys.addaudithook(block_egress)

from m2_case import FIRST, M2Case, SELLER, m1
from verify_m1_draft_route import ACTIVE_WRITES, record_writes, snapshot
from verify_m2_manifest import canonical_payload_digest
from verify_m2_sources import ORIGIN, SELLER_BYTES
from verify_m2_variants import make_offer, matrix
from workflow_lead_weekly import encode
from workflow_m1_seller_mapping import digest
from workflow_m2_context import BindingError
import workflow_m2_manifest as visual
from workflow_m2_sources import SourceStore
from workflow_m2_variants import evaluate_variants, intake_variant_floor


ROOT = Path(m1.ROOT)
FIXTURES = ROOT / "tests" / "workbench" / "fixtures" / "m2"
MANIFEST = json.loads((FIXTURES / "ph-manifest.json").read_bytes())
CLAIMS = json.loads((FIXTURES / "ph-claims.json").read_bytes())
DETAIL = MANIFEST["long_detail"]
DESCRIPTION = DETAIL["product_description"]
SIZE = next(row for row in DETAIL["modules"] if row["module"] == "size_choice")
SOURCE_REFS = {
    DESCRIPTION["source_ref"]: {"field": "description", "unit": "en-PH_text"},
    SIZE["fact_ref"]: SIZE["inapplicability_evidence"],
}
PRICE = DETAIL["typed_facts"]["price"]["amount_minor"]
ABSENT = object()


def restamp(values):
    manifest, claims = values["manifest"], values["claims"]
    manifest["canonical_payload_sha256"] = canonical_payload_digest(manifest)
    claims["manifest_pin"]["manifest_canonical_sha256"] = manifest["canonical_payload_sha256"]
    claims["canonical_payload_sha256"] = canonical_payload_digest(claims)


class ManifestBindingTest(unittest.TestCase):
    def setUp(self):
        profile = self.enterContext(TemporaryDirectory(prefix="dt-m2i-profile-"))
        self.case = M2Case(profile)
        self.addCleanup(self.case.close)
        self.app = self.case.app
        self.screening = self.case.first
        self.decision = self.case.decide(self.screening)
        self.decision_id = self.decision["decision_id"]
        self.case.save_draft(self.screening, self.decision)
        self.store = SourceStore(self.app)

    def configure(self, *, revision=1, description=DESCRIPTION["text"],
                  refs=SOURCE_REFS, selected_price=PRICE, sibling=True, checked=True,
                  category="HOME_STORAGE", dimensions=(24, 16, 9), floor_valid_until=None):
        seller = json.loads(SELLER_BYTES)
        model = matrix()
        model["rows"][0].update(price_cents=selected_price, dimensions_cm=list(dimensions))
        seller.update(revision=revision)
        seller["values"].update(
            variant_matrix=model, visual_source_refs=deepcopy(refs), category_id=category,
            title_choices={"short": "Desk Organizer Pouch"},
        )
        if description is ABSENT:
            del seller["values"]["description"]
        else:
            seller["values"]["description"] = description
        seller_pin = self.store.intake(self.screening, encode(seller), origin=ORIGIN)["source"]

        selected_offer = make_offer(price=selected_price, discount=0)
        selected_offer["variant_offers"] = [make_offer(price=PRICE + 100, discount=0, supplemental=True)]
        if sibling:
            identity = model["rows"][1]["seller_identity"]
            selected_offer["variant_offers"].append(make_offer(identity, supplemental=True))
        floor = {**seller, "kind": "floor", "source_kind": "synthetic_offline",
                 "source_ref": "SYN-K-FLOOR", "references": [seller_pin], "values": selected_offer}
        if floor_valid_until is not None:
            floor["valid_until"] = floor_valid_until
        if checked:
            floor_pin = intake_variant_floor(self.app, self.screening, encode(floor), origin=ORIGIN)["source"]
        else:
            floor_pin = self.store.intake(self.screening, encode(floor), origin=ORIGIN)["source"]
        return {**seller, "kind": "visual", "source_ref": "SYN-I-VISUAL",
                "references": [seller_pin, floor_pin],
                "values": {"manifest": deepcopy(MANIFEST), "claims": deepcopy(CLAIMS)}}

    def intake(self, row, *, origin=ORIGIN):
        return visual.intake_visual_manifest(self.app, self.screening, encode(row), origin=origin)

    def read_only(self, fn):
        before = snapshot(self.case.profile)
        writes = []
        try:
            with patch.dict(ACTIVE_WRITES, {self.case.profile: writes}):
                return fn()
        finally:
            self.assertEqual(writes, [])
            self.assertEqual(snapshot(self.case.profile), before)

    def evaluate(self, **kwargs):
        return self.read_only(lambda: visual.evaluate_manifest(self.app, self.screening, **kwargs))

    def invalid_intake(self, row, code, **kwargs):
        with patch.object(SourceStore, "intake") as unchecked:
            with self.assertRaisesRegex(BindingError, f"^{code}$"):
                self.read_only(lambda: self.intake(row, **kwargs))
            unchecked.assert_not_called()

    def assert_holds(self, result):
        self.assertEqual(result["manifest_status"], "MANIFEST_SPEC_ONLY")
        for flag in ("generation_receipt_present", "one_click_creation_verified",
                     "verified_front_photograph_claimed", "actual_angles_verified",
                     "rights_cleared", "upload_authorized", "commercial_signoff_claimed",
                     "listing_publish_allowed", "execution_authorized", "native_review_verified",
                     "platform_policy_verified"):
            self.assertIs(result[flag], False, flag)
        for key in ("generation_receipt_sha256", "main_bundle_sha256", "detail_bundle_sha256"):
            self.assertIsNone(result[key])
        self.assertEqual(result["generated_bundle_digests"], {
            "main_images_zip_sha256": None, "long_detail_zip_sha256": None,
        })
        self.assertEqual(result["hs_clearances"], dict.fromkeys(("HS-01", "HS-02", "HS-06", "HS-08"), False))

    def test_ordered_readback_and_idempotent_intake(self):
        row = self.configure()
        with patch.object(self.app, "m1_clock", side_effect=[FIRST]) as clock:
            receipt = self.intake(row)
            clock.assert_called_once_with()
        repeat = self.read_only(lambda: self.intake(row))
        self.assertIs(repeat["created"], False)
        self.assertEqual(receipt["source"], repeat["source"])
        with patch.object(self.app, "m1_clock", side_effect=[FIRST]) as clock:
            result = self.evaluate()
            clock.assert_called_once_with()
        self.assertEqual(result["visual_source"], receipt["source"])
        self.assertEqual(result["manifest_sha256"], canonical_payload_digest(MANIFEST))
        self.assertEqual(result["claims_sha256"], canonical_payload_digest(CLAIMS))
        self.assertEqual(result["seller_identity"], SELLER)
        self.assertEqual(result["title"], "Desk Organizer Pouch | 3 Compartments | 1 Piece")
        self.assertEqual(result["selected_sku_price"]["amount_minor"], PRICE)
        self.assertEqual(result["product_description"], DESCRIPTION)
        self.assertEqual(result["claims"], CLAIMS["claims"])
        self.assertEqual([slot["slot"] for slot in result["slots"]], list(visual.MAIN_SLOTS))
        self.assertEqual([module["module"] for module in result["modules"]], list(visual.DETAIL_MODULES))
        self.assertEqual(len(result["delivery_positions"]), 5)
        self.assertEqual(result["delivery_positions"][0]["role"], "cover")
        self.assertEqual(result["cover"]["sample_pixel_dimensions"], [100, 80])
        self.assertIsNone(result["slots"][1]["sample_sha256"])
        self.assertIsNone(result["slots"][1]["sample_pixel_dimensions"])
        self.assert_holds(result)
        old = self.evaluate(now=FIRST)
        self.case.close()
        self.case.open()
        self.app = self.case.app
        self.addCleanup(self.case.close)
        self.assertEqual(self.evaluate(), old)

    def test_no_visual(self):
        self.configure()
        with self.assertRaisesRegex(BindingError, "^VISUAL_MISSING_SOURCE$"):
            self.evaluate()

    def test_untrusted_and_invalid_inputs_never_displace(self):
        row = self.configure()
        self.intake(row)
        before = self.evaluate()
        row["revision"] += 1
        self.invalid_intake(row, "UNTRUSTED_SOURCE", origin="browser")
        for key, value, code in (
            ("values", [], "INVALID_SOURCE"),
            ("references", {}, "INVALID_SOURCE"),
            ("seller_identity", [], "FOREIGN_SOURCE"),
            ("source_kind", "browser", "UNTRUSTED_SOURCE"),
        ):
            with self.subTest(key=key):
                changed = {**row, key: value}
                self.invalid_intake(changed, code)
        for document in ("manifest", "claims"):
            for value in ([], {}, True):
                with self.subTest(document=document, value=value):
                    changed = deepcopy(row)
                    changed["values"][document] = value
                    code = "VISUAL_DIGEST_MISMATCH" if isinstance(value, dict) else "VISUAL_INVALID_DOCUMENT"
                    self.invalid_intake(changed, code)
        self.assertEqual(self.evaluate(), before)

    def test_resealed_mutations_rejected(self):
        row = self.configure()
        self.intake(row)
        row["revision"] += 1
        for path, replacement in (
            (("main_images", "cover", "background"), "#000000"),
            (("main_images", "cover", "declared_view"), "side"),
            (("main_images", "cover", "text_overlay_added"), True),
            (("main_images", "cover", "verified_front_photograph"), True),
            (("main_images", "cover", "sample_path"), "../outside.png"),
            (("main_images", "cover", "sample_path"),
             "tools/dt-client-poster-mvp/fixtures/CN.png"),
            (("main_images", "cover", "sample_path"), "https://example.invalid/photo.png"),
            (("main_images", "cover", "fixture_use_evidence_ref"), "UNLICENSED"),
            (("main_images", "slots", 1, "sample_sha256"), "a" * 64),
            (("main_images", "slots", 1, "sample_pixel_dimensions"), [100, 80]),
            (("main_images", "slots", 1, "copy", "subtitle"), "Guaranteed lifetime warranty"),
            (("main_images", "slots", 1, "copy", "subtitle"), "Only PHP 199"),
            (("main_images", "slots", 1, "copy", "subtitle"), "\u6536\u7eb3"),
            (("main_images", "slots", 1, "copy", "subtitle"), "Ships from mainland China"),
            (("main_images", "slots", 1, "copy", "units"), ["inches"]),
            (("main_images", "slots", 1, "copy", "source_refs"), ["FOREIGN"]),
            (("main_images", "delivery_position_count"), 6),
            (("m1a_matrix_pin", "case_pin", "seller_identity", "sku_revision"), 2),
            (("long_detail", "typed_facts", "price", "amount_minor"), PRICE + 100),
            (("long_detail", "product_description", "text"), ""),
            (("long_detail", "modules", 8, "inapplicability_evidence"), None),
            (("creation_proof", "generation_receipt_present"), True),
            (("creation_proof", "one_click_creation_verified"), True),
            (("creation_proof", "main_bundle_sha256"), "a" * 64),
            (("governance_and_rights", "rights_cleared"), True),
            (("governance_and_rights", "upload_authorized"), True),
            (("governance_and_rights", "commercial_signoff_claimed"), True),
            (("governance_and_rights", "hs_clearances", "HS-08"), True),
        ):
            with self.subTest(path=path, replacement=replacement):
                changed = deepcopy(row)
                target = changed["values"]["manifest"]
                for key in path[:-1]:
                    target = target[key]
                target[path[-1]] = replacement
                restamp(changed["values"])
                self.invalid_intake(changed, "VISUAL_SPEC_NOT_APPROVED")

    def test_resealed_cardinality_order_and_claim_drift(self):
        row = self.configure()
        for document, group, key in (
            ("manifest", "main_images", "slots"),
            ("manifest", "long_detail", "modules"),
            ("claims", None, "claims"),
        ):
            for fault in ("missing", "extra", "duplicate", "reordered"):
                with self.subTest(key=key, fault=fault):
                    changed = deepcopy(row)
                    target = changed["values"][document]
                    sequence = (target[group] if group else target)[key]
                    if fault == "missing":
                        sequence.pop()
                    elif fault == "extra":
                        sequence.append({})
                    elif fault == "duplicate":
                        sequence[-1] = deepcopy(sequence[0])
                    else:
                        sequence[0], sequence[1] = sequence[1], sequence[0]
                    restamp(changed["values"])
                    self.invalid_intake(changed, "VISUAL_SPEC_NOT_APPROVED")

    def test_legacy_visual_rechecks_digests_at_readback(self):
        row = self.configure()
        self.intake(row)
        row["revision"] += 1
        row["values"]["claims"]["claims"][0]["body"] = "Foreign copy"
        self.invalid_intake(row, "VISUAL_DIGEST_MISMATCH")
        self.store.intake(self.screening, encode(row), origin=ORIGIN)
        with self.assertRaisesRegex(BindingError, "^VISUAL_DIGEST_MISMATCH$"):
            self.evaluate()

    def test_k_requires_each_row_price_even_with_floor_custody(self):
        row = self.configure(sibling=False, checked=False)
        self.invalid_intake(row, "VARIANT_MISSING_PRICE_EVIDENCE")
        self.store.intake(self.screening, encode(row), origin=ORIGIN)
        with self.assertRaisesRegex(BindingError, "^VARIANT_MISSING_PRICE_EVIDENCE$"):
            self.evaluate()

    def test_selected_evidenced_price_edit_and_title_edit_are_rechecked(self):
        self.intake(self.configure())
        selected = evaluate_variants(self.app, self.screening)["rows"][0]
        with self.assertRaisesRegex(BindingError, "^VISUAL_PRICE_MISMATCH$"):
            self.evaluate(price_edits={selected["row_ref"]: PRICE + 100})
        with self.assertRaisesRegex(BindingError, "^VISUAL_TITLE_MISMATCH$"):
            self.evaluate(field_edits={"title_choice_id": "short"})

    def test_stale_seller_and_floor_pins(self):
        old = self.configure()
        self.intake(old)
        self.configure(revision=2)
        with self.assertRaisesRegex(BindingError, "^VISUAL_SOURCE_PIN_MISMATCH$"):
            self.evaluate()
        self.invalid_intake({**old, "revision": 2}, "VISUAL_SOURCE_PIN_MISMATCH")

    def assert_renewed_visual(self, *, expire_floor):
        expiry = "2026-12-12T08:00:02+08:00"
        original = self.configure(floor_valid_until=expiry if expire_floor else None)
        old = self.intake(original if expire_floor else {**original, "valid_until": expiry})
        pin = old["source"]
        old_bytes = self.store.read_receipt(self.screening, self.decision_id, pin)
        self.case.now = expiry
        with self.assertRaisesRegex(BindingError, "^SOURCE_EXPIRED$"):
            self.evaluate()

        replacement = {**deepcopy(original), "revision": 2, "observed_at": expiry}
        if expire_floor:
            old_floor = original["references"][1]
            self.invalid_intake(replacement, "SOURCE_EXPIRED")
            floor = json.loads(self.store.read_receipt(self.screening, self.decision_id, old_floor))
            floor.update(revision=2, observed_at=expiry, valid_until=original["valid_until"])
            floor_pin = intake_variant_floor(self.app, self.screening, encode(floor), origin=ORIGIN)["source"]
            replacement["references"] = [original["references"][0], floor_pin]

        invalid = deepcopy(replacement)
        invalid["values"]["manifest"]["creation_proof"]["generation_receipt_present"] = True
        restamp(invalid["values"])
        self.invalid_intake(invalid, "VISUAL_SPEC_NOT_APPROVED")
        with self.assertRaisesRegex(BindingError, "^SOURCE_EXPIRED$"):
            self.evaluate()

        with patch.object(self.app, "m1_clock", side_effect=[expiry]) as clock:
            renewed = self.intake(replacement)
            clock.assert_called_once_with()
        self.assertIs(renewed["created"], True)
        result = self.evaluate()
        self.assert_holds(result)
        self.assertEqual(result["visual_source"], renewed["source"])
        self.assertEqual(result["floor_source"], replacement["references"][1])
        self.assertEqual(self.store.read_receipt(self.screening, self.decision_id, pin), old_bytes)
        if expire_floor:
            self.assertEqual(digest(self.store.read_receipt(self.screening, self.decision_id, old_floor)),
                             old_floor["sha256"])

        self.case.close()
        self.case.open()
        self.app = self.case.app
        self.store = SourceStore(self.app)
        self.assertEqual(self.evaluate(), result)
        self.assertEqual(self.store.read_receipt(self.screening, self.decision_id, pin), old_bytes)
        repeat = self.read_only(lambda: self.intake(replacement))
        self.assertEqual(repeat, {**renewed, "created": False})

    def test_expired_visual_renews_at_exclusive_boundary(self):
        self.assert_renewed_visual(expire_floor=False)

    def test_visual_renews_after_its_floor_is_refreshed(self):
        self.assert_renewed_visual(expire_floor=True)

    def test_renewal_still_requires_e_and_full_k_checks(self):
        expiry = "2026-12-12T08:00:02+08:00"
        original = self.configure()
        self.intake({**original, "valid_until": expiry})
        self.case.now = expiry
        missing_sibling = self.configure(revision=2, sibling=False, checked=False)
        self.invalid_intake(missing_sibling, "VARIANT_MISSING_PRICE_EVIDENCE")
        invalid_fields = self.configure(revision=3, category="WRONG_CATEGORY")
        self.invalid_intake(invalid_fields, "VISUAL_FIELDS_BLOCKED")
        with self.assertRaisesRegex(BindingError, "^SOURCE_EXPIRED$"):
            self.evaluate()

    def test_missing_blank_and_short_detail(self):
        for revision, (description, code) in enumerate((
            (ABSENT, "VISUAL_DETAIL_COPY_REQUIRED"), (None, "VISUAL_DETAIL_COPY_REQUIRED"),
            ("Short phrase", "VISUAL_DETAIL_COPY_REQUIRED"), (" ", "VISUAL_FIELDS_BLOCKED"),
        ), 1):
            with self.subTest(revision=revision):
                self.invalid_intake(self.configure(revision=revision, description=description), code)

    def test_missing_inapplicability_and_live_dimension_drift(self):
        self.invalid_intake(self.configure(refs={}), "VISUAL_DETAIL_SOURCE_MISMATCH")
        self.invalid_intake(self.configure(revision=2, dimensions=(24, 15, 9)), "VISUAL_DIMENSIONS_MISMATCH")

    def test_missing_and_wrong_asset_bytes(self):
        self.intake(self.configure())
        with TemporaryDirectory(prefix="dt-m2i-assets-") as temp:
            project = Path(temp).resolve()
            registry = project / visual.FIXTURE_REGISTRY
            registry.parent.mkdir(parents=True)
            registry.write_bytes((ROOT / visual.FIXTURE_REGISTRY).read_bytes())
            sample = registry.with_name("PH.png")
            original = (ROOT / MANIFEST["main_images"]["cover"]["sample_path"]).read_bytes()
            different_size = bytearray(original)
            different_size[16:20] = (101).to_bytes(4, "big")
            different_size[29:33] = crc32(different_size[12:29]).to_bytes(4, "big")
            changed = original[:-1] + bytes([original[-1] ^ 1])
            with patch.object(self.app, "project", project):
                with self.assertRaisesRegex(BindingError, "^MISSING_SOURCE_BYTES$"):
                    self.evaluate()
                for data, code in (
                    (b"not an image", "VISUAL_INVALID_SAMPLE_HEADER"),
                    (different_size, "VISUAL_SAMPLE_DIMENSIONS_MISMATCH"),
                    (changed, "VISUAL_SAMPLE_DIGEST_MISMATCH"),
                ):
                    with self.subTest(code=code):
                        sample.write_bytes(data)
                        with self.assertRaisesRegex(BindingError, f"^{code}$"):
                            self.evaluate()
                sample.write_bytes(original)
                self.assert_holds(self.evaluate())
                registry.write_bytes(registry.read_bytes() + b"\n")
                with self.assertRaisesRegex(BindingError, "^VISUAL_FIXTURE_RIGHTS_MISMATCH$"):
                    self.evaluate()

    def test_symlink_or_reparse_point_is_rejected(self):
        # Exercise the actual file check with a symlink where Windows grants
        # creation, and with a reparse-marked lstat result on locked hosts.
        self.intake(self.configure())
        with TemporaryDirectory(prefix="dt-m2i-linked-") as temp:
            project = Path(temp).resolve()
            registry = project / visual.FIXTURE_REGISTRY
            registry.parent.mkdir(parents=True)
            registry.write_bytes((ROOT / visual.FIXTURE_REGISTRY).read_bytes())
            sample = registry.with_name("PH.png")
            target = ROOT / MANIFEST["main_images"]["cover"]["sample_path"]
            with patch.object(self.app, "project", project):
                try:
                    sample.symlink_to(target)
                except OSError as error:
                    if getattr(error, "winerror", None) != 1314:
                        raise
                    sample.write_bytes(target.read_bytes())
                    info = sample.lstat()
                    from types import SimpleNamespace
                    marked = SimpleNamespace(st_mode=info.st_mode, st_file_attributes=0x400)
                    original_lstat = Path.lstat
                    with patch.object(Path, "lstat", lambda path: marked if path == sample else original_lstat(path)):
                        with self.assertRaisesRegex(BindingError, "^INVALID_SOURCE_PATH$"):
                            self.evaluate()
                else:
                    with self.assertRaisesRegex(BindingError, "^INVALID_SOURCE_PATH$"):
                        self.evaluate()

    def test_stopped_binding_and_clock_error_write_nothing(self):
        self.intake(self.configure())
        with self.assertRaises(BindingError):
            self.evaluate(now="2026-12-11T08:00:00+08:00")
        stopped = self.case.successor(stop=True)
        with self.assertRaises(BindingError):
            self.read_only(lambda: visual.evaluate_manifest(self.app, stopped))

    def test_synthetic_generation_receipt_reference_is_isolated(self):
        row = self.configure()
        self.intake(row)
        readback = self.evaluate()
        receipt_bytes = encode({"scope": "synthetic_test_only", "manifest_sha256": readback["manifest_sha256"]})
        matching_ref = digest(receipt_bytes)
        for ref, expected in ((None, False), ("0" * 64, False), (matching_ref, True)):
            with self.subTest(ref=ref):
                # Isolated reference comparison exercises binding only.
                self.assertIs(ref == digest(receipt_bytes), expected)
                attempted = deepcopy(row)
                attempted["revision"] += 1
                attempted["values"]["manifest"]["creation_proof"]["generation_receipt_sha256"] = ref
                if ref is not None:
                    restamp(attempted["values"])
                    self.invalid_intake(attempted, "VISUAL_SPEC_NOT_APPROVED")
                self.assert_holds(self.evaluate())


def main():
    if not sys.dont_write_bytecode or not sys.flags.utf8_mode:
        raise SystemExit("Run with python -B -X utf8.")
    sys.addaudithook(record_writes)
    result = unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(ManifestBindingTest))
    caches = sum(1 for _ in ROOT.rglob("__pycache__"))
    bytecode = sum(1 for _ in ROOT.rglob("*.pyc"))
    print(json.dumps({
        "tests": result.testsRun, "skipped": len(result.skipped),
        "failures": len(result.failures) + len(result.errors),
        "__pycache__": caches, "pyc": bytecode, "egress": len(EGRESS),
    }, sort_keys=True))
    return int(not result.wasSuccessful() or bool(result.skipped or caches or bytecode or EGRESS))


if __name__ == "__main__":
    raise SystemExit(main())
