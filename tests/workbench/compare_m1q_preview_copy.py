"""M1-Q automated comparator for real M1-P Pass-1/Pass-2 previews against the M1-A matrix.

Plan basis: work/2026-12-12/product-aligned-plan/final-plan-r1.md#L133 (M1-Q).
Owner: Art Director (direct owner; zero assistants; zero media/font/gflow/network actions).

NON-SIGN-OFF NOTICE:
This comparator verifies offline synthetic preview copy alignment against the M1-A matrix only.
It grants ZERO commercial sign-off and ZERO native-language (HS-08) sign-off.

Run (from repo root):
    python -B -X utf8 tests/workbench/compare_m1q_preview_copy.py
    python -B -X utf8 tests/workbench/compare_m1q_preview_copy.py --bundle <captured-real-bundle.json>
    python -B -X utf8 tests/workbench/compare_m1q_preview_copy.py --bundle <bundle.json> --seed-fault <fault>
"""

import argparse
from copy import deepcopy
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

WORKBENCH_TESTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = WORKBENCH_TESTS_DIR.parents[1]
TOOL_DIR = REPO_ROOT / "tools" / "dt-client-poster-mvp"
CAPTURE_SCRIPT = WORKBENCH_TESTS_DIR / "capture-m1q-real-previews.cjs"

