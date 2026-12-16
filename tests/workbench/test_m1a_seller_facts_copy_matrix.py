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

EXPECTED_FIELD_UNITS = {
    "product_name": "en-PH_label",
    "pack_count": "piece",
    "compartment_count": "compartments",
    "dimensions_cm": "cm",
}

APPROVED_UNKNOWN_DISPLAY_TEXTS = {
    "support": "Unknown — support terms not confirmed",
    "returns": "Unknown — return terms not confirmed",
    "after_sales": "Unknown — after-sales terms not confirmed",
    "warranty": "Unknown — warranty terms not confirmed",
    "certification": "Unknown — certification not confirmed",
    "cod": "Unknown — COD availability not confirmed (distinct from returns and warranty)",
    "delivery": "Unknown — delivery timing not confirmed",
}

ALLOWED_SLOT_SURFACES = {
    "title_term": "2.1",
    "composed_title": "2.1",
    "dimensions_line": "2.3",
    "draft_description": "2.3",
}

COMPOSED_TITLE_JOIN_SEPARATOR = " | "


def load_matrix(path=MATRIX_PATH):
    with Path(path).open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _has_cjk(text):
    return any("CJK" in unicodedata.name(ch, "") for ch in text)


def _is_non_empty_str(value):
    return isinstance(value, str) and bool(value.strip())


def _is_positive_int(value):
    return type(value) is int and value > 0


def _try_parse_iso(timestamp):
    if not _is_non_empty_str(timestamp):
        return None
    try:
        return datetime.fromisoformat(timestamp)
    except ValueError:
        return None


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


