"""Check regenerated TikTok Skills against the shipped byte fixtures."""

import unittest

from scripts import migrate_codex_skills as migration


class TikTokSkillMigrationTests(unittest.TestCase):
    def test_shipped_byte_parity_and_idempotence(self):
        for role in (
            "tiktok-ad-buyer",
            "tiktok-campaign-ops",
            "tiktok-competitor-analyst",
            "tiktok-lead",
            "tiktok-live-ops",
            "tiktok-selection",
            "tiktok-shop-ops",
            "tiktok-video-director",
            "tiktok-video-teardown",
            "tiktok-visual-designer",
        ):
            fixture = migration.ROOT / ".agents/skills" / f"{role}-playbook" / "SKILL.md"
            expected = fixture.read_bytes()
            generated = migration.adapted(expected.decode("utf-8"), role)
            with self.subTest(role=role, check="committed byte parity"):
                self.assertTrue(generated.encode("utf-8") == expected, fixture.as_posix())
            with self.subTest(role=role, check="second regeneration"):
                regenerated = migration.adapted(generated, role)
                self.assertTrue(regenerated.encode("utf-8") == generated.encode("utf-8"))
