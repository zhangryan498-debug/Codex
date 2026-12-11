"""Rule checks R06 R20 R41 R42 R44 R45 R48 R51 R52: video script, teardown and hook-review artifacts.

Rule source: audit work/ws-2026-12-10-arch5/audit-5d-art-codify.md, class (a) rows that name
this script. Canonical files (D-numbers from the audit inventory):
  D01 = .agents/skills/douyin-visual-designer-playbook/SKILL.md
  D03 = .agents/skills/douyin-video-director-playbook/SKILL.md
  D04 = .agents/skills/tiktok-video-director-playbook/SKILL.md
  D05 = .agents/skills/douyin-video-teardown-playbook/SKILL.md
  D06 = .agents/skills/tiktok-video-teardown-playbook/SKILL.md
  D29 = .agents/skills/hook-master-review/SKILL.md
  D35 = docs/双平台短视频编导可拍脚本工作流.md
  D_STATUS = docs/竞品交接提案状态与事实用途规范.md (canonical handoff statuses)

The audit line numbers were taken at 717ba91; later cleanups moved the text, so the pins below
use the lines on dt-project 8da56c1 (same wording). Every term list is either copied from its
cited line or parsed from the cited table at run time; a term that is no longer on its line, or a
table whose row count changed, stops the run with exit 2, so the rules cannot drift or loosen.

A delivery is one JSON file named *.video-artifact.json with "kind" set to one of:
  script       -- a shootable script (R06 R20 R41 R42 R44 R51 R52)
  teardown     -- a viral-video teardown (R06 R20 R45)
  hook_review  -- a hook-master opening review (R06 R20 R48)

Common fields (all kinds):
  "platform": "douyin | tiktok"
  "sources": [{"ref": "file / JSON pointer / http(s) URL"}]   or "demo_input": true + "demo_label"
  "metrics": {"name": null | {"value": number, "source": "...", "definition": "..."}}
  "judgements": [{"text", "confidence": "high | medium | low", "verification_owner"}]
R06 (D01 L16): at least one traceable source (http(s) refs must parse) or a labelled demo input;
  every non-null metric carries a numeric value and a source (no fabricated KPIs).
R20 (D01 L229-230; D04 L159, L168): no ambiguous "return_rate" key -- COD and overall return
  rates are separate keys cod_return_rate / overall_return_rate; ctr/cvr need a definition;
  every judgement carries confidence and verification_owner.
Script fields:
  "stage": "design | trial_shoot | live", "language": "zh | id",
  "topic_source", "certainty_score" (1-5), "scheduled" (bool),
  "fact_cards": [{"product_id", "shop_id", "source": {"file", "captured_at", "json_pointer",
                  "sha256"}, "scopes": {"catalog", "visible_material", "merchant_claims",
                  "our_production"}, "publish_product_id": null}],
  "hooks": [{"product_id", "shot_action", "line", "end_s"}],
  "storyboard": [{"镜号", "时间": {"start", "end"}, "画面", "口播/字幕", "音效/BGM", "商品露出",
                  "拍摄要点"}],
  "cta", "search_words" + "search_words_status" (douyin), "asset_names",
  "render": {"tool", "output_dirs"}, "competitor_handoff": {"upstream_status", "status"},
  "localization" + "structural_diff" + "festival": {"date", "start_date"} (tiktok),
  "acceptance": {"script_design", "trial_shoot", "native_signoff", "published"}, "live_metrics".
R41 (D03 L10, L14; D_STATUS L7-11): render tool is scripts/render_real_footage.py with unique
  output dirs; the received handoff status is never looser than upstream. Strictness:
  BLOCKED = BLOCK_COMPARISON > PENDING = PENDING_EVIDENCE > RESEARCH_ONLY = PASS_RESEARCH > READY.
R42 (D03 L49-59, L74, L89, L96, L106, L149; D35 L32-34, L40): topic source is one of the seven;
  scheduled scripts need certainty >= 3; >= 3 hooks (0-3 s) per product; every storyboard shot has
  the 7 columns; one CTA; douyin has 3 distinct candidate search words; asset names match
  [平台]-[YYYYMMDD]-[商品]-[脚本编号]-[镜号]-[版本].
R44 (D04 L86-95, L121, L176), tiktok scripts: all four localization layers stated; all six
  structural-diff dimensions filled; festival content starts >= 6 weeks before the festival.
R51 (D35 L21-28, L34-38): fact cards with string IDs, source pointer + SHA-256, the four fact
  scopes and null publish_product_id before live; cuts continuous from 0 to T; speech load
  zh <= 5 chars/s, id <= 3 words/s; no [..]/【..】/待补 placeholders in recorded text.
R52 (D35 L46-50, L54): design stage keeps trial_shoot / native_signoff / published false and every
  live metric null; trial_shoot stage keeps published false and live metrics null.
R45 (D05 L40-51, L61-69, L75, L88; D06 L44-51, L105, L121, L159-171), teardowns: the eight
  sections non-blank; each element has the 5 (douyin) / 6 (tiktok) fields, 可复制度 高/中/低,
  tiktok difficulty one of the four tiers and a COD compatibility note; no empty buzzwords
  (whitespace-insensitive); viral_baseline_sha256 matches viral_baseline, and teardowns sharing a
  tracker_id share one baseline.
R48 (D29 L10, L12-13), hook reviews: reviewed_modalities stated; observed timestamps only when
  footage or frames were reviewed; new shots labelled reshoot_proposal; no view/sales/virality
  promises anywhere in the text.
Not mechanised (stays human review): creative hook quality (R49), whether a fact is true, native
speaker quality, whether a structural difference is real rather than renamed.

A field of the wrong JSON type, an unhashable value, a non-finite number (Infinity/NaN), an empty
required list or a malformed URL is a FAIL for its row, never a traceback. No network, no installs, standard library only.

Usage: python -B scripts/rule_checks/check_video_script_and_teardown.py [--root <dir>]
       [--file <f> ...] [--sources-root <repo root holding .agents/ and docs/>]
Without --file, every *.video-artifact.json under --root is checked (ignored folders skipped).
Exit 0 = pass (also when no delivery exists; the SUMMARY line says so), 1 = rule failures,
2 = a delivery or a rule source is unreadable, or a pinned term moved.
"""
import argparse
import datetime
import hashlib
import json
import math
import os
import re
import sys
import urllib.parse
from pathlib import Path

