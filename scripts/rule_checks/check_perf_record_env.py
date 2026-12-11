"""Rule check C19: every performance record states its measurement environment.

Rule source: AGENTS.md 工作台体验 L12 (性能记录注明测量环境). Path and field list: Role 2's
final ruling recorded with the approved audit work/ws-2026-12-10-arch5/audit-5d-frontend-codify-r3.md
(SHA-256 091B2869...DC0C03).

Where records are found:
  docs/acceptance/perf/   every .md/.json file; its name must be perf-YYYY-MM-DD-<scope>.{md,json}
  docs/perf/              every .md/.json file, if the folder exists (README.md is skipped)
  --path <file or dir>    extra local captures (repeatable); a folder contributes its .md/.json files

Each record needs all 8 fields with a non-empty value:
  date_utc, commit, os_build, cpu_gpu, power_mode, runtime, viewport_mode, entry_command
date_utc must be a real ISO-8601 UTC timestamp (YYYY-MM-DDTHH:MM[:SS[.f]] with Z or +00:00);
commit must be a 7-40 character hex SHA.
JSON records: a top-level object with these keys; only string values count. Markdown records:
a line per field, as `field: value`, `- **field**: value` or a table row `| field | value | ... |`
(backticks / bold allowed on the name; one outer pair of quotes or backticks stripped from the value).

No records at all is a pass (nothing to check), and the output says so.

Usage: python -B scripts/rule_checks/check_perf_record_env.py [--root <repo root>] [--path <p>]...
Exit 0 = pass, 1 = violation, 2 = unreadable record or missing --path.
"""
import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

FIELDS = ("date_utc", "commit", "os_build", "cpu_gpu", "power_mode", "runtime", "viewport_mode", "entry_command")
ACCEPTANCE_DIR = "docs/acceptance/perf"
LEGACY_DIR = "docs/perf"
NAME = re.compile(r"^perf-\d{4}-\d{2}-\d{2}-[A-Za-z0-9][A-Za-z0-9._-]*\.(md|json)$")
UTC = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|\+00:00)$")
SHA = re.compile(r"^[0-9a-fA-F]{7,40}$")
SUFFIXES = {".md", ".json"}
EMPH = r"(?:\*\*|__)?"


class Unreadable(Exception):
    pass


def valid_utc(value: str) -> bool:
    """ISO-8601 UTC (Z or +00:00) with a real calendar date and time."""
    if not UTC.match(value):
        return False
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


def unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "`\"'":
        value = value[1:-1].strip()
    return value


def md_fields(text: str) -> dict:
    """Table rows `| field | value | ...` (extra columns allowed) or `field: value` / list lines.

    Field names may be wrapped in ** / __ and backticks. Key-value values keep any `|`.
    One balanced outer pair of backticks or quotes is stripped from the value.
    """
    found = {}
    for field in FIELDS:
        key = rf"{EMPH}`?{field}`?{EMPH}"
        table = re.compile(rf"(?im)^\s*\|\s*{key}\s*\|([^|\r\n]*)")
        pair = re.compile(rf"(?im)^\s*(?:[-*+]\s+)?{key}\s*:\s*{EMPH}[ \t]*(.*?)[ \t]*$")
        match = table.search(text) or pair.search(text)
        if match:
            found[field] = unquote(match.group(1))
    return found


def record_fields(path: Path) -> dict:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, ValueError) as exc:
        raise Unreadable(str(exc))
    if path.suffix.lower() == ".json":
        try:
            data = json.loads(text)
        except ValueError as exc:
            raise Unreadable(f"invalid JSON: {exc}")
        if not isinstance(data, dict):
            raise Unreadable("top level is not an object")
        # Only string values count; {}, [], booleans and numbers are treated as missing.
        return {k: v.strip() for k, v in data.items() if k in FIELDS and isinstance(v, str)}
    return md_fields(text)


def problems_for(path: Path, require_name: bool) -> list:
    problems = []
    if require_name and not NAME.match(path.name):
        problems.append("name is not perf-YYYY-MM-DD-<scope>.{md,json}")
    fields = record_fields(path)
    missing = [f for f in FIELDS if not fields.get(f)]
    if missing:
        problems.append("missing fields: " + ", ".join(missing))
    if fields.get("date_utc") and not valid_utc(fields["date_utc"]):
        problems.append("date_utc is not a valid ISO-8601 UTC timestamp")
    if fields.get("commit") and not SHA.match(fields["commit"]):
        problems.append("commit is not a 7-40 hex SHA")
    return problems


def collect(root: Path, extra: list) -> list:
    records = []
    acceptance = root / ACCEPTANCE_DIR
    if acceptance.is_dir():
        records += [(p, True) for p in sorted(acceptance.rglob("*")) if p.is_file() and p.suffix.lower() in SUFFIXES]
    legacy = root / LEGACY_DIR
    if legacy.is_dir():
        records += [(p, False) for p in sorted(legacy.rglob("*"))
                    if p.is_file() and p.suffix.lower() in SUFFIXES and p.name.lower() != "readme.md"]
    for item in extra:
        if item.is_dir():
            records += [(p, False) for p in sorted(item.rglob("*")) if p.is_file() and p.suffix.lower() in SUFFIXES]
        elif item.is_file():
            records.append((item, False))
        else:
            raise FileNotFoundError(str(item))
    return records


def check(root: Path, extra: list) -> int:
    try:
        records = collect(root, extra)
    except FileNotFoundError as exc:
        print(f"ERROR --path not found: {exc}")
        return 2
    if not records:
        print(f"PASS 0 perf records under {ACCEPTANCE_DIR}, {LEGACY_DIR} or --path (nothing to check)")
        return 0
    failures = 0
    for path, require_name in records:
        shown = path.relative_to(root).as_posix() if path.is_relative_to(root) else str(path)
        try:
            problems = problems_for(path, require_name)
        except Unreadable as exc:
            print(f"ERROR {shown}: {exc}")
            return 2
        if problems:
            failures += 1
            print(f"FAIL {shown}: " + "; ".join(problems))
        else:
            print(f"PASS {shown}")
    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=str(Path(__file__).resolve().parents[2]))
    parser.add_argument("--path", action="append", default=[])
    args = parser.parse_args()
    root = Path(args.root).resolve()
    return check(root, [Path(p).resolve() for p in args.path])


if __name__ == "__main__":
    sys.exit(main())
