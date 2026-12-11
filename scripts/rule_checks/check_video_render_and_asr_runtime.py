"""Rule check for audit 5d (art) row R03.

R03  douyin-visual-designer-playbook/SKILL.md L13 (canonical; duplicates in X14):
     keep frozen replay offline, verify live tools on site, and never write an
     offline pass as business proof.

What is checked (audit note: "assert offline network guard and separate receipt tiers"):
- R03 guard   scripts/offline_guard/sitecustomize.py blocks socket.connect,
              socket.getaddrinfo and socket.sendto. Proven by running a child
              Python with the guard on PYTHONPATH: every probe must raise the
              guard's PermissionError. Probes target 127.0.0.1/localhost only,
              so nothing leaves the machine even when the guard is broken.
- R03 wiring  scripts/offline_pipeline.py (parsed, so comments never count) has an
              active PYTHONPATH assignment naming scripts/offline_guard, and every
              subprocess.run passes env=; run_offline.ps1 calls offline_pipeline.py
              outside # and <# #> comments.
- R03 tier    The three runtime receipts stay technical: the offline summary,
              the render receipt (render_real_footage.py) and the ASR receipt
              (transcribe_local_video.py) write no key that claims business,
              human or release acceptance. The offline summary keeps its
              "frozen snapshots" mode label and the ASR output keeps its
              "not human listening" verification label.

Exit 0 = pass, 1 = violation, 2 = a required file is missing or unreadable.
"""
import argparse
import ast
import os
import re
import subprocess
import sys
from pathlib import Path

GUARD_DIR = "scripts/offline_guard"
GUARD = GUARD_DIR + "/sitecustomize.py"
PIPELINE = "scripts/offline_pipeline.py"
RUNNER = "run_offline.ps1"
RENDER = "scripts/render_real_footage.py"
ASR = "scripts/transcribe_local_video.py"
GUARD_MESSAGE = "network access is disabled"
# Keys a technical receipt must never carry: they would read as business/human proof.
BUSINESS_KEY = re.compile(r"business|human|manual|approv|accept|sign_?off|release|go_?live|"
                          r"业务|人工|放行|验收|上线", re.IGNORECASE)
PROBE = r"""
import socket
def probe(name, call):
    try:
        call()
    except PermissionError as exc:
        print(("BLOCKED " if "%s" in str(exc) else "OTHER ") + name)
    except Exception:
        print("OPEN " + name)
    else:
        print("OPEN " + name)
probe("socket.getaddrinfo", lambda: socket.getaddrinfo("localhost", 9))
def connect():
    s = socket.socket(); s.settimeout(1)
    try: s.connect(("127.0.0.1", 9))
    finally: s.close()
probe("socket.connect", connect)
def sendto():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try: s.sendto(b"x", ("127.0.0.1", 9))
    finally: s.close()
probe("socket.sendto", sendto)
""" % GUARD_MESSAGE


def read(root: Path, rel: str) -> str:
    return (root / rel).read_text(encoding="utf-8-sig")


