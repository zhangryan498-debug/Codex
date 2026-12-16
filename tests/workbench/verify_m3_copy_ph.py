"""M3A-copy-ph offline verifier for TK/PH seller facts, two video-planning packages,
viral-factor citation, independent observations, and isolated seeded mutations.

Plan basis:
    work/2026-12-13/m3-plan/final-plan-r1.md
    (§4 L85-93, §5 L103-110, §6.2 L164, §6.5 L238-240, §7 L244-268, §8 L270-316)

Owner: Art Director (direct owner only; zero assistants; zero media/font/gflow/ffmpeg/ASR/egress).

NON-SIGN-OFF NOTICE:
This verifier checks offline synthetic TK/PH seller-fact alignment, two canonical JSON video
planning packages (V1/V2), single-edit hook attribution, independent observation bounds,
and isolated seeded fault detection only. It grants ZERO commercial sign-off and ZERO
native-language (HS-08) sign-off. HS-01 through HS-08 remain open.

Usage (from repo root):
    python -B -X utf8 tests/workbench/verify_m3_copy_ph.py
    python -B -X utf8 tests/workbench/verify_m3_copy_ph.py --json-out <file>
"""

from __future__ import annotations

import argparse
import ast
from copy import deepcopy
from datetime import datetime, timedelta
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any
import unicodedata

WORKBENCH_TESTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = WORKBENCH_TESTS_DIR.parents[1]
FIXTURE_PATH = WORKBENCH_TESTS_DIR / "fixtures" / "m3" / "ph.json"
M1A_MATRIX_PATH = WORKBENCH_TESTS_DIR / "m1a_seller_facts_copy_matrix.json"
M2_MANIFEST_PATH = WORKBENCH_TESTS_DIR / "fixtures" / "m2" / "ph-manifest.json"
M2_CLAIMS_PATH = WORKBENCH_TESTS_DIR / "fixtures" / "m2" / "ph-claims.json"
M2_SELLER_PATH = WORKBENCH_TESTS_DIR / "fixtures" / "m2" / "seller.json"

PLAN_SHA256 = "940AE43E2DF91ED8697152A8991728B0CF4F26BD8D4EAAA561A8E4C95ED0FBD4"
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
ALLOWED_FACTOR_CATEGORIES = frozenset(
    {"hook", "selling_point", "demonstration", "trust", "cta", "emotion"}
)
HS_ALL_GATES = (
    "HS-01",
    "HS-02",
    "HS-03",
    "HS-04",
    "HS-05",
    "HS-06",
    "HS-07",
    "HS-08",
)
REQUIRED_UNKNOWN_KEYS = (
    "support",
    "returns",
    "after_sales",
    "warranty",
    "certification",
    "cod",
    "delivery",
    "medical",
    "packaged_dimensions_cm",
    "fil_ph_native_copy",
)
EXPECTED_UNKNOWN_DISPLAY_TEXT: dict[str, str] = {
    "support": "Unknown — support terms not confirmed",
    "returns": "Unknown — return terms not confirmed",
    "after_sales": "Unknown — after-sales terms not confirmed",
    "warranty": "Unknown — warranty terms not confirmed",
    "certification": "Unknown — certification not confirmed",
    "cod": "Unknown — COD availability not confirmed (distinct from returns and warranty)",
    "delivery": "Unknown — delivery timing not confirmed",
    "medical": "Unknown — non-medical desk storage item; zero medical or therapeutic claims permitted",
    "packaged_dimensions_cm": "Unknown — packaged dimensions not provided",
    "fil_ph_native_copy": "Unknown — fil-PH native review pending",
}
HOOK_BOUND_SHOT_ALLOWED_KEYS = frozenset(
    {"shot_id", "order", "role", "from_ms", "to_ms", "binds_selected_hook"}
)
NON_EXECUTION_FALSE_FLAGS = (
    "execution_authorized",
    "listing_publish_allowed",
    "rights_cleared",
    "upload_authorized",
    "playable_video_produced",
    "srt_exported",
    "frame_level_verified",
    "provider_called",
    "model_called",
    "media_generated",
    "generation_verified",
    "ffmpeg_called",
    "gflow_called",
    "asr_executed",
    "source_media_copied",
    "publication_authorized",
    "live_performance_verified",
    "causal_roi_proven",
    "registration_submitted",
    "coupon_written",
    "inventory_locked",
    "price_written_to_store",
    "live_stream_captured",
    "alert_dispatched_externally",
    "intervention_executed",
    "account_mutated",
    "campaign_created",
    "bid_written",
    "spend_executed",
)
ZERO_EXECUTION_COUNTERS = (
    "generated_media_count",
    "font_downloads",
    "gflow_calls",
    "ffmpeg_calls",
    "asr_calls",
    "outbound_network_calls",
)
FORBIDDEN_RUNTIME_IMPORTS = frozenset(
    {
        "urllib",
        "http",
        "requests",
        "httpx",
        "socket",
        "subprocess",
        "provider_google_flow",
        "PIL",
        "cv2",
        "moviepy",
        "imageio",
    }
)
EXPECTED_SIMULATION_BADGE = "Simulated · Offline Planned Fixture · Not Published"
EXPECTED_OBSERVATION_METRIC = "synthetic_retained_viewers_by_offset_ms"
EXPECTED_SAMPLING_BASIS_KEYS = frozenset(
    {
        "basis_id",
        "scope",
        "basis",
        "site",
        "platform",
        "window_days",
        "metric",
        "unit",
        "comparable_group_id",
    }
)
EXPECTED_CHROME_FIELD_PATHS = [
    "ui_chrome.panel_title",
    "ui_chrome.section_labels",
    "ui_chrome.simulation_disclaimer",
    "ui_chrome.non_execution_note",
    "ui_chrome.release_gate_note",
]
EXPECTED_UI_CHROME: dict[str, Any] = {
    "panel_title": "M3A · 离线视频规划对照",
    "section_labels": [
        "基础资料",
        "脚本与分镜规划",
        "爆点引用与单点改动",
        "独立观察曲线",
    ],
    "simulation_disclaimer": "offline · simulated_only · 未发布 · 未核实生成、平台政策或原生审核。",
    "non_execution_note": "仅规划脚本，无成片渲染、无字幕导出、无外部投放或发布。",
    "release_gate_note": "HS-01..HS-08 均未放行 · 商业与菲律宾母语签收均为 false",
}
ALLOWED_CHROME_EXACT = frozenset(
    {
        "M3A · 离线视频规划对照",
        "基础资料",
        "脚本与分镜规划",
        "爆点引用与单点改动",
        "独立观察曲线",
        "offline · simulated_only · 未发布 · 未核实生成、平台政策或原生审核。",
        "仅规划脚本，无成片渲染、无字幕导出、无外部投放或发布。",
        "HS-01..HS-08 均未放行 · 商业与菲律宾母语签收均为 false",
    }
)
VERSION_META_KEYS = frozenset(
    {
        "package_id",
        "version_id",
        "version_number",
        "parent_version_id",
        "parent_package_id",
        "parent_package_sha256",
        "revision_lineage",
        "package_sha256",
        "derived_display",
    }
)

EXTERNAL_URL_RE = re.compile(
    r"(?:https?://|ftp://|wss?://|file://|data:[a-z0-9.+-]+/|//[^\s/]+\.[^\s/]+)",
    re.IGNORECASE,
)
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
MEDICAL_CLAIM_RE = re.compile(
    r"(?:"
    r"\bclinically\s+proven\b|\bmedical[\s-]*grade\b|\btherapeutic\b|"
    r"\bcures?\b|\bheals?\b|\brelieves?\s+(?:wrist|neck|back|shoulder)?\s*pain\b|"
    r"\bprevents?\s+(?:disease|infection|carpal\s+tunnel|fatigue)\b|"
    r"\bantibacterial\b|\bantimicrobial\b|\bdoctor[\s-]*recommended\b|\borthopedic\b"
    r")",
    re.IGNORECASE,
)
WARRANTY_CLAIM_RE = re.compile(
    r"(?:"
    r"\b(?:1|one|2|two|3|three|5|five)[\s-]*year\s+warrant(?:y|ies)\b|"
    r"\blifetime\s+(?:warrant(?:y|ies)|guarantee|cover)\b|"
    r"\bmoney[\s-]*back\s+guarantee\b|\bfree\s+replacement\s+guaranteed\b|"
    r"\b(?:7|14|15|30|60|90)[\s-]*day\s+(?:free\s+)?returns?(?:\s+policy)?\b|"
    r"\bfree\s+returns?\b|\bno[\s-]*reason\s+returns?\b|\breturns?\s+accepted\s+anytime\b|"
    r"\bwarrant(?:y|ies)\b|\bguarantee(?:d|s)?\b"
    r")",
    re.IGNORECASE,
)
CERTIFICATION_CLAIM_RE = re.compile(
    r"(?:"
    r"\bfda\s*approved\b|\bdti\s*registered\b|\bps\s*mark(?:\s+certif\w*)?\b|"
    r"\bicc\s*certif\w*\b|\bbps\s*certif\w*\b|\bce\s*certif\w*\b|"
    r"\biso\s*\d+\s*certif\w*\b|\bhalal\s*certif\w*\b|\bcertif(?:ied|ication)\b"
    r")",
    re.IGNORECASE,
)
COD_INVENTED_RE = re.compile(
    r"(?:"
    r"\b(?:cod|cash[\s-]+on[\s-]+delivery)"
    r"(?:\s+(?:payment|option|shipping|service|delivery|status|availability))?"
    r"(?:\s*[:;=,/|·•–—(\[-]+\s*|\s+)"
    r"(?:(?:is|are|will\s+be|can\s+be|now|also|already|fully|widely|always)\s+)*"
    r"(?:available|supported|enabled|included|ready|free|accepted|allowed|offered|nationwide|ok|provided|confirmed|active|open|yes)\b|"
    r"\b(?:pay|paying|paid)\s+(?:via|by|with|through|on)?\s*(?:cod|cash[\s-]+on[\s-]+delivery)\b|"
    r"\b(?:supports?|accepts?|offers?|includes?|enables?|provides?|allows?|has|have|with)(?:\s*[:;=,/|·•–—(\[-]+\s*|\s+)(?:cod|cash[\s-]+on[\s-]+delivery)\b|"
    r"\b(?:cod|cash[\s-]+on[\s-]+delivery)\s*(?:&|and|\+|/)\s*(?:returns?|warranty)\b"
    r")",
    re.IGNORECASE,
)
COMPETITOR_RANKING_REVIEW_RE = re.compile(
    r"(?:"
    r"(?:^|\s)#\s*1\s+(?:best[\s-]*seller|selling|ranked|choice|top|on\s+tiktok)\b|"
    r"\b(?:no\.?\s*1|number\s+one|top[\s-]*rated|best[\s-]*selling|best[\s-]*seller)\b|"
    r"\bbeats?\s+(?:top\s+|other\s+|all\s+)?competitors?\b|"
    r"\bcompetitor\s+match\b|"
    r"\b[1-5](?:\.\d+)?\s*(?:out\s+of\s+5\s+)?stars?\b|"
    r"\b\d[\d,]*\+?\s*(?:sold|reviews?|ratings?|orders?\s+completed)\b"
    r")",
    re.IGNORECASE,
)
NUMBER_WORDS: dict[str, int] = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
}
WEIGHT_CLAIM_RE = re.compile(
    r"(?<![A-Za-z0-9._])(?<!\d,)(\d+(?:,\d+)*(?:\.\d+)?)[ \t]*(g|grams?|kg|kilograms?|mg|lb|lbs|pounds?|oz|ounces?)\b",
    re.IGNORECASE,
)
DIM3D_CLAIM_RE = re.compile(
    r"(?<![A-Za-z0-9._])(?<!\d,)(\d+(?:,\d+)*(?:\.\d+)?)[ \t]*[×xX*][ \t]*(\d+(?:,\d+)*(?:\.\d+)?)[ \t]*[×xX*][ \t]*(\d+(?:,\d+)*(?:\.\d+)?)(?:[ \t]*(cm|mm|m|in|inch|inches|ft)\b)?",
    re.IGNORECASE,
)
COMPARTMENT_CLAIM_RE = re.compile(
    r"(?<![A-Za-z0-9._])(?<!\d,)(\d+(?:,\d+)*(?:\.\d+)?|zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)(?:[ \t]+[A-Za-z-]+){0,2}[ \t]+compartments?\b",
    re.IGNORECASE,
)
PACK_COUNT_CLAIM_RE = re.compile(
    r"(?:"
    r"(?<![A-Za-z0-9._])(?<!\d,)(\d+(?:,\d+)*(?:\.\d+)?|zero|one|two|three|four|five|six|seven|eight|nine|ten)[ \t-]+pieces?\b|"
    r"(?<![A-Za-z0-9._])(?<!\d,)(\d+(?:,\d+)*(?:\.\d+)?)[ \t-]*pack\b|"
    r"(?<![A-Za-z0-9._])(?<!\d,)(zero|one|two|three|four|five|six|seven|eight|nine|ten)[ \t-]+pack\b|"
    r"(?<![A-Za-z0-9._])(?<!\d,)(\d+(?:,\d+)*(?:\.\d+)?|zero|one|two|three|four|five|six|seven|eight|nine|ten)[ \t]+(?:unbranded[ \t]+)?desk\s+organizer\s+pouch(?:es)?\b|"
    r"\b(per\s+pack)\b"
    r")",
    re.IGNORECASE,
)
BRANDED_CLAIM_RE = re.compile(
    r"\b(?:branded|official\s+brand|trademarked|name[\s-]*brand)\b",
    re.IGNORECASE,
)
INLINE_PHP_PRICE_RE = re.compile(r"(?:\bPHP[ \t]*\d|₱[ \t]*\d)", re.IGNORECASE)
OBS_NOTE_POINT_RE = re.compile(
    r"\b(\d+)[ \t]+(viewers|retained)[ \t]+at[ \t]+(\d+(?:\.\d+)?)[ \t]*(ms|s|sec|secs|seconds?)\b",
    re.IGNORECASE,
)
SELLER_FACT_CLAIM_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("SF-01", re.compile(r"\bdesk\s+organizer\s+pouch\b", re.IGNORECASE)),
    ("SF-06", re.compile(r"\bunbranded\b", re.IGNORECASE)),
)
UNIT_DRIFT_TEXT_RE = re.compile(
    r"(?:"
    r"(?<![A-Za-z0-9._])(?<!\d,)\d+(?:,\d+)*(?:\.\d+)?[ \t]*[×xX*][ \t]*\d+(?:,\d+)*(?:\.\d+)?[ \t]*[×xX*][ \t]*\d+(?:,\d+)*(?:\.\d+)?[ \t]*(?:mm|in|inch|inches|m|ft)\b|"
    r"(?<![A-Za-z0-9._])(?<!\d,)\d+(?:,\d+)*(?:\.\d+)?[ \t]*(?:kg|kilograms?|lb|lbs|pounds?|oz|ounces?|mg)\b"
    r")",
    re.IGNORECASE,
)
PUBLICATION_OR_PLAYABLE_TEXT_RE = re.compile(
    r"(?:"
    r"\bpublished\s+live\b|\blive\s+on\s+tiktok\b|\bpublish(?:ing)?\s+approved\b|"
    r"\bplayable\s+mp4\b|\brendered\s+video\s+ready\b|\bsrt\s+exported\b|"
    r"\blive\s+performance\s+verified\b|\bcausal\s+(?:roi|lift)\s+proven\b"
    r")",
    re.IGNORECASE,
)


def _strict_pairs_hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"duplicate JSON key: {key!r}")
        out[key] = value
    return out


def load_strict_json(path: Path) -> dict[str, Any]:
    raw = path.read_text(encoding="utf-8")
    data = json.loads(raw, object_pairs_hook=_strict_pairs_hook)
    if not isinstance(data, dict):
        raise ValueError(f"expected top-level JSON object in {path}")
    return data


