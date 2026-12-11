import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

if __package__:
    from .migrate_codex_skills import HELPER
    from .verify_codex_migration import has_legacy_entries
else:
    from migrate_codex_skills import HELPER
    from verify_codex_migration import has_legacy_entries

R = Path(__file__).resolve().parents[1]
SKILL_SHA256 = {
    "douyin-campaign-ops": "7950e600e1a86bb39c9c0a21787034a73ef8ebfe664f9fa5f4c46f601a0f6a65",
    "tiktok-campaign-ops": "034a7422a00cbe5cee2ae5b30d99eaaa9a5fd949365301640a0f0a47a5ada7e2",
    "douyin-shop-ops": "ed7dd28883b9ba099e51878baef8faadfef00c8302912c9125ee7e8981653228",
    "tiktok-shop-ops": "01cf52b1ef6d218d67420bde27e3e671b48303cae041c08f190527536d2ec220",
}
ROLES = tuple(SKILL_SHA256)
SOURCE_MARKER = "--- 原岗位说明开始 ---\n"
PROTOCOL_HEADING = b"## Offline activity price floor protocol (2026-11-11)"
PROTOCOL_HEADING_LINE = re.compile(rb"(?m)^" + re.escape(PROTOCOL_HEADING) + rb"\r?$")
NEXT_SECTION = re.compile(rb"(?m)^#{1,2}[ \t]+")
LEDGER_PHRASE = b"Structured JSON amounts are mandatory ledger data"


def rebuilt_configs():
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        generator = Path("scripts/build_codex_agents.py")
        sources = (R / "runtime-agents").glob("*/agent.md")
        for relative in [generator, *(source.relative_to(R) for source in sources)]:
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(R / relative, target)
        subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(root / generator)],
            cwd=root, check=True, capture_output=True, text=True, timeout=30,
        )
        return {
            role: (root / f".codex/agents/{role}.toml").read_bytes()
            for role in ROLES
        }


def legacy_paths(role):
    return (
        f"agents/{role}/agent.md",
        f"agents/{role}/skills/{role}-playbook/SKILL.md",
        f"skills/{role}-playbook/SKILL.md",
        f"runtime-agents/{role}/skills/{role}-playbook/SKILL.md",
    )


