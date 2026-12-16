"""Rule check R01: art-line rule documents cite only repo paths that exist.

Rule source: .agents/skills/douyin-visual-designer-playbook/SKILL.md L11 and its
scripts/resolve_project.py (audit work/ws-2026-12-10-arch5/audit-5d-art-codify.md
row R01, follow-up N08). Paths in the body are relative to the project root;
a resource that cannot be found must be reported, never invented.

A cited path is a backtick span, a relative markdown link target, a bare script
name in backticks, or an entry of a fenced directory tree. It resolves if it
exists under the repo root or the citing file's folder; inside a skill package
also under that package's folder. Documents outside a package resolve only
against the root and their own folder. A bare script name resolves if a file
of that name exists anywhere in the checkout outside ignored folders.

Skipped, by generic rule: placeholders (<x>, *, {x}, ...), absolute or URL
targets, and paths under a plain-folder entry of the root .gitignore (runtime
output that a checkout never contains). There is no allowlist: every unresolved
citation is printed as FAIL.

Usage: python -B scripts/rule_checks/check_art_repo_paths_and_links.py [--root <repo root>]
Exit 0 = pass, 1 = missing citations, 2 = a scoped document is unreadable.
"""
import argparse
import os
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


def normalize(path: str) -> str:
    """Repo-relative form with a trailing slash: './work/models' -> 'work/models/'."""
    return re.sub(r"^\./+", "", path.strip()).lstrip("/").rstrip("/") + "/"


def ignored_dirs(root: Path) -> tuple[str, ...]:
    """Plain folder entries of the root .gitignore (runtime output, never in a checkout)."""
    try:
        lines = (root / ".gitignore").read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return ()
    out = []
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith(("#", "!")) or not line.endswith("/") or re.search(r"[*?\[]", line):
            continue
        out.append(normalize(line))
    return tuple(out)


def is_ignored(token: str, skipped: tuple[str, ...]) -> bool:
    return bool(skipped) and normalize(token).startswith(skipped)


def repo_file_names(root: Path, skipped: tuple[str, ...]) -> set[str]:
    names: set[str] = set()
    for current, dirnames, filenames in os.walk(root):
        rel = Path(current).relative_to(root).as_posix()
        prefix = "" if rel == "." else rel + "/"
        dirnames[:] = [d for d in dirnames
                       if d not in SKIP_WALK and not normalize(prefix + d).startswith(skipped or ("\0",))]
        names.update(filenames)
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
        # Role 2 note (b), PR #49: `./docs/x.md` is the same citation as `docs/x.md`.
        token = re.sub(r"^\./+", "", token)
        if " " in token or PLACEHOLDER.search(token) or "://" in token or re.match(r"^[A-Za-z]:[\\/]", token):
            continue
        if token.startswith(ROOT_PREFIXES) and ("/" in token.rstrip("/") or token.endswith("/")):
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
    return any((base / token.rstrip("/")).exists() for base in bases)


def check(root: Path) -> int:
    missing: dict[str, list[str]] = {}
    checked = 0
    skipped = ignored_dirs(root)
    names = repo_file_names(root, skipped)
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
        doc_missing: dict[str, list[int]] = {}
        for number, token, bare in cited:
            if is_ignored(token, skipped):
                continue
            checked += 1
            found = token in names if bare else resolves(root, doc, token)
            if not found:
                doc_missing.setdefault(token.rstrip("/"), []).append(number)
        # Within one document, a missing folder whose missing child it also cites adds nothing.
        for parent in [t for t in doc_missing if any(o.startswith(t + "/") for o in doc_missing)]:
            del doc_missing[parent]
        for token, numbers in doc_missing.items():
            missing.setdefault(token, []).extend(f"{rel_doc}:L{n}" for n in numbers)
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
