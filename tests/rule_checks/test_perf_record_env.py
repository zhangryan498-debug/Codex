"""Two-way proof for C19 check_perf_record_env.py: passes on the tree, fails on planted violations.

Run: python -B -m unittest -v tests/rule_checks/test_perf_record_env.py   (from the repo root)
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "rule_checks" / "check_perf_record_env.py"
GOOD = {
    "date_utc": "2026-12-11T08:00:00Z",
    "commit": "52249167067556bbca883d2029254cb75e13992c",
    "os_build": "Windows 10 Pro 10.0.19045",
    "cpu_gpu": "synthetic CPU / synthetic GPU",
    "power_mode": "balanced, AC",
    "runtime": "Chrome 131.0",
    "viewport_mode": "1366x768 light",
    "entry_command": "npm run workbench",
}
GOOD_MD = "# Perf record\n\n| field | value |\n|---|---|\n" + "".join(f"| {k} | `{v}` |\n" for k, v in GOOD.items())


def run(root: Path, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-B", str(SCRIPT), "--root", str(root), *extra],
                          capture_output=True, text=True, encoding="utf-8")


class PerfRecordEnv(unittest.TestCase):
    def planted(self, name: str, content: str, folder: str = "docs/acceptance/perf", *extra: str):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / folder / name
            target.parent.mkdir(parents=True)
            target.write_text(content, encoding="utf-8")
            return run(Path(tmp), *extra)

    def assertFails(self, result, needle: str):
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn(needle, result.stdout)

    def test_passes_on_tree(self):
        result = run(ROOT)
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_passes_on_empty_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = run(Path(tmp))
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("nothing to check", result.stdout)

    def test_passes_complete_json(self):
        self.assertEqual(self.planted("perf-2026-12-11-workbench.json", json.dumps(GOOD)).returncode, 0)

    def test_passes_complete_markdown_table(self):
        result = self.planted("perf-2026-12-11-workbench.md", GOOD_MD)
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_passes_markdown_list(self):
        md = "".join(f"- {k}: {v}\n" for k, v in GOOD.items())
        self.assertEqual(self.planted("perf-2026-12-11-list.md", md).returncode, 0)

    def test_fails_missing_field(self):
        data = dict(GOOD)
        del data["power_mode"]
        self.assertFails(self.planted("perf-2026-12-11-workbench.json", json.dumps(data)),
                         "missing fields: power_mode")

    def test_fails_empty_field_markdown(self):
        self.assertFails(self.planted("perf-2026-12-11-workbench.md", GOOD_MD.replace("`balanced, AC`", "")),
                         "missing fields: power_mode")

    def test_fails_bad_name_in_acceptance(self):
        self.assertFails(self.planted("workbench-perf.json", json.dumps(GOOD)), "name is not perf-YYYY-MM-DD")

    def test_fails_bad_commit(self):
        data = dict(GOOD, commit="HEAD")
        self.assertFails(self.planted("perf-2026-12-11-x.json", json.dumps(data)), "commit is not")

    def test_fails_bad_date(self):
        data = dict(GOOD, date_utc="yesterday")
        self.assertFails(self.planted("perf-2026-12-11-x.json", json.dumps(data)), "date_utc is not")

    def test_fails_non_string_json_values(self):
        data = dict(GOOD, cpu_gpu={}, runtime=[], power_mode=False, commit=1234567)
        self.assertFails(self.planted("perf-2026-12-11-x.json", json.dumps(data)),
                         "missing fields: commit, cpu_gpu, power_mode, runtime")

    def test_passes_bold_keys(self):
        md = "".join(f"- **{k}**: {v}\n" for k, v in GOOD.items())
        result = self.planted("perf-2026-12-11-bold.md", md)
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_passes_yaml_quoted_values(self):
        md = "".join(f'{k}: "{v}"\n' for k, v in GOOD.items())
        result = self.planted("perf-2026-12-11-yaml.md", md)
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_passes_three_column_table(self):
        md = "| field | value | notes |\n|---|---|---|\n" + "".join(f"| {k} | {v} | n/a |\n" for k, v in GOOD.items())
        result = self.planted("perf-2026-12-11-table3.md", md)
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_passes_entry_command_with_pipe(self):
        data = dict(GOOD, entry_command="npm run workbench | Tee-Object perf.log")
        md = "".join(f"- {k}: {v}\n" for k, v in data.items())
        result = self.planted("perf-2026-12-11-pipe.md", md)
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_date_utc_validation(self):
        for bad in ("2026-99-99T00:00:00Z", "2026-12-11T08:00:00+07:00", "2026-12-11 yesterday"):
            with self.subTest(bad=bad):
                self.assertFails(self.planted("perf-2026-12-11-x.json", json.dumps(dict(GOOD, date_utc=bad))),
                                 "date_utc is not a valid ISO-8601 UTC timestamp")
        for good in ("2026-12-11T08:00:00Z", "2026-12-11T08:00:00+00:00"):
            with self.subTest(good=good):
                result = self.planted("perf-2026-12-11-x.json", json.dumps(dict(GOOD, date_utc=good)))
                self.assertEqual(result.returncode, 0, result.stdout)

    def test_scans_legacy_docs_perf(self):
        self.assertFails(self.planted("anything.md", "runtime: Chrome\n", "docs/perf"), "missing fields")

    def test_path_argument_is_scanned(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as cap:
            capture = Path(cap) / "local.json"
            capture.write_text(json.dumps({"runtime": "Chrome"}), encoding="utf-8")
            result = run(Path(tmp), "--path", str(capture))
        self.assertFails(result, "missing fields")

    def test_errors_on_missing_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(run(Path(tmp), "--path", str(Path(tmp) / "nope.json")).returncode, 2)

    def test_errors_on_invalid_json(self):
        result = self.planted("perf-2026-12-11-x.json", "{not json")
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertNotIn("Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()
