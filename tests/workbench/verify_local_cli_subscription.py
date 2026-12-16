"""B2 stub checks for local_cli_subscription (Track A, framework rev 2.1, B1/B2).

Run from the worktree root with the project Python:
    python.exe -B tests/workbench/verify_local_cli_subscription.py

Standard library only. Synthetic npm packages under private temporary trusted
roots plus the real trusted Node at C:\\Program Files\\nodejs\\node.exe.
Private temporary homes/cwd and fake auth canaries only: no network, no real
CLIs, no real auth/config, no login/logout, no server processes or ports.
Use the existing model ID and language candidate validators without starting the server.
"""
import ctypes
from ctypes import wintypes
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from threading import Thread
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT / "tools" / "dt-client-poster-mvp"))

NODE = r"C:\Program Files\nodejs\node.exe"

import local_cli_subscription as mod  # noqa: E402
from provider_task_routes import LANGUAGE_TOOL, language_candidate, model_input  # noqa: E402

FIXTURES = ROOT / "tests" / "workbench" / "fixtures" / "local_cli"
MODEL = "test-model-1"
COPY = {"title": "\u6807\u9898", "subtitle": "\u526f\u6807\u9898"}
COPY_JSON = json.dumps(COPY, ensure_ascii=False)
STUB_ROOTS = set()
CLOSED = {
    "not_installed", "version_unsupported", "not_logged_in", "wrong_auth_method",
    "account_busy", "selection_changed", "cli_language_only", "model_unavailable",
    "subscription_limit", "rate_limited", "timeout", "cancelled", "interrupted",
    "bad_response", "failed",
}


def materialize(dest):
    data = json.loads((FIXTURES / "synthetic_packages.json").read_text("utf-8"))
    for rel, content in data.items():
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.suffix == ".js" and rel != "scripts/guard.js":
            content = "require(" + json.dumps(str(dest / "scripts/guard.js")) + ");\n" + content
        target.write_text(content, encoding="utf-8", newline="\n")
    return dest


def guard_parent(event, args):
    if event == "_winapi.CreateProcess":
        executable, _, cwd = args
        if (not executable or Path(executable) != Path(NODE) or not cwd
                or not any(Path(cwd).is_relative_to(root) for root in STUB_ROOTS)):
            raise PermissionError("unexpected executable or cwd in the CLI stub suite")
    if event in {"socket.connect", "socket.getaddrinfo", "socket.gethostbyname",
                 "socket.gethostbyaddr", "socket.getnameinfo", "urllib.Request"}:
        raise PermissionError("network is disabled in the CLI stub suite")
    if event in {"open", "os.listdir", "os.scandir"} and isinstance(args[0], (str, bytes)):
        path = Path(os.path.abspath(os.fsdecode(args[0])))
        names = {part.casefold() for part in path.parts}
        protected = {".codex", ".claude", ".gemini", ".env", "customer-profiles"}
        if names & protected and not any(path.is_relative_to(root) for root in STUB_ROOTS):
            raise PermissionError("credential and customer paths are disabled in the CLI stub suite")


