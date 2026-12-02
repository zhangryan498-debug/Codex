"""Advertising review rules must survive the existing migration generator."""
import unittest
import migrate_codex_skills as m


class AdMigrationTests(unittest.TestCase):
    def test_review_rebuild_and_idempotence(self):
        for role in ("douyin-ad-buyer", "tiktok-ad-buyer"):
            with self.subTest(role=role):
                path = m.ROOT / f".agents/skills/{role}-playbook/SKILL.md"
                source = path.read_text(encoding="utf-8")
                self.assertIn("二次审查修订：可复现决策契约", source)
                rebuilt = m.adapted(source, role)
                self.assertEqual(m.adapted(rebuilt, role), rebuilt)
                self.assertTrue(rebuilt == source, f"Migration would change {path.relative_to(m.ROOT)}")

    def test_four_ad_mirrors(self):
        for role in ("douyin-ad-buyer", "tiktok-ad-buyer"):
            with self.subTest(role=role):
                skill = f"{role}-playbook/SKILL.md"
                current = (m.ROOT / ".agents/skills" / skill).read_bytes()
                archived = (
                    f"runtime-agents/{role}/skills/{skill}",
                    f"agents/{role}/skills/{skill}",
                    f"skills/{skill}",
                )
                missing = [path for path in archived if not (m.ROOT / path).exists()]
                if missing:
                    self.skipTest("Archive inputs missing: " + ", ".join(missing))
                for path in archived:
                    self.assertTrue((m.ROOT / path).read_bytes() == current, f"Skill differs from {path}")

if __name__=="__main__": unittest.main()
