"""Rule check C17: workbench CSS follows the system reduced-motion and colour-scheme settings.

Rule source: AGENTS.md 「工作台体验」 L12 ("遵循系统减少动态效果及浅深色设置").
Every stylesheet under tools/dt-client-poster-mvp/web/ (recursive) is checked on two
independent conditions:
  1. Active motion (a transition/animation declaration whose value is not `none`)
     requires an @media (prefers-reduced-motion ...) block.
  2. Colour declarations require an @media (prefers-color-scheme ...) block.
Comments are stripped first, so a commented-out @media block does not count.

LEGACY_SCHEME_EXEMPT lists stylesheets that predate the rule and have no dark-scheme
block yet. The list is closed: a new stylesheet cannot join it without a reviewed
change to this file. Removing an entry is the intended direction.

This is a presence check. It does not prove the blocks neutralise every motion,
so the prose rule stays in AGENTS.md.

Usage: python -B scripts/rule_checks/check_reduced_motion_and_scheme.py [--root <repo root>]
Exit 0 = pass, 1 = violation, 2 = no stylesheets found or unreadable.
"""
import argparse
import re
import sys
from pathlib import Path

WEB_DIR = "tools/dt-client-poster-mvp/web"
# app.css: 0 prefers-color-scheme blocks at dt-project 5051638; adding dark mode is a
# separate scoped UI change (see audit-5dB-frontend-classify.md, C17 row).
LEGACY_SCHEME_EXEMPT = frozenset({"tools/dt-client-poster-mvp/web/app.css"})

MOTION = re.compile(r"(?i)(?<![-\w])(?:transition|animation)(?:-[a-z-]+)?\s*:\s*([^;}]*)")
NONE_VALUE = re.compile(r"(?i)^\s*none\s*(?:!\s*important)?\s*$")
COLOUR = re.compile(
    r"(?i)(?<![-\w])(?:color|background(?:-color)?|border(?:-[a-z]+)?-color|outline-color|fill|stroke)\s*:")
REDUCED = re.compile(r"(?i)@media[^{]*prefers-reduced-motion")
SCHEME = re.compile(r"(?i)@media[^{]*prefers-color-scheme")
COMMENT = re.compile(r"/\*.*?\*/", re.S)


def active_motion(text: str) -> int:
    return sum(1 for value in MOTION.findall(text) if not NONE_VALUE.match(value))


def check(root: Path) -> int:
    sheets = sorted((root / WEB_DIR).rglob("*.css"))
    if not sheets:
        print(f"ERROR no stylesheets under {WEB_DIR}")
        return 2
    failures = 0
    for sheet in sheets:
        rel = sheet.relative_to(root).as_posix()
        try:
            text = COMMENT.sub("", sheet.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            print(f"ERROR {rel}: {exc}")
            return 2
        motion = active_motion(text)
        colours = len(COLOUR.findall(text))
        problems = []
        if motion and not REDUCED.search(text):
            problems.append(f"{motion} active motion declarations but no @media prefers-reduced-motion")
        if colours and not SCHEME.search(text):
            if rel in LEGACY_SCHEME_EXEMPT:
                print(f"EXEMPT {rel}: {colours} colour declarations, no prefers-color-scheme (LEGACY_SCHEME_EXEMPT)")
            else:
                problems.append(f"{colours} colour declarations but no @media prefers-color-scheme")
        if problems:
            print(f"FAIL {rel}: " + "; ".join(problems))
            failures += 1
        else:
            print(f"PASS {rel}: active motion {motion}, colour declarations {colours}")
    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=str(Path(__file__).resolve().parents[2]))
    return check(Path(parser.parse_args().root))


if __name__ == "__main__":
    sys.exit(main())
