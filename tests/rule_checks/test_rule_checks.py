"""Two-way proof for scripts/rule_checks: each check passes on the tree and fails on a planted violation.

Run: python -B -m unittest tests/rule_checks/test_rule_checks.py   (from the repo root)
"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHECKS = ROOT / "scripts" / "rule_checks"


def run(script: str, root: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-B", str(CHECKS / script), "--root", str(root)],
                          capture_output=True, text=True, encoding="utf-8")


class ExactPins(unittest.TestCase):
    def test_passes_on_tree(self):
        result = run("check_exact_pins.py", ROOT)
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_fails_on_caret_range(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "tools" / "psd-engine" / "package.json"
            target.parent.mkdir(parents=True)
            data = json.loads((ROOT / "tools/psd-engine/package.json").read_text(encoding="utf-8"))
            name = next(iter(data["dependencies"]))
            data["dependencies"][name] = "^" + data["dependencies"][name]
            target.write_text(json.dumps(data), encoding="utf-8")
            result = run("check_exact_pins.py", Path(tmp))
            self.assertEqual(result.returncode, 1, result.stdout)
            self.assertIn("FAIL", result.stdout)


class ReducedMotionAndScheme(unittest.TestCase):
    def test_passes_on_tree(self):
        result = run("check_reduced_motion_and_scheme.py", ROOT)
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_fails_when_reduced_motion_block_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            web = Path(tmp) / "tools" / "dt-client-poster-mvp" / "web"
            shutil.copytree(ROOT / "tools/dt-client-poster-mvp/web", web,
                            ignore=shutil.ignore_patterns("*.js", "*.html"))
            (web / "planted.css").write_text(".x { transition: opacity 200ms; }\n", encoding="utf-8")
            result = run("check_reduced_motion_and_scheme.py", Path(tmp))
            self.assertEqual(result.returncode, 1, result.stdout)
            self.assertIn("FAIL tools/dt-client-poster-mvp/web/planted.css", result.stdout)


if __name__ == "__main__":
    unittest.main()
