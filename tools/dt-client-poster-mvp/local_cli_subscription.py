"""Local CLI compatibility checks and bounded Windows subprocess execution."""
from contextlib import ExitStack, contextmanager
from ctypes import Structure, byref, c_size_t, c_ulonglong, sizeof, wintypes
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Condition, Event, Lock, Thread
from types import MappingProxyType
import json
import os
import re
import subprocess
import time


METHODS = ("codex", "claude", "gemini")
PACKAGES = {
    "codex": ("@openai/codex", {"bin/codex.js"}),
    "claude": ("@anthropic-ai/claude-code", {"cli.js", "cli.mjs", "bin/claude.exe"}),
    "gemini": ("@google/gemini-cli", {"bundle/gemini.js", "dist/index.js"}),
}
VERSION = rb"([0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?)"
VERSION_PATTERNS = {
    "codex": rb"codex-cli " + VERSION,
    "claude": VERSION + rb"(?: \(Claude Code\))?",
    "gemini": VERSION,
}
PROBE_TTL = 60
VERSION_TIMEOUT = 10
STATUS_TIMEOUT = 5
TASK_TIMEOUT = 120
OUTPUT_LIMIT = 1024 * 1024
STDERR_LIMIT = 64 * 1024
HOME_VARIABLES = (
    "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME", "XDG_DATA_HOME",
    "XDG_CACHE_HOME", "CODEX_HOME", "CLAUDE_CONFIG_DIR", "GEMINI_CLI_HOME", "TEMP", "TMP",
)
RECOVERY = {
    "not_installed": "请安装对应的命令行工具，然后重新检测。",
    "version_unsupported": "当前命令行版本尚未验证，请更换为已验证的版本。",
    "not_logged_in": "请在单独的终端登录对应账号，然后重新检测。",
    "wrong_auth_method": "请在单独的终端切换至受支持的订阅登录方式。",
    "account_busy": "该命令行工具正在处理任务，请稍后重试。",
    "selection_changed": "连接或模型已变化，请重新选择并确认。",
    "cli_language_only": "本地命令行订阅仅支持文案任务。",
    "model_unavailable": "所选模型当前不可用，请重新选择后确认。",
    "subscription_limit": "订阅用量已达上限，请查看订阅额度或等待恢复。",
    "rate_limited": "请求暂时受限，请稍后重试。",
    "timeout": "请求已超时，请检查连接后手动重试。",
    "cancelled": "任务已停止。",
    "interrupted": "任务已中断，请确认后手动重试。",
    "bad_response": "返回内容无法验证，请检查所选模型后手动重试。",
    "failed": "任务执行失败，请检查连接后手动重试。",
}
KNOWN_OUTCOMES = frozenset(RECOVERY)
_REQUIRED_TASK_CONTROLS = frozenset({
    "first_party_subscription", "exact_model", "tools_disabled",
    "settings_cannot_override", "noninteractive_ephemeral",
})


@dataclass(frozen=True)
class _TaskControls:
    argv: tuple[str, ...]
    verified: frozenset[str]


# Populate exact method/version recipes only after isolated compatibility review.
_PROVEN_VERSIONS = MappingProxyType({})
# Register status adapters only after proving non-mutating, bounded discovery for that version.
_STATUS_PROBES = MappingProxyType({})


def recovery_message(code):
    return RECOVERY.get(code, RECOVERY["failed"])


class CLIError(Exception):
    def __init__(self, code):
        self.code = code if code in KNOWN_OUTCOMES else "failed"
        super().__init__(self.code)


def _approved_controls(method, version):
    controls = _PROVEN_VERSIONS.get((method, version))
    if (isinstance(controls, _TaskControls)
            and isinstance(controls.verified, frozenset)
            and _REQUIRED_TASK_CONTROLS <= controls.verified
            and isinstance(controls.argv, tuple)
            and all(isinstance(arg, str) and "\0" not in arg for arg in controls.argv)
            and controls.argv.count("{model}") == 1):
        return controls
    return None


