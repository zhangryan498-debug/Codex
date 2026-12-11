"""Device-local account selection with a native catalogue worker and scoped test routes."""
from contextlib import suppress
from dataclasses import dataclass
from datetime import date
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from queue import Empty, SimpleQueue
import re
import subprocess
import sys
from threading import Lock, RLock, Thread
from urllib.parse import urlsplit
from uuid import uuid4

from local_cli_subscription import (
    METHODS as CLI_METHODS, PROBE_TTL, Cancellation, CLIError, InstallationSelection,
    ProbeCache, ProbeResult, _current_installation, _selected_argv, manual_candidate, parse_result,
    recovery_message, run_language_task, version_supported,
)
from model_catalog_windows import CatalogError, catalog_endpoint, infer_token_plan_purpose
from model_route_fixture import FixtureRouteError, dispatch_fixture
from provider_google_flow import METHOD as FLOW_METHOD, PROVIDER as FLOW_PROVIDER, Selection
from provider_inference_ipc import read_media
from provider_inference_wire import (
    InferenceWireError, MODEL_ID, PROVIDER_METHOD, TOKEN_PLAN_MEDIA_REASON, TOKEN_PLAN_MEDIA_UNSUPPORTED,
    TOKEN_PLAN_METHOD, TOKEN_PLAN_ORIGIN, supports_route,
)
from prototype_models import WorkspaceError


APP = Path(__file__).resolve().parent
PURPOSES = ("language", "image", "video")
CLI_PROVIDER = "cli-subscription"
FLOW_ROUTE = (FLOW_PROVIDER, FLOW_METHOD)
FLOW_MODELS = {"image": ("nano2", "t2i"), "video": ("veo_lite", "t2v")}
TEAM_TOKEN_PLAN = ("bailian", "team-token-plan")
MEDIA_TOKEN_PLANS = {TOKEN_PLAN_METHOD, TEAM_TOKEN_PLAN}
LOCAL_STATES = {"ready", "logged_out", "busy", "locked", "unknown"}
FLOW_LOCAL_FAILURE = {"login_required": "logged_out", "profile_busy_or_unknown": "busy"}
MEDIA_ERRORS = {
    "caller_restricted": "当前连接无权执行此用途。请选择支持此用途的连接。",
    "credential_required": "请在模型连接中重新连接此账户。",
    "catalog_required": "请重新获取账户的模型目录后再选。",
    "entitlement_rejected": "服务商拒绝了此账户的调用权限。请确认权限或改选账户。",
    "model_retired": "此模型已停用或即将停用。请选择可用模型。",
    "flow_not_ready": "尚未取得 Google Flow 的就绪信息。请检查本机连接后重试。",
    "model_unavailable": "此模型当前不支持所选用途。请选择支持此用途的模型。",
}
FLOW_LOCAL_ERRORS = {
    "locked": "Google Flow 本机配置已锁定。请在占用它的窗口或任务释放后重试。",
    "busy": "Google Flow 本机配置正被占用或状态未确认。请稍后重试。",
    "logged_out": "Google Flow 尚未登录。请先在本机登录后重试。",
}
CLI_EXECUTION = {"session_confirmed": "cli_session_confirmed", "login_unknown": "cli_login_unknown_forcible"}
PUBLIC_ENV = {"APPDATA", "LOCALAPPDATA", "PATH", "SYSTEMDRIVE", "SYSTEMROOT", "TEMP", "TMP", "USERPROFILE", "WINDIR"}
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9:/._-]{0,127}")
KEY_LIKE = re.compile(r"(?:bearer\s|\bsk-[\w-]{8,}|\bakia[0-9a-z]{16}\b|\beyJ[A-Za-z0-9_-]+\.)", re.I)
FAILURES = {"denied", "network", "bad_response", "query_limit", "invalid_setup", "desktop_required",
            "unsupported", "connection_expired", "invalid_command", "worker_closed", "unsafe_endpoint",
            "credential_prompt_expired", "credential_launch_timeout", "token_plan_direct_disabled",
            "catalog_protocol_mismatch"}


def method(ident, label, protocol, catalog, detail, *, workspace=False, base=False, endpoint=None, reference=None):
    return {"id": ident, "label": label, "protocol": protocol, "catalog": catalog, "detail": detail,
            "workspace_required": workspace, "base_required": base, "endpoint": endpoint, "reference": [{"label": "官方目录与接入说明", "url": reference}] if reference else []}


PROVIDERS = [
    {"id": "openai", "label": "OpenAI", "methods": [
        method("api", "OpenAI API", "OpenAI", "supported", "查询账号可见目录。列表未提供能力分类，也未验证推理权限。",
               endpoint="https://api.openai.com/v1/models",
               reference="https://developers.openai.com/api/reference/resources/models/methods/list")]},
    {"id": "bailian", "label": "阿里云百炼", "methods": [
        method("workspace-payg", "北京业务空间 API", "百炼原生", "supported",
               "查询工作空间目录和供应商能力标注。推理授权仍待核。", workspace=True,
               endpoint="https://{业务空间ID}.cn-beijing.maas.aliyuncs.com/api/v1/models",
               reference="https://help.aliyun.com/zh/model-studio/list-models"),
        method("legacy-payg", "普通兼容地址 · 手动记录", "OpenAI 兼容", "unsupported",
               "这条连接方式未核实可查询的账号目录。可手动记录准确型号，实际调用仍待接入。",
               reference="https://help.aliyun.com/zh/model-studio/compatibility-of-openai-with-dashscope"),
        method("personal-token-plan", "Token Plan 个人版 · 北京", "OpenAI 兼容", "supported",
               "使用你的北京个人套餐。先在本机输入 Key，再获取模型；若目录不可读，可手动填入准确型号。此入口用于商品任务的语言和工具调用。",
               endpoint=TOKEN_PLAN_ORIGIN + "/compatible-mode/v1/models",
               reference="https://help.aliyun.com/zh/model-studio/more-tools")]},
    {"id": "qwen-cn", "label": "千问 AI 平台（中国）", "methods": [
        method("personal-token-plan", "Token Plan 个人版", "套餐", "blocked",
               "当前 D&T 自有进程直连未获适用确认，此方式已停用。",
               reference="https://platform.qianwenai.com/docs/developer-guides/clients-and-developer-tools/other-tools")]},
    {"id": "custom", "label": "自定义供应商", "methods": [
        method("openai-compatible", "OpenAI 兼容", "OpenAI 兼容", "supported",
               "用所填 HTTPS API 基础地址请求模型目录。部分对话兼容服务未实现目录。", base=True,
               reference="https://developers.openai.com/api/reference/resources/models/methods/list"),
        method("anthropic-compatible", "Anthropic 兼容", "Anthropic 兼容", "supported",
               "用所填 HTTPS API 基础地址请求模型目录。部分对话兼容服务未实现目录。", base=True,
               reference="https://platform.claude.com/docs/en/api/models/list")]},
]
PROVIDERS[1]["methods"].append(
    method("team-token-plan", "Token Plan 团队版", "Token Plan", "unsupported", TOKEN_PLAN_MEDIA_REASON)
)
PROVIDERS.append({"id": FLOW_PROVIDER, "label": "Google Flow", "methods": [
    method(FLOW_METHOD, "Google Flow CLI", "Flow", "unsupported", "使用本机 Google Flow 登录状态检查图片和视频模型。")
]})
PROVIDERS.append({"id": CLI_PROVIDER, "label": "本地 CLI 订阅", "methods": [
    method(ident, label, "CLI", "unsupported", "使用本机订阅，仅支持本人发起的语言任务。")
    for ident, label in zip(CLI_METHODS, ("Codex", "Claude", "Gemini"))
]})
METHODS = {(row["id"], mode["id"]): mode for row in PROVIDERS for mode in row["methods"]}



