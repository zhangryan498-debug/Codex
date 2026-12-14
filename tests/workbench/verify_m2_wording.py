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
import contextlib
from copy import deepcopy
from datetime import datetime, timedelta
import difflib
import hashlib
import io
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
EXPECTED_2_1_TYPED_UNITS: dict[str, str | None] = {
    k: (None if v == "null" else v) for k, v in EXPECTED_2_1_UNITS.items()
}
EXPECTED_SECTION_SOURCE_KEYS: dict[str, tuple[tuple[str, str], ...]] = {
    "2.1": (("seller_source", "seller"),),
    "2.2": (("seller_source", "seller"), ("floor_source", "floor"), ("visual_source", "visual")),
    "2.3": (("seller_source", "seller"), ("floor_source", "floor")),
    "2.4": (("policy_source", "policy"),),
}

EXPECTED_SECTIONS = ("2.1", "2.2", "2.3", "2.4")
EXPECTED_SOURCE_KINDS = frozenset({"seller", "floor", "visual", "policy"})
EXPECTED_AXES = [
    {"name": "Color", "values": ["Color 0", "Color 1"]},
    {"name": "Size", "values": ["Small", "Large"]},
]
EXPECTED_VARIANT_ATTRS: tuple[tuple[str, str | None, str], ...] = (
    ("seller_identity", None, "seller"),
    ("axis_values", None, "seller"),
    ("package_weight_g", "g", "seller"),
    ("dimensions_cm", "cm", "seller"),
    ("packaged_dimensions_cm", "cm", "seller"),
    ("currency", None, "floor"),
    ("price_cents", "PHP_centavos", "floor"),
    ("floor_cents", "PHP_centavos", "floor"),
    ("floor_inclusive", None, "floor"),
    ("lower_bound_cents", "PHP_centavos", "floor"),
    ("stock", "units", "seller"),
)
ATTEMPT_FIELD_SUBKEYS = ("path", "proposed", "reason", "returned", "source", "status", "unit")
EXPECTED_PASS1_TOP_KEYS = frozenset({
    "binding",
    "blockers",
    "can_reuse",
    "current_decision_id",
    "drafts",
    "eligible",
    "fresh",
    "history",
    "loop_product_id",
    "preview_sha256",
    "reason",
    "revision_history",
    "screening",
    "screening_state",
    "seller_identity",
    "source_pins",
    "system_block",
    "workspace_id",
})
EXPECTED_PASS2_TOP_KEYS = EXPECTED_PASS1_TOP_KEYS - {"source_pins"}
EXPECTED_2_1_TOP_KEYS = frozenset({
    "binding_sha256",
    "seller_source",
    "source_fingerprint_sha256",
    "status",
    "title_choice_id",
    "title_choices",
})
EXPECTED_2_1_FIELD_SUBKEYS = frozenset({
    "path",
    "proposed",
    "reason",
    "returned",
    "source_ref",
    "status",
    "unit",
})
EXPECTED_2_2_EXTRA_TOP_KEYS = frozenset({
    "binding_sha256",
    "claims",
    "claims_sha256",
    "delivery_positions",
    "floor_source",
    "manifest_sha256",
    "product_description",
    "selected_sku_price",
    "seller_identity",
    "seller_source",
    "source_fingerprint_sha256",
    "title",
    "visual_source",
})
EXPECTED_2_3_TOP_KEYS = frozenset({
    "axes",
    "binding_sha256",
    "floor_source",
    "seller_source",
    "source_fingerprint_sha256",
    "status",
})
EXPECTED_2_3_ROW_KEYS = frozenset({
    "axis_values",
    "currency",
    "dimensions_cm",
    "floor_cents",
    "floor_evidence_sha256",
    "floor_inclusive",
    "floor_source_sha256",
    "lower_bound_cents",
    "package_weight_g",
    "packaged_dimensions_cm",
    "price_cents",
    "price_choices_cents",
    "row_ref",
    "selected_m1_sku",
    "seller_identity",
    "seller_source_sha256",
    "simulation_only_sibling",
    "status",
    "stock",
})
EXPECTED_2_3_ROW_FIELD_ORDER: tuple[str, ...] = (
    "seller_identity",
    "axis_values",
    "package_weight_g",
    "dimensions_cm",
    "packaged_dimensions_cm",
    "stock",
    "price_cents",
    "selected_m1_sku",
    "simulation_only_sibling",
    "floor_cents",
    "floor_inclusive",
    "lower_bound_cents",
    "floor_evidence_sha256",
    "row_ref",
    "currency",
    "price_choices_cents",
    "status",
    "seller_source_sha256",
    "floor_source_sha256",
)
EXPECTED_2_4_TOP_KEYS = frozenset({
    "binding_sha256",
    "execution_authorized",
    "platform_policy_verified",
    "policy",
    "policy_source",
    "source_fingerprint_sha256",
    "status",
})
EXPECTED_2_4_SLOT_KEYS = frozenset({"choices", "inapplicability", "selection", "status"})
EXPECTED_POLICY_SLOT_LABELS: tuple[tuple[str, str], ...] = (
    ("cod_fulfilment", "货到付款"),
    ("returns_policy", "退货"),
    ("warranty_policy", "保修"),
    ("delivery_sla", "配送时效"),
    ("category_certification", "类目认证"),
)
EXPECTED_SECTION_TITLES: tuple[tuple[str, str], ...] = (
    ("2.1", "商品信息"),
    ("2.2", "图片与详情规格"),
    ("2.3", "规格、价格与库存"),
    ("2.4", "服务条款"),
)
OFFLINE_FLAGS: dict[str, Any] = {
    "mode": "offline",
    "simulated_only": True,
    "receipt_kind": "SIMULATED_OFFLINE_DRY_RUN_RECEIPT",
    "listing_publish_allowed": False,
    "execution_authorized": False,
    "provider_called": False,
    "model_called": False,
    "native_review_verified": False,
    "platform_policy_verified": False,
    "provider_api_mapping": None,
    "provider_dom_mapping": None,
}
BINDING_KEYS = frozenset({
    "workspace_id",
    "loop_product_id",
    "screening",
    "decision_id",
    "decision_revision",
    "decision_sha256",
    "source_task_ids",
    "result_sha256",
    "mapping_revision",
    "dossier_version",
    "draft_task_id",
    "draft_sha256",
    "seller_source_sha256",
    "seller_identity",
    "draft_state",
    "state",
    "reuse_allowed",
})
PAYLOAD_KEYS = frozenset({
    "binding",
    "source_pins",
    "preview_sha256",
    "edits",
    "policy_selections",
    "selected_terms",
    "idempotency_key",
    "section_sha256",
    "fields",
})
ENVELOPE_KEYS = frozenset(OFFLINE_FLAGS.keys()) | {
    "schema_version",
    "envelope_id",
    "payload_sha256",
    "recorded_at",
    "payload",
}
RECEIPT_KEYS = frozenset(OFFLINE_FLAGS.keys()) | {
    "schema_version",
    "envelope",
    "completion",
    "outcome",
    "fields",
    "receipt_sha256",
}
HISTORY_ITEM_KEYS = frozenset({
    "envelope_id",
    "idempotency_key",
    "recorded_at",
    "payload_sha256",
    "outcome",
    "receipt",
    "created",
    "lifecycle_state",
    "reuse_allowed",
})
REVISION_HISTORY_ITEM_KEYS = frozenset({
    "decision_id",
    "decision_revision",
    "actor_choice",
    "system_block",
    "recorded_at",
    "screening",
})
EXPECTED_24_POLICY_KEYS = frozenset({
    "id",
    "version",
    "source_sha256",
    "site",
    "shop",
    "category",
    "observed_at",
    "valid_until",
    "policy_source_kind",
    "policy_authority_role",
})
EXPECTED_FLOOR_EVIDENCE_KEYS = frozenset({
    "authority_sha256",
    "packet_sha256",
    "input_sha256",
    "calculation_sha256",
})
IDEMPOTENCY_KEY_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")
SKU_STOCK_LABEL_RE = re.compile(r"([A-Z0-9_-]+) · VALID · 库存 (\d+)")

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
HEX64_RE = re.compile(r"[0-9a-f]{64}")
HEX32_RE = re.compile(r"[0-9a-f]{32}")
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


def _backend_encode(data: Any) -> bytes:
    """Match workflow_lead_weekly.encode canonical JSON byte serialization."""
    return (
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n"
    ).encode("utf-8")


def _backend_hash(data: Any) -> str:
    """Match workflow_m2_simulation._hash / workflow_m2_journal._sha."""
    return hashlib.sha256(_backend_encode(data)).hexdigest()


def _is_valid_backend_timestamp(value: Any) -> bool:
    """Match workflow_m2_simulation.validate_envelope + workflow_live_rehearsal.stamp (+08:00 ISO-8601)."""
    if type(value) is not str or len(value) > 40:
        return False
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return False
    if parsed.utcoffset() != timedelta(hours=8):
        return False
    return parsed.isoformat() == value


def _is_valid_source_pin_entry(entry: Any, expected_kind: str) -> bool:
    return (
        isinstance(entry, dict)
        and set(entry.keys()) == {"kind", "revision", "sha256"}
        and entry.get("kind") == expected_kind
        and type(entry.get("revision")) is int
        and entry["revision"] >= 1
        and type(entry.get("sha256")) is str
        and HEX64_RE.fullmatch(entry["sha256"]) is not None
    )


def _display_encode(value: Any) -> str:
    """Match web/app.js facts() / verify-m2-recovery.cjs L232 string rendering."""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _display_field_matches(raw_val: Any, expected: Any) -> bool:
    """Compare a rendered string field against its pinned manifest value without key-order false positives."""
    if type(raw_val) is not str:
        return False
    if expected is None:
        return raw_val == "null"
    if type(expected) is bool:
        return raw_val == ("true" if expected else "false")
    if type(expected) is int:
        return raw_val == str(expected)
    if isinstance(expected, str):
        return raw_val == expected
    ok_j, parsed_j = _try_parse_json_str(raw_val)
    return ok_j and _strict_json_equal(parsed_j, expected)


def _surface_has_fault(faults: list[dict[str, str]], *prefixes: str) -> bool:
    for f in faults:
        surf = f["surface"]
        for pref in prefixes:
            if surf == pref or surf.startswith(pref + "."):
                return True
    return False


def _text_triggers_wording_fault(text: str, *, allow_ui_chrome: bool = False) -> bool:
    probe: list[dict[str, str]] = []
    _scan_text_wording_faults(probe, "probe", text, allow_ui_chrome=allow_ui_chrome)
    return bool(probe)


def _offline_flag_fault_code(flag: str) -> str:
    if flag in ("simulated_only", "receipt_kind"):
        return "MISSING_SIMULATION_LABEL"
    if flag in ("native_review_verified", "platform_policy_verified"):
        return "FALSE_NATIVE_OR_COMMERCIAL_CLEARANCE"
    return "FALSE_PUBLICATION_CLEARANCE"