SKIP_WALK = {".git", "node_modules", ".venv", "__pycache__", ".local"}
REPO = Path(__file__).resolve().parents[2]
SUFFIX = ".video-artifact.json"
D01 = ".agents/skills/douyin-visual-designer-playbook/SKILL.md"
D03 = ".agents/skills/douyin-video-director-playbook/SKILL.md"
D04 = ".agents/skills/tiktok-video-director-playbook/SKILL.md"
D05 = ".agents/skills/douyin-video-teardown-playbook/SKILL.md"
D06 = ".agents/skills/tiktok-video-teardown-playbook/SKILL.md"
D29 = ".agents/skills/hook-master-review/SKILL.md"
D35 = "docs/双平台短视频编导可拍脚本工作流.md"
D_STATUS = "docs/竞品交接提案状态与事实用途规范.md"
DOCS = (D01, D03, D04, D05, D06, D29, D35, D_STATUS)

# (doc, line, phrase) -- every piece (split on 、，, and spaces) must be on that line.
PINS = [
    (D01, 16, "可追溯来源、演示输入、不能编造"),
    (D01, 229, "口径、避免同一指标两种算法"), (D01, 230, "置信度、谁去验证"),
    (D04, 159, "COD 退货率"), (D04, 168, "只看订单转化不看签收"),
    (D03, 10, "scripts/render_real_footage.py、新的输出目录"),
    (D03, 14, "不得据此放宽当前提案的阻断或待核状态"),
    (D03, 49, "七类"), (D03, 74, "商品确定性 <3 分的不排期"), (D03, 89, "至少 3 个钩子变体"),
    (D03, 106, "搜索词 3 个"), (D03, 149, "[平台]-[日期]-[商品]-[脚本编号]-[镜号]-[版本]"),
    (D04, 95, "结构差异点"), (D04, 121, "提前 6–8 周"),
    (D04, 176, "语言/货币与度量衡/场景与模特/文化符号与梗"),
    (D05, 40, "八段缺一不可"), (D05, 61, "五项"), (D05, 88, "口径一经确定不得中途更改"),
    (D06, 44, "四档之一"), (D06, 105, "口径一经确定不得中途更改"),
    (D06, 121, "COD 场景下的履约兼容性"), (D06, 159, "六项齐全"),
    (D29, 10, "State what was actually reviewed"),
    (D29, 12, "labeled proposed、reshoot proposals"),
    (D29, 13, "Never promise views、sales or virality"),
    (D35, 23, "实际返回的目录信息、ID按字符串保留"), (D35, 24, "素材可见内容"), (D35, 25, "商家声称"),
    (D35, 26, "我方生产事实"), (D35, 28, "未配置保持null"),
    (D35, 32, "每商品至少3个完整首3秒钩子"), (D35, 34, "一个明确CTA、分镜从0秒连续到总时长"),
    (D35, 36, "中文不超过5字/秒、印尼语不超过3词/秒"), (D35, 38, "“[价格]”“待补材质”"),
    (D35, 40, "3个搜索词候选、不称已定坑"), (D35, 48, "到样、实拍、母语签字、发布、指标提升"),
    (D35, 54, "真实结果均null"),
    (D_STATUS, 9, "BLOCK_COMPARISON、BLOCKED"),
    (D_STATUS, 10, "PENDING_EVIDENCE、PENDING、RESEARCH_ONLY"),
    (D_STATUS, 11, "PASS_RESEARCH、RESEARCH_ONLY"),
]
# (doc, header line, expected row count) -- first-column cells are parsed at run time.
TABLES = {"topic_sources": (D03, 51, 7), "structural_diff": (D04, 86, 6),
          "sections": (D05, 42, 8), "fields_douyin": (D05, 63, 5),
          "tiers": (D06, 46, 4), "fields_tiktok": (D06, 161, 6)}
STORYBOARD_HEADER = (D03, 96, 7)
BUZZ_LINES = [(D05, 75), (D06, 171)]
BUZZ_EXPECTED = 4
LOCAL_LAYERS = {"language": "语言", "currency_units": "货币", "scene_people": "场景",
                "cultural_symbols": "文化符号"}  # D04 L176 layer -> pinned word
