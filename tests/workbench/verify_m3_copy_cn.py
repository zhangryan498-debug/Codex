"""M3A-copy-cn offline verifier for domestic CN/Douyin seller facts, 2.2 detail & visual
specifications, two canonical video-planning packages, viral-factor citation, independent
observations, PH-leakage rejection, and isolated seeded mutations.

Plan basis:
    work/2026-12-13/m3-plan/final-plan-r1.md
    (§4 L85-93, §5 L103-113, §6.1 L156-158, §6.2 L164, §6.5 L238-240, §7 L244-268, §8 L270-316)

Owner: Art Director (direct owner only; zero assistants; zero media/font/gflow/ffmpeg/ASR/egress).

NON-SIGN-OFF NOTICE:
This verifier checks offline synthetic CN/Douyin seller-fact alignment, 2.2 sourced detail and
visual specifications for M3A-cn-listing, two canonical JSON video planning packages (V1/V2),
single-edit hook attribution, independent observation bounds, zero PH leakage, and isolated
seeded fault detection only. It grants ZERO commercial sign-off and ZERO native-language
(HS-08) sign-off. HS-01 through HS-08 remain open, and full_cn_five_action_ui_accepted,
listing_publish_allowed, and generation_verified remain false.

Usage (from repo root):
    python -B -X utf8 tests/workbench/verify_m3_copy_cn.py
    python -B -X utf8 tests/workbench/verify_m3_copy_cn.py --json-out <file>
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
FIXTURE_PATH = WORKBENCH_TESTS_DIR / "fixtures" / "m3" / "cn.json"

PLAN_SHA256 = "940AE43E2DF91ED8697152A8991728B0CF4F26BD8D4EAAA561A8E4C95ED0FBD4"
ALLOWED_FACTOR_CATEGORIES = frozenset(
    {"hook", "selling_point", "demonstration", "trust", "cta", "emotion"}
)
ALLOWED_M3_FIXTURE_NAMES = frozenset(
    {
        "ph.json",
        "cn.json",
        "view.json",
        "proof-ph.json",
        "proof-cn.json",
        "wording-ph.json",
        "wording-cn.json",
    }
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
    "delivery",
    "medical",
    "packaged_dimensions_cm",
    "invoice_and_tax",
    "ad_eligibility",
)
EXPECTED_UNKNOWN_DISPLAY_TEXT: dict[str, str] = {
    "support": "未知——售后客服条款未确认",
    "returns": "未知——退换货条款未确认",
    "after_sales": "未知——售后服务范围未确认",
    "warranty": "未知——质保条款未确认",
    "certification": "未知——质检与认证资质未确认",
    "delivery": "未知——发货与物流时效未确认",
    "medical": "未知——非医疗桌面收纳用品，禁止任何医疗或功效宣称",
    "packaged_dimensions_cm": "未知——外包装箱尺寸未提供",
    "invoice_and_tax": "未知——开票与税率条款未确认",
    "ad_eligibility": "未知——千川投放准入资格未确认",
}
EXPECTED_UNKNOWN_RELEASE_GATES: dict[str, str] = {
    "support": "HS-05",
    "returns": "HS-05",
    "after_sales": "HS-05",
    "warranty": "HS-05",
    "certification": "HS-08",
    "delivery": "HS-05",
    "medical": "HS-08",
    "packaged_dimensions_cm": "HS-01",
    "invoice_and_tax": "HS-05",
    "ad_eligibility": "HS-07",
}
HOOK_BOUND_SHOT_ALLOWED_KEYS = frozenset(
    {"shot_id", "order", "role", "from_ms", "to_ms", "binds_selected_hook"}
)
NON_EXECUTION_FALSE_FLAGS = (
    "execution_authorized",
    "full_cn_five_action_ui_accepted",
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
EXPECTED_SIMULATION_BADGE = "离线仿真 · 规划样本 · 未发布 · 未授权执行"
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
EXPECTED_ZH_CN_COPY_FIELD_PATHS = [
    "seller_facts",
    "detail_and_visual_specs",
    "unknown_boundaries",
    "packages.V1.hook_candidates",
    "packages.V1.storyboard",
    "packages.V1.script",
    "packages.V1.derived_display",
    "packages.V2.hook_candidates",
    "packages.V2.storyboard",
    "packages.V2.script",
    "packages.V2.derived_display",
    "packages.V2.revision_lineage.rationale",
    "viral_factors",
    "observation_sets",
]
EXPECTED_UI_CHROME: dict[str, Any] = {
    "panel_title": "M3A · 国内抖音离线视频与商详规划对照",
    "section_labels": [
        "基础资料",
        "2.2商详与视觉规格",
        "脚本与分镜规划",
        "爆点引用与单点改动",
        "独立观察曲线",
    ],
    "simulation_disclaimer": "offline · simulated_only · 未发布 · 未核实生成、平台政策或商业签收。",
    "non_execution_note": "仅规划脚本与2.2商详规格，无成片渲染、无字幕导出、无外部投放或发布。",
    "release_gate_note": "HS-01..HS-08 均未放行 · full_cn_five_action_ui_accepted=false · 商业与母语签收均为 false",
}
ALLOWED_CHROME_EXACT = frozenset(
    {
        "M3A · 国内抖音离线视频与商详规划对照",
        "基础资料",
        "2.2商详与视觉规格",
        "脚本与分镜规划",
        "爆点引用与单点改动",
        "独立观察曲线",
        "offline · simulated_only · 未发布 · 未核实生成、平台政策或商业签收。",
        "仅规划脚本与2.2商详规格，无成片渲染、无字幕导出、无外部投放或发布。",
        "HS-01..HS-08 均未放行 · full_cn_five_action_ui_accepted=false · 商业与母语签收均为 false",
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
EXPECTED_ALLOWED_UNITS = [
    "cm",
    "件",
    "层",
    "g",
    "zh-CN_label",
    "zh-CN_text",
    "CNY_fen",
    "ms",
    "viewers",
    "px",
]
EXPECTED_SELLER_SOURCES: dict[str, dict[str, Any]] = {
    "SYN-CN-SELLER-CAT-001": {
        "source_kind": "synthetic_offline_fixture",
        "origin": "cn_seller_catalog",
        "owner_identity": "seller_identity",
        "fields_covered": [
            "product_name",
            "pack_count",
            "drawer_count",
            "brand_status",
            "category_id",
        ],
        "expected_keys": frozenset(
            {"source_kind", "origin", "owner_identity", "observed_at", "valid_until", "fields_covered"}
        ),
    },
    "SYN-CN-SELLER-SPEC-001": {
        "source_kind": "synthetic_offline_fixture",
        "origin": "cn_seller_spec_sheet",
        "owner_identity": "seller_identity",
        "fields_covered": [
            "dimensions_cm",
            "package_weight_g",
            "material_type",
        ],
        "expected_keys": frozenset(
            {"source_kind", "origin", "owner_identity", "observed_at", "valid_until", "fields_covered"}
        ),
    },
    "SYN-CN-SELLER-DETAIL-001": {
        "source_kind": "synthetic_offline_fixture",
        "origin": "cn_seller_detail_plan",
        "owner_identity": "seller_identity",
        "fields_covered": [
            "detail_layout_spec",
            "visual_slot_spec",
        ],
        "expected_keys": frozenset(
            {"source_kind", "origin", "owner_identity", "observed_at", "valid_until", "fields_covered"}
        ),
    },
    "SYN-CN-SELLER-PRICE-001": {
        "source_kind": "synthetic_offline_fixture",
        "origin": "cn_seller_price_sheet",
        "owner_identity": "seller_identity",
        "currency": "CNY",
        "unit": "CNY_fen",
        "reference_amount_minor": 2990,
        "fields_covered": [
            "reference_price_fen",
        ],
        "expected_keys": frozenset(
            {
                "source_kind",
                "origin",
                "owner_identity",
                "observed_at",
                "valid_until",
                "currency",
                "unit",
                "reference_amount_minor",
                "fields_covered",
            }
        ),
    },
}
EXPECTED_SELLER_FACTS: dict[str, tuple[str, Any, str, str]] = {
    "SF-CN-01": ("product_name", "桌面双层抽屉收纳盒", "zh-CN_label", "SYN-CN-SELLER-CAT-001"),
    "SF-CN-02": ("pack_count", 1, "件", "SYN-CN-SELLER-CAT-001"),
    "SF-CN-03": ("drawer_count", 2, "层", "SYN-CN-SELLER-CAT-001"),
    "SF-CN-04": ("dimensions_cm", [26, 18, 12], "cm", "SYN-CN-SELLER-SPEC-001"),
    "SF-CN-05": ("package_weight_g", 420, "g", "SYN-CN-SELLER-SPEC-001"),
    "SF-CN-06": ("material_type", "聚丙烯塑料", "zh-CN_label", "SYN-CN-SELLER-SPEC-001"),
    "SF-CN-07": ("brand_status", "无品牌", "zh-CN_label", "SYN-CN-SELLER-CAT-001"),
}
EXPECTED_SF_CN_04_AXES = {"width": 26, "depth": 18, "height": 12}

# Quarantined CN competitor/near-match literals (must never enter CN seller copy or specs).
QUARANTINED_CN_COMPETITOR_LITERALS: tuple[str, ...] = (
    "CN-COMP-SHOP-OBS-01",
    "CN-COMP-PROD-8101",
    "CN-COMP-SKU-8101-A",
    "CN-COMP-NEAR-SHOP-02",
    "CN-COMP-NEAR-SKU-8102-B",
)
QUARANTINED_CN_COMPETITOR_DIMS = [32, 22, 14]
QUARANTINED_CN_COMPETITOR_WEIGHT_G = 650
QUARANTINED_CN_COMPETITOR_DRAWERS = 4

def _aw(pattern: str) -> str:
    """Wrap an ASCII token pattern so it matches even when adjacent to CJK characters."""
    return rf"(?<![A-Za-z0-9_])(?:{pattern})(?![A-Za-z0-9_])"


# PH leakage detectors mapped to exact diagnostic categories (site / locale / identity / unit).
PH_LEAK_SITE_RE = re.compile(
    r"(?:"
    + _aw(
        r"TK/PH|tiktok(?:\s+shop)?|Asia/Manila|Manila|Philippines|"
        r"COD|cash[\s-]+on[\s-]+delivery|"
        r"product_gmv_max|tiktok_purchase_ads|live_gmv_max_(?:target_roi|max_delivery)|"
        r"cod_terminal_loss|confirmed_collected|pending_order_value|"
        r"M3A-copy-ph|ph\.json|ph-manifest|ph-claims|m1a_seller_facts_copy_matrix"
    )
    + r"|(?<![A-Za-z0-9_-])PH(?![A-Za-z0-9_-])|货到付款|现金到付|菲律宾"
    + r")",
    re.IGNORECASE,
)
PH_LEAK_LOCALE_RE = re.compile(
    r"(?:"
    r"(?<![A-Za-z0-9])(?:en[-_]PH|fil[-_]PH|id[-_]ID|th[-_]TH|vi[-_]VN|ms[-_]MY|en[-_]US)(?![A-Za-z0-9])|"
    + _aw(
        r"Tagalog|Filipino|Bahasa\s+Indonesia|"
        r"Indonesia|Thailand|Vietnam|Malaysia|Singapore|"
        r"IDR|THB|VND|MYR|SGD|USD"
    )
    + r"|[₱฿₫]"
    + r")",
    re.IGNORECASE,
)
PH_LEAK_UNIT_RE = re.compile(
    r"(?:"
    + _aw(r"PHP(?:_centavos)?|centavos?|pesos?|compartments?|pieces?")
    + r"|₱"
    + r")",
    re.IGNORECASE,
)
PH_LEAK_IDENTITY_RE = re.compile(
    _aw(
        r"desk\s+organizer\s+pouch|LOOP-PH-DESK-POUCH-001|PH-DESK-POUCH|"
        r"PH-SELLER-SHOP-SYN-01|PH-COMP-SHOP-OBS-01|PH-COMP-PROD-9001|PH-COMP-SKU-9001-A|"
        r"PH-SYN-PRODUCT|PH-SYN-SKU|WS-PH-SYN-001|MAP-PH-DESK-POUCH-R1|"
        r"SYN-(?:SELLER|M2)-[A-Z0-9-]*PH[A-Z0-9-]*|PKG-PH-[A-Z0-9-]+|OBS-PH-[A-Z0-9-]+|"
        r"FAC-PH-[A-Z0-9-]+|CHG-PH-[A-Z0-9-]+|H-PH-\d+"
    ),
    re.IGNORECASE,
)

EXTERNAL_URL_RE = re.compile(
    r"(?:https?://|ftp://|wss?://|file://|data:[a-z0-9.+-]+/|//[^\s/]+\.[^\s/]+)",
    re.IGNORECASE,
)
MEDICAL_CLAIM_RE = re.compile(
    r"(?:"
    r"医疗级|医用级|临床验证|临床证明|治疗|疗效|抑菌|抗菌|防菌|杀菌|消毒|"
    r"缓解(?:颈椎|腰椎|手腕|肩颈)?(?:酸痛|疼痛)|预防(?:疾病|近视|感染|劳损)|医生推荐|保健功效|"
    + _aw(r"clinically\s+proven|medical[\s-]*grade|therapeutic|antibacterial|antimicrobial")
    + r")",
    re.IGNORECASE,
)
WARRANTY_CLAIM_RE = re.compile(
    r"(?:"
    r"(?:1|一|2|两|二|3|三|5|五)年质保|终身质保|质保(?:承诺|服务|换新)|包赔|假一赔|"
    r"(?:7|七|15|十五|30|三十)天(?:无理由)?(?:免费)?退换?(?:货)?|免费退换|包退包换|无理由退货|售后无忧|"
    + _aw(r"warrant(?:y|ies)|guarantee(?:d|s)?|free\s+returns?")
    + r")",
    re.IGNORECASE,
)
CERTIFICATION_CLAIM_RE = re.compile(
    r"(?:"
    r"3C认证|CCC认证|ISO\s*\d*\s*认证|SGS(?:检测|认证)|CMA认证|CNAS认证|"
    r"质检合格认证|权威认证|专利认证|国家认证|环保认证|食品级认证|"
    + _aw(r"fda(?:\s*approved)?|dti\s*registered|ce\s*certif\w*|certif(?:ied|ication)")
    + r")",
    re.IGNORECASE,
)
COMPETITOR_RANKING_REVIEW_RE = re.compile(
    r"(?:"
    r"全网第一|销量第一|排名第一|榜一|热销榜首|全网爆款|爆款第一|吊打竞品|秒杀同行|完胜竞品|"
    r"好评率\s*\d+(?:\.\d+)?%|\d[\d,]*\+?\s*(?:万\+?)?(?:人已买|已售|好评|条评价)|"
    r"[1-5](?:\.\d+)?\s*分好评|[1-5](?:\.\d+)?\s*星好评|"
    r"(?:^|\s)#\s*1\s+(?:best[\s-]*seller|selling|ranked|top)(?![A-Za-z0-9_])|"
    + _aw(r"no\.?\s*1|top[\s-]*rated")
    + r")",
    re.IGNORECASE,
)
PUBLICATION_CLAUSE_SPLIT_RE = re.compile(r"[。！？；;!?，,、\n]+")
PUBLICATION_FIXED_TEXT_RE = re.compile(
    r"(?:"
    r"可播放成片|成品MP4|已渲染成片|已导出SRT|"
    r"实测ROI提升|实测投放转化|真实投放收益|已开通千川投放|立即下单抢购|点击小黄车下单|"
    + _aw(r"playable\s+mp4|srt\s+exported|causal\s+(?:roi|lift)\s+proven")
    + r")",
    re.IGNORECASE,
)
_ZH_PUB_VERB_RE_PART = r"(?:发布|上架|上线|开售|投放)"
_ZH_PUB_PLATFORM_RE_PART = (
    r"(?:(?:在|于|至|到|上)[ \t]*)?"
    r"(?:抖音(?:小店|商城|橱窗|号|平台|端|App|APP)?|抖店|小红书|淘宝|天猫|京东|拼多多|快手|"
    r"微信小店|视频号|直播间|货架|电商平台|多平台|全网|线上|平台|商城|小店|店铺|商店|橱窗|首页|站内|境内|国内)"
    r"(?:[ \t]*(?:上|中|内|里))?"
)
_ZH_PUB_CLOCK_TIME_RE_PART = (
    r"(?:[01]?\d|2[0-3])(?:[:：][0-5]\d|[ \t]*[点时](?:半|[0-5]?\d分?)?)"
)
_ZH_PUB_DATED_TIME_RE_PART = (
    r"(?:(?:在|于)[ \t]*)?"
    r"(?:"
    r"(?:20\d{2}[ \t]*年[ \t]*)?(?:1[0-2]|0?[1-9])[ \t]*月[ \t]*(?:3[01]|[12]\d|0?[1-9])[ \t]*(?:日|号)"
    r"|20\d{2}[-/.](?:1[0-2]|0?[1-9])[-/.](?:3[01]|[12]\d|0?[1-9])"
    r"|(?:(?:上|本|这)?(?:周|星期|礼拜)[一二三四五六日天]|今日|今天|当日|当天|昨日|昨天|前日|前天|今早|今晚|昨晚|本周|上周|本月|上月|月初|月中|月底|近期|日前|稍早|此前|刚才|刚刚)"
    r"|(?:凌晨|早上|早间|上午|中午|午间|下午|傍晚|晚上|晚间)"
    r")"
    r"(?:[ \t]*(?:凌晨|早上|早间|上午|中午|午间|下午|傍晚|晚上|晚间))?"
    r"(?:[ \t]*" + _ZH_PUB_CLOCK_TIME_RE_PART + r")?"
)
_ZH_PUB_NON_COMPLETE_ADV_RE_PART = r"(?:成功|顺利|正式|公开|对外|全面|如期|按期|按时|准时)"
_ZH_PUB_ADV_RE_PART = r"(?:" + _ZH_PUB_NON_COMPLETE_ADV_RE_PART + r"|完成(?:[ \t]*了)?)"
_ZH_PUB_REPEAT_ORDINAL_RE_PART = r"(?:再次|再度|重新|首次|首度)"
_ZH_PUB_MANNER_BRIDGE_RE_PART = (
    r"(?:按计划|按原计划|按原定计划|按既定计划|按排期|按流程|提前|"
    + _ZH_PUB_REPEAT_ORDINAL_RE_PART
    + r"|面向(?:全网|公众|用户|消费者)|向(?:全网|公众|用户|消费者)|同步|统一|批量|直接|全渠道|多渠道)"
)
_ZH_PUB_MID_RE_PART = (
    r"(?:[ \t]*(?:"
    + _ZH_PUB_ADV_RE_PART
    + r"|"
    + _ZH_PUB_MANNER_BRIDGE_RE_PART
    + r"|"
    + _ZH_PUB_PLATFORM_RE_PART
    + r"|"
    + _ZH_PUB_DATED_TIME_RE_PART
    + r")){0,4}"
)
ZH_PUB_AFFIRM_RE = re.compile(
    r"(?:"
    r"已(?:经)?" + _ZH_PUB_MID_RE_PART + r"[ \t]*" + _ZH_PUB_VERB_RE_PART
    + r"|(?:成功|顺利|正式|完成(?:[ \t]*了)?)" + _ZH_PUB_MID_RE_PART + r"[ \t]*" + _ZH_PUB_VERB_RE_PART
    + r"|(?:" + _ZH_PUB_PLATFORM_RE_PART + r"[ \t]*)?" + _ZH_PUB_VERB_RE_PART
    + r"(?:[ \t]*" + _ZH_PUB_PLATFORM_RE_PART + r")?[ \t]*(?:成功|完成|生效)(?:[ \t]*了)?"
    + r")"
)
_ZH_PUB_EVENT_NEGATOR_RE_PART = (
    r"(?:尚未能|尚未|还未|仍未|并未|暂未|绝未|从未|从来未|未曾|未能|未|"
    r"并没有|从没(?:有)?|从来没(?:有)?|没有|还没(?:有)?|没能|没|"
    r"不能|不可|不得|无法|难以|无权|不予|不会|不要|不再|不|"
    r"禁止|严禁|拒绝|无|暂缓|停止|取消)"
)
_ZH_PUB_EVENT_NEG_BRIDGE_RE_PART = (
    r"(?:[ \t]*(?:能|能够|可|可以|得|得以|曾|曾经|还|仍|仍然|暂|暂时|"
    + _ZH_PUB_MANNER_BRIDGE_RE_PART
    + r"|再|真正|实际|完全|彻底|"
    + _ZH_PUB_ADV_RE_PART
    + r"|"
    + _ZH_PUB_PLATFORM_RE_PART
    + r"|"
    + _ZH_PUB_DATED_TIME_RE_PART
    + r")){0,4}"
)
_ZH_PUB_COPULAR_NEGATOR_RE_PART = r"(?:并非|绝非|非|不构成|不是|不算)"
_ZH_PUB_COPULAR_NEG_BRIDGE_RE_PART = (
    r"(?:[ \t]*(?:能|能够|可|可以|得|得以|曾|曾经|还|仍|仍然|暂|暂时|再|真正|实际|完全|彻底|直接|"
    + _ZH_PUB_ADV_RE_PART
    + r"|"
    + _ZH_PUB_PLATFORM_RE_PART
    + r"|"
    + _ZH_PUB_DATED_TIME_RE_PART
    + r")){0,4}"
)
ZH_PUB_NEGATION_BEFORE_RE = re.compile(
    r"(?:"
    + _ZH_PUB_EVENT_NEGATOR_RE_PART
    + _ZH_PUB_EVENT_NEG_BRIDGE_RE_PART
    + r"|"
    + _ZH_PUB_COPULAR_NEGATOR_RE_PART
    + _ZH_PUB_COPULAR_NEG_BRIDGE_RE_PART
    + r")[ \t]*$"
)
_ZH_PUB_PREVIEW_SURFACE_NOUN_RE_PART = (
    r"(?:核对页面|核对页|核对稿|核对|页面|页|文案|稿件|稿|卡片|样本|说明)"
)
_ZH_PUB_PREVIEW_DISCLAIMER_SUBJECT_RE_PART = (
    r"(?:"
    r"(?:内部|离线|仿真|模拟|规划){0,2}(?:预览|草稿|草案|演示|样稿|试看)"
    r"(?:页面|页|文案|稿件|稿|卡片|样本|说明|版本|版|内容)?"
    r"|"
    r"(?:内部|离线|仿真|模拟){1,2}(?:规划"
    + _ZH_PUB_PREVIEW_SURFACE_NOUN_RE_PART
    + r"?|"
    + _ZH_PUB_PREVIEW_SURFACE_NOUN_RE_PART
    + r")"
    r"|"
    r"规划"
    + _ZH_PUB_PREVIEW_SURFACE_NOUN_RE_PART
    + r")"
)
_ZH_PUB_PREVIEW_DISCLAIMER_BEFORE_RE = re.compile(
    _ZH_PUB_PREVIEW_DISCLAIMER_SUBJECT_RE_PART
    + r"[ \t]*(?:绝|并|均|都|亦|也)?[ \t]*不构成"
    + _ZH_PUB_EVENT_NEG_BRIDGE_RE_PART
    + r"[ \t]*$"
)
ZH_PUB_NEGATION_AFTER_RE = re.compile(
    r"^[ \t]*(?:未成功|未完成|未生效|没有成功|没成功|不成功|未能成功|失败|未果|受阻|被拒)"
)
_ZH_PUB_DIRECT_AFFIRM_PREFIX_MARKER_RE = re.compile(r"(?:已|成功|顺利)")
_ZH_PUB_BEFORE_DIRECT_AFFIRM_LEAD_RE = re.compile(
    r"(?:"
    r"(?<!而)(?:现已|早已|均已|都已|已经|已)(?:[ \t]*(?:"
    + _ZH_PUB_DATED_TIME_RE_PART
    + r"|"
    + _ZH_PUB_PLATFORM_RE_PART
    + r"|"
    + _ZH_PUB_MANNER_BRIDGE_RE_PART
    + r"|"
    + _ZH_PUB_NON_COMPLETE_ADV_RE_PART
    + r")){0,4}"
    r"|(?:(?:在|于)[ \t]*)?(?:昨日|昨天|前日|前天|昨晚|刚才|刚刚)"
    r"(?:[ \t]*(?:凌晨|早上|早间|上午|中午|午间|下午|傍晚|晚上|晚间))?"
    r"(?:[ \t]*" + _ZH_PUB_CLOCK_TIME_RE_PART + r")?"
    r"(?:[ \t]*(?:"
    + _ZH_PUB_PLATFORM_RE_PART
    + r"|"
    + _ZH_PUB_MANNER_BRIDGE_RE_PART
    + r"|"
    + _ZH_PUB_NON_COMPLETE_ADV_RE_PART
    + r")){0,4}"
    r")[ \t]*$"
)
_ZH_PUB_TEMPORAL_COMPLETED_PREFIX_RE = re.compile(
    r"完成(?:[ \t]*了)?" + _ZH_PUB_MID_RE_PART + r"[ \t]*" + _ZH_PUB_VERB_RE_PART + r"$"
)
_ZH_PUB_TEMPORAL_BARE_COMPLETED_PREFIX_RE = re.compile(
    r"^完成" + _ZH_PUB_MID_RE_PART + r"[ \t]*" + _ZH_PUB_VERB_RE_PART + r"$"
)
_ZH_PUB_TEMPORAL_FORMAL_PREFIX_RE = re.compile(
    r"^正式" + _ZH_PUB_MID_RE_PART + r"[ \t]*" + _ZH_PUB_VERB_RE_PART + r"$"
)
_ZH_PUB_TEMPORAL_POST_STATE_RE = re.compile(
    r"^(?:" + _ZH_PUB_PLATFORM_RE_PART + r"[ \t]*)?" + _ZH_PUB_VERB_RE_PART
    + r"(?:[ \t]*" + _ZH_PUB_PLATFORM_RE_PART + r")?[ \t]*(?:成功|完成|生效)$"
)
_ZH_PUB_TEMPORAL_ANCHOR_RE_PART = r"^[ \t]*(?:(?:成功|完成|生效)[ \t]*)?(?:(?:之|以)前|前)[ \t]*"
_ZH_PUB_TEMPORAL_ANCHOR_RE = re.compile(_ZH_PUB_TEMPORAL_ANCHOR_RE_PART)
_ZH_PUB_COMPLETED_DE_ANCHOR_RE = re.compile(r"^[ \t]*的[ \t]*")
_ZH_PUB_TEMPORAL_TIME_OFFSET_RE_PART = (
    r"(?:约|近|大约|大概|提前)?[0-9一二两三四五六七八九十百千半几数]+[ \t]*"
    r"(?:秒|分(?:钟)?|小时|时|天|日|周|星期|礼拜|个?月|季度|年)(?:内|左右|之内|以内)?"
)
_ZH_PUB_TEMPORAL_TIME_OFFSET_PREFIX_RE = re.compile(
    r"^" + _ZH_PUB_TEMPORAL_TIME_OFFSET_RE_PART + r"[ \t]*"
)
_ZH_PUB_TRAILING_WRAPPER_RE = re.compile(
    r"(?:[ \t]*(?:（[^（）]*）|\([^()]*\)|[）)\]】\"”'’]))+[ \t]*$"
)
_ZH_PUB_PREPUB_TASK_QUALIFIER_RE_PART = (
    r"(?:"
    + _ZH_PUB_TEMPORAL_TIME_OFFSET_RE_PART
    + r"|最(?:后|终|新|近)(?:[ \t]*一[ \t]*(?:次|轮|遍|项|步|版|稿|条|份|个))?"
    r"|第[0-9一二两三四五六七八九十百千]+[ \t]*(?:次|轮|遍|步|阶段|项|批|版|稿)"
    r"|[0-9一二两三四五六七八九十百千几多首末单双每各]+[ \t]*(?:次|轮|遍|项|步|条|份|套|阶段)"
    r"|全部|所有|全量|全面|整体|完整|基础|初步|二次|再次|专项|内部|外部|离线|仿真|模拟|静态|合规|常规|日常|必要|关键|核心|主要|相关|对应|相应|既定|既有|剩余|其余|待办|前置|预置|双人|交叉|多轮|前期"
    r"|人工|母语|本地化|本地|运营|法务|专人|专员|团队|主管|负责人|美工|设计|视觉|编导|投手|选品|货盘|品控|品审|风控|内审|复审|商家|店铺|本店|审校"
    r"|平台|抖音|商品|产品|单品|货品|样品|实拍|详情页|详情|商详页|商详|商品卡|脚本|分镜|口播|视频|短片|成片|页面|展示页|落地页|主图|卖点|规格|尺寸|重量|克重|材质|包装|价格|报价|资质|认证|售后|质保|退换|时效|履约|库存|文案|话术|标题|标签|字幕|素材|图文|图片|封面|信息|资料|内容|数据|口径|参数|边界|风险|合规性|质量|效果|排期|状态|文字|文本|语言|中文|对|关于"
    r")"
)
_ZH_PUB_PREPUB_TASK_HEAD_RE_PART = (
    r"(?:"
    r"核对|审核|审校|复核|复审|初审|终审|检查|校验|自查|自检|排查|核验|核查|查验|确认|评审|评议|评估|验收|测试|验证|校对|勘误|质检|品控|抽检|抽查|比对|对照|审查|审批|报审|送审|签审|把关"
    r"|准备|筹备|预备|预演|演练|预热|预览|规划|策划|排期|梳理|整理|汇总|盘点|对齐|交底|交接|修订|修改|润色|打磨|优化|完善|定稿|锁定|配置|调试|联调|起草|拟定|编写|撰写"
    r"|清单|任务|事项|工作|流程|步骤|环节|节点|阶段|期|夕|条件|边界|标准|规范|规则|要求|方案|计划|预案|草稿|底稿|样稿|指南|手册|记录|台账|状态|待办"
    r")(?:工作|任务|事项|清单|流程|步骤|环节|记录|台账|报告|结果|表|项|阶段|计划|方案|安排|说明)?"
)
_ZH_PUB_PREPUB_TASK_CHAIN_RE_PART = (
    r"(?:(?:" + _ZH_PUB_PREPUB_TASK_QUALIFIER_RE_PART + r"|(?:的|之|所|与|及|和|、))[ \t]*){0,10}"
    + _ZH_PUB_PREPUB_TASK_HEAD_RE_PART
    + r"(?:[ \t]*(?:与|及|和|、|以及)[ \t]*(?:(?:" + _ZH_PUB_PREPUB_TASK_QUALIFIER_RE_PART + r")[ \t]*){0,4}"
    + _ZH_PUB_PREPUB_TASK_HEAD_RE_PART
    + r")?"
)
_ZH_PUB_PREPUB_TASK_CHAIN_PREFIX_RE = re.compile(r"^" + _ZH_PUB_PREPUB_TASK_CHAIN_RE_PART)
_ZH_PUB_PREPUB_TASK_CHAIN_FULL_RE = re.compile(r"^" + _ZH_PUB_PREPUB_TASK_CHAIN_RE_PART + r"$")
_ZH_PUB_COMPLETED_DE_BEFORE_CONNECTIVE_RE_PART = (
    r"(?:但|但是|不过|虽然|虽|尽管|且|并且|并|而|同时|另外|另|此外|"
    r"目前|当前|现|现在|至今|截至目前|截至今日|截至当前|暂|暂时)"
)
_ZH_PUB_COMPLETED_DE_BEFORE_POSSESSOR_RE_PART = (
    r"(?:本店铺|本店|店铺|本商家|商家|我们|我方|己方|本方)"
)
_ZH_PUB_COMPLETED_DE_BEFORE_TEAM_SUBJECT_RE_PART = (
    r"(?:运营团队|运营人员|运营专员|运营|"
    r"法务团队|法务人员|法务|合规团队|合规人员|合规|设计团队|设计师|美工|"
    r"编导|品控团队|品控人员|品控|质检团队|质检人员|风控团队|风控人员|风控|"
    r"选品团队|选品专员|投放团队|投放专员|项目团队|项目组|内部团队|内部人员|"
    r"相关人员|审校团队|审校人员|母语审校|团队|专人|人工|负责人|主管|专员)"
)
_ZH_PUB_COMPLETED_DE_BEFORE_OTHER_SUBJECT_RE_PART = (
    r"(?:本产品|本商品|本品|本款|该产品|该商品|该品|该款|"
    r"本批次|本轮|本次|本阶段)"
)
_ZH_PUB_COMPLETED_DE_BEFORE_SUBJECT_RE_PART = (
    r"(?:"
    + _ZH_PUB_COMPLETED_DE_BEFORE_POSSESSOR_RE_PART
    + r"(?:[ \t]*(?:的[ \t]*)?"
    + _ZH_PUB_COMPLETED_DE_BEFORE_TEAM_SUBJECT_RE_PART
    + r")?"
    + r"|"
    + _ZH_PUB_COMPLETED_DE_BEFORE_TEAM_SUBJECT_RE_PART
    + r"|"
    + _ZH_PUB_COMPLETED_DE_BEFORE_OTHER_SUBJECT_RE_PART
    + r")"
)
_ZH_PUB_COMPLETED_DE_BEFORE_ADV_RE_PART = (
    r"(?:目前|当前|现|现在|暂|暂时|先|先行|已|已经|现已|均已|都已|均|都|皆|"
    r"仅|只|仅仅|只是|暂仅|暂只|仍仅|如期|按期|按时|准时|顺利|成功|"
    r"按计划|按原计划|按原定计划|按既定计划|按排期|按流程|提前|"
    + _ZH_PUB_REPEAT_ORDINAL_RE_PART
    + r"|同步|统一|直接|逐项|逐条|全面|初步|基本|内部|离线|"
    + _ZH_PUB_DATED_TIME_RE_PART
    + r"|"
    + _ZH_PUB_PLATFORM_RE_PART
    + r")"
)
_ZH_PUB_COMPLETED_DE_BEFORE_ALLOWED_RE = re.compile(
    r"^[ \t]*[（(\[【\"“'‘]*"
    r"(?:[ \t]*(?:"
    + _ZH_PUB_COMPLETED_DE_BEFORE_CONNECTIVE_RE_PART
    + r"|"
    + _ZH_PUB_DATED_TIME_RE_PART
    + r")){0,2}"
    r"(?:[ \t]*"
    + _ZH_PUB_COMPLETED_DE_BEFORE_SUBJECT_RE_PART
    + r")?"
    r"(?:[ \t]*"
    + _ZH_PUB_COMPLETED_DE_BEFORE_ADV_RE_PART
    + r"){0,3}"
    r"[ \t]*$"
)
_ZH_PUB_COMPLETED_DE_TASK_QUALIFIER_RE_PART = (
    r"(?:"
    r"最(?:后|终|新|近)(?:[ \t]*一[ \t]*(?:次|轮|遍|项|步|版|稿|条|份|个))?"
    r"|第[0-9一二两三四五六七八九十百千]{1,6}[ \t]*(?:次|轮|遍|步|阶段|项|版|稿)"
    r"|[0-9一二两三四五六七八九十百千几多首末单双每各]{1,6}[ \t]*(?:次|轮|遍|项|步|条|份|套|阶段)"
    r"|全部|所有|全量|全面|整体|完整|基础|初步|二次|再次|专项|内部|离线|仿真|模拟|静态|合规性|合规|常规|日常|必要|关键|核心|主要|相关|对应|相应|既定|既有|剩余|其余|前置|预置|双人|交叉|多轮|前期"
    r"|人工|母语|本地化|本地|运营|法务|专人|专员|团队|主管|负责人|美工|设计|视觉|编导|投手|选品|货盘|品控|品审|风控|内审|复审|商家|店铺|本店|审校"
    r"|平台|抖音|商品卡|商品|产品|单品|货品|样品|实拍|详情页|详情|商详页|商详|脚本|分镜|口播|视频|短片|成片|页面|展示页|落地页|主图|卖点|规格|尺寸|重量|克重|材质|包装|价格|报价|资质|认证|售后|质保|退换|时效|履约|库存|文案|话术|标题|标签|字幕|素材|图文|图片|封面|信息|资料|内容|口径|参数|边界|风险|排期|文字|文本|语言|中文"
    r")"
)
_ZH_PUB_COMPLETED_DE_TASK_HEAD_RE_PART = (
    r"(?:"
    r"(?:预览|演示|试看|草稿|草案|底稿|样稿)"
    r"(?:页面|页|文案|稿件|稿|卡片|样本|说明|版本|版|内容|工作|任务|事项|流程|步骤|环节|项|阶段|计划|方案|安排)?"
    r"|"
    r"(?:"
    r"核对|审核|审校|复核|复审|初审|终审|检查|校验|自查|自检|排查|核验|核查|查验|评审|评议|校对|勘误|质检|品控|抽检|抽查|比对|对照|审查|审批|报审|送审|签审|把关"
    r"|准备|筹备|预备|预演|演练|预热|规划|策划|排期|梳理|整理|对齐|交底|交接|修订|修改|润色|打磨|优化|完善|定稿|配置|调试|联调|起草|拟定|编写|撰写"
    r"|方案|计划|预案|待办"
    r")(?:工作|任务|事项|清单|流程|步骤|环节|项|阶段|计划|方案|安排|说明)?"
    r")"
)
_ZH_PUB_COMPLETED_DE_TASK_CHAIN_RE_PART = (
    r"(?P<c1_qual>"
    + _ZH_PUB_COMPLETED_DE_TASK_QUALIFIER_RE_PART
    + r"(?:[ \t]*(?:(?:与|及|和)[ \t]*)?"
    + _ZH_PUB_COMPLETED_DE_TASK_QUALIFIER_RE_PART
    + r"){0,5}[ \t]*)?"
    + r"(?P<c1_head>"
    + _ZH_PUB_COMPLETED_DE_TASK_HEAD_RE_PART
    + r")"
    + r"(?:[ \t]*(?:与|及|和|以及)[ \t]*(?P<c2_qual>"
    + _ZH_PUB_COMPLETED_DE_TASK_QUALIFIER_RE_PART
    + r"(?:[ \t]*(?:(?:与|及|和)[ \t]*)?"
    + _ZH_PUB_COMPLETED_DE_TASK_QUALIFIER_RE_PART
    + r"){0,3}[ \t]*)?"
    + r"(?P<c2_head>"
    + _ZH_PUB_COMPLETED_DE_TASK_HEAD_RE_PART
    + r"))?"
)
_ZH_PUB_COMPLETED_DE_TASK_CHAIN_PREFIX_RE = re.compile(
    r"^" + _ZH_PUB_COMPLETED_DE_TASK_CHAIN_RE_PART
)
_ZH_PUB_TRAILING_VERB_RE = re.compile(r"(" + _ZH_PUB_VERB_RE_PART + r")$")
_ZH_PUB_COMPLETED_DE_ENTITY_OR_AGENT_QUALIFIER_RE_PART = (
    r"(?:"
    r"商品卡|商品|产品|单品|货品|样品|库存|实拍|"
    r"详情页|详情|商详页|商详|脚本|分镜|口播|视频|短片|成片|"
    r"页面|展示页|落地页|主图|文案|话术|标题|标签|字幕|素材|图文|图片|封面|"
    r"商家|店铺|本店|团队|主管|负责人|专人|专员|编导|投手|美工"
    r")"
)
_ZH_PUB_COMPLETED_DE_ENTITY_BARE_PLAN_RE = re.compile(
    _ZH_PUB_COMPLETED_DE_ENTITY_OR_AGENT_QUALIFIER_RE_PART + r"[ \t]*计划$"
)
_ZH_PUB_COMPLETED_DE_ENTITY_VERBAL_HEAD_RE = re.compile(
    _ZH_PUB_COMPLETED_DE_ENTITY_OR_AGENT_QUALIFIER_RE_PART
    + r"[ \t]*(?:计划|准备|预备|规划|策划|排期|核对|审核|审校|复核|检查|排查|评审|校对|质检|修订|修改|润色|打磨|优化|完善|定稿|配置|调试|起草|拟定|编写|撰写|预览|演示|试看)$"
)
_ZH_PUB_COMPLETED_DE_AGENT_QUALIFIER_RE_PART = (
    r"(?:负责人|商家|店铺|本店|团队|主管|专人|专员|编导|投手|美工|运营|法务|设计|视觉|选品|品控|品审|风控|内审|复审|审校)"
)
_ZH_PUB_COMPLETED_DE_AGENT_MODIFIER_RE_PART = (
    r"(?:"
    r"最(?:后|终|新|近)(?:[ \t]*一[ \t]*(?:次|轮|遍|项|步|版|稿|条|份|个))?"
    r"|第[0-9一二两三四五六七八九十百千]{1,6}[ \t]*(?:次|轮|遍|步|阶段|项|版|稿)"
    r"|[0-9一二两三四五六七八九十百千几多首末单双每各]{1,6}[ \t]*(?:次|轮|遍|项|步|条|份|套|阶段)"
    r"|全部|所有|全量|全面|整体|完整|基础|初步|二次|再次|专项|内部|离线|仿真|模拟|静态|合规性|合规|常规|日常|必要|关键|核心|主要|相关|对应|相应|既定|既有|剩余|其余|前置|预置|双人|交叉|多轮|前期"
    r"|人工|母语|本地化|本地"
    r")"
)
_ZH_PUB_COMPLETED_DE_AGENT_QUALIFIER_FULL_RE = re.compile(
    r"^" + _ZH_PUB_COMPLETED_DE_AGENT_QUALIFIER_RE_PART + r"$"
)
_ZH_PUB_COMPLETED_DE_AGENT_MODIFIER_FULL_RE = re.compile(
    r"^" + _ZH_PUB_COMPLETED_DE_AGENT_MODIFIER_RE_PART + r"$"
)
_ZH_PUB_COMPLETED_DE_TASK_QUALIFIER_TOKEN_RE = re.compile(
    r"[ \t]*(" + _ZH_PUB_COMPLETED_DE_TASK_QUALIFIER_RE_PART + r")"
)
_ZH_PUB_COMPLETED_DE_QUAL_CONJ_SPLIT_RE = re.compile(r"[ \t]*(?:与|及|和)[ \t]*")
_ZH_PUB_COMPLETED_DE_QUAL_HEAD_OVERLAP = frozenset({"审校", "复审", "品控", "排期"})
_ZH_PUB_COMPLETED_DE_AGENT_CORE_EDIT_VERB_RE_PART = (
    r"(?:起草|拟定|编写|撰写|修订|修改|润色|打磨|优化|完善|定稿)"
)
_ZH_PUB_COMPLETED_DE_AGENT_TRANSITIVE_VERB_RE_PART = (
    r"(?:"
    + _ZH_PUB_COMPLETED_DE_AGENT_CORE_EDIT_VERB_RE_PART
    + r"|准备|筹备|预备|预演|演练|预热|规划|策划|排期|梳理|整理|对齐|交底|交接|配置|调试|联调"
    r"|核对|审核|审校|复核|复审|初审|终审|检查|校验|自查|自检|排查|核验|核查|查验|评审|评议"
    r"|校对|勘误|质检|品控|抽检|抽查|比对|对照|审查|审批|报审|送审|签审|把关|预览|演示|试看)"
)
_ZH_PUB_COMPLETED_DE_AGENT_CORE_EDIT_VERB_FULL_RE = re.compile(
    r"^" + _ZH_PUB_COMPLETED_DE_AGENT_CORE_EDIT_VERB_RE_PART + r"$"
)
_ZH_PUB_COMPLETED_DE_AGENT_TRANSITIVE_VERB_FULL_RE = re.compile(
    r"^" + _ZH_PUB_COMPLETED_DE_AGENT_TRANSITIVE_VERB_RE_PART + r"$"
)
_ZH_PUB_COMPLETED_DE_TASK_DENG_TAIL_FULL_RE = re.compile(
    r"^等(?:准备工作|工作|任务|事项|流程|步骤|环节|准备|核对|审核|检查|自查|复核|内容|预览|方案|计划|安排)?$"
)
_ZH_PUB_COMPLETED_DE_TASK_NEG_OBJ_DET_RE_PART = (
    r"(?:上述|前述|以上|相关|对应|相应|这些|这一|这|该|此|本)"
    r"(?:[ \t]*(?:批次|批|条|个|件|盒|套|组|张|版|款|支|部|段|篇|份|页))?"
)
_ZH_PUB_COMPLETED_DE_TASK_NEG_OBJ_NOUN_RE_PART = (
    r"(?:商品链接|商品页面|商品素材|实拍视频|前导视频|直播片段|视频内容|视频素材|推广链接|"
    r"商品卡|详情页|商详页|展示页|落地页|短视频|"
    r"商品|产品|单品|货品|样品|样机|礼盒|套装|批次|视频|短片|成片|片段|页面|链接|素材|文案|脚本|主图|封面|图文|图片|内容|资料)"
)
_ZH_PUB_COMPLETED_DE_TASK_NEG_DIRECT_OBJECT_RE_PART = (
    r"(?:"
    + _ZH_PUB_COMPLETED_DE_TASK_NEG_OBJ_DET_RE_PART
    + r"[ \t]*"
    + _ZH_PUB_COMPLETED_DE_TASK_NEG_OBJ_NOUN_RE_PART
    + r"|(?:本品|该品|此品|本款|该款|此款|本条|该条|此条|这条|本页|该页|此页)"
    + r")"
)
_ZH_PUB_COMPLETED_DE_TASK_DENG_NOMINAL_NOUN_RE_PART = (
    r"(?:准备工作|工作|任务|事项|流程|步骤|环节)"
)
_ZH_PUB_COMPLETED_DE_TASK_DENG_PREFIX_RE_PART = (
    r"(?:等(?:(?P<deng_noun>"
    + _ZH_PUB_COMPLETED_DE_TASK_DENG_NOMINAL_NOUN_RE_PART
    + r")|准备|核对|审核|检查|自查|复核|内容)?[ \t]*)?"
)
_ZH_PUB_COMPLETED_DE_TASK_NEG_TAIL_FULL_RE = re.compile(
    r"^"
    + _ZH_PUB_COMPLETED_DE_TASK_DENG_PREFIX_RE_PART
    + r"(?:后|但是|但|不过|而|并且|且)[ \t]*"
    r"(?:(?:目前|当前|现在|暂时|暂|仍然|仍|均|都)[ \t]*)?"
    r"(?:尚未能|尚未|还未|仍未|并未|暂未|绝未|从未|未曾|未能|未|并没有|没有|还没有|还没|没能|暂不|绝不|不得|不可|不能|严禁|禁止)[ \t]*"
    r"(?:(?:对外|公开|正式|实际|真正|直接)[ \t]*)?"
    r"(?P<neg_verb>发布|上架|上线|开售|投放)"
    r"(?:[ \t]*(?P<neg_obj>"
    + _ZH_PUB_COMPLETED_DE_TASK_NEG_DIRECT_OBJECT_RE_PART
    + r"))?$"
)
_ZH_PUB_COMPLETED_DE_TASK_OFFLINE_TAIL_FULL_RE = re.compile(
    r"^"
    + _ZH_PUB_COMPLETED_DE_TASK_DENG_PREFIX_RE_PART
    + r"(?:后|但|但是|不过|而|且|并且)[ \t]*"
    r"(?:"
    r"(?:目前|当前|现在|暂|暂时|仍|仍然|均|都)?[ \t]*(?:仅|只)(?:用于|供|作|限)(?:内部|离线|仿真|模拟|测试|核对|审核|审校|复核|预览|演示|参考|留存|存档|确认)(?:使用|核对|审核|审校|复核|参考|预览|演示|留存|存档)?"
    r"|(?:目前|当前|现在|暂|暂时|仍|仍然|均|都)?[ \t]*(?:处于|属于|停留在)(?:离线|内部|仿真|模拟|草稿|草案|预览|准备|筹备|待审|待核对|未发布|未上架)(?:阶段|状态|环节)?"
    r"|(?:目前|当前|现在|暂|暂时|仍|仍然|均|都)?[ \t]*(?:待|等待)(?:人工|专人|母语|运营|法务|内部|合规)(?:审核|核对|审校|复核|检查|确认|审批|定稿|验收|把关)?"
    r"|(?:再|才|方)?[ \t]*(?:需|须|应|必须|请|务必)[ \t]*(?:先)?[ \t]*(?:由|经(?:过)?)?[ \t]*(?:人工|专人|母语|运营|法务|内部|合规|团队)?[ \t]*(?:审核|核对|审校|复核|检查|确认|审批|定稿|验收|把关)(?:文案|素材|参数|口径|内容|资料|信息|页面|脚本|主图|详情页)?"
    r")$"
)
_ZH_PUB_PREPUB_TASK_CONTINUATION_RE = re.compile(
    r"^(?:"
    r"$"
    r"|等(?:工作|任务|事项|流程|步骤|环节|准备|核对|审核|检查|自查|复核|内容)?(?:[ \t]*(?:$|后|但|但是|不过|而|且|并且|随后|之后|目前|当前|现在|暂时|仍然|尚未|还未|仍未|并未|暂未|暂不|仍待|未(?:发布|上架|上线|开售|投放|对外|公开|提交|确认|定稿|通过|完成|生效)|不构成|不得|不可|不能|严禁|禁止|仅(?:用于|供|作|限)|只(?:用于|供|作|限)|均|都|属于|处于))"
    r"|后(?:[ \t]*(?:$|但|但是|不过|而|且|并且|再|才|方|即|即可|方可|才可|才能|随后|之后|目前|当前|现在|暂时|仍然|尚未能|尚未|还未|仍未|并未|暂未|暂不|仍待|未(?:发布|上架|上线|开售|投放|对外|公开|提交|确认|定稿|通过|完成|生效)|并没有|没有|还没|不构成|不得|不可|不能|不要|严禁|禁止|暂缓|停止|取消|仅(?:用于|供|作|限)|只(?:用于|供|作|限)|等待|待(?:人工|专人|母语|运营|法务|内部|合规|审核|核对|复核|确认|审批|定稿|通知|决定)|需|须|应|必须|请|烦请|敬请|务必|切勿|勿|别|均|都|仍处于|处于|属于))"
    r"|(?:但|但是|不过|而|且|并且|随后|之后|目前|当前|现在|正在|暂时|仍然|尚未能|尚未|还未|仍未|并未|暂未|绝未|从未|未曾|未能|暂不|仍待|未(?:发布|上架|上线|开售|投放|对外|公开|提交|确认|定稿|通过|完成|生效)|并没有|没有|还没(?:有)?|没能|并非|绝非|不能|不可|不得|无法|难以|无权|不予|不会|不要|不构成|不是|不算|不再|禁止|严禁|拒绝|暂缓|停止|取消|等待|仅(?:用于|供|作|限|停留在|处于)|只(?:用于|供|作|限|停留在|处于)|待(?:人工|专人|母语|运营|法务|内部|合规|审核|核对|复核|确认|审批|定稿|通知|决定)|均|都|属于|处于)"
    r")"
)
_ZH_PUB_NON_TASK_DEMONSTRATIVE_RE_PART = (
    r"(?:"
    r"(?:这|那|该|此|每|各|本|上述|前述|以上|以下|这些|那些|这一|那一)"
    r"(?:[0-9一二两三四五六七八九十百千万几多]*[ \t]*(?:批|条|个|件|盒|套|组|张|版|款|支|部|段|篇|份|页|箱|袋|单|只|台))?"
    r"|[0-9一二两三四五六七八九十百千万几多]+[ \t]*(?:批|条|个|件|盒|套|组|张|版|款|支|部|段|篇|份|页|箱|袋|单|只|台)"
    r")"
)
_ZH_PUB_NON_TASK_GOODS_MEDIA_HEAD_RE_PART = (
    r"(?:"
    r"商品|产品|货品|货物|现货|样品|样机|库存|批次|单品|爆品|爆款|礼盒|套装|赠品|物料|货盘|SKU|sku"
    r"|收纳盒|抽屉收纳盒|桌面收纳盒|双层抽屉收纳盒|收纳箱|储物盒|整理盒"
    r"|视频|短视频|成片|短片|片段|实拍视频|前导视频|宣传片|直播片段|对比图|链接|商品链接"
    r")"
)
_ZH_PUB_NON_TASK_DEMONSTRATIVE_PREFIX_RE = re.compile(
    r"^" + _ZH_PUB_NON_TASK_DEMONSTRATIVE_RE_PART
)
_ZH_PUB_STANDALONE_NOTICE_HEAD_RE_PART = r"(?:公告|声明|通知|告示|通告|启事|弹窗)"
_ZH_PUB_NON_TASK_ENTITY_SUFFIX_RE = re.compile(
    r"(?:"
    + _ZH_PUB_NON_TASK_GOODS_MEDIA_HEAD_RE_PART
    + r"|主图|详情页|商详页|商详|商品卡|展示页|落地页|活动页|页面|封面图|封面|图片|配图|海报|图文|素材|橱窗|卡片|文案|脚本|话术|标题|标签|字幕|稿件"
    r"|(?:提示|提醒|告知|声明|公告|警示|警告|说明|通知|告示|通告|启事|防伪|合规|免责|宣传)[ \t]*(?:图|页|卡|牌)"
    r"|海报图|长图|单页|折页|展板|横幅|标语|贴纸|立牌|传单|易拉宝|"
    + _ZH_PUB_STANDALONE_NOTICE_HEAD_RE_PART
    + r")$"
)
_ZH_PUB_POST_DE_MAIN_PREDICATE_RE = re.compile(
    r"(?:"
    r"(?:均|都|仍|仍然|目前|当前|暂|暂时|始终|一直|全部|依然)?[ \t]*(?:处于|保持|维持|属于|停留(?:在)?|均为|仍为|暂为|为离线|是离线|为草稿|是草稿)"
    r"|(?:均|都|仍|仍然|目前|当前|暂|暂时)?[ \t]*(?:尚未能|尚未|还未|仍未|并未|暂未|绝未|从未|未曾|未能|未(?:发布|上架|上线|开售|投放|对外|公开|提交|确认|定稿|通过|完成|生效)(?![ \t]*(?:商品|产品|货品|货物|现货|样品|库存|批次|单品|收纳盒|视频|短视频|成片|短片|片段|主图|详情页|商详页|商品卡|页面|封面|图片|素材|链接|文案|脚本|稿件))|并没有|没有|还没|没能|并非|绝非|不能|不可|不得|无法|难以|无权|不予|不会|不要|不构成|不是|不算|不再|暂不|绝不|严禁|禁止|拒绝|暂缓|停止|取消)"
    r"|(?:均|都|仍|仍然|目前|当前|暂|暂时)?[ \t]*(?:仅(?:用于|供|作|限|停留在|处于)|只(?:用于|供|作|限|停留在|处于)|待(?:人工|专人|母语|运营|法务|内部|合规|审核|核对|复核|确认|审批|定稿)(?![ \t]*(?:商品|产品|货品|货物|现货|样品|库存|批次|单品|收纳盒|视频|短视频|成片|短片|片段|主图|详情页|商详页|商品卡|页面|封面|图片|素材|链接|文案|脚本|稿件)))"
    r"|(?:均|都|仍|仍然|目前|当前)?[ \t]*(?:必须|应当|应该|需要|务必|切勿|不要|请(?:先|人工|专人|运营|法务|母语|团队|务必))"
    r"|(?:均|都|仍|仍然|目前|当前)?[ \t]*(?:需|须|应)(?:先|由|经(?:过)?|按|依|据|通过|完成|核对|审核|审校|复核|检查|确认|验收|保持|留存|等待)"
    r")"
)
_ZH_PUB_PREPUB_AGENT_RE_PART = (
    r"(?:"
    r"人工|专人|母语(?:审校|团队|人员)?|运营(?:团队|人员|专员)?|法务(?:团队|人员)?|合规(?:团队|人员)?|"
    r"团队|负责人|主管|专员|审校(?:人员)?|美工|设计(?:师)?|编导|品控|质检|风控|内审|相关人员|内部人员|指定人员|同事|老师"
    r")"
)
_ZH_PUB_PREPUB_DIRECT_ACTION_RE_PART = (
    r"(?:"
    r"核对|审核|审校|复核|复审|初审|终审|检查|校验|自查|自检|排查|核验|核查|查验|确认|预览|预热|预演|演练|测试|验证|规划|策划|排期|评审|验收|准备|筹备|校对|比对|对照|梳理|整理|修订|修改|完善|补齐|定稿|锁定|留存|保留|保持|等待|报审|送审|审批|沟通|对齐|交底"
    r")"
)
_ZH_PUB_PREPUB_INSTRUCTION_ACTION_RE_PART = (
    r"(?:"
    + _ZH_PUB_PREPUB_DIRECT_ACTION_RE_PART
    + r"|落实|执行|进行|开展|推进|完成|通过|提交"
    r"|勿|别|不(?:要|得|可|能|予|再|对外|宣称|展示|修改|公开|发布|上架|上线|开售|投放)|严禁|禁止|暂缓|停止|暂停|取消|避免|防止"
    r")"
)
_ZH_PUB_PREPUB_BRIDGE_ITEM_RE_PART = (
    r"(?:"
    r"先|务必|切勿|勿|不要|再次|重新|逐项|逐条|全面|仔细|认真|严格|进一步|先行|提前|尽快|及时|完整|彻底|统一|"
    r"按清单|按规范|按标准|按流程|内部|离线|继续|保持|等待|完成(?:了)?|进行|开展|通过|落实|执行|"
    r"经(?:过)?(?:[ \t]*" + _ZH_PUB_PREPUB_AGENT_RE_PART + r")?|"
    r"(?:由|交由|交给)[ \t]*(?:" + _ZH_PUB_PREPUB_AGENT_RE_PART + r"|[^\s，,。！？；;!?的]{1,6})|"
    + _ZH_PUB_PREPUB_AGENT_RE_PART
    + r"|(?:在|对|把|将|按|依|据|就|给|为|与|和)[ \t]*[^\s，,。！？；;!?的]{1,10}"
    r")"
)
_ZH_PUB_POST_ACTION_PARTICIPIAL_PREFIX_RE = re.compile(
    r"^(?:过|了|好|完毕|完成|完|通过|无误|合格|后)"
)
_ZH_PUB_ACHIEVEMENT_OR_COMPLETED_PREFIX_RE = re.compile(
    r"(?:完成(?:[ \t]*了)?|通过)"
)
_ZH_PUB_TIME_OFFSET_MODAL_QUANT_RE_PART = r"(?:所有|全部|各|每)"
_ZH_PUB_TIME_OFFSET_MODAL_MOD_RE_PART = (
    r"(?:待上架|待发布|待审核|未上架|未发布|未定稿|本品|本店|离线|草稿|该|此|上述|相关|对应)"
)
_ZH_PUB_TIME_OFFSET_MODAL_ALLOWED_PRE_DE_RE = re.compile(
    r"^(?:"
    + _ZH_PUB_TIME_OFFSET_MODAL_QUANT_RE_PART
    + r"[ \t]*)?"
    + _ZH_PUB_TIME_OFFSET_MODAL_MOD_RE_PART
    + r"(?:[ \t]*"
    + _ZH_PUB_TIME_OFFSET_MODAL_QUANT_RE_PART
    + r")?$"
)
_ZH_PUB_IMPERATIVE_DIRECTIVE_AFTER_RE = re.compile(
    r"^(?:请|烦请|敬请|务必|切勿|勿|别|不要|记得|记住|建议|推荐|注意)[ \t]*"
    r"(?:" + _ZH_PUB_PREPUB_BRIDGE_ITEM_RE_PART + r"[ \t]*){0,5}"
    + _ZH_PUB_PREPUB_INSTRUCTION_ACTION_RE_PART
)
_ZH_PUB_PROSPECTIVE_MODAL_AFTER_RE = re.compile(
    r"^(?:必须|需|须|应|应当|应该|需要|要|可|可以|会|将)[ \t]*"
    r"(?:" + _ZH_PUB_PREPUB_BRIDGE_ITEM_RE_PART + r"[ \t]*){0,5}"
    + _ZH_PUB_PREPUB_INSTRUCTION_ACTION_RE_PART
)
_ZH_PUB_PROSPECTIVE_SEQUENCE_AFTER_RE = re.compile(
    r"^(?:先|首先|优先|尽快|及时|提前)[ \t]*"
    r"(?:" + _ZH_PUB_PREPUB_BRIDGE_ITEM_RE_PART + r"[ \t]*){0,5}"
    + _ZH_PUB_PREPUB_INSTRUCTION_ACTION_RE_PART
)
_ZH_PUB_PROSPECTIVE_AGENT_AFTER_RE = re.compile(
    r"^(?:均(?![ \t]*已)|都(?![ \t]*已)|由|经(?:过)?|按|依|据)[ \t]*"
    r"(?:" + _ZH_PUB_PREPUB_BRIDGE_ITEM_RE_PART + r"[ \t]*){0,5}"
    + _ZH_PUB_PREPUB_INSTRUCTION_ACTION_RE_PART
)
_ZH_PUB_PAST_COMPLETED_PREFIX_RE = re.compile(r"^(?:已|已经|均已|都已)")
_ZH_PUB_PAST_OR_LIMITED_ACTION_AFTER_RE = re.compile(
    r"^(?:已|已经|均已|都已|仅|只|暂|暂时|仍|仍然)[ \t]*"
    r"(?:" + _ZH_PUB_PREPUB_BRIDGE_ITEM_RE_PART + r"[ \t]*){0,5}"
    + _ZH_PUB_PREPUB_INSTRUCTION_ACTION_RE_PART
)
_ZH_PUB_DIRECT_ACTION_AFTER_RE = re.compile(
    r"^" + _ZH_PUB_PREPUB_DIRECT_ACTION_RE_PART
)
_ZH_PUB_NEGATOR_STATE_AFTER_RE = re.compile(
    r"^(?:"
    r"尚未能|尚未|还未|仍未|并未|暂未|绝未|从未|未曾|未能|并没有|没有|还没(?:有)?|没能|并非|绝非|"
    r"不能|不可|不得|无法|难以|无权|不予|不会|不要|不构成|不是|不算|不再|暂不|绝不|禁止|严禁|拒绝|暂缓|停止|取消|等待|暂时|仍然|"
    r"未(?:发布|上架|上线|开售|投放|对外|公开|展示|提交|定稿|通过|完成|核对|审核|复核|确认|启动|生效|开放|开通|启用|授权|签核|批准|准入|进入|允许|包含|涉及|构成)|"
    r"无(?:发布|上架|上线|开售|投放|对外|公开|商业|实拍|成片|授权|签核|效|法|权|需|须|任何|关|误)|"
    r"不(?:发布|上架|上线|开售|投放|对外|公开|展示|宣称|承诺|涉及|包含|含|算|计|作|做|行|准|许|允许|接受|支持|提供|具备|属于|处于|进入|触发|发起|启动|生效|修改|变更)|"
    r"待(?:" + _ZH_PUB_PREPUB_AGENT_RE_PART + r"|审核|核对|复核|审校|检查|确认|审批|签核|定稿|完善|补齐|梳理|整理|评审|验收|排期|定版|锁定|进一步|后续|通知|决定|启动)|"
    r"(?:仅|只)(?:用于|供|作|作为|限|限于|在|停留在|处于|做|进行|开展|完成|保留|留存|面向|针对|支持|供内部|限内部|在离线|为离线|是离线|为草稿|是草稿)|"
    r"(?:暂|仍)(?:不|未|无|缓|停|留|存|保持|维持|处于|属于|为|是|在|按|以|由|需|须|待|做|作|限|仅|只)"
    r")"
)
_ZH_PUB_SUBJECT_NOUN_RE_PART = (
    r"(?:文案|内容|页面|主图|详情页|商详页|商详|商品卡|脚本|视频|素材|图文|图片|封面|话术|标题|标签|字幕|资料|信息|数据|口径|参数|规格|卖点|卡片|稿件|草稿|底稿|样稿|方案|规划|物料|商品(?:信息|参数|资料|文案)?|货盘(?:信息|资料)?)"
)
_ZH_PUB_SUBJECT_NP_RE_PART = (
    r"(?:"
    r"(?:本(?:品|页|卡片|页面|文案|素材|稿|方案|商品|产品|内容))(?:(?:[ \t]*的)?[ \t]*" + _ZH_PUB_SUBJECT_NOUN_RE_PART + r")?"
    r"|(?:(?:所有|全部|全量|各(?:项|个|版|页|条)?|每(?:项|个|版|页|条)?|当前|目前|上述|该|此|相关|对应|其余|剩余|这些|以上)(?:[ \t]*" + _ZH_PUB_SUBJECT_NOUN_RE_PART + r")?(?:[ \t]*的)?[ \t]*)?"
    + _ZH_PUB_SUBJECT_NOUN_RE_PART
    + r")"
)
_ZH_PUB_SUBJECT_LED_STATE_AFTER_RE = re.compile(
    r"^"
    + _ZH_PUB_SUBJECT_NP_RE_PART
    + r"(?:[ \t]*(?:与|及|和|、|以及)[ \t]*" + _ZH_PUB_SUBJECT_NOUN_RE_PART + r"){0,2}[ \t]*"
    + _ZH_PUB_POST_DE_MAIN_PREDICATE_RE.pattern
)
_ZH_PUB_NOTICE_TITLE_PREFIX_RE_PART = (
    r"(?:提示|提醒|告知|声明|公告|警示|警告|说明|通知|告示|通告|启事|防伪|合规|免责)"
)
_ZH_PUB_NOTICE_TITLE_HEAD_RE_PART = (
    r"(?:"
    + _ZH_PUB_NOTICE_TITLE_PREFIX_RE_PART
    + r"[ \t]*(?:海报|图片|配图|封面图|封面|页面|展示页|落地页|活动页|商详页|详情页|主图|商品卡|卡片|文案|标题|标签|图文|素材|图|页|卡|牌|"
    r"公告|声明|通知|告示|通告|启事|弹窗)"
    r"|展板|横幅|标语|贴纸|立牌|传单|易拉宝|"
    + _ZH_PUB_STANDALONE_NOTICE_HEAD_RE_PART
    + r")"
)
_ZH_PUB_NOTICE_TITLE_FULL_RE = re.compile(r"^" + _ZH_PUB_NOTICE_TITLE_HEAD_RE_PART + r"$")
_ZH_PUB_NOTICE_TITLE_SUFFIX_RE = re.compile(_ZH_PUB_NOTICE_TITLE_HEAD_RE_PART + r"$")
_ZH_PUB_STACKED_ENTITY_NOTICE_TAIL_RE = re.compile(
    r"\S+[ \t]*" + _ZH_PUB_NOTICE_TITLE_HEAD_RE_PART + r"$"
)
_ZH_PUB_POST_DE_ENTITY_ADVERB_BRIDGE_RE_PART = (
    r"(?:(?:直接|擅自|自行|提前|先行|正式|公开|对外|实际|外部|线上|商业|商用|同步|批量|自动|随意|轻易|继续|再次)[ \t]*){0,2}"
)
_ZH_PUB_POST_DE_ENTITY_ROLE_ACTION_RE_PART = (
    r"(?:作为|视作|视为|用作|用于|替代|代替|等同于|构成|充当"
    r"|(?:对外(?:发布|公开|展示)|发布|上架|上线|开售|投放|公开|展示|提交|上传|分发|推广)[ \t]*(?:至|到))"
)
_ZH_PUB_POST_DE_ENTITY_CREATE_ACTION_RE_PART = (
    r"(?:制作|拍摄|实拍|剪辑|渲染|导出|生成)"
)
_ZH_PUB_POST_DE_ENTITY_TASK_NON_CREATE_ACTION_RE_PART = (
    r"(?:定稿|"
    r"对外(?:发布|公开|展示)|发布|上架|上线|开售|投放|公开|展示|提交|上传|分发|推广|"
    r"使用|复用|核对|审核|审校|复核|检查|确认|验收)"
)
_ZH_PUB_POST_DE_ENTITY_ROLE_PREDICATE_RE_PART = (
    r"(?:"
    r"(?:均|都|仍|仍然|目前|当前|暂|暂时)?[ \t]*"
    r"(?:不构成|(?:并非|绝非|不是|不算)[ \t]*(?:正式|上架|发布|上线|开售|实拍|线上|对外|商用|在售|真实|现货))"
    r"|(?:均|都|仍|仍然|目前|当前|暂|暂时)?[ \t]*"
    r"(?:不得|不可|不能|严禁|禁止|不要|切勿|暂不|绝不|无权|不予|不会|不再|无法|拒绝|暂缓|停止|取消)[ \t]*"
    + _ZH_PUB_POST_DE_ENTITY_ADVERB_BRIDGE_RE_PART
    + _ZH_PUB_POST_DE_ENTITY_ROLE_ACTION_RE_PART
    + r"|(?:均|都|仍|仍然|目前|当前|暂|暂时)?[ \t]*"
    r"(?:尚未能|尚未|还未|仍未|并未|暂未|绝未|从未|未曾|未能|并没有|没有|还没(?:有)?|没能)[ \t]*"
    + _ZH_PUB_POST_DE_ENTITY_ADVERB_BRIDGE_RE_PART
    + _ZH_PUB_POST_DE_ENTITY_ROLE_ACTION_RE_PART
    + r"|(?:均|都|仍|仍然|目前|当前|暂|暂时)[ \t]*未[ \t]*"
    + _ZH_PUB_POST_DE_ENTITY_ADVERB_BRIDGE_RE_PART
    + _ZH_PUB_POST_DE_ENTITY_ROLE_ACTION_RE_PART
    + r"|(?:均|都|仍|仍然|目前|当前|暂|暂时)?[ \t]*"
    r"(?:仅(?:用于|供|作|作为)|只(?:用于|供|作|作为))"
    r")"
)
_ZH_PUB_POST_DE_ENTITY_SUBJECT_CREATE_PREDICATE_RE_PART = (
    r"(?:"
    r"(?:均|都|仍|仍然|目前|当前|暂|暂时)?[ \t]*"
    r"(?:不得|不可|不能|严禁|禁止|不要|切勿|暂不|绝不|无权|不予|不会|不再|无法|拒绝|暂缓|停止|取消)[ \t]*"
    + _ZH_PUB_POST_DE_ENTITY_ADVERB_BRIDGE_RE_PART
    + _ZH_PUB_POST_DE_ENTITY_CREATE_ACTION_RE_PART
    + r"|(?:均|都|仍|仍然|目前|当前|暂|暂时)?[ \t]*"
    r"(?:尚未能|尚未|还未|仍未|并未|暂未|绝未|从未|未曾|未能|并没有|没有|还没(?:有)?|没能)[ \t]*"
    + _ZH_PUB_POST_DE_ENTITY_ADVERB_BRIDGE_RE_PART
    + _ZH_PUB_POST_DE_ENTITY_CREATE_ACTION_RE_PART
    + r"|(?:均|都|仍|仍然|目前|当前|暂|暂时)[ \t]*未[ \t]*"
    + _ZH_PUB_POST_DE_ENTITY_ADVERB_BRIDGE_RE_PART
    + _ZH_PUB_POST_DE_ENTITY_CREATE_ACTION_RE_PART
    + r")"
)
_ZH_PUB_POST_DE_ENTITY_COPULA_PREDICATE_RE_PART = (
    r"(?:均|都|仍|仍然|目前|当前|暂|暂时|始终|一直|全部|依然)?[ \t]*"
    r"(?:为离线|是离线|为草稿|是草稿|"
    r"(?:均为|仍为|暂为|仅为|只为|仅是|只是)[ \t]*(?:离线|草稿|内部|仿真|模拟|预览|测试))"
)
_ZH_PUB_POST_DE_ENTITY_TASK_CREATE_PREDICATE_RE_PART = (
    r"(?:"
    r"(?:均|都|仍|仍然|目前|当前|暂|暂时)?[ \t]*"
    r"(?:不得|不可|不能|严禁|禁止|不要|切勿|暂不|绝不|无权|不予|不会|不再|无法|拒绝|暂缓|停止|取消)[ \t]*"
    + _ZH_PUB_POST_DE_ENTITY_ADVERB_BRIDGE_RE_PART
    + _ZH_PUB_POST_DE_ENTITY_CREATE_ACTION_RE_PART
    + r"|(?:均|都|仍|仍然|目前|当前|暂|暂时)?[ \t]*"
    r"(?:尚未能|尚未|还未|仍未|并未|暂未|绝未|从未|未曾|未能|并没有|没有|还没(?:有)?|没能)[ \t]*"
    + _ZH_PUB_POST_DE_ENTITY_ADVERB_BRIDGE_RE_PART
    + _ZH_PUB_POST_DE_ENTITY_CREATE_ACTION_RE_PART
    + r"|(?:(?:均|都|仍|仍然|目前|当前|暂|暂时)[ \t]*)?未[ \t]*"
    + _ZH_PUB_POST_DE_ENTITY_ADVERB_BRIDGE_RE_PART
    + _ZH_PUB_POST_DE_ENTITY_CREATE_ACTION_RE_PART
    + r"|(?:均|都|仍|仍然|目前|当前)?[ \t]*"
    r"(?:必须|应当|应该|需要|务必|请|需|须|应)[ \t]*"
    r"(?:先|由|经(?:过)?|按|依|据|人工|专人|运营|法务|母语|团队)?[ \t]*"
    + _ZH_PUB_POST_DE_ENTITY_CREATE_ACTION_RE_PART
    + r")"
)
_ZH_PUB_POST_DE_ENTITY_TASK_ACTION_PREDICATE_RE_PART = (
    r"(?:"
    r"(?:均|都|仍|仍然|目前|当前|暂|暂时)?[ \t]*"
    r"(?:不得|不可|不能|严禁|禁止|不要|切勿|暂不|绝不|无权|不予|不会|不再|无法|拒绝|暂缓|停止|取消)[ \t]*"
    + _ZH_PUB_POST_DE_ENTITY_ADVERB_BRIDGE_RE_PART
    + _ZH_PUB_POST_DE_ENTITY_TASK_NON_CREATE_ACTION_RE_PART
    + r"|(?:均|都|仍|仍然|目前|当前|暂|暂时)?[ \t]*"
    r"(?:尚未能|尚未|还未|仍未|并未|暂未|绝未|从未|未曾|未能|并没有|没有|还没(?:有)?|没能)[ \t]*"
    + _ZH_PUB_POST_DE_ENTITY_ADVERB_BRIDGE_RE_PART
    + _ZH_PUB_POST_DE_ENTITY_TASK_NON_CREATE_ACTION_RE_PART
    + r"|(?:(?:均|都|仍|仍然|目前|当前|暂|暂时)[ \t]*)?未[ \t]*"
    + _ZH_PUB_POST_DE_ENTITY_ADVERB_BRIDGE_RE_PART
    + _ZH_PUB_POST_DE_ENTITY_TASK_NON_CREATE_ACTION_RE_PART
    + r"|(?:均|都|仍|仍然|目前|当前)?[ \t]*"
    r"(?:必须|应当|应该|需要|务必|请|需|须|应)[ \t]*"
    r"(?:先|由|经(?:过)?|按|依|据|人工|专人|运营|法务|母语|团队)?[ \t]*"
    r"(?:核对|审核|审校|复核|检查|确认|验收)"
    r")"
)
_ZH_PUB_POST_DE_ENTITY_SUBJECT_ROLE_RE = re.compile(
    r"^"
    + _ZH_PUB_SUBJECT_NP_RE_PART
    + r"(?:[ \t]*(?:与|及|和|、|以及)[ \t]*" + _ZH_PUB_SUBJECT_NOUN_RE_PART + r"){0,2}[ \t]*"
    + _ZH_PUB_POST_DE_ENTITY_ROLE_PREDICATE_RE_PART
)
_ZH_PUB_POST_DE_ENTITY_SUBJECT_CREATE_RE = re.compile(
    r"^"
    + _ZH_PUB_SUBJECT_NP_RE_PART
    + r"(?:[ \t]*(?:与|及|和|、|以及)[ \t]*" + _ZH_PUB_SUBJECT_NOUN_RE_PART + r"){0,2}[ \t]*"
    + _ZH_PUB_POST_DE_ENTITY_SUBJECT_CREATE_PREDICATE_RE_PART
)
_ZH_PUB_POST_DE_ENTITY_SUBJECT_COPULA_RE = re.compile(
    r"^"
    + _ZH_PUB_SUBJECT_NP_RE_PART
    + r"(?:[ \t]*(?:与|及|和|、|以及)[ \t]*" + _ZH_PUB_SUBJECT_NOUN_RE_PART + r"){0,2}[ \t]*"
    + _ZH_PUB_POST_DE_ENTITY_COPULA_PREDICATE_RE_PART
)
_ZH_PUB_POST_DE_ENTITY_TASK_ROLE_RE = re.compile(
    r"^(?:等(?:工作|任务|事项|流程|步骤|环节|准备|核对|审核|检查|自查|复核|内容)?[ \t]*)?"
    r"(?:(?:后|但|但是|不过|而|且|并且|随后|之后)[ \t]*){0,2}"
    + _ZH_PUB_POST_DE_ENTITY_ROLE_PREDICATE_RE_PART
)
_ZH_PUB_POST_DE_ENTITY_TASK_CREATE_RE = re.compile(
    r"^(?:等(?:工作|任务|事项|流程|步骤|环节|准备|核对|审核|检查|自查|复核|内容)?[ \t]*)?"
    r"(?:(?:后|但|但是|不过|而|且|并且|随后|之后)[ \t]*){1,2}"
    + _ZH_PUB_POST_DE_ENTITY_TASK_CREATE_PREDICATE_RE_PART
)
_ZH_PUB_POST_DE_ENTITY_TASK_ACTION_RE = re.compile(
    r"^(?:等(?:工作|任务|事项|流程|步骤|环节|准备|核对|审核|检查|自查|复核|内容)?[ \t]*)?"
    r"(?:(?:后|但|但是|不过|而|且|并且|随后|之后)[ \t]*){1,2}"
    + _ZH_PUB_POST_DE_ENTITY_TASK_ACTION_PREDICATE_RE_PART
)
EN_PUB_AFFIRM_RE = re.compile(
    _aw(
        r"published\s+live|"
        r"(?:is|already|now)\s+(?:successfully\s+)?published(?:\s+on\s+[a-z0-9_-]+)?|"
        r"successfully\s+published(?:\s+on\s+[a-z0-9_-]+)?|"
        r"published(?:\s+on\s+[a-z0-9_-]+)?\s+successfully"
    ),
    re.IGNORECASE,
)
EN_PUB_NEGATION_BEFORE_RE = re.compile(
    r"(?:^|[^A-Za-z0-9_])(?:not|never|failed\s+to\s+be|unable\s+to\s+be|"
    r"has\s+not\s+been|have\s+not\s+been|is\s+not|was\s+not)\s*$",
    re.IGNORECASE,
)
BRANDED_CLAIM_RE = re.compile(
    r"(?:官方旗舰|品牌直营|品牌授权|正品品牌|知名品牌|大牌同款|"
    + _aw(r"branded|official\s+brand")
    + r")",
    re.IGNORECASE,
)
WRONG_MATERIAL_RE = re.compile(
    r"(?:实木|胡桃木|不锈钢|铝合金|亚克力|玻璃材质|ABS塑料|ABS材质|PET材质|硅胶材质)"
)
INLINE_CNY_PRICE_RE = re.compile(
    r"(?:[¥￥]\s*\d|(?<![A-Za-z0-9_])(?:CNY|RMB)\s*\d|(?<![A-Za-z0-9.])\d+(?:,\d+)*(?:\.\d+)?\s*(?:元|块|人民币))",
    re.IGNORECASE,
)
CHROME_LEAK_RE = re.compile(
    r"(?:M3A\s*·\s*国内抖音离线视频与商详规划对照|full_cn_five_action_ui_accepted|HS-01\.\.HS-08|simulated_only)"
)

ZH_NUMBER_WORDS: dict[str, int] = {
    "零": 0,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
    "十": 10,
}
WEIGHT_CLAIM_RE = re.compile(
    r"(?<![A-Za-z0-9._])(?<!\d,)(\d+(?:,\d+)*(?:\.\d+)?)[ \t]*(g|grams?|kg|kilograms?|mg|lb|lbs|oz|克|千克|公斤|斤|两)(?![A-Za-z])",
    re.IGNORECASE,
)
WEIGHT_CLAIM_BOUNDARY_SPLIT_RE = re.compile(r"[。！？；;!?|\n]")
_ZH_PACKAGING_EXCLUSION_VERB_RE_PART = (
    r"(?:"
    r"不[ \t]*(?:包含|包括|含|带|计算|算作|算入|算|计(?:入|为)?|纳入|是)|"
    r"未[ \t]*(?:包含|包括|含|带|计算|算作|算入|算|计(?:入|为)?|纳入)|"
    r"没(?:[ \t]*有)?[ \t]*(?:包含|包括|含|带|计算|算作|算入|算|计(?:入|为)?|纳入)|"
    r"并非|无|非|去掉|去除|除去|去|除外|除|排除|剔除|扣除|扣掉|减去|减掉|拆除|拆掉|拆去"
    r")"
)
_ZH_PACKAGING_COUNT_EXCLUSION_VERB_RE_PART = (
    r"(?:不|未|没(?:[ \t]*有)?)[ \t]*(?:计(?:入|为)|算(?:入|作)|纳入|(?:包含|包括|含|计|算)?[ \t]*在)"
)
_ZH_PACKAGING_WEIGHT_OBJECT_RE_PART = (
    r"(?:(?:该|此|上述|本(?:品|商品|产品)?|商品|产品|标称|标注|展示|显示|单品|整体)(?:[ \t]*的)?[ \t]*)?"
    r"(?:总[ \t]*重量|总[ \t]*重|重量|克重|毛重)"
    r"(?:[ \t]*(?:之内|之中|以内|在内|内|中))?"
)
_ZH_PACKAGING_NOUN_RE_PART = (
    r"(?:外(?:箱|盒|层)?|纸箱|彩盒|快递(?:箱|盒|袋)?|内(?:层)?)?[ \t]*包装(?:[ \t]*(?:盒|箱|袋|物|材料|材))?"
)
PACKAGED_WEIGHT_BEFORE_RE = re.compile(
    r"(?:(?:含|带)[ \t]*)?包装(?:[ \t]*(?:总[ \t]*)?重量|[ \t]*重)(?:[ \t]*(?:为|约|:|：))?[ \t]*$"
)
PACKAGED_WEIGHT_AFTER_RE = re.compile(
    r"^[ \t]*(?:的[ \t]*)?包装(?:[ \t]*(?:总[ \t]*)?重量|[ \t]*重)"
)
PACKAGING_EXCLUDED_WEIGHT_BEFORE_RE = re.compile(
    r"(?:"
    + _ZH_PACKAGING_EXCLUSION_VERB_RE_PART
    + r"[ \t]*"
    + _ZH_PACKAGING_NOUN_RE_PART
    + r"(?:[ \t]*(?:后|外|以内|在内|入内))?(?:[ \t]*[）)\]】])?(?:[ \t]*的)?(?:[ \t]*[,，、][ \t]*)?"
    + r"(?:[ \t]*包装)?(?:[ \t]*(?:总[ \t]*)?重量|[ \t]*重)?"
    + r"|"
    + _ZH_PACKAGING_NOUN_RE_PART
    + r"(?:[ \t]*(?:重量|重))?[ \t]*"
    + _ZH_PACKAGING_COUNT_EXCLUSION_VERB_RE_PART
    + r"[ \t]*"
    + _ZH_PACKAGING_WEIGHT_OBJECT_RE_PART
    + r"(?:[ \t]*[）)\]】])?(?:[ \t]*的)?(?:[ \t]*[,，、][ \t]*)?"
    + r"(?:[ \t]*包装)?(?:[ \t]*(?:总[ \t]*)?重量|[ \t]*重)?"
    + r"|"
    + _ZH_PACKAGING_NOUN_RE_PART
    + r"(?:[ \t]*(?:重量|重))?[ \t]*"
    + _ZH_PACKAGING_EXCLUSION_VERB_RE_PART
    + r"(?:[ \t]*(?:在内|以内|入内))?(?:[ \t]*[）)\]】])?(?:[ \t]*的)?(?:[ \t]*[,，、][ \t]*)?"
    + r"(?:[ \t]*包装)?(?:[ \t]*(?:总[ \t]*)?重量|[ \t]*重)?"
    + r"|(?:without|excluding|excl\.?|no|non[-\s]?)[ \t]*(?:outer[ \t]*)?packag(?:e|ing)(?:[ \t]*(?:weight|wt\.?))?"
    + r")(?:[ \t]*(?:为|约|是|:|：|of|is))?(?:[ \t]*[（(\[【])?[ \t]*$",
    re.IGNORECASE,
)
PACKAGING_EXCLUDED_WEIGHT_AFTER_RE = re.compile(
    r"^[ \t]*(?:的[ \t]*)?(?:(?:(?:含|带)[ \t]*)?包装(?:[ \t]*(?:总[ \t]*)?重量|[ \t]*重)[ \t]*)?"
    r"(?:[（(\[【,，、:：·-][ \t]*)?(?:(?:但|且|其中)[ \t]*)?"
    r"(?:"
    + _ZH_PACKAGING_EXCLUSION_VERB_RE_PART
    + r"[ \t]*"
    + _ZH_PACKAGING_NOUN_RE_PART
    + r"(?:[ \t]*(?:后|外|以内|在内|入内))?(?:[ \t]*(?:总[ \t]*)?重量|[ \t]*重)?"
    + r"|"
    + _ZH_PACKAGING_NOUN_RE_PART
    + r"(?:[ \t]*(?:重量|重))?[ \t]*"
    + _ZH_PACKAGING_COUNT_EXCLUSION_VERB_RE_PART
    + r"[ \t]*"
    + _ZH_PACKAGING_WEIGHT_OBJECT_RE_PART
    + r"(?=[ \t]*(?:[）)\]】,，、。！？；;!?]|$))"
    + r"|"
    + _ZH_PACKAGING_NOUN_RE_PART
    + r"(?:[ \t]*(?:重量|重))?[ \t]*"
    + _ZH_PACKAGING_EXCLUSION_VERB_RE_PART
    + r"(?:[ \t]*(?:在内|以内|入内))?(?=[ \t]*(?:[）)\]】,，、。！？；;!?]|$))"
    + r"|(?:without|excluding|excl\.?|no|non[-\s]?)[ \t]*(?:outer[ \t]*)?packag(?:e|ing)"
    + r")",
    re.IGNORECASE,
)
PRODUCT_ONLY_WEIGHT_BEFORE_RE = re.compile(
    r"(?:净重|产品净重|商品净重|本体(?:重量|重)|单品(?:净重|重量|重)|裸重|盒身(?:重量|重)|克重|净含量|net[ \t]*weight|product[ \t]*weight)(?:为|约|:|：)?[ \t]*$",
    re.IGNORECASE,
)
PRODUCT_ONLY_WEIGHT_AFTER_RE = re.compile(
    r"^[ \t]*(?:的)?(?:净重|裸重|克重|净含量|本体(?:重量|重)|net[ \t]*weight|product[ \t]*weight)",
    re.IGNORECASE,
)
DIM3D_CLAIM_RE = re.compile(
    r"(?<![A-Za-z0-9._])(?<!\d,)(\d+(?:,\d+)*(?:\.\d+)?)[ \t]*[×xX*][ \t]*(\d+(?:,\d+)*(?:\.\d+)?)[ \t]*[×xX*][ \t]*(\d+(?:,\d+)*(?:\.\d+)?)(?:[ \t]*(cm|mm|m|in|inch|inches|ft|厘米|毫米|米)(?![A-Za-z]))?",
    re.IGNORECASE,
)
DRAWER_COUNT_CLAIM_RE = re.compile(
    r"(?<![A-Za-z0-9._])(?<!\d,)(\d+(?:,\d+)*(?:\.\d+)?|[零一二两三四五六七八九十])[ \t]*层(?:抽屉|结构|分区|收纳)?",
)
PACK_COUNT_CLAIM_RE = re.compile(
    r"(?:"
    r"(?<![A-Za-z0-9._])(?<!\d,)(\d+(?:,\d+)*(?:\.\d+)?|[零一二两三四五六七八九十])[ \t]*件(?:装)?|"
    r"(?<![A-Za-z0-9._])(?<!\d,)(\d+(?:,\d+)*(?:\.\d+)?|[零一二两三四五六七八九十])[ \t]*个装|"
    r"(单件|单份)"
    r")"
)
OBS_NOTE_POINT_RE = re.compile(
    r"(\d+(?:\.\d+)?)[ \t]*(ms|毫秒|秒|s)[ \t]*(?:的|时|处)?[ \t]*(?:留存|观看)?[ \t]*(\d+)[ \t]*(观看人数|留存人数|观看|留存)",
    re.IGNORECASE,
)
SELLER_FACT_CLAIM_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("SF-CN-01", re.compile(r"桌面双层抽屉收纳盒")),
    ("SF-CN-06", re.compile(r"聚丙烯塑料")),
    ("SF-CN-07", re.compile(r"无品牌")),
)
UNIT_DRIFT_TEXT_RE = re.compile(
    r"(?:"
    r"(?<![A-Za-z0-9._])(?<!\d,)\d+(?:,\d+)*(?:\.\d+)?[ \t]*[×xX*][ \t]*\d+(?:,\d+)*(?:\.\d+)?[ \t]*[×xX*][ \t]*\d+(?:,\d+)*(?:\.\d+)?[ \t]*(?:mm|in|inch|inches|m|ft|毫米|米)(?![A-Za-z])|"
    r"(?<![A-Za-z0-9._])(?<!\d,)\d+(?:,\d+)*(?:\.\d+)?[ \t]*(?:kg|kilograms?|lb|lbs|oz|mg|千克|公斤|斤|两)(?![A-Za-z])"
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


def _safe_semantic_sha256(obj: Any, *, exclude_key: str | None = None) -> str | None:
    try:
        return semantic_sha256(obj, exclude_key=exclude_key)
    except ValueError:
        return None


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _is_exact_int(value: Any) -> bool:
    return type(value) is int


def _is_exact_bool(value: Any) -> bool:
    return type(value) is bool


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
    """Deterministically compute derived display projections from canonical package fields."""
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
            and _is_exact_bool(shot.get("binds_selected_hook"))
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
        "full_spoken_script": "".join(s["spoken_line"] for s in resolved_shots),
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

    detail_specs = doc.get("detail_and_visual_specs")
    if isinstance(detail_specs, dict):
        spec_sha = _safe_semantic_sha256(detail_specs, exclude_key="spec_sha256")
        if spec_sha is not None:
            detail_specs["spec_sha256"] = spec_sha

    packages = doc.get("packages")
    obs_sets = doc.get("observation_sets")
    factors = doc.get("viral_factors")

    v1 = packages.get("V1") if isinstance(packages, dict) else None
    v2 = packages.get("V2") if isinstance(packages, dict) else None
    if isinstance(v1, dict):
        derived_v1 = compute_derived_display(v1)
        if derived_v1 is not None:
            v1["derived_display"] = derived_v1
        v1_sha = _safe_semantic_sha256(v1, exclude_key="package_sha256") or ""
        if v1_sha:
            v1["package_sha256"] = v1_sha
    else:
        v1_sha = ""

    if isinstance(obs_sets, dict) and isinstance(obs_sets.get("OBS-CN-V1-01"), dict):
        if obs_sets["OBS-CN-V1-01"].get("version_id") == "V1" and v1_sha:
            obs_sets["OBS-CN-V1-01"]["package_sha256"] = v1_sha
        obs_sha = _safe_semantic_sha256(obs_sets["OBS-CN-V1-01"], exclude_key="observation_sha256")
        if obs_sha is not None:
            obs_sets["OBS-CN-V1-01"]["observation_sha256"] = obs_sha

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
            fsha = _safe_semantic_sha256(fac, exclude_key="factor_sha256")
            if fsha is not None:
                fac["factor_sha256"] = fsha
                if isinstance(fac.get("factor_id"), str):
                    factor_sha_by_id[fac["factor_id"]] = fsha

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
        v2_sha = _safe_semantic_sha256(v2, exclude_key="package_sha256") or ""
        if v2_sha:
            v2["package_sha256"] = v2_sha
    else:
        v2_sha = ""

    if isinstance(obs_sets, dict) and isinstance(obs_sets.get("OBS-CN-V2-01"), dict):
        if obs_sets["OBS-CN-V2-01"].get("version_id") == "V2" and v2_sha:
            obs_sets["OBS-CN-V2-01"]["package_sha256"] = v2_sha
        obs2_sha = _safe_semantic_sha256(obs_sets["OBS-CN-V2-01"], exclude_key="observation_sha256")
        if obs2_sha is not None:
            obs_sets["OBS-CN-V2-01"]["observation_sha256"] = obs2_sha

    top_sha = _safe_semantic_sha256(doc, exclude_key="canonical_payload_sha256")
    if top_sha is not None:
        doc["canonical_payload_sha256"] = top_sha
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


def _normalize_claim_text(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text)
    return re.sub(r"[ \t\u00a0]+", " ", normalized)


def _parse_claim_number(token: str) -> int | float | None:
    stripped = token.strip()
    if stripped in ZH_NUMBER_WORDS:
        return ZH_NUMBER_WORDS[stripped]
    low = stripped.casefold()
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
    claims: list[dict[str, Any]] = []
    for m in WEIGHT_CLAIM_RE.finditer(norm_text):
        raw_num = m.group(1)
        raw_unit = m.group(2).casefold()
        parsed_val = _parse_claim_number(raw_num)
        raw_prefix = norm_text[max(0, m.start() - 32) : m.start()]
        raw_suffix = norm_text[m.end() : min(len(norm_text), m.end() + 32)]
        prefix = WEIGHT_CLAIM_BOUNDARY_SPLIT_RE.split(raw_prefix)[-1]
        suffix = WEIGHT_CLAIM_BOUNDARY_SPLIT_RE.split(raw_suffix)[0]
        has_packaging_exclusion = bool(
            PACKAGING_EXCLUDED_WEIGHT_BEFORE_RE.search(prefix)
            or PACKAGING_EXCLUDED_WEIGHT_AFTER_RE.search(suffix)
        )
        has_product_only_qualifier = bool(
            PRODUCT_ONLY_WEIGHT_BEFORE_RE.search(prefix) or PRODUCT_ONLY_WEIGHT_AFTER_RE.search(suffix)
        )
        has_packaged_qualifier = (not has_packaging_exclusion) and bool(
            PACKAGED_WEIGHT_BEFORE_RE.search(prefix) or PACKAGED_WEIGHT_AFTER_RE.search(suffix)
        )
        claims.append(
            {
                "raw": m.group(0),
                "raw_num": raw_num,
                "value": parsed_val,
                "unit": raw_unit,
                "is_gram_unit": raw_unit in {"g", "gram", "grams", "克"},
                "is_quarantined_competitor": parsed_val == QUARANTINED_CN_COMPETITOR_WEIGHT_G,
                "has_packaging_exclusion": has_packaging_exclusion,
                "has_packaged_qualifier": has_packaged_qualifier,
                "has_product_only_qualifier": has_product_only_qualifier,
                "is_valid_packaged_weight": (
                    has_packaged_qualifier
                    and not has_product_only_qualifier
                    and not has_packaging_exclusion
                ),
            }
        )
    return claims


def _strip_zh_pub_trailing_wrapper(text: str) -> str:
    return _ZH_PUB_TRAILING_WRAPPER_RE.sub("", text).strip()


def _post_de_entity_object_tail_valid(obj_tail: str, *, allow_notice_title: bool) -> bool:
    """Validate the remaining entity object tail after a matched predicate verb."""
    tail = obj_tail.strip()
    if not tail:
        return False
    if _ZH_PUB_NOTICE_TITLE_FULL_RE.fullmatch(tail):
        return allow_notice_title
    if _ZH_PUB_STACKED_ENTITY_NOTICE_TAIL_RE.search(tail):
        return False
    return True


def _post_de_has_valid_main_predicate(post_de: str) -> bool:
    """Return True when post_de carries a main predicate rather than a relative-clause entity head."""
    has_entity_suffix = bool(_ZH_PUB_NON_TASK_ENTITY_SUFFIX_RE.search(post_de))
    if has_entity_suffix and _ZH_PUB_NON_TASK_DEMONSTRATIVE_PREFIX_RE.match(post_de):
        return False
    if not has_entity_suffix:
        return bool(_ZH_PUB_POST_DE_MAIN_PREDICATE_RE.search(post_de))
    subj_role_m = _ZH_PUB_POST_DE_ENTITY_SUBJECT_ROLE_RE.match(post_de)
    if subj_role_m and _post_de_entity_object_tail_valid(
        post_de[subj_role_m.end() :], allow_notice_title=True
    ):
        return True
    subj_create_m = _ZH_PUB_POST_DE_ENTITY_SUBJECT_CREATE_RE.match(post_de)
    if subj_create_m and _post_de_entity_object_tail_valid(
        post_de[subj_create_m.end() :], allow_notice_title=True
    ):
        return True
    subj_copula_m = _ZH_PUB_POST_DE_ENTITY_SUBJECT_COPULA_RE.match(post_de)
    if subj_copula_m and _post_de_entity_object_tail_valid(
        post_de[subj_copula_m.end() :], allow_notice_title=False
    ):
        return True
    task_m = _ZH_PUB_PREPUB_TASK_CHAIN_PREFIX_RE.match(post_de)
    if task_m:
        task_tail = post_de[task_m.end() :].strip()
        if task_tail and _ZH_PUB_PREPUB_TASK_CONTINUATION_RE.match(task_tail):
            task_role_m = _ZH_PUB_POST_DE_ENTITY_TASK_ROLE_RE.match(task_tail)
            if task_role_m and _post_de_entity_object_tail_valid(
                task_tail[task_role_m.end() :], allow_notice_title=True
            ):
                return True
            task_create_m = _ZH_PUB_POST_DE_ENTITY_TASK_CREATE_RE.match(task_tail)
            if task_create_m and _post_de_entity_object_tail_valid(
                task_tail[task_create_m.end() :], allow_notice_title=True
            ):
                return True
            task_act_m = _ZH_PUB_POST_DE_ENTITY_TASK_ACTION_RE.match(task_tail)
            if task_act_m and _post_de_entity_object_tail_valid(
                task_tail[task_act_m.end() :], allow_notice_title=False
            ):
                return True
    return False


def _has_relative_clause_direct_object_tail(body: str) -> bool:
    """Return True if the full clause remainder after 前/之前 ends in a relative-clause non-task NP."""
    core = _strip_zh_pub_trailing_wrapper(body)
    if "的" not in core:
        return False
    _, post_de = core.rsplit("的", 1)
    post_de = post_de.strip()
    if not post_de:
        return True
    has_entity_suffix = bool(_ZH_PUB_NON_TASK_ENTITY_SUFFIX_RE.search(post_de))
    if has_entity_suffix and _ZH_PUB_NON_TASK_DEMONSTRATIVE_PREFIX_RE.match(post_de):
        return True
    if _post_de_has_valid_main_predicate(post_de):
        return False
    if has_entity_suffix:
        return True
    if _ZH_PUB_PREPUB_TASK_CHAIN_FULL_RE.fullmatch(post_de):
        return False
    return True


def _is_allowed_prospective_action_tail(
    after_action: str,
    *,
    is_imperative: bool,
    has_time_offset: bool,
) -> bool:
    """Validate the post-verb slice of a prospective pre-publication directive/review clause."""
    if "的" not in after_action:
        return True
    _, post_de = after_action.rsplit("的", 1)
    post_de = post_de.strip()
    if not post_de:
        return False
    has_trailing_predicate = _post_de_has_valid_main_predicate(post_de)
    if after_action.startswith("的"):
        return has_trailing_predicate
    if _ZH_PUB_POST_ACTION_PARTICIPIAL_PREFIX_RE.match(after_action):
        return has_trailing_predicate
    if (not is_imperative) or has_time_offset:
        if (
            _ZH_PUB_NON_TASK_DEMONSTRATIVE_PREFIX_RE.match(post_de)
            and _ZH_PUB_NON_TASK_ENTITY_SUFFIX_RE.search(post_de)
        ):
            return False
    return True


def _is_zh_pub_prepub_task_after(after: str) -> bool:
    """Match a pre-publication task NP after 前/之前 while checking the full clause remainder."""
    anchor_m = _ZH_PUB_TEMPORAL_ANCHOR_RE.match(after)
    if not anchor_m:
        return False
    body = after[anchor_m.end() :]
    core = _strip_zh_pub_trailing_wrapper(body)
    if not core:
        return False
    if _has_relative_clause_direct_object_tail(core):
        return False
    task_m = _ZH_PUB_PREPUB_TASK_CHAIN_PREFIX_RE.match(core)
    if not task_m:
        return False
    tail = core[task_m.end() :].strip()
    if not tail:
        return True
    if tail.startswith("的") or _has_relative_clause_direct_object_tail(tail):
        return False
    return bool(_ZH_PUB_PREPUB_TASK_CONTINUATION_RE.match(tail))


def _tokenize_zh_pub_completed_de_qual_segment(seg: str) -> list[str]:
    """Tokenize one qualifier segment left-to-right into task-qualifier tokens."""
    cleaned = seg.strip()
    if not cleaned:
        return []
    tokens: list[str] = []
    pos = 0
    end = len(cleaned)
    while pos < end:
        m = _ZH_PUB_COMPLETED_DE_TASK_QUALIFIER_TOKEN_RE.match(cleaned, pos)
        if not m or m.end() <= pos:
            return []
        tokens.append(m.group(1))
        pos = m.end()
    return tokens


def _classify_zh_pub_completed_de_agent_qual(
    qual_text: str,
) -> tuple[bool, bool, bool]:
    """Return (has_agent_subject, is_coord_agent, is_pure_post_agent_mod) for a task-clause qualifier."""
    cleaned = qual_text.strip()
    if not cleaned:
        return (False, False, True)
    segs = [
        s for s in _ZH_PUB_COMPLETED_DE_QUAL_CONJ_SPLIT_RE.split(cleaned) if s.strip()
    ]
    if not segs:
        return (False, False, True)
    agent_seg_count = 0
    has_agent_subject = False
    all_pure_post_agent_mod = True
    for seg in segs:
        tokens = _tokenize_zh_pub_completed_de_qual_segment(seg)
        if not tokens:
            return (False, False, False)
        seg_is_pure_mod = all(
            _ZH_PUB_COMPLETED_DE_AGENT_MODIFIER_FULL_RE.fullmatch(t) for t in tokens
        )
        if not seg_is_pure_mod:
            all_pure_post_agent_mod = False
        last_agent_idx = -1
        for idx, tok in enumerate(tokens):
            if _ZH_PUB_COMPLETED_DE_AGENT_QUALIFIER_FULL_RE.fullmatch(tok):
                last_agent_idx = idx
        seg_is_agent = last_agent_idx >= 0 and all(
            _ZH_PUB_COMPLETED_DE_AGENT_MODIFIER_FULL_RE.fullmatch(t)
            for t in tokens[last_agent_idx + 1 :]
        )
        if seg_is_agent:
            agent_seg_count += 1
            has_agent_subject = True
        elif not seg_is_pure_mod:
            has_agent_subject = False
            agent_seg_count = 0
    is_coord_agent = has_agent_subject and agent_seg_count >= 2
    return (has_agent_subject, is_coord_agent, all_pure_post_agent_mod)


def _expand_zh_pub_completed_de_clauses(
    qual: str,
    head: str,
    *,
    allow_leading_bare_paiqi: bool = False,
) -> list[tuple[str, str]]:
    """Split greedy qualifier-swallowed overlap heads (审校/复审/品控/排期) into explicit clauses."""
    cleaned = qual.strip()
    if not cleaned:
        return [("", head)]
    raw_segs = [
        s.strip()
        for s in _ZH_PUB_COMPLETED_DE_QUAL_CONJ_SPLIT_RE.split(cleaned)
        if s.strip()
    ]
    if len(raw_segs) <= 1:
        return [(cleaned, head)]
    clauses: list[tuple[str, str]] = []
    pending_segs: list[str] = []
    last_idx = len(raw_segs) - 1

    def _is_clear_non_overlap_agent(seg_idx: int) -> bool:
        cur = seg_idx
        while cur <= last_idx:
            seg_text = raw_segs[cur]
            seg_tokens = _tokenize_zh_pub_completed_de_qual_segment(seg_text)
            seg_has_agent, _, _ = _classify_zh_pub_completed_de_agent_qual(seg_text)
            if not seg_has_agent:
                return False
            if (
                seg_tokens
                and seg_tokens[-1] in _ZH_PUB_COMPLETED_DE_QUAL_HEAD_OVERLAP
                and cur < last_idx
            ):
                cur += 1
                continue
            return True
        return False

    for idx, seg in enumerate(raw_segs):
        if idx < last_idx:
            tokens = _tokenize_zh_pub_completed_de_qual_segment(seg)
            if len(tokens) == 1 and tokens[0] in _ZH_PUB_COMPLETED_DE_QUAL_HEAD_OVERLAP:
                if tokens[0] == "排期":
                    if not pending_segs and (allow_leading_bare_paiqi or bool(clauses)):
                        clauses.append(("", "排期"))
                        continue
                else:
                    pending_has_agent = bool(
                        pending_segs
                        and _classify_zh_pub_completed_de_agent_qual("和".join(pending_segs))[0]
                    )
                    if not pending_has_agent and not _is_clear_non_overlap_agent(idx + 1):
                        clauses.append(("和".join(pending_segs), tokens[0]))
                        pending_segs = []
                        continue
            if len(tokens) >= 2 and tokens[-1] in _ZH_PUB_COMPLETED_DE_QUAL_HEAD_OVERLAP:
                seg_prefix = " ".join(tokens[:-1])
                cand_segs = pending_segs + [seg_prefix]
                cand_qual = "和".join(cand_segs)
                cand_agent, _, _ = _classify_zh_pub_completed_de_agent_qual(cand_qual)
                if cand_agent:
                    seg_prefix_agent, _, _ = _classify_zh_pub_completed_de_agent_qual(seg_prefix)
                    if seg_prefix_agent or not _is_clear_non_overlap_agent(idx + 1):
                        clauses.append((cand_qual, tokens[-1]))
                        pending_segs = []
                        continue
                pending_has_agent = bool(
                    pending_segs
                    and _classify_zh_pub_completed_de_agent_qual("和".join(pending_segs))[0]
                )
                if not pending_has_agent and not _is_clear_non_overlap_agent(idx + 1):
                    clauses.append((cand_qual, tokens[-1]))
                    pending_segs = []
                    continue
        pending_segs.append(seg)
    clauses.append(("和".join(pending_segs), head))
    return clauses


def _has_zh_pub_completed_de_agent_predicate(
    task_m: re.Match[str],
    *,
    allow_non_core_single_agent: bool,
) -> bool:
    """Check whether any clause of a completed-task chain is an agent-subject verbal predicate."""
    c1_qual = (task_m.group("c1_qual") or "").strip()
    c1_head = (task_m.group("c1_head") or "").strip()
    c2_qual = (task_m.group("c2_qual") or "").strip()
    c2_head = (task_m.group("c2_head") or "").strip()

    raw_clauses = _expand_zh_pub_completed_de_clauses(c1_qual, c1_head)
    if c2_head:
        raw_clauses.extend(
            _expand_zh_pub_completed_de_clauses(
                c2_qual,
                c2_head,
                allow_leading_bare_paiqi=True,
            )
        )

    clauses: list[tuple[bool, bool, str]] = []
    prev_agent = False
    prev_coord = False
    prev_head_is_bare_verb = False
    for qual, head in raw_clauses:
        has_agent, is_coord, is_pure_mod = _classify_zh_pub_completed_de_agent_qual(qual)
        if is_pure_mod and prev_agent and prev_head_is_bare_verb:
            eff_agent, eff_coord = prev_agent, prev_coord
        else:
            eff_agent, eff_coord = has_agent, is_coord
        clauses.append((eff_agent, eff_coord, head))
        prev_agent = eff_agent
        prev_coord = eff_coord
        prev_head_is_bare_verb = bool(
            _ZH_PUB_COMPLETED_DE_AGENT_TRANSITIVE_VERB_FULL_RE.fullmatch(head)
        )

    for has_agent, is_coord, head in clauses:
        if not has_agent:
            continue
        if allow_non_core_single_agent:
            if _ZH_PUB_COMPLETED_DE_AGENT_TRANSITIVE_VERB_FULL_RE.fullmatch(head):
                return True
        else:
            if _ZH_PUB_COMPLETED_DE_AGENT_CORE_EDIT_VERB_FULL_RE.fullmatch(head):
                return True
            if is_coord and _ZH_PUB_COMPLETED_DE_AGENT_TRANSITIVE_VERB_FULL_RE.fullmatch(head):
                return True
    return False


def _is_zh_pub_completed_task_de_after(
    after: str,
    before: str = "",
    matched: str = "",
) -> bool:
    """Match a completed-task nominal complement after 的 when 完成 is the clause's main predicate."""
    if not _ZH_PUB_COMPLETED_DE_BEFORE_ALLOWED_RE.match(before):
        return False
    anchor_m = _ZH_PUB_COMPLETED_DE_ANCHOR_RE.match(after)
    if not anchor_m:
        return False
    body = after[anchor_m.end() :]
    core = _strip_zh_pub_trailing_wrapper(body)
    if not core:
        return False
    if _has_relative_clause_direct_object_tail(core):
        return False
    task_m = _ZH_PUB_COMPLETED_DE_TASK_CHAIN_PREFIX_RE.match(core)
    if not task_m:
        return False
    task_text = task_m.group(0).strip()
    if _ZH_PUB_COMPLETED_DE_ENTITY_BARE_PLAN_RE.search(task_text):
        return False
    tail = core[task_m.end() :].strip()
    if not tail:
        return True
    if tail.startswith("的") or _has_relative_clause_direct_object_tail(tail):
        return False
    if _ZH_PUB_COMPLETED_DE_TASK_DENG_TAIL_FULL_RE.fullmatch(tail):
        return True
    neg_m = _ZH_PUB_COMPLETED_DE_TASK_NEG_TAIL_FULL_RE.fullmatch(tail)
    if neg_m:
        if not neg_m.group("deng_noun") and _has_zh_pub_completed_de_agent_predicate(
            task_m,
            allow_non_core_single_agent=bool(neg_m.group("neg_obj")),
        ):
            return False
        verb_m = _ZH_PUB_TRAILING_VERB_RE.search(matched)
        return bool(verb_m and neg_m.group("neg_verb") == verb_m.group(1))
    offline_m = _ZH_PUB_COMPLETED_DE_TASK_OFFLINE_TAIL_FULL_RE.fullmatch(tail)
    if not offline_m:
        return False
    if offline_m.group("deng_noun"):
        return True
    if (
        _ZH_PUB_COMPLETED_DE_ENTITY_VERBAL_HEAD_RE.search(task_text)
        or _has_zh_pub_completed_de_agent_predicate(
            task_m,
            allow_non_core_single_agent=False,
        )
    ):
        return False
    return True