def process_alive(pid):
    kernel = ctypes.WinDLL("kernel32")
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.OpenProcess(0x1000, False, int(pid))
    if not handle:
        return False
    try:
        code = wintypes.DWORD()
        return bool(kernel.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259
    finally:
        kernel.CloseHandle(handle)


def wait_file(path, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.is_file():
            return True
        time.sleep(0.05)
    return path.is_file()


def wait_dead(pid, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not process_alive(pid):
            return True
        time.sleep(0.05)
    return not process_alive(pid)


def snapshot_tree(root):
    return {
        str(p): (p.read_bytes(), p.stat().st_mtime_ns)
        for p in sorted(Path(root).rglob("*")) if p.is_file()
    }


def make_pkg(root, name, bin_entry, entry_rel="bin/codex.js", raw=None):
    folder = root / "node_modules" / "@openai" / "codex"
    folder.mkdir(parents=True, exist_ok=True)
    manifest = folder / "package.json"
    if raw is not None:
        manifest.write_bytes(raw)
    else:
        manifest.write_text(json.dumps({"name": name, "bin": bin_entry}), encoding="utf-8")
    entry = folder / entry_rel
    entry.parent.mkdir(parents=True, exist_ok=True)
    entry.write_text("process.exit(0);", encoding="utf-8")
    return root


class Env(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not Path(NODE).is_file():
            raise RuntimeError("trusted Node missing at " + NODE)
        cls._tmp = tempfile.TemporaryDirectory(prefix="b2-cli-")
        cls.base = Path(cls._tmp.name)
        STUB_ROOTS.add(cls.base)
        cls.pkgs = materialize(cls.base / "pkg")
        cls.scripts = cls.pkgs / "scripts"
        cls.codex_root = cls.pkgs / "codex"
        cls.claude_root = cls.pkgs / "claude"
        cls.gemini_root = cls.pkgs / "gemini"
        cls.codex_entry = cls.codex_root / "node_modules" / "@openai" / "codex" / "bin" / "codex.js"

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()
        STUB_ROOTS.remove(cls.base)

    def fresh(self, label):
        folder = self.base / (label + "-" + os.urandom(4).hex())
        folder.mkdir()
        return folder

    def fake_home(self):
        home = self.fresh("home")
        (home / ".codex").mkdir()
        (home / ".codex" / "auth.json").write_bytes(b'{"fake":"canary-auth-codex"}')
        (home / ".claude").mkdir()
        (home / ".claude" / ".credentials.json").write_bytes(b'{"fake":"canary-auth-claude"}')
        (home / ".gemini").mkdir()
        (home / ".gemini" / "oauth_creds.json").write_bytes(b'{"fake":"canary-auth-gemini"}')
        return home

    def run_cli(self, script, markers, stdin=b"", timeout=15, cancel=None, before_write=None, home=None):
        cwd = self.fresh("cwd")
        home = home if home is not None else self.fake_home()
        argv = [NODE, str(self.scripts / script), str(markers)]
        return mod.run_bounded(argv, stdin, cwd=cwd, env=mod.isolated_environment(home),
                               timeout=timeout, cancel=cancel, before_write=before_write)


class TestClosedOutcomes(Env):
    def test_closed_set_is_exactly_c1(self):
        self.assertEqual(set(mod.RECOVERY), CLOSED)
        self.assertEqual(mod.KNOWN_OUTCOMES, frozenset(CLOSED))
        self.assertEqual(len(mod.RECOVERY), 15)

    def test_every_outcome_has_one_chinese_mapping(self):
        for code in CLOSED:
            text = mod.recovery_message(code)
            self.assertIsInstance(text, str)
            self.assertTrue(any("\u4e00" <= ch <= "\u9fff" for ch in text), code)
        self.assertEqual(len(set(mod.RECOVERY.values())), 15)

    def test_unknown_outcome_falls_back_to_failed(self):
        self.assertEqual(mod.recovery_message("bogus_code"), mod.RECOVERY["failed"])
        self.assertEqual(mod.CLIError("bogus_code").code, "failed")
        self.assertEqual(mod.CLIError("timeout").code, "timeout")

    def test_constants_match_rev21(self):
        self.assertEqual(mod.VERSION_TIMEOUT, 10)
        self.assertEqual(mod.STATUS_TIMEOUT, 5)
        self.assertEqual(mod.TASK_TIMEOUT, 120)
        self.assertEqual(mod.OUTPUT_LIMIT, 1024 * 1024)
        self.assertEqual(mod.STDERR_LIMIT, 64 * 1024)
        self.assertEqual(mod.PROBE_TTL, 60)
        self.assertEqual(mod.METHODS, ("codex", "claude", "gemini"))

    def test_no_adapter_version_is_proven(self):
        self.assertFalse(mod._PROVEN_VERSIONS)
        self.assertFalse(mod._STATUS_PROBES)
        self.assertFalse(mod.version_supported("codex", "9.9.9"))


class TestParseVersion(Env):
    def test_codex_strict(self):
        self.assertEqual(mod.parse_version("codex", b"codex-cli 1.2.3"), "1.2.3")
        self.assertEqual(mod.parse_version("codex", b"codex-cli 1.2.3-beta.1+build.5"), "1.2.3-beta.1+build.5")
        self.assertEqual(mod.parse_version("codex", b"codex-cli 1.2.3\r\n"), "1.2.3")
        for bad in (b"1.2.3", b"codex-cli 1.2", b"codex-cli 1.2.3 junk", b"codex-cli v1.2.3", "codex-cli 1.2.3", None):
            self.assertIsNone(mod.parse_version("codex", bad), bad)

    def test_claude_strict(self):
        self.assertEqual(mod.parse_version("claude", b"2.0.1 (Claude Code)"), "2.0.1")
        self.assertEqual(mod.parse_version("claude", b"2.0.1"), "2.0.1")
        for bad in (b"v2.0.1", b"2.0.1 (Other)", b"claude 2.0.1"):
            self.assertIsNone(mod.parse_version("claude", bad), bad)

    def test_gemini_strict(self):
        self.assertEqual(mod.parse_version("gemini", b"0.5.0"), "0.5.0")
        for bad in (b"gemini 0.5.0", b"0.5", b"0.5.0 extra"):
            self.assertIsNone(mod.parse_version("gemini", bad), bad)


class TestParseStatus(Env):
    def test_codex_states(self):
        self.assertEqual(mod.parse_status("codex", {"account": {"type": "chatgpt"}}), "session_confirmed")
        self.assertEqual(mod.parse_status("codex", {"account": None}), "not_logged_in")
        self.assertEqual(mod.parse_status("codex", {"requiresOpenaiAuth": False}), "wrong_auth_method")
        self.assertEqual(mod.parse_status("codex", {"account": {"type": "apiKey"}}), "wrong_auth_method")
        self.assertEqual(mod.parse_status("codex", {"account": {"type": "chatgptAuthTokens"}}), "wrong_auth_method")
        self.assertEqual(mod.parse_status("codex", {}), "login_unknown")
        self.assertEqual(mod.parse_status("codex", None), "login_unknown")
        self.assertEqual(mod.parse_status("codex", {"account": {"type": "chatgpt"}, "requiresOpenaiAuth": False}), "wrong_auth_method")

    def test_claude_states(self):
        good = {"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty"}
        self.assertEqual(mod.parse_status("claude", good), "session_confirmed")
        self.assertEqual(mod.parse_status("claude", {"loggedIn": False, "authMethod": "none"}), "not_logged_in")
        self.assertEqual(mod.parse_status("claude", {"loggedIn": False}), "not_logged_in")
        for auth in ("api_key", "api_key_helper", "third_party"):
            self.assertEqual(mod.parse_status("claude", dict(good, authMethod=auth)), "wrong_auth_method")
        for route in ("bedrock", "vertex", "foundry", "thirdParty"):
            self.assertEqual(mod.parse_status("claude", dict(good, apiProvider=route)), "wrong_auth_method")
        self.assertEqual(mod.parse_status("claude", {"loggedIn": True}), "login_unknown")
        self.assertEqual(mod.parse_status("claude", dict(good, authMethod=None)), "login_unknown")

    def test_gemini_always_unknown_until_proven(self):
        for payload in ({}, {"loggedIn": True}, {"account": "x"}, None, []):
            self.assertEqual(mod.parse_status("gemini", payload), "login_unknown")

    def test_parse_status_is_pure(self):
        home = self.fake_home()
        before = snapshot_tree(home)
        payload = {"account": {"type": "chatgpt"}}
        for _ in range(3):
            mod.parse_status("codex", payload)
        self.assertEqual(payload, {"account": {"type": "chatgpt"}})
        self.assertEqual(snapshot_tree(home), before)


class TestResolution(Env):
    def test_codex_npm_with_trusted_node(self):
        got = mod.resolve_installation("codex", [self.codex_root], NODE)
        self.assertIsNotNone(got)
        self.assertEqual(Path(got[0]), Path(NODE).resolve())
        self.assertEqual(Path(got[1]), self.codex_entry.resolve())

    def test_claude_dict_bin_and_gemini_string_bin(self):
        got = mod.resolve_installation("claude", [self.claude_root], NODE)
        self.assertIsNotNone(got)
        self.assertEqual(Path(got[1]), (self.claude_root / "node_modules" / "@anthropic-ai" / "claude-code" / "cli.js").resolve())
        got = mod.resolve_installation("gemini", [self.gemini_root], NODE)
        self.assertIsNotNone(got)
        self.assertEqual(Path(got[1]), (self.gemini_root / "node_modules" / "@google" / "gemini-cli" / "bundle" / "gemini.js").resolve())

    def test_native_exe_preferred_without_node(self):
        root = self.fresh("native")
        (root / "codex.exe").write_bytes(b"MZ-dummy")
        got = mod.resolve_installation("codex", [root], None)
        self.assertEqual(got, (str((root / "codex.exe").resolve()),))

    def test_js_entry_requires_trusted_node(self):
        self.assertIsNone(mod.resolve_installation("codex", [self.codex_root], None))
        self.assertIsNone(mod.resolve_installation("codex", [self.codex_root], sys.executable))
        self.assertIsNone(mod.resolve_installation("codex", [self.codex_root], "node.exe"))

    def test_node_inside_cwd_rejected(self):
        cwd = self.fresh("cwd-node")
        fake = cwd / "node.exe"
        fake.write_bytes(b"MZ-dummy")
        previous = Path.cwd()
        try:
            os.chdir(cwd)
            self.assertIsNone(mod.resolve_installation("codex", [self.codex_root], str(fake)))
        finally:
            os.chdir(previous)

    def test_untrusted_roots_rejected(self):
        self.assertIsNone(mod.resolve_installation("codex", [ROOT / "tools"], NODE))
        self.assertIsNone(mod.resolve_installation("codex", ["tools"], NODE))
        self.assertIsNone(mod.resolve_installation("codex", ["\\\\server\\share\\root"], NODE))
        self.assertIsNone(mod.resolve_installation("unknown", [self.codex_root], NODE))

    def test_shim_and_manifest_rejections(self):
        cases = self.base / "badpkgs"
        cases.mkdir(exist_ok=True)
        r = make_pkg(cases / "shim", "@openai/codex", "bin/codex.cmd", "bin/codex.cmd")
        self.assertIsNone(mod.resolve_installation("codex", [r], NODE))
        r = make_pkg(cases / "ps1", "@openai/codex", "bin/codex.ps1", "bin/codex.ps1")
        self.assertIsNone(mod.resolve_installation("codex", [r], NODE))
        r = make_pkg(cases / "name", "@evil/codex", "bin/codex.js")
        self.assertIsNone(mod.resolve_installation("codex", [r], NODE))
        r = make_pkg(cases / "escape", "@openai/codex", "../evil.js")
        self.assertIsNone(mod.resolve_installation("codex", [r], NODE))
        r = make_pkg(cases / "big", "@openai/codex", "bin/codex.js",
                     raw=json.dumps({"name": "@openai/codex", "bin": "bin/codex.js", "pad": "x" * 70000}).encode())
        self.assertIsNone(mod.resolve_installation("codex", [r], NODE))
        r = make_pkg(cases / "dup", "@openai/codex", "bin/codex.js",
                     raw=b'{"name":"@openai/codex","name":"@openai/codex","bin":"bin/codex.js"}')
        self.assertIsNone(mod.resolve_installation("codex", [r], NODE))
        r = make_pkg(cases / "dot", "@openai/codex", "./bin/codex.js")
        self.assertIsNotNone(mod.resolve_installation("codex", [r], NODE))

    def test_symlinked_entry_rejected(self):
        root = self.fresh("symlink")
        folder = root / "node_modules" / "@openai" / "codex"
        (folder / "bin").mkdir(parents=True)
        (folder / "package.json").write_text(json.dumps({"name": "@openai/codex", "bin": "bin/codex.js"}), encoding="utf-8")
        outside = self.fresh("outside") / "real.js"
        outside.write_text("process.exit(0);", encoding="utf-8")
        try:
            os.symlink(outside, folder / "bin" / "codex.js")
        except OSError:
            self.skipTest("symlink privilege unavailable")
        self.assertIsNone(mod.resolve_installation("codex", [root], NODE))


class TestIsolationAndProbe(Env):
    def test_isolated_environment_maps_all_home_variables(self):
        home = self.fake_home()
        env = mod.isolated_environment(home)
        self.assertEqual(set(env), set(mod.HOME_VARIABLES))
        self.assertTrue(all(value == str(home) for value in env.values()))
        with self.assertRaises(mod.CLIError) as caught:
            mod.isolated_environment("relative/home")
        self.assertEqual(caught.exception.code, "failed")

    def test_probe_not_installed(self):
        result = mod.probe_installation("codex", None, self.fresh("priv"))
        self.assertEqual((result.installed, result.version, result.state), (False, None, "not_installed"))

    def test_probe_synthetic_version_unsupported(self):
        argv = mod.resolve_installation("codex", [self.codex_root], NODE)
        result = mod.probe_installation("codex", argv, self.fresh("priv"))
        self.assertEqual((result.installed, result.version, result.state), (True, "9.9.9", "version_unsupported"))

    def test_probe_bad_version_is_error(self):
        argv = [NODE, str(self.scripts / "badversion.js")]
        result = mod.probe_installation("codex", argv, self.fresh("priv"))
        self.assertEqual((result.installed, result.version, result.state), (True, None, "error"))

    def test_probe_ten_second_version_boundary(self):
        argv = [NODE, str(self.scripts / "slow_version.js")]
        started = time.monotonic()
        result = mod.probe_installation("codex", argv, self.fresh("priv"))
        elapsed = time.monotonic() - started
        self.assertEqual((result.installed, result.version, result.state), (True, None, "error"))
        self.assertGreaterEqual(elapsed, 9.5)
        self.assertLess(elapsed, 14.0)

    def test_fake_auth_stores_byte_identical_after_probe_and_run(self):
        home = self.fake_home()
        before = snapshot_tree(home)
        argv = mod.resolve_installation("codex", [self.codex_root], NODE)
        mod.probe_installation("codex", argv, home)
        markers = self.fresh("markers")
        self.run_cli("echo.js", markers, stdin=b"synthetic", home=home)
        self.assertEqual(snapshot_tree(home), before)

    def test_child_env_allowlisted_and_canaries_absent(self):
        home = self.fake_home()
        markers = self.fresh("markers")
        canaries = {"OPENAI_API_KEY": "canary-openai", "ANTHROPIC_API_KEY": "canary-anthropic",
                    "GEMINI_API_KEY": "canary-gemini", "HTTPS_PROXY": "http://canary-proxy",
                    "NODE_OPTIONS": "canary-loader", "ANTHROPIC_BASE_URL": "canary-route",
                    "GOOGLE_APPLICATION_CREDENTIALS": "canary-cloud"}
        argv = [NODE, str(self.scripts / "envdump.js"), str(markers)]
        result = mod.run_bounded(argv, b"", cwd=self.fresh("cwd"),
                                 env=mod.isolated_environment(home) | canaries)
        child_env = json.loads(result.stdout.decode("utf-8"))
        self.assertEqual(set(child_env), set(mod.HOME_VARIABLES) | {"SystemRoot", "PATH"})
        for key in mod.HOME_VARIABLES:
            self.assertEqual(child_env[key], str(home))
        for value in canaries.values():
            self.assertNotIn(value, result.stdout.decode("utf-8"))


class TestProbeCache(Env):
    def setUp(self):
        self.clock = [1000.0]
        self.cache = mod.ProbeCache(clock=lambda: self.clock[0])
        self.priv = self.fresh("priv")
        self.real_probe = mod.probe_installation

    def detect(self, **kwargs):
        return self.cache.detect("user-1", "codex", [self.codex_root], self.priv, NODE, **kwargs)

    def approved_stub(self):
        controls = mod._TaskControls(("--model", "{model}"), mod._REQUIRED_TASK_CONTROLS)
        return {("codex", "9.9.9"): controls}

    def test_detect_installation_states_skip_status(self):
        status = mock.Mock()
        missing = self.fresh("missing")
        silent = make_pkg(self.fresh("silent"), "@openai/codex", "bin/codex.js")
        cases = (
            (missing, mod.ProbeResult(False, None, "not_installed")),
            (self.codex_root, mod.ProbeResult(True, "9.9.9", "version_unsupported")),
            (silent, mod.ProbeResult(True, None, "error")),
        )
        with mock.patch.object(mod, "_STATUS_PROBES", {("codex", "9.9.9"): status}):
            for root, expected in cases:
                with self.subTest(state=expected.state):
                    self.assertEqual(self.cache.detect("user-1", "codex", [root], self.priv, NODE), expected)
        status.assert_not_called()
        self.assertFalse(mod._PROVEN_VERSIONS)

    def test_detect_classifies_readonly_status_evidence(self):
        self.priv = self.fake_home()
        before = snapshot_tree(self.priv)
        resolved = mod.resolve_installation("codex", [self.codex_root], NODE)
        fake_status = mock.Mock()

        def read_status(argv, *, cwd, env, timeout):
            self.assertEqual(argv, resolved)
            self.assertEqual(timeout, 5)
            probe_home = Path(env["HOME"])
            self.assertTrue(cwd.is_relative_to(self.priv))
            self.assertEqual(cwd.parent, probe_home.parent)
            self.assertEqual(env, mod.isolated_environment(probe_home))
            self.assertEqual(list(cwd.iterdir()), [])
            self.assertEqual(list(probe_home.iterdir()), [])
            return fake_status()

        cases = (
            ("not_logged_in", {"account": None}),
            ("wrong_auth_method", {"account": {"type": "apiKey"}}),
            ("login_unknown", {"state": "offline"}),
            ("session_confirmed", {"account": {"type": "chatgpt", "email": "canary"}}),
            ("busy", mod._StatusUnavailable.BUSY),
            ("offline", mod._StatusUnavailable.OFFLINE),
        )
        with mock.patch.multiple(mod, _PROVEN_VERSIONS=self.approved_stub(),
                                 _STATUS_PROBES={("codex", "9.9.9"): read_status}):
            for state, evidence in cases:
                with self.subTest(state=state):
                    fake_status.return_value = evidence
                    result = self.detect(refresh=True)
                    self.assertEqual(result, mod.ProbeResult(True, "9.9.9", state))
                    self.assertEqual(self.detect(), result)
        self.assertEqual(fake_status.call_count, len(cases))
        self.assertEqual(snapshot_tree(self.priv), before)

    def test_detect_without_approved_status_keeps_login_unknown(self):
        status = mock.Mock()
        with mock.patch.multiple(mod, _PROVEN_VERSIONS=self.approved_stub(),
                                 _STATUS_PROBES={("codex", "9.9.8"): status}):
            self.assertEqual(self.detect(), mod.ProbeResult(True, "9.9.9", "login_unknown"))
        status.assert_not_called()

    def test_detect_status_timeout_stays_error(self):
        status = mock.Mock(side_effect=mod.CLIError("timeout"))
        with mock.patch.multiple(mod, _PROVEN_VERSIONS=self.approved_stub(),
                                 _STATUS_PROBES={("codex", "9.9.9"): status}):
            self.assertEqual(self.detect(), mod.ProbeResult(True, "9.9.9", "error"))
        status.assert_called_once()

    def test_detect_skips_status_if_installation_changes_after_version(self):
        read_version = mod._read_version
        manifest = self.codex_entry.parents[1] / "package.json"
        status = mock.Mock()

        def read_then_change(*args, **kwargs):
            version = read_version(*args, **kwargs)
            manifest.write_bytes(manifest.read_bytes() + b" ")
            return version

        with mock.patch.multiple(mod, _PROVEN_VERSIONS=self.approved_stub(),
                                 _STATUS_PROBES={("codex", "9.9.9"): status},
                                 _read_version=read_then_change):
            self.assertEqual(self.detect(), mod.ProbeResult(True, "9.9.9", "error"))
        status.assert_not_called()

    def test_ttl_invalidate_refresh_identity_and_session_generation(self):
        with mock.patch.object(mod, "probe_installation", wraps=self.real_probe) as probe:
            first = self.detect()
            self.assertEqual(first.version, "9.9.9")
            self.assertEqual(probe.call_count, 1)
            self.assertEqual(self.detect(), first)
            self.assertEqual(probe.call_count, 1)
            self.clock[0] += mod.PROBE_TTL + 1
            self.detect()
            self.assertEqual(probe.call_count, 2)
            self.cache.invalidate("user-1", "codex")
            self.detect()
            self.assertEqual(probe.call_count, 3)
            self.detect(refresh=True)
            self.assertEqual(probe.call_count, 4)
            self.detect(session_generation=1)
            self.assertEqual(probe.call_count, 5)
            os.utime(self.codex_entry, None)
            self.detect(session_generation=1)
            self.assertEqual(probe.call_count, 6)
            manifest = self.codex_entry.parents[1] / "package.json"
            manifest.write_text(manifest.read_text(encoding="utf-8") + " ", encoding="utf-8")
            self.detect(session_generation=1)
            self.assertEqual(probe.call_count, 7)

    def test_concurrent_detect_coalesces_to_one_probe(self):
        results = []

        def slow_probe(*args, **kwargs):
            time.sleep(0.4)
            return mod.ProbeResult(True, "9.9.9", "version_unsupported")

        with mock.patch.object(mod, "probe_installation", side_effect=slow_probe) as probe:
            threads = [Thread(target=lambda: results.append(self.detect())) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(10)
        self.assertEqual(probe.call_count, 1)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0], results[1])


class TestRunBounded(Env):
    def test_argument_validation(self):
        cwd = self.fresh("cwd")
        home = self.fake_home()
        env = mod.isolated_environment(home)
        good = [NODE, str(self.scripts / "echo.js"), str(self.fresh("m"))]
        cases = [
            ([str(self.codex_entry)], b"", cwd, 15),
            (good, "not-bytes", cwd, 15),
            (good, b"", cwd, 0),
            (good, b"", cwd, mod.TASK_TIMEOUT + 1),
            (good, b"", Path("relative"), 15),
            ([], b"", cwd, 15),
        ]
        for argv, stdin, where, timeout in cases:
            with self.assertRaises(mod.CLIError) as caught:
                mod.run_bounded(argv, stdin, cwd=where, env=env, timeout=timeout)
            self.assertEqual(caught.exception.code, "failed")
        dirty = self.fresh("dirty")
        (dirty / "file").write_bytes(b"x")
        with self.assertRaises(mod.CLIError) as caught:
            mod.run_bounded(good, b"", cwd=dirty, env=env, timeout=15)
        self.assertEqual(caught.exception.code, "failed")

    def test_stdin_delivered_and_stdout_returned(self):
        markers = self.fresh("markers")
        payload = b'{"synthetic":"language-input"}'
        result = self.run_cli("echo.js", markers, stdin=payload)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, payload)
        self.assertEqual((markers / "count").read_text(), str(len(payload)))

    def test_stdout_overflow_is_bad_response(self):
        with self.assertRaises(mod.CLIError) as caught:
            self.run_cli("flood_stdout.js", self.fresh("markers"))
        self.assertEqual(caught.exception.code, "bad_response")

    def test_stderr_overflow_is_bad_response(self):
        with self.assertRaises(mod.CLIError) as caught:
            self.run_cli("flood_stderr.js", self.fresh("markers"))
        self.assertEqual(caught.exception.code, "bad_response")

    def test_combined_limit_and_exact_boundary(self):
        markers = self.fresh("markers")

        def output(extra):
            return mod.run_bounded([NODE, str(self.scripts / "boundary.js"), str(extra)],
                                   b"", cwd=self.fresh("cwd"), env=mod.isolated_environment(markers))

        result = output(0)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(len(result.stderr), mod.STDERR_LIMIT)
        self.assertEqual(len(result.stdout) + len(result.stderr), mod.OUTPUT_LIMIT)
        with self.assertRaises(mod.CLIError) as caught:
            output(1)
        self.assertEqual(caught.exception.code, "bad_response")

    def test_stub_blocks_network_module(self):
        markers = self.fresh("markers")
        result = self.run_cli("guard_check.js", markers)
        self.assertEqual((result.returncode, result.stdout), (0, b"network blocked"))

    def test_precancelled_launches_nothing(self):
        markers = self.fresh("markers")
        cancel = mod.Cancellation()
        cancel.cancel()
        with self.assertRaises(mod.CLIError) as caught:
            self.run_cli("echo.js", markers, stdin=b"prompt", cancel=cancel)
        self.assertEqual(caught.exception.code, "cancelled")
        self.assertFalse((markers / "started").exists())
        self.assertFalse((markers / "count").exists())

    def test_cancel_in_before_write_sends_zero_prompt_bytes(self):
        markers = self.fresh("markers")
        cancel = mod.Cancellation()
        fdopen = os.fdopen
        writers = []

        def observe_stdin(fd, mode, **options):
            stream = fdopen(fd, mode, **options)
            if mode != "wb":
                return stream
            writer = mock.MagicMock(wraps=stream)
            writer.__enter__.return_value = writer
            writer.__exit__.side_effect = stream.__exit__
            writers.append(writer)
            return writer

        with mock.patch.object(mod.os, "fdopen", side_effect=observe_stdin):
            with self.assertRaises(mod.CLIError) as caught:
                self.run_cli("echo.js", markers, stdin=b"prompt-data", cancel=cancel,
                             before_write=cancel.cancel)
        self.assertEqual(caught.exception.code, "cancelled")
        self.assertEqual(len(writers), 1)
        writers[0].write.assert_not_called()

    def test_failed_job_assignment_terminates_without_input(self):
        markers = self.fresh("markers")
        with mock.patch.object(mod, "_assign_job", return_value=False) as assign:
            with self.assertRaises(mod.CLIError) as caught:
                self.run_cli("echo.js", markers, stdin=b"prompt-data")
        self.assertEqual(assign.call_count, 1)
        self.assertEqual(caught.exception.code, "failed")
        self.assertFalse((markers / "started").exists())
        self.assertFalse((markers / "count").exists())

    def test_cancel_reaps_child_and_grandchild(self):
        markers = self.fresh("markers")
        cancel = mod.Cancellation()
        pids = []

        def cancel_live_tree():
            try:
                if wait_file(markers / "grandchild.pid"):
                    for name in ("child.pid", "grandchild.pid"):
                        pid = int((markers / name).read_text())
                        if process_alive(pid):
                            pids.append(pid)
            finally:
                cancel.cancel()

        worker = Thread(target=cancel_live_tree)
        worker.start()
        try:
            with self.assertRaises(mod.CLIError) as caught:
                self.run_cli("tree.js", markers, timeout=15, cancel=cancel)
        finally:
            worker.join()
        self.assertEqual(caught.exception.code, "cancelled")
        self.assertEqual(len(pids), 2)
        for pid in pids:
            self.assertFalse(process_alive(pid), "process %d survived cancel" % pid)

    def test_timeout_reaps_child_and_grandchild(self):
        markers = self.fresh("markers")
        with self.assertRaises(mod.CLIError) as caught:
            self.run_cli("tree.js", markers, timeout=2)
        self.assertEqual(caught.exception.code, "timeout")
        self.assertTrue(wait_file(markers / "child.pid"))
        self.assertTrue(wait_file(markers / "grandchild.pid"))
        child = int((markers / "child.pid").read_text())
        grandchild = int((markers / "grandchild.pid").read_text())
        self.assertTrue(wait_dead(child), "child %d survived timeout" % child)
        self.assertTrue(wait_dead(grandchild), "grandchild %d survived timeout" % grandchild)


class TestClassifyExit(Env):
    def test_429_is_rate_limited_not_exhaustion(self):
        self.assertEqual(mod.classify_exit(1, {"error": {"status": 429}}), "rate_limited")
        self.assertEqual(mod.classify_exit(1, {"error": {"code": 429}}), "rate_limited")
        self.assertEqual(mod.classify_exit(1, {"status": 429}), "rate_limited")
        self.assertEqual(mod.classify_exit(1, {"error": {"type": "rate_limit_error"}}), "rate_limited")
        self.assertEqual(mod.classify_exit(1, {"error": {"type": "rate_limit_exceeded"}}), "rate_limited")

    def test_explicit_exhaustion_is_subscription_limit(self):
        self.assertEqual(mod.classify_exit(1, {"error": {"code": "usageLimitExceeded"}}), "subscription_limit")
        self.assertEqual(mod.classify_exit(1, {"error": {"codexErrorInfo": "usage_limit_exceeded"}}), "subscription_limit")

    def test_other_mappings_and_fallbacks(self):
        self.assertEqual(mod.classify_exit(1, {"error": {"type": "authentication_error"}}), "not_logged_in")
        self.assertEqual(mod.classify_exit(1, {"error": {"type": "model_not_found"}}), "model_unavailable")
        self.assertEqual(mod.classify_exit(1, {"error": {"code": "unmatched"}}), "failed")
        self.assertEqual(mod.classify_exit(1, {"is_error": True}), "failed")
        self.assertEqual(mod.classify_exit(2, None), "failed")
        self.assertIsNone(mod.classify_exit(0, {"ok": True}))


def claude_envelope(**over):
    base = {"type": "result", "subtype": "success", "is_error": False, "result": COPY_JSON,
            "modelUsage": {MODEL: {}}, "usage": {"input_tokens": 1, "output_tokens": 2, "total_tokens": 3}}
    base.update(over)
    return json.dumps(base).encode("utf-8")


def gemini_envelope(**over):
    base = {"response": COPY_JSON, "stats": {"models": {MODEL: {}}}}
    base.update(over)
    return json.dumps(base).encode("utf-8")


def codex_stream(items, turn):
    lines = [json.dumps({"method": "item/completed",
                         "params": {"threadId": "t1", "turnId": "u1", "item": item}}) for item in items]
    lines.append(json.dumps({"method": "turn/completed", "params": {"threadId": "t1", "turn": turn}}))
    return ("\n".join(lines)).encode("utf-8")


def codex_ok():
    return codex_stream([{"type": "agentMessage", "phase": "final_answer", "text": COPY_JSON}],
                        {"id": "u1", "status": "completed"})


class TestParseResult(Env):
    def assert_copy(self, parsed, effective=MODEL, usage=None):
        call = parsed.result["message"]["tool_calls"][0]["function"]
        self.assertEqual(call["name"], LANGUAGE_TOOL)
        self.assertEqual(json.loads(call["arguments"]), COPY)
        self.assertEqual(json.loads(language_candidate(parsed.result)), COPY)
        self.assertEqual(parsed.effective_model, effective)
        if usage is not None:
            self.assertEqual(parsed.usage, usage)

    def test_claude_envelope_success_and_usage_allowlist(self):
        raw = claude_envelope(usage={"input_tokens": 1, "output_tokens": 2, "total_tokens": 3,
                                     "bogus": 9, "negative": -1, "flag": True})
        parsed = mod.parse_result("claude", raw, MODEL)
        self.assert_copy(parsed, usage={"input_tokens": 1, "output_tokens": 2, "total_tokens": 3})

    def test_gemini_envelope_success(self):
        self.assert_copy(mod.parse_result("gemini", gemini_envelope(), MODEL))

    def test_codex_envelope_success(self):
        self.assert_copy(mod.parse_result("codex", codex_ok(), MODEL, thread_id="t1", turn_id="u1"), effective=None)

    def test_codex_interrupted_and_failed_turn(self):
        raw = codex_stream([{"type": "agentMessage", "text": COPY_JSON}], {"id": "u1", "status": "interrupted"})
        with self.assertRaises(mod.CLIError) as caught:
            mod.parse_result("codex", raw, MODEL, thread_id="t1", turn_id="u1")
        self.assertEqual(caught.exception.code, "interrupted")
        raw = codex_stream([], {"id": "u1", "status": "failed", "error": {"code": "usageLimitExceeded"}})
        with self.assertRaises(mod.CLIError) as caught:
            mod.parse_result("codex", raw, MODEL, thread_id="t1", turn_id="u1")
        self.assertEqual(caught.exception.code, "subscription_limit")

    def test_codex_strictness(self):
        bad_streams = [
            codex_stream([{"type": "agentMessage", "text": COPY_JSON},
                          {"type": "agentMessage", "text": COPY_JSON}], {"id": "u1", "status": "completed"}),
            codex_stream([{"type": "agentMessage", "text": COPY_JSON}], {"id": "u1", "status": "completed"})
            + b"\n" + json.dumps({"id": 7, "method": "rpc"}).encode(),
            codex_stream([{"type": "toolCall", "text": COPY_JSON}], {"id": "u1", "status": "completed"}),
            codex_stream([{"type": "agentMessage", "text": COPY_JSON}], {"id": "other", "status": "completed"}),
        ]
        for raw in bad_streams:
            with self.assertRaises(mod.CLIError) as caught:
                mod.parse_result("codex", raw, MODEL, thread_id="t1", turn_id="u1")
            self.assertEqual(caught.exception.code, "bad_response")
        with self.assertRaises(mod.CLIError):
            mod.parse_result("codex", codex_ok(), MODEL)

    def test_claude_and_gemini_error_envelopes(self):
        cases = [
            ("claude", json.dumps({"error": {"status": 429}}).encode(), 1, "rate_limited"),
            ("claude", json.dumps({"error": {"code": "usageLimitExceeded"}}).encode(), 1, "subscription_limit"),
            ("gemini", json.dumps({"error": {"type": "rate_limit_error"}}).encode(), 1, "rate_limited"),
            ("claude", claude_envelope(is_error=True), 0, "failed"),
            ("claude", b"not json", 1, "failed"),
            ("claude", b"not json", 0, "bad_response"),
            ("claude", claude_envelope(subtype="error"), 0, "bad_response"),
        ]
        for method, raw, returncode, code in cases:
            with self.assertRaises(mod.CLIError) as caught:
                mod.parse_result(method, raw, MODEL, returncode=returncode)
            self.assertEqual(caught.exception.code, code, (method, code))

    def test_copy_schema_strictness(self):
        bad_copies = [
            dict(COPY, extra="x"),
            {"title": "only"},
            {"title": 1, "subtitle": "s"},
        ]
        for copy in bad_copies:
            raw = claude_envelope(result=json.dumps(copy))
            with self.assertRaises(mod.CLIError) as caught:
                mod.parse_result("claude", raw, MODEL)
            self.assertEqual(caught.exception.code, "bad_response")
        with self.assertRaises(mod.CLIError):
            mod.parse_result("claude", claude_envelope(result="not json"), MODEL)
        with self.assertRaises(mod.CLIError):
            mod.parse_result("claude", claude_envelope(result='{"title":"a","title":"b","subtitle":"c"}'), MODEL)

    def test_model_evidence_strictness(self):
        with self.assertRaises(mod.CLIError) as caught:
            mod.parse_result("claude", claude_envelope(), MODEL, effective_model="other-model")
        self.assertEqual(caught.exception.code, "model_unavailable")
        with self.assertRaises(mod.CLIError) as caught:
            mod.parse_result("claude", claude_envelope(modelUsage={MODEL: {}, "other": {}}), MODEL)
        self.assertEqual(caught.exception.code, "model_unavailable")
        with self.assertRaises(mod.CLIError) as caught:
            mod.parse_result("gemini", gemini_envelope(stats={"models": {"other-model": {}}}), MODEL)
        self.assertEqual(caught.exception.code, "model_unavailable")
        parsed = mod.parse_result("claude", claude_envelope(modelUsage={}), MODEL)
        self.assertIsNone(parsed.effective_model)

    def test_oversized_and_malformed_output(self):
        with self.assertRaises(mod.CLIError) as caught:
            mod.parse_result("claude", b"x" * (mod.OUTPUT_LIMIT + 1), MODEL)
        self.assertEqual(caught.exception.code, "bad_response")
        with self.assertRaises(mod.CLIError):
            mod.parse_result("claude", b'{"type":"result","type":"result"}', MODEL)
        with self.assertRaises(mod.CLIError):
            mod.parse_result("claude", b'{"x": NaN}', MODEL)
        with self.assertRaises(mod.CLIError):
            mod.parse_result("unknown", b"{}", MODEL)

    def test_language_stdin_guard_and_serialization(self):
        with self.assertRaises(mod.CLIError) as caught:
            mod.language_stdin("image", {})
        self.assertEqual(caught.exception.code, "cli_language_only")
        task = {"title": "P", "facts": "F", "images": ["media-canary"]}
        payload = model_input(task, "language", "synthetic note")
        raw = mod.language_stdin("language", payload)
        self.assertIsInstance(raw, bytes)
        self.assertIn(b"synthetic note", raw)
        self.assertIn(b'"facts"', raw)
        self.assertNotIn(b"media-canary", raw)
        self.assertNotIn(b"Call the supplied function", raw)
        with self.assertRaises(mod.CLIError):
            mod.language_stdin("language", {"messages": [{"role": "user", "content": "x"}]})

    def test_manual_candidate_and_catalog(self):
        with self.assertRaises(mod.CLIError) as caught:
            mod.manual_candidate(MODEL, purpose="image")
        self.assertEqual(caught.exception.code, "cli_language_only")
        with self.assertRaises(mod.CLIError):
            mod.manual_candidate("bad id!")
        self.assertEqual(mod.manual_candidate(MODEL).source, "manual")
        self.assertEqual(mod.manual_candidate("a:scope/model").model_id, "a:scope/model")
        pages = [{"data": [{"model": MODEL}], "nextCursor": "c1"},
                 {"data": [{"model": "hidden-model", "hidden": True}], "nextCursor": None}]
        choices = mod.codex_catalog(pages)
        self.assertEqual([c.model_id for c in choices], [MODEL])
        self.assertEqual(choices[0].source, "listed")
        with self.assertRaises(mod.CLIError):
            mod.codex_catalog([{"data": [], "nextCursor": "dangling"}])
        with self.assertRaises(mod.CLIError):
            mod.codex_catalog([{"data": [], "nextCursor": "c1"}, {"data": [], "nextCursor": "c1"}])


class TestCodexNonzeroExit(Env):
    def test_failed_turn_keeps_usage_and_429_at_exit_zero_and_one(self):
        cases = [
            ({"code": "usageLimitExceeded"}, "subscription_limit"),
            ({"codexErrorInfo": "usage_limit_exceeded"}, "subscription_limit"),
            ({"status": 429}, "rate_limited"),
            ({"code": 429}, "rate_limited"),
        ]
        for error, code in cases:
            raw = codex_stream([], {"id": "u1", "status": "failed", "error": error})
            for returncode in (0, 1):
                with self.assertRaises(mod.CLIError) as caught:
                    mod.parse_result("codex", raw, MODEL, returncode=returncode,
                                     thread_id="t1", turn_id="u1")
                self.assertEqual(caught.exception.code, code, (error, returncode))

    def test_nonzero_exit_success_malformed_unrelated_all_failed(self):
        streams = [
            codex_ok(),
            b"not json",
            b"x" * (mod.OUTPUT_LIMIT + 1),
            json.dumps({"error": {"type": "authentication_error"}}).encode(),
            json.dumps({"error": {"code": "usageLimitExceeded"}}).encode(),
            codex_stream([], {"id": "elsewhere", "status": "failed", "error": {"status": 429}}),
            codex_stream([], {"id": "u1", "status": "failed", "error": {"code": "usageLimitExceeded"}})
            .replace(b'"t1"', b'"other-thread"'),
            codex_stream([], {"id": "u1", "status": "failed", "error": {"code": "unmatched"}}),
        ]
        for raw in streams:
            with self.assertRaises(mod.CLIError) as caught:
                mod.parse_result("codex", raw, MODEL, returncode=1, thread_id="t1", turn_id="u1")
            self.assertEqual(caught.exception.code, "failed", raw[:40])
        with self.assertRaises(mod.CLIError) as caught:
            mod.parse_result("codex", b"not json", MODEL, thread_id="t1", turn_id="u1")
        self.assertEqual(caught.exception.code, "bad_response")


class TestSelectionSnapshot(Env):
    def test_select_installation_snapshot_from_trusted_roots(self):
        priv = self.fresh("priv")
        sel = mod.select_installation("codex", [self.codex_root], priv, NODE)
        self.assertIsInstance(sel, mod.InstallationSelection)
        self.assertEqual((sel.method, sel.version), ("codex", "9.9.9"))
        self.assertEqual(sel.roots, (self.codex_root,))
        self.assertEqual(sel.node, Path(NODE))
        argv = mod.resolve_installation("codex", [self.codex_root], NODE)
        self.assertEqual(sel.identity, mod._installation_identity("codex", argv))
        self.assertTrue(sel.identity)

    def test_select_installation_rejects_missing_silent_and_untrusted(self):
        priv = self.fresh("priv")
        with self.assertRaises(mod.CLIError) as caught:
            mod.select_installation("codex", [self.fresh("empty")], priv, NODE)
        self.assertEqual(caught.exception.code, "not_installed")
        silent = self.fresh("silent")
        make_pkg(silent, "@openai/codex", "bin/codex.js")
        with self.assertRaises(mod.CLIError) as caught:
            mod.select_installation("codex", [silent], priv, NODE)
        self.assertEqual(caught.exception.code, "version_unsupported")
        with self.assertRaises(mod.CLIError) as caught:
            mod.select_installation("codex", [ROOT / "tools"], priv, NODE)
        self.assertEqual(caught.exception.code, "not_installed")
        with self.assertRaises(mod.CLIError) as caught:
            mod.select_installation("codex", [self.codex_root], priv, None)
        self.assertEqual(caught.exception.code, "not_installed")


class TestLanguageTaskGuards(Env):
    RECIPE_ARGV = ("--model", "{model}", "--no-tools", "--ephemeral")

    def sel_root(self, label):
        return materialize(self.fresh(label)) / "codex"

    def markers(self, codex_root):
        return codex_root / "node_modules" / "@openai" / "codex" / "bin" / "task-markers"

    def payload(self):
        return model_input({"title": "P", "facts": "F", "images": ["media-canary"]},
                           "language", "synthetic note")

    def recipe(self, verified=None):
        return {("codex", "9.9.9"): mod._TaskControls(
            self.RECIPE_ARGV, mod._REQUIRED_TASK_CONTROLS if verified is None else verified)}

    def stdin_spy(self):
        fdopen = os.fdopen
        writers = []

        def observe_stdin(fd, mode, **options):
            stream = fdopen(fd, mode, **options)
            if mode != "wb":
                return stream
            writer = mock.MagicMock(wraps=stream)
            writer.__enter__.return_value = writer
            writer.__exit__.side_effect = stream.__exit__
            writers.append(writer)
            return writer

        return mock.patch.object(mod.os, "fdopen", side_effect=observe_stdin), writers

    def assert_no_launch(self, markers, writers):
        self.assertFalse((markers / "started").exists())
        self.assertFalse((markers / "count").exists())
        self.assertFalse((markers / "stdin.bin").exists())
        for writer in writers:
            writer.write.assert_not_called()

    def test_unapproved_version_zero_launch_zero_bytes(self):
        root = self.sel_root("unapproved")
        priv = self.fresh("priv")
        sel = mod.select_installation("codex", [root], priv, NODE)
        spy, writers = self.stdin_spy()
        with spy:
            with self.assertRaises(mod.CLIError) as caught:
                mod.run_language_task("codex", MODEL, self.payload(), sel, private_dir=priv)
        self.assertEqual(caught.exception.code, "version_unsupported")
        self.assert_no_launch(self.markers(root), writers)
        self.assertFalse(writers)
        self.assertFalse(mod._PROVEN_VERSIONS)

    def test_partial_control_evidence_zero_launch_zero_bytes(self):
        root = self.sel_root("partial")
        priv = self.fresh("priv")
        sel = mod.select_installation("codex", [root], priv, NODE)
        partial = frozenset({"exact_model", "tools_disabled"})
        spy, writers = self.stdin_spy()
        with spy, mock.patch.object(mod, "_PROVEN_VERSIONS", self.recipe(partial)):
            with self.assertRaises(mod.CLIError) as caught:
                mod.run_language_task("codex", MODEL, self.payload(), sel, private_dir=priv)
        self.assertEqual(caught.exception.code, "version_unsupported")
        self.assert_no_launch(self.markers(root), writers)
        self.assertFalse(writers)

    def test_non_language_purpose_zero_launch_zero_bytes(self):
        root = self.sel_root("purpose")
        priv = self.fresh("priv")
        sel = mod.select_installation("codex", [root], priv, NODE)
        spy, writers = self.stdin_spy()
        with spy, mock.patch.object(mod, "_PROVEN_VERSIONS", self.recipe()):
            with self.assertRaises(mod.CLIError) as caught:
                mod.run_language_task("codex", MODEL, self.payload(), sel,
                                      private_dir=priv, purpose="image")
        self.assertEqual(caught.exception.code, "cli_language_only")
        self.assert_no_launch(self.markers(root), writers)
        self.assertFalse(writers)

    def test_selection_changed_since_selection_zero_launch(self):
        root = self.sel_root("drift-pre")
        priv = self.fresh("priv")
        sel = mod.select_installation("codex", [root], priv, NODE)
        manifest = root / "node_modules" / "@openai" / "codex" / "package.json"
        manifest.write_text(manifest.read_text(encoding="utf-8") + " ", encoding="utf-8")
        spy, writers = self.stdin_spy()
        with spy, mock.patch.object(mod, "_PROVEN_VERSIONS", self.recipe()):
            with self.assertRaises(mod.CLIError) as caught:
                mod.run_language_task("codex", MODEL, self.payload(), sel, private_dir=priv)
        self.assertEqual(caught.exception.code, "selection_changed")
        self.assert_no_launch(self.markers(root), writers)
        self.assertFalse(writers)

    def test_drift_in_before_write_sends_zero_prompt_bytes(self):
        root = self.sel_root("drift-live")
        priv = self.fresh("priv")
        sel = mod.select_installation("codex", [root], priv, NODE)
        manifest = root / "node_modules" / "@openai" / "codex" / "package.json"

        markers = self.markers(root)

        def drift():
            if not wait_file(markers / "started"):
                raise AssertionError("synthetic task did not start before stdin")
            manifest.write_text(manifest.read_text(encoding="utf-8") + " ", encoding="utf-8")

        spy, writers = self.stdin_spy()
        with spy, mock.patch.object(mod, "_PROVEN_VERSIONS", self.recipe()):
            with self.assertRaises(mod.CLIError) as caught:
                mod.run_language_task("codex", MODEL, self.payload(), sel,
                                      private_dir=priv, before_write=drift)
        self.assertEqual(caught.exception.code, "selection_changed")
        self.assertTrue((markers / "started").exists())
        self.assertEqual(len(writers), 2)
        for writer in writers:
            writer.write.assert_not_called()
        captured = markers / "stdin.bin"
        if captured.exists():
            self.assertEqual(captured.read_bytes(), b"")

    def test_fresh_version_recheck_rejects_unapproved_and_changed(self):
        root = self.sel_root("fresh")
        entry = root / "node_modules" / "@openai" / "codex" / "bin" / "codex.js"
        guard = root.parent / "scripts" / "guard.js"
        entry.write_text("require(" + json.dumps(str(guard)) + ");\n"
                         "const fs = require('fs'), path = require('path');\n"
                         "if (process.argv.includes('--version')) { console.log('codex-cli ' + "
                         "fs.readFileSync(path.join(__dirname, 'version.txt'), 'utf8').trim()); }\n"
                         "process.exit(0);\n", encoding="utf-8", newline="\n")
        (entry.parent / "version.txt").write_text("9.9.9", encoding="utf-8")
        priv = self.fresh("priv")
        sel = mod.select_installation("codex", [root], priv, NODE)
        (entry.parent / "version.txt").write_text("9.9.8", encoding="utf-8")
        spy, writers = self.stdin_spy()
        with spy, mock.patch.object(mod, "_PROVEN_VERSIONS", self.recipe()):
            with self.assertRaises(mod.CLIError) as caught:
                mod.run_language_task("codex", MODEL, self.payload(), sel, private_dir=priv)
        self.assertEqual(caught.exception.code, "version_unsupported")
        self.assert_no_launch(self.markers(root), writers)
        self.assertEqual(len(writers), 1)
        both = dict(self.recipe())
        both[("codex", "9.9.8")] = mod._TaskControls(self.RECIPE_ARGV, mod._REQUIRED_TASK_CONTROLS)
        with spy, mock.patch.object(mod, "_PROVEN_VERSIONS", both):
            with self.assertRaises(mod.CLIError) as caught:
                mod.run_language_task("codex", MODEL, self.payload(), sel, private_dir=priv)
        self.assertEqual(caught.exception.code, "selection_changed")
        self.assert_no_launch(self.markers(root), writers)
        self.assertEqual(len(writers), 2)

    def test_approved_recipe_launches_synthetic_node_exact_argv_language_stdin(self):
        root = self.sel_root("launch")
        priv = self.fresh("priv")
        sel = mod.select_installation("codex", [root], priv, NODE)
        payload = self.payload()
        with mock.patch.object(mod, "_PROVEN_VERSIONS", self.recipe()):
            result = mod.run_language_task("codex", MODEL, payload, sel, private_dir=priv)
        self.assertIsInstance(result, mod.RunResult)
        self.assertEqual((result.returncode, result.stdout), (0, b"stub-task-done"))
        markers = self.markers(root)
        argv = json.loads((markers / "argv.json").read_text(encoding="utf-8"))
        self.assertEqual(argv, ["--model", MODEL, "--no-tools", "--ephemeral"])
        self.assertEqual(argv.count(MODEL), 1)
        self.assertNotIn("{model}", argv)
        joined = " ".join(argv).casefold()
        for word in ("codex", "claude", "gemini", "product", "title", "subtitle"):
            self.assertNotIn(word, joined)
        stdin = (markers / "stdin.bin").read_bytes()
        self.assertEqual(stdin, mod.language_stdin("language", payload))
        self.assertIn(b"synthetic note", stdin)
        self.assertNotIn(b"media-canary", stdin)
        self.assertNotIn(b"Call the supplied function", stdin)
        self.assertEqual((markers / "count").read_text(), str(len(stdin)))
        self.assertFalse(mod._PROVEN_VERSIONS)


if __name__ == "__main__":
    sys.addaudithook(guard_parent)
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    print("B2 SUMMARY run=%d failures=%d errors=%d skipped=%d"
          % (result.testsRun, len(result.failures), len(result.errors), len(result.skipped)))
    sys.exit(0 if result.wasSuccessful() else 1)