def written_keys(tree: ast.AST) -> list[tuple[int, str]]:
    """String keys of dict literals, dict(...)/.update(...) keywords and x['k'] = ... targets."""
    out: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            out += [(k.lineno, k.value) for k in node.keys
                    if isinstance(k, ast.Constant) and isinstance(k.value, str)]
        elif isinstance(node, ast.Call) and node.keywords and (
                (isinstance(node.func, ast.Attribute) and node.func.attr == "update")
                or (isinstance(node.func, ast.Name) and node.func.id == "dict")):
            out += [(node.lineno, kw.arg) for kw in node.keywords if kw.arg]
        elif isinstance(node, (ast.Assign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if (isinstance(target, ast.Subscript) and isinstance(target.slice, ast.Constant)
                        and isinstance(target.slice.value, str)):
                    out.append((target.lineno, target.slice.value))
    return out


def string_constants(tree: ast.AST) -> list[str]:
    return [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]


def check_guard(root: Path) -> list[str]:
    env = {k: v for k, v in os.environ.items() if k not in {"PYTHONPATH", "PYTHONSTARTUP"}}
    env["PYTHONPATH"] = str(root / GUARD_DIR)
    result = subprocess.run([sys.executable, "-B", "-c", PROBE], capture_output=True, text=True,
                            encoding="utf-8", errors="replace", env=env, cwd=str(root / GUARD_DIR),
                            timeout=60)
    lines = {line.split(" ", 1)[1]: line.split(" ", 1)[0]
             for line in result.stdout.splitlines() if " " in line}
    fails = []
    for event in ("socket.getaddrinfo", "socket.connect", "socket.sendto"):
        state = lines.get(event, "NO-RESULT")
        if state == "BLOCKED":
            print(f"PASS R03 guard blocks {event}")
        else:
            fails.append(f"FAIL R03 guard does not block {event} ({state}) in {GUARD}")
    return fails


def sets_guard_pythonpath(tree: ast.AST) -> bool:
    """An active `<x>["PYTHONPATH"] = ...` whose value names scripts/offline_guard (any quote/path form)."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        if not any(isinstance(t, ast.Subscript) and isinstance(t.slice, ast.Constant)
                   and t.slice.value == "PYTHONPATH" for t in node.targets):
            continue
        parts = [s.replace("\\", "/") for s in string_constants(node.value)]
        if any("scripts/offline_guard" in s for s in parts) or (
                any(s.strip("/") == "scripts" for s in parts) and any(s.strip("/") == "offline_guard" for s in parts)):
            return True
    return False


def subprocess_run_calls(tree: ast.AST) -> list[ast.Call]:
    return [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and n.func.attr == "run" and isinstance(n.func.value, ast.Name) and n.func.value.id == "subprocess"]


def strip_ps_comments(text: str) -> str:
    """Drop PowerShell <# ... #> blocks and # line comments (quote-aware)."""
    text = re.sub(r"<#.*?#>", "", text, flags=re.DOTALL)
    out = []
    for line in text.splitlines():
        quote = None
        for i, ch in enumerate(line):
            if quote:
                quote = None if ch == quote else quote
            elif ch in "'\"":
                quote = ch
            elif ch == "#":
                line = line[:i]
                break
        out.append(line)
    return "\n".join(out)


def check_wiring(root: Path) -> list[str]:
    fails = []
    pipeline = ast.parse(read(root, PIPELINE), filename=PIPELINE)
    if not sets_guard_pythonpath(pipeline):
        fails.append(f"FAIL R03 {PIPELINE} does not put {GUARD_DIR} on the children's PYTHONPATH")
    calls = subprocess_run_calls(pipeline)
    if not calls:
        fails.append(f"FAIL R03 {PIPELINE} starts no child with subprocess.run")
    for call in calls:
        env = next((kw.value for kw in call.keywords if kw.arg == "env"), None)
        if env is None or (isinstance(env, ast.Constant) and env.value is None):
            fails.append(f"FAIL R03 {PIPELINE}:L{call.lineno} subprocess.run does not pass env= to the child")
    if "offline_pipeline.py" not in strip_ps_comments(read(root, RUNNER)):
        fails.append(f"FAIL R03 {RUNNER} does not run offline_pipeline.py")
    if not fails:
        print(f"PASS R03 wiring {RUNNER} -> {PIPELINE} -> {GUARD_DIR}")
    return fails


def check_tiers(root: Path) -> list[str]:
    fails = []
    trees = {rel: ast.parse(read(root, rel), filename=rel) for rel in (PIPELINE, RENDER, ASR)}
    for rel, tree in trees.items():
        bad = [(line, key) for line, key in written_keys(tree) if BUSINESS_KEY.search(key)]
        fails += [f"FAIL R03 technical receipt claims a business/human tier at {rel}:L{line}: key {key!r}"
                  for line, key in bad]
    labels = (
        (PIPELINE, "frozen snapshots", "offline summary mode label"),
        (ASR, "not human listening", "ASR verification label"),
    )
    for rel, needle, what in labels:
        if not any(needle in s for s in string_constants(trees[rel])):
            fails.append(f"FAIL R03 {what} {needle!r} is gone from {rel}")
    if not fails:
        print(f"PASS R03 tiers: {PIPELINE}, {RENDER}, {ASR} write technical receipts only")
    return fails


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    root = parser.parse_args().root.resolve()
    missing = [rel for rel in (GUARD, PIPELINE, RUNNER, RENDER, ASR) if not (root / rel).is_file()]
    if missing:
        for rel in missing:
            print(f"ERROR {rel} is missing")
        return 2
    try:
        fails = check_guard(root) + check_wiring(root) + check_tiers(root)
    except (OSError, UnicodeDecodeError, SyntaxError, subprocess.TimeoutExpired) as exc:
        print(f"ERROR {type(exc).__name__}: {exc}")
        return 2
    for line in fails:
        print(line)
    print(f"R03: {len(fails)} violation(s)")
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
