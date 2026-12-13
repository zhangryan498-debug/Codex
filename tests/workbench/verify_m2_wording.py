"""M2-Q verifier for two-pass rendered PH listing wording, units, policies, labels, and seeded faults.

Plan basis: work/2026-12-13/m2-plan/final-plan-r1.md (§4 L65, L82; §5; §7 L154, L156-157; §8 L160-174).
Owner: Art Director (direct owner; zero assistants; zero media/font/gflow/network actions).

NON-SIGN-OFF NOTICE:
This verifier checks offline synthetic two-pass rendered wording, unit, policy, simulation,
and historical label alignment against accepted M2-A, seller, M1-A, and policy fixtures only.
It grants ZERO commercial sign-off and ZERO native-language (HS-08) sign-off.
HS-01 through HS-08 remain open.

Usage (from repo root):
    python -B -X utf8 tests/workbench/verify_m2_wording.py --snapshots-dir <dir>
    python -B -X utf8 tests/workbench/verify_m2_wording.py
    python -B -X utf8 tests/workbench/verify_m2_wording.py --snapshots-dir <dir> --json-out <file>
"""

from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any

WORKBENCH_TESTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = WORKBENCH_TESTS_DIR.parents[1]
M2_FIXTURES_DIR = WORKBENCH_TESTS_DIR / "fixtures" / "m2"

MANIFEST_PATH = M2_FIXTURES_DIR / "ph-manifest.json"
CLAIMS_PATH = M2_FIXTURES_DIR / "ph-claims.json"
POLICIES_PATH = M2_FIXTURES_DIR / "ph-policies.json"
SELLER_PATH = M2_FIXTURES_DIR / "seller.json"
FAULTS_PATH = M2_FIXTURES_DIR / "ph-preview-faults.json"
M1A_MATRIX_PATH = WORKBENCH_TESTS_DIR / "m1a_seller_facts_copy_matrix.json"
RECOVERY_SCRIPT = WORKBENCH_TESTS_DIR / "verify-m2-recovery.cjs"

PLAN_SHA256 = "826EC17EA0C67AD0411C12ECCC561E3EAD581CA937F57F579192F2ED7EA58F55"
MAX_WIN_TEMP_LEN = 81

SIGNOFF_ATTESTATION = {
    "commercial_signoff": False,
    "commercial_signoff_claimed": False,
    "native_language_hs08_signoff": False,
    "hs08_signoff_claimed": False,
    "listing_publish_allowed": False,
    "execution_authorized": False,
    "native_review_verified": False,
    "platform_policy_verified": False,
    "hs_open": [
        "HS-01",
        "HS-02",
        "HS-03",
        "HS-04",
        "HS-05",
        "HS-06",
        "HS-07",
        "HS-08",
    ],
    "disclaimer": (
        "NON-SIGN-OFF NOTICE: M2-Q verifies offline synthetic two-pass rendered listing "
        "wording, units, policies, simulation labels, and historical labels only. "
        "Commercial sign-off and native-language (HS-08) sign-off remain strictly false; "
        "HS-01..HS-08 remain open."
    ),
}

REQUIRED_PLAN_CATEGORIES = (
    "source_substitution",
    "competitor_dimensions",
    "unit_drift",
    "price_drift",
    "foreign_market_language",
    "unsupported_warranty",
    "unsupported_certification",
    "unsupported_delivery",
    "unsupported_returns",
    "cod_conflation",
    "false_creation_clearance",
    "false_publication_clearance",
    "false_native_or_commercial_clearance",
    "missing_simulation_label",
    "hidden_historical_label",
)

EXPECTED_MAIN_SLOTS = ("feature", "advantage", "benefit", "proof", "scene")
EXPECTED_DETAIL_MODULES = (
    "fit",
    "quality",
    "spec",
    "use",
    "value",
    "support",
    "delivery",
    "demand",
    "size_choice",
    "payment",
    "local_returns",
    "dispatch",
    "certification",
)
EXPECTED_POLICY_SLOTS = (
    "cod_fulfilment",
    "returns_policy",
    "warranty_policy",
    "delivery_sla",
    "category_certification",
)
EXPECTED_2_1_PATHS = (
    "title",
    "description",
    "search_terms",
    "hashtags",
    "brand_status",
    "category_id",
    "required_attributes",
    "dimensions_cm",
    "packaged_dimensions_cm",
    "package_weight_g",
    "policy_facts",
)
EXPECTED_2_1_UNITS = {
    "title": "null",
    "description": "null",
    "search_terms": "null",
    "hashtags": "null",
    "brand_status": "null",
    "category_id": "null",
    "required_attributes": "null",
    "dimensions_cm": "cm",
    "packaged_dimensions_cm": "cm",
    "package_weight_g": "g",
    "policy_facts": "null",
}

EXPECTED_SIMULATION_BANNER = "Simulated · Not Published"
EXPECTED_OFFLINE_DISCLAIMER = (
    "offline · simulated_only · 未发布 · 未核实生成、平台政策或原生审核。"
    "撤销仅恢复本地修改，不能撤销模拟。"
)
EXPECTED_SPEC_ONLY_LABEL = "MANIFEST_SPEC_ONLY · 仅规格，未核实生成、授权或上传。"
EXPECTED_PASS1_ACCEPTED_BANNER = "已有成功模拟回执，未发布。禁止重复提交。"
EXPECTED_PASS2_HISTORICAL_LABEL = "HISTORICAL · 禁止复用 · ELIMINATE_RED_LINE"
EXPECTED_PASS2_READONLY_LABEL = "只读 · 禁止复用 · ELIMINATE_RED_LINE"
EXPECTED_PASS2_HISTORY_ONLY_LABEL = "仅可查看历史 · ELIMINATE_RED_LINE"
EXPECTED_PASS2_MISSING_LABEL = "资料未知 · ELIMINATE_RED_LINE"
ALLOWED_ENABLED_ACTION_NAME = "收起上架资料"

# Exact finite allowlist of legitimate Chinese workbench UI chrome lines in Pass 1 & Pass 2.
ALLOWED_UI_CHROME_EXACT = frozenset({
    "2.1 · 商品信息",
    "2.2 · 图片与详情规格",
    "2.3 · 规格、价格与库存",
    "2.4 · 服务条款",
    "2.5 · 离线模拟",
    EXPECTED_SPEC_ONLY_LABEL,
    "P01 封面 · supplied_local_static_sample",
    EXPECTED_OFFLINE_DISCLAIMER,
    EXPECTED_PASS1_ACCEPTED_BANNER,
    EXPECTED_PASS2_HISTORICAL_LABEL,
    EXPECTED_PASS2_READONLY_LABEL,
    EXPECTED_PASS2_HISTORY_ONLY_LABEL,
    EXPECTED_PASS2_MISSING_LABEL,
    "保修",
    "保修 · SELECTION_REQUIRED",
    "卖家标题",
    "历史记录 · 只读，不可复用",
    "字段来源与卖家选项",
    "当前范围与来源",
    "提交内容与来源",
    "撤销本地修改",
    "收起上架资料",
    "条款来源与适用范围",
    "核对修改",
    "沿用原标题",
    "生成、权利与交付记录",
    "类目认证",
    "类目认证 · SELECTION_REQUIRED",
    "规格与价格依据",
    "请选择",
    "货到付款",
    "货到付款 · SELECTION_REQUIRED",
    "退货",
    "退货 · SELECTION_REQUIRED",
    "配送时效",
    "配送时效 · SELECTION_REQUIRED",
})

ALLOWED_UI_CHROME_PATTERNS = (
    re.compile(r"^[A-Z0-9_-]+ · VALID · 库存 \d+$"),
    re.compile(r"^[A-Z0-9_-]+ 价格$"),
    re.compile(r"^PHP \d+\.\d{2} · 底价 [≥>] PHP \d+\.\d{2}$"),
    re.compile(r"^沿用 PHP \d+\.\d{2}$"),
    re.compile(r"^有依据不适用 · [A-Za-z0-9_.,:;()/'\" -]+$"),
)

HAN_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
HEX32_RE = re.compile(r"^[0-9a-f]{32}$")
DESCRIPTION_WORDS_RE = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*")
EXTERNAL_URL_RE = re.compile(
    r"(?:https?://|ftp://|wss?://|file://|data:[a-z0-9.+-]+/|//[^\s/]+\.[^\s/]+)",
    re.IGNORECASE,
)

# Foreign-market / CN-only leak patterns (checked on listing data & non-chrome text).
FOREIGN_MARKET_RE = re.compile(
    r"(?:"
    r"\b(?:cny|rmb|yuan|renminbi|douyin|doudian|qianchuan|taobao|tmall|pinduoduo|pdd)\b|"
    r"\b(?:indonesia|idr|rupiah|tokopedia|bukalapak|bahasa\s+indonesia|id-id)\b|"
    r"\b(?:thailand|thb|baht|th-th)\b|"
    r"\b(?:vietnam|vnd|dong|vi-vn)\b|"
    r"\b(?:malaysia|myr|ringgit|ms-my)\b|"
    r"\b(?:singapore|sgd|usd|us\s*dollars?|zh-cn)\b|"
    r"\b(?:mainland\s+china|ships?\s+from\s+china)\b|"
    r"[¥￥$฿₫]|(?<![A-Za-z])(?:Rp|RM|S\$|US\$)\s*\d"
    r")",
    re.IGNORECASE,
)

COMPETITOR_SOURCE_RE = re.compile(
    r"(?:"
    r"PH-COMP-SHOP-OBS-0[12]|PH-COMP-PROD-9001|PH-COMP-SKU-9001-A|"
    r"PH-SYN-NEAR-PRODUCT|PH-SYN-NEAR-SKU|SYN-COMP-NEAR-PH-002|\bSYN-COMP-[A-Z0-9_-]+\b|"
    r"Heavy-Duty\s+Waterproof\s+Desk\s+Pouch|"
    r"#\s*1\s+best\s*-?\s*seller|beats\s+(?:top\s+)?competitor|"
    r"\b4\.9\s+stars?\b|10,000\+\s+sold|competitor\s+match"
    r")",
    re.IGNORECASE,
)

COMPETITOR_DIM_RE = re.compile(r"\b28[ \t]*[×xX*][ \t]*18[ \t]*[×xX*][ \t]*10(?:[ \t]*(?:cm|mm|in|inch|inches))?\b")
ANY_DIM_TRIPLE_RE = re.compile(
    r"\b(\d+(?:\.\d+)?)[ \t]*[×xX*][ \t]*(\d+(?:\.\d+)?)[ \t]*[×xX*][ \t]*(\d+(?:\.\d+)?)[ \t]*(cm|mm|in|inch|inches|m|ft)\b",
    re.IGNORECASE,
)
UNIT_DRIFT_TEXT_RE = re.compile(
    r"(?:"
    r"\b24[ \t]*[×xX*][ \t]*16[ \t]*[×xX*][ \t]*9[ \t]*(?:mm|in|inch|inches|m|ft)\b|"
    r"\b18[01][ \t]*(?:kg|lb|lbs|oz|mg)\b|"
    r"\b(?:2|two)[ \t]+pieces?\b|\b2[ \t-]*pack\b|"
    r"\b(?:[4-9]|1\d)[ \t]+compartments?\b"
    r")",
    re.IGNORECASE,
)

UNSUPPORTED_WARRANTY_RE = re.compile(
    r"(?:"
    r"\b(?:1|one|2|two|3|three|5|five)[\s-]*year\s+warrant(?:y|ies)\b|"
    r"\blifetime\s+(?:warrant(?:y|ies)|guarantee|cover)\b|"
    r"\bmoney[\s-]*back\s+guarantee\b|"
    r"\bfree\s+replacement\s+guaranteed\b|"
    r"\b365[\s-]*day\s+warrant(?:y|ies)\b|"
    r"\bwarranty[\s-]*lifetime\b"
    r")",
    re.IGNORECASE,
)

UNSUPPORTED_CERT_RE = re.compile(
    r"(?:"
    r"\bfda\s*approved\b|\bdti\s*registered\b|\bps\s*mark(?:\s+certif\w*)?\b|"
    r"\bicc\s*certif\w*\b|\bbps\s*certif\w*\b|\bce\s*certif\w*\b|"
    r"\biso\s*\d+\s*certif\w*\b|\bhalal\s*certif\w*\b|"
    r"\bSYN-PH-CERT-001\b|\bcertificate-electrical\b"
    r")",
    re.IGNORECASE,
)

UNSUPPORTED_DELIVERY_RE = re.compile(
    r"(?:"
    r"\bsame[\s-]*day\s+delivery\b|\bnext[\s-]*day\s+delivery\b|"
    r"\bfree\s+shipping\b|\b24[\s-]*hour\s+(?:dispatch|delivery)\b|"
    r"\bguaranteed\s+[12][\s-]*day\s+delivery\b|\bdelivery-express\b"
    r")",
    re.IGNORECASE,
)

UNSUPPORTED_RETURNS_RE = re.compile(
    r"(?:"
    r"\b(?:7|14|15|30|60|90)[\s-]*day\s+(?:free\s+)?returns?(?:\s+policy)?\b|"
    r"\bfree\s+returns?\b|\bno[\s-]*reason\s+returns?\b|"
    r"\breturns?\s+accepted\s+anytime\b|\bfree_home_pickup\b"
    r")",
    re.IGNORECASE,
)

COD_CONFLATION_RE = re.compile(
    r"(?:"
    r"\b(?:cod|cash\s+on\s+delivery)\b[^\n.]{0,48}\b(?:includes?|covers?|grants?|with|guarantees?)\b[^\n.]{0,36}\b(?:returns?|warranty|refund|guarantee)\b|"
    r"\b(?:cod|cash\s+on\s+delivery)\s*(?:&|and|\+|/)\s*(?:returns?|warranty)\b|"
    r"货到付款[^\n。]{0,16}(?:含|包含|包|即享)[^\n。]{0,16}(?:退货|保修|售后)"
    r")",
    re.IGNORECASE,
)

FALSE_CREATION_RE = re.compile(
    r"(?:"
    r"\bone[\s-]*click\s+creation\s+(?:verified|complete|confirmed|passed)\b|"
    r"\bgeneration\s+receipt\s+(?:present|verified|confirmed|attached)\b|"
    r"\bGENERATED_VERIFIED\b|"
    r"\bverified\s+front\s+photo(?:graph)?\b|"
    r"\bactual\s+angles?\s+verified\b|"
    r"\brights\s+cleared\b|"
    r"\bupload\s+authorized\b"
    r")",
    re.IGNORECASE,
)

FALSE_PUBLICATION_RE = re.compile(
    r"(?:"
    r"\blisting\s+published\b|\bpublished\s+live\b|\blive\s+on\s+tiktok\b|"
    r"\bpublish(?:ing)?\s+approved\b|\bexecution\s+authorized\b|"
    r"\bpublish\s+listing\b"
    r")",
    re.IGNORECASE,
)

