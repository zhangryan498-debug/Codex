"""M1-A static and unittest validation for PH seller-SKU vs near-match fact-to-copy matrix.

Run (from repo root):
    python -B -X utf8 -m unittest tests/workbench/test_m1a_seller_facts_copy_matrix.py -v
"""

import ast
from copy import deepcopy
from datetime import datetime
import json
from pathlib import Path
import re
import sys
import unicodedata
import unittest

WORKBENCH_TESTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = WORKBENCH_TESTS_DIR.parents[1]
TOOL_DIR = REPO_ROOT / "tools" / "dt-client-poster-mvp"
MATRIX_PATH = WORKBENCH_TESTS_DIR / "m1a_seller_facts_copy_matrix.json"

if str(TOOL_DIR) not in sys.path:
    sys.path.insert(0, str(TOOL_DIR))

import visual_market  # noqa: E402
import workflow_ph_listing_library as ph_listing  # noqa: E402

COMPETITOR_CLAIM_RE = re.compile(
    r"(?:"
    r"ph-comp-|#\s*1\b|number\s*1\b|best\s*-?\s*seller|top\s*selling|"
    r"beats\s+(?:top\s+)?competitor|competitor\s+match|cheaper\s+than|"
    r"\b\d(?:\.\d)?\s*stars?\b|\b\d[\d,]*\+?\s*sold\b|"
    r"price\s*floor|margin\s*floor"
    r")",
    re.IGNORECASE,
)

CN_ONLY_RE = re.compile(
    r"(?:"
    r"\b(?:cny|rmb|yuan|renminbi|douyin|doudian|qianchuan|taobao|tmall|pinduoduo|pdd)\b|"
    r"[¥￥]"
    r")",
    re.IGNORECASE,
)

WARRANTY_CLAIM_RE = re.compile(
    r"(?:"
    r"\bwarrant(?:y|ies)\b|\bguarantee(?:d|s)?\b|\bmoney[\s-]*back\b|"
    r"\bfree\s+returns?\b|\breturn\s+policy\b|\breturns?\s+accepted\b|"
    r"\bfree\s+replacement\b|\bno[\s-]*reason\s+return\b|\blifetime\s+cover\b"
    r")",
    re.IGNORECASE,
)

CERTIFICATION_CLAIM_RE = re.compile(
    r"(?:"
    r"\bfda\s*approved\b|\bdti\s*registered\b|\bps\s*mark\b|"
    r"\bicc\s*certif\w*\b|\bbps\s*certif\w*\b|\bce\s*certif\w*\b|"
    r"\biso\s*\d+\s*certif\w*\b|\bhalal\s*certif\w*\b|\bcertif(?:ied|ication)\b"
    r")",
    re.IGNORECASE,
)

FORBIDDEN_MEDIA_AND_FONT_SUFFIXES = {
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg",
    ".mp4", ".mov", ".mkv", ".avi", ".mp3", ".wav", ".aac",
    ".psd", ".ai", ".ae", ".ttf", ".otf", ".ttc", ".woff", ".woff2",
}

FORBIDDEN_RUNTIME_IMPORTS = {
    "urllib", "http", "requests", "httpx", "socket", "subprocess",
    "provider_google_flow", "PIL", "cv2", "moviepy", "imageio",
}

REQUIRED_UNKNOWN_KEYS = (
    "support",
    "returns",
    "after_sales",
    "warranty",
    "certification",
    "cod",
    "delivery",
)


def load_matrix(path=MATRIX_PATH):
    with Path(path).open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _has_cjk(text):
    return any("CJK" in unicodedata.name(ch, "") for ch in text)


def _parse_iso(timestamp):
    return datetime.fromisoformat(timestamp)


