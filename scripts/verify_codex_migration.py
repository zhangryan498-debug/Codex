"""Verify portable role/Skill sources and actual run receipts without model calls."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tomllib

ROOT = Path(__file__).resolve().parents[1]
ROLE_COUNT = 20


def raise_walk_error(error):
    raise error


def has_legacy_entries(root):
    try:
        root.lstat()
    except FileNotFoundError:
        return False
    if root.is_symlink():
        raise ValueError('agents/ must be a directory')
    for directory, directories, files in os.walk(root, onerror=raise_walk_error):
        if files or any((Path(directory) / name).is_symlink() for name in directories):
            return True
    return False


def verify_roles():
    roles = json.loads((ROOT / '.codex/role-manifest.json').read_text(encoding='utf-8'))
    if not isinstance(roles, list) or len(roles) != ROLE_COUNT:
        raise ValueError(f'manifest must contain exactly {ROLE_COUNT} roles')

    legacy_root = ROOT / 'agents'
    has_mirrors = has_legacy_entries(legacy_root)
    seen = set()
    for row in roles:
        role = row['role']
        if not isinstance(role, str) or not re.fullmatch(r'[a-z][a-z0-9-]*', role):
            raise ValueError(f'invalid role name: {role!r}')
        if role in seen:
            raise ValueError(f'duplicate role: {role}')
        seen.add(role)

        paths = {
            'source': f'runtime-agents/{role}/agent.md',
            'config': f'.codex/agents/{role}.toml',
            'skill': f'.agents/skills/{role}-playbook/SKILL.md',
        }
        for field, expected in paths.items():
            if row[field] != expected:
                raise ValueError(f'{role}: manifest {field} must be {expected}')

        source = ROOT / paths['source']
        source_bytes = source.read_bytes()
        if hashlib.sha256(source_bytes).hexdigest() != row['source_sha256']:
            raise ValueError(f'{role}: source SHA-256 mismatch')

        if has_mirrors:
            mirror = legacy_root / role / 'agent.md'
            if not mirror.is_file():
                raise ValueError(f'{role}: missing legacy mirror')
            if mirror.read_bytes() != source_bytes:
                raise ValueError(f'{role}: legacy mirror differs from source')

        config = tomllib.loads((ROOT / paths['config']).read_text(encoding='utf-8'))
        if config.get('name') != role:
            raise ValueError(f'{role}: TOML name mismatch')
        instructions = config.get('developer_instructions')
        if not isinstance(instructions, str) or source.read_text(encoding='utf-8-sig') not in instructions:
            raise ValueError(f'{role}: developer_instructions must contain the full canonical source')
        if 'model' in config:
            raise ValueError(f'{role}: TOML model override is forbidden')
        if not (ROOT / paths['skill']).is_file():
            raise ValueError(f'{role}: missing SKILL.md')

    return ROLE_COUNT if has_mirrors else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'work/migration-verification.json')
    args = parser.parse_args()
    try:
        mirror_count = verify_roles()
        receipts = []
        for result in sorted((ROOT / 'work/codex-runs').glob('*/result.json')):
            row = json.loads(result.read_text(encoding='utf-8-sig'))
            answer = result.parent / 'answer.md'
            row['answer_exists'] = answer.exists()
            row['evidence'] = result.parent.relative_to(ROOT).as_posix()
            # Successful process does not imply its business/task output passed review.
            row['task_review_required'] = True
            receipts.append(row)

        summary = {
            'canonical_role_sources': 'passed',
            'legacy_agents_mirrors': 'passed' if mirror_count else 'archived_absent',
            'legacy_mirror_count': mirror_count,
            'role_count': ROLE_COUNT,
        }
        report = {
            **summary,
            'native_named_role_execution': 'not_verified_interface_has_no_role_selector',
            'receipts': receipts,
            'scope': 'Structural verification; read actual answers for task acceptance.',
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n',
                               encoding='utf-8', newline='\n')
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f'{parser.prog}: {error}\n')
    print(json.dumps({**summary, 'run_receipts': len(receipts)}))


if __name__ == '__main__':
    main()