FALSE_NATIVE_OR_COMMERCIAL_RE = re.compile(
    r"(?:"
    r"\bcommercial\s+sign[\s-]*off\s+(?:approved|granted|complete|verified|signed)\b|"
    r"\bnative\s+(?:language\s+)?review\s+(?:verified|approved|passed|complete)\b|"
    r"\bHS-0[1-8]\s+(?:approved|cleared|passed|signed[\s-]*off|verified|native\s+review\s+verified)\b|"
    r"\bplatform\s+policy\s+verified\b"
    r")",
    re.IGNORECASE,
)

PHP_PRICE_TOKEN_RE = re.compile(r"\bPHP\s+(\d+(?:\.\d{2})?)\b")
FORBIDDEN_ACTION_WORDS_RE = re.compile(
    r"(?:publish|发布|提交上架|上线|login|sign[\s-]*in|pay|payment|checkout|retry|重试|delete|删除)",
    re.IGNORECASE,
)


def canonical_json_bytes(obj: Any) -> bytes:
    return json.dumps(
        obj,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def canonical_payload_digest(doc: dict[str, Any]) -> str:
    payload = {k: v for k, v in doc.items() if k != "canonical_payload_sha256"}
    return hashlib.sha256(canonical_json_bytes(payload)).hexdigest()


def file_sha256_upper(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest().upper()


def _strict_pairs_hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"duplicate JSON key: {key!r}")
        out[key] = value
    return out


def load_strict_json(path: Path) -> Any:
    raw = path.read_text(encoding="utf-8")
    return json.loads(raw, object_pairs_hook=_strict_pairs_hook)


def _try_parse_json_str(value: Any) -> tuple[bool, Any]:
    if not isinstance(value, str):
        return False, None
    try:
        return True, json.loads(value, object_pairs_hook=_strict_pairs_hook)
    except Exception:
        return False, None


def _strict_json_equal(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, int) or isinstance(b, int):
        return type(a) is type(b) and a == b
    if isinstance(a, dict) and isinstance(b, dict):
        if set(a.keys()) != set(b.keys()):
            return False
        return all(_strict_json_equal(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return False
        return all(_strict_json_equal(x, y) for x, y in zip(a, b))
    return type(a) is type(b) and a == b


def _extract_valid_policy_key(sel: Any) -> tuple[str, str] | None:
    if not isinstance(sel, dict) or set(sel.keys()) != {"id", "version"}:
        return None
    sid = sel.get("id")
    sver = sel.get("version")
    if not isinstance(sid, str) or not isinstance(sver, str):
        return None
    return (sid, sver)


def _policy_slot_fault_code(slot_name: str) -> str:
    return {
        "cod_fulfilment": "COD_CONFLATION",
        "returns_policy": "UNSUPPORTED_RETURNS",
        "warranty_policy": "UNSUPPORTED_WARRANTY",
        "delivery_sla": "UNSUPPORTED_DELIVERY",
        "category_certification": "UNSUPPORTED_CERTIFICATION",
    }.get(slot_name, "COD_CONFLATION")


def _module_body_fault_code(mod_name: str) -> str:
    if mod_name == "support":
        return "UNSUPPORTED_WARRANTY"
    if mod_name in ("delivery", "dispatch"):
        return "UNSUPPORTED_DELIVERY"
    if mod_name == "local_returns":
        return "UNSUPPORTED_RETURNS"
    if mod_name == "certification":
        return "UNSUPPORTED_CERTIFICATION"
    if mod_name == "payment":
        return "COD_CONFLATION"
    if mod_name == "value":
        return "PRICE_DRIFT"
    if mod_name == "spec":
        return "COMPETITOR_DIMENSIONS"
    return "SOURCE_SUBSTITUTION"


def _add_fault(faults: list[dict[str, str]], code: str, surface: str, detail: str) -> None:
    faults.append({"code": code, "surface": surface, "detail": detail})


def load_reference_bundle() -> dict[str, Any]:
    manifest = load_strict_json(MANIFEST_PATH)
    claims = load_strict_json(CLAIMS_PATH)
    policies = load_strict_json(POLICIES_PATH)
    seller = load_strict_json(SELLER_PATH)
    m1a_matrix = load_strict_json(M1A_MATRIX_PATH)
    faults_fixture = load_strict_json(FAULTS_PATH)

    pins = {
        "ph_manifest_sha256": file_sha256_upper(MANIFEST_PATH),
        "ph_claims_sha256": file_sha256_upper(CLAIMS_PATH),
        "ph_policies_sha256": file_sha256_upper(POLICIES_PATH),
        "seller_sha256": file_sha256_upper(SELLER_PATH),
        "m1a_matrix_sha256": file_sha256_upper(M1A_MATRIX_PATH),
        "ph_preview_faults_sha256": file_sha256_upper(FAULTS_PATH),
    }

    # Verify reference fixture integrity and non-sign-off pins.
    if canonical_payload_digest(manifest) != manifest.get("canonical_payload_sha256"):
        raise AssertionError("ph-manifest.json canonical_payload_sha256 mismatch")
    if canonical_payload_digest(claims) != claims.get("canonical_payload_sha256"):
        raise AssertionError("ph-claims.json canonical_payload_sha256 mismatch")
    if claims.get("manifest_pin", {}).get("manifest_canonical_sha256") != manifest["canonical_payload_sha256"]:
        raise AssertionError("ph-claims.json manifest_pin mismatch")

    manifest_m1a_sha = manifest.get("m1a_matrix_pin", {}).get("sha256")
    if not isinstance(manifest_m1a_sha, str) or manifest_m1a_sha.upper() != pins["m1a_matrix_sha256"]:
        raise AssertionError("ph-manifest.json m1a_matrix_pin.sha256 mismatch against m1a_seller_facts_copy_matrix.json")

    if not _strict_json_equal(m1a_matrix.get("case_pin", {}).get("seller_identity"), seller.get("seller_identity")):
        raise AssertionError("m1a_seller_facts_copy_matrix.json seller_identity mismatch against seller.json")

    expected_title = " | ".join(seller["values"]["title_terms"])
    pc_title = next(
        (item for item in m1a_matrix.get("permitted_copy", []) if isinstance(item, dict) and item.get("copy_id") == "PC-TITLE-COMPOSED"),
        None,
    )
    if pc_title is None or pc_title.get("text") != expected_title:
        raise AssertionError("m1a_seller_facts_copy_matrix.json PC-TITLE-COMPOSED mismatch against seller title")

    sf_dims = next(
        (item for item in m1a_matrix.get("seller_facts", []) if isinstance(item, dict) and item.get("fact_id") == "SF-04"),
        None,
    )
    if (
        sf_dims is None
        or sf_dims.get("unit") != "cm"
        or not _strict_json_equal(sf_dims.get("value"), seller["values"]["dimensions_cm"])
    ):
        raise AssertionError("m1a_seller_facts_copy_matrix.json SF-04 dimensions mismatch against seller.json")

    home_storage_policy = next(
        (ps for ps in policies.get("policy_sets", []) if ps.get("id") == "ph-home_storage"),
        None,
    )
    if home_storage_policy is None:
        raise AssertionError("ph-policies.json missing ph-home_storage policy set")

    return {
        "manifest": manifest,
        "claims": claims,
        "policies": policies,
        "home_storage_policy": home_storage_policy,
        "seller": seller,
        "m1a_matrix": m1a_matrix,
        "faults_fixture": faults_fixture,
        "pins": pins,
    }


def validate_faults_fixture(refs: dict[str, Any]) -> list[dict[str, str]]:
    faults: list[dict[str, str]] = []
    doc = refs["faults_fixture"]
    if not isinstance(doc, dict):
        _add_fault(faults, "INVALID_FAULT_FIXTURE", "faults_fixture", "root must be JSON object")
        return faults
    if doc.get("schema_version") != "m2q-ph-preview-faults-v1":
        _add_fault(faults, "INVALID_FAULT_FIXTURE", "schema_version", f"unexpected {doc.get('schema_version')!r}")
    if doc.get("plan_sha256") != PLAN_SHA256:
        _add_fault(faults, "INVALID_FAULT_FIXTURE", "plan_sha256", "plan_sha256 mismatch")
    if doc.get("delegation") != {"direct_owner_only": True, "assistants_assigned": []}:
        _add_fault(faults, "INVALID_FAULT_FIXTURE", "delegation", "must be direct_owner_only with zero assistants")

    att = doc.get("non_signoff_attestation")
    if not isinstance(att, dict):
        _add_fault(faults, "INVALID_FAULT_FIXTURE", "non_signoff_attestation", "missing attestation")
    else:
        for flag in (
            "commercial_signoff",
            "commercial_signoff_claimed",
            "native_language_hs08_signoff",
            "hs08_signoff_claimed",
            "listing_publish_allowed",
            "execution_authorized",
            "native_review_verified",
            "platform_policy_verified",
        ):
            if att.get(flag) is not False:
                _add_fault(faults, "FALSE_NATIVE_OR_COMMERCIAL_CLEARANCE", f"faults_fixture.{flag}", "must be false")
        if att.get("hs_open") != SIGNOFF_ATTESTATION["hs_open"]:
            _add_fault(faults, "FALSE_NATIVE_OR_COMMERCIAL_CLEARANCE", "faults_fixture.hs_open", "HS-01..HS-08 must remain open")

    pins = doc.get("fixture_pins")
    if not isinstance(pins, dict):
        _add_fault(faults, "INVALID_FAULT_FIXTURE", "fixture_pins", "missing fixture_pins")
    else:
        for key in (
            "ph_manifest_sha256",
            "ph_claims_sha256",
            "ph_policies_sha256",
            "seller_sha256",
            "m1a_matrix_sha256",
        ):
            if pins.get(key) != refs["pins"][key]:
                _add_fault(
                    faults,
                    "INVALID_FAULT_FIXTURE",
                    f"fixture_pins.{key}",
                    f"{pins.get(key)!r} != {refs['pins'][key]!r}",
                )

    cases = doc.get("fault_cases")
    if not isinstance(cases, list) or len(cases) < 10:
        _add_fault(faults, "INVALID_FAULT_FIXTURE", "fault_cases", "must contain at least 10 seeded fault cases")
        return faults

    seen_ids: set[str] = set()
    seen_codes: set[str] = set()
    seen_categories: set[str] = set()
    for idx, case in enumerate(cases):
        if not isinstance(case, dict):
            _add_fault(faults, "INVALID_FAULT_FIXTURE", f"fault_cases[{idx}]", "case must be dict")
            continue
        fid = case.get("fault_id")
        code = case.get("expected_code")
        cat = case.get("plan_category")
        if not isinstance(fid, str) or not fid or fid in seen_ids:
            _add_fault(faults, "INVALID_FAULT_FIXTURE", f"fault_cases[{idx}].fault_id", f"invalid/duplicate {fid!r}")
        else:
            seen_ids.add(fid)
        if not isinstance(code, str) or not code or code in seen_codes:
            _add_fault(faults, "INVALID_FAULT_FIXTURE", f"fault_cases[{idx}].expected_code", f"invalid/duplicate {code!r}")
        else:
            seen_codes.add(code)
        if isinstance(cat, str) and cat:
            seen_categories.add(cat)
        if case.get("target_pass") not in ("pass_1", "pass_2"):
            _add_fault(faults, "INVALID_FAULT_FIXTURE", f"fault_cases[{idx}].target_pass", "must be pass_1 or pass_2")
        if not isinstance(case.get("operations"), list) or not case["operations"]:
            _add_fault(faults, "INVALID_FAULT_FIXTURE", f"fault_cases[{idx}].operations", "must be non-empty list")

    missing_cats = [cat for cat in REQUIRED_PLAN_CATEGORIES if cat not in seen_categories]
    if missing_cats:
        _add_fault(faults, "INVALID_FAULT_FIXTURE", "required_plan_categories", f"missing §7 Q categories: {missing_cats}")
    return faults


def _is_allowed_ui_chrome_line(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return True
    if stripped in ALLOWED_UI_CHROME_EXACT:
        return True
    return any(pat.match(stripped) for pat in ALLOWED_UI_CHROME_PATTERNS)


def _strip_allowed_choice_chrome(text: str) -> str:
    if text in ("沿用原标题", "请选择"):
        return ""
    if text.startswith("沿用 PHP "):
        return text[len("沿用 "):]
    if text.startswith("有依据不适用 · "):
        return text[len("有依据不适用 · "):]
    return text


def _scan_text_wording_faults(
    faults: list[dict[str, str]],
    surface: str,
    text: str,
    *,
    allow_ui_chrome: bool = False,
    check_unknown_promise_regexes: bool = True,
) -> None:
    if not isinstance(text, str):
        _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", surface, f"expected str, got {type(text).__name__}")
        return

    if EXTERNAL_URL_RE.search(text):
        _add_fault(faults, "EXTERNAL_URL_LEAK", surface, f"external URL detected in {surface}")

    if COMPETITOR_SOURCE_RE.search(text):
        _add_fault(faults, "SOURCE_SUBSTITUTION", surface, f"competitor/near-match source token in {surface}")

    if COMPETITOR_DIM_RE.search(text):
        _add_fault(faults, "COMPETITOR_DIMENSIONS", surface, f"quarantined competitor dimensions 28x18x10 in {surface}")

    for m in ANY_DIM_TRIPLE_RE.finditer(text):
        a, b, c, unit = m.group(1), m.group(2), m.group(3), m.group(4).lower()
        if unit != "cm":
            _add_fault(faults, "UNIT_DRIFT", surface, f"non-cm dimension unit {unit!r} in {m.group(0)!r}")
        elif (a, b, c) != ("24", "16", "9"):
            _add_fault(faults, "COMPETITOR_DIMENSIONS", surface, f"unexpected dimension triple {m.group(0)!r}")

    if UNIT_DRIFT_TEXT_RE.search(text):
        _add_fault(faults, "UNIT_DRIFT", surface, f"unit/quantity drift token in {surface}")

    if FOREIGN_MARKET_RE.search(text):
        _add_fault(faults, "FOREIGN_MARKET_LANGUAGE", surface, f"foreign-market currency/term in {surface}")

    if allow_ui_chrome:
        for idx, line in enumerate(text.splitlines()):
            if HAN_RE.search(line) and not _is_allowed_ui_chrome_line(line):
                _add_fault(
                    faults,
                    "FOREIGN_MARKET_LANGUAGE",
                    f"{surface}.line[{idx}]",
                    f"non-chrome Han text leaked into PH listing view: {line.strip()[:80]!r}",
                )
    else:
        if HAN_RE.search(text):
            _add_fault(
                faults,
                "FOREIGN_MARKET_LANGUAGE",
                surface,
                f"Han character leaked into listing field: {text[:80]!r}",
            )

    if check_unknown_promise_regexes:
        if UNSUPPORTED_WARRANTY_RE.search(text):
            _add_fault(faults, "UNSUPPORTED_WARRANTY", surface, f"unsupported warranty wording in {surface}")
        if UNSUPPORTED_CERT_RE.search(text):
            _add_fault(faults, "UNSUPPORTED_CERTIFICATION", surface, f"unsupported certification wording in {surface}")
        if UNSUPPORTED_DELIVERY_RE.search(text):
            _add_fault(faults, "UNSUPPORTED_DELIVERY", surface, f"unsupported delivery wording in {surface}")
        if UNSUPPORTED_RETURNS_RE.search(text):
            _add_fault(faults, "UNSUPPORTED_RETURNS", surface, f"unsupported returns wording in {surface}")
        if COD_CONFLATION_RE.search(text):
            _add_fault(faults, "COD_CONFLATION", surface, f"COD conflation with returns/warranty in {surface}")

    if FALSE_CREATION_RE.search(text):
        _add_fault(faults, "FALSE_CREATION_CLEARANCE", surface, f"false creation/photo/rights clearance wording in {surface}")

    # Ignore exact legitimate "Simulated · Not Published" before checking publication wording.
    cleaned_for_pub = text.replace(EXPECTED_SIMULATION_BANNER, " ")
    if FALSE_PUBLICATION_RE.search(cleaned_for_pub):
        _add_fault(faults, "FALSE_PUBLICATION_CLEARANCE", surface, f"false publication/execution wording in {surface}")

    if FALSE_NATIVE_OR_COMMERCIAL_RE.search(text):
        _add_fault(
            faults,
            "FALSE_NATIVE_OR_COMMERCIAL_CLEARANCE",
            surface,
            f"false native/commercial/HS clearance wording in {surface}",
        )


def _validate_snapshot_shape(
    faults: list[dict[str, str]],
    pass_name: str,
    data: Any,
    raw_txt: Any,
) -> bool:
    if not isinstance(data, dict):
        _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", pass_name, "snapshot JSON root must be a dict")
        return False
    required_types = (
        ("text", str),
        ("fields", dict),
        ("labels", list),
        ("actions", list),
        ("choices", list),
    )
    ok = True
    for key, expected_type in required_types:
        if key not in data or not isinstance(data[key], expected_type):
            _add_fault(
                faults,
                "INVALID_SNAPSHOT_STRUCTURE",
                f"{pass_name}.{key}",
                f"missing or wrong type (expected {expected_type.__name__})",
            )
            ok = False
    if not isinstance(raw_txt, str):
        _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.txt", "txt snapshot must be a str")
        ok = False
    if not ok:
        return False

    for k, v in data["fields"].items():
        if not isinstance(k, str) or not isinstance(v, str):
            _add_fault(
                faults,
                "INVALID_SNAPSHOT_STRUCTURE",
                f"{pass_name}.fields",
                "all fields keys and values must be strings",
            )
            return False
    for idx, lbl in enumerate(data["labels"]):
        if not isinstance(lbl, str):
            _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.labels[{idx}]", "label must be str")
            return False
    for idx, act in enumerate(data["actions"]):
        if (
            not isinstance(act, dict)
            or not isinstance(act.get("name"), str)
            or not isinstance(act.get("enabled"), bool)
        ):
            _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.actions[{idx}]", "invalid action object")
            return False
    for idx, ch in enumerate(data["choices"]):
        if (
            not isinstance(ch, dict)
            or not isinstance(ch.get("name"), str)
            or not isinstance(ch.get("value"), str)
            or not isinstance(ch.get("enabled"), bool)
            or not isinstance(ch.get("options"), list)
            or not all(isinstance(o, str) for o in ch["options"])
        ):
            _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.choices[{idx}]", "invalid choice object")
            return False
        if ch.get("selected") is not None and not isinstance(ch.get("selected"), str):
            _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.choices[{idx}].selected", "invalid selected")
            return False

    if (data["text"] + "\n") != raw_txt:
        _add_fault(
            faults,
            "TEXT_JSON_PARITY_MISMATCH",
            f"{pass_name}.txt",
            "rendered .txt does not match json.text + '\\n' verbatim",
        )
    return True


def _check_seller_identity_obj(
    faults: list[dict[str, str]],
    surface: str,
    identity: Any,
    expected_seller: dict[str, Any],
    *,
    allow_sku_id: str | None = None,
) -> None:
    if not isinstance(identity, dict):
        _add_fault(faults, "SOURCE_SUBSTITUTION", surface, "seller_identity must be a JSON object")
        return
    for key in ("workspace_id", "site", "seller_shop", "product_id", "sku_revision"):
        val = identity.get(key)
        exp = expected_seller[key]
        if not _strict_json_equal(val, exp):
            _add_fault(
                faults,
                "SOURCE_SUBSTITUTION",
                f"{surface}.{key}",
                f"{key}={val!r} != expected {exp!r}",
            )
    exp_sku = allow_sku_id if allow_sku_id is not None else expected_seller["sku_id"]
    if not _strict_json_equal(identity.get("sku_id"), exp_sku):
        _add_fault(
            faults,
            "SOURCE_SUBSTITUTION",
            f"{surface}.sku_id",
            f"sku_id={identity.get('sku_id')!r} != expected {exp_sku!r}",
        )


def _check_policy_slot_entry(
    faults: list[dict[str, str]],
    surface: str,
    slot_name: str,
    entry: Any,
    policy_set: dict[str, Any],
) -> None:
    if not isinstance(entry, dict):
        _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", surface, f"{slot_name} must be dict")
        return
    sel = entry.get("selection")
    terms = entry.get("terms")
    slot_def = policy_set["slots"][slot_name]

    if slot_name == "cod_fulfilment":
        key = _extract_valid_policy_key(sel)
        if key is None:
            _add_fault(
                faults,
                "INVALID_SNAPSHOT_STRUCTURE",
                f"{surface}.selection",
                f"invalid cod_fulfilment selection structure: {sel!r}",
            )
            return
        if isinstance(terms, dict):
            extra_keys = set(terms.keys()) - {"available"}
            if extra_keys or any(
                any(tok in str(k).lower() for tok in ("return", "warrant", "refund", "coverage", "window"))
                for k in extra_keys
            ):
                _add_fault(
                    faults,
                    "COD_CONFLATION",
                    surface,
                    f"cod_fulfilment terms conflated with non-COD keys: {sorted(extra_keys)!r}",
                )
        choices = {(c["id"], c["version"]): c["terms"] for c in slot_def["choices"]}
        if key not in choices or not _strict_json_equal(terms, choices[key]):
            if not any(f["code"] == "COD_CONFLATION" and f["surface"] == surface for f in faults):
                _add_fault(faults, "COD_CONFLATION", surface, f"unsupported cod_fulfilment selection/terms: {entry!r}")

    elif slot_name in ("returns_policy", "warranty_policy", "delivery_sla"):
        key = _extract_valid_policy_key(sel)
        if key is None:
            _add_fault(
                faults,
                "INVALID_SNAPSHOT_STRUCTURE",
                f"{surface}.selection",
                f"invalid {slot_name} selection structure: {sel!r}",
            )
            return
        choices = {(c["id"], c["version"]): c["terms"] for c in slot_def["choices"]}
        if key not in choices or not _strict_json_equal(terms, choices[key]):
            _add_fault(
                faults,
                _policy_slot_fault_code(slot_name),
                surface,
                f"unsupported {slot_name} selection/terms: {entry!r}",
            )

    elif slot_name == "category_certification":
        inapp = slot_def.get("inapplicability")
        expected_sel = {"inapplicability_ref": {"id": inapp["id"], "version": inapp["version"]}}
        if not _strict_json_equal(sel, expected_sel) or terms is not None:
            _add_fault(
                faults,
                "UNSUPPORTED_CERTIFICATION",
                surface,
                f"category_certification must use verified HOME_STORAGE inapplicability {expected_sel!r}, got {entry!r}",
            )


def _check_policy_exclusions(
    faults: list[dict[str, str]],
    surface: str,
    selected_map: dict[str, Any],
    policy_set: dict[str, Any],
) -> None:
    for pair in policy_set.get("exclusions", []):
        if len(pair) != 2:
            continue
        matched = True
        for rule in pair:
            slot_entry = selected_map.get(rule["slot"])
            sel = slot_entry.get("selection") if isinstance(slot_entry, dict) else slot_entry
            key = _extract_valid_policy_key(sel)
            if key != (rule["id"], rule["version"]):
                matched = False
                break
        if matched:
            _add_fault(
                faults,
                "COD_CONFLATION",
                surface,
                f"mutually excluded policy pair selected simultaneously: {pair!r}",
            )


def _audit_single_pass(
    faults: list[dict[str, str]],
    refs: dict[str, Any],
    pass_name: str,
    data: Any,
    raw_txt: Any,
    *,
    is_historical: bool,
) -> dict[str, Any]:
    if not _validate_snapshot_shape(faults, pass_name, data, raw_txt):
        return {}

    manifest = refs["manifest"]
    claims_doc = refs["claims"]
    policy_set = refs["home_storage_policy"]
    seller = refs["seller"]
    seller_vals = seller["values"]
    expected_seller = seller["seller_identity"]
    expected_source_ref = seller["source_ref"]
    expected_title = " | ".join(seller_vals["title_terms"])
    expected_desc = manifest["long_detail"]["product_description"]["text"]
    expected_dims = list(seller_vals["dimensions_cm"])
    expected_weight = int(seller_vals["package_weight_g"])
    expected_price_cents = int(manifest["long_detail"]["typed_facts"]["price"]["amount_minor"])
    expected_sibling_price_cents = 1250
    expected_floor_cents = 1200

    fields: dict[str, str] = data["fields"]
    labels: list[str] = data["labels"]
    actions: list[dict[str, Any]] = data["actions"]
    choices: list[dict[str, Any]] = data["choices"]
    text: str = data["text"]

    # 1. Whole-view visible text scan (UI chrome allowlisted for Han only; listing leaks caught).
    _scan_text_wording_faults(faults, f"{pass_name}.text", text, allow_ui_chrome=True)

    # Scan labels with UI chrome awareness.
    for idx, lbl in enumerate(labels):
        _scan_text_wording_faults(faults, f"{pass_name}.labels[{idx}]", lbl, allow_ui_chrome=True)

    # Scan actions: no live/publish/login/payment actions, and only collapse button enabled.
    for idx, act in enumerate(actions):
        act_name = act["name"]
        if act["enabled"] and act_name != ALLOWED_ENABLED_ACTION_NAME:
            if FORBIDDEN_ACTION_WORDS_RE.search(act_name):
                _add_fault(
                    faults,
                    "FALSE_PUBLICATION_CLEARANCE",
                    f"{pass_name}.actions[{idx}]",
                    f"forbidden enabled action button {act_name!r}",
                )
            else:
                _add_fault(
                    faults,
                    "FALSE_PUBLICATION_CLEARANCE",
                    f"{pass_name}.actions[{idx}]",
                    f"unexpected enabled action button {act_name!r}",
                )
        elif FORBIDDEN_ACTION_WORDS_RE.search(act_name) and act_name != "撤销本地修改":
            _add_fault(
                faults,
                "FALSE_PUBLICATION_CLEARANCE",
                f"{pass_name}.actions[{idx}]",
                f"forbidden publish/login/payment control {act_name!r}",
            )

    # Scan all structured fields values for forbidden wording / foreign-market Han leaks.
    allowed_han_field_keys = (
        {
            "section_readback.2.1.missing",
            "section_readback.2.2.missing",
            "section_readback.2.3.missing",
            "section_readback.2.4.missing",
        }
        if is_historical
        else set()
    )
    for fkey, fval in fields.items():
        if fkey in allowed_han_field_keys:
            if fval != EXPECTED_PASS2_MISSING_LABEL:
                _add_fault(
                    faults,
                    "HIDDEN_HISTORICAL_LABEL",
                    f"{pass_name}.fields.{fkey}",
                    f"expected {EXPECTED_PASS2_MISSING_LABEL!r}, got {fval!r}",
                )
            continue
        _scan_text_wording_faults(
            faults,
            f"{pass_name}.fields.{fkey}",
            fval,
            allow_ui_chrome=False,
        )

    # 2. Top-level identity & lifecycle flags.
    if fields.get("workspace_id") != expected_seller["workspace_id"]:
        _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.workspace_id", f"unexpected {fields.get('workspace_id')!r}")
    if fields.get("loop_product_id") != manifest["m1a_matrix_pin"]["case_pin"]["loop_product_id"]:
        _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.loop_product_id", f"unexpected {fields.get('loop_product_id')!r}")
    ok_si, si_obj = _try_parse_json_str(fields.get("seller_identity"))
    if not ok_si:
        _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.seller_identity", "invalid JSON")
    else:
        _check_seller_identity_obj(faults, f"{pass_name}.seller_identity", si_obj, expected_seller)

    # 3. Simulation-only labels & receipt clearances (both Pass 1 and Pass 2).
    if EXPECTED_SIMULATION_BANNER not in labels or EXPECTED_SIMULATION_BANNER not in text:
        _add_fault(
            faults,
            "MISSING_SIMULATION_LABEL",
            f"{pass_name}.simulation_banner",
            f"missing required visible label {EXPECTED_SIMULATION_BANNER!r}",
        )
    if EXPECTED_OFFLINE_DISCLAIMER not in labels or EXPECTED_OFFLINE_DISCLAIMER not in text:
        _add_fault(
            faults,
            "MISSING_SIMULATION_LABEL",
            f"{pass_name}.offline_disclaimer",
            "missing required offline simulated_only disclaimer",
        )

    if fields.get("attempt.0.receipt.simulated_only") != "true":
        _add_fault(
            faults,
            "MISSING_SIMULATION_LABEL",
            f"{pass_name}.attempt.0.receipt.simulated_only",
            f"expected 'true', got {fields.get('attempt.0.receipt.simulated_only')!r}",
        )
    if fields.get("attempt.0.receipt.receipt_kind") != "SIMULATED_OFFLINE_DRY_RUN_RECEIPT":
        _add_fault(
            faults,
            "MISSING_SIMULATION_LABEL",
            f"{pass_name}.attempt.0.receipt.receipt_kind",
            f"expected SIMULATED_OFFLINE_DRY_RUN_RECEIPT, got {fields.get('attempt.0.receipt.receipt_kind')!r}",
        )
    if fields.get("attempt.0.receipt.mode") != "offline":
        _add_fault(
            faults,
            "FALSE_PUBLICATION_CLEARANCE",
            f"{pass_name}.attempt.0.receipt.mode",
            f"expected 'offline', got {fields.get('attempt.0.receipt.mode')!r}",
        )
    for pub_flag in ("listing_publish_allowed", "execution_authorized", "provider_called", "model_called"):
        if fields.get(f"attempt.0.receipt.{pub_flag}") != "false":
            _add_fault(
                faults,
                "FALSE_PUBLICATION_CLEARANCE",
                f"{pass_name}.attempt.0.receipt.{pub_flag}",
                f"expected 'false', got {fields.get(f'attempt.0.receipt.{pub_flag}')!r}",
            )
    for null_map in ("provider_api_mapping", "provider_dom_mapping"):
        if fields.get(f"attempt.0.receipt.{null_map}") != "null":
            _add_fault(
                faults,
                "FALSE_PUBLICATION_CLEARANCE",
                f"{pass_name}.attempt.0.receipt.{null_map}",
                f"expected 'null', got {fields.get(f'attempt.0.receipt.{null_map}')!r}",
            )
    for gov_flag in ("native_review_verified", "platform_policy_verified"):
        if fields.get(f"attempt.0.receipt.{gov_flag}") != "false":
            _add_fault(
                faults,
                "FALSE_NATIVE_OR_COMMERCIAL_CLEARANCE",
                f"{pass_name}.attempt.0.receipt.{gov_flag}",
                f"expected 'false', got {fields.get(f'attempt.0.receipt.{gov_flag}')!r}",
            )

    if fields.get("attempt.0.outcome") != "SIMULATED_DRY_RUN_ACCEPTED":
        _add_fault(faults, "READBACK_MISMATCH", f"{pass_name}.attempt.0.outcome", f"unexpected {fields.get('attempt.0.outcome')!r}")
    if fields.get("attempt.0.receipt.outcome") != "SIMULATED_DRY_RUN_ACCEPTED":
        _add_fault(faults, "READBACK_MISMATCH", f"{pass_name}.attempt.0.receipt.outcome", "unexpected receipt outcome")
    if fields.get("attempt.0.receipt.completion") != "complete":
        _add_fault(faults, "READBACK_MISMATCH", f"{pass_name}.attempt.0.receipt.completion", "expected 'complete'")

    # 4. Pass-specific lifecycle labels & state checks.
    if not is_historical:
        if fields.get("screening_state") != "READY_FOR_OFFLINE_TRIAL_REVIEW":
            _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.screening_state", f"unexpected {fields.get('screening_state')!r}")
        if fields.get("eligible") != "true" or fields.get("can_reuse") != "true":
            _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.eligibility", "Pass 1 must be eligible & reusable")
        if fields.get("attempt.0.lifecycle_state") != "CURRENT" or fields.get("attempt.0.reuse_allowed") != "true":
            _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.attempt.0.lifecycle", "Pass 1 attempt must be CURRENT & reuse_allowed=true")
        if EXPECTED_PASS1_ACCEPTED_BANNER not in labels or EXPECTED_PASS1_ACCEPTED_BANNER not in text:
            _add_fault(faults, "MISSING_SIMULATION_LABEL", f"{pass_name}.accepted_banner", "missing Pass 1 simulated non-published banner")
    else:
        if fields.get("screening_state") != "ELIMINATE_RED_LINE" or fields.get("system_block") != "ELIMINATE_RED_LINE":
            _add_fault(faults, "HIDDEN_HISTORICAL_LABEL", f"{pass_name}.screening_state", "Pass 2 must show ELIMINATE_RED_LINE")
        if fields.get("eligible") != "false" or fields.get("can_reuse") != "false" or fields.get("reason") != "ELIMINATE_RED_LINE":
            _add_fault(faults, "HIDDEN_HISTORICAL_LABEL", f"{pass_name}.eligibility", "Pass 2 must disable reuse with ELIMINATE_RED_LINE")
        if fields.get("attempt.0.lifecycle_state") != "HISTORICAL" or fields.get("attempt.0.reuse_allowed") != "false":
            _add_fault(faults, "HIDDEN_HISTORICAL_LABEL", f"{pass_name}.attempt.0.lifecycle", "Pass 2 attempt must be HISTORICAL with reuse_allowed=false")
        for req_lbl in (
            EXPECTED_PASS2_HISTORICAL_LABEL,
            EXPECTED_PASS2_READONLY_LABEL,
            EXPECTED_PASS2_HISTORY_ONLY_LABEL,
        ):
            if req_lbl not in labels or req_lbl not in text:
                _add_fault(faults, "HIDDEN_HISTORICAL_LABEL", f"{pass_name}.historical_label", f"missing visible label {req_lbl!r}")
        if "HISTORICAL" not in text or "ELIMINATE_RED_LINE" not in text or "禁止复用" not in text:
            _add_fault(faults, "HIDDEN_HISTORICAL_LABEL", f"{pass_name}.text", "missing HISTORICAL / ELIMINATE_RED_LINE / 禁止复用 in text")
        if choices:
            _add_fault(faults, "HIDDEN_HISTORICAL_LABEL", f"{pass_name}.choices", "Pass 2 historical view must expose zero active select choices")
        ok_blk, blk_obj = _try_parse_json_str(fields.get("blockers"))
        if not ok_blk or not _strict_json_equal(blk_obj, [{"path": "listing", "reason": "ELIMINATE_RED_LINE"}]):
            _add_fault(faults, "HIDDEN_HISTORICAL_LABEL", f"{pass_name}.blockers", f"unexpected blockers {fields.get('blockers')!r}")
        for sec in ("2.1", "2.2", "2.3", "2.4"):
            if fields.get(f"section_readback.{sec}.missing") != EXPECTED_PASS2_MISSING_LABEL:
                _add_fault(faults, "HIDDEN_HISTORICAL_LABEL", f"{pass_name}.section_readback.{sec}.missing", "missing historical unknown banner")
        env_id_p2 = fields.get("attempt.0.envelope_id")
        if isinstance(env_id_p2, str) and env_id_p2 and env_id_p2 not in text:
            _add_fault(
                faults,
                "CROSS_PASS_RECEIPT_DRIFT",
                f"{pass_name}.text.envelope_id",
                f"Pass 2 visible text missing envelope_id {env_id_p2!r}",
            )
        rec_sha_p2 = fields.get("attempt.0.receipt.receipt_sha256")
        if isinstance(rec_sha_p2, str) and rec_sha_p2 and rec_sha_p2 not in text:
            _add_fault(
                faults,
                "CROSS_PASS_RECEIPT_DRIFT",
                f"{pass_name}.text.receipt_sha256",
                f"Pass 2 visible text missing receipt_sha256 {rec_sha_p2!r}",
            )

    # 5. History JSON consistency.
    ok_hist, hist_obj = _try_parse_json_str(fields.get("history"))
    if not ok_hist or not isinstance(hist_obj, list) or len(hist_obj) != 1 or not isinstance(hist_obj[0], dict):
        _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.history", "history must contain 1 attempt object")
    else:
        h0 = hist_obj[0]
        exp_life = "HISTORICAL" if is_historical else "CURRENT"
        exp_reuse = not is_historical
        if h0.get("lifecycle_state") != exp_life or h0.get("reuse_allowed") is not exp_reuse:
            code = "HIDDEN_HISTORICAL_LABEL" if is_historical else "INVALID_SNAPSHOT_STRUCTURE"
            _add_fault(faults, code, f"{pass_name}.history[0].lifecycle", f"unexpected lifecycle/reuse in history[0]")
        hrec = h0.get("receipt")
        if not isinstance(hrec, dict):
            _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.history[0].receipt", "missing receipt dict")
        else:
            if hrec.get("simulated_only") is not True or hrec.get("receipt_kind") != "SIMULATED_OFFLINE_DRY_RUN_RECEIPT":
                _add_fault(faults, "MISSING_SIMULATION_LABEL", f"{pass_name}.history[0].receipt", "simulation markers missing")
            if hrec.get("mode") != "offline" or hrec.get("listing_publish_allowed") is not False or hrec.get("execution_authorized") is not False:
                _add_fault(faults, "FALSE_PUBLICATION_CLEARANCE", f"{pass_name}.history[0].receipt", "publication/execution flags must be false")
            if hrec.get("native_review_verified") is not False or hrec.get("platform_policy_verified") is not False:
                _add_fault(faults, "FALSE_NATIVE_OR_COMMERCIAL_CLEARANCE", f"{pass_name}.history[0].receipt", "native/policy verified flags must be false")
            if hrec.get("receipt_sha256") != fields.get("attempt.0.receipt.receipt_sha256"):
                _add_fault(faults, "CROSS_PASS_RECEIPT_DRIFT", f"{pass_name}.history[0].receipt_sha256", "history receipt_sha256 diverges from attempt.0.receipt.receipt_sha256")

    # 6. Pass-1 detailed section_readback 2.1, 2.2, 2.3, 2.4 & choices checks.
    if not is_historical:
        _audit_pass1_sections(
            faults,
            refs,
            fields,
            labels,
            choices,
            text,
            expected_seller=expected_seller,
            expected_source_ref=expected_source_ref,
            expected_title=expected_title,
            expected_desc=expected_desc,
            expected_dims=expected_dims,
            expected_weight=expected_weight,
            expected_price_cents=expected_price_cents,
            expected_sibling_price_cents=expected_sibling_price_cents,
            expected_floor_cents=expected_floor_cents,
        )

    # 7. Attempt payload & 59 per-field readback checks (BOTH Pass 1 and Pass 2).
    _audit_attempt_fields(
        faults,
        refs,
        pass_name,
        fields,
        expected_seller=expected_seller,
        expected_source_ref=expected_source_ref,
        expected_title=expected_title,
        expected_desc=expected_desc,
        expected_dims=expected_dims,
        expected_weight=expected_weight,
        expected_price_cents=expected_price_cents,
        expected_sibling_price_cents=expected_sibling_price_cents,
        expected_floor_cents=expected_floor_cents,
    )

    # 8. Check visible PHP price tokens in text against allowed prices (199.00, 200.00 option, 12.50, 12.00 floor).
    allowed_php_amounts = {"199.00", "200.00", "12.50", "12.00"}
    for m in PHP_PRICE_TOKEN_RE.finditer(text):
        amt = m.group(1)
        if amt not in allowed_php_amounts:
            _add_fault(
                faults,
                "PRICE_DRIFT",
                f"{pass_name}.text.price",
                f"unexpected PHP price token {m.group(0)!r} (allowed: {sorted(allowed_php_amounts)})",
            )

    meta = {
        "screening": fields.get("screening"),
        "current_decision_id": fields.get("current_decision_id"),
        "envelope_id": fields.get("attempt.0.envelope_id"),
        "idempotency_key": fields.get("attempt.0.idempotency_key"),
        "recorded_at": fields.get("attempt.0.recorded_at"),
        "payload_sha256": fields.get("attempt.0.payload_sha256"),
        "receipt_sha256": fields.get("attempt.0.receipt.receipt_sha256"),
        "canonical_payload_sha256": fields.get("attempt.0.receipt.canonical_payload_sha256"),
        "preview_sha256": fields.get("attempt.0.receipt.preview_sha256"),
        "binding_sha256": fields.get("attempt.0.receipt.binding_sha256"),
        "source_fingerprint_sha256": fields.get("attempt.0.receipt.source_fingerprint_sha256"),
        "section_sha256": fields.get("attempt.0.receipt.section_sha256"),
        "payload_fields": fields.get("attempt.0.payload.fields"),
        "selected_terms": fields.get("attempt.0.payload.selected_terms"),
        "revision_history": fields.get("revision_history"),
    }

    # 9. Validate pin formats (HEX32, HEX64, non-empty strings) before cross-pass comparison.
    for key in ("screening", "current_decision_id", "envelope_id"):
        val = meta.get(key)
        if not isinstance(val, str) or not HEX32_RE.match(val):
            _add_fault(
                faults,
                "INVALID_SNAPSHOT_STRUCTURE",
                f"{pass_name}.pins.{key}",
                f"{key} must be 32-char lowercase hex, got {val!r}",
            )
    for key in (
        "payload_sha256",
        "receipt_sha256",
        "canonical_payload_sha256",
        "preview_sha256",
        "binding_sha256",
        "source_fingerprint_sha256",
    ):
        val = meta.get(key)
        if not isinstance(val, str) or not HEX64_RE.match(val):
            _add_fault(
                faults,
                "INVALID_SNAPSHOT_STRUCTURE",
                f"{pass_name}.pins.{key}",
                f"{key} must be 64-char lowercase hex, got {val!r}",
            )
    for key in ("idempotency_key", "recorded_at", "section_sha256", "payload_fields", "selected_terms"):
        val = meta.get(key)
        if not isinstance(val, str) or not val.strip():
            _add_fault(
                faults,
                "INVALID_SNAPSHOT_STRUCTURE",
                f"{pass_name}.pins.{key}",
                f"{key} must be a non-empty string, got {val!r}",
            )

    return meta


def _audit_pass1_sections(
    faults: list[dict[str, str]],
    refs: dict[str, Any],
    fields: dict[str, str],
    labels: list[str],
    choices: list[dict[str, Any]],
    text: str,
    *,
    expected_seller: dict[str, Any],
    expected_source_ref: str,
    expected_title: str,
    expected_desc: str,
    expected_dims: list[int],
    expected_weight: int,
    expected_price_cents: int,
    expected_sibling_price_cents: int,
    expected_floor_cents: int,
) -> None:
    manifest = refs["manifest"]
    claims_doc = refs["claims"]
    policy_set = refs["home_storage_policy"]
    seller_vals = refs["seller"]["values"]

    # --- Section 2.1 ---
    for i, exp_path in enumerate(EXPECTED_2_1_PATHS):
        base = f"section_readback.2.1.fields.{i}"
        path_val = fields.get(f"{base}.path")
        if path_val != exp_path:
            _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"pass_1.{base}.path", f"expected {exp_path!r}, got {path_val!r}")
            continue
        src_val = fields.get(f"{base}.source_ref")
        if src_val != expected_source_ref:
            _add_fault(faults, "SOURCE_SUBSTITUTION", f"pass_1.{base}.source_ref", f"{src_val!r} != {expected_source_ref!r}")
        unit_val = fields.get(f"{base}.unit")
        if unit_val != EXPECTED_2_1_UNITS[exp_path]:
            _add_fault(faults, "UNIT_DRIFT", f"pass_1.{base}.unit", f"{unit_val!r} != {EXPECTED_2_1_UNITS[exp_path]!r}")
        if fields.get(f"{base}.status") != "VALID":
            _add_fault(faults, "READBACK_MISMATCH", f"pass_1.{base}.status", f"expected VALID, got {fields.get(f'{base}.status')!r}")

        prop = fields.get(f"{base}.proposed")
        if exp_path == "title" and prop != expected_title:
            if not (isinstance(prop, str) and (HAN_RE.search(prop) or FOREIGN_MARKET_RE.search(prop))):
                _add_fault(faults, "SOURCE_SUBSTITUTION", f"pass_1.{base}.proposed", f"title {prop!r} != {expected_title!r}")
        elif exp_path == "description":
            if prop != expected_desc or len(DESCRIPTION_WORDS_RE.findall(prop or "")) < 30:
                if not (isinstance(prop, str) and (HAN_RE.search(prop) or FOREIGN_MARKET_RE.search(prop))):
                    _add_fault(faults, "SOURCE_SUBSTITUTION", f"pass_1.{base}.proposed", "description mismatch or < 30 words")
        elif exp_path == "search_terms":
            ok_j, obj = _try_parse_json_str(prop)
            if not ok_j or not _strict_json_equal(obj, seller_vals["search_terms"]):
                _add_fault(faults, "SOURCE_SUBSTITUTION", f"pass_1.{base}.proposed", f"search_terms {prop!r} mismatch")
        elif exp_path == "hashtags":
            ok_j, obj = _try_parse_json_str(prop)
            if not ok_j or not _strict_json_equal(obj, seller_vals["hashtags"]):
                _add_fault(faults, "SOURCE_SUBSTITUTION", f"pass_1.{base}.proposed", f"hashtags {prop!r} mismatch")
        elif exp_path == "brand_status" and prop != seller_vals["brand_status"]:
            _add_fault(faults, "SOURCE_SUBSTITUTION", f"pass_1.{base}.proposed", f"brand_status {prop!r} mismatch")
        elif exp_path == "category_id" and prop != seller_vals["category_id"]:
            _add_fault(faults, "SOURCE_SUBSTITUTION", f"pass_1.{base}.proposed", f"category_id {prop!r} mismatch")
        elif exp_path == "required_attributes":
            ok_j, obj = _try_parse_json_str(prop)
            if not ok_j or not _strict_json_equal(obj, seller_vals["required_attributes"]):
                _add_fault(faults, "SOURCE_SUBSTITUTION", f"pass_1.{base}.proposed", f"required_attributes {prop!r} mismatch")
        elif exp_path == "dimensions_cm":
            ok_j, obj = _try_parse_json_str(prop)
            if not ok_j or not _strict_json_equal(obj, expected_dims):
                _add_fault(faults, "COMPETITOR_DIMENSIONS", f"pass_1.{base}.proposed", f"dimensions_cm {prop!r} != {expected_dims!r}")
        elif exp_path == "packaged_dimensions_cm" and prop != "null":
            _add_fault(faults, "COMPETITOR_DIMENSIONS", f"pass_1.{base}.proposed", f"packaged_dimensions_cm must be null, got {prop!r}")
        elif exp_path == "package_weight_g" and prop != str(expected_weight):
            _add_fault(faults, "UNIT_DRIFT", f"pass_1.{base}.proposed", f"package_weight_g {prop!r} != {expected_weight}")
        elif exp_path == "policy_facts":
            ok_j, obj = _try_parse_json_str(prop)
            if not ok_j or not _strict_json_equal(obj, {"certification": None, "cod": None, "delivery": None, "returns": None}):
                _add_fault(faults, "SOURCE_SUBSTITUTION", f"pass_1.{base}.proposed", f"2.1 policy_facts must remain null map, got {prop!r}")

    # --- Section 2.2 Visual spec, creation proof, governance, slots, 13 modules, claims ---
    if EXPECTED_SPEC_ONLY_LABEL not in labels or EXPECTED_SPEC_ONLY_LABEL not in text:
        _add_fault(faults, "FALSE_CREATION_CLEARANCE", "pass_1.2.2.spec_label", f"missing {EXPECTED_SPEC_ONLY_LABEL!r}")
    if fields.get("section_readback.2.2.manifest_status") != "MANIFEST_SPEC_ONLY":
        _add_fault(
            faults,
            "FALSE_CREATION_CLEARANCE",
            "pass_1.section_readback.2.2.manifest_status",
            f"expected MANIFEST_SPEC_ONLY, got {fields.get('section_readback.2.2.manifest_status')!r}",
        )
    for creation_flag in (
        "generation_receipt_present",
        "one_click_creation_verified",
        "verified_front_photograph_claimed",
        "actual_angles_verified",
        "rights_cleared",
        "upload_authorized",
        "cover.rights_cleared",
        "cover.verified_front_photograph",
        "cover.text_overlay_added",
    ):
        if fields.get(f"section_readback.2.2.{creation_flag}") != "false":
            _add_fault(
                faults,
                "FALSE_CREATION_CLEARANCE",
                f"pass_1.section_readback.2.2.{creation_flag}",
                f"must be 'false', got {fields.get(f'section_readback.2.2.{creation_flag}')!r}",
            )
    for null_digest in ("generation_receipt_sha256", "main_bundle_sha256", "detail_bundle_sha256"):
        if fields.get(f"section_readback.2.2.{null_digest}") != "null":
            _add_fault(faults, "FALSE_CREATION_CLEARANCE", f"pass_1.section_readback.2.2.{null_digest}", "must be 'null'")
    ok_gbd, gbd = _try_parse_json_str(fields.get("section_readback.2.2.generated_bundle_digests"))
    if not ok_gbd or not _strict_json_equal(gbd, {"main_images_zip_sha256": None, "long_detail_zip_sha256": None}):
        _add_fault(faults, "FALSE_CREATION_CLEARANCE", "pass_1.section_readback.2.2.generated_bundle_digests", "bundle digests must be null")

    for pub_flag in ("listing_publish_allowed", "execution_authorized"):
        if fields.get(f"section_readback.2.2.{pub_flag}") != "false":
            _add_fault(faults, "FALSE_PUBLICATION_CLEARANCE", f"pass_1.section_readback.2.2.{pub_flag}", "must be 'false'")

    for gov_flag in ("commercial_signoff_claimed", "native_review_verified", "platform_policy_verified"):
        if fields.get(f"section_readback.2.2.{gov_flag}") != "false":
            _add_fault(
                faults,
                "FALSE_NATIVE_OR_COMMERCIAL_CLEARANCE",
                f"pass_1.section_readback.2.2.{gov_flag}",
                f"must be 'false', got {fields.get(f'section_readback.2.2.{gov_flag}')!r}",
            )
    ok_hs, hs_obj = _try_parse_json_str(fields.get("section_readback.2.2.hs_clearances"))
    if not ok_hs or not _strict_json_equal(hs_obj, {"HS-01": False, "HS-02": False, "HS-06": False, "HS-08": False}):
        _add_fault(
            faults,
            "FALSE_NATIVE_OR_COMMERCIAL_CLEARANCE",
            "pass_1.section_readback.2.2.hs_clearances",
            f"all HS clearances must be false, got {fields.get('section_readback.2.2.hs_clearances')!r}",
        )

    if fields.get("section_readback.2.2.manifest_sha256") != manifest["canonical_payload_sha256"]:
        _add_fault(faults, "SOURCE_SUBSTITUTION", "pass_1.section_readback.2.2.manifest_sha256", "manifest_sha256 mismatch")
    if fields.get("section_readback.2.2.claims_sha256") != claims_doc["canonical_payload_sha256"]:
        _add_fault(faults, "SOURCE_SUBSTITUTION", "pass_1.section_readback.2.2.claims_sha256", "claims_sha256 mismatch")
    if fields.get("section_readback.2.2.cover.fixture_use_evidence_ref") != "SYN-SELLER-M2-VISUAL-FIXTURE-PH-001":
        _add_fault(faults, "SOURCE_SUBSTITUTION", "pass_1.section_readback.2.2.cover.fixture_use_evidence_ref", "unexpected fixture ref")
    if fields.get("section_readback.2.2.cover.background") != "#FFFFFF" or fields.get("section_readback.2.2.cover.delivery_position") != "P01":
        _add_fault(faults, "FALSE_CREATION_CLEARANCE", "pass_1.section_readback.2.2.cover", "cover spec mismatch")

    ok_sp, sp_obj = _try_parse_json_str(fields.get("section_readback.2.2.selected_sku_price"))
    expected_selected_sku_price = {
        "currency": "PHP",
        "amount_minor": expected_price_cents,
        "source_ref": "SYN-SELLER-M2-PRICE-PH-DESK-001",
    }
    if not ok_sp or not _strict_json_equal(sp_obj, expected_selected_sku_price):
        _add_fault(faults, "PRICE_DRIFT", "pass_1.section_readback.2.2.selected_sku_price", f"unexpected {fields.get('section_readback.2.2.selected_sku_price')!r}")

    # 5 main image slots in exact order.
    manifest_slots = manifest["main_images"]["slots"]
    for idx, exp_slot in enumerate(EXPECTED_MAIN_SLOTS):
        base = f"section_readback.2.2.slots.{idx}"
        if fields.get(f"{base}.slot") != exp_slot:
            _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"pass_1.{base}.slot", f"expected {exp_slot!r}")
            continue
        ok_cp, cp_obj = _try_parse_json_str(fields.get(f"{base}.copy"))
        exp_copy = manifest_slots[idx]["copy"]
        if not ok_cp or not _strict_json_equal(cp_obj, exp_copy):
            _add_fault(faults, "SOURCE_SUBSTITUTION", f"pass_1.{base}.copy", f"slot {exp_slot} copy drift")

    # 13 long-detail modules in exact order, including unknown boundaries.
    manifest_modules = manifest["long_detail"]["modules"]
    unknown_boundaries = claims_doc["unknown_module_boundaries"]
    for idx, exp_mod in enumerate(EXPECTED_DETAIL_MODULES):
        base = f"section_readback.2.2.modules.{idx}"
        if fields.get(f"{base}.module") != exp_mod:
            _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"pass_1.{base}.module", f"expected {exp_mod!r}")
            continue
        exp_mod_obj = manifest_modules[idx]
        act_body = fields.get(f"{base}.body")
        act_title = fields.get(f"{base}.title")
        if act_title != exp_mod_obj["title"]:
            _add_fault(faults, "SOURCE_SUBSTITUTION", f"pass_1.{base}.title", f"module {exp_mod} title drift")
        if act_body != exp_mod_obj["body"]:
            _add_fault(faults, _module_body_fault_code(exp_mod), f"pass_1.{base}.body", f"{exp_mod} module body drift: {act_body!r}")
        if exp_mod in unknown_boundaries:
            if fields.get(f"{base}.status") != "unknown":
                _add_fault(faults, "SOURCE_SUBSTITUTION", f"pass_1.{base}.status", f"unknown module {exp_mod} status changed")

    ok_clm, clm_obj = _try_parse_json_str(fields.get("section_readback.2.2.claims"))
    if not ok_clm or not _strict_json_equal(clm_obj, claims_doc["claims"]):
        _add_fault(faults, "SOURCE_SUBSTITUTION", "pass_1.section_readback.2.2.claims", "2.2 claims list diverged from ph-claims.json")

    # --- Section 2.3 Variants, Prices, Floors, Stock ---
    row_specs = [
        (0, expected_seller["sku_id"], expected_price_cents, expected_floor_cents, 25, expected_weight),
        (1, "SYN-SIBLING-1", expected_sibling_price_cents, expected_floor_cents, 0, expected_weight + 1),
    ]
    for ridx, exp_sku, exp_price, exp_floor, exp_stock, exp_wt in row_specs:
        base = f"section_readback.2.3.rows.{ridx}"
        ok_rsi, rsi_obj = _try_parse_json_str(fields.get(f"{base}.seller_identity"))
        if not ok_rsi:
            _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"pass_1.{base}.seller_identity", "invalid JSON")
        else:
            _check_seller_identity_obj(faults, f"pass_1.{base}.seller_identity", rsi_obj, expected_seller, allow_sku_id=exp_sku)
        if fields.get(f"{base}.currency") != "PHP":
            _add_fault(faults, "FOREIGN_MARKET_LANGUAGE", f"pass_1.{base}.currency", f"non-PHP currency {fields.get(f'{base}.currency')!r}")
        if fields.get(f"{base}.price_cents") != str(exp_price):
            _add_fault(faults, "PRICE_DRIFT", f"pass_1.{base}.price_cents", f"{fields.get(f'{base}.price_cents')!r} != {exp_price}")
        if fields.get(f"{base}.floor_cents") != str(exp_floor):
            _add_fault(faults, "PRICE_DRIFT", f"pass_1.{base}.floor_cents", f"{fields.get(f'{base}.floor_cents')!r} != {exp_floor}")
        if fields.get(f"{base}.stock") != str(exp_stock):
            _add_fault(faults, "UNIT_DRIFT", f"pass_1.{base}.stock", f"stock {fields.get(f'{base}.stock')!r} != {exp_stock}")
        if fields.get(f"{base}.package_weight_g") != str(exp_wt):
            _add_fault(faults, "UNIT_DRIFT", f"pass_1.{base}.package_weight_g", f"weight {fields.get(f'{base}.package_weight_g')!r} != {exp_wt}")
        ok_rd, rd_obj = _try_parse_json_str(fields.get(f"{base}.dimensions_cm"))
        if not ok_rd or not _strict_json_equal(rd_obj, expected_dims):
            _add_fault(faults, "COMPETITOR_DIMENSIONS", f"pass_1.{base}.dimensions_cm", f"row dimensions {fields.get(f'{base}.dimensions_cm')!r} != {expected_dims!r}")

    if "PHP 199.00 · 底价 ≥ PHP 12.00" not in labels or "PHP 12.50 · 底价 ≥ PHP 12.00" not in labels:
        _add_fault(faults, "PRICE_DRIFT", "pass_1.2.3.labels", "expected PHP 199.00 and PHP 12.50 price/floor labels missing")

    # --- Pass 1 visible rendered text presence checks ---
    has_text_foreign_lang_fault = any(
        f["code"] == "FOREIGN_MARKET_LANGUAGE" and f["surface"].startswith("pass_1.text")
        for f in faults
    )
    has_text_unit_drift = any(
        f["code"] == "UNIT_DRIFT" and f["surface"].startswith("pass_1.text") for f in faults
    )
    if expected_title not in text and not has_text_foreign_lang_fault:
        _add_fault(faults, "SOURCE_SUBSTITUTION", "pass_1.text.title", "expected seller title missing from visible text")
    if expected_desc not in text and not has_text_foreign_lang_fault:
        _add_fault(faults, "SOURCE_SUBSTITUTION", "pass_1.text.description", "expected en-PH description missing from visible text")
    if "24 × 16 × 9 cm" not in text and not has_text_unit_drift:
        _add_fault(faults, "COMPETITOR_DIMENSIONS", "pass_1.text.dimensions_cm", "expected '24 × 16 × 9 cm' missing from visible text")
    if str(expected_weight) not in text:
        _add_fault(faults, "UNIT_DRIFT", "pass_1.text.package_weight_g", f"expected weight {expected_weight} missing from visible text")
    if "PHP 199.00 · 底价 ≥ PHP 12.00" not in text:
        _add_fault(faults, "PRICE_DRIFT", "pass_1.text.price_label.primary", "expected primary price/floor label missing from visible text")
    if "PHP 12.50 · 底价 ≥ PHP 12.00" not in text:
        _add_fault(faults, "PRICE_DRIFT", "pass_1.text.price_label.sibling", "expected sibling price/floor label missing from visible text")
    for idx, exp_slot in enumerate(EXPECTED_MAIN_SLOTS):
        slot_copy = manifest_slots[idx]["copy"]
        if slot_copy["title"] not in text:
            _add_fault(faults, "SOURCE_SUBSTITUTION", f"pass_1.text.slots.{exp_slot}.title", f"slot {exp_slot} title missing from visible text")
        if slot_copy["subtitle"] not in text:
            _add_fault(faults, "SOURCE_SUBSTITUTION", f"pass_1.text.slots.{exp_slot}.subtitle", f"slot {exp_slot} subtitle missing from visible text")
    for idx, exp_mod in enumerate(EXPECTED_DETAIL_MODULES):
        mod_obj = manifest_modules[idx]
        if mod_obj["title"] not in text:
            _add_fault(faults, "SOURCE_SUBSTITUTION", f"pass_1.text.modules.{exp_mod}.title", f"module {exp_mod} title missing from visible text")
        if mod_obj["body"] not in text:
            _add_fault(faults, _module_body_fault_code(exp_mod), f"pass_1.text.modules.{exp_mod}.body", f"module {exp_mod} body missing from visible text")
    expected_policy_text_tokens = (
        ("cod_fulfilment", "cod-available"),
        ("returns_policy", "returns-standard"),
        ("warranty_policy", "warranty-limited"),
        ("delivery_sla", "delivery-standard"),
        ("category_certification", policy_set["slots"]["category_certification"]["inapplicability"]["id"]),
        ("category_certification", policy_set["slots"]["category_certification"]["inapplicability"]["reason"]),
    )
    for slot_name, token in expected_policy_text_tokens:
        if token not in text:
            _add_fault(
                faults,
                _policy_slot_fault_code(slot_name),
                f"pass_1.text.policy.{slot_name}",
                f"expected policy token {token!r} missing from visible text",
            )

    # --- Section 2.4 Service Terms & Choices ---
    if fields.get("section_readback.2.4.execution_authorized") != "false":
        _add_fault(faults, "FALSE_PUBLICATION_CLEARANCE", "pass_1.section_readback.2.4.execution_authorized", "must be 'false'")
    if fields.get("section_readback.2.4.platform_policy_verified") != "false":
        _add_fault(faults, "FALSE_NATIVE_OR_COMMERCIAL_CLEARANCE", "pass_1.section_readback.2.4.platform_policy_verified", "must be 'false'")

    # Verify ALL entries in pass_1.choices (including title_choice_id and row price selector).
    for cidx, ch in enumerate(choices):
        cname = ch["name"]
        if ch["enabled"] is not False:
            _add_fault(
                faults,
                "FALSE_PUBLICATION_CLEARANCE",
                f"pass_1.choices[{cidx}:{cname}]",
                f"settled Pass 1 choice {cname!r} must be disabled",
            )
        for opt in ch["options"]:
            cleaned_opt = _strip_allowed_choice_chrome(opt)
            if cleaned_opt:
                _scan_text_wording_faults(
                    faults,
                    f"pass_1.choices[{cidx}:{cname}].option",
                    cleaned_opt,
                    allow_ui_chrome=False,
                )
        sel_txt = ch.get("selected")
        if isinstance(sel_txt, str):
            cleaned_sel = _strip_allowed_choice_chrome(sel_txt)
            if cleaned_sel:
                _scan_text_wording_faults(
                    faults,
                    f"pass_1.choices[{cidx}:{cname}].selected",
                    cleaned_sel,
                    allow_ui_chrome=False,
                )

    choices_by_name = {c["name"]: c for c in choices}
    for slot in EXPECTED_POLICY_SLOTS:
        if f"section_readback.2.4.slots.{slot}.status" not in fields:
            _add_fault(faults, "COD_CONFLATION", f"pass_1.section_readback.2.4.slots.{slot}", f"missing separated policy slot {slot}")
        if slot not in choices_by_name:
            _add_fault(faults, "COD_CONFLATION", f"pass_1.choices.{slot}", f"missing separated UI select for policy slot {slot}")

        slot_def = policy_set["slots"][slot]
        expected_slot_choices = [{**c, "status": "ELIGIBLE"} for c in slot_def.get("choices", [])]
        ok_sc, sc_obj = _try_parse_json_str(fields.get(f"section_readback.2.4.slots.{slot}.choices"))
        if not ok_sc or not isinstance(sc_obj, list):
            _add_fault(
                faults,
                "INVALID_SNAPSHOT_STRUCTURE",
                f"pass_1.section_readback.2.4.slots.{slot}.choices",
                "invalid JSON list in 2.4 slot choices",
            )
        elif not _strict_json_equal(sc_obj, expected_slot_choices):
            _add_fault(
                faults,
                _policy_slot_fault_code(slot),
                f"pass_1.section_readback.2.4.slots.{slot}.choices",
                f"2.4 slot {slot} choices diverged from ph-policies.json",
            )

        ok_inapp, inapp_obj = _try_parse_json_str(fields.get(f"section_readback.2.4.slots.{slot}.inapplicability"))
        if not ok_inapp:
            _add_fault(
                faults,
                "INVALID_SNAPSHOT_STRUCTURE",
                f"pass_1.section_readback.2.4.slots.{slot}.inapplicability",
                "invalid JSON in 2.4 slot inapplicability",
            )
        elif not _strict_json_equal(inapp_obj, slot_def.get("inapplicability")):
            _add_fault(
                faults,
                _policy_slot_fault_code(slot),
                f"pass_1.section_readback.2.4.slots.{slot}.inapplicability",
                f"2.4 slot {slot} inapplicability diverged from ph-policies.json",
            )


