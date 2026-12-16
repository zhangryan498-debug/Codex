"""Rule checks R30 R32 R33 R34: structured output of the e-commerce visual-planning skill.

Rule source: audit work/ws-2026-12-10-arch5/audit-5d-art-codify.md, class (a) rows that
name this script. Canonical lines: D18 = .agents/skills/ecommerce-visual-planning-skill/SKILL.md,
D19 = the same folder's SKILL.en.md, D26 = its references/compliance-rules.md.

One visual plan is one JSON file named *.visual-plan.json. Per row:

  R30 driver, Style Lock, storyboard (D19 L52-63, L100-123, L145-259):
      driver.primary is one of the four drivers with a rationale; the Style Lock has all five
      items (palette of 1-3 colours, product ratio, lighting, type system, no-drift list); the
      product ratio is 60-80 % (Aesthetic-Driven may go down to 50 %); main_images are exactly
      KV1-KV5, each with a non-empty doubt and focal point, and no two frames share a doubt or a
      focal point; a Rational-Driven KV1 carries exactly one metric; detail_modules number 6-9
      and include every module the driver table marks as required.
  R32 copy limits and self review (D18 L286, L326-328; D19 L272, L278-288):
      each main image has <= 5 copy lines of <= 6 characters (whitespace not counted); each
      detail module has <= 6 copy lines; the self review holds all five dimensions with a final
      score 0-100 that is >= 80; every deduction names a location, and a score below 100 has at
      least one deduction. The <= 6 figure is the source's own; audit N10 proposes relaxing it
      and is not decided here.
  R33 AI imagery and craft claims (D19 L298-311; D26 L167-205): a frame whose asset_source is
      "ai" or "cg" may not carry a listed craft claim unless physical_sample is true or the frame
      shows the concept label 「概念图，以实物为准」.
  R34 source tiers (D18 L358-373; D19 L315-330; D26 L210-225): every compliance citation names a
      conclusion type (law, platform, standard), records its source domain (matching the URL host)
      and a recency note. A blocklisted host is always rejected. Only an allowlisted host may be
      cited as "verified"; any other host must be downgraded to "unverified_reference" with the
      note 「以你的商家后台最新规则为准」.

A field of the wrong JSON type is reported as FAIL for its row, never as a traceback.
No network, no installs.

Usage: python -B scripts/rule_checks/check_visual_plan_output.py [--root <repo root>] [--plan <file> ...]
Without --plan, every *.visual-plan.json under --root is checked (ignored folders skipped).
Exit 0 = pass (also when no plan exists; the SUMMARY line says so), 1 = rule failures,
2 = a plan is unreadable.
"""
import argparse
import json
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

SKIP_WALK = {".git", "node_modules", ".venv", "__pycache__", ".local"}

# R30 -------------------------------------------------------------------------------------------
DRIVERS = ("aesthetic", "pain_point", "rational", "emotion")  # D19 L104-109
STYLE_LOCK_ITEMS = ("palette", "product_ratio", "lighting", "type_system", "no_drift")  # D19 L115-121
MAX_COLOURS = 3  # D19 L117
RATIO_MIN, RATIO_MAX, AESTHETIC_RATIO_MIN = 60, 80, 50  # D19 L118
KV_IDS = ("KV1", "KV2", "KV3", "KV4", "KV5")
MIN_MODULES, MAX_MODULES = 6, 9  # D19 L259
VALID_MODULES = tuple(f"M{i}" for i in range(1, 12))  # M1-M11, D18 L250-262 / D19 L242-254
REQUIRED_MODULES = {  # D19 L252-257, "Required" column
    "aesthetic": ("M1", "M2", "M3", "M5", "M10", "M11"),
    "pain_point": ("M1", "M2", "M6", "M7", "M10", "M11"),
    "rational": ("M1", "M2", "M4", "M8", "M9", "M10", "M11"),
    "emotion": ("M1", "M2", "M3", "M5", "M11"),
}

# R32 -------------------------------------------------------------------------------------------
MAX_MAIN_LINES, MAX_LINE_CHARS, MAX_DETAIL_LINES = 5, 6, 6  # D18 L286
REVIEW_DIMENSIONS = ("compliance", "benefit_translation", "focal_point", "material_expression",
                     "narrative_coherence")  # D18 L330-336