SCOPES = {"catalog": 23, "visible_material": 24, "merchant_claims": 25, "our_production": 26}
RENDER_TOOL = "scripts/render_real_footage.py"
# Strictness, loosest first. Proposal statuses (D_STATUS L9-11) rank with the handoff minimum
# they map to: BLOCK_COMPARISON = BLOCKED, PENDING_EVIDENCE = PENDING, PASS_RESEARCH = RESEARCH_ONLY.
# PENDING may never relax to RESEARCH_ONLY (D_STATUS L10), so PENDING ranks stricter.
STATUS_RANK = {"READY": 0, "RESEARCH_ONLY": 1, "PASS_RESEARCH": 1, "PENDING": 2,
               "PENDING_EVIDENCE": 2, "BLOCKED": 3, "BLOCK_COMPARISON": 3}
STATUS_NAMES = "BLOCKED|PENDING|READY|RESEARCH_ONLY|BLOCK_COMPARISON|PENDING_EVIDENCE|PASS_RESEARCH"
PLATFORMS = ("douyin", "tiktok")
KINDS = ("script", "teardown", "hook_review")
STAGES = ("design", "trial_shoot", "live")
CONFIDENCE = ("high", "medium", "low")
COPYABILITY = ("高", "中", "低")
MODALITIES = ("video_audio", "frames_asr", "script_storyboard", "idea")
FOOTAGE = {"video_audio", "frames_asr"}
TIME_SOURCES = ("observed", "supplied", "proposed")
RATE_CAP = {"zh": 5.0, "id": 3.0}
FESTIVAL_MIN_DAYS = 42  # 6 weeks (D04 L121)
SHA256 = re.compile(r"[0-9a-f]{64}")
ASSET_NAME = re.compile(r"[^-\s]+-(\d{8})-[^-\s]+-[^-\s]+-[^-\s]+-[^-\s]+")
PLACEHOLDER = re.compile(r"[\[【［][^\]】］]{0,24}[\]】］]|待\s*补|待\s*定|\bTBD\b|XXX", re.I)
CJK = re.compile(r"[㐀-鿿]")
WORD = re.compile(r"[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*")
WS = re.compile(r"\s+")
# Matched on whitespace-free casefolded text. Numbers may carry separators and currency signs
# ("100,000", "$10,000", "10万"), so the gap between verb and object allows them.
NUM = r"[0-9.,，$€£¥￥%+万千百亿wk]"
PROMISES = [re.compile(p) for p in (
    rf"(保证|确保|包|必定|一定|稳)能?{NUM}{{0,12}}?(上热门|爆|火|出单|卖爆|百万播放|播放破|播放|销量|涨粉)",
    rf"(guarantee[ds]?|promise[ds]?|willgo|willbe|surefire)[\w.,$€£¥￥%+]{{0,24}}?"
    rf"(viral|views|sales|virality|million)",
    r"(guarantee[ds]?|promise[ds]?)[$€£¥￥]\d",
)]
# Negation must sit right before the promise: only whitespace between, never clause punctuation
# ("不，确保出单" is a promise). English words need a word boundary ("casino" is not "no").
NEGATION_ZH = re.compile(r"(不|不能|不会|未|无|绝不|并不)$")
NEGATION_EN = re.compile(r"(?<![a-z0-9'’])(no|not|never|cannot|dont|doesnt|wont|cant|[a-z]+n['’]t)\s*$")


class SourceError(Exception):
    pass


def norm(s):
    return WS.sub("", s)


class Sources:
    def __init__(self, root):
        self.lines = {}
        for doc in DOCS:
            path = Path(root) / doc
            try:
                self.lines[doc] = path.read_text(encoding="utf-8").splitlines()
            except (OSError, UnicodeDecodeError) as e:
                raise SourceError(f"rule source unreadable: {path} ({e})")

    def line(self, doc, n):
        lines = self.lines[doc]
        return lines[n - 1] if 0 < n <= len(lines) else ""

    def pin(self, doc, n, phrase):
        text = self.line(doc, n)
        for piece in re.split(r"[、，,]+", phrase):
            piece = piece.strip()
            if piece and norm(piece) not in norm(text):
                raise SourceError(f"pinned phrase {piece!r} not found at {doc} L{n}")

    def table(self, doc, header, expected):
        """First-column cells of the markdown table whose header is on line `header`."""
        if not self.line(doc, header).startswith("|") or not self.line(doc, header + 1).startswith("|"):
            raise SourceError(f"table header not found at {doc} L{header}")
        cells, n = [], header + 2
        while self.line(doc, n).startswith("|"):
            cell = self.line(doc, n).split("|")[1]
            cells.append(cell.replace("**", "").replace("`", "").strip())
            n += 1
        if len(cells) != expected:
            raise SourceError(f"table at {doc} L{header} has {len(cells)} rows, pinned {expected}")
        return cells