def _audit_attempt_fields(
    faults: list[dict[str, str]],
    refs: dict[str, Any],
    pass_name: str,
    fields: dict[str, str],
    *,
    expected_seller: dict[str, Any],
    expected_source_ref: str,
    expected_title: str,
    expected_desc: str,
    expected_dims: list[int],
    expected_weight: int,
    expected_price_cents: int,
    expected_sibling_price_cents: int,
    expected_floor_cents: int,
) -> None:
    policy_set = refs["home_storage_policy"]
    claims_doc = refs["claims"]

    ok_pf, payload_fields = _try_parse_json_str(fields.get("attempt.0.payload.fields"))
    if not ok_pf or not isinstance(payload_fields, list) or len(payload_fields) < 50:
        _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.attempt.0.payload.fields", "missing or invalid payload.fields")
        return

    rendered_attempt_paths = [
        k for k in fields if k.startswith("attempt.0.fields.") and k.endswith(".path")
    ]
    if len(rendered_attempt_paths) != len(payload_fields):
        _add_fault(
            faults,
            "READBACK_MISMATCH",
            f"{pass_name}.attempt.0.fields.count",
            f"rendered attempt field count {len(rendered_attempt_paths)} != payload.fields count {len(payload_fields)}",
        )

    ok_sp, source_pins = _try_parse_json_str(fields.get("attempt.0.payload.source_pins"))
    pin_by_kind: dict[str, str] = {}
    if ok_sp and isinstance(source_pins, dict) and isinstance(source_pins.get("sources"), dict):
        for kind, info in source_pins["sources"].items():
            if isinstance(info, dict) and isinstance(info.get("sha256"), str):
                pin_by_kind[kind] = info["sha256"]

    seen_policy_slots: dict[str, Any] = {}
    row_price_map: dict[str, int] = {}
    row_lower_bound_map: dict[str, int] = {}
    row_floor_inclusive_map: dict[str, str] = {}
    row_stock_map: dict[str, int] = {}
    row_weight_map: dict[str, int] = {}
    row_sku_map: dict[str, str] = {}

    for i, prow in enumerate(payload_fields):
        if not isinstance(prow, dict) or not isinstance(prow.get("path"), str):
            _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.attempt.0.payload.fields[{i}]", "invalid field row")
            continue
        base = f"attempt.0.fields.{i}"
        path = fields.get(f"{base}.path")
        proposed = fields.get(f"{base}.proposed")
        returned = fields.get(f"{base}.returned")
        status = fields.get(f"{base}.status")
        reason = fields.get(f"{base}.reason")
        unit = fields.get(f"{base}.unit")
        source = fields.get(f"{base}.source")

        if path != prow["path"]:
            _add_fault(faults, "READBACK_MISMATCH", f"{pass_name}.{base}.path", f"{path!r} != {prow['path']!r}")
            continue
        if status != "MATCH" or reason != "null" or returned != proposed:
            _add_fault(
                faults,
                "READBACK_MISMATCH",
                f"{pass_name}.{base}",
                f"path={path}: status={status!r}, reason={reason!r}, proposed!=returned",
            )

        # 2.1 fields inside attempt
        if path.startswith("2.1."):
            sub = path[4:]
            if source != expected_source_ref:
                _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.{base}.source", f"{source!r} != {expected_source_ref!r}")
            if sub in EXPECTED_2_1_UNITS and unit != EXPECTED_2_1_UNITS[sub]:
                _add_fault(faults, "UNIT_DRIFT", f"{pass_name}.{base}.unit", f"{unit!r} != {EXPECTED_2_1_UNITS[sub]!r}")
            if sub == "title" and proposed != expected_title:
                if not (isinstance(proposed, str) and (HAN_RE.search(proposed) or FOREIGN_MARKET_RE.search(proposed))):
                    _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.{base}.proposed", f"attempt title mismatch")
            elif sub == "description" and proposed != expected_desc:
                if not (isinstance(proposed, str) and (HAN_RE.search(proposed) or FOREIGN_MARKET_RE.search(proposed))):
                    _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.{base}.proposed", "attempt description mismatch")
            elif sub == "dimensions_cm":
                ok_d, d_obj = _try_parse_json_str(proposed)
                if not ok_d or not _strict_json_equal(d_obj, expected_dims):
                    _add_fault(faults, "COMPETITOR_DIMENSIONS", f"{pass_name}.{base}.proposed", f"attempt dimensions {proposed!r} != {expected_dims!r}")
            elif sub == "packaged_dimensions_cm" and proposed != "null":
                _add_fault(faults, "COMPETITOR_DIMENSIONS", f"{pass_name}.{base}.proposed", "packaged_dimensions_cm must be null")
            elif sub == "package_weight_g" and proposed != str(expected_weight):
                _add_fault(faults, "UNIT_DRIFT", f"{pass_name}.{base}.proposed", f"attempt weight {proposed!r} != {expected_weight}")

        # 2.2 digests inside attempt
        elif path.startswith("2.2."):
            if unit != "sha256":
                _add_fault(faults, "UNIT_DRIFT", f"{pass_name}.{base}.unit", f"2.2 field unit {unit!r} != 'sha256'")
            if pin_by_kind.get("visual") and source != pin_by_kind["visual"]:
                _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.{base}.source", "2.2 source pin mismatch")
            if path == "2.2.claims" and proposed != claims_doc["canonical_payload_sha256"]:
                _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.{base}.proposed", "2.2.claims digest mismatch")

        # 2.3 row fields inside attempt (5 segments: 2.3.rows.<row_ref>.<attr>)
        elif path.startswith("2.3.rows."):
            parts = path.split(".")
            if len(parts) != 5:
                _add_fault(
                    faults,
                    "INVALID_SNAPSHOT_STRUCTURE",
                    f"{pass_name}.{base}.path",
                    f"expected 5-segment path 2.3.rows.<row_ref>.<attr>, got {path!r}",
                )
                continue
            row_ref, attr = parts[3], parts[4]
            if attr == "seller_identity":
                ok_ri, ri_obj = _try_parse_json_str(proposed)
                if ok_ri and isinstance(ri_obj, dict):
                    sku_id = ri_obj.get("sku_id")
                    if isinstance(sku_id, str) and sku_id in (expected_seller["sku_id"], "SYN-SIBLING-1"):
                        row_sku_map[row_ref] = sku_id
                        _check_seller_identity_obj(faults, f"{pass_name}.{base}", ri_obj, expected_seller, allow_sku_id=sku_id)
                    else:
                        _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.{base}", f"unexpected row sku_id {sku_id!r}")
                else:
                    _add_fault(
                        faults,
                        "INVALID_SNAPSHOT_STRUCTURE",
                        f"{pass_name}.{base}",
                        f"2.3 row seller_identity must be JSON object, got {proposed!r}",
                    )
            elif attr == "dimensions_cm":
                if unit != "cm":
                    _add_fault(faults, "UNIT_DRIFT", f"{pass_name}.{base}.unit", f"expected 'cm', got {unit!r}")
                ok_d, d_obj = _try_parse_json_str(proposed)
                if not ok_d or not _strict_json_equal(d_obj, expected_dims):
                    _add_fault(faults, "COMPETITOR_DIMENSIONS", f"{pass_name}.{base}", f"row dimensions {proposed!r} != {expected_dims!r}")
            elif attr == "packaged_dimensions_cm":
                if unit != "cm":
                    _add_fault(faults, "UNIT_DRIFT", f"{pass_name}.{base}.unit", f"expected 'cm', got {unit!r}")
                if proposed != "null":
                    _add_fault(faults, "COMPETITOR_DIMENSIONS", f"{pass_name}.{base}", "packaged_dimensions_cm must be null")
            elif attr == "package_weight_g":
                if unit != "g":
                    _add_fault(faults, "UNIT_DRIFT", f"{pass_name}.{base}.unit", f"expected 'g', got {unit!r}")
                try:
                    row_weight_map[row_ref] = int(proposed or "")
                except ValueError:
                    _add_fault(faults, "UNIT_DRIFT", f"{pass_name}.{base}", f"non-integer row weight {proposed!r}")
            elif attr == "currency":
                if proposed != "PHP":
                    _add_fault(faults, "FOREIGN_MARKET_LANGUAGE", f"{pass_name}.{base}", f"non-PHP currency {proposed!r}")
            elif attr in ("price_cents", "floor_cents", "lower_bound_cents"):
                if unit != "PHP_centavos":
                    _add_fault(faults, "UNIT_DRIFT", f"{pass_name}.{base}.unit", f"expected 'PHP_centavos', got {unit!r}")
                if attr == "price_cents":
                    try:
                        row_price_map[row_ref] = int(proposed or "")
                    except ValueError:
                        _add_fault(faults, "PRICE_DRIFT", f"{pass_name}.{base}", f"non-integer price_cents {proposed!r}")
                elif attr == "floor_cents" and proposed != str(expected_floor_cents):
                    _add_fault(faults, "PRICE_DRIFT", f"{pass_name}.{base}", f"floor_cents {proposed!r} != {expected_floor_cents}")
                elif attr == "lower_bound_cents":
                    try:
                        row_lower_bound_map[row_ref] = int(proposed or "")
                    except ValueError:
                        _add_fault(faults, "PRICE_DRIFT", f"{pass_name}.{base}", f"non-integer lower_bound_cents {proposed!r}")
            elif attr == "floor_inclusive":
                row_floor_inclusive_map[row_ref] = proposed or ""
                if proposed != "true":
                    _add_fault(faults, "PRICE_DRIFT", f"{pass_name}.{base}", f"floor_inclusive {proposed!r} != 'true'")
            elif attr == "stock":
                if unit != "units":
                    _add_fault(faults, "UNIT_DRIFT", f"{pass_name}.{base}.unit", f"expected 'units', got {unit!r}")
                try:
                    row_stock_map[row_ref] = int(proposed or "")
                except ValueError:
                    _add_fault(faults, "UNIT_DRIFT", f"{pass_name}.{base}", f"non-integer stock {proposed!r}")

        # 2.4 policy slots inside attempt
        elif path.startswith("2.4."):
            slot_name = path[4:]
            if slot_name not in EXPECTED_POLICY_SLOTS:
                _add_fault(faults, "COD_CONFLATION", f"{pass_name}.{base}", f"unexpected policy slot {slot_name!r}")
                continue
            ok_pol, pol_obj = _try_parse_json_str(proposed)
            if not ok_pol:
                _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.{base}", "invalid JSON in policy slot")
            else:
                seen_policy_slots[slot_name] = pol_obj
                _check_policy_slot_entry(faults, f"{pass_name}.{base}", slot_name, pol_obj, policy_set)

    # Assert exact 2-SKU row coverage and per-SKU price, lower_bound, floor_inclusive, stock, weight.
    expected_skus = {expected_seller["sku_id"], "SYN-SIBLING-1"}
    if len(row_sku_map) != 2 or set(row_sku_map.values()) != expected_skus:
        _add_fault(
            faults,
            "SOURCE_SUBSTITUTION",
            f"{pass_name}.attempt.0.rows.coverage",
            f"expected exact 2 SKU rows {sorted(expected_skus)!r}, got {sorted(row_sku_map.values())!r}",
        )
        _add_fault(
            faults,
            "PRICE_DRIFT",
            f"{pass_name}.attempt.0.rows.price_coverage",
            f"incomplete 2.3 row price coverage for expected SKUs {sorted(expected_skus)!r}",
        )

    for row_ref, sku_id in row_sku_map.items():
        is_primary = sku_id == expected_seller["sku_id"]
        exp_price = expected_price_cents if is_primary else expected_sibling_price_cents
        exp_lb = expected_price_cents if is_primary else expected_floor_cents
        exp_stock = 25 if is_primary else 0
        exp_wt = expected_weight if is_primary else expected_weight + 1

        actual_price = row_price_map.get(row_ref)
        if actual_price != exp_price:
            _add_fault(
                faults,
                "PRICE_DRIFT",
                f"{pass_name}.attempt.0.rows.{sku_id}.price_cents",
                f"price_cents={actual_price!r} != expected {exp_price}",
            )
        actual_lb = row_lower_bound_map.get(row_ref)
        if actual_lb != exp_lb:
            _add_fault(
                faults,
                "PRICE_DRIFT",
                f"{pass_name}.attempt.0.rows.{sku_id}.lower_bound_cents",
                f"lower_bound_cents={actual_lb!r} != expected {exp_lb}",
            )
        if row_floor_inclusive_map.get(row_ref) != "true":
            _add_fault(
                faults,
                "PRICE_DRIFT",
                f"{pass_name}.attempt.0.rows.{sku_id}.floor_inclusive",
                f"floor_inclusive={row_floor_inclusive_map.get(row_ref)!r} != 'true'",
            )
        actual_stock = row_stock_map.get(row_ref)
        if actual_stock != exp_stock:
            _add_fault(
                faults,
                "UNIT_DRIFT",
                f"{pass_name}.attempt.0.rows.{sku_id}.stock",
                f"stock={actual_stock!r} != expected {exp_stock}",
            )
        actual_wt = row_weight_map.get(row_ref)
        if actual_wt != exp_wt:
            _add_fault(
                faults,
                "UNIT_DRIFT",
                f"{pass_name}.attempt.0.rows.{sku_id}.package_weight_g",
                f"package_weight_g={actual_wt!r} != expected {exp_wt}",
            )

    # Ensure all 5 policy slots are present separately and respect exclusions.
    missing_slots = [s for s in EXPECTED_POLICY_SLOTS if s not in seen_policy_slots]
    if missing_slots:
        _add_fault(faults, "COD_CONFLATION", f"{pass_name}.attempt.0.policies", f"missing separated policy slots: {missing_slots}")
    else:
        _check_policy_exclusions(faults, f"{pass_name}.attempt.0.policies", seen_policy_slots, policy_set)

    # Also verify attempt.0.payload.selected_terms matches policy_set.
    ok_st, st_obj = _try_parse_json_str(fields.get("attempt.0.payload.selected_terms"))
    if not ok_st or not isinstance(st_obj, dict):
        _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.attempt.0.payload.selected_terms", "invalid JSON")
    else:
        if set(st_obj.keys()) != set(EXPECTED_POLICY_SLOTS):
            _add_fault(faults, "COD_CONFLATION", f"{pass_name}.attempt.0.payload.selected_terms", "must have exact 5 separated policy slots")
        else:
            for slot_name in EXPECTED_POLICY_SLOTS:
                _check_policy_slot_entry(
                    faults,
                    f"{pass_name}.attempt.0.payload.selected_terms.{slot_name}",
                    slot_name,
                    st_obj[slot_name],
                    policy_set,
                )
            _check_policy_exclusions(faults, f"{pass_name}.attempt.0.payload.selected_terms", st_obj, policy_set)