def _near_match_dimension_patterns(matrix):
    near = matrix.get("near_match_comparison", {})
    patterns = []
    for fact in near.get("quarantined_facts", []):
        if fact.get("field") == "dimensions_cm":
            vals = fact.get("value")
            if isinstance(vals, list) and len(vals) == 3 and all(_is_positive_int(v) for v in vals):
                a, b, c = vals
                unit = fact.get("unit")
                unit_suffix = rf"(?:\s*{re.escape(unit)})?" if _is_non_empty_str(unit) else ""
                pattern = re.compile(
                    rf"(?<!\d){a}\s*[×x]\s*{b}\s*[×x]\s*{c}{unit_suffix}\b",
                    re.IGNORECASE,
                )
                patterns.append((f"{a}x{b}x{c}", pattern))
    return patterns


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
        for label, dim_re in _near_match_dimension_patterns(matrix):
            if dim_re.search(text):
                hits["competitor"].append(f"near_match_dimensions:{label}")
        research = matrix.get("case_pin", {}).get("research_identity", {})
        if isinstance(research, dict):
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

    case_pin = matrix.get("case_pin")
    if not isinstance(case_pin, dict):
        errors.append("case_pin must be a dict")
        case_pin = {}

    as_of = _try_parse_iso(case_pin.get("as_of"))
    if as_of is None:
        errors.append("case_pin.as_of missing or invalid ISO timestamp")

    research = case_pin.get("research_identity")
    if not isinstance(research, dict):
        errors.append("case_pin.research_identity must be a dict")
        research = {}
    else:
        if research.get("site") != "PH":
            errors.append(f"case_pin.research_identity.site must be 'PH', got {research.get('site')!r}")
        for field in ("observed_shop", "product_id", "sku_id"):
            if not _is_non_empty_str(research.get(field)):
                errors.append(f"case_pin.research_identity.{field} must be a non-empty string")

    seller = case_pin.get("seller_identity")
    if not isinstance(seller, dict):
        errors.append("case_pin.seller_identity must be a dict")
        seller = {}
    else:
        if seller.get("site") != "PH":
            errors.append(f"case_pin.seller_identity.site must be 'PH', got {seller.get('site')!r}")
        for field in ("workspace_id", "seller_shop", "product_id", "sku_id"):
            if not _is_non_empty_str(seller.get(field)):
                errors.append(f"case_pin.seller_identity.{field} must be a non-empty string")
        if not _is_positive_int(seller.get("sku_revision")):
            errors.append(
                f"case_pin.seller_identity.sku_revision must be a positive int, got {seller.get('sku_revision')!r}"
            )

    mapping = case_pin.get("identity_mapping")
    if not isinstance(mapping, dict):
        errors.append("case_pin.identity_mapping must be a dict")
        mapping = {}
    else:
        if not _is_non_empty_str(mapping.get("mapping_id")):
            errors.append("case_pin.identity_mapping.mapping_id must be a non-empty string")
        if not _is_positive_int(mapping.get("mapping_revision")):
            errors.append(
                "case_pin.identity_mapping.mapping_revision must be a positive int, "
                f"got {mapping.get('mapping_revision')!r}"
            )
        mapping_sref = mapping.get("source_ref")
        if not _is_non_empty_str(mapping_sref) or not mapping_sref.startswith("SYN-SELLER-"):
            errors.append(f"case_pin.identity_mapping.source_ref must start with 'SYN-SELLER-': {mapping_sref!r}")

    if not _is_non_empty_str(case_pin.get("loop_product_id")):
        errors.append("case_pin.loop_product_id missing")
    if (
        _is_non_empty_str(research.get("observed_shop"))
        and _is_non_empty_str(seller.get("seller_shop"))
        and research.get("observed_shop") == seller.get("seller_shop")
    ):
        errors.append("research observed_shop must be distinct from seller_shop")
    if (
        (_is_non_empty_str(research.get("product_id")) and research.get("product_id") == seller.get("product_id"))
        or (_is_non_empty_str(research.get("sku_id")) and research.get("sku_id") == seller.get("sku_id"))
    ):
        errors.append("research identity must be separate from seller identity")
    if mapping.get("match_class") != "EXACT_SKU":
        errors.append("identity_mapping.match_class must be EXACT_SKU")
    if mapping.get("competitor_fields_copied_into_seller_record") is not False:
        errors.append("competitor_fields_copied_into_seller_record must be False")
    map_obs = _try_parse_iso(mapping.get("observed_at"))
    map_until = _try_parse_iso(mapping.get("valid_until"))
    if as_of is not None:
        if map_obs is None or map_until is None or not (map_obs <= as_of < map_until):
            errors.append("identity_mapping is outside valid interval")

    allowed_units = set(matrix.get("allowed_units", []))
    if not allowed_units or "cm" not in allowed_units:
        errors.append("allowed_units must include cm")
    missing_field_units = sorted(set(EXPECTED_FIELD_UNITS.values()) - allowed_units)
    if missing_field_units:
        errors.append(f"allowed_units missing required field units: {missing_field_units}")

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
        src_obs = _try_parse_iso(meta.get("observed_at"))
        src_until = _try_parse_iso(meta.get("valid_until"))
        if as_of is not None:
            if src_obs is None or src_until is None or not (src_obs <= as_of < src_until):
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
        field = fact.get("field")
        if not sref or sref not in sources:
            errors.append(f"fact {fid} missing valid seller_source_ref: {sref}")
        else:
            if field not in sources[sref].get("fields_covered", []):
                errors.append(f"fact {fid} field {field} not covered by source {sref}")
        if not isinstance(unit, str) or not unit.strip() or unit not in allowed_units:
            errors.append(f"fact {fid} missing valid unit: {unit}")
        expected_unit = EXPECTED_FIELD_UNITS.get(field)
        if expected_unit is None:
            errors.append(f"fact {fid} unrecognized field: {field!r}")
        elif unit != expected_unit:
            errors.append(
                f"fact {fid} field {field!r} requires unit {expected_unit!r}, got {unit!r}"
            )
        if fact.get("match_class") != "EXACT_SKU" or fact.get("permitted_for_copy") is not True:
            errors.append(f"fact {fid} must be EXACT_SKU and permitted_for_copy=True")
        if field == "dimensions_cm":
            vals = fact.get("value")
            if unit != "cm" or not isinstance(vals, list) or len(vals) != 3 or any(
                not _is_positive_int(v) for v in vals
            ):
                errors.append(f"fact {fid} dimensions_cm must be 3 positive ints in cm")
            axes = fact.get("axes", {})
            if not isinstance(axes, dict) or [axes.get("width"), axes.get("depth"), axes.get("height")] != vals:
                errors.append(f"fact {fid} axes mismatch dimensions_cm")
        elif field in ("pack_count", "compartment_count"):
            if not _is_positive_int(fact.get("value")):
                errors.append(f"fact {fid} {field} must be a positive int, got {fact.get('value')!r}")
        elif field == "product_name":
            if not _is_non_empty_str(fact.get("value")):
                errors.append(f"fact {fid} product_name must be a non-empty string")
            else:
                fact_hits = scan_forbidden_claims(fact["value"], matrix)
                if fact_hits:
                    errors.append(f"fact {fid} triggered forbidden claims: {fact_hits}")
                try:
                    visual_market.check_ph_copy(fact["value"])
                except ValueError as exc:
                    errors.append(f"fact {fid} failed visual_market.check_ph_copy: {exc}")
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
    seen_slots = set()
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
        if slot not in ALLOWED_SLOT_SURFACES:
            errors.append(f"{cid} unrecognized slot: {slot!r}")
            continue

        seen_slots.add(slot)
        expected_surface = ALLOWED_SLOT_SURFACES[slot]
        if entry.get("stage_surface") != expected_surface:
            errors.append(
                f"{cid} stage_surface {entry.get('stage_surface')!r} != expected {expected_surface!r} for slot {slot!r}"
            )

        if slot == "title_term":
            if len(fids) != 1:
                errors.append(f"{cid} title_term must trace to exactly one seller fact")
            else:
                src_fact = facts_by_id[fids[0]]
                src_field = src_fact.get("field")
                expected_unit = EXPECTED_FIELD_UNITS.get(src_field)
                if expected_unit is not None and src_fact.get("unit") != expected_unit:
                    errors.append(
                        f"{cid} source fact {fids[0]} field {src_field!r} requires unit "
                        f"{expected_unit!r}, got {src_fact.get('unit')!r}"
                    )
                if src_field == "product_name":
                    expected_term = (
                        src_fact["value"] if _is_non_empty_str(src_fact.get("value")) else None
                    )
                elif src_field in ("pack_count", "compartment_count"):
                    expected_term = (
                        f"{src_fact['value']} {expected_unit.capitalize()}"
                        if expected_unit is not None and _is_positive_int(src_fact.get("value"))
                        else None
                    )
                else:
                    expected_term = None
                if expected_term is None or text != expected_term:
                    errors.append(f"{cid} text {text!r} does not match seller fact {expected_term!r}")
        elif slot in ("dimensions_line", "draft_description"):
            if len(fids) != 1:
                errors.append(f"{cid} {slot} must trace to exactly one seller fact")
            else:
                dim_fact = facts_by_id[fids[0]]
                dim_val = dim_fact.get("value")
                if dim_fact.get("field") != "dimensions_cm" or dim_fact.get("unit") != "cm":
                    errors.append(f"{cid} must trace to dimensions_cm in cm")
                if not isinstance(dim_val, list) or len(dim_val) != 3 or any(
                    not _is_positive_int(v) for v in dim_val
                ):
                    errors.append(f"{cid} dimension fact value must be a list of 3 positive ints, got {dim_val!r}")
                else:
                    dims = entry.get("dimensions_cm")
                    if dims != dim_val:
                        errors.append(f"{cid} dimensions_cm {dims} != seller fact {dim_val}")
                    expected_line = " × ".join(map(str, dim_val)) + " cm"
                    expected_text = (
                        expected_line if slot == "dimensions_line" else f"Fixture dimensions: {expected_line}."
                    )
                    if text != expected_text:
                        errors.append(f"{cid} text {text!r} != expected {expected_text!r}")
        elif slot == "composed_title":
            pass
        else:
            errors.append(f"{cid} unrecognized slot: {slot!r}")

    missing_slots = sorted(set(ALLOWED_SLOT_SURFACES) - seen_slots)
    if missing_slots:
        errors.append(f"permitted_copy missing required slots: {missing_slots}")

    for entry in permitted_entries:
        if entry.get("slot") == "composed_title":
            cid = entry.get("copy_id")
            parts = entry.get("component_copy_ids")
            if entry.get("join_separator") != COMPOSED_TITLE_JOIN_SEPARATOR:
                errors.append(
                    f"{cid} join_separator must be {COMPOSED_TITLE_JOIN_SEPARATOR!r}, "
                    f"got {entry.get('join_separator')!r}"
                )
            if not isinstance(parts, list) or not parts or any(pid not in copy_by_id for pid in parts):
                errors.append(f"{cid} missing valid component_copy_ids")
            else:
                non_term_parts = [pid for pid in parts if copy_by_id[pid].get("slot") != "title_term"]
                if non_term_parts:
                    errors.append(f"{cid} component_copy_ids must all have slot='title_term': {non_term_parts}")
                expected_fids = [fid for pid in parts for fid in copy_by_id[pid].get("fact_ids", [])]
                if entry.get("fact_ids") != expected_fids:
                    errors.append(f"{cid} fact_ids {entry.get('fact_ids')} != component fact_ids {expected_fids}")
                part_texts = [copy_by_id[pid].get("text") for pid in parts]
                if all(isinstance(t, str) for t in part_texts):
                    expected_title = COMPOSED_TITLE_JOIN_SEPARATOR.join(part_texts)
                    if entry.get("text") != expected_title:
                        errors.append(f"{cid} composed text {entry.get('text')!r} != {expected_title!r}")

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
    if not isinstance(unknowns, dict):
        errors.append("unknown_boundaries must be a dict")
        unknowns = {}
    extra_unknown_keys = sorted(set(unknowns) - set(REQUIRED_UNKNOWN_KEYS))
    if extra_unknown_keys:
        errors.append(f"unknown_boundaries has unexpected keys: {extra_unknown_keys}")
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
        expected_display = APPROVED_UNKNOWN_DISPLAY_TEXTS[key]
        if not isinstance(display, str) or "unknown" not in display.casefold():
            errors.append(f"unknown_boundaries.{key}.display_text must explicitly state unknown")
        elif display != expected_display:
            errors.append(
                f"unknown_boundaries.{key}.display_text {display!r} is not approved neutral unknown wording "
                f"(expected {expected_display!r})"
            )

    forbidden = matrix.get("forbidden_claims", {})
    for category in ("competitor", "cn_only", "warranty", "certification"):
        block = forbidden.get(category)
        if not isinstance(block, dict) or not block.get("forbidden_examples"):
            errors.append(f"forbidden_claims.{category} must define non-empty forbidden_examples")

    lifecycle = matrix.get("pass_lifecycle_contract", {})
    p1 = lifecycle.get("pass_1_active", {})
    p2 = lifecycle.get("pass_2_superseded", {})
    if p1.get("draft_state") != "LOCAL_SYNTHETIC_DRAFT":
        errors.append("pass_1_active.draft_state must be 'LOCAL_SYNTHETIC_DRAFT'")
    if p1.get("listing_publish_allowed") is not False:
        errors.append("pass_1_active.listing_publish_allowed must be False")
    if p1.get("execution_authorized") is not False:
        errors.append("pass_1_active.execution_authorized must be False")
    if p1.get("historical_label_required") is not False:
        errors.append("pass_1_active.historical_label_required must be False")
    if p1.get("reuse_enabled") is not True:
        errors.append("pass_1_active.reuse_enabled must be True")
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

    def _assert_error_contains(self, errors, *needles):
        self.assertTrue(errors, f"Expected validation errors matching {needles!r}, got []")
        matched = any(all(needle in err for needle in needles) for err in errors)
        self.assertTrue(
            matched,
            f"Expected an error containing all of {needles!r}, got: {errors!r}",
        )

    def _poison_product_name(self, value):
        mutated = deepcopy(self.matrix)
        mutated["seller_facts"][0]["value"] = value
        mutated["permitted_copy"][0]["text"] = value
        mutated["permitted_copy"][3]["text"] = f"{value} | 3 Compartments | 1 Piece"
        return mutated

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
        self._assert_error_contains(validate_matrix(missing_source), "PC-TITLE-01", "seller_source_refs")

        competitor_source = deepcopy(self.matrix)
        competitor_source["seller_facts"][0]["seller_source_ref"] = "SYN-COMP-NEAR-PH-002"
        competitor_source["permitted_copy"][0]["seller_source_refs"] = ["SYN-COMP-NEAR-PH-002"]
        self._assert_error_contains(
            validate_matrix(competitor_source), "fact SF-01", "missing valid seller_source_ref"
        )

        missing_unit = deepcopy(self.matrix)
        missing_unit["permitted_copy"][4]["units"] = [""]
        self._assert_error_contains(validate_matrix(missing_unit), "PC-DIM-LINE", "units")

        wrong_unit = deepcopy(self.matrix)
        wrong_unit["permitted_copy"][4]["units"] = ["mm"]
        wrong_unit["permitted_copy"][4]["text"] = "240 × 160 × 90 mm"
        self._assert_error_contains(validate_matrix(wrong_unit), "PC-DIM-LINE", "units")

        near_dim_leak = deepcopy(self.matrix)
        near_dim_leak["permitted_copy"][4]["dimensions_cm"] = [28, 18, 10]
        near_dim_leak["permitted_copy"][4]["text"] = "28 × 18 × 10 cm"
        near_dim_errors = validate_matrix(near_dim_leak)
        self._assert_error_contains(near_dim_errors, "PC-DIM-LINE", "triggered forbidden claims")
        self._assert_error_contains(near_dim_errors, "PC-DIM-LINE", "dimensions_cm")

        invented_title = deepcopy(self.matrix)
        invented_title["permitted_copy"][0]["text"] = "Invented Desk Caddy"
        self._assert_error_contains(
            validate_matrix(invented_title), "PC-TITLE-01", "does not match seller fact"
        )

        invented_count = deepcopy(self.matrix)
        invented_count["permitted_copy"][2]["text"] = "2 Pieces"
        self._assert_error_contains(
            validate_matrix(invented_count), "PC-TITLE-03", "does not match seller fact"
        )

    def test_rejects_field_unit_mismatch_even_when_copy_metadata_updated_consistently(self):
        compartment_as_cm = deepcopy(self.matrix)
        compartment_as_cm["seller_facts"][2]["unit"] = "cm"
        compartment_as_cm["permitted_copy"][1]["units"] = ["cm"]
        compartment_as_cm["permitted_copy"][1]["text"] = "3 Cm"
        compartment_as_cm["permitted_copy"][3]["units"] = ["en-PH_label", "cm", "piece"]
        compartment_as_cm["permitted_copy"][3]["text"] = "Desk Organizer Pouch | 3 Cm | 1 Piece"
        cm_errors = validate_matrix(compartment_as_cm)
        self._assert_error_contains(
            cm_errors, "fact SF-03", "compartment_count", "requires unit 'compartments'", "got 'cm'"
        )
        self._assert_error_contains(
            cm_errors, "PC-TITLE-02", "compartment_count", "requires unit 'compartments'", "got 'cm'"
        )
        self._assert_error_contains(
            cm_errors, "PC-TITLE-02", "text '3 Cm'", "does not match seller fact '3 Compartments'"
        )

        compartment_as_piece = deepcopy(self.matrix)
        compartment_as_piece["seller_facts"][2]["unit"] = "piece"
        compartment_as_piece["permitted_copy"][1]["units"] = ["piece"]
        compartment_as_piece["permitted_copy"][1]["text"] = "3 Piece"
        compartment_as_piece["permitted_copy"][3]["units"] = ["en-PH_label", "piece", "piece"]
        compartment_as_piece["permitted_copy"][3]["text"] = "Desk Organizer Pouch | 3 Piece | 1 Piece"
        self._assert_error_contains(
            validate_matrix(compartment_as_piece),
            "fact SF-03",
            "compartment_count",
            "requires unit 'compartments'",
            "got 'piece'",
        )

        pack_as_cm = deepcopy(self.matrix)
        pack_as_cm["seller_facts"][1]["unit"] = "cm"
        pack_as_cm["permitted_copy"][2]["units"] = ["cm"]
        pack_as_cm["permitted_copy"][2]["text"] = "1 Cm"
        pack_as_cm["permitted_copy"][3]["units"] = ["en-PH_label", "compartments", "cm"]
        pack_as_cm["permitted_copy"][3]["text"] = "Desk Organizer Pouch | 3 Compartments | 1 Cm"
        pack_errors = validate_matrix(pack_as_cm)
        self._assert_error_contains(
            pack_errors, "fact SF-02", "pack_count", "requires unit 'piece'", "got 'cm'"
        )
        self._assert_error_contains(
            pack_errors, "PC-TITLE-03", "pack_count", "requires unit 'piece'", "got 'cm'"
        )

        name_as_cm = deepcopy(self.matrix)
        name_as_cm["seller_facts"][0]["unit"] = "cm"
        name_as_cm["permitted_copy"][0]["units"] = ["cm"]
        name_as_cm["permitted_copy"][3]["units"] = ["cm", "compartments", "piece"]
        name_errors = validate_matrix(name_as_cm)
        self._assert_error_contains(
            name_errors, "fact SF-01", "product_name", "requires unit 'en-PH_label'", "got 'cm'"
        )
        self._assert_error_contains(
            name_errors, "PC-TITLE-01", "product_name", "requires unit 'en-PH_label'", "got 'cm'"
        )

        dim_as_piece = deepcopy(self.matrix)
        dim_as_piece["seller_facts"][3]["unit"] = "piece"
        dim_as_piece["permitted_copy"][4]["units"] = ["piece"]
        dim_as_piece["permitted_copy"][5]["units"] = ["piece"]
        dim_errors = validate_matrix(dim_as_piece)
        self._assert_error_contains(
            dim_errors, "fact SF-04", "dimensions_cm", "requires unit 'cm'", "got 'piece'"
        )
        self._assert_error_contains(dim_errors, "PC-DIM-LINE", "must trace to dimensions_cm in cm")

    def test_slot_allowlist_stage_surface_and_composed_title_boundaries(self):
        for bad_slot in ("tagline", "title_terms"):
            with self.subTest(bad_slot=bad_slot):
                mutated = deepcopy(self.matrix)
                mutated["permitted_copy"].append(
                    {
                        "copy_id": "PC-EXTRA-01",
                        "stage_surface": "2.1",
                        "slot": bad_slot,
                        "text": "Invented Marketing Tagline",
                        "fact_ids": ["SF-01"],
                        "seller_source_refs": ["SYN-SELLER-CAT-PH-DESK-001"],
                        "units": ["en-PH_label"],
                        "match_class": "EXACT_SKU",
                    }
                )
                self._assert_error_contains(
                    validate_matrix(mutated), "PC-EXTRA-01", "unrecognized slot", bad_slot
                )

        wrong_surface_title = deepcopy(self.matrix)
        wrong_surface_title["permitted_copy"][0]["stage_surface"] = "2.3"
        self._assert_error_contains(
            validate_matrix(wrong_surface_title), "PC-TITLE-01", "stage_surface", "expected '2.1'"
        )

        wrong_surface_dim = deepcopy(self.matrix)
        wrong_surface_dim["permitted_copy"][4]["stage_surface"] = "2.1"
        self._assert_error_contains(
            validate_matrix(wrong_surface_dim), "PC-DIM-LINE", "stage_surface", "expected '2.3'"
        )

        missing_slot = deepcopy(self.matrix)
        missing_slot["permitted_copy"] = [
            e for e in missing_slot["permitted_copy"] if e["slot"] != "draft_description"
        ]
        self._assert_error_contains(
            validate_matrix(missing_slot), "missing required slots", "draft_description"
        )

        multi_fact_dim = deepcopy(self.matrix)
        multi_fact_dim["permitted_copy"][4]["fact_ids"] = ["SF-04", "SF-01"]
        multi_fact_dim["permitted_copy"][4]["seller_source_refs"] = [
            "SYN-SELLER-CAT-PH-DESK-001",
            "SYN-SELLER-SPEC-PH-DESK-001",
        ]
        multi_fact_dim["permitted_copy"][4]["units"] = ["cm", "en-PH_label"]
        self._assert_error_contains(
            validate_matrix(multi_fact_dim),
            "PC-DIM-LINE",
            "dimensions_line must trace to exactly one seller fact",
        )

        none_dim = deepcopy(self.matrix)
        none_dim["seller_facts"][3]["value"] = None
        none_dim_errors = validate_matrix(none_dim)
        self._assert_error_contains(none_dim_errors, "fact SF-04", "dimensions_cm must be 3 positive ints in cm")
        self._assert_error_contains(
            none_dim_errors, "PC-DIM-LINE", "dimension fact value must be a list of 3 positive ints"
        )

        tampered_sep = deepcopy(self.matrix)
        tampered_sep["permitted_copy"][3]["join_separator"] = " | FREE SHIPPING | "
        tampered_sep["permitted_copy"][3]["text"] = (
            "Desk Organizer Pouch | FREE SHIPPING | 3 Compartments | FREE SHIPPING | 1 Piece"
        )
        tampered_sep_errors = validate_matrix(tampered_sep)
        self._assert_error_contains(
            tampered_sep_errors, "PC-TITLE-COMPOSED", "join_separator must be ' | '"
        )
        self._assert_error_contains(tampered_sep_errors, "PC-TITLE-COMPOSED", "composed text")

        non_term_component = deepcopy(self.matrix)
        non_term_component["permitted_copy"][3]["component_copy_ids"] = [
            "PC-TITLE-01",
            "PC-DIM-LINE",
        ]
        non_term_component["permitted_copy"][3]["fact_ids"] = ["SF-01", "SF-04"]
        non_term_component["permitted_copy"][3]["seller_source_refs"] = [
            "SYN-SELLER-CAT-PH-DESK-001",
            "SYN-SELLER-SPEC-PH-DESK-001",
        ]
        non_term_component["permitted_copy"][3]["units"] = ["en-PH_label", "cm"]
        non_term_component["permitted_copy"][3]["text"] = "Desk Organizer Pouch | 24 × 16 × 9 cm"
        self._assert_error_contains(
            validate_matrix(non_term_component),
            "PC-TITLE-COMPOSED",
            "component_copy_ids must all have slot='title_term'",
            "PC-DIM-LINE",
        )

        mismatched_composed_fids = deepcopy(self.matrix)
        mismatched_composed_fids["permitted_copy"][3]["fact_ids"] = ["SF-01", "SF-02", "SF-03"]
        mismatched_composed_fids["permitted_copy"][3]["units"] = [
            "en-PH_label",
            "piece",
            "compartments",
        ]
        self._assert_error_contains(
            validate_matrix(mismatched_composed_fids),
            "PC-TITLE-COMPOSED",
            "!= component fact_ids",
        )

    def test_identity_count_and_pass1_lifecycle_boundaries(self):
        seller_cases = (
            ("workspace_id", "", "case_pin.seller_identity.workspace_id"),
            ("site", "CN", "case_pin.seller_identity.site"),
            ("seller_shop", "", "case_pin.seller_identity.seller_shop"),
            ("product_id", None, "case_pin.seller_identity.product_id"),
            ("sku_id", "   ", "case_pin.seller_identity.sku_id"),
            ("sku_revision", 0, "case_pin.seller_identity.sku_revision"),
            ("sku_revision", True, "case_pin.seller_identity.sku_revision"),
        )
        for field, bad_val, expected_reason in seller_cases:
            with self.subTest(seller_field=field, bad_val=bad_val):
                mutated = deepcopy(self.matrix)
                mutated["case_pin"]["seller_identity"][field] = bad_val
                self._assert_error_contains(validate_matrix(mutated), expected_reason)

        research_cases = (
            ("site", "CN", "case_pin.research_identity.site"),
            ("observed_shop", "", "case_pin.research_identity.observed_shop"),
            ("product_id", "", "case_pin.research_identity.product_id"),
            ("sku_id", None, "case_pin.research_identity.sku_id"),
        )
        for field, bad_val, expected_reason in research_cases:
            with self.subTest(research_field=field, bad_val=bad_val):
                mutated = deepcopy(self.matrix)
                mutated["case_pin"]["research_identity"][field] = bad_val
                self._assert_error_contains(validate_matrix(mutated), expected_reason)

        mapping_cases = (
            ("mapping_id", "", "case_pin.identity_mapping.mapping_id"),
            ("mapping_revision", 0, "case_pin.identity_mapping.mapping_revision"),
            ("mapping_revision", True, "case_pin.identity_mapping.mapping_revision"),
            ("source_ref", "SYN-COMP-MAP-001", "case_pin.identity_mapping.source_ref"),
        )
        for field, bad_val, expected_reason in mapping_cases:
            with self.subTest(mapping_field=field, bad_val=bad_val):
                mutated = deepcopy(self.matrix)
                mutated["case_pin"]["identity_mapping"][field] = bad_val
                self._assert_error_contains(validate_matrix(mutated), expected_reason)

        for fact_idx, field_name in ((1, "pack_count"), (2, "compartment_count")):
            for bad_val in (0, -2, True, False):
                with self.subTest(count_field=field_name, bad_val=bad_val):
                    mutated = deepcopy(self.matrix)
                    mutated["seller_facts"][fact_idx]["value"] = bad_val
                    self._assert_error_contains(
                        validate_matrix(mutated), field_name, "must be a positive int"
                    )

        p1_cases = (
            ("execution_authorized", True, "pass_1_active.execution_authorized must be False"),
            ("historical_label_required", True, "pass_1_active.historical_label_required must be False"),
            ("reuse_enabled", False, "pass_1_active.reuse_enabled must be True"),
            ("listing_publish_allowed", True, "pass_1_active.listing_publish_allowed must be False"),
        )
        for field, bad_val, expected_reason in p1_cases:
            with self.subTest(pass_1_field=field, bad_val=bad_val):
                mutated = deepcopy(self.matrix)
                mutated["pass_lifecycle_contract"]["pass_1_active"][field] = bad_val
                self._assert_error_contains(validate_matrix(mutated), expected_reason)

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

        near_title_leak = self._poison_product_name("Heavy-Duty Waterproof Desk Pouch")
        near_title_errors = validate_matrix(near_title_leak)
        self._assert_error_contains(
            near_title_errors,
            "fact SF-01",
            "triggered forbidden claims",
            "near_match_literal:Heavy-Duty Waterproof Desk Pouch",
        )
        self._assert_error_contains(
            near_title_errors,
            "PC-TITLE-01",
            "triggered forbidden claims",
            "near_match_literal:Heavy-Duty Waterproof Desk Pouch",
        )

        near_class_leak = deepcopy(self.matrix)
        near_class_leak["permitted_copy"][0]["match_class"] = "NEAR_SAME_USE"
        self._assert_error_contains(
            validate_matrix(near_class_leak), "PC-TITLE-01", "match_class must be EXACT_SKU"
        )

        collapsed_shop = deepcopy(self.matrix)
        collapsed_shop["case_pin"]["research_identity"]["observed_shop"] = seller["seller_shop"]
        self._assert_error_contains(
            validate_matrix(collapsed_shop), "observed_shop must be distinct from seller_shop"
        )

        research_sku_leak = self._poison_product_name(research["sku_id"])
        research_sku_errors = validate_matrix(research_sku_leak)
        self._assert_error_contains(
            research_sku_errors,
            "fact SF-01",
            "triggered forbidden claims",
            f"research_identity_literal:{research['sku_id']}",
        )
        self._assert_error_contains(
            research_sku_errors,
            "PC-TITLE-01",
            "triggered forbidden claims",
            f"research_identity_literal:{research['sku_id']}",
        )

    def test_unknown_support_returns_stay_explicitly_unknown(self):
        unknowns = self.matrix["unknown_boundaries"]
        for key in REQUIRED_UNKNOWN_KEYS:
            self.assertEqual(unknowns[key]["status"], "unknown")
            self.assertIsNone(unknowns[key]["structured_value"])
            self.assertIsNone(unknowns[key]["permitted_default_selection"])
            self.assertIn("unknown", unknowns[key]["display_text"].casefold())
            self.assertEqual(unknowns[key]["display_text"], APPROVED_UNKNOWN_DISPLAY_TEXTS[key])

        coerced_false = deepcopy(self.matrix)
        coerced_false["unknown_boundaries"]["returns"]["structured_value"] = False
        self._assert_error_contains(
            validate_matrix(coerced_false), "unknown_boundaries.returns.structured_value must be None"
        )

        default_selected = deepcopy(self.matrix)
        default_selected["unknown_boundaries"]["support"]["permitted_default_selection"] = "7-day support"
        self._assert_error_contains(
            validate_matrix(default_selected),
            "unknown_boundaries.support.permitted_default_selection must be None",
        )

    def test_rejects_unapproved_unknown_display_wording_while_preserving_neutral_placeholders(self):
        self.assertEqual(validate_matrix(self.matrix), [])
        for key, expected_placeholder in APPROVED_UNKNOWN_DISPLAY_TEXTS.items():
            self.assertEqual(self.matrix["unknown_boundaries"][key]["display_text"], expected_placeholder)

        promised_returns = deepcopy(self.matrix)
        promised_returns["unknown_boundaries"]["returns"]["display_text"] = "Unknown — 7-day free returns"
        self._assert_error_contains(
            validate_matrix(promised_returns),
            "unknown_boundaries.returns.display_text",
            "Unknown — 7-day free returns",
            "not approved neutral unknown wording",
        )

        unapproved_cases = (
            ("warranty", "Unknown — 1-year warranty included"),
            ("certification", "Unknown — FDA approved pending"),
            ("cod", "Unknown — COD available nationwide"),
            ("delivery", "Unknown — 24-hour express shipping"),
            ("support", "Unknown — 24/7 free replacement"),
            ("after_sales", "Unknown — 七天无理由退换"),
        )
        for key, bad_display in unapproved_cases:
            with self.subTest(unknown_key=key, bad_display=bad_display):
                mutated = deepcopy(self.matrix)
                mutated["unknown_boundaries"][key]["display_text"] = bad_display
                self._assert_error_contains(
                    validate_matrix(mutated),
                    f"unknown_boundaries.{key}.display_text",
                    bad_display,
                    "not approved neutral unknown wording",
                )

        missing_unknown_word = deepcopy(self.matrix)
        missing_unknown_word["unknown_boundaries"]["returns"]["display_text"] = "Pending return confirmation"
        self._assert_error_contains(
            validate_matrix(missing_unknown_word),
            "unknown_boundaries.returns.display_text must explicitly state unknown",
        )

    def test_zero_forbidden_claims_and_detectors_catch_every_seeded_example(self):
        for entry in self.matrix["permitted_copy"]:
            self.assertEqual(scan_forbidden_claims(entry["text"], self.matrix), {})

        for category, block in self.matrix["forbidden_claims"].items():
            for sample in block["forbidden_examples"]:
                with self.subTest(category=category, sample=sample):
                    hits = scan_forbidden_claims(sample, self.matrix)
                    self.assertIn(category, hits, f"Expected {category} hit for {sample!r}, got {hits}")

        for dim_variant in (
            "Desk Organizer Pouch 28 x 18 x 10 cm",
            "28x18x10 cm",
            "Desk Organizer Pouch 28 x 18 x 10",
        ):
            with self.subTest(near_dim_variant=dim_variant):
                hits = scan_forbidden_claims(dim_variant, self.matrix)
                self.assertIn("competitor", hits)
                self.assertIn("near_match_dimensions:28x18x10", hits["competitor"])
        self.assertEqual(scan_forbidden_claims("Desk Organizer Pouch 24 x 16 x 9 cm", self.matrix), {})

        for category, seeded, expected_reason in (
            ("competitor", "Desk Organizer Pouch | #1 bestseller on TikTok PH", "competitor_pattern"),
            ("competitor", "Desk Organizer Pouch 28 x 18 x 10 cm", "near_match_dimensions:28x18x10"),
            ("cn_only", "Desk Organizer Pouch 桌面收纳袋", "cn_only_pattern_or_cjk"),
            ("warranty", "Desk Organizer Pouch | 1-year warranty", "warranty_or_return_promise_pattern"),
            ("certification", "Desk Organizer Pouch | FDA approved", "certification_pattern"),
        ):
            with self.subTest(seeded_category=category, seeded=seeded):
                mutated = self._poison_product_name(seeded)
                errors = validate_matrix(mutated)
                self._assert_error_contains(
                    errors, "fact SF-01", "triggered forbidden claims", f"'{category}'", expected_reason
                )
                self._assert_error_contains(
                    errors, "PC-TITLE-01", "triggered forbidden claims", f"'{category}'", expected_reason
                )
                self._assert_error_contains(
                    errors, "PC-TITLE-COMPOSED", "triggered forbidden claims", f"'{category}'", expected_reason
                )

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
                self._assert_error_contains(validate_matrix(mutated), f"governance_flags.{field}")

        delegated = deepcopy(self.matrix)
        delegated["delegation"]["assistants_assigned"] = ["Copy Assistant"]
        self._assert_error_contains(validate_matrix(delegated), "direct Art Director ownership")

        raw_matrix_text = MATRIX_PATH.read_text(encoding="utf-8")
        self.assertNotIn("http://", raw_matrix_text)
        self.assertNotIn("https://", raw_matrix_text)

        m1a_recursive_files = [p for p in WORKBENCH_TESTS_DIR.rglob("*m1a*") if p.is_file()]
        self.assertTrue(m1a_recursive_files)
        for path in m1a_recursive_files:
            self.assertNotIn(path.suffix.lower(), FORBIDDEN_MEDIA_AND_FONT_SUFFIXES)

        m1a_core_files = [
            p
            for p in WORKBENCH_TESTS_DIR.rglob("*")
            if p.is_file()
            and p.stem in {"m1a_seller_facts_copy_matrix", "test_m1a_seller_facts_copy_matrix"}
        ]
        self.assertEqual(
            {p.relative_to(WORKBENCH_TESTS_DIR).as_posix() for p in m1a_core_files},
            {"m1a_seller_facts_copy_matrix.json", "test_m1a_seller_facts_copy_matrix.py"},
        )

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
