"""Run the local workbench suites with dependency and isolation checks."""

import argparse
from collections import Counter
import errno
import importlib.util
import json
import os
from pathlib import Path
import random
import re
import shutil
import signal
import socket
import subprocess
import sys
import unittest


SUITES = Path(__file__).resolve().parent
PROJECT = SUITES.parents[1]
REGISTRY = PROJECT / "tools/dt-client-poster-mvp/workbench-defaults.json"
RUNTIME = Path.home() / ".cache/codex-runtimes/codex-primary-runtime/dependencies"
WINDOWS = os.name == "nt"
SYSTEM32 = Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32"
PYTHON = [sys.executable, "-I", "-B", "-X", "utf8"]
PROTECTED_PORT = 8788


def show_dependency(name, present, detail=""):
    print(f"PREFLIGHT {name} {'PRESENT' if present else 'MISSING'} {detail}".rstrip(), flush=True)


def reserved_ports():
    if not REGISTRY.is_file():
        return {PROTECTED_PORT}
    ports = json.loads(REGISTRY.read_text(encoding="utf-8"))["reserved_ports"]
    if not isinstance(ports, list) or any(type(port) is not int or not 1 <= port <= 65535 for port in ports):
        raise ValueError("Invalid reserved_ports in workbench-defaults.json")
    return {PROTECTED_PORT, *ports}


def bind_qa_port(bind):
    # The OS may select a reserved workbench port when binding port zero.
    reserved = reserved_ports()
    for port in random.sample(range(49152, 65536), 32):
        if port in reserved:
            continue
        try:
            return bind(port)
        except OSError as error:
            if error.errno not in (errno.EADDRINUSE, errno.EACCES, 10048, 10013):
                raise
    raise OSError("Could not bind a free, unreserved QA port in 32 attempts.")


def run_wire_suite():
    path = SUITES / "verify_provider_inference_wire.py"
    spec = importlib.util.spec_from_file_location(path.stem, path)
    suite = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(suite)
    original_server = suite.ThreadingHTTPServer

    def fixture_server(address, handler):
        if address != ("127.0.0.1", 0):
            raise ValueError("Expected an automatic loopback port for the synthetic wire fixture.")
        return bind_qa_port(lambda port: original_server(("127.0.0.1", port), handler))

    suite.ThreadingHTTPServer = fixture_server
    tests = unittest.defaultTestLoader.loadTestsFromModule(suite)
    return int(not unittest.TextTestRunner().run(tests).wasSuccessful())


def automatic_port_skip_reason():
    try:
        if WINDOWS:
            query = subprocess.run(
                [SYSTEM32 / "netsh.exe", "interface", "ipv4", "show", "dynamicport", "tcp"],
                capture_output=True, text=True, errors="replace", timeout=10, check=True,
            )
            start, count = map(int, re.findall(r":\s*(\d+)\s*$", query.stdout, re.MULTILINE))
            end = start + count - 1
        elif sys.platform.startswith("linux"):
            start, end = map(int, Path("/proc/sys/net/ipv4/ip_local_port_range").read_text().split())
        else:
            return "cannot verify the system's automatic TCP port range"
        if not 1 <= start <= end <= 65535:
            raise ValueError("invalid TCP port range")
    except (OSError, ValueError, subprocess.SubprocessError):
        return "cannot verify the system's automatic TCP port range"

    overlap = sorted(port for port in reserved_ports() if start <= port <= end)
    if overlap:
        return f"automatic TCP ports {start}-{end} include reserved ports {overlap}"
    return ""