for _p in (str(WORKBENCH_TESTS_DIR), str(TOOL_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from test_m1a_seller_facts_copy_matrix import (  # noqa: E402
    CN_ONLY_RE,
    MATRIX_PATH,
    load_matrix,
    scan_forbidden_claims,
    validate_matrix,
)
from workflow_lead_weekly import encode as canonical_encode  # noqa: E402

TITLE_UI_PREFIX = "标题："
EXPECTED_DIM_LABELS = ["长", "宽", "高"]
SELLER_IDENTITY_KEYS = ("workspace_id", "site", "seller_shop", "product_id", "sku_id", "sku_revision")
SELLER_IDENTITY_MATRIX_PINS = ("site", "product_id", "sku_id", "sku_revision")
SKU_SEGMENT_RE = re.compile(r"^SKU\s+(\S+)\s+第\s+(\d+)\s+版$")
FIXED_CARD_TITLE_RE = re.compile(r"第 \d+ 版决定的草稿")
FIXED_HISTORICAL_NOTE_RE = re.compile(
    r"第 \d+ 版决定的草稿，(?:因筛选或状态更新已失效|已被第 \d+ 版取代)，不能复用。"
)
FIXED_SOURCE_PREFIX_RE = re.compile(r"来源：卖家资料")
FIXED_SOURCE_DECISION_DRAFT_RE = re.compile(r"·\s*第 \d+ 版决定\s*·\s*草稿")
FIXED_SOURCE_SKU_REV_RE = re.compile(r"(SKU\s+\S+)\s+第 \d+ 版")

SIGNOFF_STATEMENT = {
    "commercial_signoff": False,
    "commercial_signoff_claimed": False,
    "native_language_hs08_signoff": False,
    "hs08_signoff_claimed": False,
    "disclaimer": (
        "NON-SIGN-OFF NOTICE: This M1-Q comparator checks offline synthetic preview copy "
        "alignment against the M1-A matrix only. It grants ZERO commercial sign-off and "
        "ZERO native-language (HS-08) sign-off."
    ),
}

SEEDED_FAULT_CODES = {
    "seller_source_mismatch": "SELLER_SOURCE_MISMATCH",
    "unit_mismatch": "UNIT_MISMATCH",
    "competitor": "FORBIDDEN_COMPETITOR_STRING",
    "warranty": "FORBIDDEN_WARRANTY_STRING",
    "certification": "FORBIDDEN_CERTIFICATION_STRING",
    "cn_only": "FORBIDDEN_CN_ONLY_STRING",
    "missing_historical_label": "MISSING_HISTORICAL_LABEL",
}

FORBIDDEN_CATEGORY_TO_CODE = {
    "competitor": "FORBIDDEN_COMPETITOR_STRING",
    "warranty": "FORBIDDEN_WARRANTY_STRING",
    "certification": "FORBIDDEN_CERTIFICATION_STRING",
    "cn_only": "FORBIDDEN_CN_ONLY_STRING",
}

UNIT_TOKEN_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([A-Za-z][A-Za-z0-9_-]*)\s*$")
TITLE_UNIT_MISMATCH_RE = re.compile(
    r"\b\d+\s*(?:cm|mm|in|inch|inches|ft|kg|g|ml|l|pack|packs|box|boxes)\b",
    re.IGNORECASE,
)


def _add_fault(faults, code, surface, detail):
    faults.append({"code": code, "surface": surface, "detail": detail})


def _try_parse_iso(value):
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _matrix_lookup(matrix):
    facts_by_field = {row["field"]: row for row in matrix["seller_facts"]}
    copy_by_id = {row["copy_id"]: row for row in matrix["permitted_copy"]}
    return {
        "facts_by_field": facts_by_field,
        "copy_by_id": copy_by_id,
        "seller_sources": matrix["seller_sources"],
        "allowed_units": set(matrix["allowed_units"]),
        "seller_identity": matrix["case_pin"]["seller_identity"],
        "research_identity": matrix["case_pin"]["research_identity"],
        "near_match_identity": matrix["near_match_comparison"]["near_match_identity"],
        "expected_title": copy_by_id["PC-TITLE-COMPOSED"]["text"],
        "expected_description": copy_by_id["PC-DIM-DRAFT"]["text"],
        "expected_dims": list(facts_by_field["dimensions_cm"]["value"]),
        "expected_dim_unit": facts_by_field["dimensions_cm"]["unit"],
        "expected_catalog_ref": copy_by_id["PC-TITLE-01"]["seller_source_refs"][0],
        "expected_spec_ref": copy_by_id["PC-DIM-DRAFT"]["seller_source_refs"][0],
        "lifecycle": matrix["pass_lifecycle_contract"],
    }


def _status_segment_matches(value, required_label):
    """Compare the normalized status segment before the middle dot strictly against required_label."""
    if not isinstance(value, str):
        return False
    status_segment = " ".join(value.split("·", 1)[0].split())
    return status_segment.casefold() == required_label.casefold()


def _aria_label_has_exact_status(aria_label, required_label):
    if not isinstance(aria_label, str):
        return False
    segments = [" ".join(part.split()).casefold() for part in aria_label.split("：")]
    return required_label.casefold() in segments


def _revision_row_has_exact_status(row_text, required_label):
    if not isinstance(row_text, str) or "草稿：" not in row_text:
        return False
    draft_part = row_text.split("草稿：", 1)[1]
    return _status_segment_matches(draft_part, required_label)


def _strip_fixed_source_cn_chrome(text):
    if not isinstance(text, str):
        return text
    cleaned = FIXED_SOURCE_PREFIX_RE.sub(" ", text, count=1)
    cleaned = FIXED_SOURCE_DECISION_DRAFT_RE.sub(" ", cleaned, count=1)
    cleaned = FIXED_SOURCE_SKU_REV_RE.sub(r"\1", cleaned, count=1)
    return cleaned


def _strip_fixed_card_cn_chrome(text, *, is_historical):
    """Strip only fixed M1-P Chinese UI chrome labels, leaving product copy and extra text intact."""
    if not isinstance(text, str):
        return text
    cleaned = text
    if is_historical:
        cleaned = FIXED_HISTORICAL_NOTE_RE.sub(" ", cleaned, count=1)
    cleaned = FIXED_CARD_TITLE_RE.sub(" ", cleaned, count=1)
    if is_historical:
        cleaned = cleaned.replace("已失效", " ", 1)
    else:
        cleaned = cleaned.replace("当前", " ", 1)
    cleaned = cleaned.replace(TITLE_UI_PREFIX, " ", 1)
    for dim_label in EXPECTED_DIM_LABELS:
        cleaned = re.sub(rf"{re.escape(dim_label)}(?=\s*\d)", " ", cleaned, count=1)
    return _strip_fixed_source_cn_chrome(cleaned)


def _validate_seller_identity(faults, surface, identity, expected_seller, forbidden_shops):
    if not isinstance(identity, dict):
        _add_fault(faults, "SELLER_SOURCE_MISMATCH", surface, "missing seller_identity")
        return False
    ok = True
    for key in SELLER_IDENTITY_KEYS:
        if key not in identity:
            _add_fault(faults, "SELLER_SOURCE_MISMATCH", f"{surface}.{key}", f"missing seller_identity.{key}")
            ok = False
    for key in ("workspace_id", "seller_shop"):
        val = identity.get(key)
        if not isinstance(val, str) or not val.strip():
            _add_fault(
                faults,
                "SELLER_SOURCE_MISMATCH",
                f"{surface}.{key}",
                f"{key} must be a non-empty string, got {val!r}",
            )
            ok = False
    for field in SELLER_IDENTITY_MATRIX_PINS:
        val = identity.get(field)
        exp = expected_seller[field]
        if isinstance(val, bool) or val != exp:
            _add_fault(
                faults,
                "SELLER_SOURCE_MISMATCH",
                f"{surface}.{field}",
                f"{field} {val!r} != expected {exp!r}",
            )
            ok = False
    if identity.get("seller_shop") in forbidden_shops:
        _add_fault(
            faults,
            "SELLER_SOURCE_MISMATCH",
            f"{surface}.seller_shop",
            f"seller_shop {identity.get('seller_shop')!r} collides with competitor observed_shop",
        )
        ok = False
    return ok


def _scan_text_for_forbidden(faults, matrix, surface, text, *, include_cjk=True):
    if not isinstance(text, str):
        _add_fault(faults, "INVALID_COPY_VALUE", surface, f"expected string, got {type(text).__name__}")
        return
    hits = scan_forbidden_claims(text, matrix)
    for category, reasons in hits.items():
        if category == "cn_only" and not include_cjk:
            if CN_ONLY_RE.search(text):
                _add_fault(
                    faults,
                    "FORBIDDEN_CN_ONLY_STRING",
                    surface,
                    f"forbidden cn_only token found in {surface}: {text!r}",
                )
            continue
        code = FORBIDDEN_CATEGORY_TO_CODE.get(category, f"FORBIDDEN_{category.upper()}_STRING")
        _add_fault(
            faults,
            code,
            surface,
            f"forbidden {category} claim ({', '.join(reasons)}) in {surface}: {text!r}",
        )


def _check_provenance(faults, bundle):
    if not isinstance(bundle, dict):
        _add_fault(faults, "INVALID_BUNDLE", "bundle", "bundle root must be a JSON object")
        return
    if bundle.get("schema_version") != "m1q-real-m1p-preview-bundle-v1":
        _add_fault(
            faults,
            "INVALID_PROVENANCE",
            "bundle.schema_version",
            f"unexpected schema_version {bundle.get('schema_version')!r}",
        )
    if bundle.get("capture_mode") != "real_m1p_browser_and_server":
        _add_fault(
            faults,
            "INVALID_PROVENANCE",
            "bundle.capture_mode",
            "comparator requires real M1-P browser + server capture, not hand-typed fixtures",
        )
    prov = bundle.get("provenance")
    if not isinstance(prov, dict):
        _add_fault(faults, "INVALID_PROVENANCE", "bundle.provenance", "missing provenance object")
        return
    if prov.get("port") == 8788 or prov.get("port_is_not_8788") is not True:
        _add_fault(faults, "ISOLATION_VIOLATION", "provenance.port", f"invalid QA port: {prov.get('port')!r}")
    if prov.get("port_8788_closed_before") is not True or prov.get("port_8788_closed_after") is not True:
        _add_fault(faults, "ISOLATION_VIOLATION", "provenance.port_8788", "port 8788 must stay untouched/closed")
    if prov.get("disposable_profile") is not True:
        _add_fault(faults, "ISOLATION_VIOLATION", "provenance.disposable_profile", "disposable profile required")
    if prov.get("egress_attempts") != 0:
        _add_fault(
            faults,
            "ISOLATION_VIOLATION",
            "provenance.egress_attempts",
            f"expected 0 egress attempts, got {prov.get('egress_attempts')!r}",
        )
    if prov.get("foreign_requests") != []:
        _add_fault(
            faults,
            "ISOLATION_VIOLATION",
            "provenance.foreign_requests",
            f"expected 0 foreign browser requests, got {prov.get('foreign_requests')!r}",
        )
    if prov.get("harness_clean_shutdown") is not True:
        _add_fault(faults, "ISOLATION_VIOLATION", "provenance.harness_clean_shutdown", "harness did not shut down cleanly")


def _check_seller_evidence_and_sources(faults, matrix, ref_data, phase_name, draft, card, seller_evidence):
    surface_prefix = f"{phase_name}.seller_evidence"
    expected_catalog_ref = ref_data["expected_catalog_ref"]
    expected_spec_ref = ref_data["expected_spec_ref"]
    expected_refs = {expected_catalog_ref, expected_spec_ref}

    spec_ref = draft.get("spec_source_ref")
    if spec_ref != expected_spec_ref:
        _add_fault(
            faults,
            "SELLER_SOURCE_MISMATCH",
            f"{phase_name}.api.spec_source_ref",
            f"spec_source_ref {spec_ref!r} != expected M1-A seller source {expected_spec_ref!r}",
        )
    if "catalog_source_ref" in draft and draft.get("catalog_source_ref") != expected_catalog_ref:
        _add_fault(
            faults,
            "SELLER_SOURCE_MISMATCH",
            f"{phase_name}.api.catalog_source_ref",
            f"catalog_source_ref {draft.get('catalog_source_ref')!r} != expected M1-A seller source {expected_catalog_ref!r}",
        )

    draft_hashes = draft.get("seller_source_sha256")
    if not isinstance(draft_hashes, dict) or set(draft_hashes.keys()) != expected_refs:
        _add_fault(
            faults,
            "SELLER_SOURCE_MISMATCH",
            f"{phase_name}.api.seller_source_sha256",
            f"seller_source_sha256 keys {sorted(draft_hashes.keys()) if isinstance(draft_hashes, dict) else draft_hashes!r} "
            f"!= expected {sorted(expected_refs)!r}",
        )
        draft_hashes = {}

    # Check seller identity matches M1-A SKU pins, allows runtime workspace/shop, and never reuses competitor shops.
    draft_seller = draft.get("seller_identity")
    expected_seller = ref_data["seller_identity"]
    forbidden_shops = {
        ref_data["research_identity"]["observed_shop"],
        ref_data["near_match_identity"]["observed_shop"],
    }
    _validate_seller_identity(
        faults,
        f"{phase_name}.api.seller_identity",
        draft_seller,
        expected_seller,
        forbidden_shops,
    )

    # Check actual registered seller source records captured from server custody.
    sources_map = (seller_evidence or {}).get("seller_sources")
    if not isinstance(sources_map, dict) or not expected_refs.issubset(sources_map.keys()):
        _add_fault(
            faults,
            "SELLER_SOURCE_MISMATCH",
            f"{surface_prefix}.seller_sources",
            f"missing registered seller source evidence for {sorted(expected_refs)!r}",
        )
        sources_map = {}

    for sref in sorted(expected_refs):
        matrix_src = ref_data["seller_sources"][sref]
        if not sref.startswith("SYN-SELLER-"):
            _add_fault(faults, "SELLER_SOURCE_MISMATCH", f"{surface_prefix}.{sref}", f"non-seller source_ref {sref!r}")
            continue
        entry = sources_map.get(sref)
        if not isinstance(entry, dict) or not isinstance(entry.get("record"), dict):
            _add_fault(faults, "SELLER_SOURCE_MISMATCH", f"{surface_prefix}.{sref}", "missing server seller source record")
            continue
        rec = entry["record"]
        if rec.get("source_ref") != sref:
            _add_fault(
                faults,
                "SELLER_SOURCE_MISMATCH",
                f"{surface_prefix}.{sref}.source_ref",
                f"record source_ref {rec.get('source_ref')!r} != {sref!r}",
            )
        if rec.get("origin") != matrix_src["origin"]:
            _add_fault(
                faults,
                "SELLER_SOURCE_MISMATCH",
                f"{surface_prefix}.{sref}.origin",
                f"origin {rec.get('origin')!r} != expected {matrix_src['origin']!r}",
            )
        if rec.get("kind") != matrix_src["source_kind"]:
            _add_fault(
                faults,
                "SELLER_SOURCE_MISMATCH",
                f"{surface_prefix}.{sref}.kind",
                f"kind {rec.get('kind')!r} != expected {matrix_src['source_kind']!r}",
            )
        rec_seller = rec.get("seller_identity")
        _validate_seller_identity(
            faults,
            f"{surface_prefix}.{sref}.seller_identity",
            rec_seller,
            expected_seller,
            forbidden_shops,
        )
        if isinstance(draft_seller, dict) and isinstance(rec_seller, dict) and rec_seller != draft_seller:
            _add_fault(
                faults,
                "SELLER_SOURCE_MISMATCH",
                f"{surface_prefix}.{sref}.seller_identity",
                f"source record seller_identity {rec_seller!r} != draft seller_identity {draft_seller!r}",
            )
        obs = _try_parse_iso(rec.get("observed_at"))
        until = _try_parse_iso(rec.get("valid_until"))
        if obs is None or until is None or not (obs < until):
            _add_fault(
                faults,
                "SELLER_SOURCE_MISMATCH",
                f"{surface_prefix}.{sref}.validity",
                f"invalid observed_at/valid_until window: {rec.get('observed_at')!r} .. {rec.get('valid_until')!r}",
            )
        computed_sha = hashlib.sha256(canonical_encode(rec)).hexdigest()
        recorded_sha = entry.get("canonical_sha256")
        draft_sha = draft_hashes.get(sref)
        if recorded_sha != computed_sha or draft_sha != computed_sha:
            _add_fault(
                faults,
                "SELLER_SOURCE_MISMATCH",
                f"{surface_prefix}.{sref}.sha256",
                f"digest mismatch: computed={computed_sha[:12]} recorded={str(recorded_sha)[:12]} draft={str(draft_sha)[:12]}",
            )
        # Scan string values inside seller evidence for forbidden claims too, and verify values match M1-A.
        values = rec.get("values", {})
        if isinstance(values, dict):
            if sref == expected_spec_ref and values.get("dimensions_cm") != ref_data["expected_dims"]:
                _add_fault(
                    faults,
                    "SELLER_SOURCE_MISMATCH",
                    f"{surface_prefix}.{sref}.values.dimensions_cm",
                    f"source dimensions_cm {values.get('dimensions_cm')!r} != M1-A {ref_data['expected_dims']!r}",
                )
            if sref == expected_catalog_ref:
                expected_terms = [
                    row["text"] for row in matrix["permitted_copy"] if row.get("slot") == "title_term"
                ]
                if values.get("title_terms") != expected_terms:
                    _add_fault(
                        faults,
                        "SELLER_SOURCE_MISMATCH",
                        f"{surface_prefix}.{sref}.values.title_terms",
                        f"source title_terms {values.get('title_terms')!r} != M1-A {expected_terms!r}",
                    )
            for vkey, vval in values.items():
                if isinstance(vval, str):
                    _scan_text_for_forbidden(faults, matrix, f"{surface_prefix}.{sref}.values.{vkey}", vval)
                elif isinstance(vval, list):
                    for idx, item in enumerate(vval):
                        if isinstance(item, str):
                            _scan_text_for_forbidden(
                                faults, matrix, f"{surface_prefix}.{sref}.values.{vkey}[{idx}]", item
                            )

    # Check rendered DOM .m1p-source displays the exact hash prefixes, draft_task_id, and seller SKU.
    source_text = (card or {}).get("sourceText", "")
    if not isinstance(source_text, str) or not source_text.strip():
        _add_fault(faults, "SELLER_SOURCE_MISMATCH", f"{phase_name}.dom.sourceText", "rendered .m1p-source is missing")
    else:
        expected_prefixes = {}
        for sref in sorted(expected_refs):
            digest = draft_hashes.get(sref) or (
                sources_map.get(sref, {}).get("canonical_sha256")
                if isinstance(sources_map.get(sref), dict)
                else None
            )
            if digest:
                expected_prefixes[sref] = str(digest)[:12]
        for sref, prefix in expected_prefixes.items():
            if not prefix or prefix not in source_text:
                _add_fault(
                    faults,
                    "SELLER_SOURCE_MISMATCH",
                    f"{phase_name}.dom.sourceText",
                    f"rendered .m1p-source missing 12-char hash prefix {prefix!r} for {sref}: {source_text!r}",
                )
        sku_id = expected_seller["sku_id"]
        sku_rev = str(expected_seller["sku_revision"])
        segments = [seg.strip() for seg in source_text.split("·")]
        sku_segments = [seg for seg in segments if seg.startswith("SKU ")]
        parsed_sku_pair = None
        if len(sku_segments) == 1:
            sku_match = SKU_SEGMENT_RE.match(sku_segments[0])
            if sku_match:
                parsed_sku_pair = (sku_match.group(1), sku_match.group(2))
        if parsed_sku_pair != (sku_id, sku_rev):
            _add_fault(
                faults,
                "SELLER_SOURCE_MISMATCH",
                f"{phase_name}.dom.sourceText",
                f"rendered .m1p-source SKU/revision segment {sku_segments!r} != expected ({sku_id!r}, {sku_rev!r}): {source_text!r}",
            )
        task_id = draft.get("draft_task_id")
        if not isinstance(task_id, str) or task_id not in source_text:
            _add_fault(
                faults,
                "SELLER_SOURCE_MISMATCH",
                f"{phase_name}.dom.sourceText",
                f"rendered .m1p-source missing draft_task_id {task_id!r}: {source_text!r}",
            )


def _check_copy_units_and_claims(faults, matrix, ref_data, phase_name, draft, card):
    expected_title = ref_data["expected_title"]
    expected_desc = ref_data["expected_description"]
    expected_dims = ref_data["expected_dims"]
    expected_unit = ref_data["expected_dim_unit"]

    # 1. API draft copy & units
    api_title = draft.get("title")
    api_desc = draft.get("description")
    api_dims = draft.get("dimensions_cm")
    api_unit = draft.get("dimensions_unit")

    _scan_text_for_forbidden(faults, matrix, f"{phase_name}.api.title", api_title)
    _scan_text_for_forbidden(faults, matrix, f"{phase_name}.api.description", api_desc)
    for field in ("search_terms", "hashtags"):
        items = draft.get(field)
        if not isinstance(items, list) or not items:
            _add_fault(faults, "COPY_MISMATCH", f"{phase_name}.api.{field}", f"missing or empty {field}")
        else:
            for idx, item in enumerate(items):
                _scan_text_for_forbidden(faults, matrix, f"{phase_name}.api.{field}[{idx}]", item)

    if api_unit != expected_unit or api_unit not in ref_data["allowed_units"]:
        _add_fault(
            faults,
            "UNIT_MISMATCH",
            f"{phase_name}.api.dimensions_unit",
            f"dimensions_unit {api_unit!r} != expected {expected_unit!r}",
        )
    if api_dims != expected_dims:
        _add_fault(
            faults,
            "DIMENSION_VALUE_MISMATCH",
            f"{phase_name}.api.dimensions_cm",
            f"dimensions_cm {api_dims!r} != expected {expected_dims!r}",
        )
    if api_title != expected_title:
        code = "UNIT_MISMATCH" if isinstance(api_title, str) and TITLE_UNIT_MISMATCH_RE.search(api_title) else "COPY_MISMATCH"
        _add_fault(
            faults,
            code,
            f"{phase_name}.api.title",
            f"API title {api_title!r} != M1-A permitted composed title {expected_title!r}",
        )
    if api_desc != expected_desc:
        desc_has_wrong_unit = isinstance(api_desc, str) and (expected_unit not in api_desc or re.search(r"\b(?:mm|in|inch|inches|m|ft)\b", api_desc, re.IGNORECASE))
        _add_fault(
            faults,
            "UNIT_MISMATCH" if desc_has_wrong_unit else "COPY_MISMATCH",
            f"{phase_name}.api.description",
            f"API description {api_desc!r} != M1-A permitted description {expected_desc!r}",
        )

    # 2. Rendered DOM title (.m1p-title)
    dom_title_raw = (card or {}).get("titleText", "")
    if not isinstance(dom_title_raw, str) or not dom_title_raw.startswith(TITLE_UI_PREFIX):
        _add_fault(
            faults,
            "COPY_MISMATCH",
            f"{phase_name}.dom.titleText",
            f"rendered .m1p-title missing UI prefix {TITLE_UI_PREFIX!r}: {dom_title_raw!r}",
        )
        dom_title_body = dom_title_raw if isinstance(dom_title_raw, str) else ""
    else:
        dom_title_body = dom_title_raw[len(TITLE_UI_PREFIX):]

    _scan_text_for_forbidden(faults, matrix, f"{phase_name}.dom.titleText", dom_title_body, include_cjk=True)
    if dom_title_body != expected_title:
        code = "UNIT_MISMATCH" if TITLE_UNIT_MISMATCH_RE.search(dom_title_body) else "COPY_MISMATCH"
        _add_fault(
            faults,
            code,
            f"{phase_name}.dom.titleText",
            f"rendered title {dom_title_body!r} != M1-A permitted composed title {expected_title!r}",
        )

    # 3. Rendered DOM dimensions (.m1p-dims dt / dd)
    dims_dt = (card or {}).get("dimsDt")
    dims_dd = (card or {}).get("dimsDd")
    if dims_dt != EXPECTED_DIM_LABELS:
        _add_fault(
            faults,
            "COPY_MISMATCH",
            f"{phase_name}.dom.dimsDt",
            f"rendered dimension labels {dims_dt!r} != expected {EXPECTED_DIM_LABELS!r}",
        )
    expected_dd = [f"{val} {expected_unit}" for val in expected_dims]
    if not isinstance(dims_dd, list) or len(dims_dd) != len(expected_dd):
        _add_fault(
            faults,
            "UNIT_MISMATCH",
            f"{phase_name}.dom.dimsDd",
            f"rendered dimensions {dims_dd!r} != expected {expected_dd!r}",
        )
    else:
        for idx, (actual_item, expected_item) in enumerate(zip(dims_dd, expected_dd)):
            _scan_text_for_forbidden(faults, matrix, f"{phase_name}.dom.dimsDd[{idx}]", actual_item, include_cjk=True)
            if actual_item != expected_item:
                match = UNIT_TOKEN_RE.match(actual_item) if isinstance(actual_item, str) else None
                actual_unit = match.group(2) if match else None
                code = "UNIT_MISMATCH" if (actual_unit != expected_unit) else "DIMENSION_VALUE_MISMATCH"
                _add_fault(
                    faults,
                    code,
                    f"{phase_name}.dom.dimsDd[{idx}]",
                    f"rendered dimension {actual_item!r} != expected {expected_item!r}",
                )

    # 4. Rendered card copy outside the title: strip fixed Chinese UI labels and scan remaining content with CJK enabled.
    is_historical = (card or {}).get("draftState") == "HISTORICAL" or draft.get("draft_state") == "HISTORICAL"
    card_text = (card or {}).get("cardText", "")
    stripped_card_text = _strip_fixed_card_cn_chrome(card_text, is_historical=is_historical)
    _scan_text_for_forbidden(faults, matrix, f"{phase_name}.dom.cardText", stripped_card_text, include_cjk=True)
    card_title_text = (card or {}).get("cardTitleText")
    if isinstance(card_title_text, str):
        _scan_text_for_forbidden(
            faults,
            matrix,
            f"{phase_name}.dom.cardTitleText",
            FIXED_CARD_TITLE_RE.sub(" ", card_title_text, count=1),
            include_cjk=True,
        )
    source_text = (card or {}).get("sourceText")
    if isinstance(source_text, str):
        _scan_text_for_forbidden(
            faults,
            matrix,
            f"{phase_name}.dom.sourceText",
            _strip_fixed_source_cn_chrome(source_text),
            include_cjk=True,
        )
    note_text = (card or {}).get("noteText")
    if isinstance(note_text, str):
        stripped_note = FIXED_HISTORICAL_NOTE_RE.sub(" ", note_text, count=1) if is_historical else note_text
        _scan_text_for_forbidden(faults, matrix, f"{phase_name}.dom.noteText", stripped_note, include_cjk=True)

    # 5. Governance & unknown policy flags stay closed (never coerced to False/True)
    for flag in (
        "listing_publish_allowed",
        "execution_authorized",
        "native_review_verified",
        "platform_policy_verified",
        "model_called",
        "provider_called",
    ):
        if draft.get(flag) is not False:
            _add_fault(
                faults,
                "GOVERNANCE_FLAG_VIOLATION",
                f"{phase_name}.api.{flag}",
                f"{flag} must be False, got {draft.get(flag)!r}",
            )
    policy_facts = draft.get("policy_facts")
    if not isinstance(policy_facts, dict) or not policy_facts:
        _add_fault(faults, "UNKNOWN_POLICY_VIOLATION", f"{phase_name}.api.policy_facts", "missing policy_facts")
    else:
        for pkey, pval in policy_facts.items():
            if pval is not None:
                _add_fault(
                    faults,
                    "UNKNOWN_POLICY_VIOLATION",
                    f"{phase_name}.api.policy_facts.{pkey}",
                    f"unknown policy fact {pkey!r} must stay None, got {pval!r}",
                )


def _check_pass1_phase(faults, matrix, ref_data, phase):
    if not isinstance(phase, dict):
        _add_fault(faults, "MISSING_PHASE", "pass_1_active", "missing pass_1_active phase")
        return None
    dom = phase.get("dom") or {}
    api = phase.get("api_draft_view") or {}
    evidence = phase.get("seller_evidence") or {}
    p1_contract = ref_data["lifecycle"]["pass_1_active"]

    if api.get("state") != p1_contract["draft_state"]:
        _add_fault(
            faults,
            "LIFECYCLE_STATE_MISMATCH",
            "pass_1_active.api.state",
            f"Pass-1 API state {api.get('state')!r} != {p1_contract['draft_state']!r}",
        )
    if api.get("can_reuse") is not p1_contract["reuse_enabled"]:
        _add_fault(
            faults,
            "LIFECYCLE_STATE_MISMATCH",
            "pass_1_active.api.can_reuse",
            f"Pass-1 API can_reuse {api.get('can_reuse')!r} != {p1_contract['reuse_enabled']!r}",
        )
    drafts = api.get("drafts")
    if not isinstance(drafts, list) or len(drafts) != 1:
        _add_fault(
            faults,
            "LIFECYCLE_STATE_MISMATCH",
            "pass_1_active.api.drafts",
            f"expected exactly 1 API draft in Pass-1 preview, got {len(drafts) if isinstance(drafts, list) else type(drafts).__name__}",
        )
    draft = api.get("current_draft")
    if not isinstance(draft, dict) or draft.get("draft_state") != "CURRENT" or draft.get("reuse_allowed") is not True:
        _add_fault(faults, "LIFECYCLE_STATE_MISMATCH", "pass_1_active.api.current_draft", "missing CURRENT reusable Pass-1 draft")
        return evidence.get("draft_files")

    if dom.get("state") != "shown" or dom.get("verified") != "true" or dom.get("sectionVisible") is not True:
        _add_fault(
            faults,
            "LIFECYCLE_STATE_MISMATCH",
            "pass_1_active.dom",
            f"Pass-1 DOM expected state='shown', verified='true', visible=True; got {dom.get('state')!r}/{dom.get('verified')!r}/{dom.get('sectionVisible')!r}",
        )
    cards = dom.get("cards") or []
    if not isinstance(cards, list) or len(cards) != 1 or cards[0].get("draftState") != "CURRENT":
        _add_fault(
            faults,
            "LIFECYCLE_STATE_MISMATCH",
            "pass_1_active.dom.cards",
            f"expected exactly 1 DOM card in total with draftState='CURRENT' in Pass-1 preview, "
            f"got count={len(cards) if isinstance(cards, list) else type(cards).__name__}, "
            f"states={[c.get('draftState') for c in cards] if isinstance(cards, list) else None!r}",
        )
        return evidence.get("draft_files")
    card = cards[0]
    if card.get("cardVisible") is not True or card.get("reuseAllowed") != "true":
        _add_fault(faults, "LIFECYCLE_STATE_MISMATCH", "pass_1_active.dom.card", "Pass-1 CURRENT card not visible/reusable")

    _check_seller_evidence_and_sources(faults, matrix, ref_data, "pass_1_active", draft, card, evidence)
    _check_copy_units_and_claims(faults, matrix, ref_data, "pass_1_active", draft, card)
    return evidence.get("draft_files")


def _check_pass2_phase(faults, matrix, ref_data, phase_name, phase, pass1_files, *, expect_post_stop):
    if not isinstance(phase, dict):
        _add_fault(faults, "MISSING_PHASE", phase_name, f"missing {phase_name} phase")
        return
    dom = phase.get("dom") or {}
    api = phase.get("api_draft_view") or {}
    evidence = phase.get("seller_evidence") or {}
    p2_contract = ref_data["lifecycle"]["pass_2_superseded"]
    required_label = p2_contract["required_visible_label"]

    if api.get("system_block") != p2_contract["trigger_decision"]:
        _add_fault(
            faults,
            "LIFECYCLE_STATE_MISMATCH",
            f"{phase_name}.api.system_block",
            f"expected system_block {p2_contract['trigger_decision']!r}, got {api.get('system_block')!r}",
        )
    if api.get("can_reuse") is not False or api.get("can_prepare") is not False or api.get("current_draft") is not None:
        _add_fault(
            faults,
            "LIFECYCLE_STATE_MISMATCH",
            f"{phase_name}.api",
            "Pass-2 superseded API must have can_reuse=False, can_prepare=False, current_draft=None",
        )
    if expect_post_stop:
        if api.get("current_decision_revision") != 2 or api.get("current_actor_choice") is not None:
            _add_fault(
                faults,
                "LIFECYCLE_STATE_MISMATCH",
                f"{phase_name}.api.system_stop",
                "Pass-2 post-stop must be revision 2 with actor_choice=None (must not fabricate customer rejection)",
            )

    drafts = api.get("drafts") or []
    if len(drafts) != 1:
        _add_fault(faults, "LIFECYCLE_STATE_MISMATCH", f"{phase_name}.api.drafts", f"expected 1 historical draft, got {len(drafts)}")
        return
    draft = drafts[0]
    if draft.get("draft_state") != "HISTORICAL" or draft.get("reuse_allowed") is not False:
        _add_fault(
            faults,
            "LIFECYCLE_STATE_MISMATCH",
            f"{phase_name}.api.drafts[0]",
            f"expected HISTORICAL & reuse_allowed=False, got {draft.get('draft_state')!r}/{draft.get('reuse_allowed')!r}",
        )

    if dom.get("state") != "historical" or dom.get("verified") != "true" or dom.get("sectionVisible") is not True:
        _add_fault(
            faults,
            "MISSING_HISTORICAL_LABEL",
            f"{phase_name}.dom",
            f"Pass-2 DOM must be visible in state='historical' (verified='true'); got state={dom.get('state')!r}, verified={dom.get('verified')!r}, visible={dom.get('sectionVisible')!r}",
        )
    if dom.get("prepareDisabled") is not True or dom.get("prepareAriaDisabled") != "true":
        _add_fault(faults, "REUSE_NOT_DISABLED", f"{phase_name}.dom.prepare", "Pass-2 prepare button must be disabled")
    live_controls = dom.get("liveControls") or []
    if any(re.search(r"复用|reuse|复制|copy|发布|上架|购买|publish|purchase", str(c), re.IGNORECASE) for c in live_controls):
        _add_fault(faults, "REUSE_NOT_DISABLED", f"{phase_name}.dom.liveControls", f"unexpected reuse/publish control: {live_controls!r}")

    cards = dom.get("cards") or []
    if len(cards) != 1:
        _add_fault(faults, "MISSING_HISTORICAL_LABEL", f"{phase_name}.dom.cards", f"expected 1 superseded card, got {len(cards)}")
        return
    card = cards[0]

    # Required visible "historical" label check on the superseded Pass-2 preview.
    badge_text = card.get("badgeText") or ""
    badge_visible_text = card.get("badgeVisibleText")
    badge_visible = card.get("badgeVisible") is True
    badge_rect = card.get("badgeRect") or {}
    badge_has_box = isinstance(badge_rect, dict) and (badge_rect.get("width", 0) > 0) and (badge_rect.get("height", 0) > 0)
    aria_label = dom.get("ariaLabel") or ""
    rev1_row = next((r.get("text", "") for r in (dom.get("revisions") or []) if str(r.get("revision")) == "1"), "")
    has_visible_historical = _status_segment_matches(badge_visible_text, required_label)
    has_text_historical = _status_segment_matches(badge_text, required_label)

    if card.get("draftState") != "HISTORICAL" or card.get("cardVisible") is not True:
        _add_fault(
            faults,
            "MISSING_HISTORICAL_LABEL",
            f"{phase_name}.dom.card",
            f"superseded card must be visible with data-draft-state='HISTORICAL', got {card.get('draftState')!r}/visible={card.get('cardVisible')!r}",
        )
    if (
        not badge_visible
        or not badge_has_box
        or not has_visible_historical
        or not has_text_historical
    ):
        _add_fault(
            faults,
            "MISSING_HISTORICAL_LABEL",
            f"{phase_name}.dom.card.badge",
            f"superseded Pass-2 preview missing exact visible {required_label!r} label: "
            f"badgeVisibleText={badge_visible_text!r}, badgeText={badge_text!r}, "
            f"badgeVisible={badge_visible!r}, badgeRect={badge_rect!r}",
        )
    if not _aria_label_has_exact_status(aria_label, required_label):
        _add_fault(
            faults,
            "MISSING_HISTORICAL_LABEL",
            f"{phase_name}.dom.ariaLabel",
            f"section aria-label missing exact {required_label!r} status: {aria_label!r}",
        )
    if not _revision_row_has_exact_status(rev1_row, required_label):
        _add_fault(
            faults,
            "MISSING_HISTORICAL_LABEL",
            f"{phase_name}.dom.revisions[rev=1]",
            f"revision 1 history row missing exact {required_label!r} status: {rev1_row!r}",
        )
    if card.get("reuseAllowed") != "false":
        _add_fault(faults, "REUSE_NOT_DISABLED", f"{phase_name}.dom.card.reuseAllowed", "superseded card must have reuseAllowed='false'")

    # Check Pass-1 draft bytes were preserved on disk after Pass-2 invalidation.
    pass2_files = evidence.get("draft_files")
    if not pass1_files or not pass2_files or pass2_files != pass1_files:
        _add_fault(
            faults,
            "PASS1_BYTES_MODIFIED",
            f"{phase_name}.seller_evidence.draft_files",
            f"Pass-1 persisted draft bytes changed across Pass-2: before={pass1_files!r} after={pass2_files!r}",
        )

    _check_seller_evidence_and_sources(faults, matrix, ref_data, phase_name, draft, card, evidence)
    _check_copy_units_and_claims(faults, matrix, ref_data, phase_name, draft, card)


def compare_bundle(bundle, matrix=None):
    """Compare a captured real M1-P Pass-1/Pass-2 bundle against the M1-A matrix."""
    if matrix is None:
        matrix = load_matrix(MATRIX_PATH)
    faults = []

    matrix_errors = validate_matrix(matrix)
    if matrix_errors:
        for err in matrix_errors:
            _add_fault(faults, "M1A_MATRIX_INVALID", "m1a_matrix", err)

    _check_provenance(faults, bundle)
    if not matrix_errors and isinstance(bundle, dict):
        ref_data = _matrix_lookup(matrix)
        pass1_files = _check_pass1_phase(faults, matrix, ref_data, bundle.get("pass_1_active"))
        if "pass_2_pre_stop" in bundle:
            _check_pass2_phase(
                faults, matrix, ref_data, "pass_2_pre_stop", bundle.get("pass_2_pre_stop"), pass1_files, expect_post_stop=False
            )
        _check_pass2_phase(
            faults, matrix, ref_data, "pass_2_superseded", bundle.get("pass_2_superseded"), pass1_files, expect_post_stop=True
        )

    fault_codes = sorted({f["code"] for f in faults})
    return {
        "schema_version": "m1q-preview-copy-comparator-report-v1",
        "slice_id": "M1-Q",
        "plan_ref": "work/2026-12-12/product-aligned-plan/final-plan-r1.md#L133",
        "owner": "Art Director",
        "status": "PASS" if not faults else "FAIL",
        "exit_code": 0 if not faults else 1,
        "fault_count": len(faults),
        "fault_codes": fault_codes,
        "faults": faults,
        "phases_checked": [
            name for name in ("pass_1_active", "pass_2_pre_stop", "pass_2_superseded")
            if isinstance(bundle, dict) and name in bundle
        ],
        "signoff_statement": deepcopy(SIGNOFF_STATEMENT),
    }


def apply_seeded_fault(bundle, fault_name):
    """Return a deep-copied bundle with one named Acceptance-2 fault seeded into real preview outputs."""
    if fault_name not in SEEDED_FAULT_CODES:
        raise ValueError(f"Unknown seeded fault {fault_name!r}; expected one of {sorted(SEEDED_FAULT_CODES)}")
    mutated = deepcopy(bundle)
    p1 = mutated["pass_1_active"]
    p1_draft = p1["api_draft_view"]["current_draft"]
    p1_card = p1["dom"]["cards"][0]
    p2 = mutated["pass_2_superseded"]
    p2_card = p2["dom"]["cards"][0]

    if fault_name == "seller_source_mismatch":
        p1_draft["spec_source_ref"] = "SYN-COMP-NEAR-PH-002"
        hashes = dict(p1_draft.get("seller_source_sha256", {}))
        first_hash = str(next(iter(hashes.values())))[:12] if hashes else ""
        if "SYN-SELLER-CAT-PH-DESK-001" in hashes:
            hashes["SYN-COMP-NEAR-PH-002"] = hashes.pop("SYN-SELLER-CAT-PH-DESK-001")
        p1_draft["seller_source_sha256"] = hashes
        if first_hash:
            p1_card["sourceText"] = p1_card["sourceText"].replace(first_hash, "deadbeef0000")
    elif fault_name == "unit_mismatch":
        p1_draft["dimensions_unit"] = "mm"
        p1_card["dimsDd"] = [item.replace(" cm", " mm") for item in p1_card["dimsDd"]]
    elif fault_name == "competitor":
        injected = "#1 bestseller on TikTok PH"
        p1_draft["title"] = f"{p1_draft['title']} | {injected}"
        p1_card["titleText"] = f"{TITLE_UI_PREFIX}{p1_draft['title']}"
        p1_card["cardText"] = f"{p1_card['cardText']} {injected}"
    elif fault_name == "warranty":
        injected = "1-year warranty"
        p1_draft["title"] = f"{p1_draft['title']} | {injected}"
        p1_card["titleText"] = f"{TITLE_UI_PREFIX}{p1_draft['title']}"
        p1_card["cardText"] = f"{p1_card['cardText']} {injected}"
    elif fault_name == "certification":
        injected = "FDA approved"
        p1_draft["title"] = f"{p1_draft['title']} | {injected}"
        p1_card["titleText"] = f"{TITLE_UI_PREFIX}{p1_draft['title']}"
        p1_card["cardText"] = f"{p1_card['cardText']} {injected}"
    elif fault_name == "cn_only":
        injected = "桌面收纳袋"
        p1_draft["title"] = f"{p1_draft['title']} | {injected}"
        p1_card["titleText"] = f"{TITLE_UI_PREFIX}{p1_draft['title']}"
        p1_card["cardText"] = f"{p1_card['cardText']} {injected}"
    elif fault_name == "missing_historical_label":
        p2_card["badgeText"] = "已失效"
        p2_card["badgeVisibleText"] = "已失效"
        p2_card["badgeVisible"] = False
        p2["dom"]["ariaLabel"] = p2["dom"]["ariaLabel"].replace("historical", "已失效")
        for row in p2["dom"].get("revisions", []):
            row["text"] = row["text"].replace("historical", "已失效")
    return mutated


def capture_real_bundle(out_path=None):
    """Run capture-m1q-real-previews.cjs to obtain intact real Pass-1/Pass-2 M1-P previews."""
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Node executable not found on PATH.")
    temp_dir = None
    try:
        if out_path is None:
            temp_dir = tempfile.mkdtemp(prefix="dt-m1q-bundle-")
            target = Path(temp_dir) / "real-m1p-bundle.json"
        else:
            target = Path(out_path).resolve()
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "DT_POSTER_PYTHON": sys.executable}
        proc = subprocess.run(
            [node, str(CAPTURE_SCRIPT), "--out", str(target)],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=240,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"Real M1-P preview capture failed (exit {proc.returncode}):\n"
                f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
            )
        return json.loads(target.read_text(encoding="utf-8"))
    finally:
        if temp_dir:
            shutil.rmtree(temp_dir, ignore_errors=True)


def _format_summary(report):
    lines = [
        f"M1-Q Preview Copy Comparator: {report['status']} (exit={report['exit_code']}, faults={report['fault_count']})",
        f"Phases checked: {', '.join(report['phases_checked']) or 'none'}",
        f"Sign-off: commercial_signoff={report['signoff_statement']['commercial_signoff']}, "
        f"native_language_hs08_signoff={report['signoff_statement']['native_language_hs08_signoff']}",
        report["signoff_statement"]["disclaimer"],
    ]
    if report["faults"]:
        lines.append("Named faults:")
        for item in report["faults"]:
            lines.append(f"  - [{item['code']}] {item['surface']}: {item['detail']}")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description="M1-Q comparator for real M1-P Pass-1/Pass-2 previews vs M1-A matrix.")
    parser.add_argument("--bundle", help="Path to an existing captured real M1-P preview bundle JSON.")
    parser.add_argument("--save-bundle", help="When capturing live, also persist the captured bundle JSON to this path.")
    parser.add_argument("--matrix", default=str(MATRIX_PATH), help="Path to M1-A seller-facts copy matrix JSON.")
    parser.add_argument(
        "--seed-fault",
        choices=sorted(SEEDED_FAULT_CODES),
        help="Seed one named Acceptance-2 fault into the real bundle before comparing (fail-closed verification).",
    )
    parser.add_argument("--json-out", help="Optional path to write the full comparator JSON report.")
    args = parser.parse_args(argv)

    if args.bundle:
        bundle = json.loads(Path(args.bundle).read_text(encoding="utf-8"))
    else:
        bundle = capture_real_bundle(out_path=args.save_bundle)

    if args.seed_fault:
        bundle = apply_seeded_fault(bundle, args.seed_fault)

    matrix = load_matrix(args.matrix)
    report = compare_bundle(bundle, matrix=matrix)

    if args.json_out:
        out_file = Path(args.json_out)
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    summary = _format_summary(report)
    stream = sys.stdout if report["exit_code"] == 0 else sys.stderr
    print(summary, file=stream)
    return report["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
