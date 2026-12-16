"""Rule checks R38 R40: copy compliance lint (ecommerce copy, blind-box disclosure).

Rule source: audit work/ws-2026-12-10-arch5/audit-5d-art-codify.md, class (a) rows that name
this script. Canonical files (D-numbers from the audit inventory):
  D12 = .agents/skills/ecommerce-detail-page-generator-zh/references/compliance-rules.md
  D18 = .agents/skills/ecommerce-visual-planning-skill/SKILL.md
  D19 = .agents/skills/ecommerce-visual-planning-skill/SKILL.en.md
  D26 = .agents/skills/ecommerce-visual-planning-skill/references/compliance-rules.md

D12 line numbers: the audit cites D12 L143-157; PR #58 (X07) removed the duplicate D12 L5-141,
so on dt-project the same text is D12 L5-19 and the pins below use the current lines (audit - 138).
Likewise the audit's D19 L217/L222 are D19 L213/L218 on dt-project (same KV5 text).

Every word list below is copied from its cited source line. At run time each term is looked up on
that exact line (source pin); a term that is no longer there stops the run with exit 2, so the
lists cannot drift from the rules or be loosened silently. Disclaimer templates are read from
the D26 code blocks at run time.

A delivery is one JSON file named *.copy-compliance.json:

  {"category": "general | ordinary_food | health_food | cosmetics | fitness_equipment |
                electronics | blind_box",
   "risk_level": "low | medium | high",
   "compliance_note": "...",            # required when risk_level is medium or high (D12 L145)
   "copy": ["copy line", ...],          # every text that ships: titles, selling points, captions
   "image_prompts": ["...", ...],       # optional; linted like copy
   "claims": [{"text", "kind": "data | certification | sales", "strength", "evidence_source",
               + the kind's metadata}],
   "exemptions": [{"phrase", "basis", "evidence"}],   # D26 L50-59 cases only
   "qualified_terms": {"term": "certificate / registration no."},  # only for (无资质) terms
   "approved_functions": ["..."],        # health_food: exact approved function wording
   "disclaimers": ["..."],
   "blind_box": {...}}                   # required when category is blind_box (see R40)

R38 (D12 L143-157; D26 L39-140, L244-366):
  - absolute words (D26 L65-69) fail in copy unless an exemption names the containing phrase,
    a D26 L50-59 basis and non-blank evidence;
  - medical terms (D26 L128-132) and effect guarantees (D26 L138) fail for every category;
    terms the source marks (无资质)/(无特证)/(无依据) pass only with a qualified_terms entry;
  - category lists: ordinary food D26 L256-261, health food D26 L296-300 (beauty/immunity/sleep
    words only when listed verbatim in approved_functions; blood-sugar, heat and slimming words
    always fail), cosmetics D26 L316, L320-324, fitness D26 L338-342, 3C D26 L363-365
    (防水 needs an IP rating on the same line);
  - citation metadata (D26 L91-107): a number with 小时/倍/%, 未检出, 认证/证书, 销量第一 or
    N万人选择 must sit inside a claim of the right kind whose text is in that copy line; data
    needs test_org + report_no + test_conditions, certification needs cert_org + cert_no,
    sales needs stat_source + stat_period + stat_scope;
  - mandatory disclaimers: ordinary food D26 L273-276, health food D26 L304-308, fitness
    D26 L346-351 (every template line present verbatim);
  - claim strength (D12 L153-157): strong needs evidence_source user_provided; moderate needs
    user_provided, visible_product_proof or cautious_wording; soft must not contain 保证;
  - compliance note (D12 L145) when risk_level is medium or high.
R40 (D18 L223, L228; D19 L217, L222; D26 L379-461), category blind_box only:
  - blind_box.disclosures holds the eight D26 L391-398 items, all non-blank;
  - disclosures.probability and blind_box.hidden_probability carry a probability figure
    (N%, N/M or N:M) (D26 L397);
  - blind_box.kv5 (main image KV5) has price, probability, distribution and limited_quantity
    (D18 L223, L228 = D19 L217, L222), probability with a figure;
  - blind_box.detail_modules contains M7 and M8 (D26 L409);
  - blind_box.min_age >= 8, age_label non-blank, guardian_notice names 8, 监护人 and 同意
    (D26 L432-434, L441);
  - hype and minor terms (D26 L417-420, L443) fail in copy and prompts; 一箱必出/端箱包隐藏 pass
    only with a non-blank blind_box.box_guarantee_mechanism (D26 L420);
  - image prompts contain no 致敬 and none of blind_box.ip_names (character or artist names)
    (D26 L467, L469).
Not mechanised (stays human review): implied effect by picture (D26 L141-166), symptom-then-
product sequencing (D26 L257), weakening words on every effect (D26 L136), sourcing grade (L210+).

A field of the wrong JSON type is reported as FAIL for its row, never as a traceback.
No network, no installs, standard library only.

Usage: python -B scripts/rule_checks/check_copy_compliance_lint.py [--root <dir>] [--file <f> ...]
       [--skills-dir <.agents/skills folder>]
Without --file, every *.copy-compliance.json under --root is checked (ignored folders skipped).
Exit 0 = pass (also when no delivery exists; the SUMMARY line says so), 1 = rule failures,
2 = a delivery or a rule source is unreadable, or a pinned term moved.
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

SKIP_WALK = {".git", "node_modules", ".venv", "__pycache__", ".local"}
REPO = Path(__file__).resolve().parents[2]
SUFFIX = ".copy-compliance.json"
D12 = "ecommerce-detail-page-generator-zh/references/compliance-rules.md"
D18 = "ecommerce-visual-planning-skill/SKILL.md"
D19 = "ecommerce-visual-planning-skill/SKILL.en.md"
D26 = "ecommerce-visual-planning-skill/references/compliance-rules.md"
CATEGORIES = ("general", "ordinary_food", "health_food", "cosmetics", "fitness_equipment",
              "electronics", "blind_box")
RISK_LEVELS = ("low", "medium", "high")

# (doc, line, terms) -- each term must be found on that line at run time.
ABSOLUTE = [(D26, 66, "最、最佳、最好、最优、最低价、最便宜、最新、最先进"),
            (D26, 67, "第一、唯一、独家、首创、开创、领导者、领先、冠军"),
            (D26, 68, "国家级、世界级、顶级、极致、终极、完美、无敌"),
            (D26, 69, "绝对、彻底、完全、100%、永久、永不、万能、包治")]
EXEMPT_BASES = {"service_attitude": 52, "business_goal": 53, "self_comparison": 54,
                "usage_tip": 55, "standard_grade": 56, "registered_name": 57,
                "official_award": 58, "time_region_fact": 59}  # D26 line of each case
MEDICAL = [(D26, 128, "失眠、便秘、湿疹、颈椎病、三高"), (D26, 129, "疼痛、发炎、过敏、水肿"),
           (D26, 130, "治疗、根治、修复、康复、消炎"), (D26, 132, "糖尿病人、三高人群专用"),
           (D26, 138, "用完就白、一次见效、保证有效")]
QUALIFIABLE = [(D26, 130, "杀菌"), (D26, 131, "医生推荐、临床验证、药用级、医疗级")]
CATEGORY_TERMS = {
    "ordinary_food": [(D26, 256, "喝走胀闷感、喝出好状态、日常调理"),
                      (D26, 258, "适合糖尿病患者、三高人群"), (D26, 259, "喝了之后、坚持饮用能"),
                      (D26, 261, "增强免疫、改善睡眠、抗氧化、排毒")],
    "health_food": [(D26, 297, "降血糖、稳血糖、控糖友好、糖友可吃"), (D26, 298, "不上火、祛火、清热、解毒"),
                    (D26, 300, "瘦身、减脂、燃脂")],
    "cosmetics": [(D26, 316, "医学、处方、药妆、医美"), (D26, 320, "药妆、医学护肤"),
                  (D26, 321, "消炎、杀菌、抗敏"), (D26, 322, "祛痘、去疤、生发")],
    "fitness_equipment": [(D26, 338, "腰酸背痛、颈椎痛、关节痛"), (D26, 339, "骨盆前倾、脊柱侧弯、椎间盘"),
                          (D26, 340, "修复、治疗、康复、矫正"), (D26, 341, "恢复、找回")],
    "electronics": [(D26, 365, "适配所有机型")],
}
CATEGORY_QUALIFIABLE = {
    "cosmetics": [(D26, 320, "械字号"), (D26, 321, "抑菌"), (D26, 323, "美白"), (D26, 324, "干细胞、基因、纳米")],
    "fitness_equipment": [(D26, 342, "专业级、医疗级")],
    "electronics": [(D26, 363, "军工级、航天级")],
}
APPROVABLE = [(D26, 296, "气色、素颜、美容、养颜、抗衰、嫩肤"), (D26, 299, "提高免疫力、改善睡眠")]
WATERPROOF = (D26, 364, "防水")
IP_RATING = re.compile(r"IP[X\dx]\d", re.I)
DISCLAIMER_HEADINGS = {"ordinary_food": "### 兜底声明", "health_food": "### 必须保留的声明",
                       "fitness_equipment": "### 声明模板"}
CITATION_PINS = [(D26, 103, "检测机构名称、报告编号、测试条件"), (D26, 105, "认证机构全称、证书编号"),
                 (D26, 106, "统计来源、统计期间和范围")]
CITATION_TOKENS = [("data", re.compile(r"\d+(?:\.\d+)?\s*(?:小时|倍|%|％)|未检出")),
                   ("certification", re.compile(r"认证|证书")),
                   ("sales", re.compile(r"销量第一|\d+(?:\.\d+)?\s*万人选择"))]
CITATION_META = {"data": ("test_org", "report_no", "test_conditions"),
                 "certification": ("cert_org", "cert_no"),
                 "sales": ("stat_source", "stat_period", "stat_scope")}
STRENGTH_PINS = [(D12, 7, "中高风险类目必须包含合规提示"), (D12, 17, "强主张必须有用户明确提供的证据"),
                 (D12, 18, "中等主张需要用户提供事实、可见产品证据或谨慎措辞"), (D12, 19, "不能暗示保证结果")]
STRENGTH_SOURCES = {"strong": ("user_provided",),
                    "moderate": ("user_provided", "visible_product_proof", "cautious_wording"),
                    "soft": None}
# R40
BLIND_ITEMS = [("name", 391, "商品名称"), ("type", 392, "商品种类"), ("style", 393, "商品样式"),
               ("draw_rule", 394, "抽取规则"), ("distribution", 395, "商品分布"),
               ("limited_quantity", 396, "限量商品投放数量"), ("probability", 397, "抽取概率"),
               ("value_range", 398, "商品价值范围")]
KV5_PINS = [(D18, 223, "抽取概率公示"), (D18, 228, "抽取概率、商品分布、限量投放数量"),
            (D19, 213, "published draw probability"),
            (D19, 218, "Draw probability, item distribution, and limited-run quantities")]
KV5_KEYS = ("price", "probability", "distribution", "limited_quantity")
MODULE_PIN = (D26, 409, "M7、M8")
MINOR_PINS = [(D26, 432, "不得向未满 8 周岁未成年人销售盲盒"), (D26, 434, "监护人同意"),
              (D26, 441, "适用年龄")]
HYPE = [(D26, 417, "必中、包中"), (D26, 418, "欧皇必备、非酋退散"), (D26, 419, "升值、收藏增值、二级溢价"),
        (D26, 443, "学生党、零花钱")]
HYPE_100 = (D26, 417, "100% 出货")
GUARANTEE_TERMS = (D26, 420, "一箱必出、端箱包隐藏")
IP_PINS = [(D26, 467, "致敬"), (D26, 469, "不得引用受版权保护的角色名或艺术家名")]
PROB = re.compile(r"\d+(?:\.\d+)?\s*[%％]|\d+\s*[/:：]\s*\d+")
PCT = re.compile(r"\d+(?:\.\d+)?\s*(?:%|％)")
HYPE_100_RX = re.compile(r"100\s*[%％]\s*出货")  # spacing/full-width variants of the D26 L417 pin


class SourceError(Exception):
    pass


def split_terms(s):
    return [t for t in s.split("、") if t]


class Sources:
    def __init__(self, skills_dir):
        self.lines = {}
        for doc in (D12, D18, D19, D26):
            path = Path(skills_dir) / doc
            try:
                self.lines[doc] = path.read_text(encoding="utf-8").splitlines()
            except (OSError, UnicodeDecodeError) as e:
                raise SourceError(f"rule source unreadable: {path} ({e})")

    def pin(self, doc, line, terms):
        """Return the terms after proving each one is on the cited line."""
        text = self.lines[doc][line - 1] if line <= len(self.lines[doc]) else ""
        out = split_terms(terms)
        for t in out:
            if t not in text:
                raise SourceError(f"pinned term {t!r} not found at {doc} L{line}")
        return out

    def pin_all(self, table):
        return [t for doc, line, terms in table for t in self.pin(doc, line, terms)]

    def code_block_after(self, heading):
        lines = self.lines[D26]
        for i, line in enumerate(lines):
            if line.strip() == heading:
                j = i + 1
                while j < len(lines) and not lines[j].startswith("```"):
                    j += 1
                k = j + 1
                block = []
                while k < len(lines) and not lines[k].startswith("```"):
                    if lines[k].strip():
                        block.append(lines[k].strip())
                    k += 1
                if block:
                    return block
        raise SourceError(f"disclaimer block {heading!r} not found in {D26}")


def build_rules(src):
    pin_lines = CITATION_PINS + STRENGTH_PINS + KV5_PINS + MINOR_PINS + IP_PINS + [MODULE_PIN]
    for doc, line, phrase in pin_lines:  # sentence pins: phrase pieces must be on the line
        text = src.lines[doc][line - 1] if line <= len(src.lines[doc]) else ""
        for piece in re.split(r"[、，, ]+", phrase):
            if piece and piece not in text:
                raise SourceError(f"pinned phrase {piece!r} not found at {doc} L{line}")
    for key, line, label in BLIND_ITEMS:
        src.pin(D26, line, label)
    for basis, line in EXEMPT_BASES.items():
        if line > len(src.lines[D26]) or not src.lines[D26][line - 1].startswith("|"):
            raise SourceError(f"exemption row for {basis} not found at {D26} L{line}")
    return {
        "absolute": src.pin_all(ABSOLUTE),
        "medical": src.pin_all(MEDICAL),
        "qualifiable": src.pin_all(QUALIFIABLE),
        "category": {c: src.pin_all(t) for c, t in CATEGORY_TERMS.items()},
        "category_qualifiable": {c: src.pin_all(t) for c, t in CATEGORY_QUALIFIABLE.items()},
        "approvable": src.pin_all(APPROVABLE),
        "waterproof": src.pin(*WATERPROOF)[0],
        "disclaimers": {c: src.code_block_after(h) for c, h in DISCLAIMER_HEADINGS.items()},
        "hype": src.pin_all(HYPE) + [src.pin(*HYPE_100)[0]],
        "hype_100": src.pin(*HYPE_100)[0],
        "guarantee": src.pin_all([GUARANTEE_TERMS]),
    }


def blank(v):
    return not isinstance(v, str) or not v.strip()


def str_list(doc, key, fails, row, required=False):
    v = doc.get(key, [] if not required else None)
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        fails.append(f"FAIL {row} {key} must be a list of strings")
        return []
    return v


def spans(text, phrases):
    """Every [start, end) occurrence of each phrase in text."""
    return [(m.start(), m.end()) for p in phrases for m in re.finditer(re.escape(p), text)]


def inside(start, end, span_list):
    return any(s <= start and end <= e for s, e in span_list)


def blind_box_probabilities(doc):
    """Percent tokens disclosed as draw probability (R40 fields), whitespace removed."""
    bb = doc.get("blind_box")
    if not isinstance(bb, dict):
        return set()
    disc = bb.get("disclosures") if isinstance(bb.get("disclosures"), dict) else {}
    kv5 = bb.get("kv5") if isinstance(bb.get("kv5"), dict) else {}
    out = set()
    for v in (disc.get("probability"), bb.get("hidden_probability"), kv5.get("probability")):
        if isinstance(v, str):
            out.update(re.sub(r"\s+", "", t) for t in PCT.findall(v))
    return out


def check_r38(doc, rules, fails):
    row = "R38"
    cat = doc.get("category")
    if cat not in CATEGORIES:
        fails.append(f"FAIL {row} category {cat!r} not one of {', '.join(CATEGORIES)}")
        cat = "general"
    risk = doc.get("risk_level")
    if risk not in RISK_LEVELS:
        fails.append(f"FAIL {row} risk_level {risk!r} not one of {', '.join(RISK_LEVELS)}")
    elif risk in ("medium", "high") and blank(doc.get("compliance_note")):
        fails.append(f"FAIL {row} risk_level {risk} needs a compliance_note ({D12} L7)")
    copy = str_list(doc, "copy", fails, row, required=True)
    prompts = str_list(doc, "image_prompts", fails, row)
    texts = copy + prompts
    qualified = doc.get("qualified_terms", {})
    if not isinstance(qualified, dict):
        fails.append(f"FAIL {row} qualified_terms must be an object of term -> certificate")
        qualified = {}
    approved = str_list(doc, "approved_functions", fails, row)
    exemptions = doc.get("exemptions", [])
    if not isinstance(exemptions, list) or not all(isinstance(e, dict) for e in exemptions):
        fails.append(f"FAIL {row} exemptions must be a list of objects")
        exemptions = []
    valid_ex = []
    for e in exemptions:
        if not isinstance(e.get("basis"), str) or e.get("basis") not in EXEMPT_BASES:
            fails.append(f"FAIL {row} exemption basis {e.get('basis')!r} is not a D26 L50-59 case")
        elif blank(e.get("phrase")) or blank(e.get("evidence")):
            fails.append(f"FAIL {row} exemption {e.get('phrase')!r} needs phrase and evidence")
        else:
            valid_ex.append(e["phrase"])

    def hit(text, term):
        return term in text

    banned = list(dict.fromkeys(rules["medical"] + rules["category"].get(cat, [])))
    qual = [t for t in dict.fromkeys(rules["qualifiable"] + rules["category_qualifiable"].get(cat, []))
            if t not in set(banned)]  # a certificate cannot unblock an unconditionally banned term
    for i, text in enumerate(texts):
        where = f"copy[{i}]" if i < len(copy) else f"image_prompts[{i - len(copy)}]"
        ex_spans = spans(text, valid_ex)
        for term in rules["absolute"]:
            if any(not inside(m.start(), m.end(), ex_spans)
                   for m in re.finditer(re.escape(term), text)):
                fails.append(f"FAIL {row} absolute word {term!r} in {where}: {text}")
        for term in banned:
            if hit(text, term):
                fails.append(f"FAIL {row} banned term {term!r} for {cat} in {where}: {text}")
        for term in qual:
            if hit(text, term) and blank(qualified.get(term)):
                fails.append(f"FAIL {row} {term!r} needs a qualified_terms certificate in {where}")
        if cat == "health_food":
            for term in rules["approvable"]:
                if hit(text, term) and term not in approved:
                    fails.append(f"FAIL {row} {term!r} is not an approved function wording in {where}")
        if cat == "electronics" and rules["waterproof"] in text and not IP_RATING.search(text):
            fails.append(f"FAIL {row} 防水 without an IP rating in {where}: {text}")

    claims = doc.get("claims", [])
    if not isinstance(claims, list) or not all(isinstance(c, dict) for c in claims):
        fails.append(f"FAIL {row} claims must be a list of objects")
        claims = []
    for j, c in enumerate(claims):
        kind = c.get("kind")
        if not isinstance(kind, str) or kind not in CITATION_META:
            fails.append(f"FAIL {row} claims[{j}] kind {kind!r} not data|certification|sales")
            continue
        if blank(c.get("text")):
            fails.append(f"FAIL {row} claims[{j}] text is blank")
        for key in CITATION_META[kind]:
            if blank(c.get(key)):
                fails.append(f"FAIL {row} claims[{j}] {kind} claim lacks {key} ({D26} L103-106)")
        strength = c.get("strength")
        if not isinstance(strength, str) or strength not in STRENGTH_SOURCES:
            fails.append(f"FAIL {row} claims[{j}] strength {strength!r} not strong|moderate|soft")
        elif STRENGTH_SOURCES[strength] and c.get("evidence_source") not in STRENGTH_SOURCES[strength]:
            fails.append(f"FAIL {row} claims[{j}] {strength} claim evidence_source "
                         f"{c.get('evidence_source')!r} not in {STRENGTH_SOURCES[strength]} ({D12} L17-18)")
        elif strength == "soft" and isinstance(c.get("text"), str) and "保证" in c["text"]:
            fails.append(f"FAIL {row} claims[{j}] soft claim implies a guarantee ({D12} L19)")
    probs = blind_box_probabilities(doc) if cat == "blind_box" else set()
    for i, text in enumerate(copy):
        for kind, rx in CITATION_TOKENS:
            claim_spans = spans(text, [c["text"] for c in claims if c.get("kind") == kind
                                       and isinstance(c.get("text"), str) and c["text"]])
            for m in rx.finditer(text):
                tok = m.group(0)
                if (kind == "data" and tok[-1] in "%％" and not tok.startswith("100")
                        and re.sub(r"\s+", "", tok) in probs):
                    continue  # R40 disclosed draw probability, not a lab data claim
                if not inside(m.start(), m.end(), claim_spans):
                    fails.append(f"FAIL {row} {kind} claim {m.group(0)!r} in copy[{i}] has no cited claim")
    if cat in rules["disclaimers"]:
        given = "\n".join(str_list(doc, "disclaimers", fails, row))
        for line in rules["disclaimers"][cat]:
            if line not in given:
                fails.append(f"FAIL {row} {cat} disclaimer line missing: {line}")


def check_r40(doc, rules, fails):
    row = "R40"
    if doc.get("category") != "blind_box":
        return
    bb = doc.get("blind_box")
    if not isinstance(bb, dict):
        fails.append(f"FAIL {row} category blind_box needs a blind_box object")
        return
    disc = bb.get("disclosures")
    if not isinstance(disc, dict):
        fails.append(f"FAIL {row} blind_box.disclosures must be an object ({D26} L391-398)")
        disc = {}
    for key, line, label in BLIND_ITEMS:
        if blank(disc.get(key)):
            fails.append(f"FAIL {row} disclosure {key} ({label}, {D26} L{line}) is missing")
    for where, value in (("disclosures.probability", disc.get("probability")),
                         ("hidden_probability", bb.get("hidden_probability"))):
        if blank(value) or not PROB.search(value):
            fails.append(f"FAIL {row} {where} needs a probability figure, not {value!r} ({D26} L397)")
    kv5 = bb.get("kv5")
    if not isinstance(kv5, dict):
        fails.append(f"FAIL {row} blind_box.kv5 must be an object ({D18} L223, L228)")
        kv5 = {}
    for key in KV5_KEYS:
        if blank(kv5.get(key)):
            fails.append(f"FAIL {row} kv5.{key} is missing ({D18} L223, L228; {D19} L213, L218)")
    if not blank(kv5.get("probability")) and not PROB.search(kv5["probability"]):
        fails.append(f"FAIL {row} kv5.probability has no probability figure")
    modules = bb.get("detail_modules")
    if not isinstance(modules, list) or not {"M7", "M8"} <= set(m for m in modules if isinstance(m, str)):
        fails.append(f"FAIL {row} detail_modules must include M7 and M8 ({D26} L409)")
    age = bb.get("min_age")
    if not isinstance(age, int) or isinstance(age, bool) or age < 8:
        fails.append(f"FAIL {row} min_age must be an integer >= 8, not {age!r} ({D26} L432)")
    if blank(bb.get("age_label")):
        fails.append(f"FAIL {row} age_label is missing ({D26} L441)")
    notice = bb.get("guardian_notice")
    if blank(notice) or not all(t in notice for t in ("8", "监护人", "同意")):
        fails.append(f"FAIL {row} guardian_notice must name 8, 监护人 and 同意 ({D26} L434)")
    copy = [t for t in doc.get("copy", []) if isinstance(t, str)] if isinstance(doc.get("copy"), list) else []
    prompts = ([t for t in doc.get("image_prompts", []) if isinstance(t, str)]
               if isinstance(doc.get("image_prompts"), list) else [])
    mechanism = not blank(bb.get("box_guarantee_mechanism"))
    for text in copy + prompts:
        for term in rules["hype"]:
            if term in text or (term == rules["hype_100"] and HYPE_100_RX.search(text)):
                fails.append(f"FAIL {row} blind-box hype/minor term {term!r}: {text}")
        for term in rules["guarantee"]:
            if term in text and not mechanism:
                fails.append(f"FAIL {row} {term!r} without box_guarantee_mechanism ({D26} L420)")
    names = bb.get("ip_names")
    if not isinstance(names, list) or not all(isinstance(n, str) and n.strip() for n in names):
        fails.append(f"FAIL {row} blind_box.ip_names must be a list of names (may be empty)")
        names = []
    for k, text in enumerate(prompts):
        if "致敬" in text:
            fails.append(f"FAIL {row} image_prompts[{k}] uses 致敬 ({D26} L467)")
        for n in names:
            if n.strip().casefold() in text.casefold():
                fails.append(f"FAIL {row} image_prompts[{k}] names IP/artist {n!r} ({D26} L469)")


def find_files(root):
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_WALK)
        for f in sorted(files):
            if f.endswith(SUFFIX):
                yield Path(base) / f


def run(paths, skills_dir):
    try:
        rules = build_rules(Sources(skills_dir))
    except SourceError as e:
        print(f"ERROR {e}")
        return 2
    print(f"PASS source pins: {len(rules['absolute'])} absolute, {len(rules['medical'])} medical, "
          f"{len(rules['hype'])} blind-box terms found on their cited lines")
    status = 0
    for path in paths:
        try:
            doc = json.loads(Path(path).read_text(encoding="utf-8"))
            if not isinstance(doc, dict):
                raise ValueError("top level is not an object")
        except (OSError, ValueError) as e:
            print(f"ERROR unreadable delivery {path}: {e}")
            status = 2
            continue
        fails = []
        check_r38(doc, rules, fails)
        r38 = len(fails)
        check_r40(doc, rules, fails)
        for f in fails:
            print(f"{f}  [{path}]")
        if not r38:
            print(f"PASS R38 {path}")
        if len(fails) == r38:
            print(f"PASS R40 {path}" if doc.get("category") == "blind_box" else f"SKIP R40 {path} (not blind_box)")
        if fails and status == 0:
            status = 1
    print(f"SUMMARY {len(paths)} delivery file(s) checked; exit {status}")
    return status


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=str(REPO))
    ap.add_argument("--file", action="append", default=[])
    ap.add_argument("--skills-dir", default=str(REPO / ".agents" / "skills"))
    a = ap.parse_args(argv)
    paths = [Path(p) for p in a.file] or list(find_files(a.root))
    return run(paths, a.skills_dir)


if __name__ == "__main__":
    sys.exit(main())
