"""Two-way proof for the art-line rule checks (audit 5d rows R01, R05, R35, R37).

Each check is run on the real tree and on a small planted tree. On the real tree
a check either passes or reports exactly the violations the tree has today; the
expected sets below are the receipt's list, not an allowlist inside the check.

Run: python -B -m unittest -v tests/rule_checks/test_art_rule_checks.py   (from the repo root)
"""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHECKS = ROOT / "scripts" / "rule_checks"
PLANNING = ".agents/skills/ecommerce-visual-planning-skill"
DESIGNER = ".agents/skills/douyin-visual-designer-playbook"

# Known violations on dt-project 52249167 (see receipt). Fixing them is later prose work.
KNOWN_MISSING_PATHS = {
    "agents/openai.yaml", "assets/icon.svg", "douyin_feed.py", "paste-bundle.md", "research",
    "scripts/resolve_project.py",
}
KNOWN_PACKAGE_FAILS = {
    "FAIL R35 CN/EN out of sync: README.md has 11 H2 sections, README.en.md has 9",
    "FAIL R37 media output targets a folder inside the repo at "
    ".agents/skills/ecommerce-visual-planning-skill/tools/watermark.py:L28: "
    'OUT_DIR = ROOT / "assets" / "showcase"',
}


def run(script: str, root: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-B", str(CHECKS / script), "--root", str(root)],
                          capture_output=True, text=True, encoding="utf-8")


def fails(stdout: str) -> set[str]:
    return {line.strip() for line in stdout.splitlines() if line.startswith("FAIL")}


def write(root: Path, rel: str, text: str) -> None:
    target = root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