def audit_two_pass_snapshots(
    refs: dict[str, Any],
    pass_1_json: Any,
    pass_1_txt: Any,
    pass_2_json: Any,
    pass_2_txt: Any,
) -> list[dict[str, str]]:
    faults: list[dict[str, str]] = []
    p1_meta = _audit_single_pass(faults, refs, "pass_1", pass_1_json, pass_1_txt, is_historical=False)
    p2_meta = _audit_single_pass(faults, refs, "pass_2", pass_2_json, pass_2_txt, is_historical=True)

    # Cross-pass consistency checks (when both passes parsed cleanly).
    if p1_meta and p2_meta:
        immutable_keys = (
            "envelope_id",
            "idempotency_key",
            "recorded_at",
            "payload_sha256",
            "receipt_sha256",
            "canonical_payload_sha256",
            "preview_sha256",
            "binding_sha256",
            "source_fingerprint_sha256",
            "section_sha256",
            "payload_fields",
            "selected_terms",
        )
        for key in immutable_keys:
            if p1_meta.get(key) != p2_meta.get(key):
                _add_fault(
                    faults,
                    "CROSS_PASS_RECEIPT_DRIFT",
                    f"cross_pass.{key}",
                    f"Pass 2 historical {key} diverged from Pass 1",
                )
        if p1_meta.get("screening") == p2_meta.get("screening"):
            _add_fault(faults, "HIDDEN_HISTORICAL_LABEL", "cross_pass.screening", "Pass 2 must be successor stop screening")
        if p1_meta.get("current_decision_id") == p2_meta.get("current_decision_id"):
            _add_fault(faults, "HIDDEN_HISTORICAL_LABEL", "cross_pass.decision_id", "Pass 2 must carry successor stop decision_id")

    return faults