def stop_suite(process):
    if process.poll() is not None:
        return
    if WINDOWS:
        try:
            subprocess.run(
                [SYSTEM32 / "taskkill.exe", "/PID", str(process.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired):
            pass
        if process.poll() is None:
            process.kill()
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        print(f"Could not confirm exit for suite process {process.pid}", flush=True)


def run_suite(name, command, timeout, env):
    print(f"RUN {name} (timeout {timeout}s)", flush=True)
    try:
        process = subprocess.Popen(
            command, cwd=PROJECT, env=env, stdin=subprocess.DEVNULL,
            start_new_session=not WINDOWS,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if WINDOWS else 0,
        )
        try:
            code = process.wait(timeout=timeout)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            stop_suite(process)
            raise
    except subprocess.TimeoutExpired:
        print(f"FAIL {name} timed out", flush=True)
        return "fail"
    except OSError as error:
        print(f"FAIL {name} could not run ({error})", flush=True)
        return "fail"
    print(f"{'PASS' if code == 0 else 'FAIL'} {name} (exit {code})", flush=True)
    return "pass" if code == 0 else "fail"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", action="store_true", help="include the optional local browser regression")
    args = parser.parse_args()

    venv = PROJECT / (".venv/Scripts/python.exe" if WINDOWS else ".venv/bin/python")
    node = shutil.which("node")
    cached_node = RUNTIME / ("node/bin/node.exe" if WINDOWS else "node/bin/node")
    if node is None and cached_node.is_file():
        node = str(cached_node)
    module_root = Path(os.environ.get("DT_QA_NODE_MODULES") or RUNTIME / "node/node_modules")
    if not module_root.is_absolute():
        module_root = PROJECT / module_root
    chrome = Path(os.environ.get("DT_QA_CHROME") or "C:/Program Files/Google/Chrome/Application/chrome.exe")
    modules = {name: (module_root / name).is_dir() for name in ("playwright", "pngjs")}
    pillow = importlib.util.find_spec("PIL") is not None

    show_dependency(".venv", venv.is_file(), str(venv))
    show_dependency("python", True, f"{sys.executable} ({sys.version.split()[0]})")
    show_dependency("node", node is not None, node or "")
    show_dependency("faster_whisper", importlib.util.find_spec("faster_whisper") is not None)
    for name, present in modules.items():
        show_dependency(name, present, str(module_root / name))
    show_dependency("Pillow", pillow)
    show_dependency("Chrome", chrome.is_file(), str(chrome))

    env = {**os.environ, "DT_POSTER_PYTHON": sys.executable, "DT_QA_NODE_MODULES": str(module_root)}
    counts = Counter()

    def run(name, command, timeout, skip=""):
        if skip:
            print(f"SKIPPED {name} ({skip})", flush=True)
            counts["skipped"] += 1
        else:
            counts[run_suite(name, command, timeout, env)] += 1

    run("verify_demo_customer_model.py", [*PYTHON, SUITES / "verify_demo_customer_model.py"], 30)
    run("verify_provider_inference_wire.py", [*PYTHON, "-c",
        'import runpy, sys; sys.exit(runpy.run_path(sys.argv[1])["run_wire_suite"]())',
        Path(__file__).resolve()], 30)
    run("verify_resume_cn_draft.py", [*PYTHON, SUITES / "verify_resume_cn_draft.py"], 30)

    missing = []
    if node is None:
        missing.append("Node")
    missing.extend(str(path.relative_to(PROJECT)) for path in (REGISTRY, SUITES / "qa-isolation.cjs")
                   if not path.is_file())
    isolation_skip = "missing " + ", ".join(missing) if missing else ""
    if not isolation_skip:
        guard = [node, "-e", "require('./tests/workbench/qa-isolation.cjs').refuseUnsafe([])"]
        guard_result = run_suite("F4 registry and temp preflight", guard, 10, env)
        counts[guard_result] += 1
        if guard_result == "fail":
            isolation_skip = "F4 registry or temp preflight failed"

    self_test = SUITES / "verify-qa-isolation.cjs"
    self_test_skip = isolation_skip
    if not self_test_skip:
        self_test_skip = automatic_port_skip_reason() if self_test.is_file() else "missing F4 isolation self-test"
    run(self_test.name, [node, self_test], 300, self_test_skip)

    preview_skip = isolation_skip or ("" if pillow else "missing Pillow in the selected Python")
    browser_missing = [name for name, present in modules.items() if not present]
    if not chrome.is_file():
        browser_missing.append("Chrome")
    browser_skip = preview_skip or ("missing " + ", ".join(browser_missing) if browser_missing else "")
    if not args.browser:
        browser_skip = ". ".join(filter(None, ["optional browser regression not requested", browser_skip]))

    preview = SUITES / "verify-workbench.cjs"
    for name, flags, timeout, skip in (
        ("preview isolation", ["--isolation-only"], 60, preview_skip),
        ("browser regression", [], 240, browser_skip),
    ):
        if skip:
            run(name, [], timeout, skip)
            continue
        try:
            with bind_qa_port(lambda port: socket.create_server(("127.0.0.1", port))) as probe:
                port = probe.getsockname()[1]
            print(f"PREFLIGHT {name} isolated loopback port {port}", flush=True)
        except (OSError, ValueError) as error:
            print(f"FAIL {name} could not allocate a QA port ({error})", flush=True)
            counts["fail"] += 1
            continue
        run(name, [node, preview, "--port", str(port), *flags], timeout)

    print(f"SUMMARY pass={counts['pass']} fail={counts['fail']} skipped={counts['skipped']}", flush=True)
    return int(counts["fail"] > 0)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