MIN_SCORE = 80  # D18 L326

# R33 -------------------------------------------------------------------------------------------
SYNTHETIC_SOURCES = {"ai", "cg"}
CRAFT_CLAIMS = (  # D26 L196-197 (Chinese), D19 L311 (English)
    "精细分色", "边缘干净利落", "多层涂装", "色彩饱满", "工艺精湛", "质感高级", "还原度高", "细节丰富",
    "fine color separation", "clean edges", "multi-layer paint", "rich color", "premium finish",
    "high fidelity",
)
CONCEPT_LABELS = ("概念图，以实物为准", "concept image, actual product may vary")  # D26 L204, D19 L311

# R34 -------------------------------------------------------------------------------------------
CONCLUSION_TYPES = ("law", "platform", "standard")
ALLOWLIST = {
    # NPC, State Council, SAMR, local market-regulation bureaus, Supreme Court (D18 L364) and
    # standard-issuing bodies under SAMR (D18 L366) all publish under gov.cn.
    "law": ("gov.cn",),
    "platform": ("rule.taobao.com",),  # the one platform rule centre the source names (D26 L217)
    "standard": ("gov.cn",),
}
BLOCKLIST = ("canva.com", "chuangkit.com")  # design-tool blogs named in D18 L365
DOWNGRADE_NOTES = ("以你的商家后台最新规则为准", "defer to the latest rules in your seller backend")


def text(value) -> bool:
    return isinstance(value, str) and value.strip() != ""


def as_dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def as_list(value) -> list:
    return value if isinstance(value, list) else []


def norm(value: str) -> str:
    return "".join(value.split()).casefold()


def host_matches(host: str, domain: str) -> bool:
    return host == domain or host.endswith("." + domain)


# ---- rows --------------------------------------------------------------------------------------

def r30(data: dict, fail) -> None:
    driver = as_dict(data.get("driver"))
    primary = driver.get("primary")
    if primary not in DRIVERS:
        fail("R30", f"driver.primary must be one of {', '.join(DRIVERS)}")
    if not text(driver.get("rationale")):
        fail("R30", "driver.rationale missing")

    lock = data.get("style_lock")
    if not isinstance(lock, dict):
        fail("R30", "style_lock missing")
        lock = {}
    for item in ("lighting", "type_system"):
        if not text(lock.get(item)):
            fail("R30", f"style_lock.{item} missing")
    palette = lock.get("palette")
    if not (isinstance(palette, list) and palette and all(text(c) for c in palette)):
        fail("R30", "style_lock.palette must list 1-3 non-empty colours")
    elif len(palette) > MAX_COLOURS:
        fail("R30", f"style_lock.palette has {len(palette)} colours (max {MAX_COLOURS})")
    no_drift = lock.get("no_drift")
    if not (isinstance(no_drift, list) and no_drift and all(text(x) for x in no_drift)):
        fail("R30", "style_lock.no_drift must list at least one item")
    ratio = lock.get("product_ratio")
    low = AESTHETIC_RATIO_MIN if primary == "aesthetic" else RATIO_MIN
    if isinstance(ratio, bool) or not isinstance(ratio, (int, float)):
        fail("R30", "style_lock.product_ratio must be a number (percent)")
    elif not low <= ratio <= RATIO_MAX:
        fail("R30", f"style_lock.product_ratio {ratio} outside {low}-{RATIO_MAX} %")

    frames = data.get("main_images")
    ids = [as_dict(f).get("id") for f in as_list(frames)]
    if not isinstance(frames, list) or ids != list(KV_IDS):
        fail("R30", "main_images must be exactly KV1-KV5 in order")
    doubts, focals = {}, {}
    for frame in as_list(frames):
        frame = as_dict(frame)
        fid = frame.get("id", "?")
        for key, seen in (("doubt", doubts), ("focal_point", focals)):
            value = frame.get(key)
            if not text(value):
                fail("R30", f"{fid}.{key} missing")
                continue
            other = seen.setdefault(norm(value), fid)
            if other != fid:
                fail("R30", f"{fid} and {other} share the same {key}")
    if primary == "rational":
        kv1 = next((as_dict(f) for f in as_list(frames) if as_dict(f).get("id") == "KV1"), {})
        metrics = kv1.get("metrics")
        if not (isinstance(metrics, list) and len(metrics) == 1 and text(metrics[0])):
            fail("R30", "Rational-Driven KV1 must carry exactly one metric")

    modules = data.get("detail_modules")
    if not isinstance(modules, list) or not MIN_MODULES <= len(modules) <= MAX_MODULES:
        count = len(modules) if isinstance(modules, list) else "no"
        fail("R30", f"detail_modules has {count} modules (need {MIN_MODULES}-{MAX_MODULES})")
    present = set()
    for n, module in enumerate(as_list(modules), 1):
        mid = as_dict(module).get("id")
        if not text(mid):
            fail("R30", f"detail module {n} id must be a non-empty string")
        elif mid not in VALID_MODULES:
            fail("R30", f"detail module {n} id {mid!r} is not one of M1-M11")
        elif mid in present:
            fail("R30", f"detail module {n} id {mid} is a duplicate")
        else:
            present.add(mid)
    if primary in DRIVERS:
        missing = [m for m in REQUIRED_MODULES[primary] if m not in present]
        if missing:
            fail("R30", f"detail_modules missing required {', '.join(missing)} for {primary}")


