"""Rule checks R23 R24 R25 R27 R28: detail-page bundle (ecommerce-detail-page-generator-zh).

Rule source: audit work/ws-2026-12-10-arch5/audit-5d-art-codify.md, class (a) rows that name
this script. Canonical files live in .agents/skills/ecommerce-detail-page-generator-zh/:
D07 = SKILL.md, D09 = references/buyer-decision-framework.md, D11 = references/claim-evidence-rules.md,
D13 = references/output-schemas.md, D15 = references/prompt-pack.md, D16 = references/quality-checklist.md.

A delivery is one JSON file named *.detail-page-bundle.json:

  {"report_sections": [12 D07 titles], "sections": {"<section id>": <D13 document>, ...}}

Section ids, in D13 order: product_brief, compliance_profile, page_strategy, copywriting,
visual_system, image_prompt_pack, layout_spec, qc, platform_adapter, buyer_decision_map,
claim_evidence_map, visual_asset_plan, conversion_qc. Each value is shaped exactly as the
matching D13 code block. Per row:

  R25 schemas (D13 L5-496): the 13 D13 code blocks are parsed at run time and used as templates.
      Every template key is required; a "a | b | c" string is an enum; a string is a string; a
      number is a number (not bool); a bool is a bool; a list of objects validates each item; a
      list of strings needs strings. Extra keys are allowed (D07 L90 adds page keys, audit N02).
      compliance_profile.absolute_words_to_avoid must contain every D13 L99 word.
  R23 claims (D07 L24, L78-79; D11 L5-38, L50-62): claim_type, source and claim_strength are in
      the D11 enums; evidence_required/evidence_available are bools; a strong claim needs
      evidence_available true and a user_provided or visible_product_proof source; a
      derived_from_category or unsupported claim is soft; a proof claim with evidence needs a
      user_provided source (D11 L35).
  R24 pages (D07 L43-118, L152-163; D09 L52-64, L81-89): 6 <= page_count <= 10, page_strategy
      pages numbered 1..page_count; each strategy page has non-blank buyer_question,
      objection_to_resolve, page_goal, key_message, visual_focus, copy_focus, evidence_role and a
      D09 decision_stage; the three first-three-page booleans are true; copy pages match 1:1 with
      main_title 8-22 chars, sub_title 8-26 chars and 3-5 selling points; image prompt pages
      match 1:1; layout positions and safe margins are percentages; report_sections is the 12
      D07 titles in order.
  R27 prompts (D15 L5-241): D15 holds templates numbered 1..12 whose {{var}} placeholders are
      snake_case; every image prompt page has non-blank image_prompt_cn/en,
      negative_prompt_cn/en, reserved_text_area and the D15 L198 instructions.
      D15 is linted once per run (even with zero bundles); duplicate or misordered headings fail.
  R28 QC (D16 L88-137): page_qc is non-empty; overall and page scores are 0-100;
      recommended_action follows the D16 L90-93 band (>=90 approve|minor_fix, 80-89 minor_fix,
      70-79 retry_some_pages, <70 retry_all). A critical issue (overall_qc.critical_issues,
      page_qc issue or conversion_qc page-level issue) forbids pass=true, approve and minor_fix.
      pass=true is also refused with a retry action or a score below 80. retry_needed needs a
      retry_reason; every conversion_qc score is 0-100. Aesthetic grading stays human review.

A field of the wrong JSON type is reported as FAIL for its row, never as a traceback.
No network, no installs, standard library only.

Usage: python -B scripts/rule_checks/check_detail_page_bundle.py [--root <dir>] [--bundle <file> ...]
       [--skill-dir <ecommerce-detail-page-generator-zh folder>]
Without --bundle, every *.detail-page-bundle.json under --root is checked (ignored folders skipped).
Exit 0 = pass (also when no bundle exists; the SUMMARY line says so), 1 = rule failures,
2 = a bundle or a rule source is unreadable.
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

SKIP_WALK = {".git", "node_modules", ".venv", "__pycache__", ".local"}
REPO = Path(__file__).resolve().parents[2]
DEFAULT_SKILL = REPO / ".agents" / "skills" / "ecommerce-detail-page-generator-zh"
SECTION_IDS = ("product_brief", "compliance_profile", "page_strategy", "copywriting",
               "visual_system", "image_prompt_pack", "layout_spec", "qc", "platform_adapter",
               "buyer_decision_map", "claim_evidence_map", "visual_asset_plan", "conversion_qc")
REPORT_SECTIONS = ("项目概览", "结构化产品 Brief", "平台与流量适配判断", "用户决策路径图",
                   "卖点-证据-合规映射表", "合规边界", "详情页页面规划", "逐页文案", "视觉资产规划",
                   "统一视觉系统", "逐页图像生成提示词", "排版规范、质检清单与失败页重试方案")  # D07 L152-163
CLAIM_TYPES = ("feature", "benefit", "experience", "proof", "offer", "comparison", "trust")  # D11 L9-15
CLAIM_STRENGTHS = ("strong", "moderate", "soft")  # D11 L19-21
CLAIM_SOURCES = ("user_provided", "visible_product_proof", "derived_from_category", "unsupported")  # D11 L25-28
STRONG_SOURCES = ("user_provided", "visible_product_proof")  # D07 L24
DECISION_STAGES = ("attention", "relevance", "value", "differentiation", "proof", "usage",
                   "risk_reduction", "trust", "action")  # D09 L56-64
PAGE_KEYS = ("buyer_question", "objection_to_resolve", "page_goal", "key_message",
             "visual_focus", "copy_focus", "evidence_role")  # D07 L90
FIRST_THREE = ("product_identity_answered", "personal_relevance_answered",
               "core_purchase_reason_answered")  # D09 L83-87
MIN_PAGES, MAX_PAGES = 6, 10  # D07 L88
TITLE_LEN, SUBTITLE_LEN, SELLING_POINTS = (8, 22), (8, 26), (3, 5)  # D07 L94-96
PROMPT_FIELDS = ("image_prompt_cn", "image_prompt_en", "negative_prompt_cn", "negative_prompt_en",
                 "reserved_text_area", "composition_instruction", "product_instruction",
                 "background_instruction", "lighting_instruction", "style_anchor",
                 "post_layout_notes")  # D13 L259-271, D15 L198
PROMPT_TEMPLATES = 12
PERCENT = re.compile(r"^\d+(\.\d+)?%\Z")
ENUM_PART = re.compile(r"^[a-z0-9_]+\Z")
CONVERSION_SCORES = ("first_screen_clarity", "first_three_pages", "one_screen_one_message",
                     "buyer_question_coverage", "objection_handling", "evidence_strength",
                     "mobile_scanability", "trust_density", "cta_clarity")  # D13 L477-485


def text(value) -> bool:
    return isinstance(value, str) and value.strip() != ""


def as_dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def as_list(value) -> list:
    return value if isinstance(value, list) else []


def number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


# ---- rule sources --------------------------------------------------------------------------

def load_templates(skill: Path) -> dict:
    """Parse the 13 D13 json code blocks, in order, into {section id: template}."""
    source = (skill / "references" / "output-schemas.md").read_text(encoding="utf-8")
    blocks = re.findall(r"```json\s*\n(.*?)```", source, flags=re.S)
    if len(blocks) != len(SECTION_IDS):
        raise ValueError(f"D13 has {len(blocks)} json blocks, expected {len(SECTION_IDS)}")
    return {sid: json.loads(block) for sid, block in zip(SECTION_IDS, blocks)}


def load_prompt_templates(skill: Path) -> list:
    """Return [(template number, placeholders)] in file order from D15's '## n.' headings.

    A list, not a dict, so a duplicate heading and its placeholders are never overwritten."""
    source = (skill / "references" / "prompt-pack.md").read_text(encoding="utf-8")
    parts = re.split(r"^## (\d+)\.", source, flags=re.M)
    return [(int(parts[i]), re.findall(r"\{\{([^}]*)\}\}", parts[i + 1])) for i in range(1, len(parts), 2)]


def percent_ok(value) -> bool:
    return isinstance(value, str) and bool(PERCENT.match(value)) and 0 <= float(value[:-1]) <= 100


# ---- R25 schemas ---------------------------------------------------------------------------

def enum_of(template: str):
    parts = [p.strip() for p in template.split("|")]
    if len(parts) > 1 and all(ENUM_PART.match(p) for p in parts):
        return parts
    return None


def validate(template, value, path: str, fail) -> None:
    if isinstance(template, dict):
        if not isinstance(value, dict):
            fail("R25", f"{path} must be an object")
            return
        for key, sub in template.items():
            if key not in value:
                fail("R25", f"{path}.{key} missing")
            else:
                validate(sub, value[key], f"{path}.{key}", fail)
    elif isinstance(template, list):
        if not isinstance(value, list):
            fail("R25", f"{path} must be an array")
            return
        if template:
            for index, item in enumerate(value):
                validate(template[0], item, f"{path}[{index}]", fail)
    elif isinstance(template, bool):
        if not isinstance(value, bool):
            fail("R25", f"{path} must be true or false")
    elif number(template):
        if not number(value):
            fail("R25", f"{path} must be a number")
    elif isinstance(template, str):
        options = enum_of(template)
        if not isinstance(value, str):
            fail("R25", f"{path} must be a string")
        elif options and value not in options:
            fail("R25", f"{path} = {value!r} not in {'|'.join(options)}")


def r25(sections: dict, templates: dict, fail) -> None:
    for sid in SECTION_IDS:
        if sid not in sections:
            fail("R25", f"section {sid} missing")
        else:
            validate(templates[sid], sections[sid], sid, fail)
    banned = templates["compliance_profile"]["absolute_words_to_avoid"]
    words = as_list(as_dict(sections.get("compliance_profile")).get("absolute_words_to_avoid"))
    missing = [w for w in banned if w not in words]
    if missing:
        fail("R25", f"absolute_words_to_avoid lacks D13 words: {', '.join(missing)}")


# ---- R23 claims ----------------------------------------------------------------------------

def r23(sections: dict, fail) -> None:
    cem = as_dict(as_dict(sections.get("claim_evidence_map")).get("claim_evidence_map"))
    claims = cem.get("claims")
    if not isinstance(claims, list) or not claims:
        fail("R23", "claim_evidence_map.claims is empty or not an array")
        return
    for index, claim in enumerate(claims):
        where = f"claims[{index}]"
        if not isinstance(claim, dict):
            fail("R23", f"{where} is not an object")
            continue
        if not text(claim.get("claim")):
            fail("R23", f"{where}.claim is blank")
        ctype, source, strength = claim.get("claim_type"), claim.get("source"), claim.get("claim_strength")
        if ctype not in CLAIM_TYPES:
            fail("R23", f"{where}.claim_type {ctype!r} not one of the 7 D11 types")
        if source not in CLAIM_SOURCES:
            fail("R23", f"{where}.source {source!r} not one of the 4 D11 sources")
        if strength not in CLAIM_STRENGTHS:
            fail("R23", f"{where}.claim_strength {strength!r} not one of the 3 D11 strengths")
        available = claim.get("evidence_available")
        for key in ("evidence_required", "evidence_available"):
            if not isinstance(claim.get(key), bool):
                fail("R23", f"{where}.{key} must be true or false")
        if strength == "strong":
            if available is not True:
                fail("R23", f"{where} strong claim without evidence_available true")
            if source not in STRONG_SOURCES:
                fail("R23", f"{where} strong claim from source {source!r}")
        if source == "unsupported" and available is True:
            fail("R23", f"{where} unsupported claim cannot have evidence_available true")
        if source in ("derived_from_category", "unsupported") and strength in ("strong", "moderate"):
            fail("R23", f"{where} {source} claim must be soft, not {strength}")
        if ctype == "proof" and available is True and source != "user_provided":
            fail("R23", f"{where} proof claim needs explicit user evidence (source {source!r})")


# ---- R24 pages -----------------------------------------------------------------------------

def numbered(pages: list, count: int) -> bool:
    numbers = [as_dict(p).get("page_number") for p in pages]
    if not all(isinstance(n, int) and not isinstance(n, bool) for n in numbers):
        return False
    return numbers == list(range(1, count + 1))


def r24(data: dict, sections: dict, fail) -> None:
    if data.get("report_sections") != list(REPORT_SECTIONS):
        fail("R24", "report_sections is not the 12 D07 titles in order")
    strategy = as_dict(sections.get("page_strategy"))
    count = as_dict(strategy.get("page_strategy")).get("page_count")
    if not isinstance(count, int) or isinstance(count, bool) or not MIN_PAGES <= count <= MAX_PAGES:
        fail("R24", f"page_count {count!r} outside {MIN_PAGES}-{MAX_PAGES}")
        return
    pages = as_list(strategy.get("pages"))
    if not numbered(pages, count):
        fail("R24", f"page_strategy pages are not numbered 1..{count}")
    for page in pages:
        page = as_dict(page)
        number_ = page.get("page_number")
        for key in PAGE_KEYS:
            if not text(page.get(key)):
                fail("R24", f"strategy page {number_} {key} blank")
        if page.get("decision_stage") not in DECISION_STAGES:
            fail("R24", f"strategy page {number_} decision_stage {page.get('decision_stage')!r} not a D09 stage")
    first = as_dict(as_dict(as_dict(sections.get("buyer_decision_map")).get("buyer_decision_map"))
                    .get("first_three_page_requirement"))
    for key in FIRST_THREE:
        if first.get(key) is not True:
            fail("R24", f"first_three_page_requirement.{key} is not true")
    copy_pages = as_list(as_dict(sections.get("copywriting")).get("pages"))
    if not numbered(copy_pages, count):
        fail("R24", f"copywriting pages are not 1:1 with the {count} strategy pages")
    for page in copy_pages:
        page = as_dict(page)
        number_ = page.get("page_number")
        for key, (low, high) in (("main_title", TITLE_LEN), ("sub_title", SUBTITLE_LEN)):
            value = page.get(key)
            size = len(value.strip()) if isinstance(value, str) else -1
            if not low <= size <= high:
                fail("R24", f"copy page {number_} {key} length {size} outside {low}-{high}")
        points = page.get("selling_points")
        if not isinstance(points, list) or not SELLING_POINTS[0] <= len(points) <= SELLING_POINTS[1] \
                or not all(text(p) for p in points):
            fail("R24", f"copy page {number_} needs {SELLING_POINTS[0]}-{SELLING_POINTS[1]} non-blank selling points")
    prompt_pages = as_list(as_dict(as_dict(sections.get("image_prompt_pack")).get("image_prompt_pack")).get("pages"))
    if not numbered(prompt_pages, count):
        fail("R24", f"image prompt pages are not 1:1 with the {count} strategy pages")
    layout = as_dict(as_dict(sections.get("layout_spec")).get("layout_spec"))
    margin = as_dict(as_dict(layout.get("canvas")).get("safe_margin"))
    for side in ("top", "bottom", "left", "right"):
        if not percent_ok(margin.get(side)):
            fail("R24", f"safe_margin.{side} {margin.get(side)!r} is not a percentage in 0-100%")
    layout_pages = as_list(layout.get("pages"))
    if not numbered(layout_pages, count):
        fail("R24", f"layout pages are not 1:1 with the {count} strategy pages")
    for page in layout_pages:
        for index, block in enumerate(as_list(as_dict(page).get("text_blocks"))):
            position = as_dict(as_dict(block).get("position"))
            for axis in ("x", "y", "width", "height"):
                value = position.get(axis)
                if not percent_ok(value):
                    fail("R24", f"layout page {as_dict(page).get('page_number')} block {index} "
                                f"{axis} {value!r} is not a percentage in 0-100%")


# ---- R27 prompts ---------------------------------------------------------------------------

def r27_source(prompt_templates: list, fail) -> None:
    """Lint D15 once per run (also with zero bundles); duplicates and misordering fail."""
    numbers = [n for n, _ in prompt_templates]
    if numbers != list(range(1, PROMPT_TEMPLATES + 1)):
        fail("R27", f"D15 templates numbered {numbers}, expected 1..{PROMPT_TEMPLATES} in order")
    for index, names in prompt_templates:
        for name in names:
            if not ENUM_PART.match(name):
                fail("R27", f"D15 template {index} placeholder {{{{{name!r}}}}} is not snake_case")


def r27(sections: dict, fail) -> None:
    pack = as_dict(as_dict(sections.get("image_prompt_pack")).get("image_prompt_pack"))
    pages = as_list(pack.get("pages"))
    if not pages:
        fail("R27", "image_prompt_pack.pages is empty")
    for page in pages:
        page = as_dict(page)
        for key in PROMPT_FIELDS:
            if not text(page.get(key)):
                fail("R27", f"prompt page {page.get('page_number')} {key} blank")


# ---- R28 QC --------------------------------------------------------------------------------

def band(score) -> tuple:
    if score >= 90:
        return ("approve", "minor_fix")
    if score >= 80:
        return ("minor_fix",)
    if score >= 70:
        return ("retry_some_pages",)
    return ("retry_all",)


def in_range(value) -> bool:
    return number(value) and 0 <= value <= 100


def r28(sections: dict, fail) -> None:
    qc = as_dict(sections.get("qc"))
    overall = as_dict(qc.get("overall_qc"))
    conv = as_dict(as_dict(sections.get("conversion_qc")).get("conversion_qc"))
    page_qc = as_list(qc.get("page_qc"))
    if not page_qc:
        fail("R28", "qc.page_qc is empty")
    # Critical issues from all three D13 sources (L329, L340, L490), before any action check.
    critical = bool(as_list(overall.get("critical_issues")))
    critical |= any(as_dict(issue).get("severity") == "critical"
                    for page in page_qc for issue in as_list(as_dict(page).get("issues")))
    critical |= any(as_dict(issue).get("severity") == "critical"
                    for issue in as_list(conv.get("page_level_conversion_issues")))
    score, action = overall.get("score"), overall.get("recommended_action")
    if not in_range(score):
        fail("R28", f"overall_qc.score {score!r} not in 0-100")
        if critical and action in ("approve", "minor_fix"):
            fail("R28", f"critical issue present but recommended_action is {action!r}")
    else:
        if critical:
            allowed = ("retry_some_pages", "retry_all") if score >= 70 else ("retry_all",)
        else:
            allowed = band(score)
        if action not in allowed:
            why = "critical issue present" if critical else f"score {score}"
            fail("R28", f"{why} requires {'|'.join(allowed)}, got {action!r}")
    if overall.get("pass") is True:
        if critical:
            fail("R28", "critical issue present but overall_qc.pass is true")
        elif action in ("retry_some_pages", "retry_all"):
            fail("R28", f"overall_qc.pass is true with recommended_action {action!r}")
        elif in_range(score) and score < 80:
            fail("R28", f"overall_qc.pass is true with score {score} below 80")
    for page in page_qc:
        page = as_dict(page)
        number_ = page.get("page_number")
        if not in_range(page.get("score")):
            fail("R28", f"page_qc {number_} score {page.get('score')!r} not in 0-100")
        if page.get("retry_needed") is True and not text(page.get("retry_reason")):
            fail("R28", f"page_qc {number_} retry_needed without retry_reason")
    if not in_range(conv.get("overall_conversion_score")):
        fail("R28", f"overall_conversion_score {conv.get('overall_conversion_score')!r} not in 0-100")
    for key in CONVERSION_SCORES:
        value = as_dict(conv.get(key)).get("score")
        if not in_range(value):
            fail("R28", f"conversion_qc.{key}.score {value!r} not in 0-100")


# ---- driver --------------------------------------------------------------------------------

def find_bundles(root: Path) -> list:
    out = []
    for current, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_WALK]
        out.extend(Path(current) / f for f in filenames if f.endswith(".detail-page-bundle.json"))
    return sorted(out)


def check(root: Path, bundles: list, skill: Path) -> int:
    try:
        templates = load_templates(skill)
        prompt_templates = load_prompt_templates(skill)
    except (OSError, ValueError) as exc:
        print(f"ERROR rule source {skill}: {exc}")
        return 2
    failures = 0

    def fail_source(row: str, message: str) -> None:
        nonlocal failures
        failures += 1
        print(f"FAIL {row} references/prompt-pack.md: {message}")

    r27_source(prompt_templates, fail_source)
    for bundle in bundles:
        label = bundle.relative_to(root).as_posix() if root in bundle.parents else str(bundle)
        try:
            data = json.loads(bundle.read_text(encoding="utf-8-sig"))
            if not isinstance(data, dict):
                raise ValueError("top level is not an object")
        except (OSError, ValueError) as exc:
            print(f"ERROR {label}: {exc}")
            return 2

        def fail(row: str, message: str) -> None:
            nonlocal failures
            failures += 1
            print(f"FAIL {row} {label}: {message}")

        sections = data.get("sections")
        if not isinstance(sections, dict):
            fail("R25", "sections must be an object keyed by the 13 D13 section ids")
            sections = {}
        r25(sections, templates, fail)
        r23(sections, fail)
        r24(data, sections, fail)
        r27(sections, fail)
        r28(sections, fail)
    print(f"SUMMARY bundles_checked={len(bundles)} failures={failures}")
    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=str(REPO))
    parser.add_argument("--bundle", action="append", default=[])
    parser.add_argument("--skill-dir", default=str(DEFAULT_SKILL))
    args = parser.parse_args()
    root = Path(args.root).resolve()
    bundles = [Path(p).resolve() for p in args.bundle] or find_bundles(root)
    return check(root, bundles, Path(args.skill_dir).resolve())


if __name__ == "__main__":
    sys.exit(main())