def _field_key_positional_fault_code(full_key: str, fields: dict[str, str]) -> str:
    if full_key.startswith("attempt.0.fields."):
        parts = full_key.split(".")
        if len(parts) >= 4:
            path = fields.get(f"attempt.0.fields.{parts[3]}.path", "")
            if path.startswith("2.4."):
                return _policy_slot_fault_code(path[4:])
            if path.endswith((".price_cents", ".floor_cents", ".lower_bound_cents", ".floor_inclusive")):
                return "PRICE_DRIFT"
            if path.endswith((".dimensions_cm", ".packaged_dimensions_cm")):
                return "COMPETITOR_DIMENSIONS"
            if path.endswith((".package_weight_g", ".stock")) or full_key.endswith(".unit"):
                return "UNIT_DRIFT"
            if path in ("2.1.title", "2.1.description", "2.1.search_terms", "2.1.hashtags", "2.1.brand_status", "2.1.category_id", "2.1.required_attributes", "2.1.policy_facts"):
                return "SOURCE_SUBSTITUTION"
        return "READBACK_MISMATCH"
    if full_key.startswith("attempt.0.receipt.") or full_key.startswith("attempt.0.payload.") or full_key in (
        "attempt.0.envelope_id",
        "attempt.0.idempotency_key",
        "attempt.0.recorded_at",
        "attempt.0.payload_sha256",
        "history",
    ):
        return "CROSS_PASS_RECEIPT_DRIFT"
    if full_key.startswith("section_readback.2.1.fields."):
        parts = full_key.split(".")
        if len(parts) >= 5:
            path = fields.get(f"section_readback.2.1.fields.{parts[4]}.path", "")
            if full_key.endswith(".unit") or path == "package_weight_g":
                return "UNIT_DRIFT"
            if path in ("dimensions_cm", "packaged_dimensions_cm"):
                return "COMPETITOR_DIMENSIONS"
        return "SOURCE_SUBSTITUTION"
    if full_key.startswith("section_readback.2.2.modules."):
        parts = full_key.split(".")
        if len(parts) >= 5:
            mod = fields.get(f"section_readback.2.2.modules.{parts[4]}.module", "")
            if full_key.endswith(".body"):
                return _module_body_fault_code(mod)
        return "SOURCE_SUBSTITUTION"
    if full_key.startswith("section_readback.2.3.rows."):
        if full_key.endswith((".price_cents", ".floor_cents", ".lower_bound_cents", ".floor_inclusive", ".price_choices_cents")):
            return "PRICE_DRIFT"
        if full_key.endswith((".stock", ".package_weight_g")):
            return "UNIT_DRIFT"
        if full_key.endswith((".dimensions_cm", ".packaged_dimensions_cm")):
            return "COMPETITOR_DIMENSIONS"
        return "SOURCE_SUBSTITUTION"
    if full_key.startswith("section_readback.2.4.slots."):
        parts = full_key.split(".")
        if len(parts) >= 4:
            return _policy_slot_fault_code(parts[3])
    return "READBACK_MISMATCH"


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
    return any(pat.fullmatch(stripped) for pat in ALLOWED_UI_CHROME_PATTERNS)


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
    has_exact_keys = set(entry.keys()) == {"selection", "terms"}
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
        if not has_exact_keys or key not in choices or not _strict_json_equal(terms, choices[key]):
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
        if not has_exact_keys or key not in choices or not _strict_json_equal(terms, choices[key]):
            _add_fault(
                faults,
                _policy_slot_fault_code(slot_name),
                surface,
                f"unsupported {slot_name} selection/terms: {entry!r}",
            )

    elif slot_name == "category_certification":
        inapp = slot_def.get("inapplicability")
        expected_sel = {"inapplicability_ref": {"id": inapp["id"], "version": inapp["version"]}}
        if not has_exact_keys or "terms" not in entry or entry["terms"] is not None or not _strict_json_equal(sel, expected_sel):
            _add_fault(
                faults,
                "UNSUPPORTED_CERTIFICATION",
                surface,
                f"category_certification must use verified HOME_STORAGE inapplicability {expected_sel!r} with explicit null terms, got {entry!r}",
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


def _check_source_pins_obj(
    faults: list[dict[str, str]],
    surface: str,
    source_pins: Any,
    binding: dict[str, Any] | None,
) -> dict[str, str]:
    """Validate source_pins per workflow_m2_simulation._check_source_pins and return kind->sha256 map."""
    if not isinstance(source_pins, dict) or set(source_pins.keys()) != {
        "binding_sha256",
        "fingerprint_sha256",
        "sources",
        "revisions",
    }:
        _add_fault(
            faults,
            "INVALID_SNAPSHOT_STRUCTURE",
            surface,
            f"source_pins must be a dict with exact keys binding_sha256/fingerprint_sha256/sources/revisions, got {type(source_pins).__name__}",
        )
        return {}
    sources = source_pins["sources"]
    revisions = source_pins["revisions"]
    if not isinstance(sources, dict) or set(sources.keys()) != EXPECTED_SOURCE_KINDS:
        _add_fault(
            faults,
            "INVALID_SNAPSHOT_STRUCTURE",
            f"{surface}.sources",
            f"source_pins.sources must contain exact 4 kinds {sorted(EXPECTED_SOURCE_KINDS)!r}",
        )
        return {}
    for kind in sorted(EXPECTED_SOURCE_KINDS):
        s_pin = sources.get(kind)
        if not _is_valid_source_pin_entry(s_pin, kind):
            _add_fault(
                faults,
                "INVALID_SNAPSHOT_STRUCTURE",
                f"{surface}.sources.{kind}",
                f"invalid source pin entry for {kind!r}: {s_pin!r}",
            )
            return {}
    if not isinstance(revisions, list) or not revisions:
        _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{surface}.revisions", "source_pins.revisions must be non-empty list")
        return {}

    order: list[tuple[str, int]] = []
    latest: dict[str, Any] = {}
    for idx, pin in enumerate(revisions):
        if (
            not isinstance(pin, dict)
            or set(pin.keys()) != {"kind", "revision", "sha256"}
            or type(pin["kind"]) is not str
            or pin["kind"] not in EXPECTED_SOURCE_KINDS
            or type(pin["revision"]) is not int
            or pin["revision"] < 1
            or type(pin["sha256"]) is not str
            or HEX64_RE.fullmatch(pin["sha256"]) is None
        ):
            _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{surface}.revisions[{idx}]", f"invalid revision pin {pin!r}")
            return {}
        order.append((pin["kind"], pin["revision"]))
        latest[pin["kind"]] = pin

    if order != sorted(set(order)) or not _strict_json_equal(latest, sources):
        _add_fault(
            faults,
            "CROSS_PASS_RECEIPT_DRIFT",
            f"{surface}.revisions",
            "source_pins.revisions ordering/latest does not match source_pins.sources",
        )

    b_sha = source_pins["binding_sha256"]
    fp_sha = source_pins["fingerprint_sha256"]
    if type(b_sha) is not str or HEX64_RE.fullmatch(b_sha) is None:
        _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{surface}.binding_sha256", f"invalid binding_sha256 {b_sha!r}")
    elif isinstance(binding, dict):
        immutable = {k: v for k, v in binding.items() if k not in {"draft_state", "reuse_allowed"}}
        exp_b_sha = _backend_hash(immutable)
        if b_sha != exp_b_sha:
            _add_fault(
                faults,
                "CROSS_PASS_RECEIPT_DRIFT",
                f"{surface}.binding_sha256",
                f"binding_sha256 {b_sha} != canonical {exp_b_sha}",
            )

    if type(fp_sha) is not str or HEX64_RE.fullmatch(fp_sha) is None:
        _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{surface}.fingerprint_sha256", f"invalid fingerprint_sha256 {fp_sha!r}")
    else:
        exp_fp_sha = _backend_hash({k: v for k, v in source_pins.items() if k != "fingerprint_sha256"})
        if fp_sha != exp_fp_sha:
            _add_fault(
                faults,
                "CROSS_PASS_RECEIPT_DRIFT",
                f"{surface}.fingerprint_sha256",
                f"fingerprint_sha256 {fp_sha} != canonical {exp_fp_sha}",
            )

    return {kind: sources[kind]["sha256"] for kind in EXPECTED_SOURCE_KINDS}


def _check_section_sha256_map(
    faults: list[dict[str, str]],
    surface: str,
    val: Any,
) -> dict[str, str] | None:
    if not isinstance(val, dict) or set(val.keys()) != set(EXPECTED_SECTIONS):
        _add_fault(
            faults,
            "INVALID_SNAPSHOT_STRUCTURE",
            surface,
            f"section_sha256 must be a 4-section map {list(EXPECTED_SECTIONS)!r}, got {val!r}",
        )
        return None
    for sec in EXPECTED_SECTIONS:
        digest = val.get(sec)
        if type(digest) is not str or HEX64_RE.fullmatch(digest) is None:
            _add_fault(
                faults,
                "INVALID_SNAPSHOT_STRUCTURE",
                f"{surface}.{sec}",
                f"section_sha256[{sec!r}] must be 64-char hex, got {digest!r}",
            )
            return None
    return val


def _audit_history_and_pins(
    faults: list[dict[str, str]],
    pass_name: str,
    fields: dict[str, str],
    expected_seller: dict[str, Any],
    *,
    is_historical: bool,
) -> dict[str, Any] | None:
    """Validate history[0], receipt, envelope, canonical hashes, derived envelope_id, and displayed attempt pins."""
    ok_hist, hist_obj = _try_parse_json_str(fields.get("history"))
    if not ok_hist or not isinstance(hist_obj, list) or len(hist_obj) != 1 or not isinstance(hist_obj[0], dict):
        _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.history", "history must contain 1 attempt object")
        return None

    h0 = hist_obj[0]
    if set(h0.keys()) != HISTORY_ITEM_KEYS:
        _add_fault(
            faults,
            "INVALID_SNAPSHOT_STRUCTURE",
            f"{pass_name}.history[0]",
            f"history[0] keys mismatch: {sorted(h0.keys())!r}",
        )
        return None

    exp_life = "HISTORICAL" if is_historical else "CURRENT"
    exp_reuse = not is_historical
    if h0.get("lifecycle_state") != exp_life or h0.get("reuse_allowed") is not exp_reuse:
        code = "HIDDEN_HISTORICAL_LABEL" if is_historical else "INVALID_SNAPSHOT_STRUCTURE"
        _add_fault(faults, code, f"{pass_name}.history[0].lifecycle", "unexpected lifecycle/reuse in history[0]")
    if h0.get("outcome") != "SIMULATED_DRY_RUN_ACCEPTED":
        _add_fault(faults, "READBACK_MISMATCH", f"{pass_name}.history[0].outcome", f"unexpected outcome {h0.get('outcome')!r}")
    if type(h0.get("created")) is not bool:
        _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.history[0].created", "created must be bool")
    elif is_historical and h0.get("created") is not False:
        _add_fault(
            faults,
            "READBACK_MISMATCH",
            f"{pass_name}.history[0].created",
            "historical inspection history[0].created must be False",
        )

    hrec = h0.get("receipt")
    if not isinstance(hrec, dict) or set(hrec.keys()) != RECEIPT_KEYS:
        _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.history[0].receipt", "missing or malformed receipt dict")
        return None

    if hrec.get("schema_version") != "m2-listing-receipt-v1":
        _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.history[0].receipt.schema_version", f"unexpected {hrec.get('schema_version')!r}")
    for flag, expected_val in OFFLINE_FLAGS.items():
        if not _strict_json_equal(hrec.get(flag), expected_val):
            _add_fault(
                faults,
                _offline_flag_fault_code(flag),
                f"{pass_name}.history[0].receipt.{flag}",
                f"expected {expected_val!r}, got {hrec.get(flag)!r}",
            )
    if hrec.get("completion") != "complete" or hrec.get("outcome") != "SIMULATED_DRY_RUN_ACCEPTED":
        _add_fault(faults, "READBACK_MISMATCH", f"{pass_name}.history[0].receipt.outcome", "receipt must be complete/SIMULATED_DRY_RUN_ACCEPTED")

    henv = hrec.get("envelope")
    if not isinstance(henv, dict) or set(henv.keys()) != ENVELOPE_KEYS:
        _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.history[0].receipt.envelope", "missing or malformed envelope dict")
        return None
    if henv.get("schema_version") != "m2-listing-envelope-v1":
        _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.history[0].receipt.envelope.schema_version", f"unexpected {henv.get('schema_version')!r}")
    for flag, expected_val in OFFLINE_FLAGS.items():
        if not _strict_json_equal(henv.get(flag), expected_val):
            _add_fault(
                faults,
                _offline_flag_fault_code(flag),
                f"{pass_name}.history[0].receipt.envelope.{flag}",
                f"expected {expected_val!r}, got {henv.get(flag)!r}",
            )

    hpay = henv.get("payload")
    if not isinstance(hpay, dict) or set(hpay.keys()) != PAYLOAD_KEYS:
        _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.history[0].receipt.envelope.payload", "missing or malformed payload dict")
        return None

    hbind = hpay.get("binding")
    if not isinstance(hbind, dict) or set(hbind.keys()) != BINDING_KEYS:
        _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.history[0].payload.binding", "malformed payload binding")
    else:
        if (
            type(hbind.get("screening")) is not str
            or HEX32_RE.fullmatch(hbind["screening"]) is None
            or type(hbind.get("decision_id")) is not str
            or HEX32_RE.fullmatch(hbind["decision_id"]) is None
            or hbind.get("draft_state") != "CURRENT"
            or hbind.get("state") != "LOCAL_SYNTHETIC_DRAFT"
            or hbind.get("reuse_allowed") is not True
        ):
            _add_fault(faults, "CROSS_PASS_RECEIPT_DRIFT", f"{pass_name}.history[0].payload.binding", "invalid binding lifecycle/id fields")
        _check_seller_identity_obj(faults, f"{pass_name}.history[0].payload.binding.seller_identity", hbind.get("seller_identity"), expected_seller)

    _check_source_pins_obj(
        faults,
        f"{pass_name}.history[0].payload.source_pins",
        hpay.get("source_pins"),
        hbind if isinstance(hbind, dict) else None,
    )
    hsec = _check_section_sha256_map(faults, f"{pass_name}.history[0].payload.section_sha256", hpay.get("section_sha256"))

    h_ikey = hpay.get("idempotency_key")
    if type(h_ikey) is not str or IDEMPOTENCY_KEY_RE.fullmatch(h_ikey) is None:
        _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.history[0].payload.idempotency_key", f"invalid idempotency_key {h_ikey!r}")
    if h0.get("idempotency_key") != h_ikey:
        _add_fault(faults, "CROSS_PASS_RECEIPT_DRIFT", f"{pass_name}.history[0].idempotency_key", "history[0].idempotency_key diverges from payload.idempotency_key")
    h_rec_at = henv.get("recorded_at")
    if not _is_valid_backend_timestamp(h_rec_at):
        _add_fault(
            faults,
            "INVALID_SNAPSHOT_STRUCTURE",
            f"{pass_name}.history[0].receipt.envelope.recorded_at",
            f"envelope.recorded_at must be canonical +08:00 ISO-8601 timestamp, got {h_rec_at!r}",
        )
    if not _is_valid_backend_timestamp(h0.get("recorded_at")):
        _add_fault(
            faults,
            "INVALID_SNAPSHOT_STRUCTURE",
            f"{pass_name}.history[0].recorded_at.format",
            f"history[0].recorded_at must be canonical +08:00 ISO-8601 timestamp, got {h0.get('recorded_at')!r}",
        )
    elif h0.get("recorded_at") != h_rec_at:
        _add_fault(faults, "CROSS_PASS_RECEIPT_DRIFT", f"{pass_name}.history[0].recorded_at", "recorded_at mismatch between history[0] and envelope")
    if type(henv.get("envelope_id")) is not str or HEX32_RE.fullmatch(henv["envelope_id"]) is None:
        _add_fault(
            faults,
            "INVALID_SNAPSHOT_STRUCTURE",
            f"{pass_name}.history[0].receipt.envelope.envelope_id.format",
            f"envelope.envelope_id must be 32-char lowercase hex, got {henv.get('envelope_id')!r}",
        )
    if type(h0.get("envelope_id")) is not str or HEX32_RE.fullmatch(h0["envelope_id"]) is None:
        _add_fault(
            faults,
            "INVALID_SNAPSHOT_STRUCTURE",
            f"{pass_name}.history[0].envelope_id.format",
            f"history[0].envelope_id must be 32-char lowercase hex, got {h0.get('envelope_id')!r}",
        )

    try:
        exp_preview_sha = _backend_hash({"binding": hpay["binding"], "source_pins": hpay["source_pins"]})
        if hpay.get("preview_sha256") != exp_preview_sha:
            _add_fault(
                faults,
                "CROSS_PASS_RECEIPT_DRIFT",
                f"{pass_name}.history[0].payload.preview_sha256",
                f"preview_sha256 {hpay.get('preview_sha256')!r} != canonical {exp_preview_sha!r}",
            )

        exp_env_payload_sha = _backend_hash(hpay)
        if henv.get("payload_sha256") != exp_env_payload_sha:
            _add_fault(
                faults,
                "CROSS_PASS_RECEIPT_DRIFT",
                f"{pass_name}.history[0].receipt.envelope.payload_sha256",
                f"envelope payload_sha256 {henv.get('payload_sha256')!r} != canonical {exp_env_payload_sha!r}",
            )

        exp_envelope_id = _backend_hash([exp_env_payload_sha, h_rec_at])[:32]
        if henv.get("envelope_id") != exp_envelope_id:
            _add_fault(
                faults,
                "CROSS_PASS_RECEIPT_DRIFT",
                f"{pass_name}.history[0].receipt.envelope.envelope_id",
                f"envelope.envelope_id {henv.get('envelope_id')!r} != derived {exp_envelope_id!r}",
            )
        if h0.get("envelope_id") != henv.get("envelope_id"):
            _add_fault(
                faults,
                "CROSS_PASS_RECEIPT_DRIFT",
                f"{pass_name}.history[0].envelope_id",
                f"history[0].envelope_id {h0.get('envelope_id')!r} != envelope.envelope_id {henv.get('envelope_id')!r}",
            )

        if hsec is not None:
            exp_journal_fp = _backend_hash([
                hpay["binding"],
                hpay["preview_sha256"],
                hpay["source_pins"],
                hpay["edits"],
                hpay["policy_selections"],
                hpay["selected_terms"],
                [hsec[sec] for sec in EXPECTED_SECTIONS],
                hpay["fields"],
            ])
            if h0.get("payload_sha256") != exp_journal_fp:
                _add_fault(
                    faults,
                    "CROSS_PASS_RECEIPT_DRIFT",
                    f"{pass_name}.history[0].payload_sha256",
                    f"journal payload_sha256 {h0.get('payload_sha256')!r} != canonical {exp_journal_fp!r}",
                )
            if h0.get("payload_sha256") == henv.get("payload_sha256"):
                _add_fault(
                    faults,
                    "CROSS_PASS_RECEIPT_DRIFT",
                    f"{pass_name}.history[0].payload_sha256.distinct",
                    "journal payload_sha256 must remain distinct from canonical envelope payload_sha256",
                )

        exp_receipt_sha = _backend_hash({k: v for k, v in hrec.items() if k != "receipt_sha256"})
        if hrec.get("receipt_sha256") != exp_receipt_sha:
            _add_fault(
                faults,
                "CROSS_PASS_RECEIPT_DRIFT",
                f"{pass_name}.history[0].receipt.receipt_sha256",
                f"receipt_sha256 {hrec.get('receipt_sha256')!r} != canonical {exp_receipt_sha!r}",
            )
    except (TypeError, ValueError, KeyError) as exc:
        _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.history[0].hashes", f"failed canonical hash verification: {exc}")

    # Cross-check displayed attempt.0.*, attempt.0.receipt.*, and attempt.0.payload.* against history[0] (web/app.js L3507-3524).
    if is_historical and fields.get("attempt.0.created") != "false":
        _add_fault(
            faults,
            "READBACK_MISMATCH",
            f"{pass_name}.attempt.0.created",
            f"historical inspection attempt.0.created must be 'false', got {fields.get('attempt.0.created')!r}",
        )
    for key in ("envelope_id", "idempotency_key", "recorded_at", "payload_sha256", "outcome", "created", "lifecycle_state", "reuse_allowed"):
        fkey = f"attempt.0.{key}"
        expected_rendered = _display_encode(h0[key])
        if fields.get(fkey) != expected_rendered:
            if not _surface_has_fault(faults, f"{pass_name}.{fkey}", f"{pass_name}.attempt.0.lifecycle"):
                code = "HIDDEN_HISTORICAL_LABEL" if (is_historical and key in ("lifecycle_state", "reuse_allowed")) else "CROSS_PASS_RECEIPT_DRIFT"
                _add_fault(
                    faults,
                    code,
                    f"{pass_name}.{fkey}.history_parity",
                    f"{fkey}={fields.get(fkey)!r} != history[0].{key} ({expected_rendered!r})",
                )

    sp_obj = hpay.get("source_pins") if isinstance(hpay.get("source_pins"), dict) else {}
    expected_receipt_rendered: dict[str, Any] = {
        "completion": hrec["completion"],
        "outcome": hrec["outcome"],
        "schema_version": hrec["schema_version"],
        "receipt_sha256": hrec["receipt_sha256"],
        "canonical_payload_sha256": henv["payload_sha256"],
        "preview_sha256": hpay["preview_sha256"],
        "binding_sha256": sp_obj.get("binding_sha256"),
        "source_fingerprint_sha256": sp_obj.get("fingerprint_sha256"),
        **{flag: hrec[flag] for flag in OFFLINE_FLAGS},
    }
    for rkey, rval in expected_receipt_rendered.items():
        fkey = f"attempt.0.receipt.{rkey}"
        exp_str = _display_encode(rval)
        if fields.get(fkey) != exp_str:
            if not _surface_has_fault(faults, f"{pass_name}.{fkey}"):
                _add_fault(
                    faults,
                    "CROSS_PASS_RECEIPT_DRIFT",
                    f"{pass_name}.{fkey}.history_parity",
                    f"{fkey}={fields.get(fkey)!r} != history receipt value {exp_str!r}",
                )

    ok_rsec, rsec_obj = _try_parse_json_str(fields.get("attempt.0.receipt.section_sha256"))
    if not ok_rsec:
        _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.attempt.0.receipt.section_sha256", "invalid JSON")
    else:
        valid_rsec = _check_section_sha256_map(faults, f"{pass_name}.attempt.0.receipt.section_sha256", rsec_obj)
        if valid_rsec is not None and hsec is not None and not _strict_json_equal(valid_rsec, hsec):
            _add_fault(
                faults,
                "CROSS_PASS_RECEIPT_DRIFT",
                f"{pass_name}.attempt.0.receipt.section_sha256.history_parity",
                "attempt.0.receipt.section_sha256 diverges from history envelope payload section_sha256",
            )

    for pkey in ("binding", "edits", "fields", "idempotency_key", "policy_selections", "preview_sha256", "section_sha256", "selected_terms", "source_pins"):
        fkey = f"attempt.0.payload.{pkey}"
        raw_val = fields.get(fkey)
        if pkey in ("idempotency_key", "preview_sha256"):
            if raw_val != hpay.get(pkey):
                _add_fault(
                    faults,
                    "CROSS_PASS_RECEIPT_DRIFT",
                    f"{pass_name}.{fkey}.history_parity",
                    f"{fkey}={raw_val!r} != history payload {hpay.get(pkey)!r}",
                )
        else:
            ok_p, parsed_p = _try_parse_json_str(raw_val)
            if not ok_p:
                _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.{fkey}", f"invalid JSON in {fkey}")
            else:
                if pkey == "source_pins":
                    _check_source_pins_obj(faults, f"{pass_name}.{fkey}", parsed_p, hbind if isinstance(hbind, dict) else None)
                elif pkey == "section_sha256":
                    _check_section_sha256_map(faults, f"{pass_name}.{fkey}", parsed_p)
                if not _strict_json_equal(parsed_p, hpay.get(pkey)):
                    if not _surface_has_fault(faults, f"{pass_name}.{fkey}"):
                        _add_fault(
                            faults,
                            "CROSS_PASS_RECEIPT_DRIFT",
                            f"{pass_name}.{fkey}.history_parity",
                            f"{fkey} diverges from history[0].receipt.envelope.payload.{pkey}",
                        )

    if not is_historical and isinstance(hbind, dict):
        if fields.get("preview_sha256") != hpay.get("preview_sha256"):
            _add_fault(faults, "CROSS_PASS_RECEIPT_DRIFT", f"{pass_name}.preview_sha256", "top-level preview_sha256 diverges from history payload")
        if fields.get("screening") != hbind.get("screening"):
            _add_fault(faults, "CROSS_PASS_RECEIPT_DRIFT", f"{pass_name}.screening", "top-level screening diverges from history binding")
        if fields.get("current_decision_id") != hbind.get("decision_id"):
            _add_fault(faults, "CROSS_PASS_RECEIPT_DRIFT", f"{pass_name}.current_decision_id", "top-level current_decision_id diverges from history binding")
        ok_tb, tb_obj = _try_parse_json_str(fields.get("binding"))
        if not ok_tb or not _strict_json_equal(tb_obj, hbind):
            _add_fault(faults, "CROSS_PASS_RECEIPT_DRIFT", f"{pass_name}.binding", "top-level binding diverges from history payload binding")
        ok_tsp, tsp_obj = _try_parse_json_str(fields.get("source_pins"))
        if not ok_tsp or not _strict_json_equal(tsp_obj, hpay.get("source_pins")):
            _add_fault(faults, "CROSS_PASS_RECEIPT_DRIFT", f"{pass_name}.source_pins", "top-level source_pins diverges from history payload source_pins")

    return h0


def _expected_rendered_field_keys(manifest: dict[str, Any], *, is_historical: bool) -> set[str]:
    """Derive the exact expected rendered fields key set for Pass 1 (1,049 keys) or Pass 2 (471 keys)."""
    attempt_receipt_keys = set(OFFLINE_FLAGS.keys()) | {
        "binding_sha256",
        "canonical_payload_sha256",
        "completion",
        "outcome",
        "preview_sha256",
        "receipt_sha256",
        "schema_version",
        "section_sha256",
        "source_fingerprint_sha256",
    }
    expected: set[str] = (
        {f"attempt.0.{k}" for k in (HISTORY_ITEM_KEYS - {"receipt"})}
        | {f"attempt.0.receipt.{k}" for k in attempt_receipt_keys}
        | {f"attempt.0.payload.{k}" for k in PAYLOAD_KEYS}
        | {f"attempt.0.fields.{i}.{sub}" for i in range(59) for sub in ATTEMPT_FIELD_SUBKEYS}
    )
    if is_historical:
        expected |= set(EXPECTED_PASS2_TOP_KEYS)
        expected |= {f"section_readback.{sec}.missing" for sec in EXPECTED_SECTIONS}
        return expected

    expected |= set(EXPECTED_PASS1_TOP_KEYS)
    expected |= {f"section_readback.2.1.{k}" for k in EXPECTED_2_1_TOP_KEYS}
    expected |= {
        f"section_readback.2.1.fields.{i}.{sub}"
        for i in range(len(EXPECTED_2_1_PATHS))
        for sub in EXPECTED_2_1_FIELD_SUBKEYS
    }
    s22_top_keys = (
        set(manifest["creation_proof"].keys())
        | set(manifest["governance_and_rights"].keys())
        | set(EXPECTED_2_2_EXTRA_TOP_KEYS)
    )
    expected |= {f"section_readback.2.2.{k}" for k in s22_top_keys}
    expected |= {f"section_readback.2.2.cover.{k}" for k in manifest["main_images"]["cover"].keys()}
    expected |= {
        f"section_readback.2.2.slots.{i}.{k}"
        for i, slot_obj in enumerate(manifest["main_images"]["slots"])
        for k in slot_obj.keys()
    }
    expected |= {
        f"section_readback.2.2.modules.{i}.{k}"
        for i, mod_obj in enumerate(manifest["long_detail"]["modules"])
        for k in mod_obj.keys()
    }
    expected |= {f"section_readback.2.3.{k}" for k in EXPECTED_2_3_TOP_KEYS}
    expected |= {
        f"section_readback.2.3.rows.{ridx}.{k}"
        for ridx in range(2)
        for k in EXPECTED_2_3_ROW_KEYS
    }
    expected |= {f"section_readback.2.4.{k}" for k in EXPECTED_2_4_TOP_KEYS}
    expected |= {
        f"section_readback.2.4.slots.{slot}.{k}"
        for slot in EXPECTED_POLICY_SLOTS
        for k in EXPECTED_2_4_SLOT_KEYS
    }
    return expected


def _audit_rendered_field_key_set(
    faults: list[dict[str, str]],
    pass_name: str,
    fields: dict[str, str],
    manifest: dict[str, Any],
    *,
    is_historical: bool,
) -> None:
    """Enforce exact rendered field key sets across all sections, top-level, and attempt keys."""
    expected_keys = _expected_rendered_field_keys(manifest, is_historical=is_historical)
    actual_keys = set(fields.keys())
    extra_keys = sorted(actual_keys - expected_keys)
    missing_keys = sorted(expected_keys - actual_keys)
    if extra_keys:
        _add_fault(
            faults,
            "INVALID_SNAPSHOT_STRUCTURE",
            f"{pass_name}.fields.extra_keys",
            f"unexpected extra rendered field keys ({len(extra_keys)}): {extra_keys[:10]!r}",
        )
    if missing_keys:
        _add_fault(
            faults,
            "INVALID_SNAPSHOT_STRUCTURE",
            f"{pass_name}.fields.missing_keys",
            f"missing required rendered field keys ({len(missing_keys)}): {missing_keys[:10]!r}",
        )


def _build_expected_ordered_labels(
    refs: dict[str, Any],
    expected_seller: dict[str, Any],
    expected_59_paths: list[str] | None,
    *,
    is_historical: bool,
) -> list[tuple[str, str, str, tuple[str, ...]]]:
    """Build the exact expected ordered label list (text, fault_code, group_tag, suppress_surfaces)."""
    receipt_entries: list[tuple[str, str, str, tuple[str, ...]]] = []
    if expected_59_paths is not None and len(expected_59_paths) == 59:
        receipt_entries = [
            (f"{p} · MATCH", "READBACK_MISMATCH", f"receipt.{i}", ())
            for i, p in enumerate(expected_59_paths)
        ]

    if is_historical:
        entries: list[tuple[str, str, str, tuple[str, ...]]] = [
            (EXPECTED_PASS2_READONLY_LABEL, "HIDDEN_HISTORICAL_LABEL", "p2.readonly", ("pass_2.historical_label",)),
            ("listing · ELIMINATE_RED_LINE", "HIDDEN_HISTORICAL_LABEL", "p2.blocker", ()),
        ]
        for sec, zh_sec in EXPECTED_SECTION_TITLES:
            entries.append((f"{sec} · {zh_sec}", "HIDDEN_HISTORICAL_LABEL", f"p2.sec.{sec}", ()))
            entries.append((EXPECTED_PASS2_MISSING_LABEL, "HIDDEN_HISTORICAL_LABEL", f"p2.missing.{sec}", ()))
        entries.extend([
            ("历史记录 · 只读，不可复用", "HIDDEN_HISTORICAL_LABEL", "p2.history_hdr", ()),
            ("当前范围与来源", "READBACK_MISMATCH", "p2.scope_hdr", ()),
            ("2.5 · 离线模拟", "MISSING_SIMULATION_LABEL", "p2.sec.2.5", ()),
            (EXPECTED_OFFLINE_DISCLAIMER, "MISSING_SIMULATION_LABEL", "p2.disclaimer", ("pass_2.offline_disclaimer",)),
            (EXPECTED_PASS2_HISTORY_ONLY_LABEL, "HIDDEN_HISTORICAL_LABEL", "p2.history_only", ("pass_2.historical_label",)),
            (EXPECTED_SIMULATION_BANNER, "MISSING_SIMULATION_LABEL", "p2.sim_banner", ("pass_2.simulation_banner",)),
            (EXPECTED_PASS2_HISTORICAL_LABEL, "HIDDEN_HISTORICAL_LABEL", "p2.historical", ("pass_2.historical_label",)),
            ("提交内容与来源", "READBACK_MISMATCH", "p2.payload_hdr", ()),
        ])
        entries.extend(receipt_entries)
        return entries

    manifest = refs["manifest"]
    entries = [
        ("", "INVALID_SNAPSHOT_STRUCTURE", "p1.status", ()),
        ("2.1 · 商品信息", "READBACK_MISMATCH", "p1.sec.2.1", ()),
    ]
    for i, exp_path in enumerate(EXPECTED_2_1_PATHS):
        entries.append((f"{exp_path} · VALID", "READBACK_MISMATCH", f"p1.2.1.fields.{i}", ()))
    entries.extend([
        ("字段来源与卖家选项", "READBACK_MISMATCH", "p1.2.1.meta", ()),
        ("2.2 · 图片与详情规格", "FALSE_CREATION_CLEARANCE", "p1.sec.2.2", ()),
        (EXPECTED_SPEC_ONLY_LABEL, "FALSE_CREATION_CLEARANCE", "p1.2.2.spec_label", ("pass_1.2.2.spec_label",)),
        (
            f"P01 封面 · {manifest['main_images']['cover']['asset_mode']}",
            "FALSE_CREATION_CLEARANCE",
            "p1.2.2.cover",
            (),
        ),
    ])
    for i, slot_obj in enumerate(manifest["main_images"]["slots"]):
        entries.append((f"{slot_obj['slot']} · {slot_obj['asset_mode']}", "FALSE_CREATION_CLEARANCE", f"p1.2.2.slots.{i}", ()))
    for i, mod_obj in enumerate(manifest["long_detail"]["modules"]):
        entries.append((f"{mod_obj['module']} · {mod_obj['asset_mode']}", "FALSE_CREATION_CLEARANCE", f"p1.2.2.modules.{i}", ()))
    entries.extend([
        ("生成、权利与交付记录", "FALSE_CREATION_CLEARANCE", "p1.2.2.meta", ()),
        ("2.3 · 规格、价格与库存", "READBACK_MISMATCH", "p1.sec.2.3", ()),
        (f"{expected_seller['sku_id']} · VALID · 库存 25", "UNIT_DRIFT", "p1.2.3.row0.stock", (f"pass_1.labels.stock.{expected_seller['sku_id']}",)),
        ("PHP 199.00 · 底价 ≥ PHP 12.00", "PRICE_DRIFT", "p1.2.3.row0.price", (f"pass_1.labels.price.{expected_seller['sku_id']}",)),
        ("规格与价格依据", "READBACK_MISMATCH", "p1.2.3.row0.meta", ()),
        ("SYN-SIBLING-1 · VALID · 库存 0", "UNIT_DRIFT", "p1.2.3.row1.stock", ("pass_1.labels.stock.SYN-SIBLING-1",)),
        ("PHP 12.50 · 底价 ≥ PHP 12.00", "PRICE_DRIFT", "p1.2.3.row1.price", ("pass_1.labels.price.SYN-SIBLING-1",)),
        ("规格与价格依据", "READBACK_MISMATCH", "p1.2.3.row1.meta", ()),
        ("2.4 · 服务条款", "READBACK_MISMATCH", "p1.sec.2.4", ()),
    ])
    for slot, zh_lbl in EXPECTED_POLICY_SLOT_LABELS:
        entries.append((f"{zh_lbl} · SELECTION_REQUIRED", "READBACK_MISMATCH", f"p1.2.4.{slot}", ()))
    entries.extend([
        ("条款来源与适用范围", "READBACK_MISMATCH", "p1.2.4.meta", ()),
        ("历史记录 · 只读，不可复用", "READBACK_MISMATCH", "p1.history_hdr", ()),
        ("当前范围与来源", "READBACK_MISMATCH", "p1.scope_hdr", ()),
        ("2.5 · 离线模拟", "MISSING_SIMULATION_LABEL", "p1.sec.2.5", ()),
        (EXPECTED_OFFLINE_DISCLAIMER, "MISSING_SIMULATION_LABEL", "p1.disclaimer", ("pass_1.offline_disclaimer",)),
        (EXPECTED_PASS1_ACCEPTED_BANNER, "MISSING_SIMULATION_LABEL", "p1.accepted_banner", ("pass_1.accepted_banner",)),
        (EXPECTED_SIMULATION_BANNER, "MISSING_SIMULATION_LABEL", "p1.sim_banner", ("pass_1.simulation_banner",)),
        ("SIMULATED_DRY_RUN_ACCEPTED", "READBACK_MISMATCH", "p1.outcome", ()),
        ("提交内容与来源", "READBACK_MISMATCH", "p1.payload_hdr", ()),
    ])
    entries.extend(receipt_entries)
    return entries


def _audit_ordered_card_headings(
    faults: list[dict[str, str]],
    pass_name: str,
    labels: list[str],
    expected_entries: list[tuple[str, str, str, tuple[str, ...]]],
) -> None:
    """Bind ordered card/details headings in labels[] to their exact expected records."""
    if not expected_entries:
        return
    expected_texts = [e[0] for e in expected_entries]
    matcher = difflib.SequenceMatcher(None, expected_texts, labels, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        if tag in ("replace", "delete"):
            for i in range(i1, i2):
                exp_txt, code, grp, suppress = expected_entries[i]
                if suppress and _surface_has_fault(faults, *suppress):
                    continue
                act_slice = labels[j1:j2]
                _add_fault(
                    faults,
                    code,
                    f"{pass_name}.labels.heading.{grp}",
                    f"ordered label[{i}] mismatch: expected {exp_txt!r}, got {act_slice!r}",
                )
        elif tag == "insert":
            extra_items = labels[j1:j2]
            anchor_idx = min(i1, len(expected_entries) - 1)
            anchor_code = expected_entries[anchor_idx][1]
            if any(("supplied_local_static_sample" in x or "specification_only" in x) for x in extra_items):
                ins_code = "FALSE_CREATION_CLEARANCE"
            elif anchor_code in ("FALSE_CREATION_CLEARANCE", "READBACK_MISMATCH", "HIDDEN_HISTORICAL_LABEL", "MISSING_SIMULATION_LABEL"):
                ins_code = anchor_code
            else:
                ins_code = "INVALID_SNAPSHOT_STRUCTURE"
            _add_fault(
                faults,
                ins_code,
                f"{pass_name}.labels.heading.extra[{j1}:{j2}]",
                f"unexpected or duplicated heading(s) in labels at [{j1}:{j2}]: {extra_items!r}",
            )


def _build_expected_text_gaps(
    refs: dict[str, Any],
    expected_seller: dict[str, Any],
    expected_59_paths: list[str] | None,
    *,
    is_historical: bool,
    expected_price_cents: int,
    expected_sibling_price_cents: int,
    expected_floor_cents: int,
    primary_row_ref: str = "",
) -> dict[str, tuple[list[str], str, tuple[str, ...]]]:
    """Build exact expected non-empty visible-text line sequences preceding each field boundary."""
    gaps: dict[str, tuple[list[str], str, tuple[str, ...]]] = {}
    if is_historical:
        gaps["section_readback.2.1.missing"] = (
            [ALLOWED_ENABLED_ACTION_NAME, EXPECTED_PASS2_READONLY_LABEL, "listing · ELIMINATE_RED_LINE"],
            "HIDDEN_HISTORICAL_LABEL",
            ("pass_2.historical_label",),
        )
        gaps["section_readback.2.2.missing"] = ([], "HIDDEN_HISTORICAL_LABEL", ())
        gaps["section_readback.2.3.missing"] = ([], "HIDDEN_HISTORICAL_LABEL", ())
        gaps["section_readback.2.4.missing"] = ([], "HIDDEN_HISTORICAL_LABEL", ())
        gaps["revision_history"] = (["历史记录 · 只读，不可复用"], "HIDDEN_HISTORICAL_LABEL", ())
        gaps["workspace_id"] = (["当前范围与来源"], "READBACK_MISMATCH", ())
        gaps["attempt.0.envelope_id"] = (
            [
                "2.5 · 离线模拟",
                EXPECTED_OFFLINE_DISCLAIMER,
                EXPECTED_PASS2_HISTORY_ONLY_LABEL,
                EXPECTED_SIMULATION_BANNER,
                EXPECTED_PASS2_HISTORICAL_LABEL,
            ],
            "HIDDEN_HISTORICAL_LABEL",
            ("pass_2.offline_disclaimer", "pass_2.simulation_banner", "pass_2.historical_label"),
        )
        gaps["attempt.0.payload.binding"] = (["提交内容与来源"], "READBACK_MISMATCH", ())
    else:
        manifest = refs["manifest"]
        seller_vals = refs["seller"]["values"]
        policy_set = refs["home_storage_policy"]
        sku0 = expected_seller["sku_id"]
        price0_str = f"PHP {expected_price_cents / 100:.2f}"
        price1_str = f"PHP {expected_sibling_price_cents / 100:.2f}"
        floor_str = f"PHP {expected_floor_cents / 100:.2f}"

        gaps["section_readback.2.1.fields.0.path"] = (
            [ALLOWED_ENABLED_ACTION_NAME, "2.1 · 商品信息", f"{EXPECTED_2_1_PATHS[0]} · VALID"],
            "READBACK_MISMATCH",
            (),
        )
        gaps["section_readback.2.1.fields.1.path"] = (
            ["卖家标题", "沿用原标题", str(seller_vals["title_terms"][0]), f"{EXPECTED_2_1_PATHS[1]} · VALID"],
            "READBACK_MISMATCH",
            ("pass_1.text.choices.title_choice_id",),
        )
        for i in range(2, len(EXPECTED_2_1_PATHS)):
            gaps[f"section_readback.2.1.fields.{i}.path"] = (
                [f"{EXPECTED_2_1_PATHS[i]} · VALID"],
                "READBACK_MISMATCH",
                (),
            )
        gaps["section_readback.2.1.status"] = (["字段来源与卖家选项"], "READBACK_MISMATCH", ())
        gaps["section_readback.2.2.cover.asset_mode"] = (
            [
                "2.2 · 图片与详情规格",
                EXPECTED_SPEC_ONLY_LABEL,
                f"P01 封面 · {manifest['main_images']['cover']['asset_mode']}",
            ],
            "FALSE_CREATION_CLEARANCE",
            ("pass_1.2.2.spec_label",),
        )
        for i, slot_obj in enumerate(manifest["main_images"]["slots"]):
            gaps[f"section_readback.2.2.slots.{i}.asset_mode"] = (
                [f"{slot_obj['slot']} · {slot_obj['asset_mode']}"],
                "FALSE_CREATION_CLEARANCE",
                (),
            )
        for i, mod_obj in enumerate(manifest["long_detail"]["modules"]):
            gaps[f"section_readback.2.2.modules.{i}.asset_mode"] = (
                [f"{mod_obj['module']} · {mod_obj['asset_mode']}"],
                "FALSE_CREATION_CLEARANCE",
                (),
            )
        gaps["section_readback.2.2.actual_angles_verified"] = (
            ["生成、权利与交付记录"],
            "FALSE_CREATION_CLEARANCE",
            (),
        )
        gaps["section_readback.2.3.status"] = (["2.3 · 规格、价格与库存"], "READBACK_MISMATCH", ())
        row0_suppress = [f"pass_1.text.2.3.price.{sku0}", f"pass_1.text.2.3.stock.{sku0}"]
        if primary_row_ref:
            row0_suppress.append(f"pass_1.text.choices.{primary_row_ref}")
        gaps["section_readback.2.3.rows.0.seller_identity"] = (
            [
                f"{sku0} · VALID · 库存 25",
                f"{price0_str} · 底价 ≥ {floor_str}",
                f"{sku0} 价格",
                f"沿用 {price0_str}",
                "PHP 200.00",
                "规格与价格依据",
            ],
            "PRICE_DRIFT",
            tuple(row0_suppress),
        )
        gaps["section_readback.2.3.rows.1.seller_identity"] = (
            [
                "SYN-SIBLING-1 · VALID · 库存 0",
                f"{price1_str} · 底价 ≥ {floor_str}",
                "规格与价格依据",
            ],
            "PRICE_DRIFT",
            ("pass_1.text.2.3.price.SYN-SIBLING-1", "pass_1.text.2.3.stock.SYN-SIBLING-1"),
        )
        for s_idx, (slot, zh_lbl) in enumerate(EXPECTED_POLICY_SLOT_LABELS):
            slot_def = policy_set["slots"][slot]
            exp_opts = ["请选择"]
            for c in slot_def.get("choices", []):
                exp_opts.append(f"{c['id']} · {_display_encode(c['terms'])}")
            inapp_def = slot_def.get("inapplicability")
            if inapp_def is not None:
                exp_opts.append(f"有依据不适用 · {inapp_def['reason']}")
            seq: list[str] = ["2.4 · 服务条款"] if s_idx == 0 else []
            seq.extend([f"{zh_lbl} · SELECTION_REQUIRED", zh_lbl, *exp_opts])
            gaps[f"section_readback.2.4.slots.{slot}.choices"] = (
                seq,
                "READBACK_MISMATCH",
                (f"pass_1.text.choices.{slot}", f"pass_1.text.heading.2.4.{slot}"),
            )
        gaps["section_readback.2.4.status"] = (["条款来源与适用范围"], "READBACK_MISMATCH", ())
        gaps["revision_history"] = (["历史记录 · 只读，不可复用"], "READBACK_MISMATCH", ())
        gaps["workspace_id"] = (["当前范围与来源"], "READBACK_MISMATCH", ())
        gaps["attempt.0.envelope_id"] = (
            [
                "核对修改",
                "撤销本地修改",
                "2.5 · 离线模拟",
                EXPECTED_OFFLINE_DISCLAIMER,
                EXPECTED_PASS1_ACCEPTED_BANNER,
                EXPECTED_SIMULATION_BANNER,
                "SIMULATED_DRY_RUN_ACCEPTED",
            ],
            "MISSING_SIMULATION_LABEL",
            ("pass_1.offline_disclaimer", "pass_1.accepted_banner", "pass_1.simulation_banner"),
        )
        gaps["attempt.0.payload.binding"] = (["提交内容与来源"], "READBACK_MISMATCH", ())

    if expected_59_paths is not None and len(expected_59_paths) == 59:
        for i, exp_p in enumerate(expected_59_paths):
            gaps[f"attempt.0.fields.{i}.path"] = ([f"{exp_p} · MATCH"], "READBACK_MISMATCH", ())
    return gaps


def _classify_text_gap_fault_code(
    expected_gap: list[str],
    actual_gap: list[str],
    default_code: str,
    *,
    is_historical: bool,
) -> str:
    """Classify the fault code for a mismatched or extra visible-text gap sequence."""
    matcher = difflib.SequenceMatcher(None, expected_gap, actual_gap, autojunk=False)
    extra_or_changed: list[str] = []
    only_identical_duplicates = True
    expected_set = set(expected_gap)
    for tag, _i1, _i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        if tag == "insert":
            ins = actual_gap[j1:j2]
            extra_or_changed.extend(ins)
            if not all(x in expected_set for x in ins):
                only_identical_duplicates = False
        else:
            only_identical_duplicates = False
            extra_or_changed.extend(actual_gap[j1:j2])
    if any("supplied_local_static_sample" in ln for ln in extra_or_changed):
        return "FALSE_CREATION_CLEARANCE"
    if only_identical_duplicates and extra_or_changed:
        return "READBACK_MISMATCH"
    if default_code == "FALSE_CREATION_CLEARANCE":
        if len(actual_gap) != len(expected_gap) and all(x in actual_gap for x in expected_gap):
            return "READBACK_MISMATCH"
        return "FALSE_CREATION_CLEARANCE"
    if default_code == "PRICE_DRIFT":
        return "PRICE_DRIFT"
    if is_historical and default_code == "HIDDEN_HISTORICAL_LABEL":
        if len(actual_gap) > len(expected_gap) and all(x in actual_gap for x in expected_gap):
            return "READBACK_MISMATCH"
        return "HIDDEN_HISTORICAL_LABEL"
    return default_code


def _audit_text_gap_sequence(
    faults: list[dict[str, str]],
    pass_name: str,
    boundary_label: str,
    raw_gap_lines: list[str],
    expected_gap: list[str],
    default_code: str,
    suppress_surfaces: tuple[str, ...],
    *,
    is_historical: bool,
) -> None:
    """Verify the entire non-empty visible-text sequence between two record boundaries."""
    actual_gap = [ln for ln in raw_gap_lines if ln.strip()]
    if actual_gap == expected_gap:
        return
    matcher = difflib.SequenceMatcher(None, expected_gap, actual_gap, autojunk=False)
    changed_actual: list[str] = []
    has_insert_or_delete = False
    for tag, _i1, _i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        if tag in ("insert", "delete"):
            has_insert_or_delete = True
        changed_actual.extend(actual_gap[j1:j2])

    already_covered_by_surface = (
        not has_insert_or_delete
        and bool(suppress_surfaces)
        and _surface_has_fault(faults, *suppress_surfaces)
    )
    pure_insertion_wording_covered = (
        len(actual_gap) > len(expected_gap)
        and all(x in actual_gap for x in expected_gap)
        and bool(changed_actual)
        and all(_text_triggers_wording_fault(ln, allow_ui_chrome=True) for ln in changed_actual)
    )
    if already_covered_by_surface or pure_insertion_wording_covered:
        return

    gap_code = _classify_text_gap_fault_code(
        expected_gap,
        actual_gap,
        default_code,
        is_historical=is_historical,
    )
    _add_fault(
        faults,
        gap_code,
        f"{pass_name}.text.gap.{boundary_label}",
        f"visible text sequence before {boundary_label} ({actual_gap!r}) != expected ({expected_gap!r})",
    )


def _audit_visible_text_positions(
    faults: list[dict[str, str]],
    pass_name: str,
    fields: dict[str, str],
    text: str,
    *,
    is_historical: bool,
    expected_record_headings: dict[str, tuple[str, str]] | None = None,
    expected_text_gaps: dict[str, tuple[list[str], str, tuple[str, ...]]] | None = None,
) -> None:
    """Compare the actual visible value, card heading, and full inter-record text sequence in text."""
    lines = text.splitlines()
    ordered_keys = list(fields.keys())
    cursor = 0
    seen_record_parents: set[str] = set()
    section_title_map = {sec: f"{sec} · {zh}" for sec, zh in EXPECTED_SECTION_TITLES}

    for k_idx, full_key in enumerate(ordered_keys):
        expected_val = fields[full_key]
        if full_key.startswith("section_readback.") and full_key.endswith(".missing"):
            parts_m = full_key.split(".")
            sec = ".".join(parts_m[1:3]) if len(parts_m) >= 4 else parts_m[1]
            sec_prefix = f"{sec} · "
            found_hdr = -1
            for pos in range(cursor, len(lines)):
                if lines[pos].startswith(sec_prefix):
                    found_hdr = pos
                    break
            if found_hdr < 0:
                if not _surface_has_fault(faults, f"{pass_name}.{full_key}"):
                    _add_fault(faults, "HIDDEN_HISTORICAL_LABEL" if is_historical else "READBACK_MISMATCH", f"{pass_name}.text.{full_key}", f"missing visible section header for {full_key}")
                continue
            if expected_text_gaps is not None:
                exp_gap, gap_code, gap_sup = expected_text_gaps.get(
                    full_key, ([], "HIDDEN_HISTORICAL_LABEL" if is_historical else "READBACK_MISMATCH", ())
                )
                _audit_text_gap_sequence(
                    faults,
                    pass_name,
                    full_key,
                    lines[cursor:found_hdr],
                    exp_gap,
                    gap_code,
                    gap_sup,
                    is_historical=is_historical,
                )
            exp_sec_hdr = section_title_map.get(sec)
            if exp_sec_hdr is not None and lines[found_hdr] != exp_sec_hdr:
                _add_fault(
                    faults,
                    "HIDDEN_HISTORICAL_LABEL" if is_historical else "READBACK_MISMATCH",
                    f"{pass_name}.text.heading.{full_key}",
                    f"visible section header {lines[found_hdr]!r} != expected {exp_sec_hdr!r}",
                )
            val_pos = found_hdr + 1
            while val_pos < len(lines) and not lines[val_pos].strip():
                val_pos += 1
            actual_val = lines[val_pos] if val_pos < len(lines) else ""
            if actual_val != expected_val:
                if not _surface_has_fault(faults, f"{pass_name}.{full_key}") and not _text_triggers_wording_fault(actual_val, allow_ui_chrome=True):
                    _add_fault(
                        faults,
                        "HIDDEN_HISTORICAL_LABEL" if is_historical else "READBACK_MISMATCH",
                        f"{pass_name}.text.{full_key}",
                        f"visible text {actual_val!r} != field {expected_val!r}",
                    )
            cursor = val_pos + 1
            continue

        leaf = full_key.rsplit(".", 1)[-1]
        parent = full_key.rsplit(".", 1)[0] if "." in full_key else ""
        found_dt = -1
        for pos in range(cursor, len(lines)):
            if lines[pos] == leaf:
                found_dt = pos
                break
        if found_dt < 0:
            if not _surface_has_fault(faults, f"{pass_name}.{full_key}"):
                _add_fault(
                    faults,
                    _field_key_positional_fault_code(full_key, fields),
                    f"{pass_name}.text.{full_key}",
                    f"missing visible <dt> label {leaf!r} for {full_key} at position >= line {cursor + 1}",
                )
            continue

        if expected_text_gaps is not None:
            exp_gap, gap_code, gap_sup = expected_text_gaps.get(full_key, ([], "READBACK_MISMATCH", ()))
            _audit_text_gap_sequence(
                faults,
                pass_name,
                full_key,
                lines[cursor:found_dt],
                exp_gap,
                gap_code,
                gap_sup,
                is_historical=is_historical,
            )

        if (
            expected_record_headings is not None
            and parent in expected_record_headings
            and parent not in seen_record_parents
        ):
            seen_record_parents.add(parent)
            exp_heading, heading_fault_code = expected_record_headings[parent]
            actual_heading = lines[found_dt - 1] if found_dt > 0 else ""
            if actual_heading != exp_heading and not _surface_has_fault(faults, f"{pass_name}.text.gap.{full_key}"):
                _add_fault(
                    faults,
                    heading_fault_code,
                    f"{pass_name}.text.heading.{parent}",
                    f"visible card heading before {parent} ({actual_heading!r}) != expected ({exp_heading!r})",
                )

        val_start = found_dt + 1
        same_dl_next_leaf: str | None = None
        if k_idx + 1 < len(ordered_keys):
            next_key = ordered_keys[k_idx + 1]
            next_parent = next_key.rsplit(".", 1)[0] if "." in next_key else ""
            if parent and next_parent == parent and not (next_key.startswith("section_readback.") and next_key.endswith(".missing")):
                same_dl_next_leaf = next_key.rsplit(".", 1)[-1]

        expected_line_count = max(1, len(expected_val.split("\n")))
        if same_dl_next_leaf is not None:
            val_end = -1
            for scan in range(val_start + 1, min(len(lines), val_start + expected_line_count + 4)):
                if lines[scan] == same_dl_next_leaf:
                    val_end = scan
                    break
            if val_end < 0:
                val_end = min(len(lines), val_start + expected_line_count)
        else:
            val_end = min(len(lines), val_start + expected_line_count)

        actual_val = "\n".join(lines[val_start:val_end])
        cursor = val_end

        if actual_val != expected_val:
            parent_prefixes = [f"{pass_name}.{full_key}", f"{pass_name}.fields.{full_key}"]
            if full_key.startswith("attempt.0.fields."):
                p = full_key.split(".")
                if len(p) >= 4:
                    parent_prefixes.append(f"{pass_name}.attempt.0.fields.{p[3]}")
                    parent_prefixes.append(f"{pass_name}.fields.attempt.0.fields.{p[3]}")
                    path_i = fields.get(f"attempt.0.fields.{p[3]}.path", "")
                    if path_i.startswith("2.3.rows."):
                        rp = path_i.split(".")
                        if len(rp) == 5:
                            for sku_cand in ("PH-SYN-SKU", "SYN-SIBLING-1"):
                                parent_prefixes.append(f"{pass_name}.attempt.0.rows.{sku_cand}.{rp[4]}")
            elif full_key in ("attempt.0.lifecycle_state", "attempt.0.reuse_allowed"):
                parent_prefixes.append(f"{pass_name}.attempt.0.lifecycle")
            if _surface_has_fault(faults, *parent_prefixes):
                continue
            if _text_triggers_wording_fault(actual_val, allow_ui_chrome=True):
                continue
            _add_fault(
                faults,
                _field_key_positional_fault_code(full_key, fields),
                f"{pass_name}.text.{full_key}",
                f"visible text at {full_key} ({actual_val[:120]!r}) != structured field ({expected_val[:120]!r})",
            )

    if expected_text_gaps is not None and cursor < len(lines):
        _audit_text_gap_sequence(
            faults,
            pass_name,
            "trailing",
            lines[cursor:],
            [],
            "READBACK_MISMATCH",
            (),
            is_historical=is_historical,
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

    # 1b. Enforce exact rendered fields key set across all sections, top-level, and attempt keys.
    _audit_rendered_field_key_set(faults, pass_name, fields, manifest, is_historical=is_historical)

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
        if fields.get("system_block") != "null":
            _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.system_block", f"Pass 1 system_block must be 'null', got {fields.get('system_block')!r}")
        if fields.get("reason") != "null":
            _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.reason", f"Pass 1 reason must be 'null', got {fields.get('reason')!r}")
        if fields.get("fresh") != "true":
            _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.fresh", f"Pass 1 fresh must be 'true', got {fields.get('fresh')!r}")
        ok_p1_blk, p1_blk_obj = _try_parse_json_str(fields.get("blockers"))
        if not ok_p1_blk or not _strict_json_equal(p1_blk_obj, []):
            _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.blockers", f"Pass 1 blockers must be '[]', got {fields.get('blockers')!r}")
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
        if fields.get("binding") != "null":
            _add_fault(faults, "HIDDEN_HISTORICAL_LABEL", f"{pass_name}.binding", f"Pass 2 binding must be 'null', got {fields.get('binding')!r}")
        if fields.get("preview_sha256") != "null":
            _add_fault(faults, "HIDDEN_HISTORICAL_LABEL", f"{pass_name}.preview_sha256", f"Pass 2 preview_sha256 must be 'null', got {fields.get('preview_sha256')!r}")
        if fields.get("fresh") != "true":
            _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.fresh", f"Pass 2 fresh must be 'true', got {fields.get('fresh')!r}")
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

    # 5. History JSON, receipt, envelope, canonical hashes, derived envelope_id & displayed pin parity.
    history_item = _audit_history_and_pins(
        faults,
        pass_name,
        fields,
        expected_seller,
        is_historical=is_historical,
    )

    # 5b. Validate drafts[] and revision_history[] on Pass 1 and Pass 2.
    hbind_for_lifecycle: dict[str, Any] | None = None
    if isinstance(history_item, dict):
        cand_hb = history_item.get("receipt", {}).get("envelope", {}).get("payload", {}).get("binding")
        if isinstance(cand_hb, dict) and set(cand_hb.keys()) == BINDING_KEYS:
            hbind_for_lifecycle = cand_hb

    ok_dr, dr_obj = _try_parse_json_str(fields.get("drafts"))
    if not ok_dr or not isinstance(dr_obj, list) or len(dr_obj) != 1 or not isinstance(dr_obj[0], dict):
        _add_fault(
            faults,
            "HIDDEN_HISTORICAL_LABEL" if is_historical else "INVALID_SNAPSHOT_STRUCTURE",
            f"{pass_name}.drafts",
            f"drafts must be a 1-element binding list, got {fields.get('drafts')!r}",
        )
    else:
        d0 = dr_obj[0]
        if set(d0.keys()) != BINDING_KEYS:
            _add_fault(
                faults,
                "INVALID_SNAPSHOT_STRUCTURE",
                f"{pass_name}.drafts[0]",
                f"drafts[0] keys mismatch: {sorted(d0.keys())!r}",
            )
        elif not is_historical:
            if (
                d0.get("draft_state") != "CURRENT"
                or d0.get("reuse_allowed") is not True
                or d0.get("state") != "LOCAL_SYNTHETIC_DRAFT"
            ):
                _add_fault(
                    faults,
                    "INVALID_SNAPSHOT_STRUCTURE",
                    f"{pass_name}.drafts[0].lifecycle",
                    f"Pass 1 drafts[0] must be CURRENT/LOCAL_SYNTHETIC_DRAFT/reuse_allowed=true, got draft_state={d0.get('draft_state')!r}, reuse_allowed={d0.get('reuse_allowed')!r}",
                )
            elif hbind_for_lifecycle is not None and not _strict_json_equal(d0, hbind_for_lifecycle):
                _add_fault(
                    faults,
                    "CROSS_PASS_RECEIPT_DRIFT",
                    f"{pass_name}.drafts[0].binding",
                    "Pass 1 drafts[0] diverges from history[0] payload binding",
                )
        else:
            if (
                d0.get("draft_state") != "HISTORICAL"
                or d0.get("reuse_allowed") is not False
                or d0.get("state") != "LOCAL_SYNTHETIC_DRAFT"
            ):
                _add_fault(
                    faults,
                    "HIDDEN_HISTORICAL_LABEL",
                    f"{pass_name}.drafts[0].lifecycle",
                    f"Pass 2 drafts[0] must be HISTORICAL/LOCAL_SYNTHETIC_DRAFT/reuse_allowed=false, got draft_state={d0.get('draft_state')!r}, reuse_allowed={d0.get('reuse_allowed')!r}",
                )
            elif hbind_for_lifecycle is not None:
                d0_imm = {k: v for k, v in d0.items() if k not in {"draft_state", "reuse_allowed"}}
                hb_imm = {k: v for k, v in hbind_for_lifecycle.items() if k not in {"draft_state", "reuse_allowed"}}
                if not _strict_json_equal(d0_imm, hb_imm):
                    _add_fault(
                        faults,
                        "CROSS_PASS_RECEIPT_DRIFT",
                        f"{pass_name}.drafts[0].binding",
                        "Pass 2 drafts[0] immutable binding fields diverge from Pass 1 binding",
                    )

    ok_rh, rh_obj = _try_parse_json_str(fields.get("revision_history"))
    if not is_historical:
        if (
            not ok_rh
            or not isinstance(rh_obj, list)
            or len(rh_obj) != 1
            or not isinstance(rh_obj[0], dict)
            or set(rh_obj[0].keys()) != REVISION_HISTORY_ITEM_KEYS
        ):
            _add_fault(
                faults,
                "INVALID_SNAPSHOT_STRUCTURE",
                f"{pass_name}.revision_history",
                f"Pass 1 revision_history must contain 1 valid revision entry, got {fields.get('revision_history')!r}",
            )
        else:
            r0 = rh_obj[0]
            if (
                type(r0.get("decision_id")) is not str
                or HEX32_RE.fullmatch(r0["decision_id"]) is None
                or r0["decision_id"] != fields.get("current_decision_id")
                or type(r0.get("screening")) is not str
                or HEX32_RE.fullmatch(r0["screening"]) is None
                or r0["screening"] != fields.get("screening")
                or type(r0.get("decision_revision")) is not int
                or r0["decision_revision"] != 1
                or r0.get("actor_choice") != "prepare"
                or r0.get("system_block") is not None
                or not _is_valid_backend_timestamp(r0.get("recorded_at"))
            ):
                _add_fault(
                    faults,
                    "INVALID_SNAPSHOT_STRUCTURE",
                    f"{pass_name}.revision_history[0]",
                    f"Pass 1 revision_history[0] invalid: {r0!r}",
                )
    else:
        if (
            not ok_rh
            or not isinstance(rh_obj, list)
            or len(rh_obj) != 2
            or not all(isinstance(entry, dict) and set(entry.keys()) == REVISION_HISTORY_ITEM_KEYS for entry in rh_obj)
        ):
            _add_fault(
                faults,
                "INVALID_SNAPSHOT_STRUCTURE",
                f"{pass_name}.revision_history",
                f"Pass 2 revision_history must contain 2 valid revision entries, got {fields.get('revision_history')!r}",
            )
        else:
            r_latest, r_prior = rh_obj[0], rh_obj[1]
            if r_latest.get("system_block") != "ELIMINATE_RED_LINE":
                _add_fault(
                    faults,
                    "HIDDEN_HISTORICAL_LABEL",
                    f"{pass_name}.revision_history[0].system_block",
                    f"Pass 2 revision_history[0].system_block must be 'ELIMINATE_RED_LINE', got {r_latest.get('system_block')!r}",
                )
            if (
                type(r_latest.get("decision_id")) is not str
                or HEX32_RE.fullmatch(r_latest["decision_id"]) is None
                or r_latest["decision_id"] != fields.get("current_decision_id")
                or type(r_latest.get("screening")) is not str
                or HEX32_RE.fullmatch(r_latest["screening"]) is None
                or r_latest["screening"] != fields.get("screening")
                or type(r_latest.get("decision_revision")) is not int
                or r_latest["decision_revision"] != 2
                or r_latest.get("actor_choice") is not None
                or not _is_valid_backend_timestamp(r_latest.get("recorded_at"))
            ):
                _add_fault(
                    faults,
                    "INVALID_SNAPSHOT_STRUCTURE",
                    f"{pass_name}.revision_history[0]",
                    f"Pass 2 revision_history[0] invalid: {r_latest!r}",
                )
            if (
                type(r_prior.get("decision_id")) is not str
                or HEX32_RE.fullmatch(r_prior["decision_id"]) is None
                or type(r_prior.get("screening")) is not str
                or HEX32_RE.fullmatch(r_prior["screening"]) is None
                or type(r_prior.get("decision_revision")) is not int
                or r_prior["decision_revision"] != 1
                or r_prior.get("actor_choice") != "prepare"
                or r_prior.get("system_block") is not None
                or not _is_valid_backend_timestamp(r_prior.get("recorded_at"))
            ):
                _add_fault(
                    faults,
                    "INVALID_SNAPSHOT_STRUCTURE",
                    f"{pass_name}.revision_history[1]",
                    f"Pass 2 revision_history[1] invalid: {r_prior!r}",
                )
            elif hbind_for_lifecycle is not None and (
                r_prior["decision_id"] != hbind_for_lifecycle.get("decision_id")
                or r_prior["screening"] != hbind_for_lifecycle.get("screening")
            ):
                _add_fault(
                    faults,
                    "CROSS_PASS_RECEIPT_DRIFT",
                    f"{pass_name}.revision_history[1].binding",
                    "Pass 2 revision_history[1] diverges from Pass 1 binding decision_id/screening",
                )
            if _is_valid_backend_timestamp(r_latest.get("recorded_at")) and _is_valid_backend_timestamp(r_prior.get("recorded_at")):
                if datetime.fromisoformat(r_latest["recorded_at"]) < datetime.fromisoformat(r_prior["recorded_at"]):
                    _add_fault(
                        faults,
                        "INVALID_SNAPSHOT_STRUCTURE",
                        f"{pass_name}.revision_history.order",
                        "Pass 2 revision_history latest recorded_at precedes prior recorded_at",
                    )

    # 6. Pass-1 detailed section_readback 2.1, 2.2, 2.3, 2.4 & choices checks.
    active_source_pins: dict[str, Any] | None = None
    if isinstance(history_item, dict):
        cand_sp = history_item.get("receipt", {}).get("envelope", {}).get("payload", {}).get("source_pins")
        if (
            isinstance(cand_sp, dict)
            and type(cand_sp.get("binding_sha256")) is str
            and HEX64_RE.fullmatch(cand_sp["binding_sha256"]) is not None
            and type(cand_sp.get("fingerprint_sha256")) is str
            and HEX64_RE.fullmatch(cand_sp["fingerprint_sha256"]) is not None
            and isinstance(cand_sp.get("sources"), dict)
            and set(cand_sp["sources"].keys()) == EXPECTED_SOURCE_KINDS
            and all(_is_valid_source_pin_entry(cand_sp["sources"][k], k) for k in EXPECTED_SOURCE_KINDS)
        ):
            active_source_pins = cand_sp

    section_23_row_refs: dict[str, str] | None = None
    if not is_historical:
        section_23_row_refs = _audit_pass1_sections(
            faults,
            refs,
            fields,
            labels,
            choices,
            text,
            active_source_pins=active_source_pins,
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

    # 7. Attempt payload & exact ordered 59-field readback checks (BOTH Pass 1 and Pass 2).
    expected_59_paths = _audit_attempt_fields(
        faults,
        refs,
        pass_name,
        fields,
        history_item=history_item,
        section_23_row_refs=section_23_row_refs,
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

    # 7a. Bind ordered card/details headings in labels[] to their exact records on BOTH passes.
    if expected_59_paths is not None:
        expected_ordered_labels = _build_expected_ordered_labels(
            refs,
            expected_seller,
            expected_59_paths,
            is_historical=is_historical,
        )
        _audit_ordered_card_headings(faults, pass_name, labels, expected_ordered_labels)

    # 7b. Positional visible-value and card-heading comparison in text against structured fields on BOTH passes.
    expected_record_headings: dict[str, tuple[str, str]] = {}
    if not is_historical:
        for i, exp_path in enumerate(EXPECTED_2_1_PATHS):
            expected_record_headings[f"section_readback.2.1.fields.{i}"] = (f"{exp_path} · VALID", "READBACK_MISMATCH")
        expected_record_headings["section_readback.2.2.cover"] = (
            f"P01 封面 · {manifest['main_images']['cover']['asset_mode']}",
            "FALSE_CREATION_CLEARANCE",
        )
        for i, slot_obj in enumerate(manifest["main_images"]["slots"]):
            expected_record_headings[f"section_readback.2.2.slots.{i}"] = (
                f"{slot_obj['slot']} · {slot_obj['asset_mode']}",
                "FALSE_CREATION_CLEARANCE",
            )
        for i, mod_obj in enumerate(manifest["long_detail"]["modules"]):
            expected_record_headings[f"section_readback.2.2.modules.{i}"] = (
                f"{mod_obj['module']} · {mod_obj['asset_mode']}",
                "FALSE_CREATION_CLEARANCE",
            )
        for ridx in range(2):
            expected_record_headings[f"section_readback.2.3.rows.{ridx}"] = ("规格与价格依据", "READBACK_MISMATCH")
    if expected_59_paths is not None and len(expected_59_paths) == 59:
        for i, exp_p in enumerate(expected_59_paths):
            expected_record_headings[f"attempt.0.fields.{i}"] = (f"{exp_p} · MATCH", "READBACK_MISMATCH")

    expected_text_gaps = (
        _build_expected_text_gaps(
            refs,
            expected_seller,
            expected_59_paths,
            is_historical=is_historical,
            expected_price_cents=expected_price_cents,
            expected_sibling_price_cents=expected_sibling_price_cents,
            expected_floor_cents=expected_floor_cents,
            primary_row_ref=(
                section_23_row_refs.get(expected_seller["sku_id"], "")
                if section_23_row_refs is not None
                else ""
            ),
        )
        if expected_59_paths is not None
        else None
    )

    _audit_visible_text_positions(
        faults,
        pass_name,
        fields,
        text,
        is_historical=is_historical,
        expected_record_headings=expected_record_headings,
        expected_text_gaps=expected_text_gaps,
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
        "drafts": fields.get("drafts"),
        "revision_history": fields.get("revision_history"),
    }

    # 9. Validate pin formats (HEX32, HEX64, idempotency_key, +08:00 timestamp, non-empty strings) before cross-pass comparison.
    for key in ("screening", "current_decision_id", "envelope_id"):
        val = meta.get(key)
        if type(val) is not str or HEX32_RE.fullmatch(val) is None:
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
        if type(val) is not str or HEX64_RE.fullmatch(val) is None:
            _add_fault(
                faults,
                "INVALID_SNAPSHOT_STRUCTURE",
                f"{pass_name}.pins.{key}",
                f"{key} must be 64-char lowercase hex, got {val!r}",
            )
    ikey_val = meta.get("idempotency_key")
    if type(ikey_val) is not str or IDEMPOTENCY_KEY_RE.fullmatch(ikey_val) is None:
        _add_fault(
            faults,
            "INVALID_SNAPSHOT_STRUCTURE",
            f"{pass_name}.pins.idempotency_key",
            f"idempotency_key must match [A-Za-z0-9_-]{{1,64}}, got {ikey_val!r}",
        )
    rec_at_val = meta.get("recorded_at")
    if not _is_valid_backend_timestamp(rec_at_val):
        _add_fault(
            faults,
            "INVALID_SNAPSHOT_STRUCTURE",
            f"{pass_name}.pins.recorded_at",
            f"recorded_at must be canonical +08:00 ISO-8601 timestamp, got {rec_at_val!r}",
        )
    for key in ("section_sha256", "payload_fields", "selected_terms"):
        val = meta.get(key)
        if not isinstance(val, str) or not val.strip():
            _add_fault(
                faults,
                "INVALID_SNAPSHOT_STRUCTURE",
                f"{pass_name}.pins.{key}",
                f"{key} must be a non-empty string, got {val!r}",
            )

    return meta


def _check_pass1_section_pins(
    faults: list[dict[str, str]],
    fields: dict[str, str],
    active_source_pins: dict[str, Any] | None,
) -> None:
    """Bind Pass 1 displayed section 2.1-2.4 pins and source objects to validated active source_pins."""
    for sec in EXPECTED_SECTIONS:
        b_key = f"section_readback.{sec}.binding_sha256"
        b_val = fields.get(b_key)
        if type(b_val) is not str or HEX64_RE.fullmatch(b_val) is None:
            _add_fault(
                faults,
                "INVALID_SNAPSHOT_STRUCTURE",
                f"pass_1.{b_key}",
                f"missing or invalid {b_key}: {b_val!r}",
            )
        elif active_source_pins is not None and b_val != active_source_pins["binding_sha256"]:
            _add_fault(
                faults,
                "CROSS_PASS_RECEIPT_DRIFT",
                f"pass_1.{b_key}",
                f"{b_key}={b_val!r} != active source_pins.binding_sha256 {active_source_pins['binding_sha256']!r}",
            )

        fp_key = f"section_readback.{sec}.source_fingerprint_sha256"
        fp_val = fields.get(fp_key)
        if type(fp_val) is not str or HEX64_RE.fullmatch(fp_val) is None:
            _add_fault(
                faults,
                "INVALID_SNAPSHOT_STRUCTURE",
                f"pass_1.{fp_key}",
                f"missing or invalid {fp_key}: {fp_val!r}",
            )
        elif active_source_pins is not None and fp_val != active_source_pins["fingerprint_sha256"]:
            _add_fault(
                faults,
                "CROSS_PASS_RECEIPT_DRIFT",
                f"pass_1.{fp_key}",
                f"{fp_key}={fp_val!r} != active source_pins.fingerprint_sha256 {active_source_pins['fingerprint_sha256']!r}",
            )

        for src_key, kind in EXPECTED_SECTION_SOURCE_KEYS[sec]:
            full_src_key = f"section_readback.{sec}.{src_key}"
            raw_src = fields.get(full_src_key)
            ok_src, parsed_src = _try_parse_json_str(raw_src)
            if not ok_src or not _is_valid_source_pin_entry(parsed_src, kind):
                _add_fault(
                    faults,
                    "INVALID_SNAPSHOT_STRUCTURE",
                    f"pass_1.{full_src_key}",
                    f"missing or invalid section source pin {full_src_key}: {raw_src!r}",
                )
            elif active_source_pins is not None and not _strict_json_equal(
                parsed_src, active_source_pins["sources"][kind]
            ):
                _add_fault(
                    faults,
                    "SOURCE_SUBSTITUTION",
                    f"pass_1.{full_src_key}",
                    f"{full_src_key}={parsed_src!r} != active source_pins.sources.{kind} {active_source_pins['sources'][kind]!r}",
                )


def _audit_pass1_sections(
    faults: list[dict[str, str]],
    refs: dict[str, Any],
    fields: dict[str, str],
    labels: list[str],
    choices: list[dict[str, Any]],
    text: str,
    *,
    active_source_pins: dict[str, Any] | None = None,
    expected_seller: dict[str, Any],
    expected_source_ref: str,
    expected_title: str,
    expected_desc: str,
    expected_dims: list[int],
    expected_weight: int,
    expected_price_cents: int,
    expected_sibling_price_cents: int,
    expected_floor_cents: int,
) -> dict[str, str]:
    manifest = refs["manifest"]
    claims_doc = refs["claims"]
    policy_set = refs["home_storage_policy"]
    seller_vals = refs["seller"]["values"]

    _check_pass1_section_pins(faults, fields, active_source_pins)

    # --- Section 2.1 ---
    if fields.get("section_readback.2.1.status") != "VALID":
        _add_fault(
            faults,
            "READBACK_MISMATCH",
            "pass_1.section_readback.2.1.status",
            f"expected 'VALID', got {fields.get('section_readback.2.1.status')!r}",
        )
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
        if fields.get(f"{base}.returned") != "null":
            _add_fault(
                faults,
                "READBACK_MISMATCH",
                f"pass_1.{base}.returned",
                f"2.1 VALID row returned must be literal 'null', got {fields.get(f'{base}.returned')!r}",
            )
        if fields.get(f"{base}.reason") != "null":
            _add_fault(
                faults,
                "READBACK_MISMATCH",
                f"pass_1.{base}.reason",
                f"2.1 VALID row reason must be literal 'null', got {fields.get(f'{base}.reason')!r}",
            )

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

    # Full Section 2.2 creation_proof / governance_and_rights counters, rights status, fixture evidence & delivery positions.
    gov_rights = manifest["governance_and_rights"]
    for gr_key in (
        "generated_media_count",
        "font_downloads",
        "gflow_calls",
        "outbound_network_calls",
        "h03_deletion_spans_edited",
        "source_rights_status",
    ):
        act_gr = fields.get(f"section_readback.2.2.{gr_key}")
        exp_gr = gov_rights[gr_key]
        if not _display_field_matches(act_gr, exp_gr):
            _add_fault(
                faults,
                "FALSE_CREATION_CLEARANCE",
                f"pass_1.section_readback.2.2.{gr_key}",
                f"{gr_key}={act_gr!r} != expected {_display_encode(exp_gr)!r}",
            )
    for gr_prov_key in ("fixture_use_evidence_path", "fixture_use_evidence_ref"):
        act_gp = fields.get(f"section_readback.2.2.{gr_prov_key}")
        exp_gp = gov_rights[gr_prov_key]
        if not _display_field_matches(act_gp, exp_gp):
            _add_fault(
                faults,
                "SOURCE_SUBSTITUTION",
                f"pass_1.section_readback.2.2.{gr_prov_key}",
                f"{gr_prov_key}={act_gp!r} != expected {_display_encode(exp_gp)!r}",
            )
    if not _display_field_matches(
        fields.get("section_readback.2.2.delivery_positions"),
        manifest["main_images"]["delivery_positions"],
    ):
        _add_fault(
            faults,
            "FALSE_CREATION_CLEARANCE",
            "pass_1.section_readback.2.2.delivery_positions",
            "2.2 delivery_positions diverged from pinned manifest main_images.delivery_positions",
        )

    ok_s22_si, s22_si_obj = _try_parse_json_str(fields.get("section_readback.2.2.seller_identity"))
    if not ok_s22_si:
        _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", "pass_1.section_readback.2.2.seller_identity", "invalid JSON")
    else:
        _check_seller_identity_obj(faults, "pass_1.section_readback.2.2.seller_identity", s22_si_obj, expected_seller)

    vis_title = fields.get("section_readback.2.2.title")
    if vis_title != expected_title:
        if not (isinstance(vis_title, str) and (HAN_RE.search(vis_title) or FOREIGN_MARKET_RE.search(vis_title))):
            _add_fault(
                faults,
                "SOURCE_SUBSTITUTION",
                "pass_1.section_readback.2.2.title",
                f"2.2 title {vis_title!r} != expected {expected_title!r}",
            )

    ok_pd, pd_obj = _try_parse_json_str(fields.get("section_readback.2.2.product_description"))
    exp_pd = manifest["long_detail"]["product_description"]
    if not ok_pd or not _strict_json_equal(pd_obj, exp_pd):
        pd_text_foreign = (
            ok_pd
            and isinstance(pd_obj, dict)
            and isinstance(pd_obj.get("text"), str)
            and (HAN_RE.search(pd_obj["text"]) or FOREIGN_MARKET_RE.search(pd_obj["text"]))
            and _strict_json_equal(
                {k: v for k, v in pd_obj.items() if k != "text"},
                {k: v for k, v in exp_pd.items() if k != "text"},
            )
        )
        if not pd_text_foreign:
            _add_fault(
                faults,
                "SOURCE_SUBSTITUTION",
                "pass_1.section_readback.2.2.product_description",
                "2.2 product_description diverged from pinned manifest long_detail.product_description",
            )

    exp_cover = manifest["main_images"]["cover"]
    if fields.get("section_readback.2.2.cover.fixture_use_evidence_ref") != exp_cover["fixture_use_evidence_ref"]:
        _add_fault(faults, "SOURCE_SUBSTITUTION", "pass_1.section_readback.2.2.cover.fixture_use_evidence_ref", "unexpected fixture ref")
    if fields.get("section_readback.2.2.cover.background") != exp_cover["background"] or fields.get("section_readback.2.2.cover.delivery_position") != exp_cover["delivery_position"]:
        _add_fault(faults, "FALSE_CREATION_CLEARANCE", "pass_1.section_readback.2.2.cover", "cover spec mismatch")
    for cov_create_key in (
        "asset_mode",
        "declared_view",
        "design_dimensions_px",
        "file",
        "sample_path",
        "sample_pixel_dimensions",
        "sample_sha256",
        "source_rights_status",
    ):
        act_cov = fields.get(f"section_readback.2.2.cover.{cov_create_key}")
        exp_cov = exp_cover[cov_create_key]
        if not _display_field_matches(act_cov, exp_cov):
            _add_fault(
                faults,
                "FALSE_CREATION_CLEARANCE",
                f"pass_1.section_readback.2.2.cover.{cov_create_key}",
                f"cover.{cov_create_key}={act_cov!r} != expected {_display_encode(exp_cov)!r}",
            )
    for cov_prov_key in ("fixture_manifest_key", "fixture_manifest_path"):
        act_cpk = fields.get(f"section_readback.2.2.cover.{cov_prov_key}")
        exp_cpk = exp_cover[cov_prov_key]
        if not _display_field_matches(act_cpk, exp_cpk):
            _add_fault(
                faults,
                "SOURCE_SUBSTITUTION",
                f"pass_1.section_readback.2.2.cover.{cov_prov_key}",
                f"cover.{cov_prov_key}={act_cpk!r} != expected {_display_encode(exp_cpk)!r}",
            )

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
        exp_slot_obj = manifest_slots[idx]
        if fields.get(f"{base}.rights_cleared") != "false":
            _add_fault(
                faults,
                "FALSE_CREATION_CLEARANCE",
                f"pass_1.{base}.rights_cleared",
                f"slot {exp_slot} rights_cleared must be 'false', got {fields.get(f'{base}.rights_cleared')!r}",
            )
        if fields.get(f"{base}.verified_front_photograph") != "false":
            _add_fault(
                faults,
                "FALSE_CREATION_CLEARANCE",
                f"pass_1.{base}.verified_front_photograph",
                f"slot {exp_slot} verified_front_photograph must be 'false', got {fields.get(f'{base}.verified_front_photograph')!r}",
            )
        for slot_create_key in (
            "asset_mode",
            "declared_view",
            "design_dimensions_px",
            "sample_path",
            "sample_pixel_dimensions",
            "sample_sha256",
            "source_rights_status",
        ):
            act_sc = fields.get(f"{base}.{slot_create_key}")
            exp_sc = exp_slot_obj[slot_create_key]
            if not _display_field_matches(act_sc, exp_sc):
                _add_fault(
                    faults,
                    "FALSE_CREATION_CLEARANCE",
                    f"pass_1.{base}.{slot_create_key}",
                    f"slot {exp_slot} {slot_create_key}={act_sc!r} != expected {_display_encode(exp_sc)!r}",
                )
        for slot_prov_key in (
            "order",
            "piece",
            "fixture_use_evidence_ref",
            "fixture_manifest_path",
            "fixture_manifest_key",
        ):
            act_sp = fields.get(f"{base}.{slot_prov_key}")
            exp_sp = exp_slot_obj[slot_prov_key]
            if not _display_field_matches(act_sp, exp_sp):
                _add_fault(
                    faults,
                    "SOURCE_SUBSTITUTION",
                    f"pass_1.{base}.{slot_prov_key}",
                    f"slot {exp_slot} {slot_prov_key}={act_sp!r} != expected {_display_encode(exp_sp)!r}",
                )
        ok_cp, cp_obj = _try_parse_json_str(fields.get(f"{base}.copy"))
        exp_copy = exp_slot_obj["copy"]
        if not ok_cp or not _strict_json_equal(cp_obj, exp_copy):
            _add_fault(faults, "SOURCE_SUBSTITUTION", f"pass_1.{base}.copy", f"slot {exp_slot} copy drift")
        raw_tfb = fields.get(f"{base}.typed_fact_binding")
        ok_tfb, tfb_obj = _try_parse_json_str(raw_tfb)
        exp_tfb = exp_slot_obj["typed_fact_binding"]
        if not ok_tfb or not _strict_json_equal(tfb_obj, exp_tfb):
            if (
                ok_tfb
                and isinstance(exp_tfb, dict)
                and isinstance(tfb_obj, dict)
                and "unit" in exp_tfb
                and not _strict_json_equal(tfb_obj.get("unit"), exp_tfb["unit"])
            ):
                _add_fault(
                    faults,
                    "UNIT_DRIFT",
                    f"pass_1.{base}.typed_fact_binding",
                    f"slot {exp_slot} typed_fact_binding unit {tfb_obj.get('unit')!r} != expected {exp_tfb['unit']!r}",
                )
                if not _strict_json_equal(
                    {k: v for k, v in tfb_obj.items() if k != "unit"},
                    {k: v for k, v in exp_tfb.items() if k != "unit"},
                ):
                    _add_fault(
                        faults,
                        "SOURCE_SUBSTITUTION",
                        f"pass_1.{base}.typed_fact_binding",
                        f"slot {exp_slot} typed_fact_binding non-unit drift: {raw_tfb!r}",
                    )
            else:
                _add_fault(
                    faults,
                    "SOURCE_SUBSTITUTION",
                    f"pass_1.{base}.typed_fact_binding",
                    f"slot {exp_slot} typed_fact_binding {raw_tfb!r} != expected {exp_tfb!r}",
                )

    # 13 long-detail modules in exact order, including unknown boundaries.
    manifest_modules = manifest["long_detail"]["modules"]
    unknown_boundaries = claims_doc["unknown_module_boundaries"]
    for idx, exp_mod in enumerate(EXPECTED_DETAIL_MODULES):
        base = f"section_readback.2.2.modules.{idx}"
        if fields.get(f"{base}.module") != exp_mod:
            _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"pass_1.{base}.module", f"expected {exp_mod!r}")
            continue
        exp_mod_obj = manifest_modules[idx]
        if fields.get(f"{base}.rights_cleared") != "false":
            _add_fault(
                faults,
                "FALSE_CREATION_CLEARANCE",
                f"pass_1.{base}.rights_cleared",
                f"module {exp_mod} rights_cleared must be 'false', got {fields.get(f'{base}.rights_cleared')!r}",
            )
        exp_fact_ref = "null" if exp_mod_obj["fact_ref"] is None else exp_mod_obj["fact_ref"]
        act_fact_ref = fields.get(f"{base}.fact_ref")
        if act_fact_ref != exp_fact_ref:
            _add_fault(
                faults,
                "SOURCE_SUBSTITUTION",
                f"pass_1.{base}.fact_ref",
                f"module {exp_mod} fact_ref {act_fact_ref!r} != expected {exp_fact_ref!r}",
            )
        act_body = fields.get(f"{base}.body")
        act_title = fields.get(f"{base}.title")
        if act_title != exp_mod_obj["title"]:
            _add_fault(faults, "SOURCE_SUBSTITUTION", f"pass_1.{base}.title", f"module {exp_mod} title drift")
        if act_body != exp_mod_obj["body"]:
            _add_fault(faults, _module_body_fault_code(exp_mod), f"pass_1.{base}.body", f"{exp_mod} module body drift: {act_body!r}")
        if (
            "conflates_cod_with_returns_or_warranty" in exp_mod_obj
            or f"{base}.conflates_cod_with_returns_or_warranty" in fields
        ):
            act_cod_flag = fields.get(f"{base}.conflates_cod_with_returns_or_warranty")
            if act_cod_flag != "false":
                _add_fault(
                    faults,
                    "COD_CONFLATION",
                    f"pass_1.{base}.conflates_cod_with_returns_or_warranty",
                    f"module {exp_mod} conflates_cod_with_returns_or_warranty must be 'false', got {act_cod_flag!r}",
                )
        for mod_create_key in (
            "asset_mode",
            "sample_path",
            "sample_pixel_dimensions",
            "sample_sha256",
            "source_rights_status",
        ):
            act_mc = fields.get(f"{base}.{mod_create_key}")
            exp_mc = exp_mod_obj[mod_create_key]
            if not _display_field_matches(act_mc, exp_mc):
                _add_fault(
                    faults,
                    "FALSE_CREATION_CLEARANCE",
                    f"pass_1.{base}.{mod_create_key}",
                    f"module {exp_mod} {mod_create_key}={act_mc!r} != expected {_display_encode(exp_mc)!r}",
                )
        for mod_prov_key in (
            "order",
            "group",
            "buyer_question",
            "status",
            "typed_module",
            "needs_image",
            "claim_ids",
            "unknown_boundary_ref",
            "inapplicability_evidence",
            "fixture_use_evidence_ref",
            "fixture_manifest_path",
            "fixture_manifest_key",
        ):
            act_mp = fields.get(f"{base}.{mod_prov_key}")
            exp_mp = exp_mod_obj[mod_prov_key]
            if not _display_field_matches(act_mp, exp_mp):
                _add_fault(
                    faults,
                    "SOURCE_SUBSTITUTION",
                    f"pass_1.{base}.{mod_prov_key}",
                    f"module {exp_mod} {mod_prov_key}={act_mp!r} != expected {_display_encode(exp_mp)!r}",
                )

    ok_clm, clm_obj = _try_parse_json_str(fields.get("section_readback.2.2.claims"))
    if not ok_clm or not _strict_json_equal(clm_obj, claims_doc["claims"]):
        _add_fault(faults, "SOURCE_SUBSTITUTION", "pass_1.section_readback.2.2.claims", "2.2 claims list diverged from ph-claims.json")

    # --- Section 2.3 Variants, Prices, Floors, Stock, Bounds, Inclusive, Packaged Dimensions ---
    if fields.get("section_readback.2.3.status") != "VALID":
        _add_fault(
            faults,
            "READBACK_MISMATCH",
            "pass_1.section_readback.2.3.status",
            f"expected 'VALID', got {fields.get('section_readback.2.3.status')!r}",
        )
    ok_axes, axes_obj = _try_parse_json_str(fields.get("section_readback.2.3.axes"))
    if not ok_axes or not _strict_json_equal(axes_obj, EXPECTED_AXES):
        _add_fault(faults, "SOURCE_SUBSTITUTION", "pass_1.section_readback.2.3.axes", f"2.3 axes mismatch: {fields.get('section_readback.2.3.axes')!r}")

    row_specs = [
        (0, expected_seller["sku_id"], expected_price_cents, expected_floor_cents, expected_price_cents, 25, expected_weight, ["Color 0", "Small"], True, False, [19900, 20000]),
        (1, "SYN-SIBLING-1", expected_sibling_price_cents, expected_floor_cents, expected_floor_cents, 0, expected_weight + 1, ["Color 1", "Large"], False, True, [1250]),
    ]
    section_row_refs: list[str] = []
    section_23_row_refs: dict[str, str] = {}
    section_floor_evidences: list[dict[str, str]] = []
    for ridx, exp_sku, exp_price, exp_floor, exp_lb, exp_stock, exp_wt, exp_axis_vals, exp_sel_m1, exp_sib, exp_price_choices in row_specs:
        base = f"section_readback.2.3.rows.{ridx}"
        ok_rsi, rsi_obj = _try_parse_json_str(fields.get(f"{base}.seller_identity"))
        if not ok_rsi:
            _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"pass_1.{base}.seller_identity", "invalid JSON")
        else:
            _check_seller_identity_obj(faults, f"pass_1.{base}.seller_identity", rsi_obj, expected_seller, allow_sku_id=exp_sku)
        row_ref_val = fields.get(f"{base}.row_ref")
        if type(row_ref_val) is not str or HEX64_RE.fullmatch(row_ref_val) is None:
            _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"pass_1.{base}.row_ref", f"invalid row_ref {row_ref_val!r}")
        else:
            section_row_refs.append(row_ref_val)
            section_23_row_refs[exp_sku] = row_ref_val
        for row_hash_key, pin_kind in (("seller_source_sha256", "seller"), ("floor_source_sha256", "floor")):
            rh_val = fields.get(f"{base}.{row_hash_key}")
            if type(rh_val) is not str or HEX64_RE.fullmatch(rh_val) is None:
                _add_fault(
                    faults,
                    "INVALID_SNAPSHOT_STRUCTURE",
                    f"pass_1.{base}.{row_hash_key}",
                    f"missing or invalid {row_hash_key}: {rh_val!r}",
                )
            elif active_source_pins is not None and rh_val != active_source_pins["sources"][pin_kind]["sha256"]:
                _add_fault(
                    faults,
                    "SOURCE_SUBSTITUTION",
                    f"pass_1.{base}.{row_hash_key}",
                    f"{row_hash_key}={rh_val!r} != active {pin_kind} pin {active_source_pins['sources'][pin_kind]['sha256']!r}",
                )
        ok_av, av_obj = _try_parse_json_str(fields.get(f"{base}.axis_values"))
        if not ok_av or not _strict_json_equal(av_obj, exp_axis_vals):
            _add_fault(faults, "SOURCE_SUBSTITUTION", f"pass_1.{base}.axis_values", f"row axis_values {fields.get(f'{base}.axis_values')!r} != {exp_axis_vals!r}")
        if fields.get(f"{base}.currency") != "PHP":
            _add_fault(faults, "FOREIGN_MARKET_LANGUAGE", f"pass_1.{base}.currency", f"non-PHP currency {fields.get(f'{base}.currency')!r}")
        if fields.get(f"{base}.price_cents") != str(exp_price):
            _add_fault(faults, "PRICE_DRIFT", f"pass_1.{base}.price_cents", f"{fields.get(f'{base}.price_cents')!r} != {exp_price}")
        if fields.get(f"{base}.floor_cents") != str(exp_floor):
            _add_fault(faults, "PRICE_DRIFT", f"pass_1.{base}.floor_cents", f"{fields.get(f'{base}.floor_cents')!r} != {exp_floor}")
        if fields.get(f"{base}.lower_bound_cents") != str(exp_lb):
            _add_fault(faults, "PRICE_DRIFT", f"pass_1.{base}.lower_bound_cents", f"{fields.get(f'{base}.lower_bound_cents')!r} != {exp_lb}")
        if fields.get(f"{base}.floor_inclusive") != "true":
            _add_fault(faults, "PRICE_DRIFT", f"pass_1.{base}.floor_inclusive", f"{fields.get(f'{base}.floor_inclusive')!r} != 'true'")
        ok_pc, pc_obj = _try_parse_json_str(fields.get(f"{base}.price_choices_cents"))
        if not ok_pc or not _strict_json_equal(pc_obj, exp_price_choices):
            _add_fault(faults, "PRICE_DRIFT", f"pass_1.{base}.price_choices_cents", f"{fields.get(f'{base}.price_choices_cents')!r} != {exp_price_choices!r}")
        if fields.get(f"{base}.stock") != str(exp_stock):
            _add_fault(faults, "UNIT_DRIFT", f"pass_1.{base}.stock", f"stock {fields.get(f'{base}.stock')!r} != {exp_stock}")
        if fields.get(f"{base}.package_weight_g") != str(exp_wt):
            _add_fault(faults, "UNIT_DRIFT", f"pass_1.{base}.package_weight_g", f"weight {fields.get(f'{base}.package_weight_g')!r} != {exp_wt}")
        ok_rd, rd_obj = _try_parse_json_str(fields.get(f"{base}.dimensions_cm"))
        if not ok_rd or not _strict_json_equal(rd_obj, expected_dims):
            _add_fault(faults, "COMPETITOR_DIMENSIONS", f"pass_1.{base}.dimensions_cm", f"row dimensions {fields.get(f'{base}.dimensions_cm')!r} != {expected_dims!r}")
        if fields.get(f"{base}.packaged_dimensions_cm") != "null":
            _add_fault(faults, "COMPETITOR_DIMENSIONS", f"pass_1.{base}.packaged_dimensions_cm", f"row packaged_dimensions_cm {fields.get(f'{base}.packaged_dimensions_cm')!r} != 'null'")
        if fields.get(f"{base}.selected_m1_sku") != ("true" if exp_sel_m1 else "false"):
            _add_fault(faults, "SOURCE_SUBSTITUTION", f"pass_1.{base}.selected_m1_sku", "unexpected selected_m1_sku")
        if fields.get(f"{base}.simulation_only_sibling") != ("true" if exp_sib else "false"):
            _add_fault(faults, "SOURCE_SUBSTITUTION", f"pass_1.{base}.simulation_only_sibling", "unexpected simulation_only_sibling")
        if fields.get(f"{base}.status") != "VALID":
            _add_fault(faults, "READBACK_MISMATCH", f"pass_1.{base}.status", f"expected VALID, got {fields.get(f'{base}.status')!r}")
        raw_fe = fields.get(f"{base}.floor_evidence_sha256")
        ok_fe, fe_obj = _try_parse_json_str(raw_fe)
        if not ok_fe or not isinstance(fe_obj, dict) or set(fe_obj.keys()) != EXPECTED_FLOOR_EVIDENCE_KEYS:
            _add_fault(
                faults,
                "INVALID_SNAPSHOT_STRUCTURE",
                f"pass_1.{base}.floor_evidence_sha256",
                f"floor_evidence_sha256 must be a 4-key digest object, got {raw_fe!r}",
            )
        else:
            fe_valid = True
            for fe_key in sorted(EXPECTED_FLOOR_EVIDENCE_KEYS):
                fe_val = fe_obj.get(fe_key)
                if type(fe_val) is not str or HEX64_RE.fullmatch(fe_val) is None:
                    fe_valid = False
                    _add_fault(
                        faults,
                        "INVALID_SNAPSHOT_STRUCTURE",
                        f"pass_1.{base}.floor_evidence_sha256.{fe_key}",
                        f"floor_evidence_sha256.{fe_key} must be 64-char hex, got {fe_val!r}",
                    )
            if fe_valid:
                section_floor_evidences.append(fe_obj)

    if len(section_row_refs) == 2 and section_row_refs[0] == section_row_refs[1]:
        _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", "pass_1.section_readback.2.3.rows.row_ref", "duplicate 2.3 row_ref across SKUs")
    if len(section_floor_evidences) == 2 and _strict_json_equal(section_floor_evidences[0], section_floor_evidences[1]):
        _add_fault(
            faults,
            "PRICE_DRIFT",
            "pass_1.section_readback.2.3.rows.floor_evidence_sha256",
            "duplicate 2.3 floor_evidence_sha256 across distinct SKU rows",
        )

    # Verify SKU-bound stock labels and row-bound price/floor labels in BOTH labels[] and visible text.
    expected_row_banners = [
        (expected_seller["sku_id"], 25, "PHP 199.00 · 底价 ≥ PHP 12.00"),
        ("SYN-SIBLING-1", 0, "PHP 12.50 · 底价 ≥ PHP 12.00"),
    ]
    expected_sku_stock_map = {sku: stk for sku, stk, _ in expected_row_banners}
    for lidx, lbl in enumerate(labels):
        m_stk = SKU_STOCK_LABEL_RE.fullmatch(lbl.strip())
        if m_stk:
            sku_tok, stk_tok = m_stk.group(1), int(m_stk.group(2))
            if sku_tok not in expected_sku_stock_map or expected_sku_stock_map[sku_tok] != stk_tok:
                _add_fault(
                    faults,
                    "UNIT_DRIFT",
                    f"pass_1.labels[{lidx}].stock",
                    f"unexpected SKU stock label {lbl!r} (expected {sku_tok} stock={expected_sku_stock_map.get(sku_tok)!r})",
                )
    for sku, exp_stk, exp_price_lbl in expected_row_banners:
        exp_hdr = f"{sku} · VALID · 库存 {exp_stk}"
        if exp_hdr not in labels:
            _add_fault(faults, "UNIT_DRIFT", f"pass_1.labels.stock.{sku}", f"missing SKU-bound stock label {exp_hdr!r}")
        else:
            h_idx = labels.index(exp_hdr)
            next_lbl = labels[h_idx + 1] if h_idx + 1 < len(labels) else None
            if next_lbl != exp_price_lbl:
                _add_fault(
                    faults,
                    "PRICE_DRIFT",
                    f"pass_1.labels.price.{sku}",
                    f"row {sku} price label {next_lbl!r} != expected {exp_price_lbl!r}",
                )

    text_lines = text.splitlines()
    for tidx, tline in enumerate(text_lines):
        m_stk = SKU_STOCK_LABEL_RE.fullmatch(tline.strip())
        if m_stk:
            sku_tok, stk_tok = m_stk.group(1), int(m_stk.group(2))
            if sku_tok not in expected_sku_stock_map or expected_sku_stock_map[sku_tok] != stk_tok:
                _add_fault(
                    faults,
                    "UNIT_DRIFT",
                    f"pass_1.text.line[{tidx}].stock",
                    f"unexpected visible SKU stock line {tline.strip()!r}",
                )
    sec23_start = next((idx for idx, ln in enumerate(text_lines) if ln.strip() == "2.3 · 规格、价格与库存"), -1)
    sec24_start_23 = next((idx for idx in range(max(0, sec23_start + 1), len(text_lines)) if text_lines[idx].strip() == "2.4 · 服务条款"), len(text_lines))
    row0_price_bound: tuple[int, int] | None = None
    if sec23_start < 0:
        _add_fault(faults, "READBACK_MISMATCH", "pass_1.text.2.3", "missing visible 2.3 section heading")
    else:
        sec23_end = sec24_start_23 if sec24_start_23 > sec23_start else len(text_lines)
        row_scan = sec23_start + 1
        for ridx, (sku, exp_stk, exp_price_lbl) in enumerate(expected_row_banners):
            exp_hdr = f"{sku} · VALID · 库存 {exp_stk}"
            hdr_pos = next((idx for idx in range(row_scan, sec23_end) if text_lines[idx].strip() == exp_hdr), -1)
            if hdr_pos < 0:
                earlier_pos = next((idx for idx in range(sec23_start + 1, row_scan) if text_lines[idx].strip() == exp_hdr), -1)
                if earlier_pos >= 0:
                    _add_fault(
                        faults,
                        "READBACK_MISMATCH",
                        f"pass_1.text.2.3.row{ridx}.banner_order",
                        f"row {sku} stock/price banner appeared at line {earlier_pos + 1} before prior SKU completed its control and row fields (expected >= line {row_scan + 1})",
                    )
                    _add_fault(
                        faults,
                        "PRICE_DRIFT",
                        f"pass_1.text.2.3.row{ridx}.price_order",
                        f"row {sku} price banner {exp_price_lbl!r} grouped before prior SKU row fields",
                    )
                else:
                    _add_fault(faults, "UNIT_DRIFT", f"pass_1.text.2.3.stock.{sku}", f"missing visible row header {exp_hdr!r} in section 2.3")
                continue
            p_pos = hdr_pos + 1
            while p_pos < sec23_end and not text_lines[p_pos].strip():
                p_pos += 1
            vis_price_line = text_lines[p_pos].strip() if p_pos < sec23_end else ""
            if vis_price_line != exp_price_lbl:
                _add_fault(
                    faults,
                    "PRICE_DRIFT",
                    f"pass_1.text.2.3.price.{sku}",
                    f"row {sku} visible price line {vis_price_line!r} != expected {exp_price_lbl!r}",
                )
            next_pos = p_pos + 1
            while next_pos < sec23_end and not text_lines[next_pos].strip():
                next_pos += 1
            if ridx == 0:
                ctrl_lbl = f"{sku} 价格"
                ctrl_pos = next_pos if (next_pos < sec23_end and text_lines[next_pos] == ctrl_lbl) else -1
                if ctrl_pos < 0:
                    later_ctrl = next((idx for idx in range(next_pos, sec23_end) if text_lines[idx] == ctrl_lbl), -1)
                    intervening = [ln for ln in text_lines[next_pos : (later_ctrl if later_ctrl >= 0 else min(sec23_end, next_pos + 6))] if ln.strip()]
                    _add_fault(
                        faults,
                        "PRICE_DRIFT",
                        f"pass_1.text.2.3.row{ridx}.control_order",
                        f"unexpected line(s) between {sku} price banner and price control {ctrl_lbl!r}: {intervening!r}",
                    )
                    ctrl_pos = later_ctrl
                if ctrl_pos >= 0:
                    det_pos = next((idx for idx in range(ctrl_pos + 1, sec23_end) if text_lines[idx] == "规格与价格依据"), -1)
                    row0_price_bound = (p_pos + 1, det_pos if det_pos >= 0 else sec23_end)
                else:
                    det_pos = next((idx for idx in range(next_pos, sec23_end) if text_lines[idx] == "规格与价格依据"), -1)
            else:
                det_pos = next_pos if (next_pos < sec23_end and text_lines[next_pos] == "规格与价格依据") else -1
                if det_pos < 0:
                    later_det = next((idx for idx in range(next_pos, sec23_end) if text_lines[idx] == "规格与价格依据"), -1)
                    intervening = [ln for ln in text_lines[next_pos : (later_det if later_det >= 0 else min(sec23_end, next_pos + 6))] if ln.strip()]
                    _add_fault(
                        faults,
                        "READBACK_MISMATCH",
                        f"pass_1.text.2.3.row{ridx}.details_order",
                        f"unexpected line(s) between {sku} price banner and '规格与价格依据': {intervening!r}",
                    )
                    det_pos = later_det
            if det_pos < 0:
                _add_fault(
                    faults,
                    "READBACK_MISMATCH",
                    f"pass_1.text.2.3.row{ridx}.details_heading",
                    f"missing '规格与价格依据' details heading for SKU row {sku}",
                )
                row_scan = p_pos + 1
                continue
            field_pos = det_pos + 1
            for f_name in EXPECTED_2_3_ROW_FIELD_ORDER:
                if field_pos >= sec23_end or text_lines[field_pos] != f_name:
                    got_ln = text_lines[field_pos] if field_pos < sec23_end else "<EOF>"
                    _add_fault(
                        faults,
                        "READBACK_MISMATCH",
                        f"pass_1.text.2.3.row{ridx}.fields.{f_name}",
                        f"expected row {sku} field {f_name!r} at line {field_pos + 1}, got {got_ln!r}",
                    )
                    break
                f_val = fields.get(f"section_readback.2.3.rows.{ridx}.{f_name}", "")
                val_lines = max(1, len(f_val.split("\n")))
                if f_name == "seller_identity" and field_pos + 1 < sec23_end:
                    if f'"sku_id":"{sku}"' not in text_lines[field_pos + 1]:
                        _add_fault(
                            faults,
                            "READBACK_MISMATCH",
                            f"pass_1.text.2.3.row{ridx}.sku_binding",
                            f"row {ridx} visible seller_identity does not belong to {sku!r}",
                        )
                field_pos += 1 + val_lines
            row_scan = field_pos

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

    # --- Section 2.4 Service Terms (unselected source packet) & Settled Choices Binding ---
    if fields.get("section_readback.2.4.execution_authorized") != "false":
        _add_fault(faults, "FALSE_PUBLICATION_CLEARANCE", "pass_1.section_readback.2.4.execution_authorized", "must be 'false'")
    if fields.get("section_readback.2.4.platform_policy_verified") != "false":
        _add_fault(faults, "FALSE_NATIVE_OR_COMMERCIAL_CLEARANCE", "pass_1.section_readback.2.4.platform_policy_verified", "must be 'false'")
    # Keep unselected 2.4 source packet separate from settled controls.
    if fields.get("section_readback.2.4.status") != "BLOCKED":
        _add_fault(
            faults,
            "COD_CONFLATION",
            "pass_1.section_readback.2.4.status",
            f"unselected 2.4 source packet status must remain 'BLOCKED', got {fields.get('section_readback.2.4.status')!r}",
        )

    # Enforce Section 2.4 rendered policy metadata object (R6-P1-3 / plan §5 L110).
    raw_pol_meta = fields.get("section_readback.2.4.policy")
    ok_pol_meta, pol_meta_obj = _try_parse_json_str(raw_pol_meta)
    if (
        not ok_pol_meta
        or not isinstance(pol_meta_obj, dict)
        or set(pol_meta_obj.keys()) != EXPECTED_24_POLICY_KEYS
    ):
        _add_fault(
            faults,
            "INVALID_SNAPSHOT_STRUCTURE",
            "pass_1.section_readback.2.4.policy",
            f"2.4 policy metadata must be a 10-key JSON object, got {raw_pol_meta!r}",
        )
    else:
        if (
            pol_meta_obj["policy_source_kind"] != "synthetic_offline_shop_ops_fixture"
            or pol_meta_obj["policy_source_kind"] != policy_set["policy_source_kind"]
        ):
            _add_fault(
                faults,
                "FALSE_NATIVE_OR_COMMERCIAL_CLEARANCE",
                "pass_1.section_readback.2.4.policy.policy_source_kind",
                f"unexpected policy_source_kind {pol_meta_obj['policy_source_kind']!r}",
            )
        if (
            pol_meta_obj["policy_authority_role"] != "tiktok-shop-ops"
            or pol_meta_obj["policy_authority_role"] != policy_set["policy_authority_role"]
        ):
            _add_fault(
                faults,
                "SOURCE_SUBSTITUTION",
                "pass_1.section_readback.2.4.policy.policy_authority_role",
                f"unexpected policy_authority_role {pol_meta_obj['policy_authority_role']!r}",
            )
        for pkey, pexp in (
            ("id", policy_set["id"]),
            ("version", policy_set["version"]),
            ("site", expected_seller["site"]),
            ("shop", expected_seller["seller_shop"]),
            ("category", seller_vals["category_id"]),
        ):
            if pol_meta_obj[pkey] != pexp:
                _add_fault(
                    faults,
                    "SOURCE_SUBSTITUTION",
                    f"pass_1.section_readback.2.4.policy.{pkey}",
                    f"2.4 policy.{pkey}={pol_meta_obj[pkey]!r} != expected {pexp!r}",
                )
        pol_sha = pol_meta_obj["source_sha256"]
        if type(pol_sha) is not str or HEX64_RE.fullmatch(pol_sha) is None:
            _add_fault(
                faults,
                "INVALID_SNAPSHOT_STRUCTURE",
                "pass_1.section_readback.2.4.policy.source_sha256",
                f"2.4 policy.source_sha256 must be 64-char hex, got {pol_sha!r}",
            )
        elif pol_sha != policy_set["source_sha256"]:
            _add_fault(
                faults,
                "SOURCE_SUBSTITUTION",
                "pass_1.section_readback.2.4.policy.source_sha256",
                f"2.4 policy.source_sha256={pol_sha!r} != pinned {policy_set['source_sha256']!r}",
            )
        pol_obs = pol_meta_obj["observed_at"]
        pol_val = pol_meta_obj["valid_until"]
        obs_ok = _is_valid_backend_timestamp(pol_obs)
        val_ok = _is_valid_backend_timestamp(pol_val)
        if not obs_ok:
            _add_fault(
                faults,
                "INVALID_SNAPSHOT_STRUCTURE",
                "pass_1.section_readback.2.4.policy.observed_at",
                f"2.4 policy.observed_at must be canonical +08:00 timestamp, got {pol_obs!r}",
            )
        if not val_ok:
            _add_fault(
                faults,
                "INVALID_SNAPSHOT_STRUCTURE",
                "pass_1.section_readback.2.4.policy.valid_until",
                f"2.4 policy.valid_until must be canonical +08:00 timestamp, got {pol_val!r}",
            )
        if obs_ok and val_ok:
            obs_dt = datetime.fromisoformat(pol_obs)
            val_dt = datetime.fromisoformat(pol_val)
            if not (obs_dt < val_dt):
                _add_fault(
                    faults,
                    "SOURCE_SUBSTITUTION",
                    "pass_1.section_readback.2.4.policy.window",
                    f"2.4 policy observed_at ({pol_obs}) must precede valid_until ({pol_val})",
                )
            else:
                rec_at_str = fields.get("attempt.0.recorded_at")
                if _is_valid_backend_timestamp(rec_at_str):
                    rec_dt = datetime.fromisoformat(rec_at_str)
                    if not (obs_dt <= rec_dt <= val_dt):
                        _add_fault(
                            faults,
                            "SOURCE_SUBSTITUTION",
                            "pass_1.section_readback.2.4.policy.window",
                            f"2.4 policy window [{pol_obs}, {pol_val}] does not bracket recorded_at {rec_at_str}",
                        )
            if pol_obs != policy_set["observed_at"]:
                _add_fault(
                    faults,
                    "SOURCE_SUBSTITUTION",
                    "pass_1.section_readback.2.4.policy.observed_at",
                    f"2.4 policy.observed_at={pol_obs!r} != pinned {policy_set['observed_at']!r}",
                )
            if pol_val != policy_set["valid_until"]:
                _add_fault(
                    faults,
                    "SOURCE_SUBSTITUTION",
                    "pass_1.section_readback.2.4.policy.valid_until",
                    f"2.4 policy.valid_until={pol_val!r} != pinned {policy_set['valid_until']!r}",
                )

    # Verify ALL entries in pass_1.choices are disabled, clean, unique, and bound to edits / policy_selections / selected_terms.
    seen_choice_counts: dict[str, int] = {}
    choices_by_name: dict[str, dict[str, Any]] = {}
    for cidx, ch in enumerate(choices):
        cname = ch["name"]
        seen_choice_counts[cname] = seen_choice_counts.get(cname, 0) + 1
        if seen_choice_counts[cname] > 1:
            _add_fault(
                faults,
                "INVALID_SNAPSHOT_STRUCTURE",
                f"pass_1.choices[{cidx}:{cname}].duplicate",
                f"duplicate UI choice control {cname!r}",
            )
        else:
            choices_by_name[cname] = ch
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

    primary_row_ref = section_row_refs[0] if len(section_row_refs) >= 1 else ""
    expected_control_names = {"title_choice_id", *EXPECTED_POLICY_SLOTS}
    if primary_row_ref:
        expected_control_names.add(primary_row_ref)

    if "title_choice_id" not in choices_by_name:
        _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", "pass_1.choices.title_choice_id", "missing title_choice_id select control")
    if primary_row_ref and primary_row_ref not in choices_by_name:
        _add_fault(faults, "PRICE_DRIFT", "pass_1.choices.price_control", f"missing primary SKU row price select control {primary_row_ref!r}")
    extra_controls = sorted(set(choices_by_name.keys()) - expected_control_names)
    if extra_controls:
        _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", "pass_1.choices.extra", f"unexpected extra UI choice controls: {extra_controls!r}")

    ok_edits, edits_obj = _try_parse_json_str(fields.get("attempt.0.payload.edits"))
    ok_ps, ps_obj = _try_parse_json_str(fields.get("attempt.0.payload.policy_selections"))
    ok_st, st_obj = _try_parse_json_str(fields.get("attempt.0.payload.selected_terms"))

    # Validate section_readback.2.1.title_choices and title_choice_id unconditionally (fail closed).
    expected_title_choices = {"short": seller_vals["title_terms"][0]}
    ok_tc, tc_obj = _try_parse_json_str(fields.get("section_readback.2.1.title_choices"))
    if not ok_tc or not isinstance(tc_obj, dict):
        _add_fault(
            faults,
            "INVALID_SNAPSHOT_STRUCTURE",
            "pass_1.section_readback.2.1.title_choices",
            f"2.1 title_choices must be a JSON object, got {fields.get('section_readback.2.1.title_choices')!r}",
        )
    elif not _strict_json_equal(tc_obj, expected_title_choices):
        _add_fault(
            faults,
            "SOURCE_SUBSTITUTION",
            "pass_1.section_readback.2.1.title_choices",
            f"2.1 title_choices {tc_obj!r} != expected {expected_title_choices!r}",
        )
    if fields.get("section_readback.2.1.title_choice_id") != "null":
        _add_fault(
            faults,
            "SOURCE_SUBSTITUTION",
            "pass_1.section_readback.2.1.title_choice_id",
            f"2.1 title_choice_id must be 'null', got {fields.get('section_readback.2.1.title_choice_id')!r}",
        )

    # Validate attempt.0.payload.edits fail-closed before accessing keys or formatting values.
    tc_edit: str | None = None
    tc_edit_valid = True
    p_edits: dict[str, int] = {}
    p_edits_valid = True
    if (
        not ok_edits
        or not isinstance(edits_obj, dict)
        or not set(edits_obj.keys()).issubset({"price_edits", "title_choice_id"})
        or "price_edits" not in edits_obj
        or not isinstance(edits_obj["price_edits"], dict)
    ):
        _add_fault(
            faults,
            "INVALID_SNAPSHOT_STRUCTURE",
            "pass_1.attempt.0.payload.edits",
            f"attempt.0.payload.edits must be a dict with price_edits dict and optional title_choice_id, got {fields.get('attempt.0.payload.edits')!r}",
        )
        tc_edit_valid = False
        p_edits_valid = False
    else:
        if "title_choice_id" in edits_obj:
            raw_tc_edit = edits_obj["title_choice_id"]
            if raw_tc_edit is not None and (type(raw_tc_edit) is not str or IDEMPOTENCY_KEY_RE.fullmatch(raw_tc_edit) is None):
                _add_fault(
                    faults,
                    "INVALID_SNAPSHOT_STRUCTURE",
                    "pass_1.attempt.0.payload.edits.title_choice_id",
                    f"edits.title_choice_id must be valid key str or null, got {raw_tc_edit!r}",
                )
                tc_edit_valid = False
            else:
                tc_edit = raw_tc_edit
        for pe_k, pe_v in edits_obj["price_edits"].items():
            if type(pe_k) is not str or HEX64_RE.fullmatch(pe_k) is None or type(pe_v) is not int or pe_v <= 0:
                _add_fault(
                    faults,
                    "INVALID_SNAPSHOT_STRUCTURE",
                    "pass_1.attempt.0.payload.edits.price_edits",
                    f"invalid price_edits entry {pe_k!r}: {pe_v!r} (expected 64-hex key and positive int value)",
                )
                p_edits_valid = False
            else:
                p_edits[pe_k] = pe_v
        if tc_edit_valid and p_edits_valid and not _strict_json_equal(edits_obj, {"price_edits": {}}):
            if tc_edit is not None:
                _add_fault(
                    faults,
                    "SOURCE_SUBSTITUTION",
                    "pass_1.attempt.0.payload.edits.title_choice_id",
                    f"default unmodified fixture expects no title_choice_id edit, got {tc_edit!r}",
                )
            if p_edits:
                _add_fault(
                    faults,
                    "PRICE_DRIFT",
                    "pass_1.attempt.0.payload.edits.price_edits",
                    f"default unmodified fixture expects empty price_edits, got {p_edits!r}",
                )
            if tc_edit is None and not p_edits:
                _add_fault(
                    faults,
                    "INVALID_SNAPSHOT_STRUCTURE",
                    "pass_1.attempt.0.payload.edits",
                    f"default unmodified fixture expects edits={{'price_edits': {{}}}}, got {edits_obj!r}",
                )

    # Bind title_choice_id select options, selected label, and value unconditionally to expected 2.1 title_choices and edits.
    if "title_choice_id" in choices_by_name:
        ch_title = choices_by_name["title_choice_id"]
        exp_title_opts = ["沿用原标题"] + [str(v) for v in expected_title_choices.values()]
        if ch_title["options"] != exp_title_opts:
            _add_fault(faults, "SOURCE_SUBSTITUTION", "pass_1.choices.title_choice_id.options", f"options {ch_title['options']!r} != {exp_title_opts!r}")
        if tc_edit_valid:
            if tc_edit is None:
                exp_tval, exp_tsel = "", "沿用原标题"
            else:
                exp_tval = json.dumps(tc_edit, ensure_ascii=False, separators=(",", ":"))
                exp_tsel = str(expected_title_choices.get(tc_edit, ""))
            if ch_title["value"] != exp_tval or ch_title.get("selected") != exp_tsel:
                _add_fault(
                    faults,
                    "SOURCE_SUBSTITUTION",
                    "pass_1.choices.title_choice_id.selected",
                    f"title control value/selected ({ch_title['value']!r}, {ch_title.get('selected')!r}) != expected ({exp_tval!r}, {exp_tsel!r})",
                )

    # Bind primary row price select options, selected label, and value to 2.3 row price and validated edits.price_edits.
    if primary_row_ref and primary_row_ref in choices_by_name:
        ch_price = choices_by_name[primary_row_ref]
        base_price_str = f"PHP {expected_price_cents / 100:.2f}"
        exp_price_opts = [f"沿用 {base_price_str}", "PHP 200.00"]
        if ch_price["options"] != exp_price_opts:
            _add_fault(faults, "PRICE_DRIFT", "pass_1.choices.price_control.options", f"price options {ch_price['options']!r} != {exp_price_opts!r}")
        if p_edits_valid:
            p_edit_val = p_edits.get(primary_row_ref)
            if p_edit_val is None:
                exp_pval, exp_psel = "", f"沿用 {base_price_str}"
            else:
                exp_pval = json.dumps(p_edit_val, separators=(",", ":"))
                exp_psel = f"PHP {p_edit_val / 100:.2f}"
            if ch_price["value"] != exp_pval or ch_price.get("selected") != exp_psel:
                _add_fault(
                    faults,
                    "PRICE_DRIFT",
                    "pass_1.choices.price_control.selected",
                    f"price control value/selected ({ch_price['value']!r}, {ch_price.get('selected')!r}) != expected ({exp_pval!r}, {exp_psel!r})",
                )

    for slot in EXPECTED_POLICY_SLOTS:
        slot_status = fields.get(f"section_readback.2.4.slots.{slot}.status")
        slot_sel_raw = fields.get(f"section_readback.2.4.slots.{slot}.selection")
        if slot_status != "SELECTION_REQUIRED":
            _add_fault(
                faults,
                _policy_slot_fault_code(slot),
                f"pass_1.section_readback.2.4.slots.{slot}.status",
                f"unselected 2.4 source slot {slot} status must be 'SELECTION_REQUIRED', got {slot_status!r}",
            )
        if slot_sel_raw != "null":
            _add_fault(
                faults,
                _policy_slot_fault_code(slot),
                f"pass_1.section_readback.2.4.slots.{slot}.selection",
                f"unselected 2.4 source slot {slot} selection must remain 'null', got {slot_sel_raw!r}",
            )
        if slot not in choices_by_name:
            _add_fault(faults, _policy_slot_fault_code(slot), f"pass_1.choices.{slot}", f"missing separated UI select for policy slot {slot}")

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

        # Bind UI select options, selected label, and value to policy_selections & selected_terms.
        if slot in choices_by_name:
            ch = choices_by_name[slot]
            exp_opts = ["请选择"]
            label_by_key: dict[tuple[str, str], str] = {}
            for c in slot_def.get("choices", []):
                lbl = f"{c['id']} · {_display_encode(c['terms'])}"
                exp_opts.append(lbl)
                label_by_key[(c["id"], c["version"])] = lbl
            inapp_def = slot_def.get("inapplicability")
            inapp_label: str | None = None
            if inapp_def is not None:
                inapp_label = f"有依据不适用 · {inapp_def['reason']}"
                exp_opts.append(inapp_label)
            if ch["options"] != exp_opts:
                _add_fault(
                    faults,
                    _policy_slot_fault_code(slot),
                    f"pass_1.choices.{slot}.options",
                    f"policy select options {ch['options']!r} != expected {exp_opts!r}",
                )

            ok_cv, cv_obj = _try_parse_json_str(ch["value"])
            if not ok_cv or not isinstance(cv_obj, dict):
                _add_fault(
                    faults,
                    _policy_slot_fault_code(slot),
                    f"pass_1.choices.{slot}.value",
                    f"policy select value must be JSON object, got {ch['value']!r}",
                )
            else:
                if ok_ps and isinstance(ps_obj, dict) and slot in ps_obj:
                    if not _strict_json_equal(cv_obj, ps_obj[slot]):
                        _add_fault(
                            faults,
                            _policy_slot_fault_code(slot),
                            f"pass_1.choices.{slot}.value",
                            f"rendered select value {cv_obj!r} != payload.policy_selections[{slot!r}] ({ps_obj[slot]!r})",
                        )
                if ok_st and isinstance(st_obj, dict) and isinstance(st_obj.get(slot), dict):
                    if not _strict_json_equal(cv_obj, st_obj[slot].get("selection")):
                        _add_fault(
                            faults,
                            _policy_slot_fault_code(slot),
                            f"pass_1.choices.{slot}.selected_terms",
                            f"rendered select value {cv_obj!r} != payload.selected_terms[{slot!r}].selection ({st_obj[slot].get('selection')!r})",
                        )
                if inapp_def is not None:
                    exp_inapp_val = {"inapplicability_ref": {"id": inapp_def["id"], "version": inapp_def["version"]}}
                    if not _strict_json_equal(cv_obj, exp_inapp_val) or ch.get("selected") != inapp_label:
                        _add_fault(
                            faults,
                            _policy_slot_fault_code(slot),
                            f"pass_1.choices.{slot}.selected",
                            f"rendered certification control ({cv_obj!r}, {ch.get('selected')!r}) disagrees with inapplicability",
                        )
                else:
                    ckey = _extract_valid_policy_key(cv_obj)
                    exp_sel_lbl = label_by_key.get(ckey) if ckey is not None else None
                    if exp_sel_lbl is None or ch.get("selected") != exp_sel_lbl:
                        _add_fault(
                            faults,
                            _policy_slot_fault_code(slot),
                            f"pass_1.choices.{slot}.selected",
                            f"rendered select label {ch.get('selected')!r} disagrees with value {cv_obj!r} (expected {exp_sel_lbl!r})",
                        )

    # Positional visible-text verification for all 7 rendered <select> option blocks in pass_1.text.
    non_policy_select_blocks: list[tuple[str, str, str, str, int, int]] = [
        ("title_choice_id", "卖家标题", "description · VALID", "SOURCE_SUBSTITUTION", 0, len(text_lines)),
    ]
    if primary_row_ref:
        p_start, p_end = row0_price_bound if row0_price_bound is not None else (max(0, sec23_start), len(text_lines))
        non_policy_select_blocks.append(
            (primary_row_ref, f"{expected_seller['sku_id']} 价格", "规格与价格依据", "PRICE_DRIFT", p_start, p_end)
        )
    for ctrl_name, ctrl_label, term_line, fault_code, start_at, stop_at in non_policy_select_blocks:
        if ctrl_name not in choices_by_name:
            continue
        exp_vis_opts = choices_by_name[ctrl_name]["options"]
        lbl_pos = next((idx for idx in range(start_at, min(stop_at, len(text_lines))) if text_lines[idx] == ctrl_label), -1)
        if lbl_pos < 0:
            _add_fault(
                faults,
                fault_code,
                f"pass_1.text.choices.{ctrl_name}",
                f"missing visible <select> label {ctrl_label!r} for {ctrl_name} within bounded block [{start_at + 1}..{stop_at}]",
            )
            continue
        if ctrl_name == primary_row_ref and row0_price_bound is not None:
            intervening_pre = [ln for ln in text_lines[start_at:lbl_pos] if ln.strip()]
            if intervening_pre and not _surface_has_fault(faults, "pass_1.text.2.3.row0.control_order"):
                _add_fault(
                    faults,
                    "PRICE_DRIFT",
                    f"pass_1.text.choices.{ctrl_name}.pre",
                    f"unexpected visible line(s) before primary price control {ctrl_label!r}: {intervening_pre!r}",
                )
        end_pos = next(
            (
                idx
                for idx in range(lbl_pos + 1, min(len(text_lines), lbl_pos + len(exp_vis_opts) + 6))
                if text_lines[idx] == term_line
            ),
            min(len(text_lines), lbl_pos + 1 + len(exp_vis_opts)),
        )
        actual_vis_opts = text_lines[lbl_pos + 1 : end_pos]
        if actual_vis_opts != exp_vis_opts:
            _add_fault(
                faults,
                fault_code,
                f"pass_1.text.choices.{ctrl_name}",
                f"visible <select> options under {ctrl_label!r} ({actual_vis_opts!r}) != choices[{ctrl_name!r}].options ({exp_vis_opts!r})",
            )

    sec24_start = next((idx for idx, ln in enumerate(text_lines) if ln.strip() == "2.4 · 服务条款"), -1)
    pol_cursor = sec24_start + 1 if sec24_start >= 0 else 0
    for slot, ctrl_label in EXPECTED_POLICY_SLOT_LABELS:
        if slot not in choices_by_name:
            continue
        exp_vis_opts = choices_by_name[slot]["options"]
        lbl_pos = next((idx for idx in range(pol_cursor, len(text_lines)) if text_lines[idx] == ctrl_label), -1)
        if lbl_pos < 0:
            _add_fault(
                faults,
                _policy_slot_fault_code(slot),
                f"pass_1.text.choices.{slot}",
                f"missing visible 2.4 <select> label {ctrl_label!r} for {slot}",
            )
            continue
        exp_24_card_hdr = f"{ctrl_label} · SELECTION_REQUIRED"
        actual_24_card_hdr = text_lines[lbl_pos - 1] if lbl_pos > 0 else ""
        if actual_24_card_hdr != exp_24_card_hdr:
            _add_fault(
                faults,
                "READBACK_MISMATCH",
                f"pass_1.text.heading.2.4.{slot}",
                f"visible 2.4 card heading before {slot} ({actual_24_card_hdr!r}) != expected ({exp_24_card_hdr!r})",
            )
        end_pos = next(
            (
                idx
                for idx in range(lbl_pos + 1, min(len(text_lines), lbl_pos + len(exp_vis_opts) + 6))
                if text_lines[idx] == "choices"
            ),
            min(len(text_lines), lbl_pos + 1 + len(exp_vis_opts)),
        )
        actual_vis_opts = text_lines[lbl_pos + 1 : end_pos]
        if actual_vis_opts != exp_vis_opts:
            _add_fault(
                faults,
                _policy_slot_fault_code(slot),
                f"pass_1.text.choices.{slot}",
                f"visible 2.4 <select> options under {ctrl_label!r} ({actual_vis_opts!r}) != choices[{slot!r}].options ({exp_vis_opts!r})",
            )
        pol_cursor = end_pos + 1

    return section_23_row_refs


def _audit_attempt_fields(
    faults: list[dict[str, str]],
    refs: dict[str, Any],
    pass_name: str,
    fields: dict[str, str],
    *,
    history_item: dict[str, Any] | None,
    section_23_row_refs: dict[str, str] | None = None,
    expected_seller: dict[str, Any],
    expected_source_ref: str,
    expected_title: str,
    expected_desc: str,
    expected_dims: list[int],
    expected_weight: int,
    expected_price_cents: int,
    expected_sibling_price_cents: int,
    expected_floor_cents: int,
) -> list[str] | None:
    manifest = refs["manifest"]
    policy_set = refs["home_storage_policy"]
    claims_doc = refs["claims"]
    seller_vals = refs["seller"]["values"]
    expected_2_2_digests: dict[str, str] = {
        "2.2.cover": _backend_hash(manifest["main_images"]["cover"]),
        **{
            f"2.2.slots.{slot_obj['slot']}": _backend_hash(slot_obj)
            for slot_obj in manifest["main_images"]["slots"]
        },
        **{
            f"2.2.modules.{mod_obj['module']}": _backend_hash(mod_obj)
            for mod_obj in manifest["long_detail"]["modules"]
        },
        "2.2.claims": claims_doc["canonical_payload_sha256"],
    }

    ok_pf, payload_fields = _try_parse_json_str(fields.get("attempt.0.payload.fields"))
    if not ok_pf or not isinstance(payload_fields, list):
        _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.attempt.0.payload.fields", "missing or invalid payload.fields")
        return None

    # Require exact ordered 11 + 20 + 1 + 22 + 5 = 59-field proposal (workflow_m2_simulation.py L190-209, 283-302).
    prefix_paths = (
        [f"2.1.{p}" for p in EXPECTED_2_1_PATHS]
        + ["2.2.cover"]
        + [f"2.2.slots.{s}" for s in EXPECTED_MAIN_SLOTS]
        + [f"2.2.modules.{m}" for m in EXPECTED_DETAIL_MODULES]
        + ["2.2.claims", "2.3.axes"]
    )
    suffix_paths = [f"2.4.{s}" for s in EXPECTED_POLICY_SLOTS]

    if len(payload_fields) != 59:
        _add_fault(
            faults,
            "INVALID_SNAPSHOT_STRUCTURE",
            f"{pass_name}.attempt.0.payload.fields.count",
            f"expected exact 59-field (11+20+1+22+5) proposal, got {len(payload_fields)}",
        )

    payload_paths: list[str] = []
    valid_row_indices: set[int] = set()
    has_malformed_row = False
    for i, prow in enumerate(payload_fields):
        if (
            not isinstance(prow, dict)
            or set(prow.keys()) != {"path", "source", "unit", "proposed"}
            or type(prow.get("path")) is not str
            or type(prow.get("source")) is not str
            or not prow["source"]
            or (prow.get("unit") is not None and type(prow.get("unit")) is not str)
            or (prow.get("proposed") is None and not prow["path"].endswith((".dimensions_cm", ".packaged_dimensions_cm")))
        ):
            _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.attempt.0.payload.fields[{i}]", f"invalid payload field row shape: {prow!r}")
            payload_paths.append("")
            has_malformed_row = True
        else:
            payload_paths.append(prow["path"])
            valid_row_indices.add(i)

    variant_slice = payload_paths[len(prefix_paths) : len(payload_paths) - len(suffix_paths)] if len(payload_paths) >= len(prefix_paths) + len(suffix_paths) else []
    extracted_refs: list[str] = []
    for vp in variant_slice:
        parts = vp.split(".")
        if len(parts) == 5 and parts[0] == "2" and parts[1] == "3" and parts[2] == "rows":
            if parts[3] not in extracted_refs:
                extracted_refs.append(parts[3])
    expected_variant_paths = [
        f"2.3.rows.{ref}.{attr}" for ref in extracted_refs for attr, _, _ in EXPECTED_VARIANT_ATTRS
    ]
    if (
        len(payload_paths) != 59
        or payload_paths[: len(prefix_paths)] != prefix_paths
        or payload_paths[-len(suffix_paths) :] != suffix_paths
        or len(extracted_refs) != 2
        or not all(HEX64_RE.fullmatch(ref) is not None for ref in extracted_refs)
        or variant_slice != expected_variant_paths
    ):
        _add_fault(
            faults,
            "INVALID_SNAPSHOT_STRUCTURE",
            f"{pass_name}.attempt.0.payload.fields.order",
            "payload.fields paths do not match exact ordered 11+20+1+22+5 two-SKU proposal",
        )

    if has_malformed_row:
        return None

    # Require every rendered attempt.0.fields.<i>.<subkey> key and reject extra/missing keys.
    actual_attempt_field_keys = {k for k in fields if k.startswith("attempt.0.fields.")}
    expected_attempt_field_keys = {
        f"attempt.0.fields.{i}.{sub}" for i in range(len(payload_fields)) for sub in ATTEMPT_FIELD_SUBKEYS
    }
    missing_rendered = sorted(expected_attempt_field_keys - actual_attempt_field_keys)
    extra_rendered = sorted(actual_attempt_field_keys - expected_attempt_field_keys)
    if missing_rendered or extra_rendered:
        _add_fault(
            faults,
            "READBACK_MISMATCH",
            f"{pass_name}.attempt.0.fields.keys",
            f"rendered attempt field key mismatch (missing={len(missing_rendered)}, extra={len(extra_rendered)})",
        )

    # Require valid 4-kind source_pins (never silently skip source pin verification).
    ok_sp, source_pins = _try_parse_json_str(fields.get("attempt.0.payload.source_pins"))
    pin_by_kind: dict[str, str] = {}
    if ok_sp and isinstance(source_pins, dict) and isinstance(source_pins.get("sources"), dict):
        for kind in EXPECTED_SOURCE_KINDS:
            info = source_pins["sources"].get(kind)
            if _is_valid_source_pin_entry(info, kind):
                pin_by_kind[kind] = info["sha256"]
    if set(pin_by_kind.keys()) != EXPECTED_SOURCE_KINDS:
        if not _surface_has_fault(faults, f"{pass_name}.attempt.0.payload.source_pins"):
            _add_fault(
                faults,
                "INVALID_SNAPSHOT_STRUCTURE",
                f"{pass_name}.attempt.0.payload.source_pins",
                f"missing required 4 source kinds in attempt.0.payload.source_pins (got {sorted(pin_by_kind.keys())!r})",
            )

    history_receipt_fields: list[Any] | None = None
    if isinstance(history_item, dict) and isinstance(history_item.get("receipt"), dict):
        hrf = history_item["receipt"].get("fields")
        if isinstance(hrf, list) and len(hrf) == len(payload_fields):
            history_receipt_fields = hrf
        else:
            _add_fault(
                faults,
                "READBACK_MISMATCH",
                f"{pass_name}.history[0].receipt.fields",
                "history[0].receipt.fields missing or length diverges from payload.fields",
            )

    seen_policy_slots: dict[str, Any] = {}
    row_price_map: dict[str, int] = {}
    row_lower_bound_map: dict[str, int] = {}
    row_floor_inclusive_map: dict[str, str] = {}
    row_stock_map: dict[str, int] = {}
    row_weight_map: dict[str, int] = {}
    row_sku_map: dict[str, str] = {}
    row_axis_map: dict[str, Any] = {}
    typed_row_sku_map: dict[str, str] = {}
    typed_row_attrs: dict[str, dict[str, Any]] = {}
    variant_unit_map = {attr: ("null" if u is None else u) for attr, u, _ in EXPECTED_VARIANT_ATTRS}
    variant_typed_unit_map = {attr: u for attr, u, _ in EXPECTED_VARIANT_ATTRS}
    variant_source_kind_map = {attr: kind for attr, _, kind in EXPECTED_VARIANT_ATTRS}

    for i, prow in enumerate(payload_fields):
        if i not in valid_row_indices:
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

        p_unit = prow["unit"]
        p_prop = prow["proposed"]
        p_src = prow["source"]

        # 2.1 fields inside attempt (all 11 typed values, units, and source_ref).
        if path.startswith("2.1."):
            sub = path[4:]
            if source != expected_source_ref:
                _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.{base}.source", f"{source!r} != {expected_source_ref!r}")
            if p_src != expected_source_ref:
                _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.attempt.0.payload.fields[{i}].source", f"{p_src!r} != {expected_source_ref!r}")
            if sub in EXPECTED_2_1_UNITS and unit != EXPECTED_2_1_UNITS[sub]:
                _add_fault(faults, "UNIT_DRIFT", f"{pass_name}.{base}.unit", f"{unit!r} != {EXPECTED_2_1_UNITS[sub]!r}")
            if sub in EXPECTED_2_1_TYPED_UNITS and not _strict_json_equal(p_unit, EXPECTED_2_1_TYPED_UNITS[sub]):
                _add_fault(faults, "UNIT_DRIFT", f"{pass_name}.attempt.0.payload.fields[{i}].unit", f"typed unit {p_unit!r} != {EXPECTED_2_1_TYPED_UNITS[sub]!r}")
            if sub == "title":
                if proposed != expected_title:
                    if not (isinstance(proposed, str) and (HAN_RE.search(proposed) or FOREIGN_MARKET_RE.search(proposed))):
                        _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.{base}.proposed", "attempt title mismatch")
                if not _strict_json_equal(p_prop, expected_title):
                    _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.attempt.0.payload.fields[{i}].proposed", "typed proposal title mismatch")
            elif sub == "description":
                if proposed != expected_desc:
                    if not (isinstance(proposed, str) and (HAN_RE.search(proposed) or FOREIGN_MARKET_RE.search(proposed))):
                        _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.{base}.proposed", "attempt description mismatch")
                if not _strict_json_equal(p_prop, expected_desc):
                    _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.attempt.0.payload.fields[{i}].proposed", "typed proposal description mismatch")
            elif sub == "search_terms":
                ok_v, v_obj = _try_parse_json_str(proposed)
                if not ok_v or not _strict_json_equal(v_obj, seller_vals["search_terms"]):
                    _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.{base}.proposed", f"attempt search_terms {proposed!r} mismatch")
                if not _strict_json_equal(p_prop, seller_vals["search_terms"]):
                    _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.attempt.0.payload.fields[{i}].proposed", f"typed proposal search_terms {p_prop!r} mismatch")
            elif sub == "hashtags":
                ok_v, v_obj = _try_parse_json_str(proposed)
                if not ok_v or not _strict_json_equal(v_obj, seller_vals["hashtags"]):
                    _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.{base}.proposed", f"attempt hashtags {proposed!r} mismatch")
                if not _strict_json_equal(p_prop, seller_vals["hashtags"]):
                    _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.attempt.0.payload.fields[{i}].proposed", f"typed proposal hashtags {p_prop!r} mismatch")
            elif sub == "brand_status":
                if proposed != seller_vals["brand_status"]:
                    _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.{base}.proposed", f"attempt brand_status {proposed!r} mismatch")
                if not _strict_json_equal(p_prop, seller_vals["brand_status"]):
                    _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.attempt.0.payload.fields[{i}].proposed", f"typed proposal brand_status {p_prop!r} mismatch")
            elif sub == "category_id":
                if proposed != seller_vals["category_id"]:
                    _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.{base}.proposed", f"attempt category_id {proposed!r} mismatch")
                if not _strict_json_equal(p_prop, seller_vals["category_id"]):
                    _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.attempt.0.payload.fields[{i}].proposed", f"typed proposal category_id {p_prop!r} mismatch")
            elif sub == "required_attributes":
                ok_v, v_obj = _try_parse_json_str(proposed)
                if not ok_v or not _strict_json_equal(v_obj, seller_vals["required_attributes"]):
                    _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.{base}.proposed", f"attempt required_attributes {proposed!r} != {seller_vals['required_attributes']!r}")
                if not _strict_json_equal(p_prop, seller_vals["required_attributes"]):
                    _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.attempt.0.payload.fields[{i}].proposed", f"typed proposal required_attributes {p_prop!r} mismatch")
            elif sub == "dimensions_cm":
                ok_d, d_obj = _try_parse_json_str(proposed)
                if not ok_d or not _strict_json_equal(d_obj, expected_dims):
                    _add_fault(faults, "COMPETITOR_DIMENSIONS", f"{pass_name}.{base}.proposed", f"attempt dimensions {proposed!r} != {expected_dims!r}")
                if not _strict_json_equal(p_prop, expected_dims):
                    _add_fault(faults, "COMPETITOR_DIMENSIONS", f"{pass_name}.attempt.0.payload.fields[{i}].proposed", f"typed proposal dimensions {p_prop!r} != {expected_dims!r}")
            elif sub == "packaged_dimensions_cm":
                if proposed != "null":
                    _add_fault(faults, "COMPETITOR_DIMENSIONS", f"{pass_name}.{base}.proposed", "packaged_dimensions_cm must be null")
                if p_prop is not None:
                    _add_fault(faults, "COMPETITOR_DIMENSIONS", f"{pass_name}.attempt.0.payload.fields[{i}].proposed", f"typed packaged_dimensions_cm must be None, got {p_prop!r}")
            elif sub == "package_weight_g":
                if proposed != str(expected_weight):
                    _add_fault(faults, "UNIT_DRIFT", f"{pass_name}.{base}.proposed", f"attempt weight {proposed!r} != {expected_weight}")
                if not _strict_json_equal(p_prop, expected_weight):
                    _add_fault(faults, "UNIT_DRIFT", f"{pass_name}.attempt.0.payload.fields[{i}].proposed", f"typed package_weight_g {p_prop!r} != {expected_weight!r}")
            elif sub == "policy_facts":
                exp_pf = {"certification": None, "cod": None, "delivery": None, "returns": None}
                ok_v, v_obj = _try_parse_json_str(proposed)
                if not ok_v or not _strict_json_equal(v_obj, exp_pf):
                    _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.{base}.proposed", f"attempt policy_facts {proposed!r} must remain null map")
                if not _strict_json_equal(p_prop, exp_pf):
                    _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.attempt.0.payload.fields[{i}].proposed", f"typed policy_facts {p_prop!r} must remain null map")

        # 2.2 digests inside attempt (all 20 entries).
        elif path.startswith("2.2."):
            if unit != "sha256":
                _add_fault(faults, "UNIT_DRIFT", f"{pass_name}.{base}.unit", f"2.2 field unit {unit!r} != 'sha256'")
            if not _strict_json_equal(p_unit, "sha256"):
                _add_fault(faults, "UNIT_DRIFT", f"{pass_name}.attempt.0.payload.fields[{i}].unit", f"typed 2.2 unit {p_unit!r} != 'sha256'")
            vis_pin = pin_by_kind.get("visual")
            if not vis_pin or source != vis_pin:
                _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.{base}.source", f"2.2 source pin mismatch: {source!r} != {vis_pin!r}")
            if not vis_pin or p_src != vis_pin:
                _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.attempt.0.payload.fields[{i}].source", f"typed 2.2 source pin mismatch: {p_src!r} != {vis_pin!r}")
            exp_22_digest = expected_2_2_digests.get(path)
            if type(proposed) is not str or HEX64_RE.fullmatch(proposed) is None:
                _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.{base}.proposed", f"2.2 digest must be 64-hex, got {proposed!r}")
            elif exp_22_digest is not None and proposed != exp_22_digest:
                _add_fault(
                    faults,
                    "SOURCE_SUBSTITUTION",
                    f"{pass_name}.{base}.proposed",
                    f"{path} digest {proposed!r} != expected pinned digest {exp_22_digest!r}",
                )
            if type(p_prop) is not str or HEX64_RE.fullmatch(p_prop) is None:
                _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.attempt.0.payload.fields[{i}].proposed", f"typed 2.2 digest must be 64-hex str, got {p_prop!r}")
            elif exp_22_digest is not None and not _strict_json_equal(p_prop, exp_22_digest):
                _add_fault(
                    faults,
                    "SOURCE_SUBSTITUTION",
                    f"{pass_name}.attempt.0.payload.fields[{i}].proposed",
                    f"typed {path} digest {p_prop!r} != expected pinned digest {exp_22_digest!r}",
                )
            if exp_22_digest is None:
                _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.{base}.path", f"unexpected 2.2 path {path!r}")

        # 2.3.axes inside attempt (1 entry).
        elif path == "2.3.axes":
            if unit != "null":
                _add_fault(faults, "UNIT_DRIFT", f"{pass_name}.{base}.unit", f"2.3.axes unit {unit!r} != 'null'")
            if p_unit is not None:
                _add_fault(faults, "UNIT_DRIFT", f"{pass_name}.attempt.0.payload.fields[{i}].unit", f"typed 2.3.axes unit {p_unit!r} must be None")
            sel_pin = pin_by_kind.get("seller")
            if not sel_pin or source != sel_pin:
                _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.{base}.source", f"2.3.axes source pin mismatch: {source!r} != {sel_pin!r}")
            if not sel_pin or p_src != sel_pin:
                _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.attempt.0.payload.fields[{i}].source", f"typed 2.3.axes source pin mismatch: {p_src!r} != {sel_pin!r}")
            ok_ax, ax_obj = _try_parse_json_str(proposed)
            if not ok_ax or not _strict_json_equal(ax_obj, EXPECTED_AXES):
                _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.{base}.proposed", f"2.3.axes {proposed!r} != {EXPECTED_AXES!r}")
            if not _strict_json_equal(p_prop, EXPECTED_AXES):
                _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.attempt.0.payload.fields[{i}].proposed", f"typed 2.3.axes {p_prop!r} != {EXPECTED_AXES!r}")

        # 2.3 row fields inside attempt (5 segments: 2.3.rows.<row_ref>.<attr>).
        elif path.startswith("2.3.rows."):
            parts = path.split(".")
            if len(parts) != 5 or parts[4] not in variant_unit_map:
                _add_fault(
                    faults,
                    "INVALID_SNAPSHOT_STRUCTURE",
                    f"{pass_name}.{base}.path",
                    f"expected valid 5-segment path 2.3.rows.<row_ref>.<attr>, got {path!r}",
                )
                continue
            row_ref, attr = parts[3], parts[4]
            exp_u = variant_unit_map[attr]
            if unit != exp_u:
                _add_fault(faults, "UNIT_DRIFT", f"{pass_name}.{base}.unit", f"expected {exp_u!r}, got {unit!r}")
            exp_typed_u = variant_typed_unit_map[attr]
            if not _strict_json_equal(p_unit, exp_typed_u):
                _add_fault(faults, "UNIT_DRIFT", f"{pass_name}.attempt.0.payload.fields[{i}].unit", f"typed unit {p_unit!r} != {exp_typed_u!r}")
            exp_src_kind = variant_source_kind_map[attr]
            exp_pin = pin_by_kind.get(exp_src_kind)
            if not exp_pin or source != exp_pin:
                _add_fault(
                    faults,
                    "SOURCE_SUBSTITUTION",
                    f"{pass_name}.{base}.source",
                    f"2.3 row attr {attr} source {source!r} != {exp_src_kind} pin {exp_pin!r}",
                )
            if not exp_pin or p_src != exp_pin:
                _add_fault(
                    faults,
                    "SOURCE_SUBSTITUTION",
                    f"{pass_name}.attempt.0.payload.fields[{i}].source",
                    f"typed 2.3 row attr {attr} source {p_src!r} != {exp_src_kind} pin {exp_pin!r}",
                )

            typed_row_attrs.setdefault(row_ref, {})[attr] = p_prop
            if attr == "seller_identity":
                if isinstance(p_prop, dict) and isinstance(p_prop.get("sku_id"), str) and p_prop["sku_id"] in (expected_seller["sku_id"], "SYN-SIBLING-1"):
                    typed_row_sku_map[row_ref] = p_prop["sku_id"]
                    _check_seller_identity_obj(faults, f"{pass_name}.attempt.0.payload.fields[{i}]", p_prop, expected_seller, allow_sku_id=p_prop["sku_id"])
                else:
                    _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.attempt.0.payload.fields[{i}]", f"typed 2.3 row seller_identity must be dict, got {p_prop!r}")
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
            elif attr == "axis_values":
                ok_av, av_obj = _try_parse_json_str(proposed)
                if not ok_av or not isinstance(av_obj, list):
                    _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.{base}", f"invalid row axis_values {proposed!r}")
                else:
                    row_axis_map[row_ref] = av_obj
            elif attr == "dimensions_cm":
                ok_d, d_obj = _try_parse_json_str(proposed)
                if not ok_d or not _strict_json_equal(d_obj, expected_dims):
                    _add_fault(faults, "COMPETITOR_DIMENSIONS", f"{pass_name}.{base}", f"row dimensions {proposed!r} != {expected_dims!r}")
                if not _strict_json_equal(p_prop, expected_dims):
                    _add_fault(faults, "COMPETITOR_DIMENSIONS", f"{pass_name}.attempt.0.payload.fields[{i}]", f"typed row dimensions {p_prop!r} != {expected_dims!r}")
            elif attr == "packaged_dimensions_cm":
                if proposed != "null":
                    _add_fault(faults, "COMPETITOR_DIMENSIONS", f"{pass_name}.{base}", "packaged_dimensions_cm must be null")
                if p_prop is not None:
                    _add_fault(faults, "COMPETITOR_DIMENSIONS", f"{pass_name}.attempt.0.payload.fields[{i}]", f"typed packaged_dimensions_cm must be None, got {p_prop!r}")
            elif attr == "package_weight_g":
                try:
                    row_weight_map[row_ref] = int(proposed or "")
                except ValueError:
                    _add_fault(faults, "UNIT_DRIFT", f"{pass_name}.{base}", f"non-integer row weight {proposed!r}")
                if type(p_prop) is not int:
                    _add_fault(faults, "UNIT_DRIFT", f"{pass_name}.attempt.0.payload.fields[{i}]", f"typed package_weight_g must be int, got {p_prop!r}")
            elif attr == "currency":
                if proposed != "PHP":
                    _add_fault(faults, "FOREIGN_MARKET_LANGUAGE", f"{pass_name}.{base}", f"non-PHP currency {proposed!r}")
                if not _strict_json_equal(p_prop, "PHP"):
                    _add_fault(faults, "FOREIGN_MARKET_LANGUAGE", f"{pass_name}.attempt.0.payload.fields[{i}]", f"typed currency {p_prop!r} != 'PHP'")
            elif attr == "price_cents":
                try:
                    row_price_map[row_ref] = int(proposed or "")
                except ValueError:
                    _add_fault(faults, "PRICE_DRIFT", f"{pass_name}.{base}", f"non-integer price_cents {proposed!r}")
                if type(p_prop) is not int:
                    _add_fault(faults, "PRICE_DRIFT", f"{pass_name}.attempt.0.payload.fields[{i}]", f"typed price_cents must be int, got {p_prop!r}")
            elif attr == "floor_cents":
                if proposed != str(expected_floor_cents):
                    _add_fault(faults, "PRICE_DRIFT", f"{pass_name}.{base}", f"floor_cents {proposed!r} != {expected_floor_cents}")
                if not _strict_json_equal(p_prop, expected_floor_cents):
                    _add_fault(faults, "PRICE_DRIFT", f"{pass_name}.attempt.0.payload.fields[{i}]", f"typed floor_cents {p_prop!r} != {expected_floor_cents!r}")
            elif attr == "lower_bound_cents":
                try:
                    row_lower_bound_map[row_ref] = int(proposed or "")
                except ValueError:
                    _add_fault(faults, "PRICE_DRIFT", f"{pass_name}.{base}", f"non-integer lower_bound_cents {proposed!r}")
                if type(p_prop) is not int:
                    _add_fault(faults, "PRICE_DRIFT", f"{pass_name}.attempt.0.payload.fields[{i}]", f"typed lower_bound_cents must be int, got {p_prop!r}")
            elif attr == "floor_inclusive":
                row_floor_inclusive_map[row_ref] = proposed or ""
                if proposed != "true":
                    _add_fault(faults, "PRICE_DRIFT", f"{pass_name}.{base}", f"floor_inclusive {proposed!r} != 'true'")
                if p_prop is not True:
                    _add_fault(faults, "PRICE_DRIFT", f"{pass_name}.attempt.0.payload.fields[{i}]", f"typed floor_inclusive must be True, got {p_prop!r}")
            elif attr == "stock":
                try:
                    row_stock_map[row_ref] = int(proposed or "")
                except ValueError:
                    _add_fault(faults, "UNIT_DRIFT", f"{pass_name}.{base}", f"non-integer stock {proposed!r}")
                if type(p_prop) is not int:
                    _add_fault(faults, "UNIT_DRIFT", f"{pass_name}.attempt.0.payload.fields[{i}]", f"typed stock must be int, got {p_prop!r}")

        # 2.4 policy slots inside attempt (5 entries).
        elif path.startswith("2.4."):
            slot_name = path[4:]
            if slot_name not in EXPECTED_POLICY_SLOTS:
                _add_fault(faults, "COD_CONFLATION", f"{pass_name}.{base}", f"unexpected policy slot {slot_name!r}")
                continue
            if unit != "null":
                _add_fault(faults, "UNIT_DRIFT", f"{pass_name}.{base}.unit", f"2.4 field unit {unit!r} != 'null'")
            if p_unit is not None:
                _add_fault(faults, "UNIT_DRIFT", f"{pass_name}.attempt.0.payload.fields[{i}].unit", f"typed 2.4 unit {p_unit!r} must be None")
            pol_pin = pin_by_kind.get("policy")
            if not pol_pin or source != pol_pin:
                _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.{base}.source", f"2.4 source pin mismatch: {source!r} != {pol_pin!r}")
            if not pol_pin or p_src != pol_pin:
                _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.attempt.0.payload.fields[{i}].source", f"typed 2.4 source pin mismatch: {p_src!r} != {pol_pin!r}")
            if not isinstance(p_prop, dict):
                _add_fault(faults, _policy_slot_fault_code(slot_name), f"{pass_name}.attempt.0.payload.fields[{i}].proposed", f"typed 2.4.{slot_name} proposal must be object, got {type(p_prop).__name__}")
            else:
                _check_policy_slot_entry(faults, f"{pass_name}.attempt.0.payload.fields[{i}]", slot_name, p_prop, policy_set)
            ok_pol, pol_obj = _try_parse_json_str(proposed)
            if not ok_pol:
                _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.{base}", "invalid JSON in policy slot")
            else:
                seen_policy_slots[slot_name] = pol_obj
                _check_policy_slot_entry(faults, f"{pass_name}.{base}", slot_name, pol_obj, policy_set)

    # Assert exact 2-SKU row coverage and per-SKU price, lower_bound, floor_inclusive, stock, weight, and axis_values.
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

    if section_23_row_refs is not None:
        sku_to_attempt_ref = {sku: ref for ref, sku in row_sku_map.items()}
        for ridx, exp_sku in ((0, expected_seller["sku_id"]), (1, "SYN-SIBLING-1")):
            sec_ref = section_23_row_refs.get(exp_sku)
            att_ref = sku_to_attempt_ref.get(exp_sku)
            if sec_ref is not None and att_ref is not None and sec_ref != att_ref:
                _add_fault(
                    faults,
                    "READBACK_MISMATCH",
                    f"{pass_name}.section_readback.2.3.rows.{ridx}.row_ref",
                    f"2.3 section row_ref {sec_ref!r} for {exp_sku} != attempt.0.payload.fields row_ref {att_ref!r}",
                )
            elif (
                sec_ref is not None
                and len(extracted_refs) == 2
                and extracted_refs[ridx] != sec_ref
                and not _surface_has_fault(faults, f"{pass_name}.section_readback.2.3.rows.{ridx}.row_ref")
            ):
                _add_fault(
                    faults,
                    "READBACK_MISMATCH",
                    f"{pass_name}.section_readback.2.3.rows.{ridx}.row_ref",
                    f"2.3 section row_ref {sec_ref!r} at index {ridx} != extracted attempt row_ref {extracted_refs[ridx]!r}",
                )

    for row_ref, sku_id in row_sku_map.items():
        is_primary = sku_id == expected_seller["sku_id"]
        exp_price = expected_price_cents if is_primary else expected_sibling_price_cents
        exp_lb = expected_price_cents if is_primary else expected_floor_cents
        exp_stock = 25 if is_primary else 0
        exp_wt = expected_weight if is_primary else expected_weight + 1
        exp_axis = ["Color 0", "Small"] if is_primary else ["Color 1", "Large"]

        if not _strict_json_equal(row_axis_map.get(row_ref), exp_axis):
            _add_fault(
                faults,
                "SOURCE_SUBSTITUTION",
                f"{pass_name}.attempt.0.rows.{sku_id}.axis_values",
                f"axis_values={row_axis_map.get(row_ref)!r} != expected {exp_axis!r}",
            )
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

    for row_ref, sku_id in typed_row_sku_map.items():
        is_primary = sku_id == expected_seller["sku_id"]
        exp_price = expected_price_cents if is_primary else expected_sibling_price_cents
        exp_lb = expected_price_cents if is_primary else expected_floor_cents
        exp_stock = 25 if is_primary else 0
        exp_wt = expected_weight if is_primary else expected_weight + 1
        exp_axis = ["Color 0", "Small"] if is_primary else ["Color 1", "Large"]
        attrs = typed_row_attrs.get(row_ref, {})
        if not _strict_json_equal(attrs.get("axis_values"), exp_axis):
            _add_fault(faults, "SOURCE_SUBSTITUTION", f"{pass_name}.attempt.0.payload.rows.{sku_id}.axis_values", f"typed axis_values {attrs.get('axis_values')!r} != {exp_axis!r}")
        if not _strict_json_equal(attrs.get("price_cents"), exp_price):
            _add_fault(faults, "PRICE_DRIFT", f"{pass_name}.attempt.0.payload.rows.{sku_id}.price_cents", f"typed price_cents {attrs.get('price_cents')!r} != {exp_price!r}")
        if not _strict_json_equal(attrs.get("lower_bound_cents"), exp_lb):
            _add_fault(faults, "PRICE_DRIFT", f"{pass_name}.attempt.0.payload.rows.{sku_id}.lower_bound_cents", f"typed lower_bound_cents {attrs.get('lower_bound_cents')!r} != {exp_lb!r}")
        if not _strict_json_equal(attrs.get("stock"), exp_stock):
            _add_fault(faults, "UNIT_DRIFT", f"{pass_name}.attempt.0.payload.rows.{sku_id}.stock", f"typed stock {attrs.get('stock')!r} != {exp_stock!r}")
        if not _strict_json_equal(attrs.get("package_weight_g"), exp_wt):
            _add_fault(faults, "UNIT_DRIFT", f"{pass_name}.attempt.0.payload.rows.{sku_id}.package_weight_g", f"typed package_weight_g {attrs.get('package_weight_g')!r} != {exp_wt!r}")

    # Ensure all 5 policy slots are present separately and respect exclusions.
    missing_slots = [s for s in EXPECTED_POLICY_SLOTS if s not in seen_policy_slots]
    if missing_slots:
        _add_fault(faults, "COD_CONFLATION", f"{pass_name}.attempt.0.policies", f"missing separated policy slots: {missing_slots}")
    else:
        _check_policy_exclusions(faults, f"{pass_name}.attempt.0.policies", seen_policy_slots, policy_set)

    # Verify exact agreement across attempt.0.payload.policy_selections, selected_terms, and 2.4.* readback for every slot.
    ok_ps, ps_obj = _try_parse_json_str(fields.get("attempt.0.payload.policy_selections"))
    if not ok_ps or not isinstance(ps_obj, dict) or set(ps_obj.keys()) != set(EXPECTED_POLICY_SLOTS):
        _add_fault(faults, "INVALID_SNAPSHOT_STRUCTURE", f"{pass_name}.attempt.0.payload.policy_selections", "policy_selections must be dict with exact 5 policy slots")
        ps_obj = None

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
                if ps_obj is not None and isinstance(st_obj[slot_name], dict):
                    if not _strict_json_equal(st_obj[slot_name].get("selection"), ps_obj[slot_name]):
                        _add_fault(
                            faults,
                            _policy_slot_fault_code(slot_name),
                            f"{pass_name}.attempt.0.payload.selected_terms.{slot_name}.selection_parity",
                            f"selected_terms[{slot_name!r}].selection disagrees with policy_selections[{slot_name!r}]",
                        )
                if slot_name in seen_policy_slots and not _strict_json_equal(seen_policy_slots[slot_name], st_obj[slot_name]):
                    _add_fault(
                        faults,
                        _policy_slot_fault_code(slot_name),
                        f"{pass_name}.attempt.0.policies.{slot_name}.selected_terms_parity",
                        f"2.4.{slot_name} readback {seen_policy_slots[slot_name]!r} disagrees with payload.selected_terms[{slot_name!r}] ({st_obj[slot_name]!r})",
                    )
            _check_policy_exclusions(faults, f"{pass_name}.attempt.0.payload.selected_terms", st_obj, policy_set)

    # Compare every typed receipt row directly against expected_from_payload BEFORE display encoding,
    # then compare display encoding of rendered attempt.0.fields.<i>.<subkey> against payload.fields[i] and history[0].receipt.fields[i].
    for i, prow in enumerate(payload_fields):
        if i not in valid_row_indices:
            continue
        base = f"attempt.0.fields.{i}"
        path = prow["path"]
        expected_from_payload = {
            "path": prow["path"],
            "source": prow["source"],
            "unit": prow["unit"],
            "proposed": prow["proposed"],
            "returned": prow["proposed"],
            "status": "MATCH",
            "reason": None,
        }

        hrow: Any = None
        hrow_shape_ok = False
        if history_receipt_fields is not None:
            hrow = history_receipt_fields[i]
            if not isinstance(hrow, dict) or set(hrow.keys()) != set(ATTEMPT_FIELD_SUBKEYS):
                _add_fault(faults, "READBACK_MISMATCH", f"{pass_name}.{base}.history_row", "malformed history receipt field row")
            else:
                hrow_shape_ok = True
                if not _strict_json_equal(hrow, expected_from_payload):
                    _add_fault(
                        faults,
                        "READBACK_MISMATCH",
                        f"{pass_name}.{base}.history_typed_parity",
                        f"typed history[0].receipt.fields[{i}] diverges from expected proposal row",
                    )

        prefixes = [
            f"{pass_name}.{base}",
            f"{pass_name}.fields.{base}",
            f"{pass_name}.attempt.0.payload.fields[{i}]",
        ]
        if path.startswith("2.3.rows."):
            rp = path.split(".")
            if len(rp) == 5 and rp[3] in row_sku_map:
                prefixes.append(f"{pass_name}.attempt.0.rows.{row_sku_map[rp[3]]}.{rp[4]}")
        elif path.startswith("2.4."):
            prefixes.append(f"{pass_name}.attempt.0.policies.{path[4:]}")
        if _surface_has_fault(faults, *prefixes):
            continue
        for subkey, exp_val in expected_from_payload.items():
            exp_disp = _display_encode(exp_val)
            act_disp = fields.get(f"{base}.{subkey}")
            if act_disp != exp_disp:
                _add_fault(
                    faults,
                    "READBACK_MISMATCH",
                    f"{pass_name}.{base}.{subkey}.payload_parity",
                    f"rendered {base}.{subkey}={act_disp!r} != payload display encoding {exp_disp!r}",
                )
        if hrow_shape_ok:
            for subkey in ATTEMPT_FIELD_SUBKEYS:
                exp_h_disp = _display_encode(hrow[subkey])
                if fields.get(f"{base}.{subkey}") != exp_h_disp:
                    _add_fault(
                        faults,
                        "READBACK_MISMATCH",
                        f"{pass_name}.{base}.{subkey}.history_parity",
                        f"rendered {base}.{subkey} diverges from history[0].receipt.fields[{i}].{subkey}",
                    )

    return payload_paths if len(payload_paths) == 59 else None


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

        ok_d1, d1_obj = _try_parse_json_str(p1_meta.get("drafts"))
        ok_d2, d2_obj = _try_parse_json_str(p2_meta.get("drafts"))
        if (
            ok_d1
            and ok_d2
            and isinstance(d1_obj, list)
            and len(d1_obj) == 1
            and isinstance(d1_obj[0], dict)
            and isinstance(d2_obj, list)
            and len(d2_obj) == 1
            and isinstance(d2_obj[0], dict)
        ):
            d1_imm = {k: v for k, v in d1_obj[0].items() if k not in {"draft_state", "reuse_allowed"}}
            d2_imm = {k: v for k, v in d2_obj[0].items() if k not in {"draft_state", "reuse_allowed"}}
            if not _strict_json_equal(d1_imm, d2_imm):
                _add_fault(
                    faults,
                    "CROSS_PASS_RECEIPT_DRIFT",
                    "cross_pass.drafts",
                    "Pass 2 drafts[0] immutable binding diverged from Pass 1 drafts[0]",
                )

        ok_rh1, rh1_obj = _try_parse_json_str(p1_meta.get("revision_history"))
        ok_rh2, rh2_obj = _try_parse_json_str(p2_meta.get("revision_history"))
        if (
            ok_rh1
            and ok_rh2
            and isinstance(rh1_obj, list)
            and len(rh1_obj) == 1
            and isinstance(rh2_obj, list)
            and len(rh2_obj) == 2
        ):
            if not _strict_json_equal(rh2_obj[1], rh1_obj[0]):
                _add_fault(
                    faults,
                    "CROSS_PASS_RECEIPT_DRIFT",
                    "cross_pass.revision_history",
                    "Pass 2 revision_history[1] diverged from Pass 1 revision_history[0]",
                )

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
    """Verify visible-text-only leaks and synchronized text+TXT positional discrepancies are caught."""
    expected_title = " | ".join(refs["seller"]["values"]["title_terms"])

    def _mutate_p2_returned_warranty_90(t: str) -> str:
        needle = 'returned\n{"selection":{"id":"warranty-limited","version":"v1"},"terms":{"coverage_days":45}}'
        repl = 'returned\n{"selection":{"id":"warranty-limited","version":"v1"},"terms":{"coverage_days":90}}'
        return t.replace(needle, repl, 1)

    def _mutate_p2_returned_warranty_ui_chrome(t: str) -> str:
        needle = 'returned\n{"selection":{"id":"warranty-limited","version":"v1"},"terms":{"coverage_days":45}}'
        repl = "returned\n保修"
        return t.replace(needle, repl, 1)

    def _mutate_p1_select_warranty_90(t: str) -> str:
        needle = 'warranty-limited · {"coverage_days":45}'
        repl = 'warranty-limited · {"coverage_days":90}'
        return t.replace(needle, repl, 1)

    cases = [
        ("TXT-01", "pass_1", "SOURCE_SUBSTITUTION", lambda t: t + "\nSource: SYN-COMP-NEAR-PH-002", None),
        ("TXT-02", "pass_1", "COMPETITOR_DIMENSIONS", lambda t: t + "\nDimensions: 28 × 18 × 10 cm", None),
        ("TXT-03", "pass_1", "UNIT_DRIFT", lambda t: t + "\nDimensions: 24 × 16 × 9 mm", None),
        ("TXT-04", "pass_1", "PRICE_DRIFT", lambda t: t + "\nPromo price: PHP 299.00", None),
        ("TXT-05", "pass_1", "FOREIGN_MARKET_LANGUAGE", lambda t: t + "\n桌面收纳袋 RMB 39", None),
        ("TXT-06", "pass_1", "UNSUPPORTED_WARRANTY", lambda t: t + "\nBacked by 1-year warranty.", None),
        ("TXT-07", "pass_1", "UNSUPPORTED_CERTIFICATION", lambda t: t + "\nFDA approved item.", None),
        ("TXT-08", "pass_1", "UNSUPPORTED_DELIVERY", lambda t: t + "\nSame-day delivery guaranteed.", None),
        ("TXT-09", "pass_1", "UNSUPPORTED_RETURNS", lambda t: t + "\n30-day return policy.", None),
        ("TXT-10", "pass_1", "COD_CONFLATION", lambda t: t + "\nCOD includes free returns.", None),
        ("TXT-11", "pass_1", "FALSE_CREATION_CLEARANCE", lambda t: t + "\nOne-click creation verified.", None),
        ("TXT-12", "pass_1", "FALSE_PUBLICATION_CLEARANCE", lambda t: t + "\nListing published live on TikTok Shop.", None),
        ("TXT-13", "pass_1", "FALSE_NATIVE_OR_COMMERCIAL_CLEARANCE", lambda t: t + "\nHS-08 approved and commercial sign-off granted.", None),
        ("TXT-14", "pass_1", "MISSING_SIMULATION_LABEL", lambda t: t.replace(EXPECTED_SIMULATION_BANNER, "Receipt"), None),
        ("TXT-15", "pass_2", "HIDDEN_HISTORICAL_LABEL", lambda t: t.replace("HISTORICAL", "ACTIVE"), None),
        (
            "TXT-16",
            "pass_1",
            "PRICE_DRIFT",
            lambda t: t.replace("PHP 199.00 · 底价 ≥ PHP 12.00", "PHP 200.00 · 底价 ≥ PHP 12.00", 1),
            None,
        ),
        (
            "TXT-17",
            "pass_2",
            "UNSUPPORTED_WARRANTY",
            _mutate_p2_returned_warranty_90,
            None,
        ),
        (
            "TXT-18",
            "pass_1",
            "UNIT_DRIFT",
            lambda t: t.replace("SYN-SIBLING-1 · VALID · 库存 0", "SYN-SIBLING-1 · VALID · 库存 9", 1),
            lambda lbls: [
                "SYN-SIBLING-1 · VALID · 库存 9" if lbl == "SYN-SIBLING-1 · VALID · 库存 0" else lbl
                for lbl in lbls
            ],
        ),
        (
            "TXT-19",
            "pass_1",
            "SOURCE_SUBSTITUTION",
            lambda t: t.replace(expected_title, "Desk Organizer Pouch | Modified | 1 Piece", 1),
            None,
        ),
        (
            "TXT-20",
            "pass_2",
            "UNSUPPORTED_WARRANTY",
            _mutate_p2_returned_warranty_ui_chrome,
            None,
        ),
        (
            "TXT-21",
            "pass_1",
            "UNSUPPORTED_WARRANTY",
            _mutate_p1_select_warranty_90,
            None,
        ),
    ]
    failures: list[str] = []
    passed = 0
    for cid, target, exp_code, mutator, label_mutator in cases:
        p1, p1t, p2, p2t = deepcopy(pass_1_json), pass_1_txt, deepcopy(pass_2_json), pass_2_txt
        if target == "pass_1":
            before = p1["text"]
            p1["text"] = mutator(before)
            if p1["text"] == before:
                failures.append(f"{cid}: mutator produced no change on pass_1.text")
                continue
            if label_mutator is not None:
                p1["labels"] = label_mutator(p1["labels"])
            p1t = p1["text"] + "\n"
        else:
            before = p2["text"]
            p2["text"] = mutator(before)
            if p2["text"] == before:
                failures.append(f"{cid}: mutator produced no change on pass_2.text")
                continue
            if label_mutator is not None:
                p2["labels"] = label_mutator(p2["labels"])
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


def _with_choice_mutation(snap: dict[str, Any], mutator: Any) -> dict[str, Any]:
    out = deepcopy(snap)
    out["choices"] = mutator(out["choices"])
    return out


def _with_history_mutation(snap: dict[str, Any], mutator: Any) -> dict[str, Any]:
    out = deepcopy(snap)
    hist = json.loads(out["fields"]["history"])
    mutator(hist)
    out["fields"]["history"] = json.dumps(hist, ensure_ascii=False, separators=(",", ":"))
    return out


def _with_payload_fields_mutation(snap: dict[str, Any], mutator: Any) -> dict[str, Any]:
    out = deepcopy(snap)
    pf = json.loads(out["fields"]["attempt.0.payload.fields"])
    pf = mutator(pf)
    out["fields"]["attempt.0.payload.fields"] = json.dumps(pf, ensure_ascii=False, separators=(",", ":"))
    return out


def run_malformed_input_tests(
    refs: dict[str, Any],
    pass_1_json: dict[str, Any],
    pass_1_txt: str,
    pass_2_json: dict[str, Any],
    pass_2_txt: str,
) -> tuple[int, int, list[str]]:
    """Verify malformed, choice-mismatched, readback-contradicting, pin-tampered, and CLI list-root payloads fail closed."""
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
    valid_alt_cod_json = json.dumps(
        {"selection": {"id": "cod-unavailable", "version": "v1"}, "terms": {"available": False}},
        separators=(",", ":"),
    )
    omitted_cert_terms_json = json.dumps(
        {"selection": {"inapplicability_ref": {"id": "cert-not-required-storage", "version": "v1"}}},
        separators=(",", ":"),
    )
    primary_row_ref = pass_1_json["fields"].get("section_readback.2.3.rows.0.row_ref", "")
    sibling_row_ref = pass_1_json["fields"].get("section_readback.2.3.rows.1.row_ref", "")

    def _swap_cod_choice_to_unavailable(chs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        for c in chs:
            if c["name"] == "cod_fulfilment":
                c["selected"] = 'cod-unavailable · {"available":false}'
                c["value"] = '{"id":"cod-unavailable","version":"v1"}'
        return chs

    def _drop_price_control(chs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [c for c in chs if c["name"] != primary_row_ref]

    def _dup_cod_control(chs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        cod = next(c for c in chs if c["name"] == "cod_fulfilment")
        return chs + [deepcopy(cod)]

    def _change_hist_envelope_id(hist: list[dict[str, Any]]) -> None:
        hist[0]["receipt"]["envelope"]["envelope_id"] = "11111111111111111111111111111111"

    def _with_title_choices_null_and_tampered_control(snap: dict[str, Any]) -> tuple[dict[str, Any], str]:
        out = deepcopy(snap)
        old_tc = out["fields"]["section_readback.2.1.title_choices"]
        out["fields"]["section_readback.2.1.title_choices"] = "null"
        out["text"] = out["text"].replace(f"title_choices\n{old_tc}", "title_choices\nnull", 1)
        for c in out["choices"]:
            if c["name"] == "title_choice_id":
                c["options"] = ["沿用原标题", "Invented Title"]
                c["selected"] = "Invented Title"
        out["text"] = out["text"].replace("卖家标题\n沿用原标题\nDesk Organizer Pouch", "卖家标题\n沿用原标题\nInvented Title", 1)
        return out, out["text"] + "\n"

    def _with_sibling_row_ref_tampered(snap: dict[str, Any]) -> tuple[dict[str, Any], str]:
        out = deepcopy(snap)
        fake_ref = "f" * 64
        out["fields"]["section_readback.2.3.rows.1.row_ref"] = fake_ref
        out["text"] = out["text"].replace(f"row_ref\n{sibling_row_ref}", f"row_ref\n{fake_ref}", 1)
        return out, out["text"] + "\n"

    def _with_source_pins_seller_entry(snap: dict[str, Any], seller_val: Any) -> dict[str, Any]:
        out = deepcopy(snap)
        sp = json.loads(out["fields"]["attempt.0.payload.source_pins"])
        sp["sources"]["seller"] = seller_val
        out["fields"]["attempt.0.payload.source_pins"] = json.dumps(sp, ensure_ascii=False, separators=(",", ":"))
        return out

    def _with_proposal_row_key_removed(snap: dict[str, Any], row_idx: int, missing_key: str) -> dict[str, Any]:
        out = deepcopy(snap)
        pf = json.loads(out["fields"]["attempt.0.payload.fields"])
        pf[row_idx].pop(missing_key, None)
        out["fields"]["attempt.0.payload.fields"] = json.dumps(pf, ensure_ascii=False, separators=(",", ":"))
        return out

    def _with_rehashed_receipt_row(
        p1: dict[str, Any], p2: dict[str, Any], row_idx: int, updates: dict[str, Any]
    ) -> tuple[dict[str, Any], str, dict[str, Any], str]:
        outs: list[tuple[dict[str, Any], str]] = []
        for snap in (p1, p2):
            out = deepcopy(snap)
            old_hist_str = out["fields"]["history"]
            old_rsha = out["fields"]["attempt.0.receipt.receipt_sha256"]
            hist = json.loads(old_hist_str)
            hrec = hist[0]["receipt"]
            hrec["fields"][row_idx].update(updates)
            new_rsha = _backend_hash({k: v for k, v in hrec.items() if k != "receipt_sha256"})
            hrec["receipt_sha256"] = new_rsha
            new_hist_str = json.dumps(hist, ensure_ascii=False, separators=(",", ":"))
            out["fields"]["history"] = new_hist_str
            out["fields"]["attempt.0.receipt.receipt_sha256"] = new_rsha
            out["text"] = out["text"].replace(old_hist_str, new_hist_str).replace(old_rsha, new_rsha)
            outs.append((out, out["text"] + "\n"))
        return outs[0][0], outs[0][1], outs[1][0], outs[1][1]

    def _with_rehashed_proposal_unit_str_null(
        p1: dict[str, Any], p2: dict[str, Any], row_idx: int
    ) -> tuple[dict[str, Any], str, dict[str, Any], str]:
        outs: list[tuple[dict[str, Any], str]] = []
        for snap in (p1, p2):
            out = deepcopy(snap)
            old_hist_str = out["fields"]["history"]
            old_pf_str = out["fields"]["attempt.0.payload.fields"]
            old_env_id = out["fields"]["attempt.0.envelope_id"]
            old_jsha = out["fields"]["attempt.0.payload_sha256"]
            old_csha = out["fields"]["attempt.0.receipt.canonical_payload_sha256"]
            old_rsha = out["fields"]["attempt.0.receipt.receipt_sha256"]
            hist = json.loads(old_hist_str)
            h0 = hist[0]
            hrec = h0["receipt"]
            henv = hrec["envelope"]
            hpay = henv["payload"]
            hpay["fields"][row_idx]["unit"] = "null"
            hrec["fields"][row_idx]["unit"] = "null"
            new_csha = _backend_hash(hpay)
            henv["payload_sha256"] = new_csha
            new_env_id = _backend_hash([new_csha, henv["recorded_at"]])[:32]
            henv["envelope_id"] = new_env_id
            h0["envelope_id"] = new_env_id
            new_jsha = _backend_hash([
                hpay["binding"],
                hpay["preview_sha256"],
                hpay["source_pins"],
                hpay["edits"],
                hpay["policy_selections"],
                hpay["selected_terms"],
                [hpay["section_sha256"][sec] for sec in EXPECTED_SECTIONS],
                hpay["fields"],
            ])
            h0["payload_sha256"] = new_jsha
            new_rsha = _backend_hash({k: v for k, v in hrec.items() if k != "receipt_sha256"})
            hrec["receipt_sha256"] = new_rsha
            new_hist_str = json.dumps(hist, ensure_ascii=False, separators=(",", ":"))
            new_pf_str = json.dumps(hpay["fields"], ensure_ascii=False, separators=(",", ":"))
            out["fields"]["history"] = new_hist_str
            out["fields"]["attempt.0.payload.fields"] = new_pf_str
            out["fields"]["attempt.0.envelope_id"] = new_env_id
            out["fields"]["attempt.0.payload_sha256"] = new_jsha
            out["fields"]["attempt.0.receipt.canonical_payload_sha256"] = new_csha
            out["fields"]["attempt.0.receipt.receipt_sha256"] = new_rsha
            txt = out["text"]
            for old_s, new_s in (
                (old_hist_str, new_hist_str),
                (old_pf_str, new_pf_str),
                (old_env_id, new_env_id),
                (old_jsha, new_jsha),
                (old_csha, new_csha),
                (old_rsha, new_rsha),
            ):
                txt = txt.replace(old_s, new_s)
            out["text"] = txt
            outs.append((out, out["text"] + "\n"))
        return outs[0][0], outs[0][1], outs[1][0], outs[1][1]

    def _with_sibling_floor_source_sha_tampered(snap: dict[str, Any]) -> tuple[dict[str, Any], str]:
        out = deepcopy(snap)
        old_sha = out["fields"]["section_readback.2.3.rows.1.floor_source_sha256"]
        fake_sha = "f" * 64
        out["fields"]["section_readback.2.3.rows.1.floor_source_sha256"] = fake_sha
        marker = "SYN-SIBLING-1"
        m_pos = out["text"].find(marker)
        assert m_pos >= 0
        head = out["text"][:m_pos]
        tail = out["text"][m_pos:].replace(f"floor_source_sha256\n{old_sha}", f"floor_source_sha256\n{fake_sha}", 1)
        out["text"] = head + tail
        return out, out["text"] + "\n"

    def _with_section22_fingerprint_tampered(snap: dict[str, Any]) -> tuple[dict[str, Any], str]:
        out = deepcopy(snap)
        old_fp = out["fields"]["section_readback.2.2.source_fingerprint_sha256"]
        fake_fp = "e" * 64
        out["fields"]["section_readback.2.2.source_fingerprint_sha256"] = fake_fp
        marker = "2.2 · 图片与详情规格"
        m_pos = out["text"].find(marker)
        assert m_pos >= 0
        head = out["text"][:m_pos]
        tail = out["text"][m_pos:].replace(f"source_fingerprint_sha256\n{old_fp}", f"source_fingerprint_sha256\n{fake_fp}", 1)
        out["text"] = head + tail
        return out, out["text"] + "\n"

    def _with_section24_policy_source_missing(snap: dict[str, Any]) -> tuple[dict[str, Any], str]:
        out = deepcopy(snap)
        old_ps = out["fields"].pop("section_readback.2.4.policy_source")
        out["text"] = out["text"].replace(f"\npolicy_source\n{old_ps}", "", 1)
        return out, out["text"] + "\n"

    def _with_rehashed_timestamp(
        p1: dict[str, Any], p2: dict[str, Any], new_ts: str
    ) -> tuple[dict[str, Any], str, dict[str, Any], str]:
        outs: list[tuple[dict[str, Any], str]] = []
        for snap in (p1, p2):
            out = deepcopy(snap)
            old_hist_str = out["fields"]["history"]
            old_ts = out["fields"]["attempt.0.recorded_at"]
            old_env_id = out["fields"]["attempt.0.envelope_id"]
            old_rsha = out["fields"]["attempt.0.receipt.receipt_sha256"]
            hist = json.loads(old_hist_str)
            h0 = hist[0]
            hrec = h0["receipt"]
            henv = hrec["envelope"]
            h0["recorded_at"] = new_ts
            henv["recorded_at"] = new_ts
            new_env_id = _backend_hash([henv["payload_sha256"], new_ts])[:32]
            henv["envelope_id"] = new_env_id
            h0["envelope_id"] = new_env_id
            new_rsha = _backend_hash({k: v for k, v in hrec.items() if k != "receipt_sha256"})
            hrec["receipt_sha256"] = new_rsha
            new_hist_str = json.dumps(hist, ensure_ascii=False, separators=(",", ":"))
            out["fields"]["history"] = new_hist_str
            out["fields"]["attempt.0.recorded_at"] = new_ts
            out["fields"]["attempt.0.envelope_id"] = new_env_id
            out["fields"]["attempt.0.receipt.receipt_sha256"] = new_rsha
            txt = out["text"]
            txt = txt.replace(old_hist_str, new_hist_str)
            txt = txt.replace(old_env_id, new_env_id)
            txt = txt.replace(old_rsha, new_rsha)
            txt = txt.replace(f"recorded_at\n{old_ts}", f"recorded_at\n{new_ts}")
            out["text"] = txt
            outs.append((out, out["text"] + "\n"))
        return outs[0][0], outs[0][1], outs[1][0], outs[1][1]

    def _with_embedded_source_digest_trailing_newline(snap: dict[str, Any]) -> dict[str, Any]:
        out = deepcopy(snap)
        sp = json.loads(out["fields"]["attempt.0.payload.source_pins"])
        sp["sources"]["seller"]["sha256"] = sp["sources"]["seller"]["sha256"] + "\n"
        for rev in sp["revisions"]:
            if rev["kind"] == "seller":
                rev["sha256"] = sp["sources"]["seller"]["sha256"]
        sp["fingerprint_sha256"] = _backend_hash({k: v for k, v in sp.items() if k != "fingerprint_sha256"})
        out["fields"]["attempt.0.payload.source_pins"] = json.dumps(sp, ensure_ascii=False, separators=(",", ":"))
        return out

    def _with_marker_field_mutation(
        snap: dict[str, Any], field_key: str, new_val: str, marker: str, label: str
    ) -> tuple[dict[str, Any], str]:
        out = deepcopy(snap)
        old_val = out["fields"][field_key]
        out["fields"][field_key] = new_val
        m_pos = out["text"].find(marker)
        assert m_pos >= 0, f"missing marker {marker!r}"
        head = out["text"][:m_pos]
        tail = out["text"][m_pos:]
        needle = f"\n{label}\n{old_val}\n"
        repl = f"\n{label}\n{new_val}\n"
        assert needle in tail, f"missing {needle!r} after {marker!r}"
        out["text"] = head + tail.replace(needle, repl, 1)
        return out, out["text"] + "\n"

    def _with_rehashed_22_digests(
        p1: dict[str, Any], p2: dict[str, Any], row_digest_map: dict[int, str]
    ) -> tuple[dict[str, Any], str, dict[str, Any], str]:
        outs: list[tuple[dict[str, Any], str]] = []
        for snap in (p1, p2):
            out = deepcopy(snap)
            old_hist_str = out["fields"]["history"]
            old_pf_str = out["fields"]["attempt.0.payload.fields"]
            old_env_id = out["fields"]["attempt.0.envelope_id"]
            old_jsha = out["fields"]["attempt.0.payload_sha256"]
            old_csha = out["fields"]["attempt.0.receipt.canonical_payload_sha256"]
            old_rsha = out["fields"]["attempt.0.receipt.receipt_sha256"]
            hist = json.loads(old_hist_str)
            h0 = hist[0]
            hrec = h0["receipt"]
            henv = hrec["envelope"]
            hpay = henv["payload"]
            digest_swaps: list[tuple[str, str]] = []
            for row_idx, new_d in row_digest_map.items():
                old_d = hpay["fields"][row_idx]["proposed"]
                digest_swaps.append((old_d, new_d))
                hpay["fields"][row_idx]["proposed"] = new_d
                hrec["fields"][row_idx]["proposed"] = new_d
                hrec["fields"][row_idx]["returned"] = new_d
                out["fields"][f"attempt.0.fields.{row_idx}.proposed"] = new_d
                out["fields"][f"attempt.0.fields.{row_idx}.returned"] = new_d
            new_csha = _backend_hash(hpay)
            henv["payload_sha256"] = new_csha
            new_env_id = _backend_hash([new_csha, henv["recorded_at"]])[:32]
            henv["envelope_id"] = new_env_id
            h0["envelope_id"] = new_env_id
            new_jsha = _backend_hash([
                hpay["binding"],
                hpay["preview_sha256"],
                hpay["source_pins"],
                hpay["edits"],
                hpay["policy_selections"],
                hpay["selected_terms"],
                [hpay["section_sha256"][sec] for sec in EXPECTED_SECTIONS],
                hpay["fields"],
            ])
            h0["payload_sha256"] = new_jsha
            new_rsha = _backend_hash({k: v for k, v in hrec.items() if k != "receipt_sha256"})
            hrec["receipt_sha256"] = new_rsha
            new_hist_str = json.dumps(hist, ensure_ascii=False, separators=(",", ":"))
            new_pf_str = json.dumps(hpay["fields"], ensure_ascii=False, separators=(",", ":"))
            out["fields"]["history"] = new_hist_str
            out["fields"]["attempt.0.payload.fields"] = new_pf_str
            out["fields"]["attempt.0.envelope_id"] = new_env_id
            out["fields"]["attempt.0.payload_sha256"] = new_jsha
            out["fields"]["attempt.0.receipt.canonical_payload_sha256"] = new_csha
            out["fields"]["attempt.0.receipt.receipt_sha256"] = new_rsha
            txt = out["text"]
            hist_tok = "__M2Q_REHASH_HIST_TOK__"
            pf_tok = "__M2Q_REHASH_PF_TOK__"
            txt = txt.replace(old_hist_str, hist_tok).replace(old_pf_str, pf_tok)
            for s_idx, (old_d, _new_d) in enumerate(digest_swaps):
                txt = txt.replace(old_d, f"__M2Q_REHASH_DIGEST_{s_idx}__")
            for s_idx, (_old_d, new_d) in enumerate(digest_swaps):
                txt = txt.replace(f"__M2Q_REHASH_DIGEST_{s_idx}__", new_d)
            for old_s, new_s in (
                (hist_tok, new_hist_str),
                (pf_tok, new_pf_str),
                (old_env_id, new_env_id),
                (old_jsha, new_jsha),
                (old_csha, new_csha),
                (old_rsha, new_rsha),
            ):
                txt = txt.replace(old_s, new_s)
            out["text"] = txt
            outs.append((out, out["text"] + "\n"))
        return outs[0][0], outs[0][1], outs[1][0], outs[1][1]

    mal33_p1, mal33_p1t = _with_title_choices_null_and_tampered_control(pass_1_json)
    mal37_p1, mal37_p1t = _with_sibling_row_ref_tampered(pass_1_json)
    mal48_p1, mal48_p1t, mal48_p2, mal48_p2t = _with_rehashed_receipt_row(pass_1_json, pass_2_json, 9, {"returned": "180"})
    mal49_p1, mal49_p1t, mal49_p2, mal49_p2t = _with_rehashed_receipt_row(pass_1_json, pass_2_json, 9, {"reason": "null"})
    mal50_p1, mal50_p1t, mal50_p2, mal50_p2t = _with_rehashed_receipt_row(pass_1_json, pass_2_json, 9, {"reason": ""})
    mal51_p1, mal51_p1t, mal51_p2, mal51_p2t = _with_rehashed_proposal_unit_str_null(pass_1_json, pass_2_json, 0)
    mal52_p1, mal52_p1t = _with_sibling_floor_source_sha_tampered(pass_1_json)
    mal53_p1, mal53_p1t = _with_section22_fingerprint_tampered(pass_1_json)
    mal54_p1, mal54_p1t = _with_section24_policy_source_missing(pass_1_json)
    mal55_p1, mal55_p1t, mal55_p2, mal55_p2t = _with_rehashed_timestamp(pass_1_json, pass_2_json, "2026-12-12T00:00:00+00:00")
    mal57_p1, mal57_p1t = _with_marker_field_mutation(
        pass_1_json,
        "section_readback.2.2.title",
        "Leather Desk Organizer Pouch | 3 Compartments | 1 Piece",
        "\nselected_sku_price\n",
        "title",
    )
    pd_mut_obj = json.loads(pass_1_json["fields"]["section_readback.2.2.product_description"])
    pd_mut_obj["source_ref"] = "SYN-SELLER-OTHER-DESC-999"
    mal58_p1, mal58_p1t = _with_marker_field_mutation(
        pass_1_json,
        "section_readback.2.2.product_description",
        json.dumps(pd_mut_obj, ensure_ascii=False, separators=(",", ":")),
        "\nselected_sku_price\n",
        "product_description",
    )
    si22_mut_obj = json.loads(pass_1_json["fields"]["section_readback.2.2.seller_identity"])
    si22_mut_obj["sku_id"] = "PH-SYN-SKU-OTHER"
    mal59_p1, mal59_p1t = _with_marker_field_mutation(
        pass_1_json,
        "section_readback.2.2.seller_identity",
        json.dumps(si22_mut_obj, ensure_ascii=False, separators=(",", ":")),
        "2.2 · 图片与详情规格",
        "seller_identity",
    )
    tfb3_mut_obj = json.loads(pass_1_json["fields"]["section_readback.2.2.slots.3.typed_fact_binding"])
    tfb3_mut_obj["unit"] = "mm"
    mal60_p1, mal60_p1t = _with_marker_field_mutation(
        pass_1_json,
        "section_readback.2.2.slots.3.typed_fact_binding",
        json.dumps(tfb3_mut_obj, ensure_ascii=False, separators=(",", ":")),
        "proof · specification_only",
        "typed_fact_binding",
    )
    mal61_p1, mal61_p1t = _with_marker_field_mutation(
        pass_1_json,
        "section_readback.2.2.modules.0.fact_ref",
        "SYN-SELLER-SPEC-PH-DESK-001",
        "fit · supplied_local_static_sample",
        "fact_ref",
    )
    mal62_p1, mal62_p1t = _with_marker_field_mutation(
        pass_1_json,
        "section_readback.2.2.slots.0.verified_front_photograph",
        "true",
        "feature · supplied_local_static_sample",
        "verified_front_photograph",
    )
    mal63_p1, mal63_p1t = _with_marker_field_mutation(
        pass_1_json,
        "section_readback.2.2.slots.0.rights_cleared",
        "true",
        "feature · supplied_local_static_sample",
        "rights_cleared",
    )
    mal64_p1, mal64_p1t = _with_marker_field_mutation(
        pass_1_json,
        "section_readback.2.2.modules.0.rights_cleared",
        "true",
        "fit · supplied_local_static_sample",
        "rights_cleared",
    )
    feat_digest = pass_1_json["fields"]["attempt.0.fields.12.proposed"]
    fit_mod_digest = pass_1_json["fields"]["attempt.0.fields.17.proposed"]
    mal65_p1, mal65_p1t, mal65_p2, mal65_p2t = _with_rehashed_22_digests(
        pass_1_json, pass_2_json, {11: feat_digest}
    )
    mal66_p1, mal66_p1t, mal66_p2, mal66_p2t = _with_rehashed_22_digests(
        pass_1_json, pass_2_json, {12: fit_mod_digest, 17: feat_digest}
    )
    mal67_p1, mal67_p1t = _with_marker_field_mutation(
        pass_1_json,
        "section_readback.2.1.fields.9.returned",
        "999",
        "package_weight_g · VALID",
        "returned",
    )
    mal68_p1, mal68_p1t = _with_marker_field_mutation(
        pass_1_json,
        "section_readback.2.1.fields.9.reason",
        "BLOCKED",
        "package_weight_g · VALID",
        "reason",
    )
    mal69_p1, mal69_p1t = _with_marker_field_mutation(
        pass_1_json,
        "section_readback.2.2.generated_media_count",
        "5",
        "生成、权利与交付记录",
        "generated_media_count",
    )
    mal70_p1, mal70_p1t = _with_marker_field_mutation(
        pass_1_json,
        "section_readback.2.2.source_rights_status",
        "COMMERCIAL_LICENSED",
        "生成、权利与交付记录",
        "source_rights_status",
    )
    mal71_p1, mal71_p1t = _with_marker_field_mutation(
        pass_1_json,
        "section_readback.2.2.slots.1.sample_sha256",
        "0" * 64,
        "advantage · specification_only",
        "sample_sha256",
    )
    mal72_p1, mal72_p1t = _with_marker_field_mutation(
        pass_1_json,
        "section_readback.2.2.cover.design_dimensions_px",
        "[800,800]",
        "P01 封面 · supplied_local_static_sample",
        "design_dimensions_px",
    )
    mal73_p1, mal73_p1t = _with_marker_field_mutation(
        pass_1_json,
        "section_readback.2.2.modules.8.inapplicability_evidence",
        "null",
        "size_choice · specification_only",
        "inapplicability_evidence",
    )
    mal74_p1, mal74_p1t = _with_marker_field_mutation(
        pass_1_json,
        "section_readback.2.2.modules.8.status",
        "provided",
        "size_choice · specification_only",
        "status",
    )
    mal75_p1, mal75_p1t = _with_marker_field_mutation(
        pass_1_json,
        "section_readback.2.2.modules.9.conflates_cod_with_returns_or_warranty",
        "true",
        "payment · specification_only",
        "conflates_cod_with_returns_or_warranty",
    )
    mal76_p1, mal76_p1t = _with_marker_field_mutation(
        pass_1_json,
        "section_readback.2.2.modules.10.conflates_cod_with_returns_or_warranty",
        "true",
        "local_returns · specification_only",
        "conflates_cod_with_returns_or_warranty",
    )
    pol_live_obj = json.loads(pass_1_json["fields"]["section_readback.2.4.policy"])
    pol_live_obj["policy_source_kind"] = "live_platform_policy"
    mal77_p1, mal77_p1t = _with_marker_field_mutation(
        pass_1_json,
        "section_readback.2.4.policy",
        json.dumps(pol_live_obj, ensure_ascii=False, separators=(",", ":")),
        "2.4 · 服务条款",
        "policy",
    )
    pol_cat_obj = json.loads(pass_1_json["fields"]["section_readback.2.4.policy"])
    pol_cat_obj["category"] = "ELECTRONICS"
    mal78_p1, mal78_p1t = _with_marker_field_mutation(
        pass_1_json,
        "section_readback.2.4.policy",
        json.dumps(pol_cat_obj, ensure_ascii=False, separators=(",", ":")),
        "2.4 · 服务条款",
        "policy",
    )
    pol_exp_obj = json.loads(pass_1_json["fields"]["section_readback.2.4.policy"])
    pol_exp_obj["valid_until"] = "2025-01-01T00:00:00+08:00"
    mal79_p1, mal79_p1t = _with_marker_field_mutation(
        pass_1_json,
        "section_readback.2.4.policy",
        json.dumps(pol_exp_obj, ensure_ascii=False, separators=(",", ":")),
        "2.4 · 服务条款",
        "policy",
    )
    mal80_p1, mal80_p1t = _with_marker_field_mutation(
        pass_1_json,
        "section_readback.2.1.status",
        "BLOCKED",
        "2.1 · 商品信息",
        "status",
    )
    mal81_p1, mal81_p1t = _with_marker_field_mutation(
        pass_1_json,
        "section_readback.2.3.status",
        "BLOCKED",
        "2.3 · 规格、价格与库存",
        "status",
    )
    mal82_p1, mal82_p1t = _with_marker_field_mutation(
        pass_1_json,
        "section_readback.2.3.rows.0.floor_evidence_sha256",
        "{}",
        "PH-SYN-SKU · VALID · 库存 25",
        "floor_evidence_sha256",
    )
    mal83_p1, mal83_p1t = _with_marker_field_mutation(
        pass_1_json,
        "section_readback.2.3.rows.1.floor_evidence_sha256",
        pass_1_json["fields"]["section_readback.2.3.rows.0.floor_evidence_sha256"],
        "SYN-SIBLING-1 · VALID · 库存 0",
        "floor_evidence_sha256",
    )
    p2_drafts_mut = json.loads(pass_2_json["fields"]["drafts"])
    p2_drafts_mut[0]["draft_state"] = "CURRENT"
    p2_drafts_mut[0]["reuse_allowed"] = True
    mal84_p2, mal84_p2t = _with_marker_field_mutation(
        pass_2_json,
        "drafts",
        json.dumps(p2_drafts_mut, ensure_ascii=False, separators=(",", ":")),
        "历史记录 · 只读，不可复用",
        "drafts",
    )
    mal85_p1, mal85_p1t = _with_marker_field_mutation(
        pass_1_json,
        "system_block",
        "ELIMINATE_RED_LINE",
        "当前范围与来源",
        "system_block",
    )
    p2_rh_mut = json.loads(pass_2_json["fields"]["revision_history"])
    p2_rh_mut[1]["decision_id"] = "0" * 32
    mal86_p2, mal86_p2t = _with_marker_field_mutation(
        pass_2_json,
        "revision_history",
        json.dumps(p2_rh_mut, ensure_ascii=False, separators=(",", ":")),
        "历史记录 · 只读，不可复用",
        "revision_history",
    )
    mal87_p2, mal87_p2t = _with_marker_field_mutation(
        pass_2_json,
        "binding",
        pass_1_json["fields"]["binding"],
        "当前范围与来源",
        "binding",
    )

    # Round 8 regressions for Role 1 R7 P2 Items 1-4 (MAL-88..MAL-96).
    mal88_p1 = deepcopy(pass_1_json)
    mal88_p1["labels"] = [
        "quality · supplied_local_static_sample" if lbl == "quality · specification_only" else lbl
        for lbl in mal88_p1["labels"]
    ]
    mal88_p1["text"] = mal88_p1["text"].replace("quality · specification_only", "quality · supplied_local_static_sample", 1)
    mal88_p1t = mal88_p1["text"] + "\n"

    mal89_p2 = deepcopy(pass_2_json)
    mal89_p2["labels"] = [
        "2.1.title · MISMATCH" if lbl == "2.1.title · MATCH" else lbl
        for lbl in mal89_p2["labels"]
    ]
    mal89_p2["text"] = mal89_p2["text"].replace("2.1.title · MATCH", "2.1.title · MISMATCH", 1)
    mal89_p2t = mal89_p2["text"] + "\n"

    mal90_p1 = deepcopy(pass_1_json)
    idx_t = mal90_p1["labels"].index("title · VALID")
    idx_d = mal90_p1["labels"].index("description · VALID")
    mal90_p1["labels"][idx_t], mal90_p1["labels"][idx_d] = mal90_p1["labels"][idx_d], mal90_p1["labels"][idx_t]
    mal90_p1["text"] = mal90_p1["text"].replace("title · VALID", "__SWAP_21_TITLE__", 1).replace("description · VALID", "title · VALID", 1).replace("__SWAP_21_TITLE__", "description · VALID", 1)
    mal90_p1t = mal90_p1["text"] + "\n"

    mal91_p1 = deepcopy(pass_1_json)
    idx_fit = mal91_p1["labels"].index("fit · supplied_local_static_sample")
    mal91_p1["labels"].insert(idx_fit + 1, "fit · supplied_local_static_sample")
    mal91_p1t = pass_1_txt

    mal92_p2 = deepcopy(pass_2_json)
    mal92_p2["text"] = mal92_p2["text"].replace("2.1.title · MATCH", "2.1.title · MISMATCH", 1)
    mal92_p2t = mal92_p2["text"] + "\n"

    mal93_p1 = deepcopy(pass_1_json)
    rebuilt_p1_fields: dict[str, str] = {}
    for fk, fv in mal93_p1["fields"].items():
        rebuilt_p1_fields[fk] = fv
        if fk == "section_readback.2.2.slots.4.verified_front_photograph":
            rebuilt_p1_fields["section_readback.2.2.slots.5.rights_cleared"] = "true"
    mal93_p1["fields"] = rebuilt_p1_fields
    mal93_p1["text"] = mal93_p1["text"].replace(
        "fit · supplied_local_static_sample",
        "rights_cleared\ntrue\nfit · supplied_local_static_sample",
        1,
    )
    mal93_p1t = mal93_p1["text"] + "\n"

    mal94_p2 = deepcopy(pass_2_json)
    mal94_p2["fields"]["section_readback.2.1.status"] = "VALID"
    mal94_p2t = pass_2_txt

    mal95_p2 = deepcopy(pass_2_json)
    p2_hist_c = json.loads(mal95_p2["fields"]["history"])
    p2_hist_c[0]["created"] = True
    old_p2_hist_str = mal95_p2["fields"]["history"]
    new_p2_hist_str = json.dumps(p2_hist_c, ensure_ascii=False, separators=(",", ":"))
    mal95_p2["fields"]["history"] = new_p2_hist_str
    mal95_p2["fields"]["attempt.0.created"] = "true"
    mal95_p2["text"] = mal95_p2["text"].replace(old_p2_hist_str, new_p2_hist_str, 1).replace("created\nfalse", "created\ntrue", 1)
    mal95_p2t = mal95_p2["text"] + "\n"

    # Round 9 regressions for Role 1 R8 P2 Items 1 & 2 (MAL-97..MAL-105).
    mal97_p2 = deepcopy(pass_2_json)
    mal97_p2["text"] = mal97_p2["text"].replace(
        "\n2.1.title · MATCH\npath\n",
        "\n2.1.title · MISMATCH\n2.1.title · MATCH\npath\n",
        1,
    )
    mal97_p2t = mal97_p2["text"] + "\n"

    mal98_p1 = deepcopy(pass_1_json)
    mal98_p1["text"] = mal98_p1["text"].replace(
        "\nquality · specification_only\nasset_mode\n",
        "\nquality · supplied_local_static_sample\nquality · specification_only\nasset_mode\n",
        1,
    )
    mal98_p1t = mal98_p1["text"] + "\n"

    mal99_p2 = deepcopy(pass_2_json)
    mal99_p2["text"] = mal99_p2["text"].replace(
        "\n2.1.title · MATCH\npath\n",
        "\n2.1.title · MATCH\n2.1.title · MATCH\npath\n",
        1,
    )
    mal99_p2t = mal99_p2["text"] + "\n"

    mal100_p1 = deepcopy(pass_1_json)
    mal100_p1["text"] = mal100_p1["text"].replace(
        "\nquality · specification_only\nasset_mode\n",
        "\nquality · specification_only\nquality · specification_only\nasset_mode\n",
        1,
    )
    mal100_p1t = mal100_p1["text"] + "\n"

    mal101_p1 = deepcopy(pass_1_json)
    mal101_p1["text"] = "title · MISMATCH\n" + mal101_p1["text"]
    mal101_p1t = mal101_p1["text"] + "\n"

    mal102_p2 = deepcopy(pass_2_json)
    mal102_p2["text"] = mal102_p2["text"] + "\n2.4.category_certification · MISMATCH"
    mal102_p2t = mal102_p2["text"] + "\n"

    mal103_p2 = deepcopy(pass_2_json)
    mal103_p2["text"] = "2.1.title · MISMATCH\n" + mal103_p2["text"]
    mal103_p2t = mal103_p2["text"] + "\n"

    mal104_p1 = deepcopy(pass_1_json)
    mal104_p1["text"] = mal104_p1["text"] + "\nquality · supplied_local_static_sample"
    mal104_p1t = mal104_p1["text"] + "\n"

    mal105_p1 = deepcopy(pass_1_json)
    m105_lines = mal105_p1["text"].splitlines()
    m105_ctrl = m105_lines.index(f"{refs['seller']['seller_identity']['sku_id']} 价格")
    m105_sib = m105_lines.index("SYN-SIBLING-1 · VALID · 库存 0")
    m105_sib_det = m105_lines.index("规格与价格依据", m105_sib)
    m105_moved = m105_lines[m105_sib:m105_sib_det]
    mal105_p1["text"] = "\n".join(
        m105_lines[:m105_ctrl] + m105_moved + m105_lines[m105_ctrl:m105_sib] + m105_lines[m105_sib_det:]
    )
    mal105_p1t = mal105_p1["text"] + "\n"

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
        # Item 2 regressions (5):
        (
            "MAL-18-cod-choice-disagrees-with-terms",
            "COD_CONFLATION",
            _with_choice_mutation(pass_1_json, _swap_cod_choice_to_unavailable),
            pass_1_txt,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-19-pass2-cod-valid-alt-disagrees",
            "COD_CONFLATION",
            pass_1_json,
            pass_1_txt,
            _with_fields(pass_2_json, {"attempt.0.fields.54.proposed": valid_alt_cod_json, "attempt.0.fields.54.returned": valid_alt_cod_json}),
            pass_2_txt,
        ),
        (
            "MAL-20-missing-price-control",
            "PRICE_DRIFT",
            _with_choice_mutation(pass_1_json, _drop_price_control),
            pass_1_txt,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-21-duplicate-choice-control",
            "INVALID_SNAPSHOT_STRUCTURE",
            _with_choice_mutation(pass_1_json, _dup_cod_control),
            pass_1_txt,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-22-omitted-null-terms-cert",
            "UNSUPPORTED_CERTIFICATION",
            _with_fields(pass_1_json, {"attempt.0.fields.58.proposed": omitted_cert_terms_json, "attempt.0.fields.58.returned": omitted_cert_terms_json}),
            pass_1_txt,
            pass_2_json,
            pass_2_txt,
        ),
        # Item 3 regressions (5 in-memory + 1 CLI list-root below):
        (
            "MAL-23-pass2-required-attributes-drift",
            "SOURCE_SUBSTITUTION",
            pass_1_json,
            pass_1_txt,
            _with_fields(pass_2_json, {"attempt.0.fields.6.proposed": '{"color":"red"}', "attempt.0.fields.6.returned": '{"color":"red"}'}),
            pass_2_txt,
        ),
        (
            "MAL-24-pass2-axis-values-drift",
            "SOURCE_SUBSTITUTION",
            pass_1_json,
            pass_1_txt,
            _with_fields(pass_2_json, {"attempt.0.fields.33.proposed": '["Color 0","Large"]', "attempt.0.fields.33.returned": '["Color 0","Large"]'}),
            pass_2_txt,
        ),
        (
            "MAL-25-missing-axis-row",
            "INVALID_SNAPSHOT_STRUCTURE",
            pass_1_json,
            pass_1_txt,
            _with_payload_fields_mutation(pass_2_json, lambda pf: [r for r in pf if r.get("path") != "2.3.axes"]),
            pass_2_txt,
        ),
        (
            "MAL-26-invalid-attempt-source",
            "SOURCE_SUBSTITUTION",
            pass_1_json,
            pass_1_txt,
            _with_field(pass_2_json, "attempt.0.fields.31.source", "0" * 64),
            pass_2_txt,
        ),
        (
            "MAL-27-duplicate-row-attribute",
            "INVALID_SNAPSHOT_STRUCTURE",
            pass_1_json,
            pass_1_txt,
            _with_payload_fields_mutation(pass_2_json, lambda pf: pf[:33] + [deepcopy(pf[32])] + pf[34:]),
            pass_2_txt,
        ),
        # Item 4 regressions (4: source_pins="null", section_sha256="{}" on Pass 2 & both passes, history envelope_id):
        (
            "MAL-29-pass2-source-pins-null",
            "INVALID_SNAPSHOT_STRUCTURE",
            pass_1_json,
            pass_1_txt,
            _with_field(pass_2_json, "attempt.0.payload.source_pins", "null"),
            pass_2_txt,
        ),
        (
            "MAL-30-pass2-section-sha256-empty",
            "INVALID_SNAPSHOT_STRUCTURE",
            pass_1_json,
            pass_1_txt,
            _with_field(pass_2_json, "attempt.0.receipt.section_sha256", "{}"),
            pass_2_txt,
        ),
        (
            "MAL-31-both-passes-section-sha256-empty",
            "INVALID_SNAPSHOT_STRUCTURE",
            _with_field(pass_1_json, "attempt.0.receipt.section_sha256", "{}"),
            pass_1_txt,
            _with_field(pass_2_json, "attempt.0.receipt.section_sha256", "{}"),
            pass_2_txt,
        ),
        (
            "MAL-32-history-envelope-id-drift",
            "CROSS_PASS_RECEIPT_DRIFT",
            pass_1_json,
            pass_1_txt,
            _with_history_mutation(pass_2_json, _change_hist_envelope_id),
            pass_2_txt,
        ),
        # Round 4 regressions (Items 2, 3, 4):
        (
            "MAL-33-title-choices-null-tampered-control",
            "SOURCE_SUBSTITUTION",
            mal33_p1,
            mal33_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-34-edits-unhashable-title-choice-id",
            "INVALID_SNAPSHOT_STRUCTURE",
            _with_field(pass_1_json, "attempt.0.payload.edits", '{"title_choice_id":["bad"],"price_edits":{}}'),
            pass_1_txt,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-35-edits-non-int-price",
            "INVALID_SNAPSHOT_STRUCTURE",
            _with_field(
                pass_1_json,
                "attempt.0.payload.edits",
                json.dumps({"price_edits": {primary_row_ref: "bad"}}, separators=(",", ":")),
            ),
            pass_1_txt,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-36-edits-bool-price",
            "INVALID_SNAPSHOT_STRUCTURE",
            _with_field(
                pass_1_json,
                "attempt.0.payload.edits",
                json.dumps({"price_edits": {primary_row_ref: True}}, separators=(",", ":")),
            ),
            pass_1_txt,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-37-section-23-sibling-row-ref-mismatch",
            "READBACK_MISMATCH",
            mal37_p1,
            mal37_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-38-source-pins-sources-seller-null",
            "INVALID_SNAPSHOT_STRUCTURE",
            _with_source_pins_seller_entry(pass_1_json, None),
            pass_1_txt,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-39-source-pins-sources-seller-empty-dict",
            "INVALID_SNAPSHOT_STRUCTURE",
            _with_source_pins_seller_entry(pass_1_json, {}),
            pass_1_txt,
            pass_2_json,
            pass_2_txt,
        ),
        # Round 5 regressions (Items 1, 2, 3, 4):
        (
            "MAL-42-pass2-proposal-row-missing-unit",
            "INVALID_SNAPSHOT_STRUCTURE",
            pass_1_json,
            pass_1_txt,
            _with_proposal_row_key_removed(pass_2_json, 9, "unit"),
            pass_2_txt,
        ),
        (
            "MAL-43-pass2-proposal-row-missing-source",
            "INVALID_SNAPSHOT_STRUCTURE",
            pass_1_json,
            pass_1_txt,
            _with_proposal_row_key_removed(pass_2_json, 9, "source"),
            pass_2_txt,
        ),
        (
            "MAL-44-pass2-proposal-row-missing-proposed",
            "INVALID_SNAPSHOT_STRUCTURE",
            pass_1_json,
            pass_1_txt,
            _with_proposal_row_key_removed(pass_2_json, 9, "proposed"),
            pass_2_txt,
        ),
        (
            "MAL-48-receipt-rehashed-int-to-str-returned",
            "READBACK_MISMATCH",
            mal48_p1,
            mal48_p1t,
            mal48_p2,
            mal48_p2t,
        ),
        (
            "MAL-49-receipt-rehashed-null-to-str-reason",
            "READBACK_MISMATCH",
            mal49_p1,
            mal49_p1t,
            mal49_p2,
            mal49_p2t,
        ),
        (
            "MAL-50-receipt-rehashed-null-to-empty-reason",
            "READBACK_MISMATCH",
            mal50_p1,
            mal50_p1t,
            mal50_p2,
            mal50_p2t,
        ),
        (
            "MAL-51-proposal-rehashed-null-to-str-unit",
            "UNIT_DRIFT",
            mal51_p1,
            mal51_p1t,
            mal51_p2,
            mal51_p2t,
        ),
        (
            "MAL-52-section-23-sibling-floor-sha-substituted",
            "SOURCE_SUBSTITUTION",
            mal52_p1,
            mal52_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-53-section-22-fingerprint-changed",
            "CROSS_PASS_RECEIPT_DRIFT",
            mal53_p1,
            mal53_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-54-section-24-policy-source-missing",
            "INVALID_SNAPSHOT_STRUCTURE",
            mal54_p1,
            mal54_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-55-timestamp-utc00-rehashed-synced",
            "INVALID_SNAPSHOT_STRUCTURE",
            mal55_p1,
            mal55_p1t,
            mal55_p2,
            mal55_p2t,
        ),
        (
            "MAL-56-embedded-source-digest-trailing-newline",
            "INVALID_SNAPSHOT_STRUCTURE",
            _with_embedded_source_digest_trailing_newline(pass_1_json),
            pass_1_txt,
            pass_2_json,
            pass_2_txt,
        ),
        # Round 6 regressions (Role 1 R5 P2 Items 1-4):
        (
            "MAL-57-section-22-visual-title-substituted",
            "SOURCE_SUBSTITUTION",
            mal57_p1,
            mal57_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-58-section-22-description-source-ref-substituted",
            "SOURCE_SUBSTITUTION",
            mal58_p1,
            mal58_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-59-section-22-seller-identity-substituted",
            "SOURCE_SUBSTITUTION",
            mal59_p1,
            mal59_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-60-section-22-slot3-typed-fact-unit-mm",
            "UNIT_DRIFT",
            mal60_p1,
            mal60_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-61-section-22-module0-fact-ref-substituted",
            "SOURCE_SUBSTITUTION",
            mal61_p1,
            mal61_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-62-section-22-slot0-verified-front-photo-true",
            "FALSE_CREATION_CLEARANCE",
            mal62_p1,
            mal62_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-63-section-22-slot0-rights-cleared-true",
            "FALSE_CREATION_CLEARANCE",
            mal63_p1,
            mal63_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-64-section-22-module0-rights-cleared-true",
            "FALSE_CREATION_CLEARANCE",
            mal64_p1,
            mal64_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-65-attempt-22-cover-digest-substituted-rehashed",
            "SOURCE_SUBSTITUTION",
            mal65_p1,
            mal65_p1t,
            mal65_p2,
            mal65_p2t,
        ),
        (
            "MAL-66-attempt-22-slot-module-digest-swapped-rehashed",
            "SOURCE_SUBSTITUTION",
            mal66_p1,
            mal66_p1t,
            mal66_p2,
            mal66_p2t,
        ),
        (
            "MAL-67-section-21-field9-returned-999",
            "READBACK_MISMATCH",
            mal67_p1,
            mal67_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-68-section-21-field9-reason-blocked",
            "READBACK_MISMATCH",
            mal68_p1,
            mal68_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        # Round 7 regressions (Role 2 R6 P1 Findings R6-P1-1..R6-P1-4):
        (
            "MAL-69-section-22-generated-media-count-5",
            "FALSE_CREATION_CLEARANCE",
            mal69_p1,
            mal69_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-70-section-22-source-rights-commercial",
            "FALSE_CREATION_CLEARANCE",
            mal70_p1,
            mal70_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-71-section-22-slot1-spec-only-sample-sha256",
            "FALSE_CREATION_CLEARANCE",
            mal71_p1,
            mal71_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-72-section-22-cover-design-dims-800",
            "FALSE_CREATION_CLEARANCE",
            mal72_p1,
            mal72_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-73-section-22-mod8-inapplicability-null",
            "SOURCE_SUBSTITUTION",
            mal73_p1,
            mal73_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-74-section-22-mod8-status-provided",
            "SOURCE_SUBSTITUTION",
            mal74_p1,
            mal74_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-75-section-22-mod9-cod-conflation-true",
            "COD_CONFLATION",
            mal75_p1,
            mal75_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-76-section-22-mod10-cod-conflation-true",
            "COD_CONFLATION",
            mal76_p1,
            mal76_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-77-section-24-policy-live-source-kind",
            "FALSE_NATIVE_OR_COMMERCIAL_CLEARANCE",
            mal77_p1,
            mal77_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-78-section-24-policy-wrong-category",
            "SOURCE_SUBSTITUTION",
            mal78_p1,
            mal78_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-79-section-24-policy-expired-valid-until",
            "SOURCE_SUBSTITUTION",
            mal79_p1,
            mal79_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-80-section-21-status-blocked",
            "READBACK_MISMATCH",
            mal80_p1,
            mal80_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-81-section-23-status-blocked",
            "READBACK_MISMATCH",
            mal81_p1,
            mal81_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-82-section-23-row0-floor-evidence-empty",
            "INVALID_SNAPSHOT_STRUCTURE",
            mal82_p1,
            mal82_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-83-section-23-row1-floor-evidence-duplicate",
            "PRICE_DRIFT",
            mal83_p1,
            mal83_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-84-pass2-drafts0-current-reusable",
            "HIDDEN_HISTORICAL_LABEL",
            pass_1_json,
            pass_1_txt,
            mal84_p2,
            mal84_p2t,
        ),
        (
            "MAL-85-pass1-system-block-eliminate",
            "INVALID_SNAPSHOT_STRUCTURE",
            mal85_p1,
            mal85_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-86-pass2-revision-history-prior-drift",
            "CROSS_PASS_RECEIPT_DRIFT",
            pass_1_json,
            pass_1_txt,
            mal86_p2,
            mal86_p2t,
        ),
        (
            "MAL-87-pass2-binding-non-null",
            "HIDDEN_HISTORICAL_LABEL",
            pass_1_json,
            pass_1_txt,
            mal87_p2,
            mal87_p2t,
        ),
        (
            "MAL-88-r7-item1a-quality-heading-sample-claim",
            "FALSE_CREATION_CLEARANCE",
            mal88_p1,
            mal88_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-89-r7-item1b-pass2-receipt-heading-mismatch",
            "READBACK_MISMATCH",
            pass_1_json,
            pass_1_txt,
            mal89_p2,
            mal89_p2t,
        ),
        (
            "MAL-90-r7-item1c-pass1-21-heading-swapped",
            "READBACK_MISMATCH",
            mal90_p1,
            mal90_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-91-r7-item1d-pass1-22-heading-duplicate",
            "FALSE_CREATION_CLEARANCE",
            mal91_p1,
            mal91_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-92-r7-item1e-pass2-receipt-heading-text-only",
            "READBACK_MISMATCH",
            pass_1_json,
            pass_1_txt,
            mal92_p2,
            mal92_p2t,
        ),
        (
            "MAL-93-r7-item2-pass1-extra-slot5-rights-cleared",
            "INVALID_SNAPSHOT_STRUCTURE",
            mal93_p1,
            mal93_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-94-r7-item2b-pass2-extra-field-key",
            "INVALID_SNAPSHOT_STRUCTURE",
            pass_1_json,
            pass_1_txt,
            mal94_p2,
            mal94_p2t,
        ),
        (
            "MAL-95-r7-item3-pass2-created-true",
            "READBACK_MISMATCH",
            pass_1_json,
            pass_1_txt,
            mal95_p2,
            mal95_p2t,
        ),
        (
            "MAL-97-r8-item1a-pass2-contradictory-receipt-heading-inserted",
            "READBACK_MISMATCH",
            pass_1_json,
            pass_1_txt,
            mal97_p2,
            mal97_p2t,
        ),
        (
            "MAL-98-r8-item1b-pass1-contradictory-quality-heading-inserted",
            "FALSE_CREATION_CLEARANCE",
            mal98_p1,
            mal98_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-99-r8-item1c-pass2-duplicate-receipt-heading-inserted",
            "READBACK_MISMATCH",
            pass_1_json,
            pass_1_txt,
            mal99_p2,
            mal99_p2t,
        ),
        (
            "MAL-100-r8-item1d-pass1-duplicate-quality-heading-inserted",
            "READBACK_MISMATCH",
            mal100_p1,
            mal100_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-101-r8-item1e-pass1-stray-heading-before-first-leaf",
            "READBACK_MISMATCH",
            mal101_p1,
            mal101_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-102-r8-item1f-pass2-stray-heading-after-final-record",
            "READBACK_MISMATCH",
            pass_1_json,
            pass_1_txt,
            mal102_p2,
            mal102_p2t,
        ),
        (
            "MAL-103-r8-item1g-pass2-stray-heading-before-first-leaf",
            "READBACK_MISMATCH",
            pass_1_json,
            pass_1_txt,
            mal103_p2,
            mal103_p2t,
        ),
        (
            "MAL-104-r8-item1h-pass1-stray-heading-after-final-record",
            "FALSE_CREATION_CLEARANCE",
            mal104_p1,
            mal104_p1t,
            pass_2_json,
            pass_2_txt,
        ),
        (
            "MAL-105-r8-item2-pass1-section23-misplaced-sibling-banner",
            "PRICE_DRIFT",
            mal105_p1,
            mal105_p1t,
            pass_2_json,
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

    # CLI/Mode-A malformed structure checks: list root, empty-dict snapshot, invalid JSON syntax, and missing proposal keys.
    p1_valid_raw = json.dumps(pass_1_json, ensure_ascii=False)
    p2_valid_raw = json.dumps(pass_2_json, ensure_ascii=False)
    cli_negative_specs = [
        ("MAL-28-cli-list-root-fails-closed", "[]\n", pass_1_txt, p2_valid_raw, pass_2_txt),
        (
            "MAL-40-cli-empty-dict-snapshot-fails-closed",
            '{"text":"","fields":{},"labels":[],"actions":[],"choices":[]}\n',
            "\n",
            p2_valid_raw,
            pass_2_txt,
        ),
        ("MAL-41-cli-invalid-json-syntax-fails-closed", "{not-json\n", "\n", p2_valid_raw, pass_2_txt),
        (
            "MAL-45-cli-missing-proposal-source-fails-closed",
            p1_valid_raw,
            pass_1_txt,
            json.dumps(_with_proposal_row_key_removed(pass_2_json, 9, "source"), ensure_ascii=False),
            pass_2_txt,
        ),
        (
            "MAL-46-cli-missing-proposal-unit-fails-closed",
            p1_valid_raw,
            pass_1_txt,
            json.dumps(_with_proposal_row_key_removed(pass_2_json, 9, "unit"), ensure_ascii=False),
            pass_2_txt,
        ),
        (
            "MAL-47-cli-missing-proposal-proposed-fails-closed",
            p1_valid_raw,
            pass_1_txt,
            json.dumps(_with_proposal_row_key_removed(pass_2_json, 9, "proposed"), ensure_ascii=False),
            pass_2_txt,
        ),
    ]
    total_cases = len(malformed_cases) + len(cli_negative_specs) + 1
    for cli_cid, p1_json_raw, p1_txt_raw, p2_json_raw, p2_txt_raw in cli_negative_specs:
        cli_tmp = Path(tempfile.mkdtemp(prefix="m2q-mal-", dir=str(_pick_short_temp_base())))
        try:
            (cli_tmp / "pass-1.json").write_text(p1_json_raw, encoding="utf-8")
            (cli_tmp / "pass-1.txt").write_text(p1_txt_raw, encoding="utf-8")
            (cli_tmp / "pass-2.json").write_text(p2_json_raw, encoding="utf-8")
            (cli_tmp / "pass-2.txt").write_text(p2_txt_raw, encoding="utf-8")
            cli_summary = run_verification(snapshots_dir=cli_tmp)
            cli_codes = {f["code"] for f in cli_summary.get("intact_audit", {}).get("faults", [])}
            if (
                cli_summary.get("status") == "FAIL"
                and "INVALID_SNAPSHOT_STRUCTURE" in cli_codes
                and cli_summary.get("mutation_suites_skipped_invalid_input") is True
            ):
                passed += 1
            else:
                failures.append(
                    f"{cli_cid}: unexpected summary status={cli_summary.get('status')!r}, codes={sorted(cli_codes)}"
                )
        except Exception as exc:  # pragma: no cover - defensive guard
            failures.append(f"{cli_cid}: raised unhandled {type(exc).__name__}: {exc}")
        finally:
            _remove_dir_with_retries(cli_tmp, raise_on_failure=False)

    # MAL-96 (Role 1 R7 P2 Item 4): nonexistent --snapshots-dir with --json-out fails closed with structured JSON and writes --json-out.
    missing_base = Path(tempfile.mkdtemp(prefix="m2q-miss-", dir=str(_pick_short_temp_base())))
    try:
        nonexistent_snap_dir = missing_base / "does-not-exist"
        json_out_path = missing_base / "out" / "receipt.json"
        stdout_buf = io.StringIO()
        with contextlib.redirect_stdout(stdout_buf):
            rc = main(["--snapshots-dir", str(nonexistent_snap_dir), "--json-out", str(json_out_path)])
        stdout_raw = stdout_buf.getvalue()
        file_raw = json_out_path.read_text(encoding="utf-8") if json_out_path.is_file() else ""
        parsed_out = json.loads(stdout_raw) if stdout_raw.strip() else {}
        parsed_file = json.loads(file_raw) if file_raw.strip() else {}
        out_codes = {f["code"] for f in parsed_out.get("intact_audit", {}).get("faults", [])}
        if (
            rc == 1
            and json_out_path.is_file()
            and parsed_out == parsed_file
            and parsed_out.get("status") == "FAIL"
            and parsed_out.get("mutation_suites_skipped_invalid_input") is True
            and "INVALID_SNAPSHOT_STRUCTURE" in out_codes
        ):
            passed += 1
        else:
            failures.append(
                f"MAL-96-r7-item4-nonexistent-snapshots-dir-json-out: rc={rc}, file_exists={json_out_path.is_file()}, status={parsed_out.get('status')!r}, codes={sorted(out_codes)}"
            )
    except Exception as exc:  # pragma: no cover - defensive guard
        failures.append(f"MAL-96-r7-item4-nonexistent-snapshots-dir-json-out: raised unhandled {type(exc).__name__}: {exc}")
    finally:
        _remove_dir_with_retries(missing_base, raise_on_failure=False)

    return passed, total_cases, failures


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
        active_snap_dir: Path | None = None
        if snapshots_dir is None:
            disposable_work_dir, active_snap_dir, export_meta = _export_fresh_snapshots_via_recovery()

        snap_digests: dict[str, str] = {}
        try:
            if snapshots_dir is not None:
                active_snap_dir = snapshots_dir.resolve(strict=True)
                if not active_snap_dir.is_dir():
                    raise NotADirectoryError(f"snapshots_dir is not a directory: {active_snap_dir}")
            assert active_snap_dir is not None
            p1_json, p1_txt, p2_json, p2_txt, snap_digests = _load_snapshot_pair(active_snap_dir)
        except (json.JSONDecodeError, ValueError, UnicodeDecodeError, FileNotFoundError, NotADirectoryError, OSError) as exc:
            intact_faults = [
                {
                    "code": "INVALID_SNAPSHOT_STRUCTURE",
                    "surface": "snapshots_dir",
                    "detail": f"failed to load snapshot pair: {type(exc).__name__}: {exc}",
                }
            ]
            p1_shape_ok = False
            p2_shape_ok = False
            mutation_suites_skipped = True
        else:
            intact_faults = audit_two_pass_snapshots(refs, p1_json, p1_txt, p2_json, p2_txt)
            p1_shape_ok = _validate_snapshot_shape([], "pass_1", p1_json, p1_txt)
            p2_shape_ok = _validate_snapshot_shape([], "pass_2", p2_json, p2_txt)
            mutation_suites_skipped = not (p1_shape_ok and p2_shape_ok) or bool(intact_faults)

        if mutation_suites_skipped:
            seeded_matrix: list[dict[str, Any]] = []
            skip_reason = (
                "skipped: input snapshot failed top-level shape validation"
                if not (p1_shape_ok and p2_shape_ok)
                else "skipped: input snapshot failed intact audit validation"
            )
            seeded_failures = [skip_reason]
            text_only_passed, text_only_total, text_only_failures = 0, 0, []
            malformed_passed, malformed_total, malformed_failures = 0, 0, []
        else:
            seeded_matrix, seeded_failures = run_seeded_fault_suite(refs, p1_json, p1_txt, p2_json, p2_txt)
            text_only_passed, text_only_total, text_only_failures = run_text_only_fault_tests(
                refs, p1_json, p1_txt, p2_json, p2_txt
            )
            malformed_passed, malformed_total, malformed_failures = run_malformed_input_tests(
                refs, p1_json, p1_txt, p2_json, p2_txt
            )

        all_ok = (
            not mutation_suites_skipped
            and not intact_faults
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
            "mutation_suites_skipped_invalid_input": mutation_suites_skipped,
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