def _is_zh_pub_temporal_adverbial_after(after: str) -> bool:
    """Match a hypothetical pre-publication directive/offline-state clause after 前/之前."""
    anchor_m = _ZH_PUB_TEMPORAL_ANCHOR_RE.match(after)
    if not anchor_m:
        return False
    body = after[anchor_m.end() :]
    core = _strip_zh_pub_trailing_wrapper(body)
    if not core:
        return True
    offset_m = _ZH_PUB_TEMPORAL_TIME_OFFSET_PREFIX_RE.match(core)
    rest = core[offset_m.end() :].strip() if offset_m else core
    if not rest:
        return True
    has_time_offset = offset_m is not None
    imp_m = _ZH_PUB_IMPERATIVE_DIRECTIVE_AFTER_RE.match(rest)
    if imp_m:
        after_action = rest[imp_m.end() :].strip()
        return _is_allowed_prospective_action_tail(
            after_action,
            is_imperative=True,
            has_time_offset=has_time_offset,
        )
    modal_m = _ZH_PUB_PROSPECTIVE_MODAL_AFTER_RE.match(rest)
    if modal_m:
        after_action = rest[modal_m.end() :].strip()
        if (
            _ZH_PUB_ACHIEVEMENT_OR_COMPLETED_PREFIX_RE.search(modal_m.group(0))
            and _has_relative_clause_direct_object_tail(after_action)
        ):
            return False
        if has_time_offset and _has_relative_clause_direct_object_tail(after_action):
            pre_de, post_de = _strip_zh_pub_trailing_wrapper(after_action).rsplit("的", 1)
            pre_de = pre_de.strip()
            post_de = post_de.strip()
            if (
                not _ZH_PUB_TIME_OFFSET_MODAL_ALLOWED_PRE_DE_RE.fullmatch(pre_de)
                or _ZH_PUB_NON_TASK_DEMONSTRATIVE_PREFIX_RE.match(post_de)
            ):
                return False
        return _is_allowed_prospective_action_tail(
            after_action,
            is_imperative=False,
            has_time_offset=has_time_offset,
        )
    seq_m = _ZH_PUB_PROSPECTIVE_SEQUENCE_AFTER_RE.match(rest)
    if seq_m:
        after_action = rest[seq_m.end() :].strip()
        if (
            _ZH_PUB_ACHIEVEMENT_OR_COMPLETED_PREFIX_RE.search(seq_m.group(0))
            and _has_relative_clause_direct_object_tail(after_action)
        ):
            return False
        if has_time_offset and _has_relative_clause_direct_object_tail(core):
            return False
        return _is_allowed_prospective_action_tail(
            after_action,
            is_imperative=False,
            has_time_offset=has_time_offset,
        )
    agent_m = _ZH_PUB_PROSPECTIVE_AGENT_AFTER_RE.match(rest)
    if agent_m:
        after_action = rest[agent_m.end() :].strip()
        if (
            _ZH_PUB_ACHIEVEMENT_OR_COMPLETED_PREFIX_RE.search(agent_m.group(0))
            and _has_relative_clause_direct_object_tail(after_action)
        ):
            return False
        if has_time_offset and _has_relative_clause_direct_object_tail(core):
            return False
        return _is_allowed_prospective_action_tail(
            after_action,
            is_imperative=False,
            has_time_offset=has_time_offset,
        )
    direct_m = _ZH_PUB_DIRECT_ACTION_AFTER_RE.match(rest)
    if direct_m:
        after_action = rest[direct_m.end() :].strip()
        if has_time_offset and _has_relative_clause_direct_object_tail(core):
            return False
        return _is_allowed_prospective_action_tail(
            after_action,
            is_imperative=False,
            has_time_offset=has_time_offset,
        )
    if _has_relative_clause_direct_object_tail(core):
        return False
    past_m = _ZH_PUB_PAST_OR_LIMITED_ACTION_AFTER_RE.match(rest)
    if past_m:
        if _ZH_PUB_PAST_COMPLETED_PREFIX_RE.match(rest):
            after_past = rest[past_m.end() :].strip()
            if "的" in after_past:
                _, post_de = after_past.rsplit("的", 1)
                if _ZH_PUB_NOTICE_TITLE_SUFFIX_RE.search(post_de.strip()):
                    return False
        return True
    if _ZH_PUB_NEGATOR_STATE_AFTER_RE.match(rest):
        return True
    if _ZH_PUB_SUBJECT_LED_STATE_AFTER_RE.match(rest):
        return True
    if rest.startswith("完成"):
        post_done = re.sub(r"^完成(?:[ \t]*了)?[ \t]*", "", rest)
        if post_done and _is_zh_pub_prepub_task_after("前" + post_done):
            return True
    return False


