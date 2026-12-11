"""Rule check R01: art-line rule documents cite only repo paths that exist.

Rule source: .agents/skills/douyin-visual-designer-playbook/SKILL.md L11 and its
scripts/resolve_project.py (audit work/ws-2026-12-10-arch5/audit-5d-art-codify.md
row R01, follow-up N08). Paths in the body are relative to the project root;
a resource that cannot be found must be reported, never invented.

A cited path is a backtick span or a relative markdown link target that names a
repo location. It resolves if it exists under the repo root, the citing file's
folder, or the citing skill package's folder. Placeholders (<x>, *, {x}, ...)
and absolute or URL targets are not repo citations and are skipped.

There is no allowlist: every unresolved citation is printed as FAIL.

Usage: python -B scripts/rule_checks/check_art_repo_paths_and_links.py [--root <repo root>]
Exit 0 = pass, 1 = missing citations, 2 = a scoped document is unreadable.
"""
import argparse
import re
import sys
from pathlib import Path

# Art-line AI-facing documents (audit inventory D01-D37).
SKILL_DIRS = (
    ".agents/skills/douyin-visual-designer-playbook",
    ".agents/skills/tiktok-visual-designer-playbook",
    ".agents/skills/douyin-video-director-playbook",
    ".agents/skills/tiktok-video-director-playbook",
    ".agents/skills/douyin-video-teardown-playbook",
    ".agents/skills/tiktok-video-teardown-playbook",
    ".agents/skills/ecommerce-detail-page-generator-zh",
    ".agents/skills/ecommerce-visual-planning-skill",
    ".agents/skills/hook-master-review",
)
EXTRA_DOCS = (
    "templates/美工设计",
    "docs/双平台短视频编导可拍脚本工作流.md",
    "docs/双平台短视频自动成片双路径工作流.md",
    "docs/本地语音GPU运行说明.md",
)
ROOT_PREFIXES = (
    "docs/", "templates/", "research/", "data-pipeline/", "runtime-agents/", "scripts/",
    ".agents/", "tools/", "references/", "examples/", "agents/", "assets/", "tests/",
    "work/", "data/", ".claude-plugin/",
)
FILE_SUFFIXES = (".md", ".py", ".ps1", ".json", ".yaml", ".yml", ".svg", ".cjs", ".js", ".toml", ".txt")
BACKTICK = re.compile(r"`([^`\n]+)`")
MD_LINK = re.compile(r"\]\(([^)\s]+)\)")
PLACEHOLDER = re.compile(r"[<>*{}$|…]|\.\.\.|xxx|XXX|YYYY")


TREE_ENTRY = re.compile(r"^((?:[│|]\s{3}|\s{4})*)(?:├──|└──)\s+([^\s#（(]+)")
BARE_SCRIPT = re.compile(r"^[A-Za-z0-9_.-]+\.(py|ps1|cjs|mjs|sh)$")
SKIP_WALK = {".git", "node_modules", ".venv", "__pycache__", ".local"}


def ignored_dirs(root: Path) -> tuple[str, ...]:
    """Plain directory entries of the root .gitignore (runtime output, never in a checkout)."""
    try:
        lines = (root / ".gitignore").read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return ()
    return tuple(l.strip().lstrip("/") for l in lines
                 if l.strip().endswith("/") and not l.startswith(("#", "!")) and not re.search(r"[*?\[]", l))


def repo_file_names(root: Path) -> set[str]:
    names: set[str] = set()
    for path in root.rglob("*"):
        if path.is_file() and not SKIP_WALK.intersection(path.relative_to(root).parts):
            names.add(path.name)
    return names


def tree_paths(lines: list[str]) -> list[tuple[int, str]]:
    """Paths drawn in a ├── / └── directory tree inside a fenced block."""
    out: list[tuple[int, str]] = []
    stack: list[str] = []
    in_fence = False
    for number, line in enumerate(lines, 1):
        if line.lstrip().startswith("```"):
            in_fence, stack = not in_fence, []
            continue
        match = TREE_ENTRY.match(line) if in_fence else None
        if not match:
            continue
        depth = len(match.group(1)) // 4
        name = match.group(2)
        stack = stack[:depth] + [name.rstrip("/")]
        if not PLACEHOLDER.search(name):
            out.append((number, "/".join(stack) + ("/" if name.endswith("/") else "")))
    return out


def scoped_documents(root: Path) -> list[Path]:
    docs: list[Path] = []
    for rel in SKILL_DIRS + EXTRA_DOCS:
        base = root / rel
        if base.is_file():
            docs.append(base)
        elif base.is_dir():
            docs.extend(sorted(p for p in base.rglob("*.md") if p.is_file()))
    return docs


def skill_root(root: Path, doc: Path) -> Path | None:
    for rel in SKILL_DIRS:
        base = root / rel
        if base in doc.parents:
            return base
    return None


def candidates(line: str) -> list[str]:
    found: list[str] = []
    for span in BACKTICK.findall(line):
        token = span.strip().rstrip("。，,;；:：)）")
        if " " in token or PLACEHOLDER.search(token) or "://" in token or re.match(r"^[A-Za-z]:[\\/]", token):
            continue
        if token.startswith(ROOT_PREFIXES) and "/" in token.rstrip("/"):
            found.append(token)
        elif token.startswith(ROOT_PREFIXES) and token.endswith("/"):
            found.append(token)
    for target in MD_LINK.findall(line):
        target = target.split("#", 1)[0]
        if not target or "://" in target or target.startswith(("mailto:", "/")) or PLACEHOLDER.search(target):
            continue
        if target.endswith(FILE_SUFFIXES) or target.endswith("/"):
            found.append(target)
    return found


def resolves(root: Path, doc: Path, token: str) -> bool:
    bases = [root, doc.parent]
    package = skill_root(root, doc)
    if package is not None:
        bases.append(package)
    else:
        # Workflow docs outside a package address "the matching skill's" files.
        bases.extend(root / rel for rel in SKILL_DIRS)
    return any((base / token.rstrip("/")).exists() for base in bases)


def check(root: Path) -> int:
    missing: dict[str, list[str]] = {}
    checked = 0
    skipped = ignored_dirs(root)
    names = repo_file_names(root)
    for doc in scoped_documents(root):
        rel_doc = doc.relative_to(root).as_posix()
        try:
            lines = doc.read_text(encoding="utf-8-sig").splitlines()
        except (OSError, UnicodeDecodeError) as exc:
            print(f"ERROR {rel_doc}: {exc}")
            return 2
        cited = [(n, t, False) for n, line in enumerate(lines, 1) for t in candidates(line)]
        cited += [(n, t, False) for n, t in tree_paths(lines)]
        cited += [(n, s.strip(), True) for n, line in enumerate(lines, 1)
                  for s in BACKTICK.findall(line) if BARE_SCRIPT.match(s.strip())]
        for number, token, bare in cited:
            if token.startswith(skipped):
                continue
            checked += 1
            found = token in names if bare else resolves(root, doc, token)
            if not found:
                missing.setdefault(token.rstrip("/"), []).append(f"{rel_doc}:L{number}")
    # A missing folder whose missing child is reported already adds nothing.
    for parent in [t for t in missing if any(o.startswith(t + "/") for o in missing)]:
        del missing[parent]
    for token in sorted(missing):
        print(f"FAIL missing {token} cited at {', '.join(missing[token])}")
    print(f"SUMMARY citations_checked={checked} missing_paths={len(missing)}")
    return 1 if missing else 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=str(Path(__file__).resolve().parents[2]))
    return check(Path(parser.parse_args().root).resolve())


if __name__ == "__main__":
    sys.exit(main())