def build_rules(src):
    for doc, n, phrase in PINS:
        src.pin(doc, n, phrase)
    rules = {k: src.table(*v) for k, v in TABLES.items()}
    doc, n, expected = STORYBOARD_HEADER
    cols = [c.strip() for c in src.line(doc, n).split("|") if c.strip()]
    if len(cols) != expected:
        raise SourceError(f"storyboard header at {doc} L{n} has {len(cols)} columns, pinned {expected}")
    rules["storyboard_cols"] = cols
    for doc, n in BUZZ_LINES:
        words = re.findall(r'"([^"]+)"', src.line(doc, n))
        if len(words) != BUZZ_EXPECTED:
            raise SourceError(f"buzzword list at {doc} L{n} has {len(words)} terms, pinned {BUZZ_EXPECTED}")
        rules.setdefault("buzz", [])
        rules["buzz"] += [w for w in words if w not in rules["buzz"]]
    layer_line = norm(src.line(D04, 176))
    for word in LOCAL_LAYERS.values():
        if word not in layer_line:
            raise SourceError(f"localization layer {word!r} not found at {D04} L176")
    return rules


# ---------- type-safe helpers ----------
def blank(v):
    return not isinstance(v, str) or not v.strip()


def one_of(v, choices):
    """Membership that never raises: non-strings (lists, dicts, None) are simply not members."""
    return isinstance(v, str) and v.strip() in choices


def clean(v):
    """Stripped string, or None for any non-string (so lists/dicts can never reach a set lookup)."""
    return v.strip() if isinstance(v, str) else None


def number(v):
    """A finite JSON number. json.loads accepts Infinity/-Infinity/NaN; those are never numbers here."""
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def non_finite(v):
    return isinstance(v, float) and not math.isfinite(v)


def obj(doc, key, fails, row, required=True):
    v = doc.get(key)
    if v is None and not required:
        return None
    if not isinstance(v, dict):
        fails.append(f"FAIL {row} {key} must be an object")
        return None
    return v


def obj_list(doc, key, fails, row, required=True):
    v = doc.get(key)
    if v is None and not required:
        return []
    if not isinstance(v, list) or not all(isinstance(x, dict) for x in v):
        fails.append(f"FAIL {row} {key} must be a list of objects")
        return []
    return v


def str_list(doc, key, fails, row, required=True):
    v = doc.get(key)
    if v is None and not required:
        return []
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        fails.append(f"FAIL {row} {key} must be a list of strings")
        return []
    return v


def valid_url(ref):
    try:
        u = urllib.parse.urlsplit(ref)
        u.port  # raises ValueError on a bad port
    except ValueError:
        return False
    return u.scheme in ("http", "https") and bool(u.hostname) and not WS.search(ref)


def parse_date(v):
    if not isinstance(v, str):
        return None
    try:
        return datetime.date.fromisoformat(v.strip())
    except ValueError:
        return None


# ---------- common rules ----------
def check_r06(doc, fails):
    row = "R06"
    sources = doc.get("sources")
    demo = doc.get("demo_input") is True
    if demo and blank(doc.get("demo_label")):
        fails.append(f"FAIL {row} demo_input needs a non-blank demo_label ({D01} L16)")
    if sources is None and not demo:
        fails.append(f"FAIL {row} no sources and no labelled demo input ({D01} L16)")
    elif sources is not None:
        if not isinstance(sources, list) or not all(isinstance(s, dict) for s in sources):
            fails.append(f"FAIL {row} sources must be a list of objects")
        elif not sources and not demo:
            fails.append(f"FAIL {row} sources is empty and no labelled demo input ({D01} L16)")
        else:
            for i, s in enumerate(sources):
                ref = s.get("ref")
                if blank(ref):
                    fails.append(f"FAIL {row} sources[{i}].ref is blank")
                elif re.match(r"\s*[a-z][a-z0-9+.-]*://", ref, re.I) and not valid_url(ref.strip()):
                    fails.append(f"FAIL {row} sources[{i}].ref is a malformed URL: {ref!r}")
    for key in ("metrics", "live_metrics"):
        m = doc.get(key)
        if m is None:
            continue
        if not isinstance(m, dict):
            fails.append(f"FAIL {row} {key} must be an object")
            continue
        for name, v in m.items():
            if v is None:
                continue
            if not isinstance(v, dict) or not number(v.get("value")) or blank(v.get("source")):
                fails.append(f"FAIL {row} {key}.{name} is not null and lacks a finite numeric value + source "
                             f"(unmeasured KPIs stay null, {D01} L16)")


def check_r20(doc, fails):
    row = "R20"
    for key in ("metrics", "live_metrics"):
        m = doc.get(key)
        if not isinstance(m, dict):
            continue
        for name, v in m.items():
            low = norm(name).casefold()
            if low in ("return_rate", "returnrate", "退货率"):
                fails.append(f"FAIL {row} {key}.{name} mixes COD and overall returns; use cod_return_rate "
                             f"and overall_return_rate ({D04} L159)")
            if low in ("ctr", "cvr") and isinstance(v, dict) and blank(v.get("definition")):
                fails.append(f"FAIL {row} {key}.{name} needs an aligned definition ({D01} L229)")
    for i, j in enumerate(obj_list(doc, "judgements", fails, row, required=False)):
        if not one_of(j.get("confidence"), CONFIDENCE):
            fails.append(f"FAIL {row} judgements[{i}].confidence {j.get('confidence')!r} "
                         f"not high|medium|low ({D01} L230)")
        if blank(j.get("verification_owner")):
            fails.append(f"FAIL {row} judgements[{i}] lacks verification_owner ({D01} L230)")