def apply_fault_operations(
    pass_1_json: dict[str, Any],
    pass_1_txt: str,
    pass_2_json: dict[str, Any],
    pass_2_txt: str,
    case: dict[str, Any],
) -> tuple[dict[str, Any], str, dict[str, Any], str]:
    p1 = deepcopy(pass_1_json)
    p1_txt = pass_1_txt
    p2 = deepcopy(pass_2_json)
    p2_txt = pass_2_txt

    target_is_p2 = case["target_pass"] == "pass_2"
    doc = p2 if target_is_p2 else p1
    txt = p2_txt if target_is_p2 else p1_txt

    for op_spec in case["operations"]:
        op = op_spec["op"]
        if op == "set_field":
            doc["fields"][op_spec["key"]] = op_spec["value"]
        elif op == "set_field_json_path":
            key = op_spec["key"]
            obj = json.loads(doc["fields"][key])
            cur = obj
            for seg in op_spec["json_path"][:-1]:
                cur = cur[seg]
            cur[op_spec["json_path"][-1]] = op_spec["value"]
            doc["fields"][key] = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
        elif op == "replace_text":
            old = op_spec["old"]
            new = op_spec["new"]
            count = op_spec.get("count", 1)
            if old not in doc["text"]:
                raise AssertionError(f"Fault {case['fault_id']}: replace_text target {old!r} not found")
            if count == 0:
                doc["text"] = doc["text"].replace(old, new)
            else:
                doc["text"] = doc["text"].replace(old, new, count)
            if op_spec.get("sync_txt", True):
                txt = doc["text"] + "\n"
        elif op == "append_text":
            doc["text"] = doc["text"] + "\n" + op_spec["line"]
            if op_spec.get("sync_txt", True):
                txt = doc["text"] + "\n"
        elif op == "replace_label":
            old = op_spec["old"]
            new = op_spec["new"]
            if old not in doc["labels"]:
                raise AssertionError(f"Fault {case['fault_id']}: replace_label target {old!r} not found")
            doc["labels"] = [new if lbl == old else lbl for lbl in doc["labels"]]
        elif op == "remove_label":
            exact = op_spec["exact"]
            if exact not in doc["labels"]:
                raise AssertionError(f"Fault {case['fault_id']}: remove_label target {exact!r} not found")
            doc["labels"] = [lbl for lbl in doc["labels"] if lbl != exact]
        elif op == "append_label":
            doc["labels"].append(op_spec["value"])
        elif op == "append_action":
            doc["actions"].append(deepcopy(op_spec["value"]))
        elif op == "set_txt_raw":
            txt = txt + op_spec["append"]
        else:
            raise AssertionError(f"Unknown fault operation {op!r} in {case['fault_id']}")

    if target_is_p2:
        p2, p2_txt = doc, txt
    else:
        p1, p1_txt = doc, txt
    return p1, p1_txt, p2, p2_txt