class PriceProtocolTests(unittest.TestCase):
    def assert_rebuilt_toml(self, committed, rebuilt):
        self.assertTrue(committed == rebuilt, "TOML differs from rebuild")

    def assert_config_contract(self, config, role, original):
        self.assertEqual(config["name"], role, "TOML role name")
        self.assertNotIn("model", config.keys(), "TOML model override")
        instructions = config["developer_instructions"]
        self.assertEqual(instructions.count(SOURCE_MARKER), 1, "source marker count")
        self.assertTrue(
            instructions.partition(SOURCE_MARKER)[2] == original + "\n",
            "source marker tail differs",
        )

    def assert_manifest_contract(self, manifest, role, source_bytes):
        expected = {
            "role": role,
            "source": f"runtime-agents/{role}/agent.md",
            "source_sha256": hashlib.sha256(source_bytes).hexdigest(),
            "config": f".codex/agents/{role}.toml",
            "skill": f".agents/skills/{role}-playbook/SKILL.md",
        }
        rows = [row for row in manifest if row["role"] == role]
        self.assertEqual(len(rows), 1, "manifest role count")
        self.assertEqual(rows[0], expected, "manifest entry differs")

    def assert_skill_digest(self, role, skill):
        self.assertEqual(hashlib.sha256(skill).hexdigest(), SKILL_SHA256[role], "Skill digest")

    def assert_resolver(self, resolver):
        self.assertTrue(resolver == HELPER.encode("utf-8"), "resolver differs")

    def assert_protocol_section(self, source, skill):
        source_headings = list(PROTOCOL_HEADING_LINE.finditer(source))
        skill_headings = list(PROTOCOL_HEADING_LINE.finditer(skill))
        self.assertEqual(len(source_headings), len(skill_headings), "protocol heading count differs")
        self.assertEqual(len(source_headings), 1, "expected one protocol heading")

        def section(document, heading):
            end = NEXT_SECTION.search(document, heading.end())
            return document[heading.start():end.start() if end else len(document)]

        source_section = section(source, source_headings[0])
        skill_section = section(skill, skill_headings[0])
        self.assertTrue(source_section == skill_section, "protocol section differs")
        self.assertTrue(LEDGER_PHRASE in source_section, "protocol ledger phrase missing")

    def assert_legacy_parity(self, root, role, source, skill):
        legacy_roots = [root / "agents", root / "skills"]
        legacy_roots.extend(root / f"runtime-agents/{name}/skills" for name in ROLES)
        if not any(has_legacy_entries(folder) for folder in legacy_roots):
            return
        for relative, expected in zip(legacy_paths(role), (source, skill, skill, skill), strict=True):
            mirror = root / relative
            self.assertTrue(mirror.is_file(), f"missing legacy mirror: {relative}")
            self.assertTrue(mirror.read_bytes() == expected, f"legacy mirror differs: {relative}")

    def test_role_and_skill_mirrors(self):
        rebuilt = rebuilt_configs()
        manifest = json.loads((R / ".codex/role-manifest.json").read_text(encoding="utf-8"))
        for role in ROLES:
            with self.subTest(role=role):
                source = R / f"runtime-agents/{role}/agent.md"
                skill = R / f".agents/skills/{role}-playbook/SKILL.md"
                config = (R / f".codex/agents/{role}.toml").read_bytes()
                source_bytes, skill_bytes = source.read_bytes(), skill.read_bytes()
                self.assert_rebuilt_toml(config, rebuilt[role])
                self.assert_config_contract(
                    tomllib.loads(config.decode("utf-8")), role,
                    source.read_text(encoding="utf-8-sig"),
                )
                self.assert_manifest_contract(manifest, role, source_bytes)
                self.assert_skill_digest(role, skill_bytes)
                self.assert_resolver((skill.parent / "scripts/resolve_project.py").read_bytes())
                self.assert_protocol_section(source_bytes, skill_bytes)
                self.assert_legacy_parity(R, role, source_bytes, skill_bytes)

    def test_rejects_role_and_skill_drift(self):
        manifest = json.loads((R / ".codex/role-manifest.json").read_text(encoding="utf-8"))
        for role in ROLES:
            source_path = R / f"runtime-agents/{role}/agent.md"
            source = source_path.read_bytes()
            skill = (R / f".agents/skills/{role}-playbook/SKILL.md").read_bytes()
            raw_config = (R / f".codex/agents/{role}.toml").read_bytes()
            config = tomllib.loads(raw_config.decode("utf-8"))
            original = source_path.read_text(encoding="utf-8-sig")
            instructions = config["developer_instructions"]
            entry = next(row for row in manifest if row["role"] == role)

            with self.subTest(role=role, drift="TOML bytes"):
                with self.assertRaisesRegex(AssertionError, "TOML differs from rebuild"):
                    self.assert_rebuilt_toml(raw_config + b"\n", raw_config)

            for change, diagnostic in (
                ({"name": "wrong-role"}, "TOML role name"),
                ({"model": "unexpected"}, "TOML model override"),
                ({"developer_instructions": instructions.replace(SOURCE_MARKER, "")}, "source marker count"),
                ({"developer_instructions": SOURCE_MARKER + instructions}, "source marker count"),
                ({"developer_instructions": instructions + "\n"}, "source marker tail differs"),
            ):
                with self.subTest(role=role, change=tuple(change), diagnostic=diagnostic):
                    with self.assertRaisesRegex(AssertionError, diagnostic):
                        self.assert_config_contract(config | change, role, original)

            for key in ("source", "source_sha256", "config", "skill", "extra"):
                with self.subTest(role=role, manifest_field=key):
                    with self.assertRaisesRegex(AssertionError, "manifest entry differs"):
                        self.assert_manifest_contract([entry | {key: "unexpected"}], role, source)
            for rows in ([entry | {"role": "wrong-role"}], [entry, entry]):
                with self.subTest(role=role, manifest_count=len(rows)):
                    with self.assertRaisesRegex(AssertionError, "manifest role count"):
                        self.assert_manifest_contract(rows, role, source)

            with self.subTest(role=role, drift="Skill digest"):
                with self.assertRaisesRegex(AssertionError, "Skill digest"):
                    self.assert_skill_digest(role, skill + b"\n")

            with self.subTest(role=role, drift="resolver bytes"):
                with self.assertRaisesRegex(AssertionError, "resolver differs"):
                    self.assert_resolver(HELPER.encode("utf-8") + b"\n")

            changed_skill = skill.replace(LEDGER_PHRASE, LEDGER_PHRASE + b"!", 1)
            source_without_heading = source.replace(PROTOCOL_HEADING, b"", 1)
            skill_without_heading = skill.replace(PROTOCOL_HEADING, b"", 1)
            for left, right, diagnostic in (
                (source, changed_skill, "protocol section differs"),
                (source, skill + PROTOCOL_HEADING + b"\n", "protocol heading count differs"),
                (source_without_heading, skill_without_heading, "expected one protocol heading"),
                (source.replace(LEDGER_PHRASE, b""), skill.replace(LEDGER_PHRASE, b""),
                 "protocol ledger phrase missing"),
            ):
                with self.subTest(role=role, drift=diagnostic):
                    with self.assertRaisesRegex(AssertionError, diagnostic):
                        self.assert_protocol_section(left, right)

    def test_legacy_parity_rejects_missing_or_changed_mirrors(self):
        for role in ROLES:
            with self.subTest(role=role), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                source, skill = b"role fixture\n", b"skill fixture\n"
                self.assert_legacy_parity(root, role, source, skill)
                mirrors = [root / path for path in legacy_paths(role)]
                contents = (source, skill, skill, skill)
                for mirror, data in zip(mirrors, contents, strict=True):
                    with self.subTest(lone_mirror=mirror.relative_to(root).as_posix()):
                        mirror.parent.mkdir(parents=True, exist_ok=True)
                        mirror.write_bytes(data)
                        with self.assertRaisesRegex(AssertionError, "missing legacy mirror"):
                            self.assert_legacy_parity(root, role, source, skill)
                        mirror.unlink()
                for mirror, data in zip(mirrors, contents, strict=True):
                    mirror.write_bytes(data)
                self.assert_legacy_parity(root, role, source, skill)
                for mirror, data in zip(mirrors, contents, strict=True):
                    with self.subTest(mirror=mirror.relative_to(root).as_posix()):
                        mirror.unlink()
                        with self.assertRaisesRegex(AssertionError, "missing legacy mirror"):
                            self.assert_legacy_parity(root, role, source, skill)
                        mirror.write_bytes(data + b"\n")
                        with self.assertRaisesRegex(AssertionError, "legacy mirror differs"):
                            self.assert_legacy_parity(root, role, source, skill)
                        mirror.write_bytes(data)

    def test_native_role_source_binding(self):
        manifest=json.loads((R/".codex/role-manifest.json").read_text(encoding="utf8"))
        for role in ROLES:
            with self.subTest(role=role):
                source=(R/f"runtime-agents/{role}/agent.md").read_text(encoding="utf-8-sig")
                cfg=tomllib.loads((R/f".codex/agents/{role}.toml").read_text(encoding="utf-8-sig"))
                self.assertIn(source,cfg["developer_instructions"])
                self.assertEqual(cfg["name"],role)
                self.assertEqual(sum(x["role"]==role for x in manifest),1)
    def test_protocol_trust_and_scope(self):
        text=(R/"docs/campaign-price-floor-offline.md").read_text(encoding="utf8")
        for item in ["Douyin CN","TikTok PH","not_authorized","not independent evidence","integer minor units","Structured output completeness","hypothetical price","combine_batch_run"]:
            self.assertIn(item,text)

    def test_known_baseline_contract(self):
        text=(R/"docs/campaign-price-floor-offline.md").read_text(encoding="utf8")
        for name in ["fallback_no_activity_net","fallback_flash_only_net","A base_price is not a net amount","actual net remains null"]:
            self.assertIn(name,text)
        for role in ROLES:
            with self.subTest(role=role):
                source=(R/f"runtime-agents/{role}/agent.md").read_text(encoding="utf8")
                self.assertEqual(source.count("### Known baseline and counterfactual branches"),1)
if __name__=="__main__":unittest.main()