# ---------- script rules ----------
def check_r41(doc, fails):
    row = "R41"
    render = obj(doc, "render", fails, row, required=False)
    if render is not None:
        if clean(render.get("tool")) != RENDER_TOOL:
            fails.append(f"FAIL {row} render.tool {render.get('tool')!r} is not {RENDER_TOOL} ({D03} L10)")
        dirs = str_list(render, "output_dirs", fails, row)
        if not dirs or any(blank(d) for d in dirs):
            fails.append(f"FAIL {row} render.output_dirs must list one non-blank dir per version")
        seen = set()
        for d in dirs:
            key = os.path.normcase(os.path.normpath(d.strip().replace("\\", "/"))).rstrip("/\\")
            if key in seen:
                fails.append(f"FAIL {row} render output dir reused: {d!r} ({D03} L10)")
            seen.add(key)
    handoff = obj(doc, "competitor_handoff", fails, row, required=False)
    if handoff is not None:
        up, own = handoff.get("upstream_status"), handoff.get("status")
        up_k = up.strip().upper() if isinstance(up, str) else None
        own_k = own.strip().upper() if isinstance(own, str) else None
        if up_k not in STATUS_RANK or own_k not in STATUS_RANK:
            fails.append(f"FAIL {row} handoff statuses {up!r}/{own!r} must be one of {STATUS_NAMES} "
                         f"({D_STATUS} L7-11)")
        elif STATUS_RANK[own_k] < STATUS_RANK[up_k]:
            fails.append(f"FAIL {row} handoff status {own_k} is looser than upstream {up_k} "
                         f"({D03} L14; {D_STATUS} L13)")


def shot_time(shot):
    t = shot.get("时间")
    if isinstance(t, dict) and number(t.get("start")) and number(t.get("end")):
        return t["start"], t["end"]
    return None


def check_r42(doc, rules, fails, product_ids):
    row = "R42"
    platform = clean(doc.get("platform"))
    if not one_of(doc.get("topic_source"), rules["topic_sources"]):
        fails.append(f"FAIL {row} topic_source {doc.get('topic_source')!r} is not one of the seven "
                     f"({D03} L49-59): {', '.join(rules['topic_sources'])}")
    score = doc.get("certainty_score")
    if not number(score) or not 1 <= score <= 5:
        fails.append(f"FAIL {row} certainty_score {score!r} must be a number 1-5")
    elif doc.get("scheduled") is True and score < 3:
        fails.append(f"FAIL {row} scheduled with certainty_score {score} < 3 ({D03} L74)")
    if not isinstance(doc.get("scheduled"), bool):
        fails.append(f"FAIL {row} scheduled must be true or false")
    hooks = obj_list(doc, "hooks", fails, row)
    if isinstance(doc.get("hooks"), list) and not doc["hooks"]:
        fails.append(f"FAIL {row} hooks is empty; every product needs >= 3 hooks ({D03} L89)")
    per_product = {}
    for i, h in enumerate(hooks):
        pid = h.get("product_id")
        if isinstance(pid, str) and not pid.strip():
            fails.append(f"FAIL {row} hooks[{i}].product_id is blank")
            continue
        if blank(h.get("shot_action")) or blank(h.get("line")):
            fails.append(f"FAIL {row} hooks[{i}] needs shot_action and line ({D35} L32)")
        end = h.get("end_s")
        if not number(end) or not 0 < end <= 3:
            fails.append(f"FAIL {row} hooks[{i}].end_s {end!r} must be within the first 3 s ({D35} L34)")
        if isinstance(pid, str):
            per_product[pid.strip()] = per_product.get(pid.strip(), 0) + 1
        else:
            fails.append(f"FAIL {row} hooks[{i}].product_id must be a string")
    for pid in product_ids or list(per_product):
        if per_product.get(pid, 0) < 3:
            fails.append(f"FAIL {row} product {pid!r} has {per_product.get(pid, 0)} hooks, needs >= 3 ({D03} L89)")
    for pid in per_product:
        if product_ids and pid not in product_ids:
            fails.append(f"FAIL {row} hook product {pid!r} has no fact card")
    shots = obj_list(doc, "storyboard", fails, row)
    if not shots:
        fails.append(f"FAIL {row} storyboard is empty")
    for i, s in enumerate(shots):
        for col in rules["storyboard_cols"]:
            if col == "时间":
                if shot_time(s) is None:
                    fails.append(f"FAIL {row} storyboard[{i}].时间 needs numeric start and end")
            elif blank(s.get(col)):
                fails.append(f"FAIL {row} storyboard[{i}] column {col!r} is blank ({D03} L96)")
    cta = doc.get("cta")
    if blank(cta):
        fails.append(f"FAIL {row} cta must be one non-blank string ({D35} L34)")
    if platform == "douyin":
        words = str_list(doc, "search_words", fails, row)
        distinct = {norm(w).casefold() for w in words if not blank(w)}
        if len(words) != 3 or len(distinct) != 3:
            fails.append(f"FAIL {row} douyin needs exactly 3 distinct search_words ({D03} L106)")
        if clean(doc.get("search_words_status")) != "candidate":
            fails.append(f"FAIL {row} search_words_status must be 'candidate', never claimed ({D35} L40)")
    if isinstance(doc.get("asset_names"), list) and not doc["asset_names"]:
        fails.append(f"FAIL {row} asset_names is empty; name every asset ({D03} L149)")
    for i, name in enumerate(str_list(doc, "asset_names", fails, row)):
        m = ASSET_NAME.fullmatch(name.strip())
        if not m or parse_date(f"{m.group(1)[:4]}-{m.group(1)[4:6]}-{m.group(1)[6:]}") is None:
            fails.append(f"FAIL {row} asset_names[{i}] {name!r} does not match "
                         f"[平台]-[YYYYMMDD]-[商品]-[脚本编号]-[镜号]-[版本] ({D03} L149)")