def checked_endpoint(provider, mode, workspace, base):
    try:
        return catalog_endpoint(provider, mode, workspace, base)
    except (CatalogError, ValueError) as error:
        messages = {
            "token_plan_direct_disabled": "这是 Token Plan 套餐地址，当前工作台不支持这种直连。",
            "catalog_protocol_mismatch": "所选协议与这个服务地址不匹配，请按服务商提供的协议和基础地址填写。",
        }
        code = str(error)
        if code in messages:
            raise WorkspaceError(code, messages[code]) from None
        raise WorkspaceError("invalid_catalog_endpoint", "请核对 HTTPS 基础地址或业务空间编号。") from None


def usable_id(value, *, token_plan=False):
    pattern = MODEL_ID if token_plan else ID
    return isinstance(value, str) and bool(pattern.fullmatch(value)) and not KEY_LIKE.search(value) and "://" not in value


def fixture_url(value):
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except (ValueError, TypeError):
        raise ValueError("Catalog test requires an exact IPv4 loopback origin.") from None
    if (parsed.scheme != "http" or not port or parsed.netloc != f"127.0.0.1:{port}"
            or parsed.path not in {"", "/"} or parsed.query or parsed.fragment):
        raise ValueError("Catalog test requires an exact IPv4 loopback origin.")
    return f"http://127.0.0.1:{port}"


