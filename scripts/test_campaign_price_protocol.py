import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

if __package__:
    from .migrate_codex_skills import HELPER
else:
    from migrate_codex_skills import HELPER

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

    def legacy_mode(self, root, path):
        metadata = path.lstat()
        relative = path.relative_to(root).as_posix()
        reparse = getattr(metadata, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        self.assertFalse(stat.S_ISLNK(metadata.st_mode) or reparse != 0, f"linked legacy path: {relative}")
        return metadata.st_mode

    def legacy_path_exists(self, root, relative, *, directory):
        path = root
        parts = Path(relative).parts
        for index, part in enumerate(parts):
            path /= part
            try:
                mode = self.legacy_mode(root, path)
            except FileNotFoundError:
                return False
            component = path.relative_to(root).as_posix()
            if directory or index < len(parts) - 1:
                self.assertTrue(stat.S_ISDIR(mode), f"legacy path is not a directory: {component}")
            else:
                self.assertTrue(stat.S_ISREG(mode), f"legacy mirror is not a regular file: {component}")
        return True

    def assert_legacy_parity(self, root, role, source, skill):
        roots = ("agents", "skills", *(f"runtime-agents/{name}/skills" for name in ROLES))
        directories = [
            root / relative for relative in roots
            if self.legacy_path_exists(root, relative, directory=True)
        ]
        mirrors = {
            relative: self.legacy_path_exists(root, relative, directory=False)
            for name in ROLES for relative in legacy_paths(name)
        }
        populated = False
        while directories:
            for child in directories.pop().iterdir():
                mode = self.legacy_mode(root, child)
                if stat.S_ISDIR(mode):
                    directories.append(child)
                else:
                    relative = child.relative_to(root).as_posix()
                    self.assertTrue(stat.S_ISREG(mode), f"legacy path is not a regular file: {relative}")
                    populated = True
        if not populated:
            return

        role_paths = legacy_paths(role)
        for relative in role_paths:
            self.assertTrue(mirrors[relative], f"missing legacy mirror: {relative}")
        for relative, expected in zip(role_paths, (source, skill, skill, skill), strict=True):
            self.assertTrue((root / relative).read_bytes() == expected, f"legacy mirror differs: {relative}")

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

            with self.subTest(role=role, drift="TOML trailing newline"):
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

            with self.subTest(role=role, drift="Skill trailing newline"):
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

    def test_rejects_byte_drift_in_temporary_files(self):
        rebuilt = rebuilt_configs()
        marker = SOURCE_MARKER.rstrip("\n").encode("utf-8") + rb"\n"
        for role in ROLES:
            with self.subTest(role=role), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                source_path = R / f"runtime-agents/{role}/agent.md"
                source = source_path.read_bytes()
                original = source_path.read_text(encoding="utf-8-sig")
                config = (R / f".codex/agents/{role}.toml").read_bytes()
                skill = (R / f".agents/skills/{role}-playbook/SKILL.md").read_bytes()
                self.assert_rebuilt_toml(config, rebuilt[role])
                self.assert_config_contract(tomllib.loads(config.decode("utf-8")), role, original)
                self.assert_skill_digest(role, skill)
                self.assert_protocol_section(source, skill)

                header, separator, payload = config.partition(marker)
                self.assertEqual(separator, marker)
                self.assertTrue(header.startswith(b'name = "'))
                self.assertTrue(payload.startswith(b"---"))
                toml_fixture = root / "role.toml"
                with self.subTest(drift="TOML header byte"):
                    toml_fixture.write_bytes(header.replace(b"name = ", b"name\t= ", 1) + marker + payload)
                    mutated = toml_fixture.read_bytes()
                    self.assertEqual(tomllib.loads(mutated.decode("utf-8")), tomllib.loads(config.decode("utf-8")))
                    with self.assertRaisesRegex(AssertionError, ": TOML differs from rebuild$"):
                        self.assert_rebuilt_toml(mutated, rebuilt[role])

                with self.subTest(drift="TOML post-marker byte"):
                    toml_fixture.write_bytes(header + marker + b"_" + payload[1:])
                    mutated = toml_fixture.read_bytes()
                    self.assertEqual(mutated.partition(marker)[:2], (header, marker))
                    # Byte equality rejects any change. Exercise the tail assertion at its own stage.
                    with self.assertRaisesRegex(AssertionError, ": source marker tail differs$"):
                        self.assert_config_contract(tomllib.loads(mutated.decode("utf-8")), role, original)

                with self.subTest(drift="Skill frontmatter byte"):
                    skill_fixture = root / "SKILL.md"
                    offset = skill.index(b"name: ") + len(b"name: ")
                    self.assertLess(offset, skill.index(b"<!-- CODEX-ADAPTER-BEGIN -->"))
                    self.assertLess(offset, skill.index(PROTOCOL_HEADING))
                    self.assertEqual(skill[offset:offset + 1], role[0].encode("ascii"))
                    skill_fixture.write_bytes(skill[:offset] + skill[offset:offset + 1].upper() + skill[offset + 1:])
                    mutated = skill_fixture.read_bytes()
                    self.assert_protocol_section(source, mutated)
                    with self.assertRaisesRegex(AssertionError, "Skill digest$"):
                        self.assert_skill_digest(role, mutated)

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

    def write_legacy_fixture(self, root, contents, *, omit=None):
        for role in ROLES:
            for relative, data in zip(legacy_paths(role), contents, strict=True):
                mirror = root / relative
                mirror.parent.mkdir(parents=True, exist_ok=True)
                if data is not None and relative != omit:
                    mirror.write_bytes(data)

    def test_legacy_parity_accepts_absent_empty_and_complete_layouts(self):
        source, skill = b"role fixture\n", b"skill fixture\n"
        for layout in ("absent", "empty", "complete"):
            with self.subTest(layout=layout), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                if layout == "empty":
                    self.write_legacy_fixture(root, (None,) * 4)
                elif layout == "complete":
                    self.write_legacy_fixture(root, (source, skill, skill, skill))
                for role in ROLES:
                    self.assert_legacy_parity(root, role, source, skill)

    def test_legacy_parity_rejects_unsafe_components_before_reading(self):
        role, later_role = ROLES[:2]
        cases = [
            ("symlink", "skills", "linked legacy path"),
            ("symlink", f"runtime-agents/{later_role}", "linked legacy path"),
            ("symlink", f"agents/{role}/skills", "linked legacy path"),
            ("symlink", f"runtime-agents/{later_role}/skills", "linked legacy path"),
            ("file symlink", legacy_paths(role)[0], "linked legacy path"),
            ("file symlink", legacy_paths(later_role)[-1], "linked legacy path"),
            ("file", "skills", "legacy path is not a directory"),
            ("file", f"agents/{role}/skills", "legacy path is not a directory"),
            ("directory", legacy_paths(role)[0], "legacy mirror is not a regular file"),
        ]
        if sys.platform == "win32":
            cases.extend([
                ("junction", "skills", "linked legacy path"),
                ("junction", f"agents/{role}/skills", "linked legacy path"),
                ("junction", f"runtime-agents/{later_role}/skills", "linked legacy path"),
            ])

        for kind, relative, diagnostic in cases:
            with self.subTest(kind=kind, path=relative), tempfile.TemporaryDirectory() as temp:
                root = Path(temp) / "repo"
                path = root / relative
                path.parent.mkdir(parents=True)
                source, skill = b"role fixture\n", b"skill fixture\n"
                role_mirror = root / legacy_paths(role)[0]
                if path != role_mirror:
                    role_mirror.parent.mkdir(parents=True, exist_ok=True)
                    role_mirror.write_bytes(source)

                target = Path(temp) / "target"
                if kind == "file symlink":
                    self.write_legacy_fixture(root, (source, skill, skill, skill), omit=relative)
                    target.write_bytes(source if path == role_mirror else skill)
                    self.make_fixture_symlink(path, target, directory=False)
                elif kind in ("symlink", "junction"):
                    target.mkdir()
                    if kind == "junction":
                        subprocess.run(
                            [os.environ["COMSPEC"], "/d", "/c", "mklink", "/J", str(path), str(target)],
                            check=True, capture_output=True, timeout=10,
                        )
                        self.assertEqual(path.lstat().st_reparse_tag, stat.IO_REPARSE_TAG_MOUNT_POINT)
                    else:
                        self.make_fixture_symlink(path, target, directory=True)
                elif kind == "file":
                    path.write_bytes(b"invalid directory")
                else:
                    path.mkdir()

                message = f"{diagnostic}: {relative}"
                with patch.object(Path, "read_bytes", side_effect=AssertionError("mirror read before validation")):
                    with self.assertRaisesRegex(AssertionError, f": {re.escape(message)}$"):
                        self.assert_legacy_parity(root, role, source, skill)

    def make_fixture_symlink(self, path, target, *, directory):
        try:
            path.symlink_to(target, target_is_directory=directory)
        except OSError as error:
            if getattr(error, "winerror", None) == 1314:
                self.skipTest("Windows symlink creation privilege unavailable")
            raise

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
