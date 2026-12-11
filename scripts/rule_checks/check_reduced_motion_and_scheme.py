"""Rule check C17: workbench CSS follows the system reduced-motion and colour-scheme settings.

Rule source: AGENTS.md 「工作台体验」 L12 ("遵循系统减少动态效果及浅深色设置").
For every stylesheet under tools/dt-client-poster-mvp/web/ that declares a
transition or animation, require an @media (prefers-reduced-motion ...) block
and an @media (prefers-color-scheme ...) block. Stylesheets without motion only
need the colour-scheme block when they declare colours; that part stays in review.

This is a presence check. It does not prove the blocks neutralise every motion,
so the prose rule stays in AGENTS.md.

Usage: python -B scripts/rule_checks/check_reduced_motion_and_scheme.py [--root <repo root>]
Exit 0 = pass, 1 = violation, 2 = no stylesheets found.
"""
import argparse
import re
import sys
from pathlib import Path

WEB_DIR = "tools/dt-client-poster-mvp/web"
MOTION = re.compile(r"(?i)(?<![-\w])(transition|animation)(-[a-z-]+)?\s*:")
REDUCED = re.compile(r"(?i)@media[^{]*prefers-reduced-motion")
SCHEME = re.compile(r"(?i)@media[^{]*prefers-color-scheme")
COMMENT = re.compile(r"/\*.*?\*/", re.S)


def check(root: Path) -> int:
    sheets = sorted((root / WEB_DIR).glob("*.css"))
    if not sheets:
        print(f"ERROR no stylesheets under {WEB_DIR}")
        return 2
    failures = 0
    for sheet in sheets:
        text = COMMENT.sub("", sheet.read_text(encoding="utf-8"))
        motion = len(MOTION.findall(text))
        rel = sheet.relative_to(root).as_posix()
        if motion == 0:
            print(f"PASS {rel}: no motion declared")
            continue
        missing = [name for name, rx in (("prefers-reduced-motion", REDUCED), ("prefers-color-scheme", SCHEME)) if not rx.search(text)]
        if missing:
            print(f"FAIL {rel}: {motion} motion declarations but no @media {' / '.join(missing)}")
            failures += 1
        else:
            print(f"PASS {rel}: {motion} motion declarations, reduced-motion and colour-scheme blocks present")
    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=str(Path(__file__).resolve().parents[2]))
    return check(Path(parser.parse_args().root))


if __name__ == "__main__":
    sys.exit(main())