def version_supported(method, version):
    return _approved_controls(method, version) is not None


def parse_version(method, raw_bytes):
    pattern = VERSION_PATTERNS.get(method)
    match = re.fullmatch(pattern, raw_bytes.strip()) if pattern and isinstance(raw_bytes, bytes) else None
    return match[1].decode("ascii") if match else None


def _local_absolute(path):
    return path.is_absolute() and not str(path).startswith(("\\\\", "//"))


def _inside(root, path):
    target = path.resolve(strict=True)
    if not target.is_relative_to(root):
        raise ValueError
    return target


def resolve_installation(method, roots, node=None):
    """Resolve fixed entries inside server-trusted local roots."""
    if method not in PACKAGES:
        return None
    cwd = Path.cwd().resolve()
    trusted_node = None
    if node is not None:
        path = Path(node)
        try:
            candidate = path.resolve(strict=True) if _local_absolute(path) else None
            if (candidate and candidate.name.lower() == "node.exe" and candidate.is_file()
                    and not candidate.is_relative_to(cwd) and _local_absolute(candidate)):
                trusted_node = candidate
        except (OSError, ValueError, RuntimeError):
            pass
    package, bins = PACKAGES[method]
    for item in roots:
        path = Path(item)
        if not _local_absolute(path):
            continue
        try:
            root = path.resolve(strict=True)
            if not _local_absolute(root) or root.is_relative_to(cwd):
                continue
            try:
                native = _inside(root, root / (method + ".exe"))
                if native.name.lower() == method + ".exe" and native.is_file():
                    return (str(native),)
            except (OSError, ValueError, RuntimeError):
                pass
            folder = _inside(root, root / "node_modules" / package)
            manifest = _inside(folder, folder / "package.json")
            with manifest.open("rb") as file:
                content = file.read(64 * 1024 + 1)
            if len(content) > 64 * 1024:
                continue
            metadata = _object(content)
            entry = metadata.get("bin")
            if isinstance(entry, dict):
                entry = entry.get(method)
            if metadata.get("name") != package or not isinstance(entry, str):
                continue
            entry = entry.removeprefix("./")
            if entry not in bins:
                continue
            target = _inside(folder, folder / entry)
            if target != folder / entry or not target.is_file():
                continue
            if target.suffix == ".exe":
                return (str(target),)
            if trusted_node:
                return str(trusted_node), str(target)
        except (OSError, ValueError, RuntimeError, CLIError):
            continue
    return None


def parse_status(method, payload_dict):
    if not isinstance(payload_dict, dict):
        return "login_unknown"
    if method == "codex":
        if payload_dict.get("requiresOpenaiAuth") is False:
            return "wrong_auth_method"
        account = payload_dict.get("account")
        if "account" in payload_dict and account is None:
            return "not_logged_in"
        kind = account.get("type") if isinstance(account, dict) else None
        if kind == "chatgpt":
            return "session_confirmed"
        if kind in ("apiKey", "chatgptAuthTokens"):
            return "wrong_auth_method"
    if method == "claude":
        logged_in, auth = payload_dict.get("loggedIn"), payload_dict.get("authMethod")
        route = payload_dict.get("apiProvider")
        if auth in ("api_key", "api_key_helper", "third_party") or route in (
                "bedrock", "vertex", "foundry", "thirdParty"):
            return "wrong_auth_method"
        if logged_in is False and auth in (None, "none"):
            return "not_logged_in"
        if logged_in is True and auth == "claude.ai" and route == "firstParty":
            return "session_confirmed"
    return "login_unknown"


@dataclass(frozen=True)
class ProbeResult:
    installed: bool
    version: str | None
    state: str


class _StatusUnavailable(Enum):
    BUSY = "busy"
    OFFLINE = "offline"


def isolated_environment(home):
    if not _local_absolute(Path(home)):
        raise CLIError("failed")
    return dict.fromkeys(HOME_VARIABLES, str(home))