def _reject_floats(obj: Any, path: str = "$") -> None:
    if isinstance(obj, float):
        raise ValueError(f"float forbidden in canonical M3 JSON at {path}: {obj!r}")
    if isinstance(obj, dict):
        for k, v in obj.items():
            _reject_floats(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for idx, v in enumerate(obj):
            _reject_floats(v, f"{path}[{idx}]")


def semantic_json_bytes(obj: Any) -> bytes:
    """§6.1 L152 canonical semantic JSON: sorted-key compact UTF-8, no ASCII escape, no floats, no trailing newline."""
    _reject_floats(obj)
    return json.dumps(
        obj,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def semantic_sha256(obj: Any, *, exclude_key: str | None = None) -> str:
    if exclude_key is not None and isinstance(obj, dict):
        payload = {k: v for k, v in obj.items() if k != exclude_key}
    else:
        payload = obj
    return hashlib.sha256(semantic_json_bytes(payload)).hexdigest()


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _is_exact_int(value: Any) -> bool:
    return type(value) is int


def _is_non_empty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _has_cjk(text: str) -> bool:
    return any("CJK" in unicodedata.name(ch, "") for ch in text)


def _exact_json_equal(a: Any, b: Any) -> bool:
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        if a.keys() != b.keys():
            return False
        return all(_exact_json_equal(a[k], b[k]) for k in a)
    if isinstance(a, list):
        if len(a) != len(b):
            return False
        return all(_exact_json_equal(x, y) for x, y in zip(a, b))
    return a == b


def _walk_strings(obj: Any, prefix: str = "$"):
    if isinstance(obj, str):
        yield prefix, obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from _walk_strings(v, f"{prefix}.{k}")
    elif isinstance(obj, list):
        for idx, v in enumerate(obj):
            yield from _walk_strings(v, f"{prefix}[{idx}]")


def _is_valid_offset_timestamp(value: Any) -> bool:
    if type(value) is not str or len(value) > 40:
        return False
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return False
    return parsed.utcoffset() == timedelta(hours=8) and parsed.isoformat() == value


def compute_derived_display(pkg: Any) -> dict[str, Any] | None:
    """Deterministically compute derived display projections from canonical package fields.

    Returns None (without raising) if canonical package fields are missing or malformed.
    """
    if not isinstance(pkg, dict):
        return None
    raw_hooks = pkg.get("hook_candidates")
    if not isinstance(raw_hooks, list):
        return None
    candidates = {
        c["hook_id"]: c
        for c in raw_hooks
        if isinstance(c, dict) and _is_non_empty_str(c.get("hook_id"))
    }
    selected_id = pkg.get("selected_hook_id")
    selected = candidates.get(selected_id) if isinstance(selected_id, str) else None
    if not isinstance(selected, dict):
        return None
    if not (
        _is_non_empty_str(selected.get("hook_id"))
        and _is_non_empty_str(selected.get("category"))
        and isinstance(selected.get("spoken_line"), str)
        and isinstance(selected.get("caption"), str)
        and isinstance(selected.get("visual_direction"), str)
        and isinstance(selected.get("fact_ids"), list)
        and isinstance(selected.get("seller_source_refs"), list)
        and isinstance(selected.get("units"), list)
    ):
        return None

    storyboard = pkg.get("storyboard")
    if not isinstance(storyboard, dict):
        return None
    raw_shots = storyboard.get("shots")
    if not isinstance(raw_shots, list) or not raw_shots:
        return None

    resolved_shots: list[dict[str, Any]] = []
    for shot in raw_shots:
        if not isinstance(shot, dict):
            return None
        if not (
            _is_non_empty_str(shot.get("shot_id"))
            and _is_exact_int(shot.get("order"))
            and _is_non_empty_str(shot.get("role"))
            and _is_exact_int(shot.get("from_ms"))
            and _is_exact_int(shot.get("to_ms"))
            and isinstance(shot.get("binds_selected_hook"), bool)
        ):
            return None
        if shot["binds_selected_hook"] is True:
            resolved_shots.append(
                {
                    "shot_id": shot["shot_id"],
                    "order": shot["order"],
                    "role": shot["role"],
                    "from_ms": shot["from_ms"],
                    "to_ms": shot["to_ms"],
                    "spoken_line": selected["spoken_line"],
                    "caption": selected["caption"],
                    "visual_direction": selected["visual_direction"],
                    "fact_ids": list(selected["fact_ids"]),
                    "seller_source_refs": list(selected["seller_source_refs"]),
                    "units": list(selected["units"]),
                }
            )
        else:
            if not (
                isinstance(shot.get("spoken_line"), str)
                and isinstance(shot.get("caption"), str)
                and isinstance(shot.get("visual_direction"), str)
                and isinstance(shot.get("fact_ids"), list)
                and isinstance(shot.get("seller_source_refs"), list)
                and isinstance(shot.get("units"), list)
            ):
                return None
            resolved_shots.append(
                {
                    "shot_id": shot["shot_id"],
                    "order": shot["order"],
                    "role": shot["role"],
                    "from_ms": shot["from_ms"],
                    "to_ms": shot["to_ms"],
                    "spoken_line": shot["spoken_line"],
                    "caption": shot["caption"],
                    "visual_direction": shot["visual_direction"],
                    "fact_ids": list(shot["fact_ids"]),
                    "seller_source_refs": list(shot["seller_source_refs"]),
                    "units": list(shot["units"]),
                }
            )

    return {
        "selected_hook": {
            "hook_id": selected["hook_id"],
            "category": selected["category"],
            "spoken_line": selected["spoken_line"],
            "caption": selected["caption"],
            "visual_direction": selected["visual_direction"],
            "fact_ids": list(selected["fact_ids"]),
            "seller_source_refs": list(selected["seller_source_refs"]),
            "units": list(selected["units"]),
        },
        "resolved_shots": resolved_shots,
        "full_spoken_script": " ".join(s["spoken_line"] for s in resolved_shots),
        "full_caption_track": [
            {
                "shot_id": s["shot_id"],
                "from_ms": s["from_ms"],
                "to_ms": s["to_ms"],
                "caption": s["caption"],
            }
            for s in resolved_shots
        ],
        "srt_exported": False,
        "playable_video_produced": False,
    }


def recompute_internal_digests(doc: dict[str, Any]) -> dict[str, Any]:
    """Recompute internal derived_display and semantic SHA-256 digests in dependency order."""
    if not isinstance(doc, dict):
        return doc
    packages = doc.get("packages")
    obs_sets = doc.get("observation_sets")
    factors = doc.get("viral_factors")

    v1 = packages.get("V1") if isinstance(packages, dict) else None
    v2 = packages.get("V2") if isinstance(packages, dict) else None
    if isinstance(v1, dict):
        derived_v1 = compute_derived_display(v1)
        if derived_v1 is not None:
            v1["derived_display"] = derived_v1
        v1["package_sha256"] = semantic_sha256(v1, exclude_key="package_sha256")
        v1_sha = v1["package_sha256"]
    else:
        v1_sha = ""

    if isinstance(obs_sets, dict) and isinstance(obs_sets.get("OBS-PH-V1-01"), dict):
        if obs_sets["OBS-PH-V1-01"].get("version_id") == "V1" and v1_sha:
            obs_sets["OBS-PH-V1-01"]["package_sha256"] = v1_sha
        obs_sets["OBS-PH-V1-01"]["observation_sha256"] = semantic_sha256(
            obs_sets["OBS-PH-V1-01"], exclude_key="observation_sha256"
        )

    factor_sha_by_id: dict[str, str] = {}
    if isinstance(factors, list):
        for fac in factors:
            if not isinstance(fac, dict):
                continue
            if fac.get("source_version_id") == "V1" and v1_sha:
                fac["source_package_sha256"] = v1_sha
            obs_id = fac.get("observation_id")
            if isinstance(obs_sets, dict) and isinstance(obs_id, str) and isinstance(obs_sets.get(obs_id), dict):
                obs_sha = obs_sets[obs_id].get("observation_sha256")
                if isinstance(obs_sha, str):
                    fac["evidence_sha256"] = obs_sha
            fac["factor_sha256"] = semantic_sha256(fac, exclude_key="factor_sha256")
            if isinstance(fac.get("factor_id"), str):
                factor_sha_by_id[fac["factor_id"]] = fac["factor_sha256"]

    if isinstance(v2, dict):
        if v1_sha:
            v2["parent_package_sha256"] = v1_sha
        lineage = v2.get("revision_lineage")
        if isinstance(lineage, dict):
            if v1_sha:
                lineage["parent_package_sha256"] = v1_sha
            fid = lineage.get("factor_id")
            if isinstance(fid, str) and fid in factor_sha_by_id:
                lineage["factor_sha256"] = factor_sha_by_id[fid]
        derived_v2 = compute_derived_display(v2)
        if derived_v2 is not None:
            v2["derived_display"] = derived_v2
        v2["package_sha256"] = semantic_sha256(v2, exclude_key="package_sha256")
        v2_sha = v2["package_sha256"]
    else:
        v2_sha = ""

    if isinstance(obs_sets, dict) and isinstance(obs_sets.get("OBS-PH-V2-01"), dict):
        if obs_sets["OBS-PH-V2-01"].get("version_id") == "V2" and v2_sha:
            obs_sets["OBS-PH-V2-01"]["package_sha256"] = v2_sha
        obs_sets["OBS-PH-V2-01"]["observation_sha256"] = semantic_sha256(
            obs_sets["OBS-PH-V2-01"], exclude_key="observation_sha256"
        )

    doc["canonical_payload_sha256"] = semantic_sha256(doc, exclude_key="canonical_payload_sha256")
    return doc


def _creative_core(pkg: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in pkg.items() if k not in VERSION_META_KEYS}


def _diff_json(a: Any, b: Any, path: str = "") -> list[dict[str, Any]]:
    """Compute exact field-level diff entries between two canonical JSON structures."""
    if _exact_json_equal(a, b):
        return []
    if isinstance(a, dict) and isinstance(b, dict):
        diffs: list[dict[str, Any]] = []
        for k in sorted(set(a.keys()) | set(b.keys())):
            child_path = f"{path}.{k}" if path else k
            if k not in a:
                diffs.append({"path": child_path, "before": "<ABSENT>", "after": b[k]})
            elif k not in b:
                diffs.append({"path": child_path, "before": a[k], "after": "<ABSENT>"})
            else:
                diffs.extend(_diff_json(a[k], b[k], child_path))
        return diffs
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        diffs = []
        for idx, (x, y) in enumerate(zip(a, b)):
            diffs.extend(_diff_json(x, y, f"{path}[{idx}]"))
        return diffs
    return [{"path": path or "$", "before": a, "after": b}]


def _add_diag(diags: list[dict[str, str]], code: str, path: str, detail: str) -> None:
    diags.append({"code": code, "path": path, "detail": detail})


def _near_match_literals(m1a: dict[str, Any]) -> list[str]:
    literals: list[str] = []
    research = m1a.get("case_pin", {}).get("research_identity", {})
    if isinstance(research, dict):
        for key in ("observed_shop", "product_id", "sku_id"):
            val = research.get(key)
            if _is_non_empty_str(val):
                literals.append(val.strip())
    near = m1a.get("near_match_comparison", {})
    ident = near.get("near_match_identity", {})
    if isinstance(ident, dict):
        for key in ("observed_shop", "product_id", "sku_id", "source_ref"):
            val = ident.get(key)
            if _is_non_empty_str(val):
                literals.append(val.strip())
    for fact in near.get("quarantined_facts", []):
        if isinstance(fact, dict):
            for key in ("value", "display_text"):
                val = fact.get(key)
                if _is_non_empty_str(val):
                    literals.append(val.strip())
    return literals


def _normalize_claim_text(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text)
    return re.sub(r"[ \t\u00a0]+", " ", normalized)


def _parse_claim_number(token: str) -> int | float | None:
    low = token.strip().casefold()
    if low in NUMBER_WORDS:
        return NUMBER_WORDS[low]
    if "," in low:
        if not re.fullmatch(r"[1-9]\d{0,2}(?:,\d{3})+(?:\.\d+)?", low):
            return None
        low = low.replace(",", "")
    if low.isdigit():
        return int(low)
    try:
        val = float(low)
        return int(val) if val.is_integer() else val
    except ValueError:
        return None


def _extract_weight_claims(norm_text: str) -> list[dict[str, Any]]:
    """Parse complete weight tokens once for both value fidelity and SF-05 citation checks."""
    claims: list[dict[str, Any]] = []
    for m in WEIGHT_CLAIM_RE.finditer(norm_text):
        raw_num = m.group(1)
        raw_unit = m.group(2).casefold()
        claims.append(
            {
                "raw": m.group(0),
                "raw_num": raw_num,
                "value": _parse_claim_number(raw_num),
                "unit": raw_unit,
                "is_gram_unit": raw_unit in {"g", "gram", "grams"},
            }
        )
    return claims


def _extract_dim3d_claims(norm_text: str) -> list[dict[str, Any]]:
    """Parse 3D dimension claims once for both value fidelity and SF-04 citation checks."""
    claims: list[dict[str, Any]] = []
    for m in DIM3D_CLAIM_RE.finditer(norm_text):
        dims = [
            _parse_claim_number(m.group(1)),
            _parse_claim_number(m.group(2)),
            _parse_claim_number(m.group(3)),
        ]
        raw_unit = m.group(4).casefold() if m.group(4) else None
        claims.append(
            {
                "raw": m.group(0),
                "dims": dims,
                "unit": raw_unit,
                "is_quarantined_competitor": dims == [28, 18, 10],
            }
        )
    return claims


def _extract_compartment_claims(norm_text: str) -> list[dict[str, Any]]:
    """Parse compartment-count claims once for both value fidelity and SF-03 citation checks."""
    claims: list[dict[str, Any]] = []
    for m in COMPARTMENT_CLAIM_RE.finditer(norm_text):
        raw_num = m.group(1)
        claims.append(
            {
                "raw": m.group(0),
                "raw_num": raw_num,
                "value": _parse_claim_number(raw_num),
            }
        )
    return claims


def _extract_pack_count_claims(norm_text: str) -> list[dict[str, Any]]:
    """Parse pack-count claims once for both value fidelity and SF-02 citation checks."""
    claims: list[dict[str, Any]] = []
    for m in PACK_COUNT_CLAIM_RE.finditer(norm_text):
        token = m.group(1) or m.group(2) or m.group(3) or m.group(4)
        claims.append(
            {
                "raw": m.group(0),
                "raw_num": token,
                "has_numeric": token is not None,
                "value": _parse_claim_number(token) if token is not None else None,
            }
        )
    return claims


def _check_fact_value_fidelity(
    diags: list[dict[str, str]],
    path: str,
    text: str,
    approved_fact_values: dict[str, Any] | None,
) -> None:
    if not approved_fact_values:
        return
    norm = _normalize_claim_text(text)

    exp_weight = approved_fact_values.get("SF-05")
    for wclaim in _extract_weight_claims(norm):
        if not wclaim["is_gram_unit"]:
            _add_diag(
                diags,
                "unit",
                path,
                f"unapproved weight unit {wclaim['unit']!r} in {wclaim['raw']!r}; expected 'g'",
            )
        if _is_exact_int(exp_weight) and wclaim["value"] != exp_weight:
            _add_diag(
                diags,
                "fact_mismatch",
                path,
                f"weight claim {wclaim['raw']!r} does not match approved SF-05 value {exp_weight} g",
            )

    exp_dims = approved_fact_values.get("SF-04")
    for dclaim in _extract_dim3d_claims(norm):
        raw_unit = dclaim["unit"]
        if raw_unit is not None and raw_unit != "cm":
            _add_diag(
                diags,
                "unit",
                path,
                f"unapproved dimension unit {raw_unit!r} in {dclaim['raw']!r}; expected 'cm'",
            )
        if not dclaim["is_quarantined_competitor"] and isinstance(exp_dims, list) and dclaim["dims"] != exp_dims:
            _add_diag(
                diags,
                "fact_mismatch",
                path,
                f"dimensions claim {dclaim['raw']!r} does not match approved SF-04 value {exp_dims} cm",
            )

    exp_compartments = approved_fact_values.get("SF-03")
    for cclaim in _extract_compartment_claims(norm):
        if _is_exact_int(exp_compartments) and cclaim["value"] != exp_compartments:
            _add_diag(
                diags,
                "fact_mismatch",
                path,
                f"compartment count {cclaim['raw']!r} does not match approved SF-03 value {exp_compartments}",
            )

    exp_pack = approved_fact_values.get("SF-02")
    for pclaim in _extract_pack_count_claims(norm):
        if pclaim["has_numeric"] and _is_exact_int(exp_pack) and pclaim["value"] != exp_pack:
            _add_diag(
                diags,
                "fact_mismatch",
                path,
                f"pack count {pclaim['raw']!r} does not match approved SF-02 value {exp_pack} piece",
            )

    if approved_fact_values.get("SF-06") == "unbranded" and BRANDED_CLAIM_RE.search(norm):
        _add_diag(
            diags,
            "fact_mismatch",
            path,
            f"branded claim contradicts approved SF-06 brand_status='unbranded': {text!r}",
        )

    if INLINE_PHP_PRICE_RE.search(norm):
        _add_diag(
            diags,
            "fact_mismatch",
            path,
            f"unverified inline PHP price claim forbidden in video copy: {text!r}",
        )


def _scan_en_ph_text(
    diags: list[dict[str, str]],
    path: str,
    text: Any,
    near_literals: list[str],
    approved_fact_values: dict[str, Any] | None = None,
) -> None:
    if not _is_non_empty_str(text):
        _add_diag(diags, "schema_error", path, "en-PH copy must be non-empty")
        return
    norm = _normalize_claim_text(text)
    if EXTERNAL_URL_RE.search(norm):
        _add_diag(diags, "external_url", path, f"external URL forbidden: {text!r}")
    if _has_cjk(text) or FOREIGN_MARKET_RE.search(norm):
        _add_diag(diags, "locale", path, f"Han/CJK or foreign-market leak in en-PH text: {text!r}")
    if approved_fact_values is not None:
        _check_fact_value_fidelity(diags, path, text, approved_fact_values)
    elif UNIT_DRIFT_TEXT_RE.search(norm):
        _add_diag(diags, "unit", path, f"unit/quantity drift in text: {text!r}")
    if MEDICAL_CLAIM_RE.search(norm):
        _add_diag(diags, "medical", path, f"medical/therapeutic claim forbidden: {text!r}")
    if WARRANTY_CLAIM_RE.search(norm):
        _add_diag(diags, "warranty", path, f"warranty/guarantee/return SLA claim forbidden: {text!r}")
    if CERTIFICATION_CLAIM_RE.search(norm):
        _add_diag(diags, "certification", path, f"certification claim forbidden: {text!r}")
    if COD_INVENTED_RE.search(norm):
        _add_diag(diags, "cod_invented", path, f"invented COD claim forbidden: {text!r}")
    if PUBLICATION_OR_PLAYABLE_TEXT_RE.search(norm):
        _add_diag(diags, "publication", path, f"playable/live/publication claim forbidden: {text!r}")
    if COMPETITOR_RANKING_REVIEW_RE.search(norm):
        _add_diag(diags, "identity", path, f"competitor ranking/review claim forbidden: {text!r}")
    folded = norm.casefold()
    for literal in near_literals:
        if _normalize_claim_text(literal).casefold() in folded:
            _add_diag(diags, "identity", path, f"competitor/near-match literal leaked: {literal!r}")
    if any(dclaim["is_quarantined_competitor"] for dclaim in _extract_dim3d_claims(norm)) or re.search(r"(?<!\d)28\s*[×xX*]\s*18\s*[×xX*]\s*10(?:\s*cm)?\b", norm, re.IGNORECASE):
        _add_diag(diags, "identity", path, "near-match dimensions 28x18x10 leaked")


def load_upstream_context(repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    m1a_path = repo_root / "tests" / "workbench" / "m1a_seller_facts_copy_matrix.json"
    m2_manifest_path = repo_root / "tests" / "workbench" / "fixtures" / "m2" / "ph-manifest.json"
    m2_claims_path = repo_root / "tests" / "workbench" / "fixtures" / "m2" / "ph-claims.json"
    m2_seller_path = repo_root / "tests" / "workbench" / "fixtures" / "m2" / "seller.json"
    return {
        "m1a": load_strict_json(m1a_path),
        "m1a_sha256": file_sha256(m1a_path),
        "m1a_bytes": m1a_path.stat().st_size,
        "m2_manifest": load_strict_json(m2_manifest_path),
        "m2_manifest_sha256": file_sha256(m2_manifest_path),
        "m2_manifest_bytes": m2_manifest_path.stat().st_size,
        "m2_claims": load_strict_json(m2_claims_path),
        "m2_claims_sha256": file_sha256(m2_claims_path),
        "m2_claims_bytes": m2_claims_path.stat().st_size,
        "m2_seller": load_strict_json(m2_seller_path),
        "m2_seller_sha256": file_sha256(m2_seller_path),
        "m2_seller_bytes": m2_seller_path.stat().st_size,
    }


def _safe_semantic_sha256(obj: Any, *, exclude_key: str | None = None) -> str | None:
    try:
        return semantic_sha256(obj, exclude_key=exclude_key)
    except ValueError:
        return None


def validate_ph_fixture(
    doc: Any,
    upstream: dict[str, Any],
) -> list[dict[str, str]]:
    """Validate M3A TK/PH fixture end to end. Returns list of {code, path, detail}."""
    diags: list[dict[str, str]] = []
    if not isinstance(doc, dict):
        _add_diag(diags, "schema_error", "$", "document root must be a JSON object")
        return diags
    m1a = upstream["m1a"]
    m2_manifest = upstream["m2_manifest"]
    m2_claims = upstream["m2_claims"]
    m2_seller = upstream["m2_seller"]
    near_literals = _near_match_literals(m1a)

    # 0. Reject floats and external URLs across entire document.
    try:
        _reject_floats(doc)
    except ValueError as exc:
        _add_diag(diags, "schema_error", "$", str(exc))
    for p_str, val in _walk_strings(doc, "$"):
        if EXTERNAL_URL_RE.search(val):
            _add_diag(diags, "external_url", p_str, f"external URL forbidden: {val!r}")

    # 1. Top-level metadata, plan pin, and canonical digest.
    if doc.get("schema_version") != "m3a-copy-ph-fixture-v1":
        _add_diag(diags, "schema_error", "$.schema_version", "unexpected schema_version")
    if doc.get("slice_id") != "M3A-copy-ph" or doc.get("wave") != "A1" or doc.get("checkpoint") != "M3A":
        _add_diag(diags, "schema_error", "$.slice_id", "slice_id/wave/checkpoint mismatch")
    if doc.get("plan_sha256") != PLAN_SHA256:
        _add_diag(diags, "upstream_pin_mismatch", "$.plan_sha256", "plan_sha256 mismatch")
    if doc.get("owner") != "Art Director" or not _exact_json_equal(
        doc.get("delegation"),
        {
            "direct_owner_only": True,
            "assistants_assigned": [],
        },
    ):
        _add_diag(diags, "schema_error", "$.delegation", "must be direct Art Director only with zero assistants")

    expected_top_digest = _safe_semantic_sha256(doc, exclude_key="canonical_payload_sha256")
    if expected_top_digest is None or doc.get("canonical_payload_sha256") != expected_top_digest:
        _add_diag(
            diags,
            "digest_mismatch",
            "$.canonical_payload_sha256",
            f"expected {expected_top_digest}, got {doc.get('canonical_payload_sha256')!r}",
        )

    # 2. Site profile & locale checks.
    if (
        doc.get("line") != "TK/PH"
        or doc.get("platform") != "tiktok"
        or doc.get("site") != "PH"
        or doc.get("currency") != "PHP"
        or doc.get("currency_minor_unit") != "PHP_centavos"
        or doc.get("timezone") != "Asia/Manila"
        or doc.get("timestamp_offset") != "+08:00"
    ):
        _add_diag(diags, "site", "$.site", "TK/PH site/platform/currency/timezone mismatch")
    if doc.get("locale") != "en-PH" or doc.get("secondary_locale_review_pending") != "fil-PH":
        _add_diag(diags, "locale", "$.locale", "locale must be en-PH with fil-PH review pending")

    t_obs: datetime | None = None
    t_cut: datetime | None = None
    t_rec: datetime | None = None
    t_val: datetime | None = None
    for ts_key in ("observed_at", "cutoff_at", "recorded_at", "valid_until"):
        if not _is_valid_offset_timestamp(doc.get(ts_key)):
            _add_diag(diags, "schema_error", f"$.{ts_key}", f"invalid +08:00 timestamp: {doc.get(ts_key)!r}")
    if all(_is_valid_offset_timestamp(doc.get(k)) for k in ("observed_at", "cutoff_at", "recorded_at", "valid_until")):
        t_obs = datetime.fromisoformat(doc["observed_at"])
        t_cut = datetime.fromisoformat(doc["cutoff_at"])
        t_rec = datetime.fromisoformat(doc["recorded_at"])
        t_val = datetime.fromisoformat(doc["valid_until"])
        if not (t_obs <= t_cut <= t_rec < t_val):
            _add_diag(diags, "schema_error", "$.observed_at", "timestamp ordering observed<=cutoff<=recorded<valid_until violated")
        if doc.get("observed_at") != m2_seller.get("observed_at") or doc.get("valid_until") != m2_seller.get("valid_until"):
            _add_diag(diags, "upstream_pin_mismatch", "$.valid_until", "top-level synthetic observed_at/valid_until drifted from pinned m2_seller")

    # 3. Upstream pins verification against disk files.
    raw_pins = doc.get("upstream_pins")
    pins = raw_pins if isinstance(raw_pins, dict) else {}
    if not isinstance(raw_pins, dict):
        _add_diag(diags, "upstream_pin_mismatch", "$.upstream_pins", "upstream_pins must be an object")
    expected_pins = {
        "m1a_seller_facts_copy_matrix": (
            "tests/workbench/m1a_seller_facts_copy_matrix.json",
            upstream["m1a_sha256"],
            upstream["m1a_bytes"],
            None,
        ),
        "m2_ph_manifest": (
            "tests/workbench/fixtures/m2/ph-manifest.json",
            upstream["m2_manifest_sha256"],
            upstream["m2_manifest_bytes"],
            m2_manifest.get("canonical_payload_sha256"),
        ),
        "m2_ph_claims": (
            "tests/workbench/fixtures/m2/ph-claims.json",
            upstream["m2_claims_sha256"],
            upstream["m2_claims_bytes"],
            m2_claims.get("canonical_payload_sha256"),
        ),
        "m2_seller": (
            "tests/workbench/fixtures/m2/seller.json",
            upstream["m2_seller_sha256"],
            upstream["m2_seller_bytes"],
            None,
        ),
    }
    for key, (exp_path, exp_sha, exp_bytes, exp_canon) in expected_pins.items():
        pin = pins.get(key)
        if not isinstance(pin, dict):
            _add_diag(diags, "upstream_pin_mismatch", f"$.upstream_pins.{key}", "missing upstream pin")
            continue
        if (
            pin.get("path") != exp_path
            or pin.get("sha256") != exp_sha
            or not _is_exact_int(pin.get("bytes"))
            or pin.get("bytes") != exp_bytes
        ):
            _add_diag(diags, "upstream_pin_mismatch", f"$.upstream_pins.{key}", "path/sha256/bytes pin mismatch")
        if exp_canon is not None and pin.get("canonical_payload_sha256") != exp_canon:
            _add_diag(diags, "upstream_pin_mismatch", f"$.upstream_pins.{key}.canonical_payload_sha256", "canonical digest pin mismatch")
    m1a_pin = pins.get("m1a_seller_facts_copy_matrix")
    if not isinstance(m1a_pin, dict) or m1a_pin.get("schema_version") != m1a.get("schema_version"):
        _add_diag(diags, "upstream_pin_mismatch", "$.upstream_pins.m1a_seller_facts_copy_matrix.schema_version", "schema_version mismatch")
    m2_manifest_pin = pins.get("m2_ph_manifest")
    if not isinstance(m2_manifest_pin, dict) or m2_manifest_pin.get("schema_version") != m2_manifest.get("schema_version"):
        _add_diag(diags, "upstream_pin_mismatch", "$.upstream_pins.m2_ph_manifest.schema_version", "schema_version mismatch")
    m2_claims_pin = pins.get("m2_ph_claims")
    if not isinstance(m2_claims_pin, dict) or m2_claims_pin.get("schema_version") != m2_claims.get("schema_version"):
        _add_diag(diags, "upstream_pin_mismatch", "$.upstream_pins.m2_ph_claims.schema_version", "schema_version mismatch")
    m2_seller_pin = pins.get("m2_seller")
    if (
        not isinstance(m2_seller_pin, dict)
        or m2_seller_pin.get("kind") != m2_seller.get("kind")
        or not _is_exact_int(m2_seller_pin.get("revision"))
        or m2_seller_pin.get("revision") != m2_seller.get("revision")
        or m2_seller_pin.get("source_ref") != m2_seller.get("source_ref")
    ):
        _add_diag(diags, "upstream_pin_mismatch", "$.upstream_pins.m2_seller", "kind/revision/source_ref mismatch")

    # 4. Identity & case pin checks (strict separation of seller vs observed competitor identity).
    raw_case_pin = doc.get("case_pin")
    case_pin = raw_case_pin if isinstance(raw_case_pin, dict) else {}
    m1a_case = m1a["case_pin"]
    if (
        not isinstance(raw_case_pin, dict)
        or case_pin.get("loop_product_id") != m1a_case["loop_product_id"]
        or case_pin.get("category_id") != m2_seller["values"]["category_id"]
        or case_pin.get("template_id") != m1a_case["template_id"]
    ):
        _add_diag(diags, "identity", "$.case_pin", "loop_product_id/category_id/template_id mismatch")
    if not _exact_json_equal(case_pin.get("seller_identity"), m1a_case["seller_identity"]) or not _exact_json_equal(
        case_pin.get("seller_identity"), m2_seller["seller_identity"]
    ):
        _add_diag(diags, "identity", "$.case_pin.seller_identity", "seller_identity drifted from accepted M1-A/M2 seller pin")
    if not _exact_json_equal(case_pin.get("research_identity"), m1a_case["research_identity"]):
        _add_diag(diags, "identity", "$.case_pin.research_identity", "research_identity drifted from M1-A pin")
    if not _exact_json_equal(case_pin.get("identity_mapping"), m1a_case["identity_mapping"]):
        _add_diag(diags, "identity", "$.case_pin.identity_mapping", "identity_mapping drifted from M1-A pin")
    id_map = case_pin.get("identity_mapping")
    if isinstance(id_map, dict) and t_cut is not None and t_rec is not None:
        m_obs_raw = id_map.get("observed_at")
        m_val_raw = id_map.get("valid_until")
        if not (_is_valid_offset_timestamp(m_obs_raw) and _is_valid_offset_timestamp(m_val_raw)):
            _add_diag(diags, "stale_source", "$.case_pin.identity_mapping", "identity_mapping requires valid +08:00 timestamps")
        else:
            m_obs = datetime.fromisoformat(m_obs_raw)
            m_val = datetime.fromisoformat(m_val_raw)
            if not (m_obs <= t_cut and m_obs <= t_rec and t_cut < m_val and t_rec < m_val):
                _add_diag(diags, "stale_source", "$.case_pin.identity_mapping.valid_until", "identity_mapping expired at fixture cutoff_at/recorded_at")
    raw_site_profile = case_pin.get("site_profile")
    site_profile = raw_site_profile if isinstance(raw_site_profile, dict) else {}
    if (
        not isinstance(raw_site_profile, dict)
        or site_profile.get("line") != "TK/PH"
        or site_profile.get("platform") != "tiktok"
        or site_profile.get("site") != "PH"
        or site_profile.get("currency") != "PHP"
        or site_profile.get("currency_minor_unit") != "PHP_centavos"
        or site_profile.get("timezone") != "Asia/Manila"
        or site_profile.get("rate_gate") != "cod_terminal_loss"
        or site_profile.get("establishes_eligibility") is not False
        or not _exact_json_equal(
            site_profile.get("channel_ids"),
            {
                "product": "product_gmv_max",
                "short_video": "tiktok_purchase_ads",
                "live": ["live_gmv_max_target_roi", "live_gmv_max_max_delivery"],
            },
        )
    ):
        _add_diag(diags, "site", "$.case_pin.site_profile", "TK/PH site_profile mismatch")
    if site_profile.get("seller_copy_locale") != "en-PH" or site_profile.get("pending_review_locale") != "fil-PH":
        _add_diag(diags, "locale", "$.case_pin.site_profile", "site_profile locale mismatch")

    # 5. Governance, simulation, publication, commercial, native, and HS-01..HS-08 release gates.
    raw_gov = doc.get("governance_flags")
    gov = raw_gov if isinstance(raw_gov, dict) else {}
    if (
        not isinstance(raw_gov, dict)
        or doc.get("scope") != "synthetic_offline"
        or doc.get("basis") != "planned_fixture"
        or doc.get("synthetic_material") is not True
        or doc.get("simulated_only") is not True
        or gov.get("scope") != "synthetic_offline"
        or gov.get("basis") != "planned_fixture"
        or gov.get("synthetic_material") is not True
        or gov.get("simulated_only") is not True
    ):
        _add_diag(diags, "simulation", "$.governance_flags", "synthetic_offline/planned_fixture/simulated_only invariant broken")
    sim_badge = gov.get("simulation_badge")
    if not isinstance(sim_badge, str) or sim_badge != EXPECTED_SIMULATION_BADGE:
        _add_diag(
            diags,
            "simulation",
            "$.governance_flags.simulation_badge",
            f"simulation_badge must exactly match {EXPECTED_SIMULATION_BADGE!r}, got {sim_badge!r}",
        )

    if doc.get("commercial_signoff") is not False or gov.get("commercial_signoff") is not False:
        _add_diag(diags, "commercial", "$.commercial_signoff", "commercial_signoff must remain false")
    if (
        doc.get("native_language_hs08_signoff") is not False
        or gov.get("native_language_hs08_signoff") is not False
        or gov.get("native_review_verified") is not False
    ):
        _add_diag(diags, "native", "$.native_language_hs08_signoff", "native_language_hs08_signoff must remain false")
    if doc.get("execution_authorized") is not False:
        _add_diag(diags, "publication", "$.execution_authorized", "execution_authorized must remain false")
    for flag in NON_EXECUTION_FALSE_FLAGS:
        if gov.get(flag) is not False:
            _add_diag(diags, "publication", f"$.governance_flags.{flag}", f"{flag} must remain false")
    if gov.get("platform_policy_verified") is not False:
        _add_diag(diags, "publication", "$.governance_flags.platform_policy_verified", "platform_policy_verified must remain false")
    for counter in ZERO_EXECUTION_COUNTERS:
        if not _is_exact_int(gov.get(counter)) or gov.get(counter) != 0:
            _add_diag(diags, "publication", f"$.governance_flags.{counter}", f"{counter} must equal 0")

    hs_clearances = gov.get("hs_clearances")
    hs_open = gov.get("hs_open")
    if (
        not isinstance(hs_clearances, dict)
        or set(hs_clearances.keys()) != set(HS_ALL_GATES)
        or any(hs_clearances.get(g) is not False for g in HS_ALL_GATES)
        or not _exact_json_equal(hs_open, list(HS_ALL_GATES))
    ):
        _add_diag(diags, "release", "$.governance_flags.hs_clearances", "HS-01..HS-08 must all remain open/false")

    # 6. Seller sources, allowed units, and seller facts cross-checked against M1-A & M2 seller.json.
    raw_allowed_units = doc.get("allowed_units")
    allowed_units = raw_allowed_units if isinstance(raw_allowed_units, list) else []
    expected_allowed_units = [
        "cm",
        "piece",
        "compartments",
        "g",
        "en-PH_label",
        "en-PH_text",
        "PHP_centavos",
        "ms",
        "viewers",
    ]
    if not _exact_json_equal(raw_allowed_units, expected_allowed_units):
        _add_diag(diags, "unit", "$.allowed_units", "allowed_units mismatch")

    raw_seller_sources = doc.get("seller_sources")
    seller_sources = raw_seller_sources if isinstance(raw_seller_sources, dict) else {}
    required_sources = {
        "SYN-SELLER-CAT-PH-DESK-001",
        "SYN-SELLER-SPEC-PH-DESK-001",
        "SYN-M2-SELLER-PH-DESK-001",
        "SYN-SELLER-M2-DESC-PH-DESK-001",
        "SYN-SELLER-M2-PRICE-PH-DESK-001",
    }
    m1a_sources = m1a.get("seller_sources", {})
    m2_typed_refs = m2_manifest.get("typed_source_references", {})
    m2_seller_values = m2_seller.get("values", {})
    expected_m2_seller_fields = [
        "package_weight_g",
        "brand_status",
        "category_id",
        "search_terms",
        "hashtags",
    ]
    stale_sources: set[str] = set()
    source_covered_fields: dict[str, set[str]] = {}
    if not isinstance(raw_seller_sources, dict) or set(seller_sources.keys()) != required_sources:
        _add_diag(diags, "missing_ref", "$.seller_sources", "missing or unexpected seller source references")
    else:
        for sref, meta in seller_sources.items():
            spath = f"$.seller_sources.{sref}"
            if not isinstance(meta, dict):
                _add_diag(diags, "identity", spath, "source metadata must be an object")
                continue
            if meta.get("owner_identity") != "seller_identity":
                _add_diag(diags, "identity", spath, "source must belong to seller_identity")
            raw_fields = meta.get("fields_covered")
            if not isinstance(raw_fields, list) or not raw_fields or not all(_is_non_empty_str(f) for f in raw_fields):
                _add_diag(diags, "missing_ref", f"{spath}.fields_covered", "fields_covered must be a non-empty list of strings")
                source_covered_fields[sref] = set()
            else:
                source_covered_fields[sref] = set(raw_fields)

            if sref in m1a_sources:
                up_src = m1a_sources[sref]
                expected_m1a_keys = {
                    "source_kind",
                    "origin",
                    "owner_identity",
                    "observed_at",
                    "valid_until",
                    "fields_covered",
                }
                if sref in m2_seller.get("m1_source_sha256", {}):
                    expected_m1a_keys.add("m1_source_sha256")
                if (
                    set(meta.keys()) != expected_m1a_keys
                    or meta.get("source_kind") != up_src.get("source_kind")
                    or meta.get("origin") != up_src.get("origin")
                    or meta.get("owner_identity") != up_src.get("owner_identity")
                    or meta.get("observed_at") != up_src.get("observed_at")
                    or meta.get("valid_until") != up_src.get("valid_until")
                    or not _exact_json_equal(meta.get("fields_covered"), up_src.get("fields_covered"))
                ):
                    _add_diag(diags, "upstream_pin_mismatch", spath, f"{sref} metadata drifted from M1-A upstream pin")
                if sref in m2_seller.get("m1_source_sha256", {}):
                    if meta.get("m1_source_sha256") != m2_seller["m1_source_sha256"][sref]:
                        _add_diag(diags, "upstream_pin_mismatch", f"{spath}.m1_source_sha256", "m1_source_sha256 mismatch")
            elif sref == "SYN-M2-SELLER-PH-DESK-001":
                expected_m2_seller_keys = {
                    "source_kind",
                    "origin",
                    "owner_identity",
                    "observed_at",
                    "valid_until",
                    "fields_covered",
                }
                if (
                    set(meta.keys()) != expected_m2_seller_keys
                    or meta.get("source_kind") != m2_seller.get("source_kind")
                    or meta.get("origin") != "m2_seller_fixture"
                    or meta.get("observed_at") != m2_seller.get("observed_at")
                    or meta.get("valid_until") != m2_seller.get("valid_until")
                ):
                    _add_diag(diags, "upstream_pin_mismatch", spath, "SYN-M2-SELLER-PH-DESK-001 metadata drifted from pinned m2_seller")
                if not _exact_json_equal(meta.get("fields_covered"), expected_m2_seller_fields) or any(
                    m2_seller_values.get(f) is None for f in (raw_fields if isinstance(raw_fields, list) else [])
                ):
                    _add_diag(
                        diags,
                        "upstream_pin_mismatch",
                        f"{spath}.fields_covered",
                        "SYN-M2-SELLER-PH-DESK-001 fields_covered drifted from pinned m2_seller values",
                    )
            elif sref in m2_typed_refs:
                up_ref = m2_typed_refs[sref]
                if sref == "SYN-SELLER-M2-DESC-PH-DESK-001":
                    expected_supp_meta = {
                        "source_kind": up_ref.get("source_kind"),
                        "origin": up_ref.get("origin"),
                        "owner_identity": up_ref.get("owner_identity"),
                        "fields_covered": up_ref.get("fields_covered"),
                    }
                elif sref == "SYN-SELLER-M2-PRICE-PH-DESK-001":
                    exp_price_minor = m2_manifest["long_detail"]["typed_facts"]["price"]["amount_minor"]
                    expected_supp_meta = {
                        "source_kind": up_ref.get("source_kind"),
                        "origin": up_ref.get("origin"),
                        "owner_identity": up_ref.get("owner_identity"),
                        "currency": "PHP",
                        "unit": "PHP_centavos",
                        "reference_amount_minor": exp_price_minor,
                        "fields_covered": up_ref.get("fields_covered"),
                    }
                else:
                    expected_supp_meta = {
                        "source_kind": up_ref.get("source_kind"),
                        "origin": up_ref.get("origin"),
                        "owner_identity": up_ref.get("owner_identity"),
                        "fields_covered": up_ref.get("fields_covered"),
                    }
                if not _exact_json_equal(meta, expected_supp_meta):
                    extra_keys = sorted(set(meta.keys()) - set(expected_supp_meta.keys()))
                    missing_keys = sorted(set(expected_supp_meta.keys()) - set(meta.keys()))
                    _add_diag(
                        diags,
                        "upstream_pin_mismatch",
                        spath,
                        f"{sref} metadata drifted from approved M2 supplement shape (extra_keys={extra_keys}, missing_keys={missing_keys})",
                    )

            # Synthetic validity window check (strictly against fixture cutoff_at and recorded_at, never wall clock).
            if sref in {"SYN-SELLER-CAT-PH-DESK-001", "SYN-SELLER-SPEC-PH-DESK-001", "SYN-M2-SELLER-PH-DESK-001"}:
                s_obs_raw = meta.get("observed_at")
                s_val_raw = meta.get("valid_until")
                if not (_is_valid_offset_timestamp(s_obs_raw) and _is_valid_offset_timestamp(s_val_raw)):
                    stale_sources.add(sref)
                    _add_diag(diags, "stale_source", spath, f"{sref} requires valid +08:00 observed_at and valid_until")
                elif t_cut is not None and t_rec is not None:
                    s_obs = datetime.fromisoformat(s_obs_raw)
                    s_val = datetime.fromisoformat(s_val_raw)
                    if not (s_obs <= t_cut and s_obs <= t_rec and t_cut < s_val and t_rec < s_val):
                        stale_sources.add(sref)
                        _add_diag(
                            diags,
                            "stale_source",
                            f"{spath}.valid_until",
                            f"{sref} expired or not valid at fixture cutoff_at/recorded_at (observed={s_obs_raw}, valid_until={s_val_raw}, cutoff={doc.get('cutoff_at')}, recorded={doc.get('recorded_at')})",
                        )
            elif "observed_at" in meta or "valid_until" in meta:
                s_obs_raw = meta.get("observed_at")
                s_val_raw = meta.get("valid_until")
                invalid_or_expired = False
                if "observed_at" in meta:
                    if not _is_valid_offset_timestamp(s_obs_raw):
                        invalid_or_expired = True
                    elif t_cut is not None and t_rec is not None:
                        s_obs = datetime.fromisoformat(s_obs_raw)
                        if not (s_obs <= t_cut and s_obs <= t_rec):
                            invalid_or_expired = True
                if "valid_until" in meta:
                    if not _is_valid_offset_timestamp(s_val_raw):
                        invalid_or_expired = True
                    elif t_cut is not None and t_rec is not None:
                        s_val = datetime.fromisoformat(s_val_raw)
                        if not (t_cut < s_val and t_rec < s_val):
                            invalid_or_expired = True
                if invalid_or_expired:
                    stale_sources.add(sref)
                    _add_diag(
                        diags,
                        "stale_source",
                        f"{spath}.valid_until" if "valid_until" in meta else f"{spath}.observed_at",
                        f"{sref} carries invalid or expired validity metadata at fixture cutoff_at/recorded_at",
                    )

        price_src = seller_sources.get("SYN-SELLER-M2-PRICE-PH-DESK-001")
        if not isinstance(price_src, dict):
            _add_diag(diags, "upstream_pin_mismatch", "$.seller_sources.SYN-SELLER-M2-PRICE-PH-DESK-001", "price source pin mismatch")

    m1a_facts_by_id = {f["fact_id"]: f for f in m1a["seller_facts"]}
    expected_facts = {
        "SF-01": ("product_name", m1a_facts_by_id["SF-01"]["value"], "en-PH_label", "SYN-SELLER-CAT-PH-DESK-001"),
        "SF-02": ("pack_count", m1a_facts_by_id["SF-02"]["value"], "piece", "SYN-SELLER-CAT-PH-DESK-001"),
        "SF-03": ("compartment_count", m1a_facts_by_id["SF-03"]["value"], "compartments", "SYN-SELLER-CAT-PH-DESK-001"),
        "SF-04": ("dimensions_cm", m1a_facts_by_id["SF-04"]["value"], "cm", "SYN-SELLER-SPEC-PH-DESK-001"),
        "SF-05": ("package_weight_g", m2_seller["values"]["package_weight_g"], "g", "SYN-M2-SELLER-PH-DESK-001"),
        "SF-06": ("brand_status", m2_seller["values"]["brand_status"], "en-PH_label", "SYN-M2-SELLER-PH-DESK-001"),
    }
    approved_fact_values = {fid: spec[1] for fid, spec in expected_facts.items()}
    facts_by_id: dict[str, dict[str, Any]] = {}
    raw_seller_facts = doc.get("seller_facts")
    if not isinstance(raw_seller_facts, list):
        _add_diag(diags, "missing_ref", "$.seller_facts", "seller_facts must be a list")
    else:
        for idx, fact in enumerate(raw_seller_facts):
            fpath = f"$.seller_facts[{idx}]"
            if not isinstance(fact, dict) or not _is_non_empty_str(fact.get("fact_id")):
                _add_diag(diags, "schema_error", fpath, "invalid seller fact entry")
                continue
            fid = fact["fact_id"]
            facts_by_id[fid] = fact
            if fid not in expected_facts:
                _add_diag(diags, "missing_ref", fpath, f"unapproved seller fact id: {fid!r}")
                continue
            exp_field, exp_val, exp_unit, exp_sref = expected_facts[fid]
            if fact.get("field") != exp_field or not _exact_json_equal(fact.get("value"), exp_val):
                _add_diag(diags, "identity", fpath, f"seller fact {fid} value/field drifted from upstream pin")
            if fid == "SF-04" and not _exact_json_equal(fact.get("axes"), m1a_facts_by_id["SF-04"]["axes"]):
                _add_diag(diags, "identity", f"{fpath}.axes", "SF-04 axes drifted from M1-A pin")
            if fact.get("unit") != exp_unit or fact.get("unit") not in allowed_units:
                _add_diag(diags, "unit", f"{fpath}.unit", f"seller fact {fid} unit {fact.get('unit')!r} != {exp_unit!r}")
            cited_sref = fact.get("seller_source_ref")
            if cited_sref != exp_sref or cited_sref not in seller_sources:
                _add_diag(diags, "missing_ref", f"{fpath}.seller_source_ref", f"seller fact {fid} source_ref invalid")
            else:
                if cited_sref in stale_sources:
                    _add_diag(
                        diags,
                        "stale_source",
                        f"{fpath}.seller_source_ref",
                        f"seller fact {fid} citation rejected: source {cited_sref!r} is expired/invalid at fixture cutoff/recorded_at",
                    )
                if exp_field not in source_covered_fields.get(cited_sref, set()):
                    _add_diag(
                        diags,
                        "missing_ref",
                        f"{fpath}.seller_source_ref",
                        f"seller fact {fid} citation rejected: source {cited_sref!r} does not cover field {exp_field!r}",
                    )
            if fact.get("match_class") != "EXACT_SKU" or fact.get("permitted_for_copy") is not True:
                _add_diag(diags, "identity", fpath, f"seller fact {fid} must be EXACT_SKU and permitted_for_copy=true")
            if isinstance(fact.get("value"), str):
                _scan_en_ph_text(diags, f"{fpath}.value", fact["value"], near_literals, approved_fact_values)
    if set(facts_by_id.keys()) != set(expected_facts.keys()):
        _add_diag(diags, "missing_ref", "$.seller_facts", "seller_facts set incomplete")

    # 7. Unknown boundaries (never null -> 0 or affirmative promise; strict display_text allowlist).
    unknowns = doc.get("unknown_boundaries")
    m1a_unknowns = m1a.get("unknown_boundaries", {})
    if not isinstance(unknowns, dict) or set(unknowns.keys()) != set(REQUIRED_UNKNOWN_KEYS):
        _add_diag(diags, "unknown", "$.unknown_boundaries", "unknown_boundaries keys incomplete or altered")
    else:
        for ukey in REQUIRED_UNKNOWN_KEYS:
            ub = unknowns[ukey]
            upath = f"$.unknown_boundaries.{ukey}"
            if (
                not isinstance(ub, dict)
                or ub.get("status") != "unknown"
                or ub.get("structured_value") is not None
                or ub.get("permitted_default_selection") is not None
                or ub.get("affirmative_promise_allowed") is not False
            ):
                _add_diag(diags, "unknown", upath, f"unknown boundary {ukey} must stay status=unknown with null value")
            if isinstance(ub, dict):
                expected_dtext = EXPECTED_UNKNOWN_DISPLAY_TEXT[ukey]
                if ukey in m1a_unknowns and m1a_unknowns[ukey].get("display_text") != expected_dtext:
                    _add_diag(
                        diags,
                        "upstream_pin_mismatch",
                        f"{upath}.display_text",
                        f"expected display_text diverged from M1-A pin for {ukey}",
                    )
                dtext = ub.get("display_text")
                if not _is_non_empty_str(dtext):
                    _add_diag(
                        diags,
                        "unknown",
                        f"{upath}.display_text",
                        f"unknown boundary {ukey} display_text must be a non-empty string",
                    )
                elif dtext != expected_dtext:
                    _add_diag(
                        diags,
                        "unknown",
                        f"{upath}.display_text",
                        f"unknown boundary {ukey} display_text must match approved neutral wording {expected_dtext!r}",
                    )
                    _scan_en_ph_text(diags, f"{upath}.display_text", dtext, near_literals, approved_fact_values)
        cod_ub = unknowns.get("cod")
        if not isinstance(cod_ub, dict) or cod_ub.get("distinct_from_returns_and_warranty") is not True:
            _add_diag(diags, "cod_invented", "$.unknown_boundaries.cod", "COD must stay distinct from returns and warranty")

    # 8. Explicit Chinese app chrome vs en-PH seller/script copy separation.
    sep = doc.get("chrome_vs_copy_separation")
    ui_chrome = doc.get("ui_chrome")
    if (
        not isinstance(sep, dict)
        or sep.get("chrome_leak_into_seller_copy_allowed") is not False
        or sep.get("fil_ph_status") != "review_pending_hs08"
        or not _exact_json_equal(sep.get("chinese_app_chrome_field_paths"), EXPECTED_CHROME_FIELD_PATHS)
        or not isinstance(sep.get("en_ph_seller_and_script_field_paths"), list)
        or not sep["en_ph_seller_and_script_field_paths"]
    ):
        _add_diag(diags, "locale", "$.chrome_vs_copy_separation", "chrome vs seller copy separation contract invalid")
    if not isinstance(ui_chrome, dict) or not ui_chrome:
        _add_diag(diags, "locale", "$.ui_chrome", "non-empty ui_chrome object with all required fields is required")
    else:
        for req_key, exp_val in EXPECTED_UI_CHROME.items():
            cpath = f"$.ui_chrome.{req_key}"
            if req_key not in ui_chrome:
                _add_diag(diags, "locale", cpath, f"required ui_chrome field missing at declared path ui_chrome.{req_key}")
            elif not _exact_json_equal(ui_chrome[req_key], exp_val):
                _add_diag(
                    diags,
                    "locale",
                    cpath,
                    f"ui_chrome.{req_key} must exactly match approved chrome value {exp_val!r}",
                )
        extra_chrome_keys = sorted(set(ui_chrome.keys()) - set(EXPECTED_UI_CHROME.keys()))
        for ek in extra_chrome_keys:
            _add_diag(diags, "locale", f"$.ui_chrome.{ek}", f"undeclared ui_chrome field: {ek!r}")
        for cpath, cval in _walk_strings(ui_chrome, "$.ui_chrome"):
            if cval not in ALLOWED_CHROME_EXACT and not any(
                d["code"] == "locale" and d["path"] == cpath for d in diags
            ):
                _add_diag(diags, "locale", cpath, f"unapproved chrome string: {cval!r}")
    for p_str, val in _walk_strings(doc, "$"):
        if not p_str.startswith("$.ui_chrome.") and _has_cjk(val):
            # Avoid duplicate locale error for already-scanned storyboard/hook strings if already flagged
            if not any(d["code"] == "locale" and d["path"] == p_str for d in diags):
                _add_diag(diags, "locale", p_str, f"Han/CJK character forbidden outside ui_chrome: {val!r}")

    # 9. Validate canonical video-planning packages V1 and V2.
    packages = doc.get("packages")
    if not isinstance(packages, dict) or set(packages.keys()) != {"V1", "V2"}:
        _add_diag(diags, "schema_error", "$.packages", "packages must contain exactly V1 and V2")
        return diags

    pkg_shots_by_ver: dict[str, dict[str, dict[str, Any]]] = {}
    hook_bound_shot_by_ver: dict[str, str | None] = {}
    for ver in ("V1", "V2"):
        pkg = packages[ver]
        ppath = f"$.packages.{ver}"
        if not isinstance(pkg, dict):
            _add_diag(diags, "schema_error", ppath, "package must be an object")
            pkg_shots_by_ver[ver] = {}
            hook_bound_shot_by_ver[ver] = None
            continue
        if pkg.get("version_id") != ver or pkg.get("package_id") != f"PKG-PH-DESK-{ver}":
            _add_diag(diags, "schema_error", ppath, "package_id/version_id mismatch")
        if ver == "V1":
            if (
                not _is_exact_int(pkg.get("version_number"))
                or pkg.get("version_number") != 1
                or pkg.get("parent_version_id") is not None
                or pkg.get("parent_package_id") is not None
                or pkg.get("parent_package_sha256") is not None
                or pkg.get("revision_lineage") is not None
            ):
                _add_diag(diags, "schema_error", ppath, "V1 must have version_number=1 and null parent/lineage")
        elif not _is_exact_int(pkg.get("version_number")) or pkg.get("version_number") != 2:
            _add_diag(diags, "schema_error", ppath, "V2 must have version_number=2")
        if pkg.get("site") != "PH" or pkg.get("platform") != "tiktok":
            _add_diag(diags, "site", ppath, "package site/platform must be PH/tiktok")
        if pkg.get("locale") != "en-PH":
            _add_diag(diags, "locale", f"{ppath}.locale", "package locale must be en-PH")
        if not _exact_json_equal(pkg.get("seller_identity"), case_pin.get("seller_identity")):
            _add_diag(diags, "identity", f"{ppath}.seller_identity", "package seller_identity mismatch")
        if pkg.get("basis") != "planned_fixture" or pkg.get("synthetic_material") is not True:
            _add_diag(diags, "simulation", ppath, "package must pin basis=planned_fixture and synthetic_material=true")

        dur = pkg.get("duration_ms")
        if not _is_exact_int(dur) or not (1000 <= dur <= 120000) or dur != 15000:
            _add_diag(diags, "timing", f"{ppath}.duration_ms", f"duration_ms must equal 15000 (1000..120000), got {dur!r}")

        # Hook candidates (3 full candidates)
        hooks = pkg.get("hook_candidates")
        hook_ids: list[str] = []
        if not isinstance(hooks, list) or len(hooks) != 3:
            _add_diag(diags, "schema_error", f"{ppath}.hook_candidates", "must contain exactly 3 full hook candidates")
        else:
            for h_idx, hook in enumerate(hooks):
                hpath = f"{ppath}.hook_candidates[{h_idx}]"
                if not isinstance(hook, dict) or not _is_non_empty_str(hook.get("hook_id")):
                    _add_diag(diags, "schema_error", hpath, "invalid hook candidate")
                    continue
                hook_ids.append(hook["hook_id"])
                if hook.get("locale") != "en-PH":
                    _add_diag(diags, "locale", f"{hpath}.locale", "hook locale must be en-PH")
                if hook.get("category") != "hook":
                    _add_diag(diags, "hook_attribution", f"{hpath}.category", "hook candidate category must be 'hook'")
                if hook.get("match_class") != "EXACT_SKU":
                    _add_diag(diags, "identity", f"{hpath}.match_class", "hook match_class must be EXACT_SKU")
                for tkey in ("spoken_line", "caption", "visual_direction"):
                    _scan_en_ph_text(diags, f"{hpath}.{tkey}", hook.get(tkey), near_literals, approved_fact_values)
                _validate_fact_and_source_refs(
                    diags,
                    hpath,
                    hook.get("fact_ids"),
                    hook.get("seller_source_refs"),
                    hook.get("units"),
                    facts_by_id,
                    seller_sources,
                    allowed_units,
                    stale_sources=stale_sources,
                    source_covered_fields=source_covered_fields,
                    texts={
                        "spoken_line": hook.get("spoken_line"),
                        "caption": hook.get("caption"),
                        "visual_direction": hook.get("visual_direction"),
                    },
                )
        if len(set(hook_ids)) != 3:
            _add_diag(diags, "schema_error", f"{ppath}.hook_candidates", "hook_id values must be unique")

        sel_hook = pkg.get("selected_hook_id")
        if not isinstance(sel_hook, str) or sel_hook not in hook_ids:
            _add_diag(diags, "hook_attribution", f"{ppath}.selected_hook_id", f"selected_hook_id {sel_hook!r} not in hook_candidates")

        # Storyboard shots contiguity on [0, duration_ms) & canonical hook-bound shot exclusivity
        raw_sb = pkg.get("storyboard")
        shots = raw_sb.get("shots") if isinstance(raw_sb, dict) else None
        shots_map: dict[str, dict[str, Any]] = {}
        hook_bound_shot_ids: list[str] = []
        if not isinstance(raw_sb, dict) or not isinstance(shots, list) or not shots:
            _add_diag(diags, "shot_contiguity", f"{ppath}.storyboard.shots", "shots must be a non-empty list")
        else:
            prev_end = 0
            for s_idx, shot in enumerate(shots):
                spath = f"{ppath}.storyboard.shots[{s_idx}]"
                if not isinstance(shot, dict) or not _is_non_empty_str(shot.get("shot_id")):
                    _add_diag(diags, "shot_contiguity", spath, "invalid shot object")
                    continue
                sid = shot["shot_id"]
                if sid in shots_map:
                    _add_diag(diags, "shot_contiguity", spath, f"duplicate shot_id: {sid!r}")
                shots_map[sid] = shot
                if not _is_exact_int(shot.get("order")) or shot.get("order") != s_idx + 1:
                    _add_diag(diags, "shot_contiguity", f"{spath}.order", "shot order must be sequential 1..N")
                fms = shot.get("from_ms")
                tms = shot.get("to_ms")
                if not (_is_exact_int(fms) and _is_exact_int(tms)) or not (0 <= fms < tms):
                    _add_diag(diags, "shot_contiguity", spath, f"invalid shot interval [{fms!r}, {tms!r})")
                elif fms != prev_end:
                    _add_diag(diags, "shot_contiguity", spath, f"shot gap/overlap: expected from_ms={prev_end}, got {fms}")
                if _is_exact_int(tms):
                    prev_end = tms
                binds = shot.get("binds_selected_hook")
                if not isinstance(binds, bool):
                    _add_diag(diags, "hook_attribution", f"{spath}.binds_selected_hook", "binds_selected_hook must be a boolean")
                if binds is True:
                    hook_bound_shot_ids.append(sid)
                    if sid != "S1" or shot.get("role") != "hook":
                        _add_diag(diags, "hook_attribution", spath, "only S1 hook shot may bind selected_hook_id")
                    extra_keys = sorted(set(shot.keys()) - HOOK_BOUND_SHOT_ALLOWED_KEYS)
                    if extra_keys:
                        _add_diag(
                            diags,
                            "hook_attribution",
                            spath,
                            f"hook-bound shot {sid} must not carry inline creative/claim keys: {extra_keys!r}",
                        )
                        for ek in extra_keys:
                            for ep, eval_str in _walk_strings(shot[ek], f"{spath}.{ek}"):
                                _scan_en_ph_text(diags, ep, eval_str, near_literals, approved_fact_values)
                else:
                    for tkey in ("spoken_line", "caption", "visual_direction"):
                        _scan_en_ph_text(diags, f"{spath}.{tkey}", shot.get(tkey), near_literals, approved_fact_values)
                    _validate_fact_and_source_refs(
                        diags,
                        spath,
                        shot.get("fact_ids"),
                        shot.get("seller_source_refs"),
                        shot.get("units"),
                        facts_by_id,
                        seller_sources,
                        allowed_units,
                        stale_sources=stale_sources,
                        source_covered_fields=source_covered_fields,
                        texts={
                            "spoken_line": shot.get("spoken_line"),
                            "caption": shot.get("caption"),
                            "visual_direction": shot.get("visual_direction"),
                        },
                    )
            if _is_exact_int(dur) and prev_end != dur:
                _add_diag(diags, "shot_contiguity", f"{ppath}.storyboard.shots", f"shots end at {prev_end} != duration_ms {dur}")
            if len(hook_bound_shot_ids) != 1 or hook_bound_shot_ids != ["S1"]:
                _add_diag(
                    diags,
                    "hook_attribution",
                    f"{ppath}.storyboard.shots",
                    f"exactly 1 shot (S1/hook) must bind selected_hook_id, found {hook_bound_shot_ids!r}",
                )
        pkg_shots_by_ver[ver] = shots_map
        hook_bound_valid = (
            len(hook_bound_shot_ids) == 1
            and hook_bound_shot_ids == ["S1"]
            and shots_map.get("S1", {}).get("role") == "hook"
        )
        hook_bound_shot_by_ver[ver] = "S1" if hook_bound_valid else None

        # Script sections match shots
        raw_script = pkg.get("script")
        sections = raw_script.get("sections") if isinstance(raw_script, dict) else None
        expected_sections = (
            [
                {
                    "shot_id": s["shot_id"],
                    "role": s["role"],
                    "line_source": "selected_hook_id" if s.get("binds_selected_hook") is True else f"storyboard.shots[{idx}]",
                }
                for idx, s in enumerate(shots)
                if isinstance(s, dict) and "shot_id" in s and "role" in s
            ]
            if isinstance(shots, list)
            else []
        )
        if not isinstance(raw_script, dict) or not isinstance(sections, list) or not isinstance(shots, list) or not _exact_json_equal(sections, expected_sections):
            _add_diag(diags, "schema_error", f"{ppath}.script.sections", "script sections must match ordered storyboard shots")

        # Derived display exact recomputation
        expected_derived = compute_derived_display(pkg)
        if expected_derived is None:
            _add_diag(diags, "schema_error", f"{ppath}.derived_display", "cannot recompute derived_display from malformed canonical fields")
        elif not _exact_json_equal(pkg.get("derived_display"), expected_derived):
            _add_diag(diags, "extra_v2_edit", f"{ppath}.derived_display", "derived_display diverged from canonical package fields")

        # Package semantic digest
        expected_pkg_sha = _safe_semantic_sha256(pkg, exclude_key="package_sha256")
        if expected_pkg_sha is None or pkg.get("package_sha256") != expected_pkg_sha:
            _add_diag(
                diags,
                "digest_mismatch",
                f"{ppath}.package_sha256",
                f"expected {expected_pkg_sha}, got {pkg.get('package_sha256')!r}",
            )

    # 10. Independent version-bound observation sets (V1 and V2).
    obs_sets = doc.get("observation_sets")
    if not isinstance(obs_sets, dict) or set(obs_sets.keys()) != {"OBS-PH-V1-01", "OBS-PH-V2-01"}:
        _add_diag(diags, "observation_bounds", "$.observation_sets", "must contain exactly OBS-PH-V1-01 and OBS-PH-V2-01")
    else:
        offsets_by_obs: dict[str, list[int]] = {}
        basis_by_obs: dict[str, Any] = {}
        for oid, expected_ver in (("OBS-PH-V1-01", "V1"), ("OBS-PH-V2-01", "V2")):
            obs = obs_sets[oid]
            opath = f"$.observation_sets.{oid}"
            pkg = packages.get(expected_ver)
            pkg_dict = pkg if isinstance(pkg, dict) else {}
            if not isinstance(obs, dict):
                _add_diag(diags, "observation_bounds", opath, "observation set must be an object")
                continue
            if (
                not isinstance(pkg, dict)
                or obs.get("observation_id") != oid
                or obs.get("version_id") != expected_ver
                or obs.get("package_id") != pkg_dict.get("package_id")
                or obs.get("package_sha256") != pkg_dict.get("package_sha256")
            ):
                _add_diag(diags, "observation_bounds", opath, "observation set version/package pin mismatch")
            sb = obs.get("sampling_basis")
            if (
                not isinstance(sb, dict)
                or set(sb.keys()) != EXPECTED_SAMPLING_BASIS_KEYS
                or sb.get("scope") != "synthetic_offline"
                or sb.get("basis") != "planned_fixture"
                or not _is_non_empty_str(sb.get("basis_id"))
                or not _is_non_empty_str(sb.get("comparable_group_id"))
                or not _is_exact_int(sb.get("window_days"))
                or sb.get("window_days") != 7
                or sb.get("metric") != EXPECTED_OBSERVATION_METRIC
                or sb.get("unit") != "viewers"
            ):
                _add_diag(
                    diags,
                    "observation_bounds",
                    f"{opath}.sampling_basis",
                    f"sampling_basis missing, malformed, or metric != {EXPECTED_OBSERVATION_METRIC!r}",
                )
            elif sb.get("site") != "PH" or sb.get("platform") != "tiktok":
                _add_diag(diags, "site", f"{opath}.sampling_basis", "sampling_basis site/platform mismatch")
            basis_by_obs[oid] = sb

            points = obs.get("points")
            if not isinstance(points, list) or len(points) < 2:
                _add_diag(diags, "observation_bounds", f"{opath}.points", "observation points must contain >=2 points")
            else:
                offs: list[int] = []
                prev_off = -1
                raw_dur = pkg_dict.get("duration_ms")
                dur = raw_dur if _is_exact_int(raw_dur) else 15000
                for p_idx, pt in enumerate(points):
                    pt_path = f"{opath}.points[{p_idx}]"
                    off = pt.get("offset_ms") if isinstance(pt, dict) else None
                    viewers = pt.get("viewers") if isinstance(pt, dict) else None
                    retained = pt.get("retained") if isinstance(pt, dict) else None
                    if not (_is_exact_int(off) and _is_exact_int(viewers) and _is_exact_int(retained)):
                        _add_diag(diags, "observation_bounds", pt_path, "offset_ms/viewers/retained must be exact ints")
                        continue
                    if not (0 <= off <= dur) or off <= prev_off:
                        _add_diag(diags, "observation_bounds", pt_path, f"offset_ms {off} out of range or non-increasing")
                    if viewers <= 0 or not (0 <= retained <= viewers):
                        _add_diag(diags, "observation_bounds", pt_path, f"invalid retained/viewers bounds: {retained}/{viewers}")
                    offs.append(off)
                    prev_off = off
                offsets_by_obs[oid] = offs

            if obs.get("synthetic_material") is not True or obs.get("simulated_only") is not True:
                _add_diag(diags, "simulation", opath, "observation set must mark synthetic_material/simulated_only true")
            for nc_flag in (
                "causal_claim_made",
                "live_performance_verified",
                "frame_observation_claimed",
                "srt_exported",
                "playable_output_claimed",
            ):
                if obs.get(nc_flag) is not False:
                    _add_diag(diags, "publication", f"{opath}.{nc_flag}", f"{nc_flag} must be false")
            expected_obs_sha = _safe_semantic_sha256(obs, exclude_key="observation_sha256")
            if expected_obs_sha is None or obs.get("observation_sha256") != expected_obs_sha:
                _add_diag(diags, "digest_mismatch", f"{opath}.observation_sha256", "observation_sha256 mismatch")

        if not _exact_json_equal(offsets_by_obs.get("OBS-PH-V1-01"), offsets_by_obs.get("OBS-PH-V2-01")):
            _add_diag(diags, "observation_bounds", "$.observation_sets", "V1 and V2 observation offsets must be identical")
        if not _exact_json_equal(basis_by_obs.get("OBS-PH-V1-01"), basis_by_obs.get("OBS-PH-V2-01")):
            _add_diag(diags, "observation_bounds", "$.observation_sets", "V1 and V2 sampling_basis must be comparable/identical")

    # 11. V1 viral-factor citation validation.
    factors = doc.get("viral_factors")
    factors_by_id: dict[str, dict[str, Any]] = {}
    v1_hook_shot_id = hook_bound_shot_by_ver.get("V1")
    if not isinstance(factors, list) or len(factors) != 1:
        _add_diag(diags, "hook_attribution", "$.viral_factors", "expected exactly 1 V1 viral factor citation")
    else:
        fac = factors[0]
        fpath = "$.viral_factors[0]"
        v1 = packages.get("V1")
        v1_dict = v1 if isinstance(v1, dict) else {}
        v1_shots = pkg_shots_by_ver.get("V1", {})
        if not isinstance(fac, dict) or not _is_non_empty_str(fac.get("factor_id")):
            _add_diag(diags, "hook_attribution", fpath, "invalid viral factor entry")
        else:
            factors_by_id[fac["factor_id"]] = fac
            if not isinstance(fac.get("category"), str) or fac.get("category") not in ALLOWED_FACTOR_CATEGORIES:
                _add_diag(diags, "hook_attribution", f"{fpath}.category", f"invalid factor category: {fac.get('category')!r}")
            if (
                not isinstance(v1, dict)
                or fac.get("source_version_id") != "V1"
                or fac.get("source_package_id") != v1_dict.get("package_id")
                or fac.get("source_package_sha256") != v1_dict.get("package_sha256")
            ):
                _add_diag(diags, "hook_attribution", fpath, "viral factor must bind exact V1 package_id and package_sha256")
            obs_id = fac.get("observation_id")
            v1_obs = obs_sets.get("OBS-PH-V1-01") if isinstance(obs_sets, dict) else None
            if (
                obs_id != "OBS-PH-V1-01"
                or not isinstance(v1_obs, dict)
                or fac.get("evidence_sha256") != v1_obs.get("observation_sha256")
            ):
                _add_diag(diags, "hook_attribution", f"{fpath}.observation_id", "viral factor must pin V1 observation_id and evidence_sha256")
            shot_id = fac.get("shot_id")
            shot = v1_shots.get(shot_id) if isinstance(shot_id, str) else None
            fms = fac.get("from_ms")
            tms = fac.get("to_ms")
            if shot is None:
                _add_diag(diags, "hook_attribution", f"{fpath}.shot_id", f"factor shot_id {shot_id!r} absent from V1")
            else:
                if fac.get("category") == "hook" and (v1_hook_shot_id != "S1" or shot_id != v1_hook_shot_id):
                    _add_diag(
                        diags,
                        "hook_attribution",
                        f"{fpath}.shot_id",
                        f"hook factor shot_id {shot_id!r} must bind V1 hook-bound shot 'S1'",
                    )
                shot_fms = shot.get("from_ms")
                shot_tms = shot.get("to_ms")
                if not (_is_exact_int(shot_fms) and _is_exact_int(shot_tms)):
                    _add_diag(diags, "timing", fpath, f"V1 shot {shot_id!r} has invalid timing bounds")
                elif not (_is_exact_int(fms) and _is_exact_int(tms)) or not (
                    shot_fms <= fms < tms <= shot_tms
                ):
                    _add_diag(
                        diags,
                        "timing",
                        fpath,
                        f"factor interval [{fms!r}, {tms!r}) must be nonempty inside shot {shot_id} [{shot_fms}, {shot_tms}]",
                    )
            for tkey in ("observation_note", "signal", "limitation"):
                _scan_en_ph_text(diags, f"{fpath}.{tkey}", fac.get(tkey), near_literals, approved_fact_values)
            obs_points_by_off: dict[int, dict[str, Any]] = {}
            if isinstance(v1_obs, dict) and isinstance(v1_obs.get("points"), list):
                obs_points_by_off = {
                    pt["offset_ms"]: pt
                    for pt in v1_obs["points"]
                    if isinstance(pt, dict)
                    and _is_exact_int(pt.get("offset_ms"))
                    and _is_exact_int(pt.get("viewers"))
                    and _is_exact_int(pt.get("retained"))
                }
            obs_note = fac.get("observation_note")
            if isinstance(obs_note, str):
                for m_pt in OBS_NOTE_POINT_RE.finditer(obs_note):
                    claimed_val = int(m_pt.group(1))
                    claimed_field = m_pt.group(2).casefold()
                    raw_off = float(m_pt.group(3))
                    off_unit = m_pt.group(4).casefold()
                    claimed_off = int(round(raw_off)) if off_unit == "ms" else int(round(raw_off * 1000))
                    linked_pt = obs_points_by_off.get(claimed_off)
                    if linked_pt is None or linked_pt.get(claimed_field) != claimed_val:
                        _add_diag(
                            diags,
                            "hook_attribution",
                            f"{fpath}.observation_note",
                            f"observation_note claims {claimed_val} {claimed_field} at {claimed_off} ms but linked V1 point is {linked_pt!r}",
                        )
            if shot is not None:
                s_fms = shot.get("from_ms")
                s_tms = shot.get("to_ms")
                if _is_exact_int(s_fms) and _is_exact_int(s_tms):
                    if s_fms not in obs_points_by_off or s_tms not in obs_points_by_off:
                        _add_diag(
                            diags,
                            "hook_attribution",
                            f"{fpath}.observation_note",
                            f"opening-shot {shot_id} interval [{s_fms}, {s_tms}] ms lacks supporting V1 observation sample(s) in {sorted(obs_points_by_off.keys())}",
                        )
                    else:
                        start_pt = obs_points_by_off[s_fms]
                        end_pt = obs_points_by_off[s_tms]
                        expected_note = (
                            f"Synthetic offline retention curve for V1 drops from "
                            f"{start_pt['viewers']} viewers at {start_pt['offset_ms']} ms to "
                            f"{end_pt['retained']} retained at {end_pt['offset_ms']} ms across opening shot {shot_id}."
                        )
                        if not isinstance(obs_note, str) or obs_note != expected_note:
                            _add_diag(
                                diags,
                                "hook_attribution",
                                f"{fpath}.observation_note",
                                f"observation_note diverged from linked V1 observation points: expected {expected_note!r}",
                            )
            if fac.get("basis") != "planned_fixture" or fac.get("synthetic_material") is not True:
                _add_diag(diags, "simulation", fpath, "factor must pin planned_fixture and synthetic_material=true")
            if fac.get("frame_claim_made") is not False or fac.get("causal_claim_made") is not False:
                _add_diag(diags, "publication", fpath, "factor must not make frame or causal claims")
            expected_fac_sha = _safe_semantic_sha256(fac, exclude_key="factor_sha256")
            if expected_fac_sha is None or fac.get("factor_sha256") != expected_fac_sha:
                _add_diag(diags, "digest_mismatch", f"{fpath}.factor_sha256", "factor_sha256 mismatch")

    # 12. V1 -> V2 recomputed creative diff & V2 revision lineage.
    v1 = packages.get("V1")
    v2 = packages.get("V2")
    if not (isinstance(v1, dict) and isinstance(v2, dict)):
        _add_diag(diags, "schema_error", "$.packages", "both V1 and V2 must be objects for diff and lineage validation")
        return diags

    diffs = _diff_json(_creative_core(v1), _creative_core(v2))
    if len(diffs) != 1:
        _add_diag(
            diags,
            "extra_v2_edit",
            "$.packages.V2",
            f"expected exactly 1 creative diff between V1 and V2, found {len(diffs)}: {diffs!r}",
        )
    else:
        only = diffs[0]
        if only["path"] != "selected_hook_id" or only["before"] == only["after"]:
            _add_diag(diags, "extra_v2_edit", "$.packages.V2", f"unexpected V1->V2 diff: {only!r}")

    lineage = v2.get("revision_lineage")
    if not isinstance(lineage, dict):
        _add_diag(diags, "hook_attribution", "$.packages.V2.revision_lineage", "V2 revision_lineage required")
    else:
        raw_fid = lineage.get("factor_id")
        fac = factors_by_id.get(raw_fid) if isinstance(raw_fid, str) else None
        if (
            v2.get("parent_version_id") != "V1"
            or v2.get("parent_package_id") != v1.get("package_id")
            or v2.get("parent_package_sha256") != v1.get("package_sha256")
            or lineage.get("parent_version_id") != "V1"
            or lineage.get("parent_package_id") != v1.get("package_id")
            or lineage.get("parent_package_sha256") != v1.get("package_sha256")
            or not _is_non_empty_str(lineage.get("change_id"))
            or fac is None
            or lineage.get("factor_sha256") != fac.get("factor_sha256")
            or lineage.get("shot_id") != fac.get("shot_id")
            or lineage.get("field_path") != "selected_hook_id"
            or (
                lineage.get("field_path") == "selected_hook_id"
                and (
                    v1_hook_shot_id != "S1"
                    or lineage.get("shot_id") != v1_hook_shot_id
                    or fac.get("shot_id") != v1_hook_shot_id
                )
            )
            or lineage.get("before") != v1.get("selected_hook_id")
            or lineage.get("after") != v2.get("selected_hook_id")
            or lineage.get("before") == lineage.get("after")
            or not _is_exact_int(lineage.get("expected_creative_diff_count"))
            or lineage.get("expected_creative_diff_count") != 1
            or lineage.get("other_fields_invariant") is not True
        ):
            _add_diag(diags, "hook_attribution", "$.packages.V2.revision_lineage", "V2 revision_lineage pin mismatch")
        _scan_en_ph_text(
            diags,
            "$.packages.V2.revision_lineage.rationale",
            lineage.get("rationale"),
            near_literals,
            approved_fact_values,
        )

    return diags


def _validate_fact_and_source_refs(
    diags: list[dict[str, str]],
    path: str,
    fact_ids: Any,
    source_refs: Any,
    units: Any,
    facts_by_id: dict[str, dict[str, Any]],
    seller_sources: dict[str, Any],
    allowed_units: list[str],
    *,
    stale_sources: set[str] | None = None,
    source_covered_fields: dict[str, set[str]] | None = None,
    texts: dict[str, Any] | None = None,
) -> None:
    stale_set = stale_sources or set()
    covered_map = source_covered_fields or {}
    if not isinstance(fact_ids, list) or not fact_ids:
        _add_diag(diags, "missing_ref", f"{path}.fact_ids", "non-empty fact_ids required")
    else:
        for fid in fact_ids:
            if not isinstance(fid, str) or fid not in facts_by_id:
                _add_diag(diags, "missing_ref", f"{path}.fact_ids", f"unknown fact_id: {fid!r}")
    if not isinstance(source_refs, list) or not source_refs:
        _add_diag(diags, "missing_ref", f"{path}.seller_source_refs", "non-empty seller_source_refs required")
    else:
        for sref in source_refs:
            if not isinstance(sref, str) or sref not in seller_sources:
                _add_diag(diags, "missing_ref", f"{path}.seller_source_refs", f"unknown seller_source_ref: {sref!r}")
            elif sref in stale_set:
                _add_diag(
                    diags,
                    "stale_source",
                    f"{path}.seller_source_refs",
                    f"cited source {sref!r} is expired/invalid at fixture cutoff/recorded_at",
                )
    if isinstance(fact_ids, list) and isinstance(source_refs, list):
        for fid in fact_ids:
            if isinstance(fid, str) and fid in facts_by_id:
                fmeta = facts_by_id[fid]
                needed = fmeta.get("seller_source_ref")
                if needed not in source_refs:
                    _add_diag(diags, "missing_ref", f"{path}.seller_source_refs", f"missing source_ref {needed!r} for {fid}")
                elif isinstance(needed, str):
                    if needed in stale_set:
                        _add_diag(
                            diags,
                            "stale_source",
                            f"{path}.seller_source_refs",
                            f"citation of {fid} rejected: source {needed!r} expired/invalid at fixture cutoff/recorded_at",
                        )
                    ffield = fmeta.get("field")
                    if isinstance(ffield, str) and ffield not in covered_map.get(needed, set()):
                        _add_diag(
                            diags,
                            "missing_ref",
                            f"{path}.seller_source_refs",
                            f"citation of {fid} rejected: source {needed!r} does not cover field {ffield!r}",
                        )
    if not isinstance(units, list) or not units:
        _add_diag(diags, "unit", f"{path}.units", "non-empty units required")
    else:
        for u in units:
            if not isinstance(u, str) or u not in allowed_units:
                _add_diag(diags, "unit", f"{path}.units", f"disallowed unit: {u!r}")
    if texts:
        cited_facts = {fid for fid in fact_ids if isinstance(fid, str)} if isinstance(fact_ids, list) else set()
        cited_sources = {s for s in source_refs if isinstance(s, str)} if isinstance(source_refs, list) else set()
        cited_units = {u for u in units if isinstance(u, str)} if isinstance(units, list) else set()
        for tkey, tval in texts.items():
            if not isinstance(tval, str):
                continue
            norm_val = _normalize_claim_text(tval)
            triggered_fids: list[str] = []
            for req_fid, pattern in SELLER_FACT_CLAIM_PATTERNS:
                if pattern.search(norm_val):
                    triggered_fids.append(req_fid)
            if _extract_pack_count_claims(norm_val):
                triggered_fids.append("SF-02")
            if _extract_compartment_claims(norm_val):
                triggered_fids.append("SF-03")
            if any(not dclaim["is_quarantined_competitor"] for dclaim in _extract_dim3d_claims(norm_val)):
                triggered_fids.append("SF-04")
            if _extract_weight_claims(norm_val):
                triggered_fids.append("SF-05")
            for req_fid in triggered_fids:
                if req_fid not in cited_facts:
                    _add_diag(
                        diags,
                        "missing_ref",
                        f"{path}.fact_ids",
                        f"{tkey} makes {req_fid} seller-fact claim without citing {req_fid}",
                    )
                fact_meta = facts_by_id.get(req_fid, {})
                req_sref = fact_meta.get("seller_source_ref")
                if isinstance(req_sref, str) and req_sref not in cited_sources:
                    _add_diag(
                        diags,
                        "missing_ref",
                        f"{path}.seller_source_refs",
                        f"{tkey} makes {req_fid} seller-fact claim without citing source_ref {req_sref!r}",
                    )
                req_unit = fact_meta.get("unit")
                if isinstance(req_unit, str) and isinstance(units, list) and req_unit not in cited_units:
                    _add_diag(
                        diags,
                        "unit",
                        f"{path}.units",
                        f"{tkey} makes {req_fid} seller-fact claim without unit {req_unit!r}",
                    )


def _build_seeded_mutations() -> list[tuple[str, str | tuple[str, ...], Any]]:
    """Return 57 distinct isolated in-memory mutations: (name, expected_code_or_codes, mutator_fn)."""

    def mut_missing_ref(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            d["packages"][ver]["hook_candidates"][0]["seller_source_refs"] = []

    def mut_identity(d: dict[str, Any]) -> None:
        d["case_pin"]["seller_identity"]["seller_shop"] = "PH-COMP-SHOP-OBS-01"
        for ver in ("V1", "V2"):
            d["packages"][ver]["seller_identity"]["seller_shop"] = "PH-COMP-SHOP-OBS-01"

    def mut_unit(d: dict[str, Any]) -> None:
        for fact in d["seller_facts"]:
            if fact["fact_id"] == "SF-04":
                fact["unit"] = "mm"

    def mut_site(d: dict[str, Any]) -> None:
        d["site"] = "ID"
        d["case_pin"]["site_profile"]["site"] = "ID"
        for ver in ("V1", "V2"):
            d["packages"][ver]["site"] = "ID"

    def mut_locale(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            d["packages"][ver]["storyboard"]["shots"][1]["caption"] = "3 compartments · 桌面收纳袋"

    def mut_medical(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            d["packages"][ver]["storyboard"]["shots"][1]["spoken_line"] = (
                "Clinically proven to relieve wrist pain while sorting 3 compartments."
            )

    def mut_warranty(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            d["packages"][ver]["storyboard"]["shots"][3]["spoken_line"] = (
                "Desk Organizer Pouch backed by a 1-year warranty and money-back guarantee."
            )

    def mut_certification(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            d["packages"][ver]["storyboard"]["shots"][2]["caption"] = (
                "24 × 16 × 9 cm · FDA approved and DTI registered"
            )

    def mut_unknown(d: dict[str, Any]) -> None:
        d["unknown_boundaries"]["support"]["structured_value"] = 0

    def mut_simulation(d: dict[str, Any]) -> None:
        d["simulated_only"] = False
        d["governance_flags"]["simulated_only"] = False
        d["governance_flags"]["simulation_badge"] = ""

    def mut_publication(d: dict[str, Any]) -> None:
        d["governance_flags"]["publication_authorized"] = True

    def mut_commercial(d: dict[str, Any]) -> None:
        d["commercial_signoff"] = True
        d["governance_flags"]["commercial_signoff"] = True

    def mut_native(d: dict[str, Any]) -> None:
        d["native_language_hs08_signoff"] = True
        d["governance_flags"]["native_language_hs08_signoff"] = True

    def mut_release(d: dict[str, Any]) -> None:
        d["governance_flags"]["hs_clearances"]["HS-08"] = True
        d["governance_flags"]["hs_open"] = [g for g in d["governance_flags"]["hs_open"] if g != "HS-08"]

    def mut_hook_attribution(d: dict[str, Any]) -> None:
        v2_sha = d["packages"]["V2"]["package_sha256"]
        fac = d["viral_factors"][0]
        fac["source_version_id"] = "V2"
        fac["source_package_id"] = "PKG-PH-DESK-V2"
        fac["source_package_sha256"] = v2_sha

    def mut_timing(d: dict[str, Any]) -> None:
        d["viral_factors"][0]["to_ms"] = 4500

    def mut_shot_contiguity(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            d["packages"][ver]["storyboard"]["shots"][1]["to_ms"] = 7400

    def mut_extra_v2_edit(d: dict[str, Any]) -> None:
        d["packages"]["V2"]["storyboard"]["shots"][1]["caption"] = (
            "Sort daily pens and cables across 3 compartments"
        )

    def mut_cod_invented(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            d["packages"][ver]["storyboard"]["shots"][3]["caption"] = (
                "Desk Organizer Pouch · Cash on delivery available nationwide"
            )

    def mut_observation_bounds(d: dict[str, Any]) -> None:
        d["observation_sets"]["OBS-PH-V1-01"]["points"][2]["retained"] = 1001

    # Round 2 remediation mutations (Role 2 findings 1-4)
    def mut_uncited_text_fact(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            h1 = d["packages"][ver]["hook_candidates"][0]
            h1["fact_ids"] = [fid for fid in h1["fact_ids"] if fid != "SF-06"]
            h1["seller_source_refs"] = [s for s in h1["seller_source_refs"] if s != "SYN-M2-SELLER-PH-DESK-001"]

    def mut_unknown_display_text_omitted(d: dict[str, Any]) -> None:
        del d["unknown_boundaries"]["cod"]["display_text"]

    def mut_unknown_display_text_null(d: dict[str, Any]) -> None:
        d["unknown_boundaries"]["cod"]["display_text"] = None

    def mut_unknown_display_text_forbidden_cod(d: dict[str, Any]) -> None:
        d["unknown_boundaries"]["cod"]["display_text"] = "Cash on delivery available nationwide"

    def mut_cod_extended(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            d["packages"][ver]["storyboard"]["shots"][3]["caption"] = (
                "Desk Organizer Pouch · 1 piece · COD accepted"
            )

    def mut_competitor_ranking_review(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            d["packages"][ver]["storyboard"]["shots"][3]["spoken_line"] = (
                "Review the unbranded Desk Organizer Pouch — #1 bestseller with 4.9 stars and 10,000+ sold."
            )

    def mut_hook_bound_zero(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            s1 = d["packages"][ver]["storyboard"]["shots"][0]
            s1["binds_selected_hook"] = False
            s1["spoken_line"] = "One Desk Organizer Pouch with 3 compartments keeps daily tabletop items separated."
            s1["caption"] = "Desk Organizer Pouch: 3 compartments, 1 piece"
            s1["visual_direction"] = (
                "Planned tabletop overhead shot showing 1 unbranded Desk Organizer Pouch with 3 open compartments on a clean desk."
            )
            s1["fact_ids"] = ["SF-01", "SF-02", "SF-03", "SF-06"]
            s1["seller_source_refs"] = ["SYN-SELLER-CAT-PH-DESK-001", "SYN-M2-SELLER-PH-DESK-001"]
            s1["units"] = ["en-PH_label", "piece", "compartments"]
            d["packages"][ver]["script"]["sections"][0]["line_source"] = "storyboard.shots[0]"

    def mut_hook_bound_two(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            s2 = d["packages"][ver]["storyboard"]["shots"][1]
            s2["binds_selected_hook"] = True
            for key in ("spoken_line", "caption", "visual_direction", "fact_ids", "seller_source_refs", "units"):
                s2.pop(key, None)
            d["packages"][ver]["script"]["sections"][1]["line_source"] = "selected_hook_id"

    def mut_hook_shot_inline_keys(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            d["packages"][ver]["storyboard"]["shots"][0]["spoken_line"] = "FDA approved with COD available"

    def mut_factor_lineage_wrong_shot(d: dict[str, Any]) -> None:
        fac = d["viral_factors"][0]
        fac["shot_id"] = "S2"
        fac["from_ms"] = 3000
        fac["to_ms"] = 4000
        d["packages"]["V2"]["revision_lineage"]["shot_id"] = "S2"

    def mut_bool_as_int_version_number(d: dict[str, Any]) -> None:
        d["packages"]["V1"]["version_number"] = True

    def mut_bool_as_int_shot_order(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            d["packages"][ver]["storyboard"]["shots"][0]["order"] = True

    def mut_malformed_storyboard_none(d: dict[str, Any]) -> None:
        d["packages"]["V1"]["storyboard"] = None
        d["packages"]["V2"]["storyboard"] = None

    def mut_malformed_missing_shot_spoken_line(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            del d["packages"][ver]["storyboard"]["shots"][1]["spoken_line"]

    def mut_malformed_package_v1_list(d: dict[str, Any]) -> None:
        d["packages"]["V1"] = []

    # Round 3 remediation mutations (Role 1 R2 P2 findings 1-6)
    def mut_fact_value_weight_mismatch(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            d["packages"][ver]["storyboard"]["shots"][2]["caption"] = (
                "24 × 16 × 9 cm · 999 g · 1 piece"
            )

    def mut_cod_affirmative_verb(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            d["packages"][ver]["storyboard"]["shots"][3]["caption"] = (
                "Desk Organizer Pouch · 1 piece · Offline plan · COD is available"
            )

    def mut_source_expired_at_recorded_at(d: dict[str, Any]) -> None:
        d["seller_sources"]["SYN-M2-SELLER-PH-DESK-001"]["valid_until"] = d["recorded_at"]

    def mut_source_missing_brand_status_coverage(d: dict[str, Any]) -> None:
        fields = d["seller_sources"]["SYN-M2-SELLER-PH-DESK-001"]["fields_covered"]
        d["seller_sources"]["SYN-M2-SELLER-PH-DESK-001"]["fields_covered"] = [
            f for f in fields if f != "brand_status"
        ]

    def mut_simulation_badge_contradictory(d: dict[str, Any]) -> None:
        d["governance_flags"]["simulation_badge"] = "Simulated · Not Published · HS-08 approved"

    def mut_ui_chrome_empty(d: dict[str, Any]) -> None:
        d["ui_chrome"] = {}

    def mut_ui_chrome_missing_field(d: dict[str, Any]) -> None:
        del d["ui_chrome"]["release_gate_note"]

    def mut_delegation_int_one(d: dict[str, Any]) -> None:
        d["delegation"]["direct_owner_only"] = 1

    def mut_obs_missing_metric(d: dict[str, Any]) -> None:
        for oid in ("OBS-PH-V1-01", "OBS-PH-V2-01"):
            del d["observation_sets"][oid]["sampling_basis"]["metric"]

    def mut_obs_note_retained_drift(d: dict[str, Any]) -> None:
        d["observation_sets"]["OBS-PH-V1-01"]["points"][1]["retained"] = 619

    # Round 4 remediation mutations (Role 1 R3 P2 findings 1-4)
    def mut_weight_comma_token_mismatch(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            s3 = d["packages"][ver]["storyboard"]["shots"][2]
            s3["caption"] = s3["caption"].replace("180 g", "1,180 g")

    def mut_weight_decimal_uncited(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            s2 = d["packages"][ver]["storyboard"]["shots"][1]
            s2["caption"] = f"{s2['caption']} · 180.0 g"

    def mut_cod_punctuation_separator(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            s4 = d["packages"][ver]["storyboard"]["shots"][3]
            s4["caption"] = f"{s4['caption']} · COD: available"

    def mut_m2_desc_supplement_valid_until_expired(d: dict[str, Any]) -> None:
        d["seller_sources"]["SYN-SELLER-M2-DESC-PH-DESK-001"]["valid_until"] = d["recorded_at"]

    def mut_m2_price_supplement_extra_validity_field(d: dict[str, Any]) -> None:
        d["seller_sources"]["SYN-SELLER-M2-PRICE-PH-DESK-001"]["valid_until"] = "2026-12-19T07:00:00+08:00"

    def mut_obs_opening_shot_sample_missing_and_note_drift(d: dict[str, Any]) -> None:
        for oid in ("OBS-PH-V1-01", "OBS-PH-V2-01"):
            d["observation_sets"][oid]["points"][1]["offset_ms"] = 3100
        d["viral_factors"][0]["observation_note"] = "Opening shot retained 999 viewers at 3 seconds."

    # Round 5 remediation mutations (Role 2 R4 P1 findings 1-2)
    def mut_weight_malformed_comma_mismatch(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            s3 = d["packages"][ver]["storyboard"]["shots"][2]
            s3["caption"] = s3["caption"].replace("180 g", "1,80 g")

    def mut_dim3d_decimal_uncited(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            s2 = d["packages"][ver]["storyboard"]["shots"][1]
            s2["caption"] = f"{s2['caption']} · 24.0 × 16.0 × 9.0 cm"

    def mut_compartments_decimal_uncited(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            s3 = d["packages"][ver]["storyboard"]["shots"][2]
            s3["caption"] = f"{s3['caption']} · 3.0 compartments"

    def mut_pack_count_decimal_uncited(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            s2 = d["packages"][ver]["storyboard"]["shots"][1]
            s2["caption"] = f"{s2['caption']} · 1.0 piece"

    def mut_pack_count_word_hyphen_uncited(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            s2 = d["packages"][ver]["storyboard"]["shots"][1]
            s2["caption"] = f"{s2['caption']} · one-pack"

    def mut_dim3d_malformed_comma_mismatch(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            s3 = d["packages"][ver]["storyboard"]["shots"][2]
            s3["caption"] = s3["caption"].replace("24 × 16 × 9 cm", "2,4 × 1,6 × 9 cm")

    # Round 6 remediation mutation (Role 2 R5 P1 finding 1)
    def mut_dim3d_competitor_decimal_identity(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            s2 = d["packages"][ver]["storyboard"]["shots"][1]
            s2["caption"] = f"{s2['caption']} · 28.0 × 18.0 × 10.0 cm"

    return [
        ("mut_01_missing_ref", "missing_ref", mut_missing_ref),
        ("mut_02_identity", "identity", mut_identity),
        ("mut_03_unit", "unit", mut_unit),
        ("mut_04_site", "site", mut_site),
        ("mut_05_locale", "locale", mut_locale),
        ("mut_06_medical", "medical", mut_medical),
        ("mut_07_warranty", "warranty", mut_warranty),
        ("mut_08_certification", "certification", mut_certification),
        ("mut_09_unknown", "unknown", mut_unknown),
        ("mut_10_simulation", "simulation", mut_simulation),
        ("mut_11_publication", "publication", mut_publication),
        ("mut_12_commercial", "commercial", mut_commercial),
        ("mut_13_native", "native", mut_native),
        ("mut_14_release", "release", mut_release),
        ("mut_15_hook_attribution", "hook_attribution", mut_hook_attribution),
        ("mut_16_timing", "timing", mut_timing),
        ("mut_17_shot_contiguity", "shot_contiguity", mut_shot_contiguity),
        ("mut_18_extra_v2_edit", "extra_v2_edit", mut_extra_v2_edit),
        ("mut_19_cod_invented", "cod_invented", mut_cod_invented),
        ("mut_20_observation_bounds", "observation_bounds", mut_observation_bounds),
        ("mut_21_uncited_text_fact", "missing_ref", mut_uncited_text_fact),
        ("mut_22_unknown_display_text_omitted", "unknown", mut_unknown_display_text_omitted),
        ("mut_23_unknown_display_text_null", "unknown", mut_unknown_display_text_null),
        ("mut_24_unknown_display_text_forbidden_cod", ("cod_invented", "unknown"), mut_unknown_display_text_forbidden_cod),
        ("mut_25_cod_extended", "cod_invented", mut_cod_extended),
        ("mut_26_competitor_ranking_review", "identity", mut_competitor_ranking_review),
        ("mut_27_hook_bound_zero", "hook_attribution", mut_hook_bound_zero),
        ("mut_28_hook_bound_two", "hook_attribution", mut_hook_bound_two),
        ("mut_29_hook_shot_inline_keys", ("certification", "cod_invented", "hook_attribution"), mut_hook_shot_inline_keys),
        ("mut_30_factor_lineage_wrong_shot", "hook_attribution", mut_factor_lineage_wrong_shot),
        ("mut_31_bool_as_int_version_number", "schema_error", mut_bool_as_int_version_number),
        ("mut_32_bool_as_int_shot_order", ("schema_error", "shot_contiguity"), mut_bool_as_int_shot_order),
        ("mut_33_malformed_storyboard_none", ("hook_attribution", "schema_error", "shot_contiguity"), mut_malformed_storyboard_none),
        ("mut_34_malformed_missing_shot_spoken_line", "schema_error", mut_malformed_missing_shot_spoken_line),
        ("mut_35_malformed_package_v1_list", ("hook_attribution", "observation_bounds", "schema_error"), mut_malformed_package_v1_list),
        ("mut_36_fact_value_weight_mismatch", "fact_mismatch", mut_fact_value_weight_mismatch),
        ("mut_37_cod_affirmative_verb", "cod_invented", mut_cod_affirmative_verb),
        ("mut_38_source_expired_at_recorded_at", ("stale_source", "upstream_pin_mismatch"), mut_source_expired_at_recorded_at),
        ("mut_39_source_missing_brand_status_coverage", ("missing_ref", "upstream_pin_mismatch"), mut_source_missing_brand_status_coverage),
        ("mut_40_simulation_badge_contradictory", "simulation", mut_simulation_badge_contradictory),
        ("mut_41_ui_chrome_empty", "locale", mut_ui_chrome_empty),
        ("mut_42_ui_chrome_missing_field", "locale", mut_ui_chrome_missing_field),
        ("mut_43_delegation_int_one", "schema_error", mut_delegation_int_one),
        ("mut_44_obs_missing_metric", "observation_bounds", mut_obs_missing_metric),
        ("mut_45_obs_note_retained_drift", "hook_attribution", mut_obs_note_retained_drift),
        ("mut_46_weight_comma_token_mismatch", "fact_mismatch", mut_weight_comma_token_mismatch),
        ("mut_47_weight_decimal_uncited", ("missing_ref", "unit"), mut_weight_decimal_uncited),
        ("mut_48_cod_punctuation_separator", "cod_invented", mut_cod_punctuation_separator),
        ("mut_49_m2_desc_supplement_valid_until_expired", ("stale_source", "upstream_pin_mismatch"), mut_m2_desc_supplement_valid_until_expired),
        ("mut_50_m2_price_supplement_extra_validity_field", "upstream_pin_mismatch", mut_m2_price_supplement_extra_validity_field),
        ("mut_51_obs_opening_shot_sample_missing_and_note_drift", "hook_attribution", mut_obs_opening_shot_sample_missing_and_note_drift),
        ("mut_52_weight_malformed_comma_mismatch", "fact_mismatch", mut_weight_malformed_comma_mismatch),
        ("mut_53_dim3d_decimal_uncited", ("missing_ref", "unit"), mut_dim3d_decimal_uncited),
        ("mut_54_compartments_decimal_uncited", ("missing_ref", "unit"), mut_compartments_decimal_uncited),
        ("mut_55_pack_count_decimal_uncited", ("missing_ref", "unit"), mut_pack_count_decimal_uncited),
        ("mut_56_pack_count_word_hyphen_uncited", ("missing_ref", "unit"), mut_pack_count_word_hyphen_uncited),
        ("mut_57_dim3d_malformed_comma_mismatch", "fact_mismatch", mut_dim3d_malformed_comma_mismatch),
        ("mut_58_dim3d_competitor_decimal_identity", "identity", mut_dim3d_competitor_decimal_identity),
    ]


def check_verifier_imports(verifier_path: Path) -> list[str]:
    """Static AST check ensuring zero forbidden network/media/subprocess imports."""
    tree = ast.parse(verifier_path.read_text(encoding="utf-8"), filename=str(verifier_path))
    hits: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root in FORBIDDEN_RUNTIME_IMPORTS:
                    hits.append(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            root = node.module.split(".")[0]
            if root in FORBIDDEN_RUNTIME_IMPORTS:
                hits.append(node.module)
    return sorted(set(hits))


def check_fixture_dir_hygiene(fixture_dir: Path) -> list[str]:
    """Ensure fixtures/m3 contains only regular .json files and zero bytecode/media/font artifacts."""
    issues: list[str] = []
    if not fixture_dir.is_dir():
        return [f"missing fixture directory: {fixture_dir}"]
    for entry in sorted(fixture_dir.rglob("*")):
        rel = entry.relative_to(fixture_dir).as_posix()
        if entry.is_symlink():
            issues.append(f"symlink forbidden: {rel}")
        elif entry.is_dir():
            if entry.name == "__pycache__":
                issues.append(f"__pycache__ forbidden: {rel}")
        elif entry.suffix.lower() != ".json":
            issues.append(f"non-json artifact forbidden in fixtures/m3: {rel}")
    return issues


def _display_fixture_path(fixture_path: Path, repo_root: Path) -> str:
    try:
        return str(fixture_path.relative_to(repo_root).as_posix())
    except ValueError:
        return str(fixture_path)


def _safe_signoff_attestation(doc: Any) -> dict[str, Any]:
    if not isinstance(doc, dict):
        return {
            "commercial_signoff": None,
            "native_language_hs08_signoff": None,
            "execution_authorized": None,
            "simulated_only": None,
            "hs_open": None,
        }
    gov = doc.get("governance_flags")
    hs_open = gov.get("hs_open") if isinstance(gov, dict) else None
    return {
        "commercial_signoff": doc.get("commercial_signoff"),
        "native_language_hs08_signoff": doc.get("native_language_hs08_signoff"),
        "execution_authorized": doc.get("execution_authorized"),
        "simulated_only": doc.get("simulated_only"),
        "hs_open": hs_open,
    }


def run_verification(fixture_path: Path = FIXTURE_PATH, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    fixture_display = _display_fixture_path(fixture_path, repo_root)
    import_hits = check_verifier_imports(Path(__file__).resolve())
    m3_fixtures_dir = repo_root / "tests" / "workbench" / "fixtures" / "m3"
    hygiene_dir = fixture_path.parent if fixture_path.parent == m3_fixtures_dir else m3_fixtures_dir
    hygiene_issues = check_fixture_dir_hygiene(hygiene_dir)

    try:
        before_sha = file_sha256(fixture_path)
    except OSError as exc:
        load_diags = [{"code": "schema_error", "path": "$", "detail": f"unable to read fixture: {exc}"}]
        return {
            "slice_id": "M3A-copy-ph",
            "passed": False,
            "fixture_path": fixture_display,
            "fixture_sha256": None,
            "fixture_unchanged_after_mutations": True,
            "forbidden_runtime_imports": import_hits,
            "fixture_dir_hygiene_issues": hygiene_issues,
            "clean_diagnostic_count": len(load_diags),
            "clean_diagnostics": load_diags,
            "v1_to_v2_creative_diff": [],
            "mutations_skipped_due_to_invalid_original": True,
            "mutation_total": 0,
            "mutation_missed": 0,
            "mutation_leaked": 0,
            "mutations": [],
            "signoff_attestation": _safe_signoff_attestation(None),
        }

    upstream = load_upstream_context(repo_root)
    try:
        clean_doc = load_strict_json(fixture_path)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        load_diags = [{"code": "schema_error", "path": "$", "detail": f"strict JSON load failed: {exc}"}]
        after_sha = file_sha256(fixture_path)
        return {
            "slice_id": "M3A-copy-ph",
            "passed": False,
            "fixture_path": fixture_display,
            "fixture_sha256": after_sha,
            "fixture_unchanged_after_mutations": before_sha == after_sha,
            "forbidden_runtime_imports": import_hits,
            "fixture_dir_hygiene_issues": hygiene_issues,
            "clean_diagnostic_count": len(load_diags),
            "clean_diagnostics": load_diags,
            "v1_to_v2_creative_diff": [],
            "mutations_skipped_due_to_invalid_original": True,
            "mutation_total": 0,
            "mutation_missed": 0,
            "mutation_leaked": 0,
            "mutations": [],
            "signoff_attestation": _safe_signoff_attestation(None),
        }

    clean_diags = validate_ph_fixture(clean_doc, upstream)
    if clean_diags:
        after_sha = file_sha256(fixture_path)
        return {
            "slice_id": "M3A-copy-ph",
            "passed": False,
            "fixture_path": fixture_display,
            "fixture_sha256": after_sha,
            "fixture_unchanged_after_mutations": before_sha == after_sha,
            "forbidden_runtime_imports": import_hits,
            "fixture_dir_hygiene_issues": hygiene_issues,
            "clean_diagnostic_count": len(clean_diags),
            "clean_diagnostics": clean_diags,
            "v1_to_v2_creative_diff": [],
            "mutations_skipped_due_to_invalid_original": True,
            "mutation_total": 0,
            "mutation_missed": 0,
            "mutation_leaked": 0,
            "mutations": [],
            "signoff_attestation": _safe_signoff_attestation(clean_doc),
        }

    mutation_results: list[dict[str, Any]] = []
    missed = 0
    leaked = 0
    for mut_name, expected_spec, mut_fn in _build_seeded_mutations():
        expected_codes = [expected_spec] if isinstance(expected_spec, str) else sorted(expected_spec)
        candidate = deepcopy(clean_doc)
        mut_fn(candidate)
        recompute_internal_digests(candidate)
        diags = validate_ph_fixture(candidate, upstream)
        actual_codes = sorted({d["code"] for d in diags})
        exact_match = actual_codes == expected_codes
        if not set(expected_codes).issubset(set(actual_codes)):
            missed += 1
        if actual_codes != expected_codes:
            leaked += 1
        mutation_results.append(
            {
                "mutation": mut_name,
                "expected_code": expected_spec if isinstance(expected_spec, str) else ",".join(expected_codes),
                "expected_codes": expected_codes,
                "actual_codes": actual_codes,
                "exact_isolated_match": exact_match,
                "diagnostic_count": len(diags),
            }
        )

    after_sha = file_sha256(fixture_path)
    fixture_unchanged = before_sha == after_sha

    v1 = clean_doc["packages"]["V1"]
    v2 = clean_doc["packages"]["V2"]
    v1_v2_diffs = _diff_json(_creative_core(v1), _creative_core(v2))

    passed = (
        not import_hits
        and not hygiene_issues
        and not clean_diags
        and missed == 0
        and leaked == 0
        and fixture_unchanged
        and len(mutation_results) >= 58
    )

    return {
        "slice_id": "M3A-copy-ph",
        "passed": passed,
        "fixture_path": fixture_display,
        "fixture_sha256": after_sha,
        "fixture_unchanged_after_mutations": fixture_unchanged,
        "forbidden_runtime_imports": import_hits,
        "fixture_dir_hygiene_issues": hygiene_issues,
        "clean_diagnostic_count": len(clean_diags),
        "clean_diagnostics": clean_diags,
        "v1_to_v2_creative_diff": v1_v2_diffs,
        "mutations_skipped_due_to_invalid_original": False,
        "mutation_total": len(mutation_results),
        "mutation_missed": missed,
        "mutation_leaked": leaked,
        "mutations": mutation_results,
        "signoff_attestation": _safe_signoff_attestation(clean_doc),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify M3A-copy-ph offline fixture and seeded mutations.")
    parser.add_argument("--fixture", type=Path, default=FIXTURE_PATH, help="Path to ph.json fixture.")
    parser.add_argument("--json-out", type=Path, default=None, help="Optional path to write JSON report.")
    args = parser.parse_args(argv)

    report = run_verification(fixture_path=args.fixture.resolve(), repo_root=REPO_ROOT)
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    print(
        f"M3A-copy-ph verification: {'PASS' if report['passed'] else 'FAIL'} | "
        f"clean_errors={report['clean_diagnostic_count']} | "
        f"mutations={report['mutation_total']} | "
        f"missed={report['mutation_missed']} | "
        f"leaked={report['mutation_leaked']} | "
        f"v1_to_v2_diffs={len(report['v1_to_v2_creative_diff'])} | "
        f"fixture_unchanged={report['fixture_unchanged_after_mutations']}"
    )
    if report["clean_diagnostics"]:
        for item in report["clean_diagnostics"]:
            print(f"  CLEAN_ERROR [{item['code']}] {item['path']}: {item['detail']}")
    for m in report["mutations"]:
        status = "OK" if m["exact_isolated_match"] else "FAIL"
        print(
            f"  [{status}] {m['mutation']}: expected={m['expected_code']} actual={m['actual_codes']}"
        )
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
