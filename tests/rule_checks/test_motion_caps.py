"""Two-way proof for C14 check_motion_caps.py: passes on the tree, fails on planted violations.

Run: python -B -m unittest -v tests/rule_checks/test_motion_caps.py   (from the repo root)
"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "rule_checks" / "check_motion_caps.py"
WEB = "tools/dt-client-poster-mvp/web"
GOOD_TOKENS = ":root { --motion-press: 85ms; --motion-feedback: 125ms; --motion-enter: 145ms; --motion-out: cubic-bezier(.2,.75,.25,1); }\n"
GOOD_REDUCED = "@media (prefers-reduced-motion: reduce) { .x { transition: none; animation: none !important; } }\n"


def run(root: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-B", str(SCRIPT), "--root", str(root)],
                          capture_output=True, text=True, encoding="utf-8")


class MotionCaps(unittest.TestCase):
    def planted(self, css: str) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / WEB / "planted.css"
            target.parent.mkdir(parents=True)
            target.write_text(css, encoding="utf-8")
            return run(Path(tmp))

    def assertFails(self, css: str, needle: str):
        result = self.planted(css)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn(needle, result.stdout)

    def test_passes_on_tree(self):
        result = run(ROOT)
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_passes_on_compliant_sheet(self):
        result = self.planted(GOOD_TOKENS + ".x { transition: opacity 0.2s; }\n" + GOOD_REDUCED)
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_bounds_are_inclusive(self):
        css = ":root { --motion-press: 70ms; --motion-fast: 130ms; --motion-state: 160ms; --motion-overlay: 200ms; }\n"
        self.assertEqual(self.planted(css).returncode, 0)

    def test_fails_press_too_slow(self):
        self.assertFails(GOOD_TOKENS.replace("85ms", "91ms"), "--motion-press: 91ms outside 70-90ms")

    def test_fails_press_too_fast(self):
        self.assertFails(GOOD_TOKENS.replace("85ms", "60ms"), "--motion-press: 60ms outside 70-90ms")

    def test_fails_fast_token(self):
        self.assertFails(GOOD_TOKENS.replace("125ms", "140ms"), "--motion-feedback: 140ms outside 115-130ms")

    def test_fails_state_token(self):
        self.assertFails(":root { --motion-state: 0.17s; }", "--motion-state: 170ms outside 140-160ms")

    def test_fails_overlay_token(self):
        self.assertFails(":root { --motion-overlay: 220ms; }", "--motion-overlay: 220ms outside 0-200ms")

    def test_fails_literal_non_loader_duration(self):
        self.assertFails(".x { animation: spin-in 250ms ease; }", "animation: 250ms exceeds non-loader cap 200ms")

    def test_fails_literal_delay(self):
        self.assertFails(".x { transition-delay: .3s; }", "transition-delay: 300ms exceeds")

    def test_fails_reduced_motion_nonzero(self):
        self.assertFails("@media (prefers-reduced-motion: reduce) { .x { transition: opacity 50ms; } }",
                         "reduced-motion transition")

    def test_fails_reduced_motion_var(self):
        self.assertFails("@media (prefers-reduced-motion: reduce) { .x { transition: color var(--motion-press); } }",
                         "must be none or 0ms")

    def test_no_preference_block_is_normal_motion(self):
        ok = "@media (prefers-reduced-motion: no-preference) { .x { transition: opacity 120ms; } }"
        self.assertEqual(self.planted(ok).returncode, 0)
        self.assertFails(ok.replace("120ms", "250ms"), "transition: 250ms exceeds non-loader cap 200ms")

    def test_negated_reduce_block_is_normal_motion(self):
        css = "@media not (prefers-reduced-motion: reduce) { .x { transition: opacity 120ms; } }"
        self.assertEqual(self.planted(css).returncode, 0)

    def test_fails_reduced_motion_uppercase_var(self):
        self.assertFails("@media (prefers-reduced-motion: reduce) { .x { transition: color VAR(--motion-press); } }",
                         "must be none or 0ms")

    def test_fails_reduced_motion_token_var_override(self):
        self.assertFails("@media (prefers-reduced-motion: reduce) { :root { --motion-press: var(--motion-enter); } }",
                         "reduced-motion --motion-press")

    def test_reduced_motion_zero_passes(self):
        css = "@media (prefers-reduced-motion: reduce) { :root { --motion-press: 0ms; } .x { transition: opacity 0s; } }"
        self.assertEqual(self.planted(css).returncode, 0)

    def test_commented_out_violation_ignored(self):
        self.assertEqual(self.planted("/* .x { transition: opacity 900ms; } */ .y { color: red; }").returncode, 0)

    def test_errors_without_stylesheets(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(run(Path(tmp)).returncode, 2)


if __name__ == "__main__":
    unittest.main()