def check_r44(doc, rules, fails):
    row = "R44"
    if clean(doc.get("platform")) != "tiktok":
        return False
    loc = obj(doc, "localization", fails, row)
    if loc is not None:
        for key, word in LOCAL_LAYERS.items():
            if blank(loc.get(key)):
                fails.append(f"FAIL {row} localization.{key} ({word}) is not stated ({D04} L176)")
    diff = obj(doc, "structural_diff", fails, row)
    if diff is not None:
        given = {norm(k): v for k, v in diff.items()}
        for dim in rules["structural_diff"]:
            if blank(given.get(norm(dim))):
                fails.append(f"FAIL {row} structural_diff {dim!r} is empty ({D04} L86-95)")
    fest = obj(doc, "festival", fails, row, required=False)
    if fest is not None:
        day, start = parse_date(fest.get("date")), parse_date(fest.get("start_date"))
        if day is None or start is None:
            fails.append(f"FAIL {row} festival date/start_date must be ISO dates")
        elif (day - start).days < FESTIVAL_MIN_DAYS:
            fails.append(f"FAIL {row} festival lead time {(day - start).days} days < 6 weeks ({D04} L121)")
    return True


def check_r51(doc, fails):
    row = "R51"
    stage = clean(doc.get("stage"))
    cards = obj_list(doc, "fact_cards", fails, row)
    if not cards:
        fails.append(f"FAIL {row} fact_cards is empty ({D35} L21)")
    ids = []
    for i, c in enumerate(cards):
        for key in ("product_id", "shop_id"):
            v = c.get(key)
            if key == "shop_id" and v is None:
                continue
            if blank(v):
                fails.append(f"FAIL {row} fact_cards[{i}].{key} must be a non-blank string ({D35} L23)")
        if isinstance(c.get("product_id"), str) and c["product_id"].strip():
            ids.append(c["product_id"].strip())
        src = c.get("source")
        if not isinstance(src, dict) or any(blank(src.get(k)) for k in ("file", "captured_at", "json_pointer")):
            fails.append(f"FAIL {row} fact_cards[{i}].source needs file, captured_at, json_pointer ({D35} L21)")
        elif not isinstance(src.get("sha256"), str) or not SHA256.fullmatch(src["sha256"].strip().lower()):
            fails.append(f"FAIL {row} fact_cards[{i}].source.sha256 is not a SHA-256 hex digest")
        scopes = c.get("scopes")
        if not isinstance(scopes, dict):
            fails.append(f"FAIL {row} fact_cards[{i}].scopes must be an object")
        else:
            for scope, line in SCOPES.items():
                if not isinstance(scopes.get(scope), dict):
                    fails.append(f"FAIL {row} fact_cards[{i}].scopes.{scope} missing ({D35} L{line})")
        pub = c.get("publish_product_id", "missing")
        if pub == "missing":
            fails.append(f"FAIL {row} fact_cards[{i}].publish_product_id must be present (null until live)")
        elif pub is not None and (stage != "live" or blank(pub)):
            fails.append(f"FAIL {row} fact_cards[{i}].publish_product_id {pub!r} must stay null before "
                         f"live, and be a string when set ({D35} L28)")
    shots = [s for s in doc.get("storyboard", []) if isinstance(s, dict)] \
        if isinstance(doc.get("storyboard"), list) else []
    lang = clean(doc.get("language"))
    if lang not in RATE_CAP:
        fails.append(f"FAIL {row} language {doc.get('language')!r} must be zh or id ({D35} L36)")
    t = 0
    for i, s in enumerate(shots):
        st = shot_time(s)
        if st is None:
            t_raw = s.get("时间")
            if isinstance(t_raw, dict) and any(non_finite(t_raw.get(k)) for k in ("start", "end")):
                fails.append(f"FAIL {row} storyboard[{i}].时间 is not finite (Infinity/NaN would bypass "
                             f"the speech-rate cap, {D35} L36)")
            continue  # other shapes are reported by R42
        start, end = st
        if start != t:
            fails.append(f"FAIL {row} storyboard[{i}] starts at {start}, expected {t} (cuts must run "
                         f"continuously from 0, {D35} L34)")
        if end <= start:
            fails.append(f"FAIL {row} storyboard[{i}] ends at {end}, not after its start {start}")
            continue
        t = end
        speech = s.get("口播/字幕")
        if isinstance(speech, str) and lang in RATE_CAP:
            load = len(CJK.findall(speech)) if lang == "zh" else len(WORD.findall(speech))
            if load / (end - start) > RATE_CAP[lang]:
                fails.append(f"FAIL {row} storyboard[{i}] speech load {load / (end - start):.1f}/s over "
                             f"{lang} cap {RATE_CAP[lang]:g}/s ({D35} L36)")
    texts = []
    if isinstance(doc.get("cta"), str):
        texts.append(("cta", doc["cta"]))
    for i, h in enumerate(doc.get("hooks", []) if isinstance(doc.get("hooks"), list) else []):
        if isinstance(h, dict) and isinstance(h.get("line"), str):
            texts.append((f"hooks[{i}].line", h["line"]))
    for i, s in enumerate(shots):
        if isinstance(s.get("口播/字幕"), str):
            texts.append((f"storyboard[{i}].口播/字幕", s["口播/字幕"]))
    for where, text in texts:
        m = PLACEHOLDER.search(text)
        if m:
            fails.append(f"FAIL {row} placeholder {m.group(0)!r} in {where} ({D35} L38)")
    return ids