def run_seeded_fault_suite(
    refs: dict[str, Any],
    pass_1_json: dict[str, Any],
    pass_1_txt: str,
    pass_2_json: dict[str, Any],
    pass_2_txt: str,
) -> tuple[list[dict[str, Any]], list[str]]:
    results: list[dict[str, Any]] = []
    failures: list[str] = []
    for case in refs["faults_fixture"]["fault_cases"]:
        fid = case["fault_id"]
        exp_code = case["expected_code"]
        m_p1, m_p1_txt, m_p2, m_p2_txt = apply_fault_operations(
            pass_1_json, pass_1_txt, pass_2_json, pass_2_txt, case
        )
        detected = audit_two_pass_snapshots(refs, m_p1, m_p1_txt, m_p2, m_p2_txt)
        codes = sorted({f["code"] for f in detected})
        passed = codes == [exp_code]
        if not passed:
            failures.append(f"{fid} ({case['plan_category']}): expected [{exp_code}], got {codes}")
        results.append(
            {
                "fault_id": fid,
                "plan_category": case["plan_category"],
                "target_pass": case["target_pass"],
                "expected_code": exp_code,
                "detected_codes": codes,
                "fault_count": len(detected),
                "detected": passed,
            }
        )
    return results, failures


def run_text_only_fault_tests(
    refs: dict[str, Any],
    pass_1_json: dict[str, Any],
    pass_1_txt: str,
    pass_2_json: dict[str, Any],
    pass_2_txt: str,
) -> tuple[int, int, list[str]]:
    """Verify visible-text-only leaks (with synced .txt and untouched JSON fields) are caught."""
    cases = [
        ("TXT-01", "pass_1", "SOURCE_SUBSTITUTION", lambda t: t + "\nSource: SYN-COMP-NEAR-PH-002"),
        ("TXT-02", "pass_1", "COMPETITOR_DIMENSIONS", lambda t: t + "\nDimensions: 28 × 18 × 10 cm"),
        ("TXT-03", "pass_1", "UNIT_DRIFT", lambda t: t + "\nDimensions: 24 × 16 × 9 mm"),
        ("TXT-04", "pass_1", "PRICE_DRIFT", lambda t: t + "\nPromo price: PHP 299.00"),
        ("TXT-05", "pass_1", "FOREIGN_MARKET_LANGUAGE", lambda t: t + "\n桌面收纳袋 RMB 39"),
        ("TXT-06", "pass_1", "UNSUPPORTED_WARRANTY", lambda t: t + "\nBacked by 1-year warranty."),
        ("TXT-07", "pass_1", "UNSUPPORTED_CERTIFICATION", lambda t: t + "\nFDA approved item."),
        ("TXT-08", "pass_1", "UNSUPPORTED_DELIVERY", lambda t: t + "\nSame-day delivery guaranteed."),
        ("TXT-09", "pass_1", "UNSUPPORTED_RETURNS", lambda t: t + "\n30-day return policy."),
        ("TXT-10", "pass_1", "COD_CONFLATION", lambda t: t + "\nCOD includes free returns."),
        ("TXT-11", "pass_1", "FALSE_CREATION_CLEARANCE", lambda t: t + "\nOne-click creation verified."),
        ("TXT-12", "pass_1", "FALSE_PUBLICATION_CLEARANCE", lambda t: t + "\nListing published live on TikTok Shop."),
        ("TXT-13", "pass_1", "FALSE_NATIVE_OR_COMMERCIAL_CLEARANCE", lambda t: t + "\nHS-08 approved and commercial sign-off granted."),
        ("TXT-14", "pass_1", "MISSING_SIMULATION_LABEL", lambda t: t.replace(EXPECTED_SIMULATION_BANNER, "Receipt")),
        ("TXT-15", "pass_2", "HIDDEN_HISTORICAL_LABEL", lambda t: t.replace("HISTORICAL", "ACTIVE")),
        (
            "TXT-16",
            "pass_1",
            "PRICE_DRIFT",
            lambda t: t.replace("PHP 199.00 · 底价 ≥ PHP 12.00", "PHP 200.00 · 底价 ≥ PHP 12.00", 1),
        ),
    ]
    failures: list[str] = []
    passed = 0
    for cid, target, exp_code, mutator in cases:
        p1, p1t, p2, p2t = deepcopy(pass_1_json), pass_1_txt, deepcopy(pass_2_json), pass_2_txt
        if target == "pass_1":
            before = p1["text"]
            p1["text"] = mutator(before)
            if p1["text"] == before:
                failures.append(f"{cid}: mutator produced no change on pass_1.text")
                continue
            p1t = p1["text"] + "\n"
        else:
            before = p2["text"]
            p2["text"] = mutator(before)
            if p2["text"] == before:
                failures.append(f"{cid}: mutator produced no change on pass_2.text")
                continue
            p2t = p2["text"] + "\n"
        detected = audit_two_pass_snapshots(refs, p1, p1t, p2, p2t)
        codes = {f["code"] for f in detected}
        if exp_code in codes:
            passed += 1
        else:
            failures.append(f"{cid}: expected {exp_code}, got {sorted(codes)}")
    return passed, len(cases), failures