def _is_zh_pub_temporal_modifier(matched: str, after: str, before: str = "") -> bool:
    has_before_direct_affirm = bool(_ZH_PUB_BEFORE_DIRECT_AFFIRM_LEAD_RE.search(before))
    has_matched_direct_affirm = bool(_ZH_PUB_DIRECT_AFFIRM_PREFIX_MARKER_RE.search(matched))
    is_hypothetical_temporal_prefix = bool(
        (
            _ZH_PUB_TEMPORAL_FORMAL_PREFIX_RE.match(matched)
            and not has_matched_direct_affirm
            and not has_before_direct_affirm
        )
        or (
            _ZH_PUB_TEMPORAL_BARE_COMPLETED_PREFIX_RE.match(matched)
            and not has_matched_direct_affirm
            and not has_before_direct_affirm
        )
        or (
            _ZH_PUB_TEMPORAL_POST_STATE_RE.match(matched)
            and not has_before_direct_affirm
        )
    )
    if is_hypothetical_temporal_prefix:
        if _is_zh_pub_prepub_task_after(after) or _is_zh_pub_temporal_adverbial_after(after):
            return True
    if _ZH_PUB_TEMPORAL_COMPLETED_PREFIX_RE.search(matched):
        return _is_zh_pub_prepub_task_after(after) or _is_zh_pub_completed_task_de_after(
            after, before, matched
        )
    return False