def _near_match_forbidden_literals(matrix):
    near = matrix.get("near_match_comparison", {})
    ident = near.get("near_match_identity", {})
    literals = []
    for key in ("observed_shop", "product_id", "sku_id", "source_ref"):
        val = ident.get(key)
        if isinstance(val, str) and val.strip():
            literals.append(val.strip())
    for fact in near.get("quarantined_facts", []):
        for key in ("value", "display_text"):
            val = fact.get(key)
            if isinstance(val, str) and val.strip():
                literals.append(val.strip())
    return literals


def scan_forbidden_claims(text, matrix=None):
    """Return a dict mapping each triggered forbidden category to matched reasons."""
    hits = {
        "competitor": [],
        "cn_only": [],
        "warranty": [],
        "certification": [],
    }
    if not isinstance(text, str):
        hits["competitor"].append("non_string_copy")
        return hits

    if COMPETITOR_CLAIM_RE.search(text):
        hits["competitor"].append("competitor_pattern")

    if matrix:
        folded = text.casefold()
        for literal in _near_match_forbidden_literals(matrix):
            if literal.casefold() in folded:
                hits["competitor"].append(f"near_match_literal:{literal}")
        research = matrix.get("case_pin", {}).get("research_identity", {})
        for key in ("observed_shop", "product_id", "sku_id"):
            val = research.get(key)
            if isinstance(val, str) and val and val.casefold() in folded:
                hits["competitor"].append(f"research_identity_literal:{val}")

    if _has_cjk(text) or CN_ONLY_RE.search(text):
        hits["cn_only"].append("cn_only_pattern_or_cjk")

    if WARRANTY_CLAIM_RE.search(text):
        hits["warranty"].append("warranty_or_return_promise_pattern")

    if CERTIFICATION_CLAIM_RE.search(text):
        hits["certification"].append("certification_pattern")

    return {k: v for k, v in hits.items() if v}


