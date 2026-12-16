"""Validate synthetic Douyin ledger reports offline. Exit 0/pass, 1/fail, 2/error."""
import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.ad_decision_contract import ledger, number, ratio

DIRECTIONAL = "仅供方向参考，不作结论依据"
FIELDS = ("gross_roi", "settled_roi", "contribution", "post_ad",
          "break_even_gross", "break_even_settled")
BASELINE = {
    "basis": "mature", "currency": "CNY", "window": "synthetic-window",
    "subject": "synthetic-store", "order_batch": "synthetic-batch",
    "inputs": {"G": 120, "S": 20, "R": 100, "C": 60},
    "reported": dict(zip(FIELDS, (6, 5, 40, 20, 3, 2.5))),
}


def adjustments(value, field):
    """Validate refund or fee deductions keyed by their ledger ID."""
    if not isinstance(value, dict) or any(
        not isinstance(key, str) or not key.strip() or number(amount) <= 0
        for key, amount in value.items()
    ):
        raise ValueError(f"{field} requires a map of adjustment IDs to positive amounts")
    return value


def violations(report):
    basis = report["basis"]
    if basis not in ("forecast", "mature"):
        raise ValueError("basis must be forecast or mature")
    inputs = report["inputs"]
    amounts = {}
    dimensions = ("currency", "window", "subject", "order_batch")
    if not all(isinstance(report[key], str) and report[key].strip() for key in dimensions):
        raise ValueError("matched currency, window, subject and order batch are required")
    for key in ("G", "S", "R", "C"):
        supplied = inputs[key]
        if supplied is None:
            amounts[key] = None
            continue
        if supplied["source"] != "seller" or supplied["basis"] != basis:
            yield f"{key}: source or settlement status mismatch"
        if any(supplied[dimension] != report[dimension] for dimension in dimensions):
            yield f"{key}: reporting dimensions differ"
        if key == "R" and supplied.get("refunds_already_reflected") is not True:
            yield "R: settlement must reflect refunds"
        amounts[key] = number(supplied["amount"])
    g, s, r, c = (amounts[key] for key in ("G", "S", "R", "C"))
    reflected = {}
    if r is not None:
        reflected = adjustments(inputs["R"].get("reflected_adjustments"), "R.reflected_adjustments")
    if c is not None:
        included = adjustments(inputs["C"].get("included_adjustments"), "C.included_adjustments")
        other = Decimal(str(number(inputs["C"].get("other_costs"))))
        adjustment_total = sum(Decimal(str(value)) for value in included.values())
        if other + adjustment_total != Decimal(str(c)):
            yield "C: other costs and listed adjustments must reconcile to the total"
        for key in sorted(reflected.keys() & included.keys()):
            yield f"C: adjustment {key!r} already reflected in R"
    if all(value is not None for value in (g, s, r, c)):
        expected = ledger(g, s, r, c)
    else:
        p = None if r is None or c is None else r - c
        denominator = p if p is not None and p > 0 else None
        expected = dict(gross_roi=ratio(g, s), settled_roi=ratio(r, s), contribution=p,
                        post_ad=None if p is None or s is None else p - s,
                        break_even_gross=ratio(g, denominator),
                        break_even_settled=ratio(r, denominator))
    for key in FIELDS:
        actual = report["reported"][key]
        if actual is not None:
            actual = number(actual, nonnegative=False)
        if actual != expected[key]:
            yield f"{key}: expected {expected[key]!r}, got {actual!r}"
    for key, amount in (("paid_gmv", g), ("settlement_gmv", r)):
        if key in report["reported"] and report["reported"][key] != amount:
            yield f"{key}: reported GMV must match its own basis"
    if report.get("break_even_executable") is True and (
        expected["break_even_gross"] is None or expected["break_even_settled"] is None
    ):
        yield "break-even target requires positive contribution and known numerators"
    if "statistic" in report:
        stat = report["statistic"]
        n = stat.get("n")
        if type(n) is not int or n < 0 or (n < 30 and stat.get("label") != DIRECTIONAL):
            yield "statistic: sample size or directional label missing"


def baseline():
    context = {key: value for key, value in BASELINE.items() if key not in ("inputs", "reported")}
    inputs = {key: dict(context, amount=amount, source="seller")
              for key, amount in BASELINE["inputs"].items()}
    inputs["R"].update(refunds_already_reflected=True, reflected_adjustments={})
    inputs["C"].update(other_costs=inputs["C"]["amount"], included_adjustments={})
    return dict(context, reported=BASELINE["reported"].copy(), inputs=inputs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, help="JSON ledger with basis-tagged inputs")
    args = parser.parse_args()
    try:
        report = json.loads(args.report.read_text(encoding="utf-8-sig")) if args.report else baseline()
        problems = list(violations(report))
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
        print(f"ERROR metric contract: {exc}")
        return 2
    for problem in problems:
        print(f"FAIL {problem}")
    if not problems:
        print("PASS Douyin metric contract")
    return int(bool(problems))


if __name__ == "__main__":
    raise SystemExit(main())