class ArtRepoPaths(unittest.TestCase):
    SCRIPT = "check_art_repo_paths_and_links.py"

    def tree(self, tmp: str, body: str) -> Path:
        root = Path(tmp)
        write(root, "docs/knowledge/data-channel.md", "x\n")
        write(root, "data-pipeline/douyin_public.py", "x\n")
        write(root, f"{DESIGNER}/scripts/resolve_project.py", "x\n")
        write(root, ".gitignore", "work/\n")
        write(root, f"{DESIGNER}/SKILL.md", body)
        return root

    def test_tree_reports_exactly_known_missing(self):
        result = run(self.SCRIPT, ROOT)
        self.assertEqual(result.returncode, 1, result.stdout)
        reported = {line.split()[2] for line in fails(result.stdout)}
        self.assertEqual(reported, KNOWN_MISSING_PATHS, result.stdout)

    def test_clean_tree_passes(self):
        body = ("See `docs/knowledge/data-channel.md`, `douyin_public.py`, `scripts/resolve_project.py`,\n"
                "runtime `work/models/`, placeholder `docs/<topic>.md`, [link](../../../docs/knowledge/data-channel.md).\n")
        with tempfile.TemporaryDirectory() as tmp:
            result = run(self.SCRIPT, self.tree(tmp, body))
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_fails_on_planted_dead_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = run(self.SCRIPT, self.tree(tmp, "Read `docs/knowledge/planted-missing.md` first.\n"))
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("FAIL missing docs/knowledge/planted-missing.md", result.stdout)

    def test_fails_on_planted_dead_link_bare_script_and_tree_entry(self):
        body = ("[gone](missing-guide.md) and `planted_feed.py`\n"
                "```\nskill/\n├── present.md\n└── tools/\n    └── planted.py\n```\n")
        with tempfile.TemporaryDirectory() as tmp:
            root = self.tree(tmp, body)
            write(root, f"{DESIGNER}/present.md", "x\n")
            result = run(self.SCRIPT, root)
        self.assertEqual(result.returncode, 1, result.stdout)
        reported = {line.split()[2] for line in fails(result.stdout)}
        self.assertEqual(reported, {"missing-guide.md", "planted_feed.py", "tools/planted.py"}, result.stdout)

    def test_out_of_package_doc_does_not_resolve_against_skills(self):
        # Role 2 remediation 1: a skill-internal path cited from docs/ must not borrow a skill folder.
        with tempfile.TemporaryDirectory() as tmp:
            root = self.tree(tmp, "ok\n")
            write(root, "docs/本地语音GPU运行说明.md", "Run `scripts/resolve_project.py`.\n")
            result = run(self.SCRIPT, root)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("FAIL missing scripts/resolve_project.py cited at docs/本地语音GPU运行说明.md:L1", result.stdout)

    def test_gitignore_entries_are_normalized(self):
        # Role 2 remediation 2: trimmed comments, no trailing slash, ./ prefix.
        with tempfile.TemporaryDirectory() as tmp:
            root = self.tree(tmp, "See `work/models` and `./work/models/a.bin` and `data/cache`.\n")
            write(root, ".gitignore", "  # comment/\nwork/models/\n  data/cache/  \n")
            result = run(self.SCRIPT, root)
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_ignored_folder_cannot_satisfy_bare_script(self):
        # Role 2 remediation 3: an untracked script under a gitignored folder does not count.
        with tempfile.TemporaryDirectory() as tmp:
            root = self.tree(tmp, "Use `planted_feed.py`.\n")
            write(root, "work/planted_feed.py", "x\n")
            result = run(self.SCRIPT, root)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("FAIL missing planted_feed.py", result.stdout)

    def test_leading_dot_slash_is_stripped_before_prefix_match(self):
        # Role 2 note (b), PR #49: `./docs/...` must be checked like `docs/...`, not skipped.
        with tempfile.TemporaryDirectory() as tmp:
            root = self.tree(tmp, "Read `./docs/knowledge/data-channel.md` and `./docs/knowledge/planted-gone.md`.\n")
            result = run(self.SCRIPT, root)
        self.assertEqual(result.returncode, 1, result.stdout)
        reported = {line.split()[2] for line in fails(result.stdout)}
        self.assertEqual(reported, {"docs/knowledge/planted-gone.md"}, result.stdout)

    def test_parent_pruning_is_per_document(self):
        # Role 2 remediation 4: another document's missing child must not hide this document's dead folder.
        with tempfile.TemporaryDirectory() as tmp:
            root = self.tree(tmp, "See `docs/gone/` here.\n")
            write(root, "docs/本地语音GPU运行说明.md", "See `docs/gone/child.md`.\n")
            result = run(self.SCRIPT, root)
        self.assertEqual(result.returncode, 1, result.stdout)
        reported = {line.split()[2] for line in fails(result.stdout)}
        self.assertEqual(reported, {"docs/gone", "docs/gone/child.md"}, result.stdout)


