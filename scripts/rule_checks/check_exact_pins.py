"""Rule check P01: the PSD engine declares exact dependency versions.

Rule source: tools/psd-engine/README.md L4 ("The engine loads the exact direct
dependency versions declared in package.json") and docs/WORKBENCH.md L8.
A range (^, ~, *, x, >, <, ||, -, latest, tags, URLs) would let an install drift
from the versions the startup check expects.

Usage: python -B scripts/rule_checks/check_exact_pins.py [--root <repo root>]
Exit 0 = pass, 1 = violation, 2 = manifest missing or unreadable.
"""
import argparse
import json
import re
import sys
from pathlib import Path

MANIFESTS = ("tools/psd-engine/package.json",)
SECTIONS = ("dependencies", "devDependencies", "optionalDependencies")
EXACT = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$")


def check(root: Path) -> int:
    failures = 0
    for rel in MANIFESTS:
        path = root / rel
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            print(f"ERROR {rel}: {exc}")
            return 2
        if not isinstance(data, dict):
            print(f"ERROR {rel}: top level is {type(data).__name__}, expected an object")
            return 2
        for section in SECTIONS:
            if section in data and not isinstance(data[section], dict):
                print(f"ERROR {rel}: {section} is {type(data[section]).__name__}, expected an object")
                return 2
        if not data.get("dependencies"):
            print(f"FAIL {rel}: dependencies is missing or empty, nothing to check")
            failures += 1
        for section in SECTIONS:
            for name, spec in (data.get(section) or {}).items():
                if not isinstance(spec, str) or not EXACT.match(spec):
                    print(f"FAIL {rel} {section}.{name} = {spec!r} is not an exact version")
                    failures += 1
                else:
                    print(f"PASS {rel} {section}.{name} = {spec}")
    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=str(Path(__file__).resolve().parents[2]))
    return check(Path(parser.parse_args().root))


if __name__ == "__main__":
    sys.exit(main())
