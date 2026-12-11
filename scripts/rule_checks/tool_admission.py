"""Check offline admission records and plans. Exit 0/pass, 1/fail, 2/error."""
import argparse
import calendar
import json
import re
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

LOG = "docs/rules/tool-admission-log.md"
HEADERS = ("名称", "版本或提交", "来源 URL", "开发成熟证据", "无负面影响证据", "安装日期", "安装人")
FIELDS = ("name", "version", "source", "maturity_evidence", "impact_evidence", "installed_on", "installer")
EVIDENCE = ("version_evidence", "credential_scope_review", "network_scope_review",
            "activation_state_evidence", "uninstall_steps", "rollback_steps")
PIN = re.compile(r"(?:v?\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.+-]+)?|[0-9a-fA-F]{7,64})")


def iso_date(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("expected YYYY-MM-DD")
    return date.fromisoformat(value)


def recent(value, today):
    index = today.year * 12 + today.month - 1 - 6
    year, month = divmod(index, 12)
    month += 1
    cutoff = date(year, month, min(today.day, calendar.monthrange(year, month)[1]))
    try:
        return cutoff <= iso_date(value) <= today
    except ValueError:
        return False


def evidence(value):
    return (isinstance(value, str) and bool(value.strip())
            and value.strip().casefold() not in {"-", "—", "tbd", "todo", "n/a", "none", "unknown", "待补", "未知"})


def missing_log_fields(record):
    for key in FIELDS:
        if not evidence(record.get(key)):
            yield key
    if not PIN.fullmatch(str(record.get("version", ""))):
        yield "pinned version"
    source = urlsplit(str(record.get("source", "")))
    if source.scheme != "https" or not source.hostname or source.username or source.password:
        yield "HTTPS source"
    try:
        iso_date(record.get("installed_on"))
    except ValueError:
        yield "installation date"


def valid_branch_ref(ref):
    if not isinstance(ref, str) or not re.fullmatch(
        r"refs/heads/(?:[A-Za-z0-9_][A-Za-z0-9._-]*/)*[A-Za-z0-9_][A-Za-z0-9._-]*", ref
    ):
        return False
    return (".." not in ref and not ref.endswith(".")
            and not any(part.casefold().endswith(".lock") for part in ref.split("/")))


def violations(plan, today):
    record = plan["record"]
    yield from missing_log_fields(record)
    if not recent(record.get("last_commit"), today):
        yield "last commit must fall within six calendar months"
    for key in EVIDENCE:
        if not evidence(record.get(key)):
            yield key
    target_ref = plan.get("target_ref")
    changes_ref = plan.get("changes_ref", True)
    if isinstance(target_ref, str) and target_ref.casefold() in {
        "main", "refs/heads/main", "origin/main", "refs/remotes/origin/main"
    }:
        yield "protected main ref"
    elif changes_ref is False:
        if target_ref is not None:
            yield "no-ref operations must omit the target or set it to null"
    elif changes_ref is not True or not valid_branch_ref(target_ref):
        yield "valid refs/heads target or explicit changes_ref=false required"
    if plan["changes_ci"] is not False:
        yield "protected CI"
    if plan["overwrites_skill"] is not False:
        yield "existing Skill overwrite"
    if plan["overwrites_rule"] is not False:
        yield "existing project rule overwrite"
    if plan["kind"] not in {"tool", "skill"}:
        yield "unknown admission kind"
    if plan["kind"] == "skill":
        if plan["enabled_on_import"] is not False:
            yield "Skill must be disabled on import"
        if plan["activate"] is not False:
            review = plan.get("review", {})
            if (plan["activate"] is not True or review.get("approved") is not True
                    or review.get("version") != record.get("version")):
                yield "activation requires approval for the pinned version"


def guarded_apply(plan, today, apply):
    if list(violations(plan, today)):
        return False
    apply()
    return True


def check_log(root):
    rows = [tuple(cell.strip().strip("\x60") for cell in line.strip().strip("|").split("|"))
            for line in (root / LOG).read_text(encoding="utf-8-sig").splitlines()
            if line.lstrip().startswith("|")]
    if len(rows) < 2 or rows[0] != HEADERS or len(rows[1]) != len(HEADERS) or any(
        not re.fullmatch(r":?-{3,}:?", cell) for cell in rows[1]
    ):
        return ["admission log header"]
    problems = []
    for index, row in enumerate(rows[2:], 1):
        if len(row) != len(FIELDS):
            problems.append(f"log row {index}: expected seven fields")
            continue
        problems.extend(f"log row {index}: {field}" for field in missing_log_fields(dict(zip(FIELDS, row))))
    return problems


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--plan", type=Path, help="JSON install or activation plan")
    parser.add_argument("--as-of", type=iso_date, default=date.today())
    args = parser.parse_args()
    try:
        problems = check_log(args.root)
        if args.plan:
            plan = json.loads(args.plan.read_text(encoding="utf-8-sig"))
            problems.extend(violations(plan, args.as_of))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"ERROR tool admission: {exc}")
        return 2
    for problem in problems:
        print(f"FAIL {problem}")
    if not problems:
        print("PASS tool admission")
    return int(bool(problems))


if __name__ == "__main__":
    raise SystemExit(main())