class SkillPackageIntegrity(unittest.TestCase):
    SCRIPT = "check_skill_package_integrity.py"

    def package(self, tmp: str) -> Path:
        """Copy of the visual-planning package with the two known violations repaired."""
        root = Path(tmp)
        shutil.copytree(ROOT / PLANNING, root / PLANNING,
                        ignore=shutil.ignore_patterns("__pycache__", "watermark.py"))
        write(root, f"{PLANNING}/README.md", "# r\n## a\n## b\n")
        write(root, f"{PLANNING}/README.en.md", "# r\n## a\n## b\n")
        return root

    def test_tree_reports_exactly_known_violations(self):
        result = run(self.SCRIPT, ROOT)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("PASS R35 " + PLANNING + "/tools/verify_skill.py exit 0", result.stdout)
        self.assertEqual(fails(result.stdout), KNOWN_PACKAGE_FAILS, result.stdout)

    def test_clean_package_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = run(self.SCRIPT, self.package(tmp))
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_fails_when_verify_skill_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.package(tmp)
            skill = root / PLANNING / "SKILL.md"
            skill.write_text(skill.read_text(encoding="utf-8").replace("暂停句", "停"), encoding="utf-8")
            result = run(self.SCRIPT, root)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn(f"FAIL R35 {PLANNING}/tools/verify_skill.py exit 1", result.stdout)

    def test_missing_verify_skill_exits_2_cleanly(self):
        # Role 2 note (a), PR #49: a missing verify_skill.py is exit 2 with ERROR, never a traceback.
        with tempfile.TemporaryDirectory() as tmp:
            root = self.package(tmp)
            (root / PLANNING / "tools" / "verify_skill.py").unlink()
            result = run(self.SCRIPT, root)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn(f"ERROR {PLANNING}/tools/verify_skill.py is missing", result.stdout)
        self.assertNotIn("Traceback", result.stdout + result.stderr)

    def test_fails_on_planted_secret_without_printing_it(self):
        planted = "sk-" + "A1b2C3d4E5f6G7h8I9j0K1l2"
        with tempfile.TemporaryDirectory() as tmp:
            root = self.package(tmp)
            write(root, f"{DESIGNER}/notes.md", f"key: {planted}\n")
            result = run(self.SCRIPT, root)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn(f"FAIL R05 possible secret (openai-style key) at {DESIGNER}/notes.md:L1", result.stdout)
        self.assertNotIn(planted, result.stdout)

    def test_fails_on_planted_binary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.package(tmp)
            (root / PLANNING / "examples" / "shot.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00")
            result = run(self.SCRIPT, root)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn(f"FAIL R35 binary file in art skill package: {PLANNING}/examples/shot.png", result.stdout)

    def test_fails_on_planted_cn_en_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.package(tmp)
            write(root, f"{PLANNING}/README.en.md", "# r\n## a\n")
            result = run(self.SCRIPT, root)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("FAIL R35 CN/EN out of sync: README.md has 2 H2 sections, README.en.md has 1", result.stdout)

    def test_fails_on_planted_repo_output_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.package(tmp)
            write(root, f"{PLANNING}/tools/render.py", 'OUTPUT_DIR = ROOT / "renders"\n')
            result = run(self.SCRIPT, root)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn(f"FAIL R37 media output targets a folder inside the repo at {PLANNING}/tools/render.py:L1", result.stdout)

    def test_fails_on_secret_in_workflow_doc(self):
        # Role 2 remediation 5: D35-D37 single-file docs are in R05 scope.
        planted = "sk-" + "Z9y8X7w6V5u4T3s2R1q0P9o8"
        with tempfile.TemporaryDirectory() as tmp:
            root = self.package(tmp)
            write(root, "docs/本地语音GPU运行说明.md", f"token {planted}\n")
            result = run(self.SCRIPT, root)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("FAIL R05 possible secret (openai-style key) at docs/本地语音GPU运行说明.md:L1", result.stdout)
        self.assertNotIn(planted, result.stdout)

    def test_fails_on_json_secret_literal(self):
        # Role 2 remediation 6: "api_key": "..." in JSON.
        planted = "Q" + "w3rTy8uIoP1aSdF2gH"
        with tempfile.TemporaryDirectory() as tmp:
            root = self.package(tmp)
            write(root, f"{DESIGNER}/config.json", '{"api_key": "' + planted + '"}\n')
            result = run(self.SCRIPT, root)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn(f"FAIL R05 possible secret (assigned secret literal) at {DESIGNER}/config.json:L1", result.stdout)
        self.assertNotIn(planted, result.stdout)

    def test_comment_line_is_not_repo_output(self):
        # Role 2 remediation 7: an explanatory comment is not an output default.
        with tempfile.TemporaryDirectory() as tmp:
            root = self.package(tmp)
            write(root, f"{PLANNING}/tools/render.py", '# never: OUT_DIR = ROOT / "assets"\nOUT = Path("C:/assets")\n')
            result = run(self.SCRIPT, root)
        self.assertEqual(result.returncode, 0, result.stdout)


if __name__ == "__main__":
    unittest.main()