def _has_publication_or_playable_claim(norm_text: str) -> bool:
    if PUBLICATION_FIXED_TEXT_RE.search(norm_text):
        return True
    for clause in PUBLICATION_CLAUSE_SPLIT_RE.split(norm_text):
        clause = clause.strip()
        if not clause:
            continue
        for m in ZH_PUB_AFFIRM_RE.finditer(clause):
            before = clause[: m.start()]
            after = clause[m.end() :]
            if ZH_PUB_NEGATION_BEFORE_RE.search(before):
                continue
            if _ZH_PUB_PREVIEW_DISCLAIMER_BEFORE_RE.search(before):
                continue
            if ZH_PUB_NEGATION_AFTER_RE.search(after):
                continue
            if _is_zh_pub_temporal_modifier(m.group(0), after, before):
                continue
            return True
        for m in EN_PUB_AFFIRM_RE.finditer(clause):
            before = clause[: m.start()]
            if EN_PUB_NEGATION_BEFORE_RE.search(before):
                continue
            return True
    return False


def _extract_dim3d_claims(norm_text: str) -> list[dict[str, Any]]:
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
                "is_cm_unit": raw_unit in {None, "cm", "厘米"},
                "is_quarantined_competitor": dims == QUARANTINED_CN_COMPETITOR_DIMS,
            }
        )
    return claims


