import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts.rule_checks import metric_contract as check


class MetricContract(unittest.TestCase):
    def test_formulas_and_gmv_bases(self):
        for field in check.FIELDS + ("paid_gmv", "settlement_gmv"):
            with self.subTest(field=field):
                report = check.baseline()
                self.assertEqual(list(check.violations(report)), [])
                report["reported"][field] = 999
                self.assertIn(field, " ".join(check.violations(report)))

    def test_nonpositive_contribution_cannot_authorize_a_target(self):
        for cost in (100, 120):
            with self.subTest(cost=cost):
                report = check.baseline()
                report["inputs"]["C"]["amount"] = cost
                report["reported"].update(contribution=100-cost, post_ad=80-cost,
                                          break_even_gross=None, break_even_settled=None)
                self.assertEqual(list(check.violations(report)), [])
                report["break_even_executable"] = True
                report["reported"]["break_even_settled"] = 4
                errors = list(check.violations(report))
                self.assertTrue(any("break-even target" in error for error in errors))
                self.assertTrue(any("break_even_settled" in error for error in errors))

    def test_missing_zero_and_known_zero(self):
        cases = (
            ("S", 0, dict(gross_roi=None, settled_roi=None, post_ad=40)),
            ("S", None, dict(gross_roi=None, settled_roi=None, post_ad=None)),
            ("G", None, dict(gross_roi=None, break_even_gross=None)),
            ("R", None, dict(settled_roi=None, contribution=None, post_ad=None,
                             break_even_gross=None, break_even_settled=None)),
            ("G", 0, dict(gross_roi=0, break_even_gross=0)),
            ("R", 0, dict(settled_roi=0, contribution=-60, post_ad=-80,
                          break_even_gross=None, break_even_settled=None)),
        )
        for key, amount, expected in cases:
            with self.subTest(key=key, amount=amount):
                report = check.baseline()
                if amount is None:
                    report["inputs"][key] = None
                else:
                    report["inputs"][key]["amount"] = amount
                report["reported"].update(expected)
                self.assertEqual(list(check.violations(report)), [])
                changed = next(iter(expected))
                report["reported"][changed] = 999
                self.assertIn(changed, " ".join(check.violations(report)))

    def test_forecast_provenance_dimensions_and_duplicate_deductions(self):
        for field, value in (("basis", "forecast"), ("source", "competitor"),
                             ("window", "other"), ("currency", "USD"),
                             ("subject", "other"), ("order_batch", "other"),
                             ("refunds_already_reflected", False)):
            with self.subTest(field=field):
                report = check.baseline()
                report["inputs"]["R"][field] = value
                self.assertTrue(list(check.violations(report)))
        report = check.baseline()
        report["basis"] = "forecast"
        for item in report["inputs"].values():
            item["basis"] = "forecast"
        report["inputs"]["R"].update(refunds_already_reflected=True, reflected_refund=12, reflected_fee=3)
        self.assertEqual(list(check.violations(report)), [])
        report["reported"]["settled_roi"] = (100 - 12 - 3) / 20
        report["reported"]["contribution"] = 100 - 60 - 12 - 3
        errors = " ".join(check.violations(report))
        self.assertIn("settled_roi", errors)
        self.assertIn("contribution", errors)

    def test_sample_boundary(self):
        report = check.baseline()
        report["statistic"] = {"n": 30}
        self.assertEqual(list(check.violations(report)), [])
        report["statistic"]["n"] = 29
        self.assertTrue(list(check.violations(report)))
        report["statistic"]["label"] = "仅供方向参考，不作结论依据"
        self.assertEqual(list(check.violations(report)), [])
        del report["statistic"]["n"]
        self.assertTrue(list(check.violations(report)))

    def test_command_rejects_planted_gross_as_settlement_roi(self):
        report = check.baseline()
        report["reported"]["settled_roi"] = 6
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.json"
            path.write_text(json.dumps(report), encoding="utf-8")
            result = subprocess.run([sys.executable, "-B", "-X", "utf8", check.__file__,
                                     "--report", str(path)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("FAIL settled_roi", result.stdout)
