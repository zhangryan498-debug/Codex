"""Two-way proof for scripts/rule_checks: each check passes on the tree and fails on a planted violation.

Run: python -B -m unittest -v tests/rule_checks/test_rule_checks.py   (from the repo root)
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHECKS = ROOT / "scripts" / "rule_checks"
WEB = "tools/dt-client-poster-mvp/web"

REDUCED_BLOCK = "@media (prefers-reduced-motion: reduce) { .x { transition: none; } }\n"
SCHEME_BLOCK = "@media (prefers-color-scheme: dark) { .x { color: #fff; } }\n"
MOTION_RULE = ".x { transition: opacity 120ms; }\n"
COLOUR_RULE = ".x { color: #111; }\n"


def run(script: str, root: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-B", str(CHECKS / script), "--root", str(root)],
                          capture_output=True, text=True, encoding="utf-8")


class ExactPins(unittest.TestCase):
    def manifest(self, tmp: str, content: str) -> Path:
        target = Path(tmp) / "tools" / "psd-engine" / "package.json"
        target.parent.mkdir(parents=True)
        target.write_text(content, encoding="utf-8")
        return Path(tmp)

    def test_passes_on_tree(self):
        result = run("check_exact_pins.py", ROOT)
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_fails_on_caret_range(self):
        data = json.loads((ROOT / "tools/psd-engine/package.json").read_text(encoding="utf-8-sig"))
        name = next(iter(data["dependencies"]))
        data["dependencies"][name] = "^" + data["dependencies"][name]
        with tempfile.TemporaryDirectory() as tmp:
            result = run("check_exact_pins.py", self.manifest(tmp, json.dumps(data)))
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("FAIL", result.stdout)

    def test_fails_on_missing_dependencies(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = run("check_exact_pins.py", self.manifest(tmp, "{}"))
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("missing or empty", result.stdout)

    def test_errors_on_non_object_section(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = run("check_exact_pins.py", self.manifest(tmp, '{"dependencies": ["1.0.0"]}'))
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("ERROR", result.stdout)
        self.assertNotIn("Traceback", result.stderr)


class ReducedMotionAndScheme(unittest.TestCase):
    def sheet(self, tmp: str, css: str, name: str = "planted.css") -> Path:
        target = Path(tmp) / WEB / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(css, encoding="utf-8")
        return Path(tmp)

    def test_passes_on_tree(self):
        result = run("check_reduced_motion_and_scheme.py", ROOT)
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_passes_with_both_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = run("check_reduced_motion_and_scheme.py",
                         self.sheet(tmp, MOTION_RULE + COLOUR_RULE + REDUCED_BLOCK + SCHEME_BLOCK))
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_fails_when_only_reduced_motion_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = run("check_reduced_motion_and_scheme.py",
                         self.sheet(tmp, MOTION_RULE + COLOUR_RULE + SCHEME_BLOCK))
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("no @media prefers-reduced-motion", result.stdout)
        self.assertNotIn("no @media prefers-color-scheme", result.stdout)

    def test_fails_when_only_scheme_missing_on_motion_free_sheet(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = run("check_reduced_motion_and_scheme.py", self.sheet(tmp, COLOUR_RULE + REDUCED_BLOCK))
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("no @media prefers-color-scheme", result.stdout)
        self.assertNotIn("no @media prefers-reduced-motion", result.stdout)

    def test_none_reset_is_not_motion(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = run("check_reduced_motion_and_scheme.py",
                         self.sheet(tmp, ".x { transition: none !important; animation:none; }\n"))
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("active motion 0", result.stdout)

    def test_commented_out_blocks_do_not_pass(self):
        css = MOTION_RULE + COLOUR_RULE + "/* " + REDUCED_BLOCK + SCHEME_BLOCK + " */\n"
        with tempfile.TemporaryDirectory() as tmp:
            result = run("check_reduced_motion_and_scheme.py", self.sheet(tmp, css))
        self.assertEqual(result.returncode, 1, result.stdout)

    def test_nested_stylesheet_is_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = run("check_reduced_motion_and_scheme.py", self.sheet(tmp, MOTION_RULE, "sub/nested.css"))
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("sub/nested.css", result.stdout)

    def test_legacy_exemption_is_named_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.sheet(tmp, COLOUR_RULE, "app.css")
            self.sheet(tmp, COLOUR_RULE, "new.css")
            result = run("check_reduced_motion_and_scheme.py", root)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("EXEMPT tools/dt-client-poster-mvp/web/app.css", result.stdout)
        self.assertIn("FAIL tools/dt-client-poster-mvp/web/new.css", result.stdout)

    def test_errors_when_no_stylesheets(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / WEB).mkdir(parents=True)
            result = run("check_reduced_motion_and_scheme.py", Path(tmp))
        self.assertEqual(result.returncode, 2, result.stdout)


if __name__ == "__main__":
    unittest.main()
