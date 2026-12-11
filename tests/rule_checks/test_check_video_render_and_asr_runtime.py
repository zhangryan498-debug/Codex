"""Two-way proof for audit 5d row R03 (check_video_render_and_asr_runtime.py).

The check runs on the real tree (must pass) and on a copy of the five files it
reads, with one planted violation per test (must fail with the exact line).

Run: python -B -m unittest -v tests/rule_checks/test_check_video_render_and_asr_runtime.py   (from the repo root)
"""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "rule_checks" / "check_video_render_and_asr_runtime.py"
FILES = ("scripts/offline_guard/sitecustomize.py", "scripts/offline_pipeline.py", "run_offline.ps1",
         "scripts/render_real_footage.py", "scripts/transcribe_local_video.py")


def run(root: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-B", str(SCRIPT), "--root", str(root)],
                          capture_output=True, text=True, encoding="utf-8")


def fails(stdout: str) -> set[str]:
    return {line.strip() for line in stdout.splitlines() if line.startswith("FAIL")}


class VideoRenderAndAsrRuntime(unittest.TestCase):
    def copy(self, tmp: str) -> Path:
        root = Path(tmp)
        for rel in FILES:
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / rel, root / rel)
        return root

    def edit(self, root: Path, rel: str, old: str, new: str) -> None:
        path = root / rel
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text, f"fixture anchor moved in {rel}")
        path.write_text(text.replace(old, new, 1), encoding="utf-8")

    def test_real_tree_passes(self):
        result = run(ROOT)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("R03: 0 violation(s)", result.stdout)

    def test_copied_tree_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = run(self.copy(tmp))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_fails_when_guard_lets_connect_through(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.copy(tmp)
            self.edit(root, FILES[0], '"socket.connect", ', "")
            result = run(root)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertEqual(fails(result.stdout), {
            "FAIL R03 guard does not block socket.connect (OPEN) in scripts/offline_guard/sitecustomize.py"})

    def test_fails_when_guard_is_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.copy(tmp)
            self.edit(root, FILES[0], "sys.addaudithook(block_network)", "pass")
            result = run(root)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertEqual(len(fails(result.stdout)), 3, result.stdout)

    def test_fails_when_pipeline_drops_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.copy(tmp)
            self.edit(root, FILES[1], 'env["PYTHONPATH"] = str(ROOT / "scripts/offline_guard")',
                      'env["PYTHONPATH"] = str(ROOT / "scripts")')
            result = run(root)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("FAIL R03 scripts/offline_pipeline.py does not put scripts/offline_guard "
                      "on the children's PYTHONPATH", result.stdout)

    # Role 2 remediation 1 and 3 (PR #54 r1): wiring is read from the parsed module.
    PYPATH = 'env["PYTHONPATH"] = str(ROOT / "scripts/offline_guard")'
    NO_PYPATH = "FAIL R03 scripts/offline_pipeline.py does not put scripts/offline_guard on the children's PYTHONPATH"

    def test_fails_when_pythonpath_line_is_commented_out(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.copy(tmp)
            self.edit(root, FILES[1], self.PYPATH, "# " + self.PYPATH)
            result = run(root)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertEqual(fails(result.stdout), {self.NO_PYPATH})

    def test_fails_when_subprocess_run_drops_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.copy(tmp)
            self.edit(root, FILES[1], "cwd=ROOT, env=env, ", "cwd=ROOT, ")
            result = run(root)
        self.assertEqual(result.returncode, 1, result.stdout)
        [line] = fails(result.stdout)
        self.assertRegex(line, r"^FAIL R03 scripts/offline_pipeline\.py:L\d+ subprocess\.run does not pass env= to the child$")

    def test_fails_when_subprocess_run_passes_env_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.copy(tmp)
            self.edit(root, FILES[1], "cwd=ROOT, env=env, ", "cwd=ROOT, env=None, ")
            result = run(root)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("subprocess.run does not pass env= to the child", result.stdout)

    def test_equivalent_pythonpath_form_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.copy(tmp)
            self.edit(root, FILES[1], self.PYPATH, "env['PYTHONPATH'] = str(ROOT / 'scripts' / 'offline_guard')")
            result = run(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    # Role 2 remediation 2 and 3: the runner line only counts outside PowerShell comments.
    RUNNER_LINE = "& $dtPython -X utf8 -u (Join-Path $PSScriptRoot 'scripts\\offline_pipeline.py') @args"
    NO_RUNNER = "FAIL R03 run_offline.ps1 does not run offline_pipeline.py"

    def runner_case(self, new: str) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp:
            root = self.copy(tmp)
            self.edit(root, FILES[2], self.RUNNER_LINE, new)
            return run(root)

    def test_fails_when_runner_line_is_line_commented(self):
        result = self.runner_case("# " + self.RUNNER_LINE)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertEqual(fails(result.stdout), {self.NO_RUNNER})

    def test_fails_when_runner_line_is_block_commented(self):
        result = self.runner_case("<#\n" + self.RUNNER_LINE + "\n#>")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertEqual(fails(result.stdout), {self.NO_RUNNER})

    def test_fails_when_runner_calls_another_script(self):
        result = self.runner_case(self.RUNNER_LINE.replace("offline_pipeline.py", "other_pipeline.py"))
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertEqual(fails(result.stdout), {self.NO_RUNNER})

    def test_fails_on_business_key_in_render_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.copy(tmp)
            self.edit(root, FILES[3], '"decode": "passed",', '"decode": "passed", "business_accepted": True,')
            result = run(root)
        self.assertEqual(result.returncode, 1, result.stdout)
        [line] = fails(result.stdout)
        self.assertTrue(line.startswith("FAIL R03 technical receipt claims a business/human tier at "
                                        "scripts/render_real_footage.py:L"), line)
        self.assertTrue(line.endswith("key 'business_accepted'"), line)

    def test_fails_on_human_review_in_asr_update(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.copy(tmp)
            self.edit(root, FILES[4], "receipt.update(status='completed',",
                      "receipt.update(human_review='passed', status='completed',")
            result = run(root)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("key 'human_review'", result.stdout)

    def test_fails_when_tier_labels_are_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.copy(tmp)
            self.edit(root, FILES[1], "existing frozen snapshots; ", "")
            self.edit(root, FILES[4], ", not human listening or material authentication", "")
            result = run(root)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertEqual(fails(result.stdout), {
            "FAIL R03 offline summary mode label 'frozen snapshots' is gone from scripts/offline_pipeline.py",
            "FAIL R03 ASR verification label 'not human listening' is gone from scripts/transcribe_local_video.py",
        })

    def test_missing_file_exits_2_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.copy(tmp)
            (root / FILES[2]).unlink()
            result = run(root)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("ERROR run_offline.ps1 is missing", result.stdout)
        self.assertNotIn("Traceback", result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
