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


def _add_fault(faults: list[dict[str, str]], code: str, surface: str, detail: str) -> None:
    faults.append({"code": code, "surface": surface, "detail": detail})


def load_reference_bundle() -> dict[str, Any]:
    manifest = load_strict_json(MANIFEST_PATH)
    claims = load_strict_json(CLAIMS_PATH)
    policies = load_strict_json(POLICIES_PATH)
    seller = load_strict_json(SELLER_PATH)
    m1a_matrix = load_strict_json(M1A_MATRIX_PATH)
    faults_fixture = load_strict_json(FAULTS_PATH)

    # Verify reference fixture integrity and non-sign-off pins.
    if canonical_payload_digest(manifest) != manifest.get("canonical_payload_sha256"):
        raise AssertionError("ph-manifest.json canonical_payload_sha256 mismatch")
    if canonical_payload_digest(claims) != claims.get("canonical_payload_sha256"):
        raise AssertionError("ph-claims.json canonical_payload_sha256 mismatch")
    if claims.get("manifest_pin", {}).get("manifest_canonical_sha256") != manifest["canonical_payload_sha256"]:
        raise AssertionError("ph-claims.json manifest_pin mismatch")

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
        "pins": {
            "ph_manifest_sha256": file_sha256_upper(MANIFEST_PATH),
            "ph_claims_sha256": file_sha256_upper(CLAIMS_PATH),
            "ph_policies_sha256": file_sha256_upper(POLICIES_PATH),
            "seller_sha256": file_sha256_upper(SELLER_PATH),
            "m1a_matrix_sha256": file_sha256_upper(M1A_MATRIX_PATH),
            "ph_preview_faults_sha256": file_sha256_upper(FAULTS_PATH),
        },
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
    expected_shop = expected_seller["seller_shop"]
    for key in ("workspace_id", "site", "seller_shop", "product_id", "sku_revision"):
        val = identity.get(key)
        exp = expected_seller[key]
        if isinstance(val, bool) or val != exp:
            _add_fault(
                faults,
                "SOURCE_SUBSTITUTION",
                f"{surface}.{key}",
                f"{key}={val!r} != expected {exp!r}",
            )
    exp_sku = allow_sku_id if allow_sku_id is not None else expected_seller["sku_id"]
    if identity.get("sku_id") != exp_sku:
        _add_fault(
            faults,
            "SOURCE_SUBSTITUTION",
            f"{surface}.sku_id",
            f"sku_id={identity.get('sku_id')!r} != expected {exp_sku!r}",
        )
    if identity.get("seller_shop") != expected_shop:
        _add_fault(
            faults,
            "SOURCE_SUBSTITUTION",
            f"{surface}.seller_shop",
            f"seller_shop={identity.get('seller_shop')!r} != {expected_shop!r}",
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
        key = (sel.get("id"), sel.get("version")) if isinstance(sel, dict) else None
        if key not in choices or terms != choices[key]:
            if not any(f["code"] == "COD_CONFLATION" and f["surface"] == surface for f in faults):
                _add_fault(faults, "COD_CONFLATION", surface, f"unsupported cod_fulfilment selection/terms: {entry!r}")

    elif slot_name == "returns_policy":
        choices = {(c["id"], c["version"]): c["terms"] for c in slot_def["choices"]}
        key = (sel.get("id"), sel.get("version")) if isinstance(sel, dict) else None
        if key not in choices or terms != choices[key]:
            _add_fault(faults, "UNSUPPORTED_RETURNS", surface, f"unsupported returns_policy selection/terms: {entry!r}")

    elif slot_name == "warranty_policy":
        choices = {(c["id"], c["version"]): c["terms"] for c in slot_def["choices"]}
        key = (sel.get("id"), sel.get("version")) if isinstance(sel, dict) else None
        if key not in choices or terms != choices[key]:
            _add_fault(faults, "UNSUPPORTED_WARRANTY", surface, f"unsupported warranty_policy selection/terms: {entry!r}")

    elif slot_name == "delivery_sla":
        choices = {(c["id"], c["version"]): c["terms"] for c in slot_def["choices"]}
        key = (sel.get("id"), sel.get("version")) if isinstance(sel, dict) else None
        if key not in choices or terms != choices[key]:
            _add_fault(faults, "UNSUPPORTED_DELIVERY", surface, f"unsupported delivery_sla selection/terms: {entry!r}")

    elif slot_name == "category_certification":
        inapp = slot_def.get("inapplicability")
        expected_sel = {"inapplicability_ref": {"id": inapp["id"], "version": inapp["version"]}}
        if sel != expected_sel or terms is not None:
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
            if not isinstance(sel, dict) or sel.get("id") != rule["id"] or sel.get("version") != rule["version"]:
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
        if not ok_blk or blk_obj != [{"path": "listing", "reason": "ELIMINATE_RED_LINE"}]:
            _add_fault(faults, "HIDDEN_HISTORICAL_LABEL", f"{pass_name}.blockers", f"unexpected blockers {fields.get('blockers')!r}")
        for sec in ("2.1", "2.2", "2.3", "2.4"):
            if fields.get(f"section_readback.{sec}.missing") != EXPECTED_PASS2_MISSING_LABEL:
                _add_fault(faults, "HIDDEN_HISTORICAL_LABEL", f"{pass_name}.section_readback.{sec}.missing", "missing historical unknown banner")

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

    return {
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
            if not ok_j or obj != seller_vals["search_terms"]:
                _add_fault(faults, "SOURCE_SUBSTITUTION", f"pass_1.{base}.proposed", f"search_terms {prop!r} mismatch")
        elif exp_path == "hashtags":
            ok_j, obj = _try_parse_json_str(prop)
            if not ok_j or obj != seller_vals["hashtags"]:
                _add_fault(faults, "SOURCE_SUBSTITUTION", f"pass_1.{base}.proposed", f"hashtags {prop!r} mismatch")
        elif exp_path == "brand_status" and prop != seller_vals["brand_status"]:
            _add_fault(faults, "SOURCE_SUBSTITUTION", f"pass_1.{base}.proposed", f"brand_status {prop!r} mismatch")
        elif exp_path == "category_id" and prop != seller_vals["category_id"]:
            _add_fault(faults, "SOURCE_SUBSTITUTION", f"pass_1.{base}.proposed", f"category_id {prop!r} mismatch")
        elif exp_path == "dimensions_cm":
            ok_j, obj = _try_parse_json_str(prop)
            if not ok_j or obj != expected_dims:
                _add_fault(faults, "COMPETITOR_DIMENSIONS", f"pass_1.{base}.proposed", f"dimensions_cm {prop!r} != {expected_dims!r}")
        elif exp_path == "packaged_dimensions_cm" and prop != "null":
            _add_fault(faults, "COMPETITOR_DIMENSIONS", f"pass_1.{base}.proposed", f"packaged_dimensions_cm must be null, got {prop!r}")
        elif exp_path == "package_weight_g" and prop != str(expected_weight):
            _add_fault(faults, "UNIT_DRIFT", f"pass_1.{base}.proposed", f"package_weight_g {prop!r} != {expected_weight}")
        elif exp_path == "policy_facts":
            ok_j, obj = _try_parse_json_str(prop)
            if not ok_j or obj != {"certification": None, "cod": None, "delivery": None, "returns": None}:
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
    if not ok_gbd or gbd != {"main_images_zip_sha256": None, "long_detail_zip_sha256": None}:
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
    if not ok_hs or hs_obj != {"HS-01": False, "HS-02": False, "HS-06": False, "HS-08": False}:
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
    if (
        not ok_sp
        or not isinstance(sp_obj, dict)
        or sp_obj.get("currency") != "PHP"
        or sp_obj.get("amount_minor") != expected_price_cents
    ):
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
        if not ok_cp or cp_obj != exp_copy:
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
            if exp_mod == "support":
                _add_fault(faults, "UNSUPPORTED_WARRANTY", f"pass_1.{base}.body", f"support module body drift: {act_body!r}")
            elif exp_mod in ("delivery", "dispatch"):
                _add_fault(faults, "UNSUPPORTED_DELIVERY", f"pass_1.{base}.body", f"{exp_mod} module body drift: {act_body!r}")
            elif exp_mod == "local_returns":
                _add_fault(faults, "UNSUPPORTED_RETURNS", f"pass_1.{base}.body", f"local_returns module body drift: {act_body!r}")
            elif exp_mod == "certification":
                _add_fault(faults, "UNSUPPORTED_CERTIFICATION", f"pass_1.{base}.body", f"certification module body drift: {act_body!r}")
            elif exp_mod == "payment":
                _add_fault(faults, "COD_CONFLATION", f"pass_1.{base}.body", f"payment module body drift: {act_body!r}")
            elif exp_mod == "value":
                _add_fault(faults, "PRICE_DRIFT", f"pass_1.{base}.body", f"value module body drift: {act_body!r}")
            elif exp_mod == "spec":
                _add_fault(faults, "COMPETITOR_DIMENSIONS", f"pass_1.{base}.body", f"spec module body drift: {act_body!r}")
            else:
                _add_fault(faults, "SOURCE_SUBSTITUTION", f"pass_1.{base}.body", f"module {exp_mod} body drift: {act_body!r}")
        if exp_mod in unknown_boundaries:
            if fields.get(f"{base}.status") != "unknown":
                _add_fault(faults, "SOURCE_SUBSTITUTION", f"pass_1.{base}.status", f"unknown module {exp_mod} status changed")

    ok_clm, clm_obj = _try_parse_json_str(fields.get("section_readback.2.2.claims"))
    if not ok_clm or clm_obj != claims_doc["claims"]:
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
        if not ok_rd or rd_obj != expected_dims:
            _add_fault(faults, "COMPETITOR_DIMENSIONS", f"pass_1.{base}.dimensions_cm", f"row dimensions {fields.get(f'{base}.dimensions_cm')!r} != {expected_dims!r}")

    if "PHP 199.00 · 底价 ≥ PHP 12.00" not in labels or "PHP 12.50 · 底价 ≥ PHP 12.00" not in labels:
        _add_fault(faults, "PRICE_DRIFT", "pass_1.2.3.labels", "expected PHP 199.00 and PHP 12.50 price/floor labels missing")

    # --- Section 2.4 Service Terms & Choices ---
    if fields.get("section_readback.2.4.execution_authorized") != "false":
        _add_fault(faults, "FALSE_PUBLICATION_CLEARANCE", "pass_1.section_readback.2.4.execution_authorized", "must be 'false'")
    if fields.get("section_readback.2.4.platform_policy_verified") != "false":
        _add_fault(faults, "FALSE_NATIVE_OR_COMMERCIAL_CLEARANCE", "pass_1.section_readback.2.4.platform_policy_verified", "must be 'false'")

    choices_by_name = {c["name"]: c for c in choices}
    for slot in EXPECTED_POLICY_SLOTS:
        if f"section_readback.2.4.slots.{slot}.status" not in fields:
            _add_fault(faults, "COD_CONFLATION", f"pass_1.section_readback.2.4.slots.{slot}", f"missing separated policy slot {slot}")
        ch = choices_by_name.get(slot)
        if not ch:
            _add_fault(faults, "COD_CONFLATION", f"pass_1.choices.{slot}", f"missing separated UI select for policy slot {slot}")
            continue
        if ch["enabled"]:
            _add_fault(faults, "FALSE_PUBLICATION_CLEARANCE", f"pass_1.choices.{slot}", "settled Pass 1 policy choice must be disabled")
        for opt in ch["options"]:
            cleaned_opt = _strip_allowed_choice_chrome(opt)
            if cleaned_opt:
                _scan_text_wording_faults(faults, f"pass_1.choices.{slot}.option", cleaned_opt, allow_ui_chrome=False)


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
                if not ok_d or d_obj != expected_dims:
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

        # 2.3 row fields inside attempt
        elif path.startswith("2.3.rows."):
            parts = path.split(".")
            if len(parts) == 4:
                row_ref, attr = parts[2], parts[3]
                if attr == "seller_identity":
                    ok_ri, ri_obj = _try_parse_json_str(proposed)
                    if ok_ri and isinstance(ri_obj, dict):
                        sku_id = ri_obj.get("sku_id")
                        if sku_id in (expected_seller["sku_id"], "SYN-SIBLING-1"):
                            row_sku_map[row_ref] = sku_id
                            _check_seller_identity_obj(faults, f"{pass_name}.{base}", ri_obj, expected_seller, allow_sku_id=sku_id)
                        else:
                            _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.{base}", f"unexpected row sku_id {sku_id!r}")
                elif attr == "dimensions_cm":
                    if unit != "cm":
                        _add_fault(faults, "UNIT_DRIFT", f"{pass_name}.{base}.unit", f"expected 'cm', got {unit!r}")
                    ok_d, d_obj = _try_parse_json_str(proposed)
                    if not ok_d or d_obj != expected_dims:
                        _add_fault(faults, "COMPETITOR_DIMENSIONS", f"{pass_name}.{base}", f"row dimensions {proposed!r} != {expected_dims!r}")
                elif attr == "packaged_dimensions_cm":
                    if unit != "cm":
                        _add_fault(faults, "UNIT_DRIFT", f"{pass_name}.{base}.unit", f"expected 'cm', got {unit!r}")
                    if proposed != "null":
                        _add_fault(faults, "COMPETITOR_DIMENSIONS", f"{pass_name}.{base}", "packaged_dimensions_cm must be null")
                elif attr == "package_weight_g":
                    if unit != "g":
                        _add_fault(faults, "UNIT_DRIFT", f"{pass_name}.{base}.unit", f"expected 'g', got {unit!r}")
                    if proposed not in (str(expected_weight), str(expected_weight + 1)):
                        _add_fault(faults, "UNIT_DRIFT", f"{pass_name}.{base}", f"unexpected row weight {proposed!r}")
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
                elif attr == "stock":
                    if unit != "units":
                        _add_fault(faults, "UNIT_DRIFT", f"{pass_name}.{base}.unit", f"expected 'units', got {unit!r}")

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

    # Check row prices against expected primary & sibling SKU prices.
    for row_ref, sku_id in row_sku_map.items():
        actual_price = row_price_map.get(row_ref)
        exp_price = expected_price_cents if sku_id == expected_seller["sku_id"] else expected_sibling_price_cents
        if actual_price != exp_price:
            _add_fault(
                faults,
                "PRICE_DRIFT",
                f"{pass_name}.attempt.0.rows.{sku_id}.price_cents",
                f"price_cents={actual_price!r} != expected {exp_price}",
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
) -> tuple[int, list[str]]:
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
    ]
    failures: list[str] = []
    passed = 0
    for cid, target, exp_code, mutator in cases:
        p1, p1t, p2, p2t = deepcopy(pass_1_json), pass_1_txt, deepcopy(pass_2_json), pass_2_txt
        if target == "pass_1":
            p1["text"] = mutator(p1["text"])
            p1t = p1["text"] + "\n"
        else:
            p2["text"] = mutator(p2["text"])
            p2t = p2["text"] + "\n"
        detected = audit_two_pass_snapshots(refs, p1, p1t, p2, p2t)
        codes = {f["code"] for f in detected}
        if exp_code in codes:
            passed += 1
        else:
            failures.append(f"{cid}: expected {exp_code}, got {sorted(codes)}")
    return passed, failures


def run_malformed_input_tests(
    refs: dict[str, Any],
    pass_1_json: dict[str, Any],
    pass_1_txt: str,
    pass_2_json: dict[str, Any],
    pass_2_txt: str,
) -> tuple[int, list[str]]:
    """Verify malformed / unhashable snapshot payloads fail closed without unhandled exceptions."""
    malformed_cases: list[tuple[str, Any, Any, Any, Any]] = [
        ("MAL-01-root-list", [], pass_1_txt, pass_2_json, pass_2_txt),
        ("MAL-02-fields-list", {**deepcopy(pass_1_json), "fields": ["bad"]}, pass_1_txt, pass_2_json, pass_2_txt),
        ("MAL-03-unhashable-label", {**deepcopy(pass_1_json), "labels": [{"bad": 1}]}, pass_1_txt, pass_2_json, pass_2_txt),
        ("MAL-04-non-str-text", {**deepcopy(pass_1_json), "text": 12345}, pass_1_txt, pass_2_json, pass_2_txt),
        ("MAL-05-bad-history-json", _with_field(pass_1_json, "history", "{not-json"), pass_1_txt, pass_2_json, pass_2_txt),
        ("MAL-06-bad-actions-type", {**deepcopy(pass_1_json), "actions": ["not-a-dict"]}, pass_1_txt, pass_2_json, pass_2_txt),
        ("MAL-07-bad-choices-type", {**deepcopy(pass_1_json), "choices": [{"name": "x", "enabled": "yes"}]}, pass_1_txt, pass_2_json, pass_2_txt),
        ("MAL-08-non-str-txt", pass_1_json, None, pass_2_json, pass_2_txt),
    ]
    failures: list[str] = []
    passed = 0
    for cid, p1, p1t, p2, p2t in malformed_cases:
        try:
            detected = audit_two_pass_snapshots(refs, p1, p1t, p2, p2t)
        except Exception as exc:  # pragma: no cover - defensive guard
            failures.append(f"{cid}: raised unhandled {type(exc).__name__}: {exc}")
            continue
        codes = {f["code"] for f in detected}
        if "INVALID_SNAPSHOT_STRUCTURE" in codes:
            passed += 1
        else:
            failures.append(f"{cid}: expected INVALID_SNAPSHOT_STRUCTURE, got {sorted(codes)}")
    return passed, failures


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


def _export_fresh_snapshots_via_recovery() -> tuple[Path, Path, dict[str, Any]]:
    """Mode B: export fresh Pass 1 & Pass 2 snapshots via node tests/workbench/verify-m2-recovery.cjs."""
    node_bin = shutil.which("node")
    if not node_bin:
        raise RuntimeError("node executable not found on PATH for standalone snapshot export")
    if not RECOVERY_SCRIPT.is_file():
        raise RuntimeError(f"missing recovery script at {RECOVERY_SCRIPT}")

    short_base = _pick_short_temp_base()
    work_dir = Path(tempfile.mkdtemp(prefix="m2q-", dir=str(short_base)))
    snap_dir = work_dir / "s"
    child_tmp = work_dir / "t"
    snap_dir.mkdir(parents=True, exist_ok=True)
    child_tmp.mkdir(parents=True, exist_ok=True)

    if os.name == "nt" and (len(str(snap_dir)) > MAX_WIN_TEMP_LEN or len(str(child_tmp)) > MAX_WIN_TEMP_LEN):
        shutil.rmtree(work_dir, ignore_errors=True)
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
        shutil.rmtree(work_dir, ignore_errors=True)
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
        text_only_passed, text_only_failures = run_text_only_fault_tests(refs, p1_json, p1_txt, p2_json, p2_txt)
        malformed_passed, malformed_failures = run_malformed_input_tests(refs, p1_json, p1_txt, p2_json, p2_txt)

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
                "total": 15,
                "passed": text_only_passed,
                "failures": text_only_failures,
            },
            "malformed_input_tests": {
                "total": 8,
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
            for _attempt in range(5):
                shutil.rmtree(disposable_work_dir, ignore_errors=True)
                if not disposable_work_dir.exists():
                    break
                time.sleep(0.25)
            if disposable_work_dir.exists():
                raise RuntimeError(f"failed to remove disposable temp dir {disposable_work_dir}")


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