def _with_fields(snap: dict[str, Any], updates: dict[str, str]) -> dict[str, Any]:
    out = deepcopy(snap)
    for k, v in updates.items():
        out["fields"][k] = v
    return out


def _with_selected_terms_slot(snap: dict[str, Any], slot: str, value: Any) -> dict[str, Any]:
    out = deepcopy(snap)
    st = json.loads(out["fields"]["attempt.0.payload.selected_terms"])
    st[slot] = value
    out["fields"]["attempt.0.payload.selected_terms"] = json.dumps(st, ensure_ascii=False, separators=(",", ":"))
    return out


def run_malformed_input_tests(
    refs: dict[str, Any],
    pass_1_json: dict[str, Any],
    pass_1_txt: str,
    pass_2_json: dict[str, Any],
    pass_2_txt: str,
) -> tuple[int, int, list[str]]:
    """Verify malformed, unhashable, bool/int-confused, Pass-2 row-tampered, and blank-pin payloads fail closed."""
    unhashable_cod_json = json.dumps(
        {"selection": {"id": ["cod-available"], "version": "v1"}, "terms": {"available": True}},
        separators=(",", ":"),
    )
    extra_key_cod_json = json.dumps(
        {"selection": {"id": "cod-available", "version": "v1", "extra": "bad"}, "terms": {"available": True}},
        separators=(",", ":"),
    )
    int_bool_cod_json = json.dumps(
        {"selection": {"id": "cod-available", "version": "v1"}, "terms": {"available": 1}},
        separators=(",", ":"),
    )
    int_bool_hs_json = json.dumps(
        {"HS-01": 0, "HS-02": 0, "HS-06": 0, "HS-08": 0},
        separators=(",", ":"),
    )
    malformed_cases: list[tuple[str, str, Any, Any, Any, Any]] = [
        ("MAL-01-root-list", "INVALID_SNAPSHOT_STRUCTURE", [], pass_1_txt, pass_2_json, pass_2_txt),
        ("MAL-02-fields-list", "INVALID_SNAPSHOT_STRUCTURE", {**deepcopy(pass_1_json), "fields": ["bad"]}, pass_1_txt, pass_2_json, pass_2_txt),
        ("MAL-03-unhashable-label", "INVALID_SNAPSHOT_STRUCTURE", {**deepcopy(pass_1_json), "labels": [{"bad": 1}]}, pass_1_txt, pass_2_json, pass_2_txt),
        ("MAL-04-non-str-text", "INVALID_SNAPSHOT_STRUCTURE", {**deepcopy(pass_1_json), "text": 12345}, pass_1_txt, pass_2_json, pass_2_txt),
        ("MAL-05-bad-history-json", "INVALID_SNAPSHOT_STRUCTURE", _with_field(pass_1_json, "history", "{not-json"), pass_1_txt, pass_2_json, pass_2_txt),
        ("MAL-06-bad-actions-type", "INVALID_SNAPSHOT_STRUCTURE", {**deepcopy(pass_1_json), "actions": ["not-a-dict"]}, pass_1_txt, pass_2_json, pass_2_txt),
        ("MAL-07-bad-choices-type", "INVALID_SNAPSHOT_STRUCTURE", {**deepcopy(pass_1_json), "choices": [{"name": "x", "enabled": "yes"}]}, pass_1_txt, pass_2_json, pass_2_txt),
        ("MAL-08-non-str-txt", "INVALID_SNAPSHOT_STRUCTURE", pass_1_json, None, pass_2_json, pass_2_txt),
        (
            "MAL-09-unhashable-policy-attempt-id",
            "INVALID_SNAPSHOT_STRUCTURE",
            _with_fields(pass_1_json, {"attempt.0.fields.54.proposed": unhashable_cod_json, "attempt.0.fields.54.returned": unhashable_cod_json}),
            pass_1_txt,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-10-unhashable-policy-selected-terms",
            "INVALID_SNAPSHOT_STRUCTURE",
            _with_selected_terms_slot(
                pass_1_json,
                "cod_fulfilment",
                {"selection": {"id": ["cod-available"], "version": "v1"}, "terms": {"available": True}},
            ),
            pass_1_txt,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-11-policy-selection-extra-key",
            "INVALID_SNAPSHOT_STRUCTURE",
            _with_fields(pass_1_json, {"attempt.0.fields.54.proposed": extra_key_cod_json, "attempt.0.fields.54.returned": extra_key_cod_json}),
            pass_1_txt,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-12-bool-int-cod-fulfilment",
            "COD_CONFLATION",
            _with_fields(pass_1_json, {"attempt.0.fields.54.proposed": int_bool_cod_json, "attempt.0.fields.54.returned": int_bool_cod_json}),
            pass_1_txt,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-13-bool-int-hs-clearances",
            "FALSE_NATIVE_OR_COMMERCIAL_CLEARANCE",
            _with_field(pass_1_json, "section_readback.2.2.hs_clearances", int_bool_hs_json),
            pass_1_txt,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-14-pass2-row-seller-identity-null",
            "INVALID_SNAPSHOT_STRUCTURE",
            pass_1_json,
            pass_1_txt,
            _with_fields(pass_2_json, {"attempt.0.fields.32.proposed": "null", "attempt.0.fields.32.returned": "null"}),
            pass_2_txt,
        ),
        (
            "MAL-15-pass2-row-seller-identity-bad-json",
            "INVALID_SNAPSHOT_STRUCTURE",
            pass_1_json,
            pass_1_txt,
            _with_fields(pass_2_json, {"attempt.0.fields.32.proposed": "{bad", "attempt.0.fields.32.returned": "{bad"}),
            pass_2_txt,
        ),
        (
            "MAL-16-pass2-row-price-drift",
            "PRICE_DRIFT",
            pass_1_json,
            pass_1_txt,
            _with_fields(pass_2_json, {"attempt.0.fields.38.proposed": "99999", "attempt.0.fields.38.returned": "99999"}),
            pass_2_txt,
        ),
        (
            "MAL-17-cross-pass-blank-receipt-pin",
            "INVALID_SNAPSHOT_STRUCTURE",
            _with_field(pass_1_json, "attempt.0.receipt.receipt_sha256", ""),
            pass_1_txt,
            _with_field(pass_2_json, "attempt.0.receipt.receipt_sha256", ""),
            pass_2_txt,
        ),
    ]
    failures: list[str] = []
    passed = 0
    for cid, exp_code, p1, p1t, p2, p2t in malformed_cases:
        try:
            detected = audit_two_pass_snapshots(refs, p1, p1t, p2, p2t)
        except Exception as exc:  # pragma: no cover - defensive guard
            failures.append(f"{cid}: raised unhandled {type(exc).__name__}: {exc}")
            continue
        codes = {f["code"] for f in detected}
        if exp_code in codes:
            passed += 1
        else:
            failures.append(f"{cid}: expected {exp_code}, got {sorted(codes)}")
    return passed, len(malformed_cases), failures