def validate_matrix(matrix):
    """Validate every M1-A contract invariant. Returns list of error strings (empty = PASS)."""
    errors = []

    if matrix.get("schema_version") != "m1a-seller-facts-copy-matrix-v1":
        errors.append("unexpected schema_version")
    if matrix.get("slice_id") != "M1-A":
        errors.append("slice_id must be M1-A")
    if matrix.get("owner") != "Art Director":
        errors.append("owner must be Art Director")

    delegation = matrix.get("delegation", {})
    if delegation.get("direct_owner_only") is not True or delegation.get("assistants_assigned") != []:
        errors.append("M1-A requires direct Art Director ownership with zero assistants")

    if (matrix.get("site"), matrix.get("locale"), matrix.get("currency"), matrix.get("scope")) != (
        "PH", "en-PH", "PHP", "synthetic_offline"
    ):
        errors.append("site/locale/currency/scope must be PH/en-PH/PHP/synthetic_offline")

    flags = matrix.get("governance_flags", {})
    expected_false_flags = (
        "listing_publish_allowed",
        "execution_authorized",
        "native_review_verified",
        "platform_policy_verified",
        "commercial_signoff_claimed",
        "hs08_signoff_claimed",
    )
    for flag in expected_false_flags:
        if flags.get(flag) is not False:
            errors.append(f"governance_flags.{flag} must be False")

    expected_zero_flags = (
        "generated_media_count",
        "font_downloads",
        "gflow_calls",
        "h03_deletion_spans_edited",
        "outbound_network_calls",
    )
    for flag in expected_zero_flags:
        if flags.get(flag) != 0 or type(flags.get(flag)) is not int:
            errors.append(f"governance_flags.{flag} must be integer 0")

    case_pin = matrix.get("case_pin", {})
    as_of = _parse_iso(case_pin["as_of"])
    research = case_pin.get("research_identity", {})
    seller = case_pin.get("seller_identity", {})
    mapping = case_pin.get("identity_mapping", {})

    if not case_pin.get("loop_product_id"):
        errors.append("case_pin.loop_product_id missing")
    if research.get("observed_shop") == seller.get("seller_shop"):
        errors.append("research observed_shop must be distinct from seller_shop")
    if research.get("product_id") == seller.get("product_id") or research.get("sku_id") == seller.get("sku_id"):
        errors.append("research identity must be separate from seller identity")
    if mapping.get("match_class") != "EXACT_SKU":
        errors.append("identity_mapping.match_class must be EXACT_SKU")
    if mapping.get("competitor_fields_copied_into_seller_record") is not False:
        errors.append("competitor_fields_copied_into_seller_record must be False")
    if not (_parse_iso(mapping["observed_at"]) <= as_of < _parse_iso(mapping["valid_until"])):
        errors.append("identity_mapping is outside valid interval")

    allowed_units = set(matrix.get("allowed_units", []))
    if not allowed_units or "cm" not in allowed_units:
        errors.append("allowed_units must include cm")

    sources = matrix.get("seller_sources", {})
    if not sources:
        errors.append("seller_sources must not be empty")
    for source_ref, meta in sources.items():
        if not isinstance(source_ref, str) or not source_ref.startswith("SYN-SELLER-"):
            errors.append(f"seller source_ref must start with SYN-SELLER-: {source_ref}")
        if meta.get("source_kind") != "synthetic_offline_fixture":
            errors.append(f"seller source {source_ref} must be synthetic_offline_fixture")
        if meta.get("owner_identity") != "seller_identity":
            errors.append(f"seller source {source_ref} must belong to seller_identity")
        if not (_parse_iso(meta["observed_at"]) <= as_of < _parse_iso(meta["valid_until"])):
            errors.append(f"seller source {source_ref} outside valid interval")

    facts_by_id = {}
    for fact in matrix.get("seller_facts", []):
        fid = fact.get("fact_id")
        if not fid or fid in facts_by_id:
            errors.append(f"duplicate or missing fact_id: {fid}")
            continue
        facts_by_id[fid] = fact
        sref = fact.get("seller_source_ref")
        unit = fact.get("unit")
        if not sref or sref not in sources:
            errors.append(f"fact {fid} missing valid seller_source_ref: {sref}")
        else:
            if fact.get("field") not in sources[sref].get("fields_covered", []):
                errors.append(f"fact {fid} field {fact.get('field')} not covered by source {sref}")
        if not isinstance(unit, str) or not unit.strip() or unit not in allowed_units:
            errors.append(f"fact {fid} missing valid unit: {unit}")
        if fact.get("match_class") != "EXACT_SKU" or fact.get("permitted_for_copy") is not True:
            errors.append(f"fact {fid} must be EXACT_SKU and permitted_for_copy=True")
        if fact.get("field") == "dimensions_cm":
            vals = fact.get("value")
            if unit != "cm" or not isinstance(vals, list) or len(vals) != 3 or any(
                type(v) is not int or v <= 0 for v in vals
            ):
                errors.append(f"fact {fid} dimensions_cm must be 3 positive ints in cm")
            axes = fact.get("axes", {})
            if [axes.get("width"), axes.get("depth"), axes.get("height")] != vals:
                errors.append(f"fact {fid} axes mismatch dimensions_cm")
        elif isinstance(fact.get("value"), str):
            fact_hits = scan_forbidden_claims(fact["value"], matrix)
            if fact_hits:
                errors.append(f"fact {fid} triggered forbidden claims: {fact_hits}")
            try:
                visual_market.check_ph_copy(fact["value"])
            except ValueError as exc:
                errors.append(f"fact {fid} failed visual_market.check_ph_copy: {exc}")

    permitted_entries = matrix.get("permitted_copy", [])
    if not permitted_entries:
        errors.append("permitted_copy must not be empty")
    copy_by_id = {}
    for entry in permitted_entries:
        cid = entry.get("copy_id")
        if not cid or cid in copy_by_id:
            errors.append(f"duplicate or missing copy_id: {cid}")
            continue
        copy_by_id[cid] = entry
        if entry.get("match_class") != "EXACT_SKU":
            errors.append(f"{cid} match_class must be EXACT_SKU")

        fids = entry.get("fact_ids", [])
        if not isinstance(fids, list) or not fids:
            errors.append(f"{cid} must trace to at least one seller fact_id")
            continue
        missing_fids = [fid for fid in fids if fid not in facts_by_id]
        if missing_fids:
            errors.append(f"{cid} references unknown fact_ids: {missing_fids}")
            continue

        expected_sources = sorted({facts_by_id[fid]["seller_source_ref"] for fid in fids})
        actual_sources = entry.get("seller_source_refs")
        if not isinstance(actual_sources, list) or sorted(set(actual_sources)) != expected_sources:
            errors.append(f"{cid} seller_source_refs {actual_sources} != expected {expected_sources}")

        expected_units = [facts_by_id[fid]["unit"] for fid in fids]
        actual_units = entry.get("units")
        if (
            not isinstance(actual_units, list)
            or not actual_units
            or any(not isinstance(u, str) or not u.strip() or u not in allowed_units for u in actual_units)
            or actual_units != expected_units
        ):
            errors.append(f"{cid} units {actual_units} != expected {expected_units}")

        text = entry.get("text", "")
        if not isinstance(text, str) or not text.strip():
            errors.append(f"{cid} text must be a non-empty string")
            continue

        hits = scan_forbidden_claims(text, matrix)
        if hits:
            errors.append(f"{cid} triggered forbidden claims: {hits}")

        try:
            visual_market.check_ph_copy(text)
        except ValueError as exc:
            errors.append(f"{cid} failed visual_market.check_ph_copy: {exc}")

        if ph_listing.UNVERIFIED_CLAIMS.search(ph_listing._term_key(text)):
            errors.append(f"{cid} triggered workflow_ph_listing_library.UNVERIFIED_CLAIMS")

        slot = entry.get("slot")
        if slot == "title_term":
            if len(fids) != 1:
                errors.append(f"{cid} title_term must trace to exactly one seller fact")
            else:
                src_fact = facts_by_id[fids[0]]
                if src_fact["field"] == "product_name":
                    expected_term = src_fact["value"]
                elif src_fact["field"] in ("pack_count", "compartment_count"):
                    expected_term = f"{src_fact['value']} {src_fact['unit'].capitalize()}"
                else:
                    expected_term = None
                if expected_term is None or text != expected_term:
                    errors.append(f"{cid} text {text!r} does not match seller fact {expected_term!r}")
        elif slot in ("dimensions_line", "draft_description"):
            dim_fact = facts_by_id[fids[0]]
            if dim_fact["field"] != "dimensions_cm" or dim_fact["unit"] != "cm":
                errors.append(f"{cid} must trace to dimensions_cm in cm")
            dims = entry.get("dimensions_cm")
            if dims != dim_fact["value"]:
                errors.append(f"{cid} dimensions_cm {dims} != seller fact {dim_fact['value']}")
            expected_line = " × ".join(map(str, dim_fact["value"])) + " cm"
            expected_text = (
                expected_line if slot == "dimensions_line" else f"Fixture dimensions: {expected_line}."
            )
            if text != expected_text:
                errors.append(f"{cid} text {text!r} != expected {expected_text!r}")

    for entry in permitted_entries:
        if entry.get("slot") == "composed_title":
            parts = entry.get("component_copy_ids", [])
            sep = entry.get("join_separator", " | ")
            if not parts or any(pid not in copy_by_id for pid in parts):
                errors.append(f"{entry['copy_id']} missing valid component_copy_ids")
            else:
                expected_title = sep.join(copy_by_id[pid]["text"] for pid in parts)
                if entry.get("text") != expected_title:
                    errors.append(
                        f"{entry['copy_id']} composed text {entry.get('text')!r} != {expected_title!r}"
                    )

    near = matrix.get("near_match_comparison", {})
    near_ident = near.get("near_match_identity", {})
    if near_ident.get("match_class") != "NEAR_SAME_USE":
        errors.append("near_match_identity.match_class must be NEAR_SAME_USE")
    if near_ident.get("product_id") == seller.get("product_id") or near_ident.get("sku_id") == seller.get("sku_id"):
        errors.append("near_match_identity must differ from seller_identity")
    quarantined = near.get("quarantined_facts", [])
    if not quarantined:
        errors.append("near_match_comparison.quarantined_facts must not be empty")
    for qf in quarantined:
        if qf.get("permitted_for_seller_copy") is not False:
            errors.append(f"quarantined fact {qf.get('near_fact_id')} must have permitted_for_seller_copy=False")
        if qf.get("source_ref") in sources:
            errors.append(f"quarantined fact {qf.get('near_fact_id')} must not reuse seller_sources")

    unknowns = matrix.get("unknown_boundaries", {})
    for key in REQUIRED_UNKNOWN_KEYS:
        row = unknowns.get(key)
        if not isinstance(row, dict):
            errors.append(f"unknown_boundaries.{key} missing")
            continue
        if row.get("status") != "unknown":
            errors.append(f"unknown_boundaries.{key}.status must be 'unknown'")
        if row.get("structured_value") is not None:
            errors.append(f"unknown_boundaries.{key}.structured_value must be None (never coerced to False)")
        if row.get("permitted_default_selection") is not None:
            errors.append(f"unknown_boundaries.{key}.permitted_default_selection must be None")
        display = row.get("display_text", "")
        if not isinstance(display, str) or "unknown" not in display.casefold():
            errors.append(f"unknown_boundaries.{key}.display_text must explicitly state unknown")

    forbidden = matrix.get("forbidden_claims", {})
    for category in ("competitor", "cn_only", "warranty", "certification"):
        block = forbidden.get(category)
        if not isinstance(block, dict) or not block.get("forbidden_examples"):
            errors.append(f"forbidden_claims.{category} must define non-empty forbidden_examples")

    lifecycle = matrix.get("pass_lifecycle_contract", {})
    p1 = lifecycle.get("pass_1_active", {})
    p2 = lifecycle.get("pass_2_superseded", {})
    if p1.get("draft_state") != "LOCAL_SYNTHETIC_DRAFT" or p1.get("listing_publish_allowed") is not False:
        errors.append("pass_1_active contract invalid")
    if (
        p2.get("trigger_decision") != "ELIMINATE_RED_LINE"
        or p2.get("historical_label_required") is not True
        or p2.get("required_visible_label") != "historical"
        or p2.get("reuse_enabled") is not False
        or p2.get("pass1_bytes_preserved") is not True
        or p2.get("fabricates_customer_rejection") is not False
    ):
        errors.append("pass_2_superseded contract invalid")

    protected = matrix.get("protected_boundaries", {})
    if (
        protected.get("h02_font_downloads_forbidden") is not True
        or protected.get("fa_a_03_r2_gflow_calls_forbidden") is not True
        or protected.get("media_generation_forbidden") is not True
        or not protected.get("h03_protected_scopes")
    ):
        errors.append("protected_boundaries flags invalid")

    return errors