class CatalogueChild:
    def __init__(self, account, fixture):
        self.scratch = TemporaryDirectory(prefix="dt-provider-")
        self.spool = Path(self.scratch.name).resolve()
        self.operation_gate = Lock()
        self.results = SimpleQueue()
        boot = "import os, runpy, sys; sys.path.insert(0, os.getcwd()); runpy.run_module('model_catalog_windows', run_name='__main__')"
        argv = [str(Path(sys._base_executable).resolve(strict=True)), "-I", "-B", "-c", boot,
                "--operation-spool", str(self.spool)]
        if fixture:
            argv.extend(["--fixture", fixture])
        self.proc = subprocess.Popen(argv, cwd=APP, env={k: v for k, v in os.environ.items() if k.upper() in PUBLIC_ENV},
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.events = SimpleQueue()
        self.credential = "pending"
        self.window_state = "opening" if fixture is None else "closed"
        self.opening_since = monotonic()
        self.catalog_state = "not_requested"
        self.token_plan = (account["provider"], account["method"]) == TOKEN_PLAN_METHOD
        self.catalog_source = None
        self.models = []
        self.code = None
        Thread(target=self._receive, daemon=True).start()
        setup = {k: account[k] for k in ("provider", "method", "workspace_id", "base_url") if account.get(k) is not None}
        try:
            self.send({"op": "configure", **setup})
        except OSError:
            self.close()
            raise

    def _receive(self):
        try:
            while True:
                line = self.proc.stdout.readline(1_048_577)
                if not line:
                    return
                if len(line) > 1_048_576:
                    raise ValueError
                frame = json.loads(line)
                queue = self.results if isinstance(frame, dict) and "operation_id" in frame else self.events
                queue.put(frame)
        except (OSError, ValueError, TypeError):
            self.events.put({"state": "error", "code": "bad_response"})

    def send(self, command):
        self.proc.stdin.write(json.dumps(command, ensure_ascii=False).encode("utf-8") + b"\n")
        self.proc.stdin.flush()

    def refresh(self):
        while True:
            try:
                frame = self.events.get_nowait()
            except Empty:
                break
            if not isinstance(frame, dict):
                frame = {"state": "error", "code": "bad_response"}
            kind = frame.get("state")
            if self.credential == "pending" and kind == "prompt_visible":
                self.window_state = "visible"
            elif self.credential == "pending" and kind == "ready":
                self.credential = "ready"
                self.window_state = "closed"
            elif self.credential == "pending" and kind == "cancelled":
                self.credential = "cancelled"
                self.window_state = "closed"
            elif self.credential == "ready" and self.catalog_state == "loading" and kind in {"listed", "empty"}:
                source = frame.get("source")
                self.catalog_source = {"workspace_catalog": "workspace", "fixture": "fixture"}.get(source, "account")
                self.models = clean_models(frame.get("models"), self.catalog_source, token_plan=self.token_plan)
                self.catalog_state = "listed" if self.models else "empty"
            elif kind == "error":
                code = frame.get("code")
                self.code = code if code in FAILURES else "bad_response"
                if self.credential == "pending" or self.code == "connection_expired":
                    self.credential = "failed"
                    self.window_state = "closed"
                    self.models = []
                self.catalog_state = self.code if self.code in {"denied", "unsupported"} else "failed"
        if self.window_state == "opening" and monotonic() - self.opening_since >= 12 and self.proc.poll() is None:
            self.code = "credential_launch_timeout"
            self.close()
        if self.proc.poll() is not None and self.credential in {"pending", "ready"}:
            self.credential = "failed"
            self.window_state = "closed"
            self.catalog_state = "failed"
            self.code = self.code or "worker_closed"
            self.models = []

    def lookup(self):
        if self.operation_gate.locked():
            raise WorkspaceError("account_busy", "此账户正在处理一个请求。")
        self.refresh()
        if self.credential != "ready":
            raise WorkspaceError("native_key_required", "请先在 Windows 本机窗完成输入。")
        if self.catalog_state == "loading":
            return
        self.code = None
        self.catalog_source = None
        self.models = []
        self.catalog_state = "loading"
        try:
            self.send({"op": "catalog"})
        except OSError:
            self.catalog_state = "failed"
            self.credential = "failed"
            self.code = "worker_closed"


    def operate(self, operation, model_id, payload):
        ident = uuid4().hex
        relative = self.spool / (ident + ".bin")
        try:
            self.send({"op": "operate", "id": ident, "operation": operation,
                       "model_id": model_id, "payload": payload})
            deadline = monotonic() + 150
            while monotonic() < deadline:
                try:
                    frame = self.results.get(timeout=0.25)
                except Empty:
                    if self.proc.poll() is not None:
                        break
                    continue
                if frame.get("operation_id") != ident:
                    continue
                if "error" in frame:
                    raise InferenceWireError(frame["error"])
                result = frame["result"]
                if "media_size" in result:
                    result["media"] = read_media(self.spool, ident, result)
                return result
            raise InferenceWireError("worker_unavailable")
        except (OSError, KeyError, TypeError, ValueError):
            raise InferenceWireError("worker_unavailable") from None
        finally:
            with suppress(OSError):
                relative.unlink(missing_ok=True)
            self.operation_gate.release()

    def close(self):
        with suppress(OSError, ValueError):
            self.proc.stdin.close()
        if self.proc.poll() is None:
            with suppress(OSError):
                self.proc.kill()
            with suppress(OSError, subprocess.TimeoutExpired):
                self.proc.wait(timeout=2)
        if self.proc.poll() is not None:
            with suppress(OSError):
                self.proc.stdout.close()
        with suppress(OSError):
            self.scratch.cleanup()


def clean_models(raw, source, *, token_plan=False):
    result = []
    seen = set()
    if not isinstance(raw, list):
        return result
    for row in raw:
        if not isinstance(row, dict) or not usable_id(row.get("id"), token_plan=token_plan) or row["id"] in seen:
            continue
        caps = row.get("capabilities")
        caps = sorted({c for c in caps if isinstance(c, str) and c in (*PURPOSES, "vision", "tools")}) if isinstance(caps, list) else []
        capability_source = row.get("capability_source")
        if not caps:
            capability_source = "unknown"
        elif capability_source not in ("official_reference", "catalog_inferred"):
            capability_source = "provider_metadata"
        seen.add(row["id"])
        result.append({"id": row["id"], "source": "workspace" if source == "workspace" else "account",
                       "capabilities": caps, "permission": "unverified", "capability_source": capability_source})
    return result


def media_block(*rows):
    if any(r.get("caller_state") == "caller_restricted" for r in rows):
        return "caller_restricted"
    if any(r.get("protocol_state") == "unsupported" or r.get("execution") == "not_wired" for r in rows):
        return "model_unavailable"
    if any(r.get("entitlement_state") == "rejected_by_provider" for r in rows):
        return "entitlement_rejected"
    if any(r.get("lifecycle") in ("retiring", "retired") or r.get("retires_on") for r in rows):
        return "model_retired"
    for row in rows:
        readiness = row.get("readiness")
        if (row.get("runnable") is False or readiness is False or readiness in ("unsupported", "not_wired")
                or (isinstance(readiness, dict) and (readiness.get("runnable") is False
                    or readiness.get("state") in ("unsupported", "not_wired")))
                or row.get("supported") is False):
            return "model_unavailable"
    return None


def media_metadata(row, *, protocol, synthetic=False):
    public = {
        "caller_state": "caller_restricted" if row.get("caller_state") == "caller_restricted" else "ok",
        "protocol_state": "unsupported" if protocol == "unsupported" or row.get("protocol_state") == "unsupported" else
        "protocol_fixture" if synthetic else protocol,
        "entitlement_state": "rejected_by_provider" if row.get("entitlement_state") == "rejected_by_provider" else
        "unverified",
        "lifecycle": row.get("lifecycle") if row.get("lifecycle") in ("retiring", "retired") else "active",
    }
    retirement = row.get("retires_on")
    if isinstance(retirement, str):
        with suppress(ValueError):
            public["retires_on"] = date.fromisoformat(retirement).isoformat()
    outcome = row.get("last_outcome")
    if isinstance(outcome, str) and outcome in {
        "ready", "submitted", "running", "pickup_pending", "completed", "failed", "blocked", "unknown",
    }:
        public["last_outcome"] = outcome
    return public


def media_reason(state, local=None):
    if state == "flow_not_ready":
        return FLOW_LOCAL_ERRORS.get(local, MEDIA_ERRORS[state])
    return MEDIA_ERRORS[state]


def cli_error(code):
    return WorkspaceError(code, recovery_message(code))


class CLIWorkspaceProbe(ProbeCache):
    def binding_for(self, user, method, probe):
        # The adapter cache binds the exact result object to installation identity and expiry.
        with self._changed:
            entry = self._entries.get((user, method))
            if entry and entry[2] is probe and self._clock() < entry[1]:
                (identity, _, _), expires, _ = entry
                return identity, expires
        return None


@dataclass(frozen=True)
class CLIConnection:
    probe: ProbeResult
    selection: InstallationSelection | None
    expires: float


class CLILanguageChild:
    def __init__(self, selection, model_id, private_dir, gate):
        self.selection = selection
        self.model_id = model_id
        self.private_dir = private_dir
        self.operation_gate = gate
        self.cancel = Cancellation()

    def operate(self, operation, model_id, payload, *, before_write=None):
        if operation != "language":
            raise CLIError("cli_language_only")
        if model_id != self.model_id:
            raise CLIError("selection_changed")
        method = self.selection.method
        run = run_language_task(method, model_id, payload, self.selection, private_dir=self.private_dir,
                                cancel=self.cancel, before_write=before_write)
        return parse_result(method, run.stdout, model_id, returncode=run.returncode,
                            thread_id=getattr(run, "thread_id", None),
                            turn_id=getattr(run, "turn_id", None)).result


class ProviderModelWorkspace:
    def __init__(self, profile, fixture=None, *, flow_adapter=None, flow_fixture=False):
        self.path = profile / "provider-model-assignment.json"
        self.fixture = fixture_url(fixture) if fixture is not None else None
        self.lock = RLock()
        self.children = {}
        self.flow_adapter = flow_adapter
        self.flow_fixture = flow_fixture
        self.cli_probe = CLIWorkspaceProbe()
        self.cli_connections = {}
        self.cli_detections = {}
        self.cli_revisions = {}
        self.cli_tests = {}
        self.cli_gates = {mode: Lock() for mode in CLI_METHODS}
        self.cli_children = {}
        self.cli_closed = False
        self.cli_root = Path(profile)
        self.cli_node = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "nodejs" / "node.exe"
        self.cli_roots = tuple(Path(os.environ[var]) / suffix for var, suffix in (
            ("APPDATA", "npm"), ("LOCALAPPDATA", "Programs"), ("ProgramFiles", "nodejs"),
        ) if os.environ.get(var))
        self.state = {"accounts": [], "assignments": dict.fromkeys(PURPOSES)}
        if self.path.exists():
            self.state = json.loads(self.path.read_text(encoding="utf-8"))

    def save(self):
        temp = self.path.with_name(f".{self.path.name}-{uuid4().hex}.tmp")
        try:
            temp.write_text(json.dumps(self.state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            temp.replace(self.path)
        finally:
            temp.unlink(missing_ok=True)

    def account(self, ident):
        found = next((a for a in self.state["accounts"] if a["id"] == ident), None)
        if found is None:
            raise WorkspaceError("account_not_found", "请先选择现有本机账户。")
        return found

    def cli_language_only(self, purpose, account_id):
        with self.lock:
            if purpose != "language" and any(a["id"] == account_id and a["provider"] == CLI_PROVIDER
                                             for a in self.state["accounts"]):
                raise cli_error("cli_language_only")

    def cli_execution(self, account, purpose, model_id):
        if (purpose != "language" or account["method"] not in CLI_METHODS or not usable_id(model_id)
                or "language" not in account["manual"].get(model_id, ())):
            return "not_wired"
        connection = self.cli_connections.get(account["id"])
        if (connection is None or monotonic() >= connection.expires or connection.selection is None
                or connection.selection.method != account["method"]
                or connection.selection.version != connection.probe.version
                or not version_supported(account["method"], connection.probe.version)):
            return "not_wired"
        return CLI_EXECUTION.get(connection.probe.state, "not_wired")

    def cli_revision(self, account_id):
        if account_id not in self.cli_revisions:
            self.cli_revisions[account_id] = uuid4().hex
        return self.cli_revisions[account_id]

    def public_account(self, account):
        provider, mode = account["provider"], account["method"]
        if provider == CLI_PROVIDER:
            connection = self.cli_connections.get(account["id"])
            probe = connection.probe if connection and monotonic() < connection.expires else None
            return {
                **{key: account[key] for key in ("id", "provider", "method", "label")},
                "models": [{"id": ident, "capabilities": ["language"], "source": "manual",
                            "permission": "unverified", "capability_source": "manual",
                            "manual_purposes": ["language"]}
                           for ident, purposes in account["manual"].items()
                           if "language" in purposes and usable_id(ident)],
                "cli_revision": self.cli_revision(account["id"]),
                "probe": {"installed": probe.installed, "version": probe.version,
                          "state": "busy" if self.cli_gates[mode].locked() else probe.state} if probe else None,
                "endpoint": None, "credential": "not_connected", "window_state": "closed",
                "catalog_state": "unsupported", "catalog_source": None, "code": None,
            }
        token_plan = (provider, mode) == TOKEN_PLAN_METHOD
        route = (provider, mode)
        flow = route == FLOW_ROUTE
        media_token_plan = route in MEDIA_TOKEN_PLANS
        configured = METHODS[route]
        child = self.children.get(account["id"])
        if child:
            child.refresh()
        models = {m["id"]: m.copy() for m in child.models} if child else {}
        if flow:
            for purpose, (ident, _) in FLOW_MODELS.items():
                models[ident] = {"id": ident, "capabilities": [purpose], "source": "curated",
                                 "permission": "unverified", "capability_source": "official_reference"}
        for ident, caps in account["manual"].items():
            if token_plan and (ident in models or infer_token_plan_purpose(ident) != "language"):
                continue
            if ident not in models:
                models[ident] = {"id": ident, "capabilities": [], "source": "manual", "permission": "unverified",
                                 "capability_source": "manual"}
            models[ident]["manual_purposes"] = caps.copy()
        endpoint = configured.get("endpoint")
        problem = None
        if configured["catalog"] == "supported":
            try:
                endpoint = checked_endpoint(provider, mode, account["workspace_id"], account["base_url"])
            except WorkspaceError as error:
                endpoint, problem = None, error.code
        generation_reason = None
        if media_token_plan:
            generation_reason = TOKEN_PLAN_MEDIA_REASON
        elif route not in {PROVIDER_METHOD, FLOW_ROUTE}:
            generation_reason = "当前工作台未接入此连接方式的图片或视频生成。请选择支持相应用途的连接。"
        public = {**{k: account.get(k) for k in ("id", "provider", "method", "label", "workspace_id", "base_url")},
                  "models": list(models.values()),
                "models_by_purpose": {p: [m["id"] for m in models.values()
                                          if p in m["capabilities"] or p in m.get("manual_purposes", [])]
                                      for p in PURPOSES},
                "generation_capabilities": {p: {"supported": generation_reason is None, "reason": generation_reason}
                                            for p in ("image", "video")},
                "endpoint": endpoint,
                "credential": "failed" if problem else child.credential if child else "not_connected",
                "window_state": child.window_state if child and not problem else "closed",
                "catalog_state": "failed" if problem else child.catalog_state if child else
                "unsupported" if configured["catalog"] == "unsupported" else "not_requested",
                "catalog_source": child.catalog_source if child else "curated" if flow else None,
                "code": problem or (child.code if child else None)}
        if flow:
            public.pop("credential")
            public["catalog_state"] = "listed"
            public["models_by_purpose"]["language"] = []
        self.project_media(account, public, route)
        return public

    def project_media(self, account, public, route):
        flow = route == FLOW_ROUTE
        token_plan = route in MEDIA_TOKEN_PLANS
        synthetic = self.flow_fixture if flow else bool(self.fixture) or public["catalog_source"] == "fixture"
        protocol = "wired" if route in {FLOW_ROUTE, PROVIDER_METHOD} else "unsupported"
        synthetic = synthetic or account.get("source") == "fixture" or account.get("protocol_state") == "protocol_fixture"
        public.update(media_metadata(account, protocol=protocol, synthetic=synthetic))
        if token_plan:
            public["caller_state"] = "caller_restricted"
        local = account.get("local_readiness")
        if flow and "local_readiness" in account:
            public["local_readiness"] = local if isinstance(local, str) and local in LOCAL_STATES else "unknown"
        overrides = account.get("media_readiness", {})
        public["media_readiness"] = {}
        for purpose, generation in public["generation_capabilities"].items():
            override = overrides.get(purpose, {})
            shared = public["media_readiness"][purpose] = media_metadata(override, protocol=protocol)
            blockers = media_block(account, override, generation)
            if token_plan:
                blockers = "caller_restricted"
            elif route == PROVIDER_METHOD and public["credential"] != "ready":
                blockers = blockers or "credential_required"
            if flow and ("local_readiness" in override or "local_readiness" in public):
                values = [row["local_readiness"] for row in (public, override) if "local_readiness" in row]
                local_state = next((value for value in values if value != "ready"), "ready")
                shared["local_readiness"] = local_state if isinstance(local_state, str) and local_state in LOCAL_STATES else "unknown"
                if shared["local_readiness"] != "ready":
                    blockers = blockers or "flow_not_ready"
            if blockers:
                shared.update(state=blockers, execution="not_wired",
                              reason=media_reason(blockers, shared.get("local_readiness")))
        for model in public["models"]:
            purposes = [p for p in FLOW_MODELS if p in model["capabilities"] + model.get("manual_purposes", [])]
            if not purposes:
                continue
            model_synthetic = (synthetic or model["source"] == "fixture" or model.get("protocol_state") == "protocol_fixture"
                               or any(overrides.get(p, {}).get("protocol_state") == "protocol_fixture" for p in purposes))
            model_block = media_block(model)
            wired_purpose = next((p for p in purposes if p in model["capabilities"] and
                                  (model["id"] == FLOW_MODELS[p][0] if flow else supports_route(*route, p, model["id"]))), None)
            metadata = media_metadata(model, protocol=protocol if wired_purpose else "unsupported", synthetic=model_synthetic)
            raw_local = model.get("local_readiness", "ready")
            for key in tuple(model):
                if key not in {"id", "capabilities", "source", "permission", "capability_source", "manual_purposes"}:
                    del model[key]
            model.update(metadata)
            if flow and raw_local != "ready":
                model["local_readiness"] = raw_local if isinstance(raw_local, str) and raw_local in LOCAL_STATES else "unknown"
            if model_synthetic:
                model["source"] = "fixture"
            states = {}
            model["input_modes"] = []
            for purpose in purposes:
                shared = public["media_readiness"][purpose]
                state = shared.get("state")
                if not state or (flow and state == "flow_not_ready" and model_block):
                    state = model_block
                supported = purpose == wired_purpose
                if supported:
                    mode = FLOW_MODELS[purpose][1]
                    model["input_modes"].append(mode)
                    if flow:
                        state = state or self.flow_model_state(account, model, purpose, mode)
                states[purpose] = state or ("ready" if supported else "model_unavailable")
            model["runnable"] = "ready" in states.values()
            if not model["runnable"]:
                model["readiness"] = {"runnable": False}
            for purpose, state in states.items():
                if state != "ready":
                    model.setdefault("media_readiness", {})[purpose] = state
                    if model["runnable"]:
                        # The pinned menu reads one runnable flag per row; expose it only in the matching picker.
                        public["models_by_purpose"][purpose].remove(model["id"])
            if not model["runnable"]:
                purpose = wired_purpose or purposes[0]
                state = states[purpose]
                local = model.get("local_readiness") or public["media_readiness"][purpose].get("local_readiness")
                model["reason"] = media_reason(state, local)
        if flow:
            rows = [model for model in public["models"] if "local_readiness" in model]
            states = {model["local_readiness"] for model in rows}
            explicit = public.get("local_readiness")
            observed_block = next((s for s in ("locked", "logged_out", "busy") if s in states), None)
            public["local_readiness"] = (explicit if explicit and explicit != "ready" else observed_block
                                         or ("ready" if "ready" in states else "unknown"))
            if observed_block or (explicit and explicit != "ready"):
                effective = public["local_readiness"]
                reason = media_reason("flow_not_ready", effective)
                for shared in public["media_readiness"].values():
                    shared["local_readiness"] = effective
                    if shared.get("state") in (None, "flow_not_ready"):
                        shared.update(state="flow_not_ready", execution="not_wired", reason=reason)
                for model in public["models"]:
                    if model.get("runnable"):
                        model.update(runnable=False, readiness={"runnable": False})
                        model.setdefault("media_readiness", {}).update(
                            dict.fromkeys(model["capabilities"], "flow_not_ready"))
                    purpose = next(iter(model["capabilities"]), None)
                    if model.get("media_readiness", {}).get(purpose) == "flow_not_ready":
                        model.update(local_readiness=effective, reason=reason)

    def flow_model_state(self, account, model, purpose, mode):
        local = model.get("local_readiness", "ready")
        if local != "ready":
            model["local_readiness"] = local if isinstance(local, str) and local in LOCAL_STATES else "unknown"
            return "flow_not_ready"
        profile = account.get("flow_profile", account["id"])
        verdict = self.flow_adapter.readiness(Selection(profile, purpose, model["id"], mode)) if self.flow_adapter else None
        if verdict is None:
            model["local_readiness"] = "unknown"
            return "flow_not_ready"
        if verdict.reason == "model_retired":
            model["lifecycle"] = "retired"
            if verdict.retires_on:
                model["retires_on"] = verdict.retires_on.isoformat()
            return "model_retired"
        if verdict.reason in {"unsupported_model_mode", "model_mode_unavailable"}:
            return "model_unavailable"
        model["local_readiness"] = "ready" if verdict.ready else FLOW_LOCAL_FAILURE.get(verdict.reason, "unknown")
        return None if verdict.ready else "flow_not_ready"

    def media_assignment(self, account, model, purpose):
        shared = account["media_readiness"][purpose]
        flow = (account["provider"], account["method"]) == FLOW_ROUTE
        state = shared.get("state")
        model_state = (model or {}).get("media_readiness", {}).get(purpose)
        if not state or (flow and state == "flow_not_ready" and model_state):
            if model is None:
                state = "model_unavailable" if flow else "catalog_required"
            else:
                state = model_state or (
                    "ready" if model.get("runnable") is True and purpose in model["capabilities"] else "model_unavailable")
        execution = "not_wired"
        if state == "ready":
            if flow:
                execution = "flow_ready"
            else:
                execution = "provider_fixture_ready" if model["source"] == "fixture" else "provider_ready"
        result = {"state": state, "execution": execution}
        if state != "ready":
            local = shared.get("local_readiness") or (model or {}).get("local_readiness") or account.get("local_readiness")
            result["reason"] = media_reason(state, local)
        return result


    def assignment(self, purpose, accounts):
        pick = self.state["assignments"].get(purpose)
        if not pick:
            return None
        account = next((a for a in accounts if a["id"] == pick["account_id"]), None)
        if not account:
            return None
        model = next((m for m in account["models"] if m["id"] == pick["model_id"]), None)
        if account["provider"] == CLI_PROVIDER:
            if purpose != "language":
                return None
            execution = self.cli_execution(self.account(account["id"]), purpose, pick["model_id"])
            return {**pick, "provider": CLI_PROVIDER, "method": account["method"], "label": account["label"],
                    "state": "ready" if execution != "not_wired" else
                    "credential_required" if model else "capability_unverified",
                    "source": model["source"] if model else pick.get("source", "manual"), "execution": execution,
                    "cli_revision": account["cli_revision"]}
        if purpose in FLOW_MODELS:
            return {**pick, "provider": account["provider"], "method": account["method"], "label": account["label"],
                    "source": model["source"] if model else pick.get("source", "manual"),
                    **self.media_assignment(account, model, purpose)}
        if (account["provider"], account["method"]) == FLOW_ROUTE:
            return {**pick, "provider": account["provider"], "method": account["method"], "label": account["label"],
                    "source": model["source"] if model else pick.get("source", "manual"),
                    "state": "model_unavailable", "execution": "not_wired",
                    "reason": media_reason("model_unavailable")}
        caps = model["capabilities"] if model else []
        token_plan = (account["provider"], account["method"]) == TOKEN_PLAN_METHOD
        supported = supports_route(account["provider"], account["method"], purpose, pick["model_id"])
        if token_plan:
            manual_language = (model and model["source"] == "manual" and "language" in model["manual_purposes"]
                               and infer_token_plan_purpose(model["id"]) == "language")
            ready = supported and account["credential"] == "ready" and ("language" in caps or manual_language)
            return {**pick, "provider": account["provider"], "method": account["method"], "label": account["label"],
                    "state": "ready" if ready else "credential_required" if account["credential"] != "ready" else
                    "capability_unverified", "source": model["source"] if model else pick.get("source", "manual"),
                    "execution": ("token_plan_visual_fixture" if self.fixture else "token_plan_visual_ready") if ready else "not_wired"}
        proven = purpose in caps and (purpose != "language" or "tools" in caps)
        state = "ready" if proven else "capability_unverified" if model else "catalog_required"
        if account["credential"] != "ready" and account["catalog_state"] != "unsupported":
            state = "credential_required"
        if account["catalog_state"] not in {"listed", "empty", "unsupported"} and state == "capability_unverified":
            state = "catalog_required"
        execution = "not_wired"
        if state == "ready":
            if supported:
                execution = "provider_fixture_ready" if self.fixture else "provider_ready"
            elif self.fixture:
                execution = "fixture_ready"
        return {**pick, "provider": account["provider"], "method": account["method"], "label": account["label"],
                "state": state, "source": model["source"] if model else pick.get("source", "manual"),
                "execution": execution}

    def snapshot(self):
        with self.lock:
            accounts = [self.public_account(a) for a in self.state["accounts"]]
            return {"workspace": "provider-catalog-v2", "fixture": bool(self.fixture), "providers": PROVIDERS,
                    "accounts": accounts, "assignments": {p: self.assignment(p, accounts) for p in PURPOSES}}

    def open(self, payload):
        if set(payload) == {"account_id"}:
            account = self.account(payload["account_id"])
        else:
            if set(payload) - {"provider", "method", "label", "workspace_id", "base_url"}:
                raise WorkspaceError("invalid_account", "网页只能提交供应商和账户设置。")
            provider, mode = payload.get("provider"), payload.get("method")
            if not isinstance(provider, str) or not isinstance(mode, str) or (provider, mode) not in METHODS:
                raise WorkspaceError("invalid_account", "请先选择供应商与连接方式。")
            config = METHODS[provider, mode]
            if config["catalog"] == "blocked":
                raise WorkspaceError("token_plan_direct_disabled", "此 Token Plan 直连方式已停用。")
            label = payload.get("label") or config["label"]
            if not isinstance(label, str) or not 1 <= len(label) <= 64 or not label.isprintable() or KEY_LIKE.search(label):
                raise WorkspaceError("invalid_account_label", "请输入简短账户名称，勿在名称中填写 Key。")
            workspace = payload.get("workspace_id") or None
            base = payload.get("base_url") or None
            if (bool(workspace) != config["workspace_required"] or bool(base) != config["base_required"]
                    or (workspace and not isinstance(workspace, str))
                    or (base and (not isinstance(base, str) or KEY_LIKE.search(base)))):
                raise WorkspaceError("invalid_catalog_endpoint", "请填写这一方式对应的业务空间或 HTTPS API 基础地址。")
            row = {"provider": provider, "method": mode, "label": label.strip(), "workspace_id": workspace, "base_url": base}
            if config["catalog"] == "supported":
                checked_endpoint(provider, mode, workspace, base)
            if provider == CLI_PROVIDER:
                row.pop("workspace_id")
                row.pop("base_url")
            account = next((a for a in self.state["accounts"] if all(a.get(k) == v for k, v in row.items())), None)
            if account is None:
                account = {"id": uuid4().hex, **row, "manual": {}}
                self.state["accounts"].append(account)
                self.save()
        conf = METHODS[account["provider"], account["method"]]
        if conf["catalog"] == "unsupported":
            return
        if conf["catalog"] != "supported":
            raise WorkspaceError("token_plan_direct_disabled", "此 Token Plan 直连方式已停用。")
        checked_endpoint(account["provider"], account["method"], account["workspace_id"], account["base_url"])
        for ident, child in self.children.items():
            child.refresh()
            if ident == account["id"] and child.credential == "ready":
                return
            if child.credential == "pending":
                if ident == account["id"]:
                    return
                raise WorkspaceError("native_window_active", "请先完成或关闭已有的 Windows 本机输入窗。")
        self.close_account(account["id"])
        try:
            self.children[account["id"]] = CatalogueChild(account, self.fixture)
        except OSError:
            raise WorkspaceError("native_window_unavailable", "无法在此 Windows 桌面打开本机输入窗。") from None

    def close_account(self, ident, *, shutting_down=False):
        child = self.children.get(ident)
        if child and child.operation_gate.locked() and not shutting_down:
            raise WorkspaceError("account_busy", "此账户仍有任务请求，请等待任务回执。")
        child = self.children.pop(ident, None)
        if child:
            child.close()

    def detect_cli(self, payload):
        if (set(payload) not in ({"account_id"}, {"account_id", "refresh"})
                or not isinstance(payload["account_id"], str)
                or type(payload.get("refresh", False)) is not bool):
            raise WorkspaceError("invalid_model_action", "请按当前页面的模型操作重试。")
        account_id = payload["account_id"]
        with self.lock:
            account = self.account(account_id)
            if account["provider"] != CLI_PROVIDER or self.cli_closed:
                raise cli_error("selection_changed")
            mode = account["method"]
            if mode not in CLI_METHODS:
                raise cli_error("selection_changed")
            revision = self.cli_revision(account_id)
            if self.cli_gates[mode].locked():
                return self.snapshot()
            detection = object()
            self.cli_detections[account_id] = detection
        try:
            _, identity = _current_installation(mode, self.cli_roots, self.cli_node)
        except CLIError:
            identity = None
        probe = self.cli_probe.detect(self.path, mode, self.cli_roots, self.cli_root, self.cli_node,
                                      refresh=payload.get("refresh", False))
        selection = None
        expires = monotonic() + PROBE_TTL
        if probe.state in CLI_EXECUTION and version_supported(mode, probe.version):
            binding = self.cli_probe.binding_for(self.path, mode, probe)
            if identity and binding and binding[0] == identity:
                candidate = InstallationSelection(mode, probe.version, self.cli_roots, self.cli_node, identity)
                try:
                    _selected_argv(candidate)
                except CLIError:
                    pass
                else:
                    selection = candidate
                    expires = binding[1]
            if selection is None:
                probe = ProbeResult(probe.installed, probe.version, "error")
        with self.lock:
            if (not self.cli_closed and self.cli_revisions.get(account_id) == revision
                    and self.cli_detections.get(account_id) is detection and not self.cli_gates[mode].locked()):
                previous = self.cli_connections.get(account_id)
                if (payload.get("refresh", False) or previous is None or monotonic() >= previous.expires
                        or (previous.probe, previous.selection) != (probe, selection)
                        or (selection is not None and previous.expires != expires)):
                    self.cli_connections[account_id] = CLIConnection(probe, selection, expires)
                    self.cli_revisions[account_id] = uuid4().hex
            return self.snapshot()

    def test_cli(self, payload):
        from provider_task_routes import language_candidate, model_input

        fields = {"account_id", "model_id", "cli_revision", "approved"}
        if (set(payload) != fields or payload["approved"] is not True
                or any(not isinstance(payload[key], str) for key in fields - {"approved"})):
            raise WorkspaceError("invalid_model_action", "请确认使用订阅额度验证当前语言模型。")
        with self.lock:
            account = self.account(payload["account_id"])
            revision = payload["cli_revision"]
            if self.cli_tests.get(account["id"]) == revision:
                raise WorkspaceError("cli_test_already_requested", "本机已记录验证请求，本次未重复提交；请点击「刷新本机状态」查看连接状态。")
            child = self.acquire_cli(account, "language", payload["model_id"], revision, test_only=True)
            self.cli_tests[account["id"]] = revision
        try:
            candidate = child.operate("language", payload["model_id"], model_input(
                {"title": "Synthetic preview", "facts": "A plain sample item."}, "language", "",
            ))
            language_candidate(candidate)
        except CLIError as error:
            raise cli_error(error.code) from None
        except InferenceWireError:
            raise cli_error("bad_response") from None
        finally:
            child.operation_gate.release()
        return self.snapshot()

    def mutate(self, action, payload):
        if action == "cli-detect":
            return self.detect_cli(payload)
        if action == "cli-test":
            return self.test_cli(payload)
        with self.lock:
            if action == "open":
                self.open(payload)
            elif action in {"catalog", "close", "remove"} and set(payload) == {"account_id"}:
                account = self.account(payload["account_id"])
                if action == "catalog":
                    child = self.children.get(account["id"])
                    if child is None:
                        raise WorkspaceError("native_key_required", "此方式需先完成本机输入，或按页面提示手工记录。")
                    child.lookup()
                else:
                    self.close_account(account["id"])
                    if account["provider"] == CLI_PROVIDER:
                        self.cli_connections.pop(account["id"], None)
                        self.cli_detections.pop(account["id"], None)
                        self.cli_revisions.pop(account["id"], None)
                        self.cli_tests.pop(account["id"], None)
                        self.cli_probe.invalidate(self.path, account["method"])
                    if action == "remove":
                        self.state["accounts"].remove(account)
                        for p, pick in self.state["assignments"].items():
                            if pick and pick["account_id"] == account["id"]:
                                self.state["assignments"][p] = None
                        self.save()
            elif action in {"manual", "assign"} and set(payload) == {"account_id", "model_id", "purpose"}:
                self.select_model(action, payload)
            else:
                raise WorkspaceError("invalid_model_action", "请按当前页面的模型操作重试。")
            return self.snapshot()

    def select_model(self, action, payload):
        purpose = payload["purpose"]
        ident = payload["model_id"]
        if purpose not in PURPOSES:
            raise WorkspaceError("invalid_purpose", "请选择语言、生图或视频用途。")
        if action == "assign" and payload["account_id"] is None and ident is None:
            self.state["assignments"][purpose] = None
            if purpose == "language":
                self.cli_revisions.clear()
            self.save()
            return
        account = self.account(payload["account_id"])
        if (account["provider"], account["method"]) == FLOW_ROUTE and purpose == "language":
            raise WorkspaceError("model_unavailable", media_reason("model_unavailable"))
        if account["provider"] == CLI_PROVIDER:
            try:
                manual_candidate(ident, purpose)
            except CLIError as error:
                raise cli_error(error.code) from None
        token_plan = (account["provider"], account["method"]) == TOKEN_PLAN_METHOD
        if (account["provider"], account["method"]) in MEDIA_TOKEN_PLANS and purpose in FLOW_MODELS:
            raise WorkspaceError(TOKEN_PLAN_MEDIA_UNSUPPORTED, TOKEN_PLAN_MEDIA_REASON)
        if not usable_id(ident, token_plan=token_plan):
            raise WorkspaceError("invalid_model_id", "请填写准确模型 ID，勿填写地址或密钥。")
        public = self.public_account(account)
        row = next((m for m in public["models"] if m["id"] == ident), None)
        if action == "assign" and purpose in FLOW_MODELS:
            readiness = self.media_assignment(public, row, purpose)
            if readiness["state"] != "ready":
                raise WorkspaceError(readiness["state"], readiness["reason"])
        if token_plan:
            if row and row["source"] != "manual":
                is_language = "language" in row["capabilities"]
            else:
                is_language = infer_token_plan_purpose(ident) == "language"
            if not is_language:
                raise WorkspaceError("model_purpose_unknown", "请选择目录中的语言模型，或手动记录准确的对话模型 ID。")
        if action == "manual":
            options = account["manual"].setdefault(ident, [])
            if purpose not in options:
                options.append(purpose)
        else:
            if not row or purpose not in row["capabilities"] + row.get("manual_purposes", []):
                raise WorkspaceError("model_purpose_unknown", "当前目录未确认此用途。可按准确 ID 手动记录并保留待验状态。")
            self.state["assignments"][purpose] = {"account_id": account["id"], "model_id": ident, "source": row["source"]}
            if purpose == "language":
                self.cli_revisions.clear()
        self.save()


    def acquire_cli(self, account, purpose, model_id, revision, *, test_only=False):
        if account["provider"] != CLI_PROVIDER:
            raise cli_error("selection_changed")
        if purpose != "language":
            raise cli_error("cli_language_only")
        account_id, mode = account["id"], account["method"]
        if revision is None:
            raise WorkspaceError("cli_interactive_only", "请在工作台确认本次语言模型调用。")
        selected = self.state["assignments"].get(purpose)
        execution = self.cli_execution(account, purpose, model_id)
        if (self.cli_closed or revision != self.cli_revision(account_id) or not selected
                or (selected["account_id"], selected["model_id"]) != (account_id, model_id)
                or execution == "not_wired" or (test_only and execution != CLI_EXECUTION["login_unknown"])):
            raise cli_error("selection_changed")
        selection = self.cli_connections[account_id].selection
        try:
            _selected_argv(selection)
        except CLIError as error:
            raise cli_error(error.code) from None
        gate = self.cli_gates[mode]
        if not gate.acquire(blocking=False):
            raise cli_error("account_busy")
        child = CLILanguageChild(selection, model_id, self.cli_root, gate)
        self.cli_children[mode] = child
        return child

    def operation_child(self, purpose, account_id, model_id, *, continuation=False, visual_session=False,
                        cli_revision=None):
        with self.lock:
            account = self.account(account_id)
            if account["provider"] == CLI_PROVIDER:
                if purpose != "language":
                    raise cli_error("cli_language_only")
                if continuation or visual_session:
                    raise WorkspaceError("cli_interactive_only", "请在工作台确认本次语言模型调用。")
                return self.acquire_cli(account, purpose, model_id, cli_revision)
            if cli_revision is not None:
                raise cli_error("selection_changed")
            token_plan = (account["provider"], account["method"]) == TOKEN_PLAN_METHOD
            if (account["provider"], account["method"]) in MEDIA_TOKEN_PLANS and purpose in FLOW_MODELS:
                raise WorkspaceError(TOKEN_PLAN_MEDIA_UNSUPPORTED, TOKEN_PLAN_MEDIA_REASON)
            if token_plan and (not visual_session or continuation):
                raise WorkspaceError("token_plan_interactive_only", "请在商品任务中本人确认开始，套餐仅用于本次交互。")
            if not supports_route(account["provider"], account["method"], purpose, model_id):
                raise WorkspaceError("unsupported_route", "该连接方式与模型没有可用的任务适配。")
            if not continuation:
                selected = self.snapshot()["assignments"].get(purpose)
                enabled = {"token_plan_visual_ready", "token_plan_visual_fixture"} if token_plan else {"provider_ready", "provider_fixture_ready"}
                if (not selected or selected["account_id"] != account_id or selected["model_id"] != model_id
                        or selected["execution"] not in enabled):
                    raise WorkspaceError("selection_changed", "当前用途的账户或模型已变更，或连接尚未就绪。")
            child = self.children.get(account_id)
            if child is None:
                raise WorkspaceError("native_key_required", "请在模型连接中重新连接此账户。")
            child.refresh()
            if child.credential != "ready":
                raise WorkspaceError("native_key_required", "请在模型连接中重新连接此账户。")
            if child.catalog_state == "loading" or not child.operation_gate.acquire(blocking=False):
                raise WorkspaceError("account_busy", "此账户正在处理一个请求，请稍后返回本任务。")
            return child

    def dispatch(self, payload):
        if not self.fixture or set(payload) != {"purpose"} or payload["purpose"] not in PURPOSES:
            raise WorkspaceError("fixture_only", "此入口仅用于本机替身预检。请从已保存的任务发起普通 API 调用。")
        with self.lock:
            purpose = payload["purpose"]
            snapshot = self.snapshot()
            selected = snapshot["assignments"][purpose]
            if not selected or selected["execution"] != "fixture_ready":
                raise WorkspaceError("purpose_unavailable", "所选用途没有已验证的本机替身路线。")
            index = {a["id"]: {"fixture_origin": self.fixture, "models": {m["id"]: m["capabilities"] for m in a["models"]}}
                     for a in snapshot["accounts"] if a.get("credential") == "ready"}
        fake = {"prompt": "Synthetic preview only"}
        if purpose == "language":
            fake = {"messages": [{"role": "user", "content": "Synthetic preview only"}],
                    "tools": [{"type": "function", "function": {"name": "synthetic_check", "parameters": {"type": "object"}}}]}
        try:
            return dispatch_fixture(fixture_mode=True, accounts=index, selection=selected, purpose=purpose, payload=fake)
        except FixtureRouteError:
            raise WorkspaceError("fixture_route_failed", "所选本机替身路线失败。已停止，未切换账户或模型。") from None

    def close(self):
        with self.lock:
            self.cli_closed = True
            for child in self.cli_children.values():
                if child.operation_gate.locked():
                    child.cancel.cancel()
            for ident in list(self.children):
                self.close_account(ident, shutting_down=True)
