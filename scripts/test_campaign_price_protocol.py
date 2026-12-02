import json,tomllib,unittest
from pathlib import Path
R=Path(__file__).resolve().parents[1]
ROLES=("douyin-campaign-ops","tiktok-campaign-ops","douyin-shop-ops","tiktok-shop-ops")
PROTOCOL_HEADING = "## Offline activity price floor protocol (2026-11-11)"
ARCHIVE_PROTOCOL = Path("docs/campaign-price-floor-offline.md")


class PriceProtocolTests(unittest.TestCase):
    def protocol_section(self, path):
        text = path.read_text(encoding="utf-8-sig")
        self.assertEqual(text.count(PROTOCOL_HEADING), 1, str(path))
        return text.split(PROTOCOL_HEADING, 1)[1].split("\n## ", 1)[0].strip()

    def test_role_and_skill_mirrors(self):
        for role in ROLES:
            with self.subTest(role=role):
                source = self.protocol_section(R / f"runtime-agents/{role}/agent.md")
                skill = self.protocol_section(R / f".agents/skills/{role}-playbook/SKILL.md")
                self.assertEqual(source, skill)
                self.assertIn("Structured JSON amounts are mandatory ledger data", source)
                self.assertEqual(source.count("### Known baseline and counterfactual branches"), 1)

    def test_native_role_source_binding(self):
        manifest=json.loads((R/".codex/role-manifest.json").read_text(encoding="utf8"))
        for role in ROLES:
            with self.subTest(role=role):
                source=(R/f"runtime-agents/{role}/agent.md").read_text(encoding="utf-8-sig")
                cfg=tomllib.loads((R/f".codex/agents/{role}.toml").read_text(encoding="utf-8-sig"))
                self.assertIn(source,cfg["developer_instructions"])
                self.assertEqual(cfg["name"],role)
                self.assertEqual(sum(x["role"]==role for x in manifest),1)
    def read_archived_protocol(self):
        try:
            return (R / ARCHIVE_PROTOCOL).read_text(encoding="utf8")
        except FileNotFoundError:
            self.skipTest(f"Archive input missing: {ARCHIVE_PROTOCOL.as_posix()}")

    def test_protocol_trust_and_scope(self):
        text = self.read_archived_protocol()
        for item in ["Douyin CN","TikTok PH","not_authorized","not independent evidence","integer minor units","Structured output completeness","hypothetical price","combine_batch_run"]:
            self.assertIn(item,text)

    def test_known_baseline_contract(self):
        text = self.read_archived_protocol()
        for name in ["fallback_no_activity_net","fallback_flash_only_net","A base_price is not a net amount","actual net remains null"]:
            self.assertIn(name,text)
if __name__=="__main__":unittest.main()
