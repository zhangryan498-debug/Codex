"""Exercise the migration verifier CLI against isolated synthetic role trees."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


class VerifyCodexMigrationTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.output = self.root / 'codex-migration.json'
        self.script = self.root / 'scripts/verify_codex_migration.py'
        self.script.parent.mkdir()
        shutil.copyfile(Path(__file__).with_name(self.script.name), self.script)
        self.source = 'Canonical role instructions.\nSecond line.\n'
        self.roles = []
        for index in range(20):
            role = f'fixture-role-{index:02}'
            row = {
                'role': role,
                'source': f'runtime-agents/{role}/agent.md',
                'config': f'.codex/agents/{role}.toml',
                'skill': f'.agents/skills/{role}-playbook/SKILL.md',
                'source_sha256': hashlib.sha256(self.source.encode()).hexdigest(),
            }
            self.roles.append(row)
            self.write(row['source'], self.source)
            self.write_config(row, role, self.source)
            self.write(row['skill'], '# Skill\n')
        self.first = self.roles[0]
        self.write_manifest()

    def write(self, path, content):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding='utf-8', newline='\n')

    def write_manifest(self):
        self.write('.codex/role-manifest.json', json.dumps(self.roles))

    def write_config(self, row, name, instructions, extra=''):
        config = f'name = {json.dumps(name)}\n'
        if instructions is not None:
            config += f'developer_instructions = {json.dumps(instructions)}\n'
        self.write(row['config'], config + extra)

    def write_mirrors(self, roles):
        for row in roles:
            self.write(f"agents/{row['role']}/agent.md", self.source)

    def run_cli(self):
        return subprocess.run(
            [sys.executable, '-B', '-X', 'utf8', '-O', str(self.script),
             '--output', str(self.output)],
            cwd=self.root, capture_output=True, text=True, encoding='utf-8',
        )

    def assert_rejected(self, message):
        result = self.run_cli()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(message, result.stderr)
        self.assertFalse(self.output.exists())

    def read_success(self):
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(self.output.read_text(encoding='utf-8'))
        self.assertEqual(report['canonical_role_sources'], 'passed')
        self.assertEqual(report['role_count'], 20)
        self.assertNotIn('role_sources_and_mirrors', report)
        self.assertNotIn('role_sources_and_mirrors', json.loads(result.stdout))
        return report

    def test_absent_mirrors_and_receipt_scan(self):
        self.write('work/codex-runs/example/result.json', '{"exit_code": 0}')
        self.write('work/codex-runs/example/answer.md', 'Example answer')
        report = self.read_success()
        self.assertEqual(report['legacy_agents_mirrors'], 'archived_absent')
        self.assertEqual(report['legacy_mirror_count'], 0)
        self.assertEqual(report['native_named_role_execution'],
                         'not_verified_interface_has_no_role_selector')
        self.assertIn('Structural verification', report['scope'])
        self.assertEqual(report['receipts'], [{
            'exit_code': 0,
            'answer_exists': True,
            'evidence': 'work/codex-runs/example',
            'task_review_required': True,
        }])

    def test_empty_legacy_directories(self):
        (self.root / 'agents/empty/nested').mkdir(parents=True)
        self.assertEqual(self.read_success()['legacy_agents_mirrors'], 'archived_absent')

    def test_complete_mirrors(self):
        self.write_mirrors(self.roles)
        report = self.read_success()
        self.assertEqual(report['legacy_agents_mirrors'], 'passed')
        self.assertEqual(report['legacy_mirror_count'], 20)

    def test_wrong_role_count(self):
        self.roles.pop()
        self.write_manifest()
        self.assert_rejected('exactly 20 roles')

    def test_duplicate_role(self):
        self.roles[-1] = self.first
        self.write_manifest()
        self.assert_rejected('duplicate role')

    def test_noncanonical_manifest_paths(self):
        for field in ('source', 'config', 'skill'):
            with self.subTest(field=field):
                original = self.first[field]
                alternate = f'other/{Path(original).name}'
                self.write(alternate, (self.root / original).read_text(encoding='utf-8'))
                self.first[field] = alternate
                self.write_manifest()
                self.assert_rejected(f'manifest {field} must be')
                self.first[field] = original

    def test_tampered_source_sha256(self):
        self.first['source_sha256'] = '0' * 64
        self.write_manifest()
        self.assert_rejected('source SHA-256 mismatch')

    def test_wrong_toml_name(self):
        self.write_config(self.first, 'wrong-name', self.source)
        self.assert_rejected('TOML name mismatch')

    def test_invalid_toml(self):
        self.write(self.first['config'], 'name = [')
        self.assert_rejected('Invalid value')

    def test_missing_or_truncated_canonical_source(self):
        for instructions in (None, self.source.splitlines()[0]):
            with self.subTest(instructions=instructions):
                self.write_config(self.first, self.first['role'], instructions)
                self.assert_rejected('developer_instructions must contain the full canonical source')

    def test_model_override(self):
        self.write_config(self.first, self.first['role'], self.source, 'model = "override"\n')
        self.assert_rejected('TOML model override is forbidden')

    def test_missing_skill(self):
        (self.root / self.first['skill']).unlink()
        self.assert_rejected('missing SKILL.md')

    def test_unrelated_legacy_file_requires_mirrors(self):
        self.write('agents/notes/archive.txt', 'Legacy content')
        self.assert_rejected('missing legacy mirror')

    def test_partial_mirrors(self):
        self.write_mirrors(self.roles[:-1])
        self.assert_rejected('missing legacy mirror')

    def test_drifted_mirror(self):
        self.write_mirrors(self.roles)
        mirror = self.root / 'agents' / self.roles[-1]['role'] / 'agent.md'
        mirror.write_bytes(self.source.replace('\n', '\r\n').encode())
        self.assert_rejected('legacy mirror differs from source')


if __name__ == '__main__':
    unittest.main()