def copy_lines(frame: dict, fid: str, row: str, fail):
    lines = frame.get("copy_lines", [])
    if not isinstance(lines, list) or not all(isinstance(x, str) for x in lines):
        fail(row, f"{fid}.copy_lines must be a list of strings")
        return None
    return lines


def r32(data: dict, fail) -> None:
    for frame in as_list(data.get("main_images")):
        frame = as_dict(frame)
        fid = frame.get("id", "?")
        lines = copy_lines(frame, fid, "R32", fail)
        if lines is None:
            continue
        if len(lines) > MAX_MAIN_LINES:
            fail("R32", f"{fid} has {len(lines)} copy lines (max {MAX_MAIN_LINES})")
        for n, line in enumerate(lines, 1):
            chars = len("".join(line.split()))
            if chars > MAX_LINE_CHARS:
                fail("R32", f"{fid} copy line {n} has {chars} characters (max {MAX_LINE_CHARS})")
    for module in as_list(data.get("detail_modules")):
        module = as_dict(module)
        mid = module.get("id", "?")
        lines = copy_lines(module, mid, "R32", fail)
        if lines is not None and len(lines) > MAX_DETAIL_LINES:
            fail("R32", f"{mid} has {len(lines)} copy lines (max {MAX_DETAIL_LINES})")

    review = data.get("self_review")
    if not isinstance(review, dict):
        fail("R32", "self_review missing")
        return
    for dim in REVIEW_DIMENSIONS:
        entry = review.get(dim)
        if not isinstance(entry, dict):
            fail("R32", f"self_review.{dim} missing")
            continue
        score = entry.get("score")
        if isinstance(score, bool) or not isinstance(score, int) or not 0 <= score <= 100:
            fail("R32", f"self_review.{dim}.score must be an integer 0-100")
            continue
        if score < MIN_SCORE:
            fail("R32", f"self_review.{dim}.score {score} < {MIN_SCORE}")
        deductions = entry.get("deductions", [])
        if not isinstance(deductions, list):
            fail("R32", f"self_review.{dim}.deductions must be a list")
            continue
        if score < 100 and not deductions:
            fail("R32", f"self_review.{dim} scores {score} with no located deduction")
        for n, item in enumerate(deductions, 1):
            if not text(as_dict(item).get("location")):
                fail("R32", f"self_review.{dim} deduction {n} has no location")