@contextmanager
def _private_launch(private_dir):
    with TemporaryDirectory(prefix="cli-", dir=private_dir) as folder:
        cwd = Path(folder) / "cwd"
        home = Path(folder) / "home"
        cwd.mkdir()
        home.mkdir()
        yield cwd, isolated_environment(home)


def _read_version(method, argv, private_dir, cancel=None):
    with _private_launch(private_dir) as (cwd, env):
        result = run_bounded((*argv, "--version"), b"", cwd=cwd, env=env,
                             timeout=VERSION_TIMEOUT, cancel=cancel)
    return parse_version(method, result.stdout) if result.returncode == 0 else None


def probe_installation(method, argv, private_dir):
    if argv is None:
        return ProbeResult(False, None, "not_installed")
    try:
        version = _read_version(method, argv, private_dir)
    except (OSError, CLIError):
        return ProbeResult(True, None, "error")
    if version is None:
        return ProbeResult(True, None, "error")
    return ProbeResult(True, version, "login_unknown" if version_supported(method, version)
                       else "version_unsupported")


def _installation_identity(method, argv):
    paths = [Path(name) for name in argv or ()]
    if paths:
        scope, package = PACKAGES[method][0].split("/")
        for folder in paths[-1].parents:
            if (folder.parent.name, folder.name) == (scope, package):
                paths.append(folder / "package.json")
                break
    identity = []
    for path in paths:
        info = path.lstat()
        identity.append((path, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns))
    return tuple(identity)


def _probe_session(method, version, argv, identity, private_dir):
    probe = _STATUS_PROBES.get((method, version))
    if probe is None:
        return "login_unknown"
    try:
        with _private_launch(private_dir) as (cwd, env):
            if _installation_identity(method, argv) != identity:
                return "error"
            evidence = probe(argv, cwd=cwd, env=env, timeout=STATUS_TIMEOUT)
            if _installation_identity(method, argv) != identity:
                return "error"
    except (OSError, CLIError):
        return "error"
    if isinstance(evidence, _StatusUnavailable):
        return evidence.value
    return parse_status(method, evidence)


class ProbeCache:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._changed = Condition()
        self._pending = set()
        self._entries = {}
        self._generation = {}

    def invalidate(self, user, method):
        scope = user, method
        with self._changed:
            self._entries.pop(scope, None)
            self._generation[scope] = self._generation.get(scope, 0) + 1

    def detect(self, user, method, roots, private_dir, node=None, *, refresh=False, session_generation=0):
        scope = user, method
        roots = tuple(roots)
        with self._changed:
            previous = self._entries.get(scope)
            while scope in self._pending:
                self._changed.wait()
            argv = resolve_installation(method, roots, node)
            try:
                identity = _installation_identity(method, argv)
            except OSError:
                return ProbeResult(True, None, "error")
            generation = self._generation.get(scope, 0)
            cache_key = identity, generation, session_generation
            entry = self._entries.get(scope)
            if (entry and entry[0] == cache_key and self._clock() < entry[1]
                    and (not refresh or entry is not previous)):
                return entry[2]
            self._pending.add(scope)
        try:
            result = probe_installation(method, argv, private_dir)
            if result.state == "login_unknown":
                state = _probe_session(method, result.version, argv, identity, private_dir)
                result = ProbeResult(True, result.version, state)
            with self._changed:
                if generation == self._generation.get(scope, 0):
                    self._entries[scope] = (cache_key, self._clock() + PROBE_TTL, result)
            return result
        finally:
            with self._changed:
                self._pending.remove(scope)
                self._changed.notify_all()


@dataclass(frozen=True)
class ModelCandidate:
    model_id: str
    source: str


def manual_candidate(model_id, purpose="language"):
    from provider_model_workspace import ID

    if purpose != "language":
        raise CLIError("cli_language_only")
    if not isinstance(model_id, str) or not ID.fullmatch(model_id):
        raise CLIError("model_unavailable")
    return ModelCandidate(model_id, "manual")