def _extract_drawer_count_claims(norm_text: str) -> list[dict[str, Any]]:
    claims: list[dict[str, Any]] = []
    for m in DRAWER_COUNT_CLAIM_RE.finditer(norm_text):
        raw_num = m.group(1)
        parsed_val = _parse_claim_number(raw_num)
        claims.append(
            {
                "raw": m.group(0),
                "raw_num": raw_num,
                "value": parsed_val,
                "is_quarantined_competitor": parsed_val == QUARANTINED_CN_COMPETITOR_DRAWERS,
            }
        )
    return claims


def _extract_pack_count_claims(norm_text: str) -> list[dict[str, Any]]:
    claims: list[dict[str, Any]] = []
    for m in PACK_COUNT_CLAIM_RE.finditer(norm_text):
        token = m.group(1) or m.group(2)
        claims.append(
            {
                "raw": m.group(0),
                "raw_num": token,
                "has_numeric": token is not None,
                "value": _parse_claim_number(token) if token is not None else 1,
            }
        )
    return claims


def _check_ph_leakage_in_string(diags: list[dict[str, str]], path: str, text: str) -> None:
    norm = _normalize_claim_text(text)
    if PH_LEAK_SITE_RE.search(norm):
        _add_diag(diags, "site", path, f"PH/TikTok/COD site leakage forbidden in CN fixture: {text!r}")
    if PH_LEAK_LOCALE_RE.search(norm):
        _add_diag(diags, "locale", path, f"PH/foreign locale or market leakage forbidden in CN fixture: {text!r}")
    if PH_LEAK_UNIT_RE.search(norm):
        _add_diag(diags, "unit", path, f"PH currency/unit leakage forbidden in CN fixture: {text!r}")
    if PH_LEAK_IDENTITY_RE.search(norm):
        _add_diag(diags, "identity", path, f"PH identity/SKU/product leakage forbidden in CN fixture: {text!r}")


def _check_fact_value_fidelity(
    diags: list[dict[str, str]],
    path: str,
    text: str,
    approved_fact_values: dict[str, Any] | None,
) -> None:
    if not approved_fact_values:
        return
    norm = _normalize_claim_text(text)

    exp_weight = approved_fact_values.get("SF-CN-05")
    for wclaim in _extract_weight_claims(norm):
        if not wclaim["is_gram_unit"]:
            _add_diag(
                diags,
                "unit",
                path,
                f"unapproved weight unit {wclaim['unit']!r} in {wclaim['raw']!r}; expected 'g'",
            )
        if wclaim["is_quarantined_competitor"]:
            _add_diag(
                diags,
                "identity",
                path,
                f"quarantined CN competitor weight {wclaim['raw']!r} leaked",
            )
        elif _is_exact_int(exp_weight) and wclaim["value"] != exp_weight:
            _add_diag(
                diags,
                "fact_mismatch",
                path,
                f"weight claim {wclaim['raw']!r} does not match approved SF-CN-05 value {exp_weight} g",
            )
        elif _is_exact_int(exp_weight) and not wclaim["is_valid_packaged_weight"]:
            _add_diag(
                diags,
                "fact_mismatch",
                path,
                f"weight claim {wclaim['raw']!r} must be explicitly qualified as packaged weight (包装重量{exp_weight} g) per SF-CN-05, not product-only or unqualified box weight",
            )

    exp_dims = approved_fact_values.get("SF-CN-04")
    for dclaim in _extract_dim3d_claims(norm):
        if not dclaim["is_cm_unit"]:
            _add_diag(
                diags,
                "unit",
                path,
                f"unapproved dimension unit {dclaim['unit']!r} in {dclaim['raw']!r}; expected 'cm'",
            )
        if dclaim["is_quarantined_competitor"]:
            _add_diag(
                diags,
                "identity",
                path,
                f"quarantined CN competitor dimensions {dclaim['raw']!r} leaked",
            )
        elif isinstance(exp_dims, list) and dclaim["dims"] != exp_dims:
            _add_diag(
                diags,
                "fact_mismatch",
                path,
                f"dimensions claim {dclaim['raw']!r} does not match approved SF-CN-04 value {exp_dims} cm",
            )

    exp_drawers = approved_fact_values.get("SF-CN-03")
    for drclaim in _extract_drawer_count_claims(norm):
        if drclaim["is_quarantined_competitor"]:
            _add_diag(
                diags,
                "identity",
                path,
                f"quarantined CN competitor drawer count {drclaim['raw']!r} leaked",
            )
        elif _is_exact_int(exp_drawers) and drclaim["value"] != exp_drawers:
            _add_diag(
                diags,
                "fact_mismatch",
                path,
                f"drawer count {drclaim['raw']!r} does not match approved SF-CN-03 value {exp_drawers}层",
            )

    exp_pack = approved_fact_values.get("SF-CN-02")
    for pclaim in _extract_pack_count_claims(norm):
        if pclaim["has_numeric"] and _is_exact_int(exp_pack) and pclaim["value"] != exp_pack:
            _add_diag(
                diags,
                "fact_mismatch",
                path,
                f"pack count {pclaim['raw']!r} does not match approved SF-CN-02 value {exp_pack}件",
            )

    if approved_fact_values.get("SF-CN-07") == "无品牌" and BRANDED_CLAIM_RE.search(norm):
        _add_diag(
            diags,
            "fact_mismatch",
            path,
            f"branded claim contradicts approved SF-CN-07 brand_status='无品牌': {text!r}",
        )
    if approved_fact_values.get("SF-CN-06") == "聚丙烯塑料" and WRONG_MATERIAL_RE.search(norm):
        _add_diag(
            diags,
            "fact_mismatch",
            path,
            f"material claim contradicts approved SF-CN-06 material_type='聚丙烯塑料': {text!r}",
        )
    if INLINE_CNY_PRICE_RE.search(norm):
        _add_diag(
            diags,
            "fact_mismatch",
            path,
            f"unverified inline CNY price claim forbidden in copy/detail text: {text!r}",
        )


def _scan_zh_cn_text(
    diags: list[dict[str, str]],
    path: str,
    text: Any,
    approved_fact_values: dict[str, Any] | None = None,
) -> None:
    if not _is_non_empty_str(text):
        _add_diag(diags, "schema_error", path, "zh-CN copy must be non-empty")
        return
    norm = _normalize_claim_text(text)
    if EXTERNAL_URL_RE.search(norm):
        _add_diag(diags, "external_url", path, f"external URL forbidden: {text!r}")
    if not _has_cjk(text):
        _add_diag(diags, "locale", path, f"zh-CN copy must contain Chinese (CJK) text: {text!r}")
    if text in ALLOWED_CHROME_EXACT or CHROME_LEAK_RE.search(norm):
        _add_diag(diags, "locale", path, f"app chrome text leaked into zh-CN seller copy: {text!r}")
    _check_ph_leakage_in_string(diags, path, text)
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
    if _has_publication_or_playable_claim(norm):
        _add_diag(diags, "publication", path, f"playable/live/publication claim forbidden: {text!r}")
    if COMPETITOR_RANKING_REVIEW_RE.search(norm):
        _add_diag(diags, "identity", path, f"competitor ranking/review claim forbidden: {text!r}")
    folded = norm.casefold()
    for literal in QUARANTINED_CN_COMPETITOR_LITERALS:
        if literal.casefold() in folded:
            _add_diag(diags, "identity", path, f"quarantined CN competitor literal leaked: {literal!r}")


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
                    _add_diag(
                        diags,
                        "missing_ref",
                        f"{path}.seller_source_refs",
                        f"missing source_ref {needed!r} for {fid}",
                    )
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
                triggered_fids.append("SF-CN-02")
            if any(not dr["is_quarantined_competitor"] for dr in _extract_drawer_count_claims(norm_val)):
                triggered_fids.append("SF-CN-03")
            if any(not dc["is_quarantined_competitor"] for dc in _extract_dim3d_claims(norm_val)):
                triggered_fids.append("SF-CN-04")
            if any(not wc["is_quarantined_competitor"] for wc in _extract_weight_claims(norm_val)):
                triggered_fids.append("SF-CN-05")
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


