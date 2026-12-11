"""Rule checks R05, R35, R37: art skill packages stay intact, secret-free and binary-free.

Rule sources (audit work/ws-2026-12-10-arch5/audit-5d-art-codify.md):
- R05  douyin-visual-designer-playbook/SKILL.md L15: secrets are read only from
       protected credentials and never written into skills, prompts, repo or reports.
       Scope: the 9 art skill packages, templates/美工设计 and workflow docs D35-D37.
- R35  ecommerce-visual-planning-skill/CONTRIBUTING.md L31-57 + tools/verify_skill.py:
       verify_skill.py passes (run as-is, never edited, thresholds untouched),
       CN/EN versions stay in sync (same number of H2 sections), no binaries.
       【法】【推】【验】 coverage is FILE-LEVEL PRESENCE ONLY, exactly as
       verify_skill.py checks it. Per-entry tagging (CONTRIBUTING.md L49, L56) is
       not enforced here; it stays prose until R38 (check_copy_compliance_lint.py).
- R37  ecommerce-visual-planning-skill/tools/watermark.py L28, L120 (follow-up N07):
       art tool scripts must not default media output into a folder inside the repo.
       Comment lines are not scanned.

There is no allowlist: every violation is printed as FAIL. Secret values are
never printed, only the file, line and pattern name.

Usage: python -B scripts/rule_checks/check_skill_package_integrity.py [--root <repo root>]
Exit 0 = pass, 1 = violation, 2 = verify_skill.py missing or could not run, or a file unreadable.
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

ART_SKILLS = (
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
ART_EXTRA = (
    "templates/美工设计",
    "docs/双平台短视频编导可拍脚本工作流.md",
    "docs/双平台短视频自动成片双路径工作流.md",
    "docs/本地语音GPU运行说明.md",
)
VISUAL_PLANNING = ".agents/skills/ecommerce-visual-planning-skill"
VERIFY_SKILL = VISUAL_PLANNING + "/tools/verify_skill.py"
CN_EN_PAIRS = (("SKILL.md", "SKILL.en.md"), ("README.md", "README.en.md"))
BINARY_SUFFIXES = {
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tif", ".tiff", ".psd", ".mp4", ".mov",
    ".webm", ".mp3", ".wav", ".m4a", ".zip", ".7z", ".rar", ".ttf", ".otf", ".ttc", ".woff", ".woff2",
    ".pdf", ".exe", ".dll",
}
SECRET_PATTERNS = (
    ("openai-style key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}")),
    ("aws access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b")),
    ("google api key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}")),
    ("private key block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("assigned secret literal", re.compile(
        r"(?i)\b(api[_-]?key|secret|token|password|access[_-]?key)\b[\"']?\s*[:=]\s*[\"'][A-Za-z0-9_\-+/=]{16,}[\"']")),
)
# R37: an output directory derived from the package/repo root, or a literal repo media folder.
REPO_OUTPUT = (
    re.compile(r"^\s*\w*OUT\w*\s*=\s*ROOT\b"),
    re.compile(r"ROOT\s*/\s*[\"'](assets|showcase|output|outputs|renders?)[\"']"),
)


class Unreadable(Exception):
    pass


def art_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for rel in ART_SKILLS + ART_EXTRA:
        base = root / rel
        if base.is_file():
            files.append(base)
        elif base.is_dir():
            files.extend(sorted(p for p in base.rglob("*") if p.is_file() and "__pycache__" not in p.parts))
    return files


def is_binary(path: Path) -> bool:
    if path.suffix.lower() in BINARY_SUFFIXES:
        return True
    try:
        return b"\x00" in path.read_bytes()[:8192]
    except OSError as exc:
        raise Unreadable(f"{path}: {exc}") from exc


def run_verify_skill(root: Path) -> tuple[int, int]:
    script = root / VERIFY_SKILL
    if not script.is_file():
        print(f"ERROR {VERIFY_SKILL} is missing")
        return 0, 2
    result = subprocess.run([sys.executable, "-B", str(script)], capture_output=True,
                            text=True, encoding="utf-8", errors="replace", cwd=str(script.parents[1]))
    for line in result.stdout.splitlines():
        if line.strip():
            print(f"  verify_skill: {line}")
    if result.returncode == 0:
        print(f"PASS R35 {VERIFY_SKILL} exit 0")
        return 0, 0
    if result.returncode == 1:
        print(f"FAIL R35 {VERIFY_SKILL} exit 1")
        return 1, 0
    print(f"ERROR {VERIFY_SKILL} exit {result.returncode}: {result.stderr.strip()[:300]}")
    return 0, 2


def read_lines(path: Path) -> list[str]:
    try:
        return path.read_text(encoding="utf-8-sig").splitlines()
    except OSError as exc:
        raise Unreadable(f"{path}: {exc}") from exc


def h2_count(path: Path) -> int:
    in_fence = False
    count = 0
    for line in read_lines(path):
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        elif not in_fence and line.startswith("## "):
            count += 1
    return count


def check(root: Path) -> int:
    failures, error = run_verify_skill(root)
    if error:
        return 2
    package = root / VISUAL_PLANNING
    for cn, en in CN_EN_PAIRS:
        cn_path, en_path = package / cn, package / en
        if not (cn_path.is_file() and en_path.is_file()):
            print(f"FAIL R35 CN/EN pair {cn} / {en} incomplete in {VISUAL_PLANNING}")
            failures += 1
            continue
        a, b = h2_count(cn_path), h2_count(en_path)
        if a != b:
            print(f"FAIL R35 CN/EN out of sync: {cn} has {a} H2 sections, {en} has {b}")
            failures += 1
        else:
            print(f"PASS R35 CN/EN {cn} / {en}: {a} H2 sections each")
    for path in art_files(root):
        rel = path.relative_to(root).as_posix()
        if is_binary(path):
            print(f"FAIL R35 binary file in art skill package: {rel}")
            failures += 1
            continue
        try:
            lines = read_lines(path)
        except UnicodeDecodeError:
            print(f"FAIL R35 undecodable (binary?) file in art skill package: {rel}")
            failures += 1
            continue
        for number, line in enumerate(lines, 1):
            for name, pattern in SECRET_PATTERNS:
                if pattern.search(line):
                    print(f"FAIL R05 possible secret ({name}) at {rel}:L{number} (value not shown)")
                    failures += 1
            code = line.split("#", 1)[0] if path.suffix == ".py" else ""
            if code.strip() and any(p.search(code) for p in REPO_OUTPUT):
                print(f"FAIL R37 media output targets a folder inside the repo at {rel}:L{number}: {line.strip()}")
                failures += 1
    print(f"SUMMARY violations={failures}")
    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=str(Path(__file__).resolve().parents[2]))
    try:
        return check(Path(parser.parse_args().root).resolve())
    except Unreadable as exc:
        print(f"ERROR unreadable {exc}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