def check_r52(doc, fails):
    row = "R52"
    stage = doc.get("stage")
    if not one_of(stage, STAGES):
        fails.append(f"FAIL {row} stage {stage!r} must be design|trial_shoot|live")
        return
    stage = stage.strip()
    acc = obj(doc, "acceptance", fails, row)
    if acc is not None:
        for key in ("script_design", "trial_shoot", "native_signoff", "published"):
            if not isinstance(acc.get(key), bool):
                fails.append(f"FAIL {row} acceptance.{key} must be true or false")
        locked = {"design": ("trial_shoot", "native_signoff", "published"),
                  "trial_shoot": ("published",), "live": ()}[stage]
        for key in locked:
            if acc.get(key) is not False:
                fails.append(f"FAIL {row} acceptance.{key} pre-checked at stage {stage} ({D35} L48)")
    if stage != "live":
        live = doc.get("live_metrics", {})
        if not isinstance(live, dict):
            fails.append(f"FAIL {row} live_metrics must be an object")
        else:
            for name, v in live.items():
                if v is not None:
                    fails.append(f"FAIL {row} live_metrics.{name} must stay null at stage {stage} ({D35} L54)")


# ---------- teardown ----------
def check_r45(doc, rules, fails, baselines):
    row = "R45"
    platform = clean(doc.get("platform"))
    sections = obj(doc, "sections", fails, row)
    if sections is not None:
        given = {norm(k): v for k, v in sections.items()}
        for name in rules["sections"]:
            if blank(given.get(norm(name))):
                fails.append(f"FAIL {row} section {name!r} is missing or blank ({D05} L40-51)")
    fields = rules["fields_tiktok"] if platform == "tiktok" else rules["fields_douyin"]
    elements = obj_list(doc, "elements", fails, row)
    if isinstance(doc.get("elements"), list) and not doc["elements"]:
        fails.append(f"FAIL {row} elements is empty; a teardown lists at least one element "
                     f"({D05} L61 / {D06} L159)")
    buzz = [norm(b).casefold() for b in rules["buzz"]]
    for i, e in enumerate(elements):
        given = {norm(k): v for k, v in e.items()}
        for f in fields:
            if blank(given.get(norm(f))):
                fails.append(f"FAIL {row} elements[{i}] field {f!r} is blank ({D05} L61 / {D06} L159)")
        if not one_of(given.get("可复制度"), COPYABILITY):
            fails.append(f"FAIL {row} elements[{i}] 可复制度 {given.get('可复制度')!r} not 高/中/低")
        if platform == "tiktok":
            if not one_of(given.get("本地化改造难度"), rules["tiers"]):
                fails.append(f"FAIL {row} elements[{i}] 本地化改造难度 {given.get('本地化改造难度')!r} "
                             f"not one of {'/'.join(rules['tiers'])} ({D06} L44-51)")
            if blank(given.get(norm("COD 履约兼容性"))):
                fails.append(f"FAIL {row} elements[{i}] lacks a COD 履约兼容性 note ({D06} L121)")
        for k, v in e.items():
            if isinstance(v, str):
                flat = norm(v).casefold()
                for b, raw in zip(buzz, rules["buzz"]):
                    if b in flat:
                        fails.append(f"FAIL {row} elements[{i}].{k} uses empty buzzword {raw!r} ({D05} L75)")
    base, digest = doc.get("viral_baseline"), doc.get("viral_baseline_sha256")
    if blank(base):
        fails.append(f"FAIL {row} viral_baseline must state the fixed viral criterion ({D05} L88)")
    elif not isinstance(digest, str) or digest.strip().lower() != hashlib.sha256(base.encode("utf-8")).hexdigest():
        fails.append(f"FAIL {row} viral_baseline_sha256 does not match viral_baseline (baseline changed?)")
    else:
        tracker = doc.get("tracker_id")
        if isinstance(tracker, str) and tracker.strip():
            prev = baselines.setdefault(tracker.strip(), digest.strip().lower())
            if prev != digest.strip().lower():
                fails.append(f"FAIL {row} tracker {tracker.strip()!r} changed its viral baseline ({D05} L88)")
        elif tracker is not None:
            fails.append(f"FAIL {row} tracker_id must be a non-blank string")