def validate_cn_fixture(doc: Any) -> list[dict[str, str]]:
    """Validate M3A CN/Douyin fixture end to end. Returns list of {code, path, detail}."""
    diags: list[dict[str, str]] = []
    if not isinstance(doc, dict):
        _add_diag(diags, "schema_error", "$", "document root must be a JSON object")
        return diags

    # 0. Reject floats, external URLs, and PH leakage across entire document.
    try:
        _reject_floats(doc)
    except ValueError as exc:
        _add_diag(diags, "schema_error", "$", str(exc))
    for p_str, val in _walk_strings(doc, "$"):
        if EXTERNAL_URL_RE.search(val):
            _add_diag(diags, "external_url", p_str, f"external URL forbidden: {val!r}")
        _check_ph_leakage_in_string(diags, p_str, val)

    # 1. Top-level metadata, plan pin, and canonical digest.
    if doc.get("schema_version") != "m3a-copy-cn-fixture-v1":
        _add_diag(diags, "schema_error", "$.schema_version", "unexpected schema_version")
    if doc.get("matrix_format_version") != "m3a-copy-matrix-v1":
        _add_diag(diags, "schema_error", "$.matrix_format_version", "unexpected matrix_format_version")
    if doc.get("slice_id") != "M3A-copy-cn" or doc.get("wave") != "A2" or doc.get("checkpoint") != "M3A":
        _add_diag(diags, "schema_error", "$.slice_id", "slice_id/wave/checkpoint mismatch")
    if doc.get("plan_sha256") != PLAN_SHA256:
        _add_diag(diags, "upstream_pin_mismatch", "$.plan_sha256", "plan_sha256 mismatch")
    if doc.get("owner") != "Art Director" or not _exact_json_equal(
        doc.get("delegation"),
        {"direct_owner_only": True, "assistants_assigned": []},
    ):
        _add_diag(diags, "schema_error", "$.delegation", "must be direct Art Director only with zero assistants")
    if "upstream_pins" in doc:
        _add_diag(diags, "site", "$.upstream_pins", "CN fixture must not carry hidden PH upstream_pins")

    expected_top_digest = _safe_semantic_sha256(doc, exclude_key="canonical_payload_sha256")
    if expected_top_digest is None or doc.get("canonical_payload_sha256") != expected_top_digest:
        _add_diag(
            diags,
            "digest_mismatch",
            "$.canonical_payload_sha256",
            f"expected {expected_top_digest}, got {doc.get('canonical_payload_sha256')!r}",
        )

    # 2. Site profile & locale checks (CN/Douyin, zh-CN, CNY_fen, Asia/Shanghai, +08:00).
    if (
        doc.get("line") != "CN/Douyin"
        or doc.get("platform") != "douyin"
        or doc.get("site") != "CN"
        or doc.get("currency") != "CNY"
        or doc.get("currency_minor_unit") != "CNY_fen"
        or doc.get("timezone") != "Asia/Shanghai"
        or doc.get("timestamp_offset") != "+08:00"
    ):
        _add_diag(diags, "site", "$.site", "CN/Douyin site/platform/currency/timezone mismatch")
    if doc.get("locale") != "zh-CN" or doc.get("secondary_locale_review_pending") is not None:
        _add_diag(diags, "locale", "$.locale", "locale must be zh-CN with secondary_locale_review_pending=null")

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
            _add_diag(
                diags,
                "stale_source",
                "$.observed_at",
                "timestamp ordering observed_at <= cutoff_at <= recorded_at < valid_until violated",
            )

    # 3. Case pin & strict identity separation (CN seller vs observed competitor).
    raw_case_pin = doc.get("case_pin")
    case_pin = raw_case_pin if isinstance(raw_case_pin, dict) else {}
    expected_seller_identity = {
        "workspace_id": "WS-CN-SYN-001",
        "site": "CN",
        "seller_shop": "CN-SELLER-SHOP-SYN-01",
        "product_id": "CN-SYN-PRODUCT-001",
        "sku_id": "CN-SYN-SKU-001",
        "sku_revision": 1,
    }
    expected_research_identity = {
        "site": "CN",
        "observed_shop": "CN-COMP-SHOP-OBS-01",
        "product_id": "CN-COMP-PROD-8101",
        "sku_id": "CN-COMP-SKU-8101-A",
    }
    if (
        not isinstance(raw_case_pin, dict)
        or case_pin.get("loop_product_id") != "LOOP-CN-DRAWER-BOX-001"
        or case_pin.get("category_id") != "HOME_STORAGE"
        or case_pin.get("template_id") != "CN-DRAWER-BOX"
    ):
        _add_diag(diags, "identity", "$.case_pin", "loop_product_id/category_id/template_id mismatch")
    if not _exact_json_equal(case_pin.get("seller_identity"), expected_seller_identity):
        _add_diag(diags, "identity", "$.case_pin.seller_identity", "CN seller_identity mismatch or swapped")
    if not _exact_json_equal(case_pin.get("research_identity"), expected_research_identity):
        _add_diag(diags, "identity", "$.case_pin.research_identity", "CN research_identity mismatch")

    id_map = case_pin.get("identity_mapping")
    if (
        not isinstance(id_map, dict)
        or id_map.get("mapping_id") != "MAP-CN-DRAWER-BOX-R1"
        or not _is_exact_int(id_map.get("mapping_revision"))
        or id_map.get("mapping_revision") != 1
        or id_map.get("match_class") != "EXACT_SKU"
        or id_map.get("quote_match_class") != "A_SYNTHETIC_EXACT_SKU"
        or id_map.get("source_ref") != "SYN-CN-SELLER-MAP-001"
        or id_map.get("competitor_fields_copied_into_seller_record") is not False
    ):
        _add_diag(diags, "identity", "$.case_pin.identity_mapping", "identity_mapping pin mismatch")
    if isinstance(id_map, dict) and t_cut is not None and t_rec is not None:
        m_obs_raw = id_map.get("observed_at")
        m_val_raw = id_map.get("valid_until")
        if not (_is_valid_offset_timestamp(m_obs_raw) and _is_valid_offset_timestamp(m_val_raw)):
            _add_diag(diags, "stale_source", "$.case_pin.identity_mapping", "identity_mapping requires valid +08:00 timestamps")
        else:
            m_obs = datetime.fromisoformat(m_obs_raw)
            m_val = datetime.fromisoformat(m_val_raw)
            if not (m_obs <= t_cut and m_obs <= t_rec and t_cut < m_val and t_rec < m_val):
                _add_diag(
                    diags,
                    "stale_source",
                    "$.case_pin.identity_mapping.valid_until",
                    "identity_mapping expired or invalid at fixture cutoff_at/recorded_at",
                )

    raw_site_profile = case_pin.get("site_profile")
    site_profile = raw_site_profile if isinstance(raw_site_profile, dict) else {}
    if (
        not isinstance(raw_site_profile, dict)
        or site_profile.get("line") != "CN/Douyin"
        or site_profile.get("platform") != "douyin"
        or site_profile.get("site") != "CN"
        or site_profile.get("currency") != "CNY"
        or site_profile.get("currency_minor_unit") != "CNY_fen"
        or site_profile.get("timezone") != "Asia/Shanghai"
        or site_profile.get("rate_gate") != "refund_profit_erosion"
        or site_profile.get("settlement_rule") != "settled_net"
        or site_profile.get("establishes_eligibility") is not False
        or not _exact_json_equal(
            site_profile.get("channel_ids"),
            {
                "product": "qianchuan_product",
                "short_video": "qianchuan_multiplication",
                "live": ["qianchuan_live"],
            },
        )
    ):
        _add_diag(diags, "site", "$.case_pin.site_profile", "CN/Douyin site_profile mismatch")
    if site_profile.get("seller_copy_locale") != "zh-CN" or site_profile.get("pending_review_locale") is not None:
        _add_diag(diags, "locale", "$.case_pin.site_profile", "site_profile locale must be zh-CN / null")

    # 4. Governance, simulation, publication, commercial, native, and HS-01..HS-08 release gates.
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
    for top_false_flag in (
        "execution_authorized",
        "full_cn_five_action_ui_accepted",
        "listing_publish_allowed",
        "generation_verified",
    ):
        if doc.get(top_false_flag) is not False:
            _add_diag(diags, "publication", f"$.{top_false_flag}", f"{top_false_flag} must remain false")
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

    # 5. Allowed units, CN seller sources (strict shape & validity), and seller facts.
    raw_allowed_units = doc.get("allowed_units")
    allowed_units = raw_allowed_units if isinstance(raw_allowed_units, list) else []
    if not _exact_json_equal(raw_allowed_units, EXPECTED_ALLOWED_UNITS):
        _add_diag(diags, "unit", "$.allowed_units", "allowed_units mismatch")

    raw_seller_sources = doc.get("seller_sources")
    seller_sources = raw_seller_sources if isinstance(raw_seller_sources, dict) else {}
    stale_sources: set[str] = set()
    source_covered_fields: dict[str, set[str]] = {}
    if not isinstance(raw_seller_sources, dict) or set(seller_sources.keys()) != set(EXPECTED_SELLER_SOURCES.keys()):
        _add_diag(diags, "missing_ref", "$.seller_sources", "missing or unexpected CN seller source references")
    else:
        for sref, exp_meta in EXPECTED_SELLER_SOURCES.items():
            meta = seller_sources[sref]
            spath = f"$.seller_sources.{sref}"
            if not isinstance(meta, dict):
                _add_diag(diags, "identity", spath, "source metadata must be an object")
                continue
            if meta.get("owner_identity") != "seller_identity":
                _add_diag(diags, "identity", spath, "source must belong to seller_identity")
            if set(meta.keys()) != exp_meta["expected_keys"]:
                extra_k = sorted(set(meta.keys()) - exp_meta["expected_keys"])
                miss_k = sorted(exp_meta["expected_keys"] - set(meta.keys()))
                _add_diag(
                    diags,
                    "schema_error",
                    spath,
                    f"{sref} metadata key shape drifted (extra={extra_k}, missing={miss_k})",
                )
            if meta.get("source_kind") != exp_meta["source_kind"] or meta.get("origin") != exp_meta["origin"]:
                _add_diag(diags, "schema_error", spath, f"{sref} source_kind/origin mismatch")
            if sref == "SYN-CN-SELLER-PRICE-001":
                if meta.get("currency") != "CNY" or meta.get("unit") != "CNY_fen":
                    _add_diag(diags, "unit", spath, "price source must pin currency=CNY and unit=CNY_fen")
                if not _is_exact_int(meta.get("reference_amount_minor")) or meta.get("reference_amount_minor") != 2990:
                    _add_diag(diags, "schema_error", f"{spath}.reference_amount_minor", "reference_amount_minor must equal exact int 2990")
            raw_fields = meta.get("fields_covered")
            if not isinstance(raw_fields, list) or not raw_fields or not all(_is_non_empty_str(f) for f in raw_fields):
                _add_diag(diags, "missing_ref", f"{spath}.fields_covered", "fields_covered must be a non-empty list of strings")
                source_covered_fields[sref] = set()
            else:
                source_covered_fields[sref] = set(raw_fields)
                if not _exact_json_equal(raw_fields, exp_meta["fields_covered"]):
                    _add_diag(diags, "missing_ref", f"{spath}.fields_covered", f"{sref} fields_covered drifted from approved CN source schema")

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
                        f"{sref} expired or not valid at fixture cutoff_at/recorded_at",
                    )

    approved_fact_values = {fid: spec[1] for fid, spec in EXPECTED_SELLER_FACTS.items()}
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
            if fid in facts_by_id:
                _add_diag(diags, "schema_error", fpath, f"duplicate fact_id: {fid!r}")
            facts_by_id[fid] = fact
            if fid not in EXPECTED_SELLER_FACTS:
                _add_diag(diags, "missing_ref", fpath, f"unapproved seller fact id: {fid!r}")
                continue
            exp_field, exp_val, exp_unit, exp_sref = EXPECTED_SELLER_FACTS[fid]
            if fact.get("field") != exp_field or not _exact_json_equal(fact.get("value"), exp_val):
                _add_diag(diags, "identity", fpath, f"seller fact {fid} value/field drifted from CN seller pin")
            if fid == "SF-CN-04" and not _exact_json_equal(fact.get("axes"), EXPECTED_SF_CN_04_AXES):
                _add_diag(diags, "identity", f"{fpath}.axes", "SF-CN-04 axes drifted from CN seller pin")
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
                        f"seller fact {fid} citation rejected: source {cited_sref!r} expired/invalid",
                    )
                if exp_field not in source_covered_fields.get(cited_sref, set()):
                    _add_diag(
                        diags,
                        "missing_ref",
                        f"{fpath}.seller_source_ref",
                        f"seller fact {fid} citation rejected: source {cited_sref!r} does not cover {exp_field!r}",
                    )
            if fact.get("match_class") != "EXACT_SKU" or fact.get("permitted_for_copy") is not True:
                _add_diag(diags, "identity", fpath, f"seller fact {fid} must be EXACT_SKU and permitted_for_copy=true")
            if isinstance(fact.get("value"), str):
                _scan_zh_cn_text(diags, f"{fpath}.value", fact["value"], approved_fact_values)
    if set(facts_by_id.keys()) != set(EXPECTED_SELLER_FACTS.keys()):
        _add_diag(diags, "missing_ref", "$.seller_facts", "seller_facts set incomplete")

    # 6. Validate 2.2 Sourced Detail & Visual Specifications (for M3A-cn-listing, Plan §6.1 L158).
    dvs = doc.get("detail_and_visual_specs")
    if not isinstance(dvs, dict):
        _add_diag(diags, "missing_ref", "$.detail_and_visual_specs", "2.2 detail_and_visual_specs object required")
    else:
        if dvs.get("section_id") != "2.2" or dvs.get("consumer_slice") != "M3A-cn-listing":
            _add_diag(diags, "schema_error", "$.detail_and_visual_specs", "must pin section_id=2.2 and consumer_slice=M3A-cn-listing")
        if dvs.get("locale") != "zh-CN":
            _add_diag(diags, "locale", "$.detail_and_visual_specs.locale", "2.2 locale must be zh-CN")
        if dvs.get("basis") != "planned_fixture" or dvs.get("synthetic_material") is not True:
            _add_diag(diags, "simulation", "$.detail_and_visual_specs", "2.2 must pin planned_fixture and synthetic_material=true")
        for flag in ("full_cn_five_action_ui_accepted", "listing_publish_allowed", "generation_verified"):
            if dvs.get(flag) is not False:
                _add_diag(diags, "publication", f"$.detail_and_visual_specs.{flag}", f"2.2 {flag} must remain false")

        cards = dvs.get("detail_cards")
        if not isinstance(cards, list) or len(cards) < 3:
            _add_diag(diags, "schema_error", "$.detail_and_visual_specs.detail_cards", "must provide >=3 sourced detail_cards")
        else:
            seen_card_ids: set[str] = set()
            for idx, card in enumerate(cards):
                cpath = f"$.detail_and_visual_specs.detail_cards[{idx}]"
                if not isinstance(card, dict) or not _is_non_empty_str(card.get("card_id")):
                    _add_diag(diags, "schema_error", cpath, "invalid detail card")
                    continue
                cid = card["card_id"]
                if cid in seen_card_ids:
                    _add_diag(diags, "schema_error", cpath, f"duplicate card_id: {cid!r}")
                seen_card_ids.add(cid)
                if not _is_exact_int(card.get("order")) or card.get("order") != idx + 1:
                    _add_diag(diags, "schema_error", f"{cpath}.order", "detail card order must be sequential 1..N")
                if not _is_non_empty_str(card.get("role")):
                    _add_diag(diags, "schema_error", f"{cpath}.role", "detail card role must be non-empty")
                for tkey in ("title", "body"):
                    _scan_zh_cn_text(diags, f"{cpath}.{tkey}", card.get(tkey), approved_fact_values)
                _validate_fact_and_source_refs(
                    diags,
                    cpath,
                    card.get("fact_ids"),
                    card.get("seller_source_refs"),
                    card.get("units"),
                    facts_by_id,
                    seller_sources,
                    allowed_units,
                    stale_sources=stale_sources,
                    source_covered_fields=source_covered_fields,
                    texts={"title": card.get("title"), "body": card.get("body")},
                )
                if not isinstance(card.get("seller_source_refs"), list) or "SYN-CN-SELLER-DETAIL-001" not in card["seller_source_refs"]:
                    _add_diag(diags, "missing_ref", f"{cpath}.seller_source_refs", "detail card must cite SYN-CN-SELLER-DETAIL-001")

        vspecs = dvs.get("visual_specs")
        if not isinstance(vspecs, list) or len(vspecs) < 3:
            _add_diag(diags, "schema_error", "$.detail_and_visual_specs.visual_specs", "must provide >=3 sourced visual_specs")
        else:
            seen_slot_ids: set[str] = set()
            for idx, vs in enumerate(vspecs):
                vpath = f"$.detail_and_visual_specs.visual_specs[{idx}]"
                if not isinstance(vs, dict) or not _is_non_empty_str(vs.get("slot_id")):
                    _add_diag(diags, "schema_error", vpath, "invalid visual spec")
                    continue
                sid = vs["slot_id"]
                if sid in seen_slot_ids:
                    _add_diag(diags, "schema_error", vpath, f"duplicate slot_id: {sid!r}")
                seen_slot_ids.add(sid)
                if not _is_exact_int(vs.get("order")) or vs.get("order") != idx + 1:
                    _add_diag(diags, "schema_error", f"{vpath}.order", "visual spec order must be sequential 1..N")
                if not _is_non_empty_str(vs.get("role")):
                    _add_diag(diags, "schema_error", f"{vpath}.role", "visual spec role must be non-empty")
                ar = vs.get("aspect_ratio")
                ar_map = {"1:1": (1, 1), "3:4": (3, 4), "4:3": (4, 3), "9:16": (9, 16), "16:9": (16, 9)}
                if (
                    not _is_exact_int(vs.get("width_px"))
                    or vs["width_px"] <= 0
                    or not _is_exact_int(vs.get("height_px"))
                    or vs["height_px"] <= 0
                    or not _is_exact_int(vs.get("safe_area_pct"))
                    or not (5 <= vs["safe_area_pct"] <= 30)
                    or not isinstance(ar, str)
                    or ar not in ar_map
                    or vs["width_px"] * ar_map[ar][1] != vs["height_px"] * ar_map[ar][0]
                ):
                    _add_diag(diags, "schema_error", vpath, "visual spec dimensions/aspect_ratio/safe_area_pct invalid")
                if vs.get("media_generated") is not False or vs.get("generation_verified") is not False:
                    _add_diag(diags, "publication", vpath, "visual spec media_generated and generation_verified must remain false")
                for tkey in ("visual_brief", "overlay_text"):
                    _scan_zh_cn_text(diags, f"{vpath}.{tkey}", vs.get(tkey), approved_fact_values)
                _validate_fact_and_source_refs(
                    diags,
                    vpath,
                    vs.get("fact_ids"),
                    vs.get("seller_source_refs"),
                    vs.get("units"),
                    facts_by_id,
                    seller_sources,
                    allowed_units,
                    stale_sources=stale_sources,
                    source_covered_fields=source_covered_fields,
                    texts={"visual_brief": vs.get("visual_brief"), "overlay_text": vs.get("overlay_text")},
                )
                if not isinstance(vs.get("seller_source_refs"), list) or "SYN-CN-SELLER-DETAIL-001" not in vs["seller_source_refs"]:
                    _add_diag(diags, "missing_ref", f"{vpath}.seller_source_refs", "visual spec must cite SYN-CN-SELLER-DETAIL-001")
                if not isinstance(vs.get("units"), list) or "px" not in vs["units"]:
                    _add_diag(diags, "unit", f"{vpath}.units", "visual spec must declare unit 'px'")

        expected_spec_sha = _safe_semantic_sha256(dvs, exclude_key="spec_sha256")
        if expected_spec_sha is None or dvs.get("spec_sha256") != expected_spec_sha:
            _add_diag(diags, "digest_mismatch", "$.detail_and_visual_specs.spec_sha256", "spec_sha256 mismatch")

    # 7. Unknown boundaries (never null -> 0 or affirmative promise; strict zh-CN display_text allowlist).
    unknowns = doc.get("unknown_boundaries")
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
                or ub.get("release_gate_ref") != EXPECTED_UNKNOWN_RELEASE_GATES[ukey]
            ):
                _add_diag(diags, "unknown", upath, f"unknown boundary {ukey} must stay status=unknown with null value and pinned HS gate")
            if isinstance(ub, dict):
                expected_dtext = EXPECTED_UNKNOWN_DISPLAY_TEXT[ukey]
                dtext = ub.get("display_text")
                if not _is_non_empty_str(dtext):
                    _add_diag(diags, "unknown", f"{upath}.display_text", f"unknown boundary {ukey} display_text must be non-empty")
                elif dtext != expected_dtext:
                    _add_diag(
                        diags,
                        "unknown",
                        f"{upath}.display_text",
                        f"unknown boundary {ukey} display_text must match approved neutral wording {expected_dtext!r}",
                    )
                    _scan_zh_cn_text(diags, f"{upath}.display_text", dtext, approved_fact_values)

    # 8. Explicit separation of Chinese app chrome paths vs zh-CN seller/detail/script/outcome text (§6.5 L238).
    sep = doc.get("chrome_vs_copy_separation")
    ui_chrome = doc.get("ui_chrome")
    if (
        not isinstance(sep, dict)
        or sep.get("chrome_leak_into_seller_copy_allowed") is not False
        or sep.get("disjoint_paths_verified") is not True
        or not _exact_json_equal(sep.get("chinese_app_chrome_field_paths"), EXPECTED_CHROME_FIELD_PATHS)
        or not _exact_json_equal(sep.get("zh_cn_seller_detail_and_script_field_paths"), EXPECTED_ZH_CN_COPY_FIELD_PATHS)
    ):
        _add_diag(diags, "locale", "$.chrome_vs_copy_separation", "chrome vs zh-CN seller copy separation contract invalid")
    elif isinstance(sep.get("chinese_app_chrome_field_paths"), list) and isinstance(
        sep.get("zh_cn_seller_detail_and_script_field_paths"), list
    ):
        overlap = set(sep["chinese_app_chrome_field_paths"]) & set(sep["zh_cn_seller_detail_and_script_field_paths"])
        if overlap:
            _add_diag(diags, "locale", "$.chrome_vs_copy_separation", f"overlapping chrome and seller copy paths: {sorted(overlap)!r}")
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
        if pkg.get("version_id") != ver or pkg.get("package_id") != f"PKG-CN-DRAWER-{ver}":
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
        if pkg.get("site") != "CN" or pkg.get("platform") != "douyin":
            _add_diag(diags, "site", ppath, "package site/platform must be CN/douyin")
        if pkg.get("locale") != "zh-CN":
            _add_diag(diags, "locale", f"{ppath}.locale", "package locale must be zh-CN")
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
                if hook.get("locale") != "zh-CN":
                    _add_diag(diags, "locale", f"{hpath}.locale", "hook locale must be zh-CN")
                if hook.get("category") != "hook":
                    _add_diag(diags, "hook_attribution", f"{hpath}.category", "hook candidate category must be 'hook'")
                if hook.get("match_class") != "EXACT_SKU":
                    _add_diag(diags, "identity", f"{hpath}.match_class", "hook match_class must be EXACT_SKU")
                for tkey in ("spoken_line", "caption", "visual_direction"):
                    _scan_zh_cn_text(diags, f"{hpath}.{tkey}", hook.get(tkey), approved_fact_values)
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
                if not _is_exact_bool(binds):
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
                                _scan_zh_cn_text(diags, ep, eval_str, approved_fact_values)
                else:
                    for tkey in ("spoken_line", "caption", "visual_direction"):
                        _scan_zh_cn_text(diags, f"{spath}.{tkey}", shot.get(tkey), approved_fact_values)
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
    if not isinstance(obs_sets, dict) or set(obs_sets.keys()) != {"OBS-CN-V1-01", "OBS-CN-V2-01"}:
        _add_diag(diags, "observation_bounds", "$.observation_sets", "must contain exactly OBS-CN-V1-01 and OBS-CN-V2-01")
    else:
        offsets_by_obs: dict[str, list[int]] = {}
        basis_by_obs: dict[str, Any] = {}
        for oid, expected_ver in (("OBS-CN-V1-01", "V1"), ("OBS-CN-V2-01", "V2")):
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
            elif sb.get("site") != "CN" or sb.get("platform") != "douyin":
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

        if not _exact_json_equal(offsets_by_obs.get("OBS-CN-V1-01"), offsets_by_obs.get("OBS-CN-V2-01")):
            _add_diag(diags, "observation_bounds", "$.observation_sets", "V1 and V2 observation offsets must be identical")
        if not _exact_json_equal(basis_by_obs.get("OBS-CN-V1-01"), basis_by_obs.get("OBS-CN-V2-01")):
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
            v1_obs = obs_sets.get("OBS-CN-V1-01") if isinstance(obs_sets, dict) else None
            if (
                obs_id != "OBS-CN-V1-01"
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
                elif not (_is_exact_int(fms) and _is_exact_int(tms)) or not (shot_fms <= fms < tms <= shot_tms):
                    _add_diag(
                        diags,
                        "timing",
                        fpath,
                        f"factor interval [{fms!r}, {tms!r}) must be nonempty inside shot {shot_id} [{shot_fms}, {shot_tms}]",
                    )
            for tkey in ("observation_note", "signal", "limitation"):
                _scan_zh_cn_text(diags, f"{fpath}.{tkey}", fac.get(tkey), approved_fact_values)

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
                    raw_off = float(m_pt.group(1))
                    off_unit = m_pt.group(2).casefold()
                    claimed_val = int(m_pt.group(3))
                    raw_field = m_pt.group(4)
                    claimed_off = int(round(raw_off)) if off_unit in {"ms", "毫秒"} else int(round(raw_off * 1000))
                    claimed_field = "viewers" if "观看" in raw_field else "retained"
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
                            f"V1离线仿真留存曲线在开场镜头{shot_id}区间内，"
                            f"从{start_pt['offset_ms']} ms的{start_pt['viewers']}观看人数"
                            f"降至{end_pt['offset_ms']} ms的{end_pt['retained']}留存人数。"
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
        _scan_zh_cn_text(
            diags,
            "$.packages.V2.revision_lineage.rationale",
            lineage.get("rationale"),
            approved_fact_values,
        )

    return diags


def _non_hook_shots(pkg: dict[str, Any]) -> list[dict[str, Any]]:
    shots = pkg.get("storyboard", {}).get("shots", [])
    return [s for s in shots if isinstance(s, dict) and s.get("binds_selected_hook") is not True]


def _find_shot_with_text(pkg: dict[str, Any], field: str, needle: str) -> dict[str, Any] | None:
    for shot in _non_hook_shots(pkg):
        val = shot.get(field)
        if isinstance(val, str) and needle in val:
            return shot
    return None


def _find_shot_without_fact_and_unit(
    pkg: dict[str, Any], fact_id: str, unit: str
) -> dict[str, Any] | None:
    for shot in _non_hook_shots(pkg):
        fids = shot.get("fact_ids")
        units = shot.get("units")
        if isinstance(fids, list) and isinstance(units, list) and fact_id not in fids and unit not in units:
            return shot
    return None


def _find_detail_card(
    doc: dict[str, Any],
    *,
    with_fact: str | None = None,
    text_field: str | None = None,
    needle: str | None = None,
    prefer_id: str | None = None,
) -> dict[str, Any] | None:
    cards = doc.get("detail_and_visual_specs", {}).get("detail_cards", [])
    if not isinstance(cards, list) or not cards:
        return None
    if prefer_id is not None:
        for card in cards:
            if isinstance(card, dict) and card.get("card_id") == prefer_id:
                return card
        return cards[-1] if isinstance(cards[-1], dict) else None
    for card in cards:
        if not isinstance(card, dict):
            continue
        if with_fact is not None:
            fids = card.get("fact_ids")
            if not isinstance(fids, list) or with_fact not in fids:
                continue
        if text_field is not None and needle is not None:
            val = card.get(text_field)
            if not isinstance(val, str) or needle not in val:
                continue
        return card
    return None


def _find_visual_spec_with_text(doc: dict[str, Any], field: str, needle: str) -> dict[str, Any] | None:
    vspecs = doc.get("detail_and_visual_specs", {}).get("visual_specs", [])
    for vs in vspecs:
        if isinstance(vs, dict) and isinstance(vs.get(field), str) and needle in vs[field]:
            return vs
    return None


def _find_hook_with_text(pkg: dict[str, Any], field: str, needle: str) -> dict[str, Any] | None:
    for hook in pkg.get("hook_candidates", []):
        if isinstance(hook, dict) and isinstance(hook.get(field), str) and needle in hook[field]:
            return hook
    return None


def _find_obs_point_by_offset(obs: dict[str, Any], offset_ms: int) -> dict[str, Any] | None:
    for pt in obs.get("points", []):
        if isinstance(pt, dict) and pt.get("offset_ms") == offset_ms:
            return pt
    return None


def _pick_observation_bounds_point(doc: dict[str, Any]) -> dict[str, Any] | None:
    v1_shots = doc.get("packages", {}).get("V1", {}).get("storyboard", {}).get("shots", [])
    s1_from = v1_shots[0].get("from_ms") if v1_shots and isinstance(v1_shots[0], dict) else None
    s1_to = v1_shots[0].get("to_ms") if v1_shots and isinstance(v1_shots[0], dict) else None
    pts = doc.get("observation_sets", {}).get("OBS-CN-V1-01", {}).get("points", [])
    if not isinstance(pts, list) or len(pts) < 2:
        return None
    for pt in pts:
        if isinstance(pt, dict) and pt.get("offset_ms") not in {s1_from, s1_to}:
            return pt
    return pts[0] if isinstance(pts[0], dict) else None


def _check_mutation_prerequisites(doc: dict[str, Any]) -> list[dict[str, str]]:
    """Validate fixture-specific prerequisites required by the seeded mutation suite."""
    diags: list[dict[str, str]] = []
    pkgs = doc.get("packages", {})
    for ver in ("V1", "V2"):
        pkg = pkgs.get(ver)
        ppath = f"$.packages.{ver}"
        if not isinstance(pkg, dict):
            _add_diag(diags, "mutation_prerequisite_unmet", ppath, f"{ver} package missing for seeded mutations")
            continue
        nh = _non_hook_shots(pkg)
        if not nh:
            _add_diag(
                diags,
                "mutation_prerequisite_unmet",
                f"{ppath}.storyboard.shots",
                "seeded mutations require at least 1 non-hook storyboard shot",
            )
        else:
            s_first = nh[0]
            if not (
                _is_exact_int(s_first.get("from_ms"))
                and _is_exact_int(s_first.get("to_ms"))
                and s_first["to_ms"] - s_first["from_ms"] >= 2
            ):
                _add_diag(
                    diags,
                    "mutation_prerequisite_unmet",
                    f"{ppath}.storyboard.shots",
                    "first non-hook shot must have duration >= 2 ms for timing/contiguity mutations",
                )
            if _find_shot_with_text(pkg, "caption", "420 g") is None:
                _add_diag(
                    diags,
                    "mutation_prerequisite_unmet",
                    f"{ppath}.storyboard.shots",
                    "seeded weight-mismatch mutations require a non-hook shot caption containing '420 g'",
                )
            if _find_shot_with_text(pkg, "caption", "26 × 18 × 12 cm") is None:
                _add_diag(
                    diags,
                    "mutation_prerequisite_unmet",
                    f"{ppath}.storyboard.shots",
                    "seeded dimension-mismatch mutations require a non-hook shot caption containing '26 × 18 × 12 cm'",
                )
            for req_fid, req_unit in (
                ("SF-CN-05", "g"),
                ("SF-CN-04", "cm"),
                ("SF-CN-03", "层"),
                ("SF-CN-02", "件"),
            ):
                if _find_shot_without_fact_and_unit(pkg, req_fid, req_unit) is None:
                    _add_diag(
                        diags,
                        "mutation_prerequisite_unmet",
                        f"{ppath}.storyboard.shots",
                        f"seeded uncited-claim mutations require a non-hook shot not citing {req_fid} / {req_unit!r}",
                    )
        hooks = pkg.get("hook_candidates", [])
        if not hooks or not isinstance(hooks[0], dict) or "SF-CN-07" not in hooks[0].get("fact_ids", []):
            _add_diag(
                diags,
                "mutation_prerequisite_unmet",
                f"{ppath}.hook_candidates[0]",
                "seeded hook citation mutation requires hook_candidates[0] to cite SF-CN-07",
            )
        if _find_hook_with_text(pkg, "spoken_line", "包装重量420 g") is None:
            _add_diag(
                diags,
                "mutation_prerequisite_unmet",
                f"{ppath}.hook_candidates",
                "seeded net-weight mutation requires a hook candidate spoken_line containing '包装重量420 g'",
            )

    if _find_detail_card(doc, with_fact="SF-CN-05") is None:
        _add_diag(
            diags,
            "mutation_prerequisite_unmet",
            "$.detail_and_visual_specs.detail_cards",
            "seeded detail-card citation mutation requires a card citing SF-CN-05",
        )
    if _find_detail_card(doc, text_field="body", needle="420 g") is None:
        _add_diag(
            diags,
            "mutation_prerequisite_unmet",
            "$.detail_and_visual_specs.detail_cards",
            "seeded detail-card weight mutation requires a card body containing '420 g'",
        )
    if _find_detail_card(doc, with_fact="SF-CN-05", text_field="body", needle="包装重量为420 g") is None:
        _add_diag(
            diags,
            "mutation_prerequisite_unmet",
            "$.detail_and_visual_specs.detail_cards",
            "seeded packaging-excluded weight mutation requires a detail card citing SF-CN-05 with body containing '包装重量为420 g'",
        )
    if _find_detail_card(doc, prefer_id="CN-DET-04") is None:
        _add_diag(
            diags,
            "mutation_prerequisite_unmet",
            "$.detail_and_visual_specs.detail_cards",
            "seeded detail-card locale/publication mutations require at least 1 detail card",
        )
    if _find_visual_spec_with_text(doc, "overlay_text", "包装重量420 g") is None:
        _add_diag(
            diags,
            "mutation_prerequisite_unmet",
            "$.detail_and_visual_specs.visual_specs",
            "seeded unqualified-weight mutation requires a visual spec overlay_text containing '包装重量420 g'",
        )
    if _find_visual_spec_with_text(doc, "visual_brief", "420 g包装重量") is None:
        _add_diag(
            diags,
            "mutation_prerequisite_unmet",
            "$.detail_and_visual_specs.visual_specs",
            "seeded visual-brief packaging-exclusion mutations require a visual spec visual_brief containing '420 g包装重量'",
        )

    v1_pkg = pkgs.get("V1")
    v1_shots = v1_pkg.get("storyboard", {}).get("shots", []) if isinstance(v1_pkg, dict) else []
    s1_to = v1_shots[0].get("to_ms") if v1_shots and isinstance(v1_shots[0], dict) else None
    v1_dur = v1_pkg.get("duration_ms") if isinstance(v1_pkg, dict) else None
    obs_sets = doc.get("observation_sets", {})
    if _pick_observation_bounds_point(doc) is None:
        _add_diag(
            diags,
            "mutation_prerequisite_unmet",
            "$.observation_sets.OBS-CN-V1-01.points",
            "seeded observation-bounds mutation requires >= 2 valid observation points in OBS-CN-V1-01",
        )
    if _is_exact_int(s1_to) and _is_exact_int(v1_dur):
        for oid in ("OBS-CN-V1-01", "OBS-CN-V2-01"):
            obs = obs_sets.get(oid) if isinstance(obs_sets, dict) else None
            pts = obs.get("points", []) if isinstance(obs, dict) else []
            idx_match = next(
                (i for i, pt in enumerate(pts) if isinstance(pt, dict) and pt.get("offset_ms") == s1_to),
                None,
            )
            if idx_match is None:
                _add_diag(
                    diags,
                    "mutation_prerequisite_unmet",
                    f"$.observation_sets.{oid}.points",
                    f"seeded observation-endpoint mutation requires a sample at S1.to_ms={s1_to}",
                )
            else:
                shifted = s1_to + 100
                next_off = pts[idx_match + 1]["offset_ms"] if idx_match + 1 < len(pts) else None
                if shifted > v1_dur or (next_off is not None and shifted >= next_off):
                    _add_diag(
                        diags,
                        "mutation_prerequisite_unmet",
                        f"$.observation_sets.{oid}.points[{idx_match}]",
                        f"seeded observation-endpoint shift ({s1_to} -> {shifted}) has insufficient headroom before next offset/duration",
                    )
    return diags


def _build_seeded_mutations() -> list[tuple[str, str | tuple[str, ...], Any]]:
    """Return distinct isolated in-memory mutations: (name, expected_code_or_codes, mutator_fn)."""

    # Common 14 Plan §6.5 L240 mutations
    def mut_missing_ref(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            d["packages"][ver]["hook_candidates"][0]["seller_source_refs"] = []

    def mut_identity(d: dict[str, Any]) -> None:
        d["case_pin"]["seller_identity"]["seller_shop"] = "CN-COMP-SHOP-OBS-01"
        for ver in ("V1", "V2"):
            d["packages"][ver]["seller_identity"]["seller_shop"] = "CN-COMP-SHOP-OBS-01"

    def mut_unit(d: dict[str, Any]) -> None:
        for fact in d["seller_facts"]:
            if fact["fact_id"] == "SF-CN-04":
                fact["unit"] = "mm"

    def mut_site(d: dict[str, Any]) -> None:
        d["site"] = "ID"
        d["case_pin"]["site_profile"]["site"] = "ID"
        for ver in ("V1", "V2"):
            d["packages"][ver]["site"] = "ID"

    def mut_locale(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            _non_hook_shots(d["packages"][ver])[0]["caption"] = "Two drawer sorting box"

    def mut_medical(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            shot = _non_hook_shots(d["packages"][ver])[0]
            shot["spoken_line"] = f"{shot['spoken_line']}医疗级抗菌材质预防疾病。"

    def mut_warranty(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            shot = _non_hook_shots(d["packages"][ver])[-1]
            shot["spoken_line"] = f"{shot['spoken_line']}支持一年质保与7天无理由退货。"

    def mut_certification(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            shot = _non_hook_shots(d["packages"][ver])[-1]
            shot["caption"] = f"{shot['caption']} · 已通过3C认证"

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

    # A-checkpoint core mutations
    def mut_hook_attribution(d: dict[str, Any]) -> None:
        v2_sha = d["packages"]["V2"]["package_sha256"]
        fac = d["viral_factors"][0]
        fac["source_version_id"] = "V2"
        fac["source_package_id"] = "PKG-CN-DRAWER-V2"
        fac["source_package_sha256"] = v2_sha

    def mut_timing(d: dict[str, Any]) -> None:
        s1_to = d["packages"]["V1"]["storyboard"]["shots"][0]["to_ms"]
        d["viral_factors"][0]["to_ms"] = s1_to + 1500

    def mut_shot_contiguity(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            shot = _non_hook_shots(d["packages"][ver])[0]
            span = shot["to_ms"] - shot["from_ms"]
            shot["to_ms"] = shot["to_ms"] - (100 if span > 100 else 1)

    def mut_extra_v2_edit(d: dict[str, Any]) -> None:
        shot = _non_hook_shots(d["packages"]["V2"])[0]
        shot["caption"] = f"{shot['caption']} · 规划备注"

    def mut_observation_bounds(d: dict[str, Any]) -> None:
        pt = _pick_observation_bounds_point(d)
        assert pt is not None
        pt["retained"] = pt["viewers"] + 1

    # Explicit PH-leakage rejections (site / locale / identity / unit)
    def mut_ph_leak_site_cod(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            shot = _non_hook_shots(d["packages"][ver])[-1]
            shot["caption"] = f"{shot['caption']} · 支持COD货到付款"

    def mut_ph_leak_site_manila(d: dict[str, Any]) -> None:
        d["timezone"] = "Asia/Manila"
        d["case_pin"]["site_profile"]["timezone"] = "Asia/Manila"

    def mut_ph_leak_locale_en_ph(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            shot = _non_hook_shots(d["packages"][ver])[-1]
            shot["caption"] = f"{shot['caption']} · en-PH"

    def mut_ph_leak_identity_pouch(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            shot = _non_hook_shots(d["packages"][ver])[-1]
            shot["caption"] = f"{shot['caption']} · Desk Organizer Pouch"

    def mut_ph_leak_unit_php(d: dict[str, Any]) -> None:
        d["seller_sources"]["SYN-CN-SELLER-PRICE-001"]["unit"] = "PHP_centavos"

    def mut_ph_hidden_upstream_pins(d: dict[str, Any]) -> None:
        d["upstream_pins"] = {"ph_ref": "ph.json"}

    # CN 2.2 detail & visual specifications sourcing & non-publication guards
    def mut_detail_card_uncited_fact(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, with_fact="SF-CN-05")
        assert card is not None
        card["fact_ids"] = [fid for fid in card["fact_ids"] if fid != "SF-CN-05"]

    def mut_detail_card_weight_mismatch(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, text_field="body", needle="420 g")
        assert card is not None
        card["body"] = card["body"].replace("420 g", "999 g")

    def mut_visual_spec_generation_verified_true(d: dict[str, Any]) -> None:
        d["detail_and_visual_specs"]["visual_specs"][0]["generation_verified"] = True

    def mut_cn_five_action_ui_accepted_true(d: dict[str, Any]) -> None:
        d["full_cn_five_action_ui_accepted"] = True
        d["governance_flags"]["full_cn_five_action_ui_accepted"] = True
        d["detail_and_visual_specs"]["full_cn_five_action_ui_accepted"] = True

    def mut_listing_publish_allowed_true(d: dict[str, Any]) -> None:
        d["listing_publish_allowed"] = True
        d["governance_flags"]["listing_publish_allowed"] = True
        d["detail_and_visual_specs"]["listing_publish_allowed"] = True

    # R1-R6 hardened lessons baked in up front
    def mut_uncited_text_fact_hook(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            h1 = d["packages"][ver]["hook_candidates"][0]
            h1["fact_ids"] = [fid for fid in h1["fact_ids"] if fid != "SF-CN-07"]

    def mut_unknown_display_text_omitted(d: dict[str, Any]) -> None:
        del d["unknown_boundaries"]["warranty"]["display_text"]

    def mut_unknown_display_text_null(d: dict[str, Any]) -> None:
        d["unknown_boundaries"]["warranty"]["display_text"] = None

    def mut_unknown_display_text_forbidden_warranty(d: dict[str, Any]) -> None:
        d["unknown_boundaries"]["warranty"]["display_text"] = "支持一年质保"

    def mut_competitor_ranking_review(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            shot = _non_hook_shots(d["packages"][ver])[-1]
            shot["spoken_line"] = f"{shot['spoken_line']}全网第一，好评率99%。"

    def mut_hook_bound_zero(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            s1 = d["packages"][ver]["storyboard"]["shots"][0]
            s1["binds_selected_hook"] = False
            s1["spoken_line"] = "1件无品牌桌面双层抽屉收纳盒，配2层抽屉，日常桌面小物一眼分清。"
            s1["caption"] = "桌面双层抽屉收纳盒：2层抽屉 · 1件"
            s1["visual_direction"] = "规划干净桌面俯拍镜头，展示1件无品牌桌面双层抽屉收纳盒与2层拉开抽屉。"
            s1["fact_ids"] = ["SF-CN-01", "SF-CN-02", "SF-CN-03", "SF-CN-07"]
            s1["seller_source_refs"] = ["SYN-CN-SELLER-CAT-001"]
            s1["units"] = ["zh-CN_label", "件", "层"]
            d["packages"][ver]["script"]["sections"][0]["line_source"] = "storyboard.shots[0]"

    def mut_hook_bound_two(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            shot = _non_hook_shots(d["packages"][ver])[0]
            shot["binds_selected_hook"] = True
            for key in ("spoken_line", "caption", "visual_direction", "fact_ids", "seller_source_refs", "units"):
                shot.pop(key, None)
            for sec in d["packages"][ver]["script"]["sections"]:
                if sec.get("shot_id") == shot["shot_id"]:
                    sec["line_source"] = "selected_hook_id"
                    break

    def mut_hook_shot_inline_keys(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            d["packages"][ver]["storyboard"]["shots"][0]["spoken_line"] = "已通过3C认证的医疗级收纳盒"

    def mut_factor_lineage_wrong_shot(d: dict[str, Any]) -> None:
        shot = _non_hook_shots(d["packages"]["V1"])[0]
        fac = d["viral_factors"][0]
        fac["shot_id"] = shot["shot_id"]
        fac["from_ms"] = shot["from_ms"]
        fac["to_ms"] = min(shot["to_ms"], shot["from_ms"] + 1000)
        d["packages"]["V2"]["revision_lineage"]["shot_id"] = shot["shot_id"]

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
            del _non_hook_shots(d["packages"][ver])[0]["spoken_line"]

    def mut_malformed_package_v1_list(d: dict[str, Any]) -> None:
        d["packages"]["V1"] = []

    def mut_source_expired_at_recorded_at(d: dict[str, Any]) -> None:
        d["seller_sources"]["SYN-CN-SELLER-DETAIL-001"]["valid_until"] = d["recorded_at"]

    def mut_source_extra_metadata_key(d: dict[str, Any]) -> None:
        d["seller_sources"]["SYN-CN-SELLER-PRICE-001"]["unapproved_extra"] = "unexpected"

    def mut_source_missing_field_coverage(d: dict[str, Any]) -> None:
        fields = d["seller_sources"]["SYN-CN-SELLER-CAT-001"]["fields_covered"]
        d["seller_sources"]["SYN-CN-SELLER-CAT-001"]["fields_covered"] = [
            f for f in fields if f != "brand_status"
        ]

    def mut_simulation_badge_contradictory(d: dict[str, Any]) -> None:
        d["governance_flags"]["simulation_badge"] = "离线仿真 · 已获商业签收"

    def mut_ui_chrome_empty(d: dict[str, Any]) -> None:
        d["ui_chrome"] = {}

    def mut_ui_chrome_missing_field(d: dict[str, Any]) -> None:
        del d["ui_chrome"]["release_gate_note"]

    def mut_chrome_leak_into_copy(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            shot = _non_hook_shots(d["packages"][ver])[-1]
            shot["caption"] = f"{shot['caption']} · M3A · 国内抖音离线视频与商详规划对照"

    def mut_delegation_int_one(d: dict[str, Any]) -> None:
        d["delegation"]["direct_owner_only"] = 1

    def mut_obs_missing_metric(d: dict[str, Any]) -> None:
        for oid in ("OBS-CN-V1-01", "OBS-CN-V2-01"):
            del d["observation_sets"][oid]["sampling_basis"]["metric"]

    def mut_obs_note_retained_drift(d: dict[str, Any]) -> None:
        s1_to = d["packages"]["V1"]["storyboard"]["shots"][0]["to_ms"]
        pt = _find_obs_point_by_offset(d["observation_sets"]["OBS-CN-V1-01"], s1_to)
        assert pt is not None
        pt["retained"] = pt["retained"] - 1 if pt["retained"] > 0 else 1

    def mut_obs_opening_shot_endpoint_missing_and_note_drift(d: dict[str, Any]) -> None:
        s1_to = d["packages"]["V1"]["storyboard"]["shots"][0]["to_ms"]
        for oid in ("OBS-CN-V1-01", "OBS-CN-V2-01"):
            pt = _find_obs_point_by_offset(d["observation_sets"][oid], s1_to)
            assert pt is not None
            pt["offset_ms"] = s1_to + 100
        d["viral_factors"][0]["observation_note"] = "开场镜头在3秒留存999观看人数。"

    def mut_weight_comma_token_mismatch(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            shot = _find_shot_with_text(d["packages"][ver], "caption", "420 g")
            assert shot is not None
            shot["caption"] = shot["caption"].replace("420 g", "1,420 g")

    def mut_weight_malformed_comma_mismatch(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            shot = _find_shot_with_text(d["packages"][ver], "caption", "420 g")
            assert shot is not None
            shot["caption"] = shot["caption"].replace("420 g", "4,20 g")

    def mut_weight_decimal_uncited(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            shot = _find_shot_without_fact_and_unit(d["packages"][ver], "SF-CN-05", "g")
            assert shot is not None
            shot["caption"] = f"{shot['caption']} · 包装重量420.0 g"

    def mut_dim3d_decimal_uncited(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            shot = _find_shot_without_fact_and_unit(d["packages"][ver], "SF-CN-04", "cm")
            assert shot is not None
            shot["caption"] = f"{shot['caption']} · 26.0 × 18.0 × 12.0 cm"

    def mut_dim3d_malformed_comma_mismatch(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            shot = _find_shot_with_text(d["packages"][ver], "caption", "26 × 18 × 12 cm")
            assert shot is not None
            shot["caption"] = shot["caption"].replace("26 × 18 × 12 cm", "2,6 × 1,8 × 12 cm")

    def mut_dim3d_competitor_decimal_identity(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            shot = _non_hook_shots(d["packages"][ver])[0]
            shot["caption"] = f"{shot['caption']} · 32.0 × 22.0 × 14.0 cm"

    def mut_drawer_decimal_uncited(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            shot = _find_shot_without_fact_and_unit(d["packages"][ver], "SF-CN-03", "层")
            assert shot is not None
            shot["caption"] = f"{shot['caption']} · 2.0层"

    def mut_pack_count_decimal_uncited(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            shot = _find_shot_without_fact_and_unit(d["packages"][ver], "SF-CN-02", "件")
            assert shot is not None
            shot["caption"] = f"{shot['caption']} · 1.0件"

    def mut_inline_cny_price_forbidden(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            shot = _non_hook_shots(d["packages"][ver])[-1]
            shot["caption"] = f"{shot['caption']} · ¥29.9"

    def mut_wrong_material_claim(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            shot = _non_hook_shots(d["packages"][ver])[0]
            shot["caption"] = f"{shot['caption']} · 实木框架"

    def mut_ph_leak_embedded_ascii_cod(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            shot = _non_hook_shots(d["packages"][ver])[-1]
            shot["caption"] = f"{shot['caption']} · 支持COD配送"

    def mut_weight_competitor_decimal_identity(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            shot = _non_hook_shots(d["packages"][ver])[0]
            shot["caption"] = f"{shot['caption']} · 650.0 g"

    def mut_malformed_visual_spec_aspect_ratio_list(d: dict[str, Any]) -> None:
        d["detail_and_visual_specs"]["visual_specs"][0]["aspect_ratio"] = []

    def mut_net_weight_attribution_sf_cn_05(d: dict[str, Any]) -> None:
        for ver in ("V1", "V2"):
            hook = _find_hook_with_text(d["packages"][ver], "spoken_line", "包装重量420 g")
            assert hook is not None
            hook["spoken_line"] = hook["spoken_line"].replace("包装重量420 g", "净重420 g")

    def mut_unqualified_box_weight_sf_cn_05(d: dict[str, Any]) -> None:
        vs = _find_visual_spec_with_text(d, "overlay_text", "包装重量420 g")
        assert vs is not None
        vs["overlay_text"] = vs["overlay_text"].replace("包装重量420 g", "重 420 g")

    def mut_ph_leak_locale_en_ph_label(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["title"] = f"{card['title']} · en-PH_label"

    def mut_affirmative_publication_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本商品已发布。"

    def mut_packaging_excluded_weight_sf_cn_05(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, with_fact="SF-CN-05", text_field="body", needle="包装重量为420 g")
        assert card is not None
        card["body"] = card["body"].replace("包装重量为420 g", "不含包装重420 g", 1)

    def mut_successful_publication_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本商品已成功发布。"

    def mut_packaging_excluded_busuan_visual_brief_sf_cn_05(d: dict[str, Any]) -> None:
        vs = _find_visual_spec_with_text(d, "visual_brief", "420 g包装重量")
        assert vs is not None
        vs["visual_brief"] = vs["visual_brief"].replace("420 g包装重量", "不算包装重420 g", 1)

    def mut_packaging_excluded_spaced_visual_brief_sf_cn_05(d: dict[str, Any]) -> None:
        vs = _find_visual_spec_with_text(d, "visual_brief", "420 g包装重量")
        assert vs is not None
        vs["visual_brief"] = vs["visual_brief"].replace("420 g包装重量", "不含 包装重420 g", 1)

    def mut_packaging_excluded_post_weight_visual_brief_sf_cn_05(d: dict[str, Any]) -> None:
        vs = _find_visual_spec_with_text(d, "visual_brief", "420 g包装重量")
        assert vs is not None
        vs["visual_brief"] = vs["visual_brief"].replace("420 g包装重量", "420 g包装重量（不算 包装）", 1)

    def mut_successful_platform_publication_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本商品已成功在抖音发布。"

    def mut_packaging_excluded_bubaokuo_visual_brief_sf_cn_05(d: dict[str, Any]) -> None:
        vs = _find_visual_spec_with_text(d, "visual_brief", "420 g包装重量")
        assert vs is not None
        vs["visual_brief"] = vs["visual_brief"].replace("420 g包装重量", "不包括包装重420 g", 1)

    def mut_packaging_excluded_meisuan_visual_brief_sf_cn_05(d: dict[str, Any]) -> None:
        vs = _find_visual_spec_with_text(d, "visual_brief", "420 g包装重量")
        assert vs is not None
        vs["visual_brief"] = vs["visual_brief"].replace("420 g包装重量", "没算包装重420 g", 1)

    def mut_packaging_excluded_post_bubaokuo_visual_brief_sf_cn_05(d: dict[str, Any]) -> None:
        vs = _find_visual_spec_with_text(d, "visual_brief", "420 g包装重量")
        assert vs is not None
        vs["visual_brief"] = vs["visual_brief"].replace("420 g包装重量", "420 g包装重量（不包括包装）", 1)

    def mut_packaging_excluded_post_noun_verb_visual_brief_sf_cn_05(d: dict[str, Any]) -> None:
        vs = _find_visual_spec_with_text(d, "visual_brief", "420 g包装重量")
        assert vs is not None
        vs["visual_brief"] = vs["visual_brief"].replace("420 g包装重量", "420 g包装重量（包装不算）", 1)

    def mut_packaging_excluded_post_noun_verb_zainei_visual_brief_sf_cn_05(d: dict[str, Any]) -> None:
        vs = _find_visual_spec_with_text(d, "visual_brief", "420 g包装重量")
        assert vs is not None
        vs["visual_brief"] = vs["visual_brief"].replace("420 g包装重量", "420 g包装重量（包装不算在内）", 1)

    def mut_successful_platform_locative_publication_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本商品已成功在抖音上发布。"

    def mut_packaging_excluded_post_noun_weijiru_zongzhongliang_visual_brief_sf_cn_05(d: dict[str, Any]) -> None:
        vs = _find_visual_spec_with_text(d, "visual_brief", "420 g包装重量")
        assert vs is not None
        vs["visual_brief"] = vs["visual_brief"].replace("420 g包装重量", "420 g包装重量（包装未计入总重量）", 1)

    def mut_packaging_excluded_post_noun_bujiru_zhongliang_visual_brief_sf_cn_05(d: dict[str, Any]) -> None:
        vs = _find_visual_spec_with_text(d, "visual_brief", "420 g包装重量")
        assert vs is not None
        vs["visual_brief"] = vs["visual_brief"].replace("420 g包装重量", "420 g包装重量（包装不计入重量）", 1)

    def mut_packaging_excluded_post_noun_meiyoujiru_zongzhong_visual_brief_sf_cn_05(d: dict[str, Any]) -> None:
        vs = _find_visual_spec_with_text(d, "visual_brief", "420 g包装重量")
        assert vs is not None
        vs["visual_brief"] = vs["visual_brief"].replace("420 g包装重量", "420 g包装重量（包装没有计入总重）", 1)

    def mut_completed_platform_locative_publication_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本商品已在抖音上完成了发布。"

    def mut_prepub_review_then_completed_publication_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}仅完成了发布前的文案核对，随后已在抖音上完成了发布。"

    def mut_affirmative_pub_zhiqian_video_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本商品已在抖音发布之前的视频。"

    def mut_affirmative_pub_qianhou_comparison_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本商品已在抖音发布前后对比图。"

    def mut_affirmative_pub_qianduan_page_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本商品已上线前端展示页。"

    def mut_affirmative_pub_qiandao_video_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本商品已在抖音发布前导视频。"

    def mut_affirmative_pub_qian500he_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本商品已在抖音上架前500盒。"

    def mut_completed_action_pub_qianhou_comparison_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本商品已完成发布前后对比图。"

    def mut_completed_listing_relative_clause_goods_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店已完成上架前两天到货的这批商品。"

    def mut_qualified_prepub_review_then_completed_publication_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}仅完成了发布前最后一次文案核对，随后已在抖音上完成了发布。"

    def mut_completed_pub_zhiqian_video_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店已完成发布之前的视频。"

    def mut_formal_listing_relative_clause_goods_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店正式上架前两天到货的这批商品。"

    def mut_completed_listing_prepared_goods_relative_clause_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店已完成上架前两天准备好的这批商品。"

    def mut_completed_pub_relative_clause_revised_video_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店已完成发布前两天修改后的这条视频。"

    def mut_completed_listing_relative_clause_qc_ok_goods_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店已完成上架前两天质检无误的这批商品。"

    def mut_completed_listing_relative_clause_stocked_goods_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店已完成上架前两天验收后入库的这批商品。"

    def mut_formal_listing_relative_clause_qc_passed_goods_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店正式上架前两天已通过质检的这批商品。"

    def mut_formal_pub_relative_clause_edited_video_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店正式发布前两天已完成剪辑的这条视频。"

    def mut_formal_listing_relative_clause_unopened_goods_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店正式上架前两天未拆封的这批商品。"

    def mut_formal_listing_relative_clause_unpackaged_goods_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店正式上架前两天无包装的这批商品。"

    def mut_human_prepub_review_then_completed_publication_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}仅完成了发布前的人工审核，随后已在抖音上完成了发布。"

    def mut_formal_listing_relative_clause_qc_passed_corresp_goods_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店正式上架前两天已通过质检的对应商品。"

    def mut_formal_pub_relative_clause_unfinalized_corresp_video_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店正式发布前两天未定稿的对应视频。"

    def mut_formal_pub_relative_clause_edited_special_video_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店正式发布前两天已完成剪辑的特别版视频。"

    def mut_completed_listing_relative_clause_stocked_corresp_goods_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店已完成上架前两天验收后均入库的对应商品。"

    def mut_formal_pub_relative_clause_edited_copy_detail_page_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店正式发布前两天修改过文案的详情页。"

    def mut_formal_listing_relative_clause_checked_params_product_card_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店正式上架前两天核对过参数的商品卡。"

    def mut_formal_pub_relative_clause_revised_final_pdp_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店正式发布前两天修订后定稿的商详页。"

    def mut_formal_listing_relative_clause_qc_stocked_long_goods_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店正式上架前两天验收合格入库的最新入库批次现货商品。"

    def mut_formal_listing_relative_clause_supplier_sample_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店正式上架前两天已通过质检的供应商样品。"

    def mut_formal_listing_relative_clause_modal_params_demo_goods_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店正式上架前两天需由专人核对参数的这批商品。"

    def mut_formal_pub_relative_clause_modal_passed_demo_video_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店正式发布前两天须经人工审核通过的这条视频。"

    def mut_formal_listing_agent_all_passed_qc_goods_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店正式上架前均通过质检的现货商品。"

    def mut_formal_pub_agent_all_completed_edit_video_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店正式发布前均完成剪辑的实拍视频。"

    def mut_formal_pub_agent_by_staff_completed_edit_video_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店正式发布前由专人完成剪辑的实拍视频。"

    def mut_formal_listing_agent_via_staff_passed_qc_goods_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店正式上架前经专人通过质检的现货商品。"

    def mut_formal_listing_seq_advance_passed_qc_goods_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店正式上架前提前通过质检的现货商品。"

    def mut_formal_pub_seq_advance_completed_edit_video_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店正式发布前提前完成剪辑的实拍视频。"

    def mut_formal_listing_offset_seq_completed_checked_params_goods_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店正式上架前两天提前完成了核对参数的现货商品。"

    def mut_formal_listing_offset_seq_advance_checked_params_goods_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店正式上架前两天提前核对参数的现货商品。"

    def mut_formal_pub_offset_seq_advance_edited_copy_detail_page_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店正式发布前两天提前修改文案的详情页。"

    def mut_formal_listing_offset_modal_params_goods_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店正式上架前两天需由专人核对参数的现货商品。"

    def mut_formal_listing_offset_qc_nonfoldable_box_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店正式上架前两天已通过质检的不可折叠收纳盒。"

    def mut_formal_listing_offset_qc_new_nonfoldable_box_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店正式上架前两天已通过质检的新款不可折叠收纳盒。"

    def mut_formal_listing_agent_all_qc_new_nonfoldable_box_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店正式上架前均通过质检的新款不可折叠收纳盒。"

    def mut_dated_affirm_formal_pub_offset_review_unlisted_notice_poster_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店已于今日正式发布前两天已通过审核的商品尚未上架提示海报。"

    def mut_dated_affirm_formal_pub_offset_review_prohibited_use_notice_poster_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店已于今日正式发布前两天已通过审核的图片禁止擅自使用提示海报。"

    def mut_dated_manner_adv_formal_pub_commercial_notice_poster_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店已于今日10点按计划对外正式发布前两天已通过审核的文案不得直接用于商业宣传提示海报。"

    def mut_yesterday_clock_formal_pub_commercial_notice_poster_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店昨日下午3点正式发布前两天已通过审核的文案不得直接用于商业宣传提示海报。"

    def mut_formal_pub_offset_review_commercial_notice_poster_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店正式发布前两天已通过审核的文案不得直接用于商业宣传提示海报。"

    def mut_formal_pub_offset_review_unlisted_announcement_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店正式发布前两天已通过审核的商品尚未上架公告。"

    def mut_formal_pub_offset_review_prohibited_use_statement_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店正式发布前两天已通过审核的图片禁止擅自使用声明。"

    def mut_dated_repeat_formal_pub_limited_review_notice_poster_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店已于昨日再次正式发布前两天仅完成内部审核的文案不得直接用于提示海报。"

    def mut_dated_repeat_formal_pub_reviewed_commercial_poster_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店已于昨日再次正式发布前两天已通过审核的文案不得直接用于商业宣传海报。"

    def mut_copular_neg_first_pub_success_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本品并非首次发布成功。"

    def mut_copular_neg_first_formal_listing_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本品非首次正式上架。"

    def mut_dated_repeat_bare_pub_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店已于昨日再次发布。"

    def mut_dated_repeat_bare_listing_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本品已于昨日重新上架。"

    def mut_dated_manner_repeat_bare_pub_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店已于昨日按计划再次发布。"

    def mut_dated_manner_repeat_bare_listing_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本品已于昨日按计划重新上架。"

    def mut_relative_clause_completed_listing_inventory_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}以下为已完成正式上架的商品清单。"

    def mut_completed_ad_effect_evaluation_report_text(d: dict[str, Any]) -> None:
        card = _find_detail_card(d, prefer_id="CN-DET-04")
        assert card is not None
        card["body"] = f"{card['body']}本店已完成正式投放的效果评估报告。"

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
        ("mut_19_observation_bounds", "observation_bounds", mut_observation_bounds),
        ("mut_20_ph_leak_site_cod", "site", mut_ph_leak_site_cod),
        ("mut_21_ph_leak_site_manila", "site", mut_ph_leak_site_manila),
        ("mut_22_ph_leak_locale_en_ph", "locale", mut_ph_leak_locale_en_ph),
        ("mut_23_ph_leak_identity_pouch", "identity", mut_ph_leak_identity_pouch),
        ("mut_24_ph_leak_unit_php", "unit", mut_ph_leak_unit_php),
        ("mut_25_ph_hidden_upstream_pins", "site", mut_ph_hidden_upstream_pins),
        ("mut_26_detail_card_uncited_fact", "missing_ref", mut_detail_card_uncited_fact),
        ("mut_27_detail_card_weight_mismatch", "fact_mismatch", mut_detail_card_weight_mismatch),
        ("mut_28_visual_spec_generation_verified_true", "publication", mut_visual_spec_generation_verified_true),
        ("mut_29_cn_five_action_ui_accepted_true", "publication", mut_cn_five_action_ui_accepted_true),
        ("mut_30_listing_publish_allowed_true", "publication", mut_listing_publish_allowed_true),
        ("mut_31_uncited_text_fact_hook", "missing_ref", mut_uncited_text_fact_hook),
        ("mut_32_unknown_display_text_omitted", "unknown", mut_unknown_display_text_omitted),
        ("mut_33_unknown_display_text_null", "unknown", mut_unknown_display_text_null),
        ("mut_34_unknown_display_text_forbidden_warranty", ("unknown", "warranty"), mut_unknown_display_text_forbidden_warranty),
        ("mut_35_competitor_ranking_review", "identity", mut_competitor_ranking_review),
        ("mut_36_hook_bound_zero", "hook_attribution", mut_hook_bound_zero),
        ("mut_37_hook_bound_two", "hook_attribution", mut_hook_bound_two),
        ("mut_38_hook_shot_inline_keys", ("certification", "hook_attribution", "medical"), mut_hook_shot_inline_keys),
        ("mut_39_factor_lineage_wrong_shot", "hook_attribution", mut_factor_lineage_wrong_shot),
        ("mut_40_bool_as_int_version_number", "schema_error", mut_bool_as_int_version_number),
        ("mut_41_bool_as_int_shot_order", ("schema_error", "shot_contiguity"), mut_bool_as_int_shot_order),
        ("mut_42_malformed_storyboard_none", ("hook_attribution", "schema_error", "shot_contiguity"), mut_malformed_storyboard_none),
        ("mut_43_malformed_missing_shot_spoken_line", "schema_error", mut_malformed_missing_shot_spoken_line),
        ("mut_44_malformed_package_v1_list", ("hook_attribution", "observation_bounds", "schema_error"), mut_malformed_package_v1_list),
        ("mut_45_source_expired_at_recorded_at", "stale_source", mut_source_expired_at_recorded_at),
        ("mut_46_source_extra_metadata_key", "schema_error", mut_source_extra_metadata_key),
        ("mut_47_source_missing_field_coverage", "missing_ref", mut_source_missing_field_coverage),
        ("mut_48_simulation_badge_contradictory", "simulation", mut_simulation_badge_contradictory),
        ("mut_49_ui_chrome_empty", "locale", mut_ui_chrome_empty),
        ("mut_50_ui_chrome_missing_field", "locale", mut_ui_chrome_missing_field),
        ("mut_51_chrome_leak_into_copy", "locale", mut_chrome_leak_into_copy),
        ("mut_52_delegation_int_one", "schema_error", mut_delegation_int_one),
        ("mut_53_obs_missing_metric", "observation_bounds", mut_obs_missing_metric),
        ("mut_54_obs_note_retained_drift", "hook_attribution", mut_obs_note_retained_drift),
        ("mut_55_obs_opening_shot_endpoint_missing_and_note_drift", "hook_attribution", mut_obs_opening_shot_endpoint_missing_and_note_drift),
        ("mut_56_weight_comma_token_mismatch", "fact_mismatch", mut_weight_comma_token_mismatch),
        ("mut_57_weight_malformed_comma_mismatch", "fact_mismatch", mut_weight_malformed_comma_mismatch),
        ("mut_58_weight_decimal_uncited", ("missing_ref", "unit"), mut_weight_decimal_uncited),
        ("mut_59_dim3d_decimal_uncited", ("missing_ref", "unit"), mut_dim3d_decimal_uncited),
        ("mut_60_dim3d_malformed_comma_mismatch", "fact_mismatch", mut_dim3d_malformed_comma_mismatch),
        ("mut_61_dim3d_competitor_decimal_identity", "identity", mut_dim3d_competitor_decimal_identity),
        ("mut_62_drawer_decimal_uncited", ("missing_ref", "unit"), mut_drawer_decimal_uncited),
        ("mut_63_pack_count_decimal_uncited", ("missing_ref", "unit"), mut_pack_count_decimal_uncited),
        ("mut_64_inline_cny_price_forbidden", "fact_mismatch", mut_inline_cny_price_forbidden),
        ("mut_65_wrong_material_claim", "fact_mismatch", mut_wrong_material_claim),
        ("mut_66_ph_leak_embedded_ascii_cod", "site", mut_ph_leak_embedded_ascii_cod),
        ("mut_67_weight_competitor_decimal_identity", "identity", mut_weight_competitor_decimal_identity),
        ("mut_68_malformed_visual_spec_aspect_ratio_list", "schema_error", mut_malformed_visual_spec_aspect_ratio_list),
        ("mut_69_net_weight_attribution_sf_cn_05", "fact_mismatch", mut_net_weight_attribution_sf_cn_05),
        ("mut_70_unqualified_box_weight_sf_cn_05", "fact_mismatch", mut_unqualified_box_weight_sf_cn_05),
        ("mut_71_ph_leak_locale_en_ph_label", "locale", mut_ph_leak_locale_en_ph_label),
        ("mut_72_affirmative_publication_text", "publication", mut_affirmative_publication_text),
        ("mut_73_packaging_excluded_weight_sf_cn_05", "fact_mismatch", mut_packaging_excluded_weight_sf_cn_05),
        ("mut_74_successful_publication_text", "publication", mut_successful_publication_text),
        (
            "mut_75_packaging_excluded_busuan_visual_brief_sf_cn_05",
            "fact_mismatch",
            mut_packaging_excluded_busuan_visual_brief_sf_cn_05,
        ),
        (
            "mut_76_packaging_excluded_spaced_visual_brief_sf_cn_05",
            "fact_mismatch",
            mut_packaging_excluded_spaced_visual_brief_sf_cn_05,
        ),
        (
            "mut_77_packaging_excluded_post_weight_visual_brief_sf_cn_05",
            "fact_mismatch",
            mut_packaging_excluded_post_weight_visual_brief_sf_cn_05,
        ),
        (
            "mut_78_successful_platform_publication_text",
            "publication",
            mut_successful_platform_publication_text,
        ),
        (
            "mut_79_packaging_excluded_bubaokuo_visual_brief_sf_cn_05",
            "fact_mismatch",
            mut_packaging_excluded_bubaokuo_visual_brief_sf_cn_05,
        ),
        (
            "mut_80_packaging_excluded_meisuan_visual_brief_sf_cn_05",
            "fact_mismatch",
            mut_packaging_excluded_meisuan_visual_brief_sf_cn_05,
        ),
        (
            "mut_81_packaging_excluded_post_bubaokuo_visual_brief_sf_cn_05",
            "fact_mismatch",
            mut_packaging_excluded_post_bubaokuo_visual_brief_sf_cn_05,
        ),
        (
            "mut_82_packaging_excluded_post_noun_verb_visual_brief_sf_cn_05",
            "fact_mismatch",
            mut_packaging_excluded_post_noun_verb_visual_brief_sf_cn_05,
        ),
        (
            "mut_83_packaging_excluded_post_noun_verb_zainei_visual_brief_sf_cn_05",
            "fact_mismatch",
            mut_packaging_excluded_post_noun_verb_zainei_visual_brief_sf_cn_05,
        ),
        (
            "mut_84_successful_platform_locative_publication_text",
            "publication",
            mut_successful_platform_locative_publication_text,
        ),
        (
            "mut_85_packaging_excluded_post_noun_weijiru_zongzhongliang_visual_brief_sf_cn_05",
            "fact_mismatch",
            mut_packaging_excluded_post_noun_weijiru_zongzhongliang_visual_brief_sf_cn_05,
        ),
        (
            "mut_86_packaging_excluded_post_noun_bujiru_zhongliang_visual_brief_sf_cn_05",
            "fact_mismatch",
            mut_packaging_excluded_post_noun_bujiru_zhongliang_visual_brief_sf_cn_05,
        ),
        (
            "mut_87_packaging_excluded_post_noun_meiyoujiru_zongzhong_visual_brief_sf_cn_05",
            "fact_mismatch",
            mut_packaging_excluded_post_noun_meiyoujiru_zongzhong_visual_brief_sf_cn_05,
        ),
        (
            "mut_88_completed_platform_locative_publication_text",
            "publication",
            mut_completed_platform_locative_publication_text,
        ),
        (
            "mut_89_prepub_review_then_completed_publication_text",
            "publication",
            mut_prepub_review_then_completed_publication_text,
        ),
        (
            "mut_90_affirmative_pub_zhiqian_video_text",
            "publication",
            mut_affirmative_pub_zhiqian_video_text,
        ),
        (
            "mut_91_affirmative_pub_qianhou_comparison_text",
            "publication",
            mut_affirmative_pub_qianhou_comparison_text,
        ),
        (
            "mut_92_affirmative_pub_qianduan_page_text",
            "publication",
            mut_affirmative_pub_qianduan_page_text,
        ),
        (
            "mut_93_affirmative_pub_qiandao_video_text",
            "publication",
            mut_affirmative_pub_qiandao_video_text,
        ),
        (
            "mut_94_affirmative_pub_qian500he_text",
            "publication",
            mut_affirmative_pub_qian500he_text,
        ),
        (
            "mut_95_completed_action_pub_qianhou_comparison_text",
            "publication",
            mut_completed_action_pub_qianhou_comparison_text,
        ),
        (
            "mut_96_completed_listing_relative_clause_goods_text",
            "publication",
            mut_completed_listing_relative_clause_goods_text,
        ),
        (
            "mut_97_qualified_prepub_review_then_completed_publication_text",
            "publication",
            mut_qualified_prepub_review_then_completed_publication_text,
        ),
        (
            "mut_98_completed_pub_zhiqian_video_text",
            "publication",
            mut_completed_pub_zhiqian_video_text,
        ),
        (
            "mut_99_formal_listing_relative_clause_goods_text",
            "publication",
            mut_formal_listing_relative_clause_goods_text,
        ),
        (
            "mut_100_completed_listing_prepared_goods_relative_clause_text",
            "publication",
            mut_completed_listing_prepared_goods_relative_clause_text,
        ),
        (
            "mut_101_completed_pub_relative_clause_revised_video_text",
            "publication",
            mut_completed_pub_relative_clause_revised_video_text,
        ),
        (
            "mut_102_completed_listing_relative_clause_qc_ok_goods_text",
            "publication",
            mut_completed_listing_relative_clause_qc_ok_goods_text,
        ),
        (
            "mut_103_completed_listing_relative_clause_stocked_goods_text",
            "publication",
            mut_completed_listing_relative_clause_stocked_goods_text,
        ),
        (
            "mut_104_formal_listing_relative_clause_qc_passed_goods_text",
            "publication",
            mut_formal_listing_relative_clause_qc_passed_goods_text,
        ),
        (
            "mut_105_formal_pub_relative_clause_edited_video_text",
            "publication",
            mut_formal_pub_relative_clause_edited_video_text,
        ),
        (
            "mut_106_formal_listing_relative_clause_unopened_goods_text",
            "publication",
            mut_formal_listing_relative_clause_unopened_goods_text,
        ),
        (
            "mut_107_formal_listing_relative_clause_unpackaged_goods_text",
            "publication",
            mut_formal_listing_relative_clause_unpackaged_goods_text,
        ),
        (
            "mut_108_human_prepub_review_then_completed_publication_text",
            "publication",
            mut_human_prepub_review_then_completed_publication_text,
        ),
        (
            "mut_109_formal_listing_relative_clause_qc_passed_corresp_goods_text",
            "publication",
            mut_formal_listing_relative_clause_qc_passed_corresp_goods_text,
        ),
        (
            "mut_110_formal_pub_relative_clause_unfinalized_corresp_video_text",
            "publication",
            mut_formal_pub_relative_clause_unfinalized_corresp_video_text,
        ),
        (
            "mut_111_formal_pub_relative_clause_edited_special_video_text",
            "publication",
            mut_formal_pub_relative_clause_edited_special_video_text,
        ),
        (
            "mut_112_completed_listing_relative_clause_stocked_corresp_goods_text",
            "publication",
            mut_completed_listing_relative_clause_stocked_corresp_goods_text,
        ),
        (
            "mut_113_formal_pub_relative_clause_edited_copy_detail_page_text",
            "publication",
            mut_formal_pub_relative_clause_edited_copy_detail_page_text,
        ),
        (
            "mut_114_formal_listing_relative_clause_checked_params_product_card_text",
            "publication",
            mut_formal_listing_relative_clause_checked_params_product_card_text,
        ),
        (
            "mut_115_formal_pub_relative_clause_revised_final_pdp_text",
            "publication",
            mut_formal_pub_relative_clause_revised_final_pdp_text,
        ),
        (
            "mut_116_formal_listing_relative_clause_qc_stocked_long_goods_text",
            "publication",
            mut_formal_listing_relative_clause_qc_stocked_long_goods_text,
        ),
        (
            "mut_117_formal_listing_relative_clause_supplier_sample_text",
            "publication",
            mut_formal_listing_relative_clause_supplier_sample_text,
        ),
        (
            "mut_118_formal_listing_relative_clause_modal_params_demo_goods_text",
            "publication",
            mut_formal_listing_relative_clause_modal_params_demo_goods_text,
        ),
        (
            "mut_119_formal_pub_relative_clause_modal_passed_demo_video_text",
            "publication",
            mut_formal_pub_relative_clause_modal_passed_demo_video_text,
        ),
        (
            "mut_120_formal_listing_agent_all_passed_qc_goods_text",
            "publication",
            mut_formal_listing_agent_all_passed_qc_goods_text,
        ),
        (
            "mut_121_formal_pub_agent_all_completed_edit_video_text",
            "publication",
            mut_formal_pub_agent_all_completed_edit_video_text,
        ),
        (
            "mut_122_formal_pub_agent_by_staff_completed_edit_video_text",
            "publication",
            mut_formal_pub_agent_by_staff_completed_edit_video_text,
        ),
        (
            "mut_123_formal_listing_agent_via_staff_passed_qc_goods_text",
            "publication",
            mut_formal_listing_agent_via_staff_passed_qc_goods_text,
        ),
        (
            "mut_124_formal_listing_seq_advance_passed_qc_goods_text",
            "publication",
            mut_formal_listing_seq_advance_passed_qc_goods_text,
        ),
        (
            "mut_125_formal_pub_seq_advance_completed_edit_video_text",
            "publication",
            mut_formal_pub_seq_advance_completed_edit_video_text,
        ),
        (
            "mut_126_formal_listing_offset_seq_completed_checked_params_goods_text",
            "publication",
            mut_formal_listing_offset_seq_completed_checked_params_goods_text,
        ),
        (
            "mut_127_formal_listing_offset_seq_advance_checked_params_goods_text",
            "publication",
            mut_formal_listing_offset_seq_advance_checked_params_goods_text,
        ),
        (
            "mut_128_formal_pub_offset_seq_advance_edited_copy_detail_page_text",
            "publication",
            mut_formal_pub_offset_seq_advance_edited_copy_detail_page_text,
        ),
        (
            "mut_129_formal_listing_offset_modal_params_goods_text",
            "publication",
            mut_formal_listing_offset_modal_params_goods_text,
        ),
        (
            "mut_130_formal_listing_offset_qc_nonfoldable_box_text",
            "publication",
            mut_formal_listing_offset_qc_nonfoldable_box_text,
        ),
        (
            "mut_131_formal_listing_offset_qc_new_nonfoldable_box_text",
            "publication",
            mut_formal_listing_offset_qc_new_nonfoldable_box_text,
        ),
        (
            "mut_132_formal_listing_agent_all_qc_new_nonfoldable_box_text",
            "publication",
            mut_formal_listing_agent_all_qc_new_nonfoldable_box_text,
        ),
        (
            "mut_133_dated_affirm_formal_pub_offset_review_unlisted_notice_poster_text",
            "publication",
            mut_dated_affirm_formal_pub_offset_review_unlisted_notice_poster_text,
        ),
        (
            "mut_134_dated_affirm_formal_pub_offset_review_prohibited_use_notice_poster_text",
            "publication",
            mut_dated_affirm_formal_pub_offset_review_prohibited_use_notice_poster_text,
        ),
        (
            "mut_135_dated_manner_adv_formal_pub_commercial_notice_poster_text",
            "publication",
            mut_dated_manner_adv_formal_pub_commercial_notice_poster_text,
        ),
        (
            "mut_136_yesterday_clock_formal_pub_commercial_notice_poster_text",
            "publication",
            mut_yesterday_clock_formal_pub_commercial_notice_poster_text,
        ),
        (
            "mut_137_formal_pub_offset_review_commercial_notice_poster_text",
            "publication",
            mut_formal_pub_offset_review_commercial_notice_poster_text,
        ),
        (
            "mut_138_formal_pub_offset_review_unlisted_announcement_text",
            "publication",
            mut_formal_pub_offset_review_unlisted_announcement_text,
        ),
        (
            "mut_139_formal_pub_offset_review_prohibited_use_statement_text",
            "publication",
            mut_formal_pub_offset_review_prohibited_use_statement_text,
        ),
        (
            "mut_140_dated_repeat_formal_pub_limited_review_notice_poster_text",
            "publication",
            mut_dated_repeat_formal_pub_limited_review_notice_poster_text,
        ),
        (
            "mut_141_dated_repeat_formal_pub_reviewed_commercial_poster_text",
            "publication",
            mut_dated_repeat_formal_pub_reviewed_commercial_poster_text,
        ),
        (
            "mut_142_copular_neg_first_pub_success_text",
            "publication",
            mut_copular_neg_first_pub_success_text,
        ),
        (
            "mut_143_copular_neg_first_formal_listing_text",
            "publication",
            mut_copular_neg_first_formal_listing_text,
        ),
        (
            "mut_144_dated_repeat_bare_pub_text",
            "publication",
            mut_dated_repeat_bare_pub_text,
        ),
        (
            "mut_145_dated_repeat_bare_listing_text",
            "publication",
            mut_dated_repeat_bare_listing_text,
        ),
        (
            "mut_146_dated_manner_repeat_bare_pub_text",
            "publication",
            mut_dated_manner_repeat_bare_pub_text,
        ),
        (
            "mut_147_dated_manner_repeat_bare_listing_text",
            "publication",
            mut_dated_manner_repeat_bare_listing_text,
        ),
        (
            "mut_148_relative_clause_completed_listing_inventory_text",
            "publication",
            mut_relative_clause_completed_listing_inventory_text,
        ),
        (
            "mut_149_completed_ad_effect_evaluation_report_text",
            "publication",
            mut_completed_ad_effect_evaluation_report_text,
        ),
    ]


def check_verifier_imports(verifier_path: Path) -> list[str]:
    """Static AST check ensuring zero forbidden network/media/subprocess or non-stdlib imports."""
    tree = ast.parse(verifier_path.read_text(encoding="utf-8"), filename=str(verifier_path))
    hits: list[str] = []
    stdlib_names = getattr(sys, "stdlib_module_names", frozenset())
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root in FORBIDDEN_RUNTIME_IMPORTS or (stdlib_names and root not in stdlib_names):
                    hits.append(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            root = node.module.split(".")[0]
            if root in FORBIDDEN_RUNTIME_IMPORTS or (stdlib_names and root not in stdlib_names):
                hits.append(node.module)
    return sorted(set(hits))


def check_fixture_dir_hygiene(fixture_dir: Path) -> tuple[list[str], list[str]]:
    """Ensure fixtures/m3 contains only allowlisted regular .json files and zero bytecode/media/font artifacts."""
    issues: list[str] = []
    json_files: list[str] = []
    if not fixture_dir.is_dir():
        return [f"missing fixture directory: {fixture_dir}"], json_files
    if fixture_dir.is_symlink() or (hasattr(fixture_dir, "is_junction") and fixture_dir.is_junction()):
        issues.append(f"reparse point/symlink forbidden on fixture dir: {fixture_dir.name}")
    for entry in sorted(fixture_dir.rglob("*")):
        rel = entry.relative_to(fixture_dir).as_posix()
        if entry.is_symlink() or (hasattr(entry, "is_junction") and entry.is_junction()):
            issues.append(f"symlink/junction forbidden: {rel}")
        elif entry.is_dir():
            if entry.name == "__pycache__":
                issues.append(f"__pycache__ forbidden: {rel}")
            else:
                issues.append(f"unexpected subdirectory in fixtures/m3: {rel}")
        elif entry.suffix.lower() != ".json":
            issues.append(f"non-json artifact forbidden in fixtures/m3: {rel}")
        else:
            json_files.append(rel)
            if rel not in ALLOWED_M3_FIXTURE_NAMES:
                issues.append(f"unexpected json file in fixtures/m3: {rel}")
    if "cn.json" not in json_files:
        issues.append("required fixture missing from fixtures/m3: cn.json")
    return issues, sorted(json_files)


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
            "full_cn_five_action_ui_accepted": None,
            "listing_publish_allowed": None,
            "generation_verified": None,
            "simulated_only": None,
            "hs_open": None,
        }
    gov = doc.get("governance_flags")
    hs_open = gov.get("hs_open") if isinstance(gov, dict) else None
    return {
        "commercial_signoff": doc.get("commercial_signoff"),
        "native_language_hs08_signoff": doc.get("native_language_hs08_signoff"),
        "execution_authorized": doc.get("execution_authorized"),
        "full_cn_five_action_ui_accepted": doc.get("full_cn_five_action_ui_accepted"),
        "listing_publish_allowed": doc.get("listing_publish_allowed"),
        "generation_verified": doc.get("generation_verified"),
        "simulated_only": doc.get("simulated_only"),
        "hs_open": hs_open,
    }


def run_verification(fixture_path: Path = FIXTURE_PATH, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    fixture_display = _display_fixture_path(fixture_path, repo_root)
    import_hits = check_verifier_imports(Path(__file__).resolve())
    m3_fixtures_dir = repo_root / "tests" / "workbench" / "fixtures" / "m3"
    hygiene_dir = fixture_path.parent if fixture_path.parent == m3_fixtures_dir else m3_fixtures_dir
    hygiene_issues, fixture_dir_json_files = check_fixture_dir_hygiene(hygiene_dir)

    try:
        before_sha = file_sha256(fixture_path)
    except OSError as exc:
        load_diags = [{"code": "schema_error", "path": "$", "detail": f"unable to read fixture: {exc}"}]
        return {
            "slice_id": "M3A-copy-cn",
            "passed": False,
            "fixture_path": fixture_display,
            "fixture_sha256": None,
            "fixture_unchanged_after_mutations": True,
            "forbidden_runtime_imports": import_hits,
            "fixture_dir_hygiene_issues": hygiene_issues,
            "fixture_dir_json_files": fixture_dir_json_files,
            "clean_diagnostic_count": len(load_diags),
            "clean_diagnostics": load_diags,
            "v1_to_v2_creative_diff": [],
            "mutations_skipped_due_to_invalid_original": True,
            "mutations_skipped_due_to_unmet_prerequisites": False,
            "mutation_prerequisite_diagnostic_count": 0,
            "mutation_prerequisite_diagnostics": [],
            "mutation_total": 0,
            "mutation_missed": 0,
            "mutation_leaked": 0,
            "mutations": [],
            "signoff_attestation": _safe_signoff_attestation(None),
        }

    try:
        clean_doc = load_strict_json(fixture_path)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        load_diags = [{"code": "schema_error", "path": "$", "detail": f"strict JSON load failed: {exc}"}]
        after_sha = file_sha256(fixture_path)
        return {
            "slice_id": "M3A-copy-cn",
            "passed": False,
            "fixture_path": fixture_display,
            "fixture_sha256": after_sha,
            "fixture_unchanged_after_mutations": before_sha == after_sha,
            "forbidden_runtime_imports": import_hits,
            "fixture_dir_hygiene_issues": hygiene_issues,
            "fixture_dir_json_files": fixture_dir_json_files,
            "clean_diagnostic_count": len(load_diags),
            "clean_diagnostics": load_diags,
            "v1_to_v2_creative_diff": [],
            "mutations_skipped_due_to_invalid_original": True,
            "mutations_skipped_due_to_unmet_prerequisites": False,
            "mutation_prerequisite_diagnostic_count": 0,
            "mutation_prerequisite_diagnostics": [],
            "mutation_total": 0,
            "mutation_missed": 0,
            "mutation_leaked": 0,
            "mutations": [],
            "signoff_attestation": _safe_signoff_attestation(None),
        }

    clean_diags = validate_cn_fixture(clean_doc)
    if clean_diags:
        after_sha = file_sha256(fixture_path)
        return {
            "slice_id": "M3A-copy-cn",
            "passed": False,
            "fixture_path": fixture_display,
            "fixture_sha256": after_sha,
            "fixture_unchanged_after_mutations": before_sha == after_sha,
            "forbidden_runtime_imports": import_hits,
            "fixture_dir_hygiene_issues": hygiene_issues,
            "fixture_dir_json_files": fixture_dir_json_files,
            "clean_diagnostic_count": len(clean_diags),
            "clean_diagnostics": clean_diags,
            "v1_to_v2_creative_diff": [],
            "mutations_skipped_due_to_invalid_original": True,
            "mutations_skipped_due_to_unmet_prerequisites": False,
            "mutation_prerequisite_diagnostic_count": 0,
            "mutation_prerequisite_diagnostics": [],
            "mutation_total": 0,
            "mutation_missed": 0,
            "mutation_leaked": 0,
            "mutations": [],
            "signoff_attestation": _safe_signoff_attestation(clean_doc),
        }

    prereq_diags = _check_mutation_prerequisites(clean_doc)
    v1 = clean_doc["packages"]["V1"]
    v2 = clean_doc["packages"]["V2"]
    v1_v2_diffs = _diff_json(_creative_core(v1), _creative_core(v2))
    if prereq_diags:
        after_sha = file_sha256(fixture_path)
        return {
            "slice_id": "M3A-copy-cn",
            "passed": False,
            "fixture_path": fixture_display,
            "fixture_sha256": after_sha,
            "fixture_unchanged_after_mutations": before_sha == after_sha,
            "forbidden_runtime_imports": import_hits,
            "fixture_dir_hygiene_issues": hygiene_issues,
            "fixture_dir_json_files": fixture_dir_json_files,
            "clean_diagnostic_count": 0,
            "clean_diagnostics": [],
            "v1_to_v2_creative_diff": v1_v2_diffs,
            "mutations_skipped_due_to_invalid_original": False,
            "mutations_skipped_due_to_unmet_prerequisites": True,
            "mutation_prerequisite_diagnostic_count": len(prereq_diags),
            "mutation_prerequisite_diagnostics": prereq_diags,
            "mutation_total": 0,
            "mutation_missed": 0,
            "mutation_leaked": 0,
            "mutations": [],
            "signoff_attestation": _safe_signoff_attestation(clean_doc),
        }

    seeded_mutations = _build_seeded_mutations()
    mutation_results: list[dict[str, Any]] = []
    missed = 0
    leaked = 0
    for mut_name, expected_spec, mut_fn in seeded_mutations:
        expected_codes = [expected_spec] if isinstance(expected_spec, str) else sorted(expected_spec)
        candidate = deepcopy(clean_doc)
        mut_fn(candidate)
        recompute_internal_digests(candidate)
        diags = validate_cn_fixture(candidate)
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

    passed = (
        not import_hits
        and not hygiene_issues
        and not clean_diags
        and not prereq_diags
        and missed == 0
        and leaked == 0
        and fixture_unchanged
        and len(mutation_results) == len(seeded_mutations)
        and len(mutation_results) >= 149
    )

    return {
        "slice_id": "M3A-copy-cn",
        "passed": passed,
        "fixture_path": fixture_display,
        "fixture_sha256": after_sha,
        "fixture_unchanged_after_mutations": fixture_unchanged,
        "forbidden_runtime_imports": import_hits,
        "fixture_dir_hygiene_issues": hygiene_issues,
        "fixture_dir_json_files": fixture_dir_json_files,
        "clean_diagnostic_count": len(clean_diags),
        "clean_diagnostics": clean_diags,
        "v1_to_v2_creative_diff": v1_v2_diffs,
        "mutations_skipped_due_to_invalid_original": False,
        "mutations_skipped_due_to_unmet_prerequisites": False,
        "mutation_prerequisite_diagnostic_count": 0,
        "mutation_prerequisite_diagnostics": [],
        "mutation_total": len(mutation_results),
        "mutation_missed": missed,
        "mutation_leaked": leaked,
        "mutations": mutation_results,
        "signoff_attestation": _safe_signoff_attestation(clean_doc),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify M3A-copy-cn offline fixture and seeded mutations.")
    parser.add_argument("--fixture", type=Path, default=FIXTURE_PATH, help="Path to cn.json fixture.")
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
        f"M3A-copy-cn verification: {'PASS' if report['passed'] else 'FAIL'} | "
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
    if report.get("mutation_prerequisite_diagnostics"):
        for item in report["mutation_prerequisite_diagnostics"]:
            print(f"  PREREQ_ERROR [{item['code']}] {item['path']}: {item['detail']}")
    for m in report["mutations"]:
        status = "OK" if m["exact_isolated_match"] else "FAIL"
        print(
            f"  [{status}] {m['mutation']}: expected={m['expected_code']} actual={m['actual_codes']}"
        )
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