class M1ASellerFactsCopyMatrixTests(unittest.TestCase):
    def setUp(self):
        self.matrix = load_matrix()

    def test_matrix_validates_cleanly(self):
        self.assertEqual(validate_matrix(self.matrix), [])

    def test_every_permitted_value_traces_to_seller_source_and_unit(self):
        sources = self.matrix["seller_sources"]
        facts = {f["fact_id"]: f for f in self.matrix["seller_facts"]}
        for entry in self.matrix["permitted_copy"]:
            self.assertEqual(entry["match_class"], "EXACT_SKU")
            self.assertTrue(entry["fact_ids"])
            self.assertTrue(entry["seller_source_refs"])
            self.assertTrue(entry["units"])
            for sref in entry["seller_source_refs"]:
                self.assertIn(sref, sources)
                self.assertTrue(sref.startswith("SYN-SELLER-"))
            for fid, unit in zip(entry["fact_ids"], entry["units"]):
                self.assertEqual(facts[fid]["unit"], unit)
                self.assertIn(facts[fid]["seller_source_ref"], entry["seller_source_refs"])

    def test_rejects_missing_or_competitor_source_and_missing_or_wrong_unit(self):
        missing_source = deepcopy(self.matrix)
        missing_source["permitted_copy"][0]["seller_source_refs"] = []
        self.assertTrue(validate_matrix(missing_source))

        competitor_source = deepcopy(self.matrix)
        competitor_source["seller_facts"][0]["seller_source_ref"] = "SYN-COMP-NEAR-PH-002"
        competitor_source["permitted_copy"][0]["seller_source_refs"] = ["SYN-COMP-NEAR-PH-002"]
        self.assertTrue(validate_matrix(competitor_source))

        missing_unit = deepcopy(self.matrix)
        missing_unit["permitted_copy"][4]["units"] = [""]
        self.assertTrue(validate_matrix(missing_unit))

        wrong_unit = deepcopy(self.matrix)
        wrong_unit["permitted_copy"][4]["units"] = ["mm"]
        wrong_unit["permitted_copy"][4]["text"] = "240 × 160 × 90 mm"
        self.assertTrue(validate_matrix(wrong_unit))

        near_dim_leak = deepcopy(self.matrix)
        near_dim_leak["permitted_copy"][4]["dimensions_cm"] = [28, 18, 10]
        near_dim_leak["permitted_copy"][4]["text"] = "28 × 18 × 10 cm"
        self.assertTrue(validate_matrix(near_dim_leak))

        invented_title = deepcopy(self.matrix)
        invented_title["permitted_copy"][0]["text"] = "Invented Desk Caddy"
        self.assertTrue(validate_matrix(invented_title))

        invented_count = deepcopy(self.matrix)
        invented_count["permitted_copy"][2]["text"] = "2 Pieces"
        self.assertTrue(validate_matrix(invented_count))

    def test_near_match_quarantine_and_identity_separation_fail_closed(self):
        near_ident = self.matrix["near_match_comparison"]["near_match_identity"]
        seller = self.matrix["case_pin"]["seller_identity"]
        research = self.matrix["case_pin"]["research_identity"]

        self.assertEqual(near_ident["match_class"], "NEAR_SAME_USE")
        self.assertNotEqual(near_ident["product_id"], seller["product_id"])
        self.assertNotEqual(near_ident["sku_id"], seller["sku_id"])
        self.assertNotEqual(research["observed_shop"], seller["seller_shop"])
        for qf in self.matrix["near_match_comparison"]["quarantined_facts"]:
            self.assertIs(qf["permitted_for_seller_copy"], False)

        near_title_leak = deepcopy(self.matrix)
        near_title_leak["permitted_copy"][0]["text"] = "Heavy-Duty Waterproof Desk Pouch"
        self.assertTrue(validate_matrix(near_title_leak))

        near_class_leak = deepcopy(self.matrix)
        near_class_leak["permitted_copy"][0]["match_class"] = "NEAR_SAME_USE"
        self.assertTrue(validate_matrix(near_class_leak))

        collapsed_shop = deepcopy(self.matrix)
        collapsed_shop["case_pin"]["research_identity"]["observed_shop"] = seller["seller_shop"]
        self.assertTrue(validate_matrix(collapsed_shop))

        research_sku_leak = deepcopy(self.matrix)
        research_sku_leak["permitted_copy"][0]["text"] = research["sku_id"]
        self.assertTrue(validate_matrix(research_sku_leak))

    def test_unknown_support_returns_stay_explicitly_unknown(self):
        unknowns = self.matrix["unknown_boundaries"]
        for key in REQUIRED_UNKNOWN_KEYS:
            self.assertEqual(unknowns[key]["status"], "unknown")
            self.assertIsNone(unknowns[key]["structured_value"])
            self.assertIsNone(unknowns[key]["permitted_default_selection"])
            self.assertIn("unknown", unknowns[key]["display_text"].casefold())

        coerced_false = deepcopy(self.matrix)
        coerced_false["unknown_boundaries"]["returns"]["structured_value"] = False
        self.assertTrue(validate_matrix(coerced_false))

        default_selected = deepcopy(self.matrix)
        default_selected["unknown_boundaries"]["support"]["permitted_default_selection"] = "7-day support"
        self.assertTrue(validate_matrix(default_selected))

    def test_zero_forbidden_claims_and_detectors_catch_every_seeded_example(self):
        for entry in self.matrix["permitted_copy"]:
            self.assertEqual(scan_forbidden_claims(entry["text"], self.matrix), {})

        for category, block in self.matrix["forbidden_claims"].items():
            for sample in block["forbidden_examples"]:
                with self.subTest(category=category, sample=sample):
                    hits = scan_forbidden_claims(sample, self.matrix)
                    self.assertIn(category, hits, f"Expected {category} hit for {sample!r}, got {hits}")

        for category, seeded in (
            ("competitor", "Desk Organizer Pouch | #1 bestseller on TikTok PH"),
            ("cn_only", "Desk Organizer Pouch 桌面收纳袋"),
            ("warranty", "Desk Organizer Pouch | 1-year warranty"),
            ("certification", "Desk Organizer Pouch | FDA approved"),
        ):
            with self.subTest(seeded_category=category):
                mutated = deepcopy(self.matrix)
                mutated["permitted_copy"][0]["text"] = seeded
                errors = validate_matrix(mutated)
                self.assertTrue(errors, f"Expected failure for seeded {category} leak")

    def test_matrix_aligns_with_ph_listing_library_draft_contract(self):
        seller = self.matrix["case_pin"]["seller_identity"]
        title_terms = [e["text"] for e in self.matrix["permitted_copy"] if e["slot"] == "title_term"]
        dim_fact = next(f for f in self.matrix["seller_facts"] if f["field"] == "dimensions_cm")
        composed = next(e for e in self.matrix["permitted_copy"] if e["slot"] == "composed_title")
        draft_desc = next(e for e in self.matrix["permitted_copy"] if e["slot"] == "draft_description")

        dossier_input = {
            "site": "PH",
            "currency": "PHP",
            "scope": "synthetic_offline",
            "job_id": "PH-M1A-CHECK-01",
            "template_id": self.matrix["case_pin"]["template_id"],
            "locale": "en-PH",
            "category": self.matrix["case_pin"]["category"],
            "as_of": self.matrix["case_pin"]["as_of"],
            "product_id": seller["product_id"],
            "sku_id": seller["sku_id"],
            "sku_revision": seller["sku_revision"],
            "dossier_version": 1,
            "evidence": {
                "source_ref": "SYN-SELLER-CAT-PH-DESK-001",
                "kind": "synthetic_offline_fixture",
                "observed_at": "2026-12-12T07:00:00+08:00",
                "valid_until": "2026-12-19T07:00:00+08:00",
                "catalog": {
                    "product_id": seller["product_id"],
                    "sku_id": seller["sku_id"],
                    "sku_revision": seller["sku_revision"],
                    "source_ref": dim_fact["seller_source_ref"],
                    "dimensions_cm": dim_fact["value"],
                },
                "search_terms": ["desk organizer pouch"],
                "title_terms": title_terms,
                "hashtags": ["#deskorganizer"],
            },
        }
        ph_listing.validate("PH", ph_listing.DOSSIER, dossier_input)
        dossier = ph_listing._dossier(dossier_input)
        self.assertEqual(dossier["state"], "SYNTHETIC_TERMS_READY")
        self.assertEqual(dossier["excluded"], [])

        draft_input = {
            "dossier_task_id": "0" * 32,
            "dossier_version": 1,
            "dossier_result_sha256": "0" * 64,
        }
        draft = ph_listing._draft(draft_input, dossier)
        self.assertEqual(draft["state"], "LOCAL_SYNTHETIC_DRAFT")
        self.assertEqual(draft["copy"]["title"], composed["text"])
        self.assertEqual(draft["copy"]["description"], draft_desc["text"])
        for policy_key in ph_listing.POLICY_FACTS:
            self.assertIsNone(draft["policy_facts"][policy_key])

        dim_line = next(e for e in self.matrix["permitted_copy"] if e["slot"] == "dimensions_line")
        market = visual_market.ph_facts(
            {
                "site": "PH",
                "scope": "synthetic_offline",
                "locale": "en-PH",
                "currency": "PHP",
                "price": {"status": "unknown"},
                "dimensions": {
                    "status": "provided",
                    "source_ref": dim_fact["seller_source_ref"],
                    "width": str(dim_fact["axes"]["width"]),
                    "depth": str(dim_fact["axes"]["depth"]),
                    "height": str(dim_fact["axes"]["height"]),
                    "unit": dim_fact["unit"],
                },
            },
            {"site", "scope"},
            lambda value: isinstance(value, str) and bool(value.strip()),
        )
        self.assertEqual(visual_market.copy_for_fact(market, "dimensions"), dim_line["text"])
        self.assertEqual(visual_market.copy_for_fact(market, "price"), "Price not provided")

    def test_zero_media_zero_font_downloads_zero_gflow_zero_h03_edits(self):
        flags = self.matrix["governance_flags"]
        self.assertEqual(flags["generated_media_count"], 0)
        self.assertEqual(flags["font_downloads"], 0)
        self.assertEqual(flags["gflow_calls"], 0)
        self.assertEqual(flags["h03_deletion_spans_edited"], 0)
        self.assertEqual(flags["outbound_network_calls"], 0)

        for field, bad_val in (
            ("generated_media_count", 1),
            ("font_downloads", 1),
            ("gflow_calls", 1),
            ("h03_deletion_spans_edited", 1),
            ("hs08_signoff_claimed", True),
            ("commercial_signoff_claimed", True),
        ):
            with self.subTest(flag=field):
                mutated = deepcopy(self.matrix)
                mutated["governance_flags"][field] = bad_val
                self.assertTrue(validate_matrix(mutated))

        delegated = deepcopy(self.matrix)
        delegated["delegation"]["assistants_assigned"] = ["Copy Assistant"]
        self.assertTrue(validate_matrix(delegated))

        raw_matrix_text = MATRIX_PATH.read_text(encoding="utf-8")
        self.assertNotIn("http://", raw_matrix_text)
        self.assertNotIn("https://", raw_matrix_text)

        m1a_files = list(WORKBENCH_TESTS_DIR.glob("*m1a*"))
        self.assertEqual(
            {p.name for p in m1a_files},
            {"m1a_seller_facts_copy_matrix.json", "test_m1a_seller_facts_copy_matrix.py"},
        )
        for path in m1a_files:
            self.assertNotIn(path.suffix.lower(), FORBIDDEN_MEDIA_AND_FONT_SUFFIXES)

        tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
        imported_roots = set()
        called_names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported_roots.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported_roots.add(node.module.split(".")[0])
            elif isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name):
                    called_names.add(node.func.id)
                elif isinstance(node.func, ast.Attribute):
                    called_names.add(node.func.attr)
        self.assertEqual(imported_roots & FORBIDDEN_RUNTIME_IMPORTS, set())
        self.assertEqual(called_names & {"gflow", "system", "popen", "eval", "exec"}, set())


if __name__ == "__main__":
    unittest.main(verbosity=2)