# ---------- hook review ----------
def strings(v, path="$"):
    if isinstance(v, str):
        yield path, v
    elif isinstance(v, dict):
        for k, x in v.items():
            yield from strings(x, f"{path}.{k}")
    elif isinstance(v, list):
        for i, x in enumerate(v):
            yield from strings(x, f"{path}[{i}]")


def check_r48(doc, fails):
    row = "R48"
    mods = doc.get("reviewed_modalities")
    if (not isinstance(mods, list) or not mods
            or not all(one_of(m, MODALITIES) for m in mods)
            or len({m.strip() for m in mods}) != len(mods)):
        fails.append(f"FAIL {row} reviewed_modalities must list distinct values from "
                     f"{'|'.join(MODALITIES)} ({D29} L10)")
        mods = []
    footage = bool(FOOTAGE & {m.strip() for m in mods})
    for i, c in enumerate(obj_list(doc, "clip_refs", fails, row, required=False)):
        src = c.get("time_source")
        if not one_of(src, TIME_SOURCES):
            fails.append(f"FAIL {row} clip_refs[{i}].time_source {src!r} not observed|supplied|proposed ({D29} L12)")
        elif src.strip() == "observed" and not footage:
            fails.append(f"FAIL {row} clip_refs[{i}] claims an observed timestamp but no footage was reviewed ({D29} L10)")
    for i, s in enumerate(obj_list(doc, "new_shots", fails, row, required=False)):
        if clean(s.get("label")) != "reshoot_proposal":
            fails.append(f"FAIL {row} new_shots[{i}] must be labelled reshoot_proposal ({D29} L12)")
    for path, text in strings(doc):
        flat, where = flatten(text)
        hit = False
        for rx in PROMISES:
            for m in rx.finditer(flat):
                if not negated(text[:where[m.start()]]):
                    hit = True
                    break
            if hit:
                break
        if hit:
            fails.append(f"FAIL {row} {path} promises views/sales/virality: {text!r} ({D29} L13)")


def flatten(text):
    """Whitespace-free casefolded text plus, per flat char, its index in the original text."""
    out, where = [], []
    for i, ch in enumerate(text):
        if not ch.isspace():
            folded = ch.casefold()
            out.append(folded)
            where += [i] * len(folded)
    return "".join(out), where


def negated(prefix):
    """True when the text right before a promise is a negation word (whitespace only between)."""
    low = prefix.casefold()
    return bool(NEGATION_ZH.search(norm(low)) or NEGATION_EN.search(low))


# ---------- driver ----------
def check_doc(doc, rules, baselines):
    fails, rows = [], []
    kind, platform = doc.get("kind"), doc.get("platform")
    if not one_of(kind, KINDS):
        return [f"FAIL R06 kind {kind!r} must be script|teardown|hook_review"], []
    if not one_of(platform, PLATFORMS):
        fails.append(f"FAIL R42 platform {platform!r} must be douyin|tiktok")
    kind = kind.strip()

    def run(row, fn, *a):
        before = len(fails)
        out = fn(*a)
        rows.append((row, len(fails) == before))
        return out
    run("R06", check_r06, doc, fails)
    run("R20", check_r20, doc, fails)
    if kind == "script":
        run("R41", check_r41, doc, fails)
        ids = run("R51", check_r51, doc, fails)
        run("R42", check_r42, doc, rules, fails, ids)
        if clean(platform) == "tiktok":
            run("R44", check_r44, doc, rules, fails)
        run("R52", check_r52, doc, fails)
    elif kind == "teardown":
        run("R45", check_r45, doc, rules, fails, baselines)
    else:
        run("R48", check_r48, doc, fails)
    return fails, rows


def find_files(root):
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_WALK)
        for f in sorted(files):
            if f.endswith(SUFFIX):
                yield Path(base) / f


def run(paths, sources_root):
    try:
        rules = build_rules(Sources(sources_root))
    except SourceError as e:
        print(f"ERROR {e}")
        return 2
    print(f"PASS source pins: {len(PINS)} phrases, {len(TABLES) + 1} tables, "
          f"{len(rules['buzz'])} buzzwords found on their cited lines")
    status, baselines = 0, {}
    for path in paths:
        try:
            doc = json.loads(Path(path).read_text(encoding="utf-8"))
            if not isinstance(doc, dict):
                raise ValueError("top level is not an object")
        except (OSError, ValueError) as e:
            print(f"ERROR unreadable delivery {path}: {e}")
            status = 2
            continue
        fails, rows = check_doc(doc, rules, baselines)
        for f in fails:
            print(f"{f}  [{path}]")
        for row, ok in rows:
            if ok:
                print(f"PASS {row} {path}")
        if fails and status == 0:
            status = 1
    print(f"SUMMARY {len(paths)} delivery file(s) checked; exit {status}")
    return status


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=str(REPO))
    ap.add_argument("--file", action="append", default=[])
    ap.add_argument("--sources-root", default=str(REPO))
    a = ap.parse_args(argv)
    paths = [Path(p) for p in a.file] or list(find_files(a.root))
    return run(paths, a.sources_root)


if __name__ == "__main__":
    sys.exit(main())
