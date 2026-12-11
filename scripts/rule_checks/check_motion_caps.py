"""Rule check C14 (with V13, V15): workbench motion durations stay inside Role 2's final caps.

Rule source: AGENTS.md 工作台体验 L12 (动效说明状态变化；常见变化轻快，重复操作短) and
WS1 visual/UX spec I15 L139-142, L150. Numbers: Role 2's final ruling recorded with the
approved audit work/ws-2026-12-10-arch5/audit-5d-frontend-codify-r3.md (SHA-256 091B2869...DC0C03).

Caps (ms, inclusive):
  --motion-press                          70-90
  --motion-fast / --motion-feedback       115-130
  --motion-state / --motion-enter         140-160
  --motion-overlay and every other duration token, and every literal
  transition/animation duration or delay (non-loader motion)   <= 200
  inside @media (prefers-reduced-motion: reduce)               0 ms or `none`

Every stylesheet under tools/dt-client-poster-mvp/web/ (recursive) is scanned after
comments are stripped. Tokens without a duration value (easing curves) are ignored.
LOADER_ANIMATIONS is a closed list of busy-indicator keyframe names exempt from the
200 ms non-loader ceiling; it is empty today. Adding a name needs a reviewed change.

Usage: python -B scripts/rule_checks/check_motion_caps.py [--root <repo root>]
Exit 0 = pass, 1 = violation, 2 = no stylesheets found or unreadable.
"""
import argparse
import re
import sys
from pathlib import Path

WEB_DIR = "tools/dt-client-poster-mvp/web"
TOKEN_RANGES = {
    "--motion-press": (70, 90),
    "--motion-fast": (115, 130),
    "--motion-feedback": (115, 130),
    "--motion-state": (140, 160),
    "--motion-enter": (140, 160),
}
NON_LOADER_MAX = 200
LOADER_ANIMATIONS = frozenset()

COMMENT = re.compile(r"/\*.*?\*/", re.S)
DURATION = re.compile(r"(?<![\w.#-])(\d*\.?\d+)(ms|s)(?![\w-])", re.I)
TOKEN_DEF = re.compile(r"(--motion-[a-z0-9-]+)\s*:\s*([^;}]*)", re.I)
MOTION_DECL = re.compile(r"(?i)(?<![-\w])((?:transition|animation)(?:-(?:duration|delay))?)\s*:\s*([^;}]*)")
# Only `reduce` (or bare feature) queries; `no-preference` and `not (...)` blocks are normal motion.
REDUCED_AT = re.compile(
    r"(?i)@media(?![^{]*\bnot\b)[^{]*\(\s*prefers-reduced-motion(?:\s*:\s*reduce)?\s*\)[^{]*\{")
NONE_VALUE = re.compile(r"(?i)^\s*none\s*(?:!\s*important)?\s*$")


def to_ms(number: str, unit: str) -> float:
    return float(number) * (1000 if unit.lower() == "s" else 1)


def durations(value: str) -> list:
    return [to_ms(n, u) for n, u in DURATION.findall(value)]


def split_reduced(text: str):
    """Return (text outside reduced-motion blocks, list of reduced-motion block bodies)."""
    outside, blocks, pos = [], [], 0
    for match in REDUCED_AT.finditer(text):
        if match.start() < pos:
            continue
        depth, i = 1, match.end()
        while i < len(text) and depth:
            depth += {"{": 1, "}": -1}.get(text[i], 0)
            i += 1
        outside.append(text[pos:match.start()])
        blocks.append(text[match.end():i - 1])
        pos = i
    outside.append(text[pos:])
    return "".join(outside), blocks


def check_sheet(text: str) -> list:
    problems = []
    outside, reduced = split_reduced(text)
    for name, value in TOKEN_DEF.findall(outside):
        values = durations(value)
        if not values:
            continue
        low, high = TOKEN_RANGES.get(name.lower(), (0, NON_LOADER_MAX))
        for ms in values:
            if not low <= ms <= high:
                problems.append(f"{name}: {ms:g}ms outside {low}-{high}ms")
    for prop, value in MOTION_DECL.findall(outside):
        if prop.lower().startswith("animation") and any(n in value for n in LOADER_ANIMATIONS):
            continue
        for ms in durations(value):
            if ms > NON_LOADER_MAX:
                problems.append(f"{prop}: {ms:g}ms exceeds non-loader cap {NON_LOADER_MAX}ms")
    for block in reduced:
        for name, value in TOKEN_DEF.findall(block):
            if "var(" in value.lower() or any(ms != 0 for ms in durations(value)):
                problems.append(f"reduced-motion {name}: '{value.strip()}' must be 0ms")
        for prop, value in MOTION_DECL.findall(block):
            if NONE_VALUE.match(value):
                continue
            if "var(" in value.lower() or any(ms != 0 for ms in durations(value)):
                problems.append(f"reduced-motion {prop}: '{value.strip()}' must be none or 0ms")
    return problems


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
        problems = check_sheet(text)
        if problems:
            failures += 1
            print(f"FAIL {rel}: " + "; ".join(problems))
        else:
            print(f"PASS {rel}")
    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=str(Path(__file__).resolve().parents[2]))
    return check(Path(parser.parse_args().root))


if __name__ == "__main__":
    sys.exit(main())
