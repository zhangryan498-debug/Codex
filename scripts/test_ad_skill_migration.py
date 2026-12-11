"""Advertising review rules must survive the existing migration generator."""
import unittest
import migrate_codex_skills as m

class AdMigrationTests(unittest.TestCase):
    def test_review_rebuild_and_idempotence(self):
        for role in ("douyin-ad-buyer", "tiktok-ad-buyer"):
            source=(m.ROOT/f".agents/skills/{role}-playbook/SKILL.md").read_text(encoding="utf-8")
            with self.subTest(role=role):
                self.assertIn("二次审查修订：可复现决策契约",source)
                self.assertEqual(m.adapted(source,role),source)
                self.assertEqual(m.adapted(m.adapted(source,role),role),source)
    def test_four_ad_mirrors(self):
        for role in ("douyin-ad-buyer", "tiktok-ad-buyer"):
            skill = f"{role}-playbook/SKILL.md"
            legacy_locations = (
                (m.ROOT / f"runtime-agents/{role}/skills", skill),
                (m.ROOT / "agents", f"{role}/skills/{skill}"),
                (m.ROOT / "skills", skill),
            )
            with self.subTest(role=role):
                canonical = (m.ROOT / ".agents/skills" / skill).read_bytes()
                # Standalone checkouts omit entire archived mirror directories.
                for directory, relative_path in legacy_locations:
                    if directory.exists() or directory.is_symlink():
                        mirror = directory / relative_path
                        self.assertTrue(mirror.read_bytes() == canonical, str(mirror))
if __name__=="__main__": unittest.main()