def r33(data: dict, fail) -> None:
    frames = as_list(data.get("main_images")) + as_list(data.get("detail_modules"))
    for frame in frames:
        frame = as_dict(frame)
        fid = frame.get("id", "?")
        source = frame.get("asset_source")
        if not text(source):
            fail("R33", f"{fid}.asset_source missing")
            continue
        if source.strip().casefold() not in SYNTHETIC_SOURCES or frame.get("physical_sample") is True:
            continue
        lines = frame.get("copy_lines", [])
        parts = [x for x in as_list(lines) if isinstance(x, str)]
        if isinstance(frame.get("on_image_label"), str):
            parts.append(frame["on_image_label"])
        shown = [norm(part) for part in parts]  # per line; lines are never joined
        if any(norm(label) in line for label in CONCEPT_LABELS for line in shown):
            continue
        hits = [c for c in CRAFT_CLAIMS if any(norm(c) in line for line in shown)]
        if hits:
            fail("R33", f"{fid} is {source} imagery with craft claim(s) {', '.join(hits)} "
                        "and no physical sample or concept label")


def r34(data: dict, fail) -> None:
    citations = data.get("citations", [])
    if not isinstance(citations, list):
        fail("R34", "citations must be a list")
        return
    for n, cite in enumerate(citations, 1):
        if not isinstance(cite, dict):
            fail("R34", f"citation {n} is not an object")
            continue
        ctype = cite.get("conclusion_type")
        if ctype not in CONCLUSION_TYPES:
            fail("R34", f"citation {n} conclusion_type must be one of {', '.join(CONCLUSION_TYPES)}")
        url = cite.get("url")
        try:
            parts = urlsplit(url) if isinstance(url, str) else None
            host = (parts.hostname or "") if parts else ""
        except ValueError:
            parts, host = None, ""
        host = host.rstrip(".")  # "canva.com." is the same host as "canva.com"
        if not parts or parts.scheme not in ("http", "https") or not host:
            fail("R34", f"citation {n} url is not an http(s) URL")
            continue
        domain = cite.get("source_domain")
        if not text(domain) or domain.strip().casefold().rstrip(".") != host:
            fail("R34", f"citation {n} source_domain must state the URL host {host}")
        if not text(cite.get("recency_note")):
            fail("R34", f"citation {n} has no recency note")
        if any(host_matches(host, d) for d in BLOCKLIST):
            fail("R34", f"citation {n} host {host} is a rejected source")
            continue
        status = cite.get("status")
        if status == "verified":
            # an invalid conclusion_type is already reported above; it has no allowlist to test
            if ctype in CONCLUSION_TYPES and not any(host_matches(host, d) for d in ALLOWLIST[ctype]):
                fail("R34", f"citation {n} host {host} is not on the {ctype} allowlist; "
                            "downgrade it to unverified_reference")
        elif status == "unverified_reference":
            note = cite.get("note")
            if not (isinstance(note, str)
                    and any(d.casefold() in note.casefold() for d in DOWNGRADE_NOTES)):
                fail("R34", f"citation {n} is unverified_reference without the seller-backend note")
        else:
            fail("R34", f"citation {n} status must be verified or unverified_reference")


# ---- driver --------------------------------------------------------------------------------

def find_plans(root: Path) -> list[Path]:
    out = []
    for current, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_WALK]
        out.extend(Path(current) / f for f in filenames if f.endswith(".visual-plan.json"))
    return sorted(out)


def check(root: Path, plans: list[Path]) -> int:
    failures = 0
    for plan in plans:
        label = plan.relative_to(root).as_posix() if root in plan.parents else str(plan)
        try:
            data = json.loads(plan.read_text(encoding="utf-8-sig"))
            if not isinstance(data, dict):
                raise ValueError("top level is not an object")
        except (OSError, ValueError) as exc:
            print(f"ERROR {label}: {exc}")
            return 2

        def fail(row: str, message: str) -> None:
            nonlocal failures
            failures += 1
            print(f"FAIL {row} {label}: {message}")

        r30(data, fail)
        r32(data, fail)
        r33(data, fail)
        r34(data, fail)
    print(f"SUMMARY plans_checked={len(plans)} failures={failures}")
    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=str(Path(__file__).resolve().parents[2]))
    parser.add_argument("--plan", action="append", default=[])
    args = parser.parse_args()
    root = Path(args.root).resolve()
    plans = [Path(p).resolve() for p in args.plan] or find_plans(root)
    return check(root, plans)


if __name__ == "__main__":
    sys.exit(main())