def codex_catalog(pages):
    """Normalize all pages returned by a version-proven read-only model/list."""
    choices, cursors = {}, set()
    cursor = None
    for index, page in enumerate(pages):
        if index and cursor is None:
            raise CLIError("bad_response")
        if not isinstance(page, dict) or not isinstance(page.get("data"), list):
            raise CLIError("bad_response")
        for item in page["data"]:
            if not isinstance(item, dict):
                raise CLIError("bad_response")
            if item.get("hidden") is not True:
                model = manual_candidate(item.get("model"))
                choices[model.model_id] = ModelCandidate(model.model_id, "listed")
        cursor = page.get("nextCursor")
        if cursor is not None:
            if not isinstance(cursor, str) or not cursor or cursor in cursors:
                raise CLIError("bad_response")
            cursors.add(cursor)
    if cursor is not None:
        raise CLIError("bad_response")
    return tuple(choices.values())


def _unique_pairs(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


def _invalid_constant(_):
    raise ValueError


def _object(raw):
    try:
        text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
        value = json.loads(text, object_pairs_hook=_unique_pairs, parse_constant=_invalid_constant)
    except (ValueError, TypeError, RecursionError):
        raise CLIError("bad_response") from None
    if not isinstance(value, dict):
        raise CLIError("bad_response")
    return value


_ERROR_TAGS = {
    "usageLimitExceeded": "subscription_limit",
    "usage_limit_exceeded": "subscription_limit",
    "rate_limit_error": "rate_limited",
    "rate_limit_exceeded": "rate_limited",
    "authentication_error": "not_logged_in",
    "model_not_found": "model_unavailable",
    "modelNotFound": "model_unavailable",
}


def classify_exit(returncode, payload=None):
    if isinstance(payload, dict):
        error = payload.get("error", payload)
        if isinstance(error, dict):
            for field in ("codexErrorInfo", "code", "type"):
                tag = error.get(field)
                if isinstance(tag, str) and tag in _ERROR_TAGS:
                    return _ERROR_TAGS[tag]
            if 429 in (error.get("status"), error.get("code")):
                return "rate_limited"
        if payload.get("error") is not None or payload.get("is_error") is True:
            return "failed"
    return "failed" if returncode else None


@dataclass(frozen=True, repr=False)
class ParsedResult:
    result: dict
    effective_model: str | None
    usage: dict


def language_stdin(purpose, payload):
    if purpose != "language":
        raise CLIError("cli_language_only")
    try:
        system, user = payload["messages"]
        if system["role"] != "system" or user["role"] != "user":
            raise ValueError
        instructions, text = system["content"], user["content"]
        if not isinstance(instructions, str) or not isinstance(text, str):
            raise ValueError
        facts = _object(text)
        if (set(facts) not in ({"product", "facts"}, {"product", "facts", "instruction"})
                or any(not isinstance(value, str) for value in facts.values())):
            raise ValueError
        return (instructions.replace("Call the supplied function to propose the draft. ", "")
                + "\nReturn a single JSON object with exactly the string fields title and subtitle. "
                "Do not call tools.\n" + text).encode("utf-8")
    except (KeyError, TypeError, ValueError):
        raise CLIError("bad_response") from None


def _codex_terminal(raw, thread_id, turn_id, returncode):
    if not thread_id or not turn_id:
        raise CLIError("bad_response")
    answers = []
    terminal = None
    for line in raw.splitlines():
        event = _object(line)
        method = event.get("method")
        if "id" in event and "method" not in event and "result" in event and "error" not in event:
            continue
        params = event.get("params")
        if "id" in event or not isinstance(method, str) or not isinstance(params, dict):
            raise CLIError("bad_response")
        if params.get("threadId") != thread_id:
            continue
        if method == "item/completed" and params.get("turnId") == turn_id:
            item = params.get("item")
            if terminal is not None or not isinstance(item, dict):
                raise CLIError("bad_response")
            if item.get("type") == "agentMessage":
                if not isinstance(item.get("text"), str):
                    raise CLIError("bad_response")
                if item.get("phase") in (None, "final_answer"):
                    answers.append(item["text"])
            elif item.get("type") not in ("userMessage", "reasoning"):
                raise CLIError("bad_response")
        if method == "turn/completed":
            turn = params.get("turn")
            if isinstance(turn, dict) and turn.get("id") == turn_id:
                if terminal is not None:
                    raise CLIError("bad_response")
                terminal = turn
    if terminal is None:
        raise CLIError("bad_response")
    status = terminal.get("status")
    if status == "interrupted":
        raise CLIError("interrupted")
    if status == "failed":
        raise CLIError(classify_exit(1, terminal))
    if returncode:
        raise CLIError("failed")
    if status != "completed" or len(answers) != 1:
        raise CLIError("bad_response")
    return answers[0]


def parse_result(method, stdout, selected_model, *, returncode=0,
                 thread_id=None, turn_id=None, effective_model=None):
    """Validate one complete provider result and retain allowlisted metadata."""
    manual_candidate(selected_model)
    if not isinstance(stdout, bytes) or len(stdout) > OUTPUT_LIMIT:
        raise CLIError("failed" if method == "codex" and returncode else "bad_response")
    usage = {}
    if method == "codex":
        try:
            text = _codex_terminal(stdout, thread_id, turn_id, returncode)
        except CLIError as error:
            if returncode and error.code == "bad_response":
                raise CLIError("failed") from None
            raise
    elif method in ("claude", "gemini"):
        try:
            response = _object(stdout)
        except CLIError:
            raise CLIError("failed" if returncode else "bad_response") from None
        reason = classify_exit(returncode, response)
        if reason:
            raise CLIError(reason)
        if method == "claude":
            if (response.get("type"), response.get("subtype"), response.get("is_error")) != (
                    "result", "success", False) or response["is_error"] is not False:
                raise CLIError("bad_response")
            text, model_usage = response.get("result"), response.get("modelUsage")
            usage = response.get("usage")
        else:
            text = response.get("response")
            stats = response.get("stats")
            model_usage = stats.get("models") if isinstance(stats, dict) else None
        if model_usage is not None:
            if not isinstance(model_usage, dict):
                raise CLIError("bad_response")
            if model_usage:
                if len(model_usage) != 1 or (effective_model and effective_model not in model_usage):
                    raise CLIError("model_unavailable")
                effective_model = next(iter(model_usage))
    else:
        raise CLIError("failed")
    if effective_model is not None and effective_model != selected_model:
        raise CLIError("model_unavailable")
    if not isinstance(text, str):
        raise CLIError("bad_response")
    copy = _object(text)
    if set(copy) != {"title", "subtitle"} or any(not isinstance(value, str) for value in copy.values()):
        raise CLIError("bad_response")
    usage = usage if isinstance(usage, dict) else {}
    from provider_task_routes import LANGUAGE_TOOL

    arguments = json.dumps(copy, ensure_ascii=False)
    try:
        arguments.encode("utf-8")
    except UnicodeError:
        raise CLIError("bad_response") from None
    call = {"function": {"name": LANGUAGE_TOOL, "arguments": arguments}}
    return ParsedResult({"message": {"tool_calls": [call]}}, effective_model, {
        key: usage[key] for key in ("input_tokens", "output_tokens", "total_tokens")
        if type(usage.get(key)) is int and usage[key] >= 0
    })


class Cancellation:
    def __init__(self):
        self._lock = Lock()
        self._event = Event()

    def cancel(self):
        with self._lock:
            self._event.set()

    def cancelled(self):
        return self._event.is_set()


@dataclass(frozen=True, repr=False)
class RunResult:
    returncode: int
    stdout: bytes
    stderr: bytes


class _BasicLimit(Structure):
    _fields_ = [
        ("process_time", c_ulonglong), ("job_time", c_ulonglong), ("flags", wintypes.DWORD),
        ("working_set_min", c_size_t), ("working_set_max", c_size_t), ("process_limit", wintypes.DWORD),
        ("affinity", c_size_t), ("priority", wintypes.DWORD), ("scheduling", wintypes.DWORD),
    ]


class _ExtendedLimit(Structure):
    _fields_ = [
        ("basic", _BasicLimit), ("io_counters", c_ulonglong * 6),
        ("process_memory", c_size_t), ("job_memory", c_size_t),
        ("peak_process_memory", c_size_t), ("peak_job_memory", c_size_t),
    ]


class _Accounting(Structure):
    _fields_ = [
        ("times", c_ulonglong * 4), ("faults", wintypes.DWORD), ("total", wintypes.DWORD),
        ("active", wintypes.DWORD), ("terminated", wintypes.DWORD),
    ]


class _Windows:
    def __init__(self):
        from ctypes import WinDLL, create_unicode_buffer
        import _winapi

        self.api = _winapi
        kernel = WinDLL("kernel32", use_last_error=True)

        def function(name, result, *arguments):
            call = getattr(kernel, name)
            call.restype, call.argtypes = result, arguments
            return call

        handle, dword, boolean, ptr = wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, wintypes.LPVOID
        self.create_job = function("CreateJobObjectW", handle, ptr, wintypes.LPCWSTR)
        self.configure_job = function("SetInformationJobObject", boolean, handle, dword, ptr, dword)
        self.assign_job = function("AssignProcessToJobObject", boolean, handle, handle)
        self.terminate_job = function("TerminateJobObject", boolean, handle, wintypes.UINT)
        self.query_job = function("QueryInformationJobObject", boolean, handle, dword, ptr, dword, ptr)
        self.resume = function("ResumeThread", dword, handle)
        read_root = function("GetSystemWindowsDirectoryW", wintypes.UINT, wintypes.LPWSTR, wintypes.UINT)
        buffer = create_unicode_buffer(32768)
        if not 0 < read_root(buffer, len(buffer)) < len(buffer):
            raise CLIError("failed")
        self.system = Path(buffer.value)

    def reap(self, job):
        accounting = _Accounting()
        if not self.query_job(job, 1, byref(accounting), sizeof(accounting), None):
            raise CLIError("failed")
        if not accounting.active:
            return
        if not self.terminate_job(job, 1):
            raise CLIError("failed")
        deadline = time.monotonic() + 4
        while accounting.active:
            if time.monotonic() >= deadline:
                raise CLIError("failed")
            if not self.query_job(job, 1, byref(accounting), sizeof(accounting), None):
                raise CLIError("failed")
            if accounting.active:
                time.sleep(0.01)


def _assign_job(windows, job, process):
    return windows.assign_job(job, process)


def _run_windows(argv, stdin, cwd, env, timeout, cancel, before_write):
    import msvcrt

    system = _Windows()
    api = system.api
    deadline = time.monotonic() + timeout
    env = {key: str(env[key]) for key in HOME_VARIABLES if key in env and _local_absolute(Path(env[key]))}
    env.update(SystemRoot=str(system.system), PATH=str(system.system / "System32"))
    with ExitStack() as resources:
        job = system.create_job(None, None)
        if not job:
            raise CLIError("failed")
        resources.callback(api.CloseHandle, job)
        limits = _ExtendedLimit()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not system.configure_job(job, 9, byref(limits), sizeof(limits)):
            raise CLIError("failed")

        assigned = False

        def reap_suspended(process):
            if not assigned and api.WaitForSingleObject(process, 0) != api.WAIT_OBJECT_0:
                api.TerminateProcess(process, 1)
                if api.WaitForSingleObject(process, 4000) != api.WAIT_OBJECT_0:
                    raise CLIError("failed")

        with ExitStack() as child_ends:
            stdin_read, stdin_write = os.pipe()
            child_ends.callback(os.close, stdin_read)
            input_file = resources.enter_context(os.fdopen(stdin_write, "wb", buffering=0))
            outputs, handles = [], []
            for _ in range(2):
                read_end, write_end = os.pipe()
                child_ends.callback(os.close, write_end)
                outputs.append(resources.enter_context(os.fdopen(read_end, "rb", buffering=0)))
                os.set_inheritable(write_end, True)
                handles.append(msvcrt.get_osfhandle(write_end))
            os.set_inheritable(stdin_read, True)
            stdin_handle = msvcrt.get_osfhandle(stdin_read)
            startup = subprocess.STARTUPINFO()
            startup.dwFlags = subprocess.STARTF_USESTDHANDLES
            startup.hStdInput, startup.hStdOutput, startup.hStdError = stdin_handle, *handles
            startup.lpAttributeList = {"handle_list": [stdin_handle, *handles]}
            if cancel.cancelled():
                raise CLIError("cancelled")
            process, thread, _, _ = api.CreateProcess(
                argv[0], subprocess.list2cmdline(argv), None, None, True,
                0x00000004 | subprocess.CREATE_NO_WINDOW, env, str(cwd), startup,
            )
            resources.callback(api.CloseHandle, process)
            resources.callback(api.CloseHandle, thread)
            resources.callback(reap_suspended, process)

        assigned = _assign_job(system, job, process)
        if not assigned:
            raise CLIError("failed")

        buffers = [bytearray(), bytearray()]
        capture_lock = Lock()
        overflow, read_error, write_error, written, stopping = (Event() for _ in range(5))
        rejected = []

        def drain(stream, index):
            try:
                while chunk := stream.read(8192):
                    with capture_lock:
                        if ((index == 1 and len(buffers[1]) + len(chunk) > STDERR_LIMIT)
                                or sum(map(len, buffers)) + len(chunk) > OUTPUT_LIMIT):
                            overflow.set()
                            return
                        buffers[index].extend(chunk)
            except OSError:
                read_error.set()

        def write():
            try:
                with input_file:
                    if not stdin or stopping.is_set() or cancel.cancelled():
                        return
                    if before_write is not None:
                        try:
                            before_write()
                        except CLIError as error:
                            rejected.append(error.code)
                            return
                    with cancel._lock:
                        if stopping.is_set() or cancel.cancelled():
                            return
                        if input_file.write(stdin[:1]) != 1:
                            raise OSError
                    remaining = memoryview(stdin)[1:]
                    while remaining and not stopping.is_set() and not cancel.cancelled():
                        count = input_file.write(remaining)
                        if not count:
                            raise OSError
                        remaining = remaining[count:]
                    if not remaining:
                        written.set()
            except Exception:
                write_error.set()

        workers = []
        reason = None
        try:
            if cancel.cancelled():
                raise CLIError("cancelled")
            if time.monotonic() >= deadline:
                raise CLIError("timeout")
            if system.resume(thread) != 1:
                raise CLIError("failed")
            for target, args in ((drain, (outputs[0], 0)), (drain, (outputs[1], 1)), (write, ())):
                worker = Thread(target=target, args=args, daemon=True)
                worker.start()
                workers.append(worker)
            while True:
                if cancel.cancelled():
                    reason = "cancelled"
                elif overflow.is_set():
                    reason = "bad_response"
                elif rejected:
                    reason = rejected[0]
                elif read_error.is_set():
                    reason = "failed"
                elif time.monotonic() >= deadline:
                    reason = "timeout"
                if reason or api.WaitForSingleObject(process, 20) == api.WAIT_OBJECT_0:
                    break
        finally:
            stopping.set()
            system.reap(job)
            if api.WaitForSingleObject(process, 1000) != api.WAIT_OBJECT_0:
                raise CLIError("failed")
            join_until = time.monotonic() + 1
            for worker in workers:
                worker.join(max(0, join_until - time.monotonic()))

        if reason or cancel.cancelled():
            raise CLIError(reason or "cancelled")
        if overflow.is_set():
            raise CLIError("bad_response")
        if rejected:
            raise CLIError(rejected[0])
        if read_error.is_set() or any(worker.is_alive() for worker in workers):
            raise CLIError("failed")
        returncode = api.GetExitCodeProcess(process)
        if returncode == 0 and stdin and (write_error.is_set() or not written.is_set()):
            raise CLIError("bad_response")
        return RunResult(returncode, bytes(buffers[0]), bytes(buffers[1]))


def run_bounded(argv, stdin, *, cwd, env, timeout=TASK_TIMEOUT, cancel=None, before_write=None):
    """Run only a caller-selected executable in a fresh cwd with filtered stdio and env."""
    cancel = cancel if cancel is not None else Cancellation()
    if cancel.cancelled():
        raise CLIError("cancelled")
    if os.name != "nt" or not argv or not isinstance(stdin, bytes) or not 0 < timeout <= TASK_TIMEOUT:
        raise CLIError("failed")
    cwd, executable = Path(cwd), Path(argv[0])
    if not _local_absolute(cwd) or not _local_absolute(executable) or executable.suffix.lower() != ".exe":
        raise CLIError("failed")
    try:
        if not executable.is_file() or any(cwd.iterdir()):
            raise CLIError("failed")
        return _run_windows(tuple(map(str, argv)), stdin, cwd, env, timeout, cancel, before_write)
    except (OSError, ValueError):
        raise CLIError("failed") from None


@dataclass(frozen=True, repr=False)
class InstallationSelection:
    method: str
    version: str
    roots: tuple[Path, ...]
    node: Path | None
    identity: tuple


def _current_installation(method, roots, node):
    argv = resolve_installation(method, roots, node)
    try:
        return argv, _installation_identity(method, argv)
    except OSError:
        raise CLIError("selection_changed") from None


def select_installation(method, roots, private_dir, node=None):
    """Capture an in-memory selection from server-trusted local roots."""
    roots = tuple(Path(root) for root in roots)
    node = Path(node) if node is not None else None
    argv, identity = _current_installation(method, roots, node)
    if not argv:
        raise CLIError("not_installed")
    version = probe_installation(method, argv, private_dir).version
    if not version:
        raise CLIError("version_unsupported")
    if _current_installation(method, roots, node) != (argv, identity):
        raise CLIError("selection_changed")
    return InstallationSelection(method, version, roots, node, identity)


def _selected_argv(selection):
    argv, identity = _current_installation(selection.method, selection.roots, selection.node)
    if not argv or identity != selection.identity:
        raise CLIError("selection_changed")
    return argv


def run_language_task(method, model_id, payload, selection, *, private_dir,
                      purpose="language", cancel=None, before_write=None):
    """Launch only a previously selected, version-approved language installation."""
    manual_candidate(model_id, purpose)
    if not isinstance(selection, InstallationSelection) or selection.method != method:
        raise CLIError("selection_changed")
    cancel = cancel if cancel is not None else Cancellation()
    if cancel.cancelled():
        raise CLIError("cancelled")
    deadline = time.monotonic() + TASK_TIMEOUT
    argv = _selected_argv(selection)
    controls = _approved_controls(method, selection.version)
    if controls is None:
        raise CLIError("version_unsupported")
    try:
        fresh_version = _read_version(method, argv, private_dir, cancel)
        if not fresh_version or not version_supported(method, fresh_version):
            raise CLIError("version_unsupported")
        if fresh_version != selection.version:
            raise CLIError("selection_changed")
        args = tuple(model_id if arg == "{model}" else arg for arg in controls.argv)
        stdin = language_stdin(purpose, payload)

        def confirm_submission():
            _selected_argv(selection)
            if before_write is not None:
                before_write()
                _selected_argv(selection)

        with _private_launch(private_dir) as (cwd, env):
            argv = _selected_argv(selection)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise CLIError("timeout")
            return run_bounded((*argv, *args), stdin, cwd=cwd, env=env, timeout=remaining,
                               cancel=cancel, before_write=confirm_submission)
    except OSError:
        raise CLIError("failed") from None