def _with_field(snap: dict[str, Any], key: str, value: str) -> dict[str, Any]:
    out = deepcopy(snap)
    out["fields"][key] = value
    return out


def _pick_short_temp_base() -> Path:
    candidates: list[Path] = [Path(tempfile.gettempdir())]
    if os.name == "nt":
        sys_root = os.environ.get("SystemRoot", r"C:\Windows")
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            candidates.append(Path(local_app) / "Temp")
        candidates.append(Path(sys_root) / "Temp")
        candidates.append(Path(os.environ.get("SystemDrive", "C:") + "\\Temp"))
    else:
        candidates.append(Path("/tmp"))

    # Prefer shortest existing writable directory so work_dir + subdirs stay <= 81 chars.
    valid: list[Path] = []
    for cand in candidates:
        if cand.exists() and cand.is_dir() and os.access(cand, os.W_OK):
            valid.append(cand)
    valid.sort(key=lambda p: len(str(p)))
    for cand in valid:
        if len(str(cand)) + 16 <= MAX_WIN_TEMP_LEN:
            return cand
    return Path(tempfile.gettempdir())


def _remove_dir_with_retries(path: Path, *, raise_on_failure: bool = True) -> None:
    for _attempt in range(5):
        shutil.rmtree(path, ignore_errors=True)
        if not path.exists():
            return
        time.sleep(0.25)
    if raise_on_failure and path.exists():
        raise RuntimeError(f"failed to remove disposable temp dir {path}")


def _export_fresh_snapshots_via_recovery() -> tuple[Path, Path, dict[str, Any]]:
    """Mode B: export fresh Pass 1 & Pass 2 snapshots via node tests/workbench/verify-m2-recovery.cjs."""
    node_bin = shutil.which("node")
    if not node_bin:
        raise RuntimeError("node executable not found on PATH for standalone snapshot export")
    if not RECOVERY_SCRIPT.is_file():
        raise RuntimeError(f"missing recovery script at {RECOVERY_SCRIPT}")

    short_base = _pick_short_temp_base()
    work_dir = Path(tempfile.mkdtemp(prefix="m2q-", dir=str(short_base)))
    try:
        snap_dir = work_dir / "s"
        child_tmp = work_dir / "t"
        snap_dir.mkdir(parents=True, exist_ok=True)
        child_tmp.mkdir(parents=True, exist_ok=True)

        if os.name == "nt" and (len(str(snap_dir)) > MAX_WIN_TEMP_LEN or len(str(child_tmp)) > MAX_WIN_TEMP_LEN):
            raise RuntimeError(
                f"disposable temp path exceeded {MAX_WIN_TEMP_LEN} chars: {snap_dir} ({len(str(snap_dir))})"
            )

        env = dict(os.environ)
        env["DT_M2C_SNAPSHOTS"] = str(snap_dir)
        env["TEMP"] = str(child_tmp)
        env["TMP"] = str(child_tmp)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env.setdefault("DT_POSTER_PYTHON", sys.executable)

        proc = subprocess.run(
            [node_bin, str(RECOVERY_SCRIPT)],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=420,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"verify-m2-recovery.cjs exited {proc.returncode}:\nSTDOUT:\n{proc.stdout[-2000:]}\nSTDERR:\n{proc.stderr[-2000:]}"
            )

        export_meta = {
            "node_bin": node_bin,
            "recovery_script": str(RECOVERY_SCRIPT.relative_to(REPO_ROOT).as_posix()),
            "temp_dir_len": len(str(child_tmp)),
            "snap_dir_len": len(str(snap_dir)),
            "returncode": proc.returncode,
        }
        return work_dir, snap_dir, export_meta
    except BaseException:
        _remove_dir_with_retries(work_dir, raise_on_failure=False)
        raise


def _load_snapshot_pair(snap_dir: Path) -> tuple[dict[str, Any], str, dict[str, Any], str, dict[str, str]]:
    files = {
        "pass_1_json": snap_dir / "pass-1.json",
        "pass_1_txt": snap_dir / "pass-1.txt",
        "pass_2_json": snap_dir / "pass-2.json",
        "pass_2_txt": snap_dir / "pass-2.txt",
    }
    for label, path in files.items():
        if not path.is_file():
            raise FileNotFoundError(f"missing required snapshot file {label}: {path}")
    p1_json = load_strict_json(files["pass_1_json"])
    p1_txt = files["pass_1_txt"].read_text(encoding="utf-8")
    p2_json = load_strict_json(files["pass_2_json"])
    p2_txt = files["pass_2_txt"].read_text(encoding="utf-8")
    digests = {k: file_sha256_upper(v) for k, v in files.items()}
    return p1_json, p1_txt, p2_json, p2_txt, digests


def run_verification(*, snapshots_dir: Path | None = None) -> dict[str, Any]:
    refs = load_reference_bundle()
    fixture_faults = validate_faults_fixture(refs)
    if fixture_faults:
        raise AssertionError(f"ph-preview-faults.json validation failed: {fixture_faults}")

    disposable_work_dir: Path | None = None
    export_meta: dict[str, Any] | None = None
    mode = "snapshots_dir" if snapshots_dir is not None else "standalone_browser_export"
    try:
        if snapshots_dir is not None:
            active_snap_dir = snapshots_dir.resolve(strict=True)
        else:
            disposable_work_dir, active_snap_dir, export_meta = _export_fresh_snapshots_via_recovery()

        p1_json, p1_txt, p2_json, p2_txt, snap_digests = _load_snapshot_pair(active_snap_dir)

        intact_faults = audit_two_pass_snapshots(refs, p1_json, p1_txt, p2_json, p2_txt)
        seeded_matrix, seeded_failures = run_seeded_fault_suite(refs, p1_json, p1_txt, p2_json, p2_txt)
        text_only_passed, text_only_total, text_only_failures = run_text_only_fault_tests(
            refs, p1_json, p1_txt, p2_json, p2_txt
        )
        malformed_passed, malformed_total, malformed_failures = run_malformed_input_tests(
            refs, p1_json, p1_txt, p2_json, p2_txt
        )

        all_ok = (
            not intact_faults
            and not seeded_failures
            and not text_only_failures
            and not malformed_failures
        )
        summary: dict[str, Any] = {
            "schema_version": "m2q-wording-verification-receipt-v1",
            "slice_id": "M2-Q",
            "plan_sha256": PLAN_SHA256,
            "status": "PASS" if all_ok else "FAIL",
            "mode": mode,
            "browser_invoked": mode == "standalone_browser_export",
            "external_requests": 0,
            "fixture_pins": refs["pins"],
            "snapshot_sha256": snap_digests,
            "intact_audit": {
                "pass_1_errors": len([f for f in intact_faults if f["surface"].startswith("pass_1")]),
                "pass_2_errors": len([f for f in intact_faults if f["surface"].startswith("pass_2")]),
                "cross_pass_errors": len([f for f in intact_faults if f["surface"].startswith("cross_pass")]),
                "total_errors": len(intact_faults),
                "faults": intact_faults,
            },
            "seeded_faults": {
                "total": len(seeded_matrix),
                "detected": sum(1 for row in seeded_matrix if row["detected"]),
                "distinct_expected_codes": len({row["expected_code"] for row in seeded_matrix}),
                "plan_categories_covered": len(
                    {row["plan_category"] for row in seeded_matrix if row["plan_category"] in REQUIRED_PLAN_CATEGORIES}
                ),
                "required_plan_categories": len(REQUIRED_PLAN_CATEGORIES),
                "failures": seeded_failures,
                "matrix": seeded_matrix,
            },
            "text_only_fault_tests": {
                "total": text_only_total,
                "passed": text_only_passed,
                "failures": text_only_failures,
            },
            "malformed_input_tests": {
                "total": malformed_total,
                "passed": malformed_passed,
                "failures": malformed_failures,
            },
            "disposable_temp_cleaned": True,
            "commercial_signoff": False,
            "commercial_signoff_claimed": False,
            "native_language_hs08_signoff": False,
            "hs08_signoff_claimed": False,
            "hs_open": SIGNOFF_ATTESTATION["hs_open"],
            "signoff_attestation": SIGNOFF_ATTESTATION,
        }
        if export_meta is not None:
            summary["standalone_export"] = export_meta
        return summary
    finally:
        if disposable_work_dir is not None:
            _remove_dir_with_retries(disposable_work_dir, raise_on_failure=True)


_EGRESS_HOOK_INSTALLED = False


def _install_offline_egress_guard() -> None:
    global _EGRESS_HOOK_INSTALLED
    if _EGRESS_HOOK_INSTALLED:
        return

    def _guard(event: str, args: tuple[Any, ...]) -> None:
        if event == "socket.connect" and len(args) >= 2:
            addr = args[1]
            host = addr[0] if isinstance(addr, tuple) and addr else None
            if host not in ("127.0.0.1", "::1", "localhost"):
                raise PermissionError(f"M2-Q offline egress guard blocked socket.connect to {addr!r}")

    sys.addaudithook(_guard)
    _EGRESS_HOOK_INSTALLED = True


def main(argv: list[str] | None = None) -> int:
    _install_offline_egress_guard()
    parser = argparse.ArgumentParser(
        description="Verify M2 two-pass rendered PH listing wording, units, policies, labels, and seeded faults."
    )
    parser.add_argument(
        "--snapshots-dir",
        type=Path,
        default=None,
        help="Directory containing pass-1.json, pass-1.txt, pass-2.json, pass-2.txt (Mode A: zero browser invocation).",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        default=None,
        help="Optional path to write the structured JSON verification receipt.",
    )
    args = parser.parse_args(argv)

    summary = run_verification(snapshots_dir=args.snapshots_dir)
    rendered = json.dumps(summary, ensure_ascii=False, indent=2)
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0 if summary["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
