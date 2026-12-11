import json
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from datetime import date
from pathlib import Path
from unittest.mock import Mock

from scripts.rule_checks import tool_admission as check

AS_OF = date(2026, 12, 11)
PLAN = dict(kind="skill", target_ref="refs/heads/isolated", changes_ci=False,
            overwrites_skill=False, overwrites_rule=False, enabled_on_import=False,
            activate=False, record=dict(
                name="synthetic skill", version="1.2.3", source="https://example.org/skill",
                maturity_evidence="reviewed stable release", impact_evidence="reviewed isolated plan",
                installed_on="2026-12-11", installer="synthetic operator", last_commit="2026-06-11",
                version_evidence="tag inspected", credential_scope_review="no credentials required",
                network_scope_review="offline execution", activation_state_evidence="disabled",
                uninstall_steps="remove isolated installation", rollback_steps="remove generated files",
            ))


class ToolAdmission(unittest.TestCase):
    def test_calendar_month_cutoff(self):
        for value, expected in (("2026-06-11", True), ("2026-12-11", True),
                                ("2026-06-10", False), ("2026-12-12", False),
                                ("2026-06-31", False), (None, False)):
            with self.subTest(value=value):
                self.assertEqual(check.recent(value, AS_OF), expected)
        self.assertTrue(check.recent("2026-02-28", date(2026, 8, 31)))
        self.assertFalse(check.recent("2026-02-27", date(2026, 8, 31)))

    def test_each_evidence_field_is_required(self):
        for key in PLAN["record"]:
            with self.subTest(key=key):
                for substitute in (None, "TBD"):
                    plan = deepcopy(PLAN)
                    plan["record"][key] = substitute
                    self.assertTrue(list(check.violations(plan, AS_OF)))

    def test_protected_change_denies_before_application(self):
        for key, value in (("target_ref", "main"), ("target_ref", "refs/heads/main"),
                           ("changes_ci", True), ("overwrites_skill", True), ("overwrites_rule", True)):
            with self.subTest(key=key, value=value):
                apply = Mock()
                self.assertFalse(check.guarded_apply(dict(PLAN, **{key: value}), AS_OF, apply))
                apply.assert_not_called()
        apply = Mock()
        self.assertTrue(check.guarded_apply(PLAN, AS_OF, apply))
        apply.assert_called_once_with()

    def test_invalid_ref_denies_before_application(self):
        for target in (None, "", "HEAD", "refs/tags/release", "refs/heads/MAIN",
                       "refs/heads/", "refs/heads/.hidden", "refs/heads/x..y",
                       "refs/heads/x.lock/y", "refs/heads/trailing.", "refs/heads/has space",
                       "refs/heads/x//y", ["refs/heads/isolated"]):
            with self.subTest(target=target):
                apply = Mock()
                self.assertFalse(check.guarded_apply(dict(PLAN, target_ref=target), AS_OF, apply))
                apply.assert_not_called()
        plan = dict(PLAN)
        del plan["target_ref"]
        apply = Mock()
        self.assertFalse(check.guarded_apply(plan, AS_OF, apply))
        apply.assert_not_called()

    def test_explicit_no_ref_operation(self):
        apply = Mock()
        self.assertFalse(check.guarded_apply(dict(PLAN, changes_ref=False), AS_OF, apply))
        apply.assert_not_called()
        self.assertTrue(check.guarded_apply(dict(PLAN, changes_ref=False, target_ref=None), AS_OF, apply))
        apply.assert_called_once_with()

    def test_skill_import_and_version_bound_activation(self):
        for plan in (dict(PLAN, enabled_on_import=True), dict(PLAN, activate=True),
                     dict(PLAN, activate=True, review=dict(approved=True, version="1.2.2"))):
            with self.subTest(plan=plan):
                apply = Mock()
                self.assertFalse(check.guarded_apply(plan, AS_OF, apply))
                apply.assert_not_called()
        approved = dict(PLAN, activate=True, review=dict(approved=True, version="1.2.3"))
        self.assertEqual(list(check.violations(approved, AS_OF)), [])

    def test_log_rejects_unpinned_version_and_bad_date(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / check.LOG
            target.parent.mkdir(parents=True)
            source = Path(check.__file__).resolve().parents[2] / check.LOG
            target.write_text(source.read_text(encoding="utf8") +
                              "\n| synthetic | latest | https://example.org | TBD | checked | 2026-02-30 | test |\n",
                              encoding="utf8")
            errors = " ".join(check.check_log(root))
            for key in ("pinned version", "maturity_evidence", "installation date"):
                self.assertIn(key, errors)

    def test_command_rejects_planted_stale_commit(self):
        plan = deepcopy(PLAN)
        plan["record"]["last_commit"] = "2026-06-10"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "plan.json"
            path.write_text(json.dumps(plan), encoding="utf-8")
            result = subprocess.run([sys.executable, "-B", "-X", "utf8", check.__file__,
                                     "--as-of", AS_OF.isoformat(), "--plan", str(path)],
                                    capture_output=True, text=True)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("within six calendar months", result.stdout)
