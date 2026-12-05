"""Synthetic own-post adapter and evidence custody for Phase 1."""

import base64
from datetime import datetime, timezone
from hashlib import sha256
import json
import re
from secrets import compare_digest, token_hex
from threading import Event, Timer
from time import monotonic
from uuid import uuid4

PREFIX = "ab-test-douyin-own-post-"
TOOL = "douyin-own-post-review"
ACCOUNT = "fixture-51fb8743"
VERSION = "douyin-open-cli-fixture/1"
MAX_BODY = 8192
ROUTE = re.compile(r"/api/tasks/([0-9a-f]{32})/own-post(?:/(.*))?")
GET_ACTIONS = (None, "qr-image")
POST_ACTIONS = ("draft", "qr-begin", "qr-complete", "qr-cancel", "refresh", "evidence", "handoff")
ID = re.compile(r"[0-9a-f]{32}")
DIGEST = re.compile(r"[0-9a-f]{64}")
FALLBACK = {"source": "creator-center-manual", "label": "抖音创作者中心",
            "url": "https://creator.douyin.com/", "automatic": False}
COMMANDS = frozenset({("identity",), ("posts", "list"), ("auth", "begin"), ("auth", "complete")})
FIELDS = {"views": "metrics.views", "likes": "metrics.likes",
          "comments": "metrics.comments", "shares": "metrics.shares"}
# This static PNG carries no login URL or account data.
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAAAAAA6fptVAAAACklEQVR4nGNoAAAAggCBd81ytgAAAABJRU5ErkJggg==")


class OwnPostError(Exception):
    def __init__(self, status, code, message, retry_after=None):
        super().__init__(message)
        self.status, self.code, self.retry_after = status, code, retry_after


def invalid():
    return OwnPostError(400, "invalid_own_post_request", "请检查本机复盘请求。")


def mismatch():
    return OwnPostError(409, "evidence_mismatch", "请从原任务重新选择已核对的快照。")


def require_keys(value, *keys):
    if not isinstance(value, dict) or set(value) != set(keys):
        raise invalid()


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def timestamp(value):
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo != timezone.utc or parsed.isoformat(timespec="seconds") != value:
        raise ValueError
    return value


def digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


class FixtureExecutor:
    """In-process fixture. Scenario selection is available only to Python tests."""

    def __init__(self, fixture):
        self.fixture = fixture
        self.scenario = "success"
        self.authorized = False
        self.calls = {command: 0 for command in COMMANDS}
        self.rejected = 0
        self.started = Event()
        self.release = Event()

    def run(self, command):
        if command not in COMMANDS:
            self.rejected += 1
            raise invalid()
        self.calls[command] += 1
        if command == ("identity",):
            state = ("revoked" if self.scenario == "revoked" else "authorized"
                     if self.authorized else "missing")
            result = {"state": state, "account_ref": "fixture-other" if self.scenario == "wrong-account"
                      else ACCOUNT}
        elif command == ("auth", "begin"):
            result = {"state": "pending"}
        elif command == ("auth", "complete"):
            result = {"state": "completed"}
        else:
            if self.scenario == "slow":
                self.started.set()
                if not self.release.wait(2):
                    raise TimeoutError
            if self.scenario == "timeout":
                raise TimeoutError
            if self.scenario == "rate-limit":
                raise OwnPostError(429, "rate_limited", "请等待后重试，或手动使用创作者中心。", 2)
            if self.scenario == "malformed":
                return b'{"incomplete":', b"Daily update check (fixture)"
            result = self.fixture.get(self.scenario, self.fixture["success"])
        version = "unexpected" if self.scenario == "version-drift" else VERSION
        return json.dumps({"version": version, "result": result}).encode(), b"Daily update check (fixture)"


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def read_fixture(executor, command):
    try:
        stdout, stderr = executor.run(command)
        if len(stdout) > 65536 or len(stderr) > 4096:
            raise ValueError
        if stderr not in (b"", b"Daily update check (fixture)"):
            raise OwnPostError(502, "unexpected_diagnostic", "请检查离线版本，或手动使用创作者中心。")
        document = json.loads(stdout.decode("utf-8"), object_pairs_hook=unique_object)
        if not isinstance(document, dict) or document.keys() != {"version", "result"}:
            raise ValueError
        if document["version"] != VERSION:
            raise OwnPostError(502, "version_drift", "请核对离线版本，或手动使用创作者中心。")
        return document["result"]
    except TimeoutError:
        raise OwnPostError(504, "fixture_timeout", "请重试读取，或手动使用创作者中心。") from None
    except (ValueError, TypeError, RecursionError):
        raise OwnPostError(502, "malformed_output", "请检查离线输出，或手动使用创作者中心。") from None


def normalize(result):
    try:
        window = result["window"]
        start, end = timestamp(window["start"]), timestamp(window["end"])
        if start > end or not isinstance(result["posts"], list) or len(result["posts"]) > 20:
            raise ValueError
        posts = []
        seen = {}
        for row in result["posts"]:
            ident = row["id"]
            if not isinstance(ident, str) or not re.fullmatch(r"[0-9]{1,32}", ident):
                raise ValueError
            published = timestamp(row["published_at"])
            if not start <= published <= end or not isinstance(row["metrics"], dict):
                raise ValueError
            fields = {}
            for name, path in FIELDS.items():
                value = row["metrics"].get(name)
                if value is not None and (type(value) is not int or not 0 <= value <= 2**53 - 1):
                    raise ValueError
                fields[name] = {"value": value, "status": "verified" if value is not None else "unavailable",
                                "reason": None if value is not None else "not_provided",
                                "source": "douyin-open-cli", "source_path": path}
            post = {"post_id": ident, "published_at": published, "fields": fields}
            if ident in seen and seen[ident] != post:
                raise ValueError
            if ident not in seen:
                seen[ident] = post
                posts.append(post)
        return {"window": {"start": start, "end": end}, "posts": posts,
                "state": "empty" if not posts else "partial" if any(
                    field["status"] == "unavailable" for post in posts for field in post["fields"].values()
                ) else "success"}
    except (TypeError, KeyError, AttributeError, ValueError):
        raise OwnPostError(502, "malformed_output", "请检查离线输出，或手动使用创作者中心。") from None


def receipt(snapshot):
    return {"binding": snapshot["binding"], "snapshot_sha256": digest(snapshot),
            "site": snapshot["site"], "source": "douyin-open-cli", "simulated": True,
            "cli_version": snapshot["cli_version"], "captured_at": snapshot["captured_at"],
            "window": snapshot["window"], "reviewer_disposition": "pending_review",
            "posts": [{"post_id": post["post_id"], "fields": {
                name: {key: field[key] for key in ("status", "reason", "source", "source_path")}
                for name, field in post["fields"].items()}} for post in snapshot["posts"]]}


class Review:
    def __init__(self, app, fixture):
        self.app = app
        self.profile_ref = digest(str(app.root))
        self.executor = FixtureExecutor(fixture)
        self.qr = None
        self.qr_states = {}
        self.in_flight = None
        self.aliases = set()
        self.operations = {}
        self.last_read = {}
        self.retry_at = 0

    def capability(self):
        return {"enabled": True, "mode": "fixture", "tool_id": TOOL, "site": "CN",
                "account_ref": ACCOUNT, "profile_ref": self.profile_ref}

    def binding(self, task, revision):
        return {"profile_ref": self.profile_ref, "account_ref": ACCOUNT,
                "task_id": task["id"], "revision": revision}

    def task(self, ident):
        task = self.app.task(ident)
        if task.get("source", {}).get("tool_id") != TOOL:
            raise OwnPostError(404, "missing_task", "当前本机工作区没有此复盘。")
        if task.get("source") != {"tool_id": TOOL, "profile_ref": self.profile_ref, "account_ref": ACCOUNT}:
            raise mismatch()
        return task

    def create(self, payload):
        require_keys(payload, "tool_id", "site", "request_id", "input")
        require_keys(payload["input"], "account_ref")
        request_id = payload["request_id"]
        if (payload["tool_id"] != TOOL or payload["site"] != "CN" or payload["input"]["account_ref"] != ACCOUNT
                or not isinstance(request_id, str) or not ID.fullmatch(request_id)):
            raise invalid()
        with self.app.gate:
            for existing in self.app.store.values():
                if existing.get("source", {}).get("tool_id") == TOOL and existing.get("request_id") == request_id:
                    return self.app.serialize(self.task(existing["id"]))
            task = {"id": uuid4().hex, "kind": "role_tool", "site": "CN",
                    "title": "复盘近期抖音作品", "status": "ready", "created_at": now(),
                    "request_id": request_id,
                    "source": {"tool_id": TOOL, "profile_ref": self.profile_ref, "account_ref": ACCOUNT},
                    "own_post_evidence": [], "own_post_draft": {"revision": 0, "notes": ""}}
            (self.app.tasks_dir / task["id"]).mkdir()
            self.app.save_task(task)
            self.app.store[task["id"]] = task
            return self.app.serialize(task)

    def verified(self, task, revision, sha):
        try:
            records = task["own_post_evidence"]
            if type(revision) is not int or not 1 <= revision <= len(records):
                raise ValueError
            packet = records[revision - 1]
            snapshot = packet["snapshot"]
            expected = receipt(snapshot)
            if (set(packet) != {"snapshot", "receipt"} or snapshot["binding"] != self.binding(task, revision)
                    or not isinstance(sha, str) or not DIGEST.fullmatch(sha)
                    or expected["snapshot_sha256"] != sha or expected != packet["receipt"]):
                raise ValueError
            return packet
        except (KeyError, IndexError, AttributeError, TypeError, ValueError, RecursionError):
            raise mismatch() from None

    def summary(self, task):
        ident = task["id"]
        last = self.last_read.get(ident)
        latest = None
        records = task["own_post_evidence"]
        if records:
            try:
                latest = self.verified(task, len(records), records[-1]["receipt"]["snapshot_sha256"])["receipt"]
            except (KeyError, TypeError):
                raise mismatch() from None
        return {"task_id": ident, "account_ref": ACCOUNT, "profile_ref": self.profile_ref,
                "draft": task["own_post_draft"], "latest_receipt": latest,
                "stale": latest is not None and (not self.executor.authorized or not last
                                                  or last.get("state") != "completed"),
                "authorization": "authorized" if self.executor.authorized else "required",
                "operation": {"state": "running", "operation_id": self.in_flight[1]}
                if self.in_flight and self.in_flight[0] == ident else last,
                "qr_state": self.qr_states.get(ident), "manual_fallback": FALLBACK}

    def identity(self):
        identity = read_fixture(self.executor, ("identity",))
        if not isinstance(identity, dict) or identity.keys() != {"account_ref", "state"}:
            raise OwnPostError(502, "malformed_output", "无法核对合成账户。")
        if identity["state"] in ("revoked", "missing"):
            self.executor.authorized = False
            code = "authorization_revoked" if identity["state"] == "revoked" else "authorization_required"
            raise OwnPostError(403, code, "请重新授权，或手动使用创作者中心。")
        if identity["state"] != "authorized" or identity["account_ref"] != ACCOUNT:
            self.executor.authorized = False
            raise OwnPostError(403, "account_mismatch", "账户不一致，请手动使用创作者中心。")

    def refresh(self, task, payload):
        require_keys(payload, "request_id")
        ident, request_id = task["id"], payload["request_id"]
        if not isinstance(request_id, str) or not ID.fullmatch(request_id):
            raise invalid()
        key = (ident, request_id)
        with self.app.gate:
            if key in self.operations:
                result = self.operations[key]
                if isinstance(result, OwnPostError):
                    raise result
                return result, 200
            if self.in_flight:
                if self.in_flight[0] != ident or (len(self.aliases) >= 64 and key not in self.aliases):
                    raise OwnPostError(409, "account_busy", "请等待当前账户的读取完成。")
                self.aliases.add(key)
                return {"state": "running", "operation_id": self.in_flight[1]}, 202
            if monotonic() < self.retry_at:
                raise OwnPostError(429, "rate_limited", "请等待后重试，或手动使用创作者中心。", 2)
            if self.qr:
                raise OwnPostError(409, "qr_active", "请先完成或取消扫码。")
            self.in_flight = key
        stored = None
        try:
            self.identity()
            data = normalize(read_fixture(self.executor, ("posts", "list")))
            with self.app.gate:
                task = self.task(ident)
                revision = len(task["own_post_evidence"]) + 1
                snapshot = {**data, "binding": self.binding(task, revision), "site": "CN/Douyin",
                            "captured_at": now(), "cli_version": VERSION, "simulated": True}
                packet = {"snapshot": snapshot, "receipt": receipt(snapshot)}
                updated = {**task, "own_post_evidence": [*task["own_post_evidence"], packet]}
                self.app.save_task(updated)
                self.app.store[ident] = updated
                stored = {"state": "completed", "operation_id": request_id, "receipt": packet["receipt"]}
            return stored, 200
        except OwnPostError as error:
            stored = OwnPostError(error.status, error.code, str(error), error.retry_after)
            raise
        except OSError:
            stored = OwnPostError(500, "evidence_save_failed", "本机快照保存失败，请检查磁盘后重试。")
            raise stored from None
        finally:
            with self.app.gate:
                if stored is not None:
                    for alias in self.aliases | {key}:
                        if len(self.operations) >= 256:
                            self.operations.pop(next(iter(self.operations)))
                        self.operations[alias] = stored
                    self.last_read[ident] = stored if isinstance(stored, dict) else {
                        "state": "failed", "operation_id": request_id, "error_code": stored.code}
                    if isinstance(stored, OwnPostError) and stored.retry_after:
                        self.retry_at = monotonic() + stored.retry_after
                self.aliases.clear()
                self.in_flight = None

    def clear_qr(self, state, token):
        with self.app.gate:
            if self.qr and self.qr["token"] == token:
                self.qr_states[self.qr["task_id"]] = state
                self.qr["timer"].cancel()
                self.qr = None

    def active_qr(self, ident, token):
        if (not self.qr or self.qr["task_id"] != ident or not isinstance(token, str)
                or not re.fullmatch(r"[0-9a-f]{64}", token) or not compare_digest(self.qr["token"], token)):
            raise OwnPostError(404, "qr_unavailable", "此复盘没有可用的扫码图片。")
        if monotonic() >= self.qr["expiry"]:
            self.clear_qr("expired", token)
            raise OwnPostError(410, "qr_expired", "二维码已过期，请重新扫码。")
        return self.qr

    def route(self, ident, action, read_payload=None, token=None):
        if action not in GET_ACTIONS and action not in POST_ACTIONS:
            raise OwnPostError(404, "not_found", "找不到对应的本机功能。")
        if action not in (GET_ACTIONS if read_payload is None else POST_ACTIONS):
            raise OwnPostError(405, "method_not_allowed", "请在工作台使用此功能。")
        payload = read_payload() if read_payload is not None else None
        if action == "refresh":
            with self.app.gate:
                task = self.task(ident)
            return self.refresh(task, payload)
        with self.app.gate:
            task = self.task(ident)
            if action is None:
                return self.summary(task), 200
            if action == "qr-image":
                return self.active_qr(ident, token)["image"], 200
            if action in ("evidence", "handoff"):
                require_keys(payload, "profile_ref", "account_ref", "revision", "snapshot_sha256")
                if (payload["profile_ref"], payload["account_ref"]) != (self.profile_ref, ACCOUNT):
                    raise mismatch()
                packet = self.verified(task, payload["revision"], payload["snapshot_sha256"])
                if action == "handoff":
                    return {"role": "douyin-video-director", "state": "prepared", "receipt": packet["receipt"],
                            "manual_fallback": FALLBACK}, 200
                return packet, 200
            if action == "draft":
                require_keys(payload, "revision", "notes")
                revision = payload["revision"]
                if type(revision) is not int or revision < 0 or not isinstance(payload["notes"], str):
                    raise invalid()
                draft = task["own_post_draft"]
                try:
                    if len(payload["notes"].encode("utf-8")) > 4096:
                        raise invalid()
                except UnicodeError:
                    raise invalid() from None
                if payload["notes"] == draft["notes"] and revision in (
                        draft["revision"], draft["revision"] - 1):
                    return draft, 200
                if revision != draft["revision"]:
                    raise OwnPostError(409, "draft_conflict", "请保留当前笔记并重新加载已保存版本。")
                draft = {"revision": draft["revision"] + 1, "notes": payload["notes"]}
                updated = {**task, "own_post_draft": draft}
                self.app.save_task(updated)
                self.app.store[ident] = updated
                return draft, 200
            if action == "qr-begin":
                require_keys(payload)
                if self.in_flight or self.qr:
                    raise OwnPostError(409, "account_busy", "请先完成本账户的读取或扫码。")
                if self.executor.authorized:
                    raise OwnPostError(409, "already_authorized", "当前合成账户已经授权。")
                if read_fixture(self.executor, ("auth", "begin")) != {"state": "pending"}:
                    raise OwnPostError(502, "malformed_output", "无法核对合成扫码状态。")
                token = token_hex(32)
                timer = Timer(30, self.clear_qr, args=("expired", token))
                timer.daemon = True
                self.qr = {"token": token, "task_id": ident, "expiry": monotonic() + 30,
                           "retry": monotonic() + 1, "timer": timer, "image": PNG}
                self.qr_states[ident] = "pending"
                timer.start()
                return {"state": "pending", "qr_session": token, "expires_in_seconds": 30,
                        "retry_after_seconds": 1, "qr_image_path": f"/api/tasks/{ident}/own-post/qr-image"}, 202
            if action == "qr-cancel":
                self.active_qr(ident, token)
                require_keys(payload)
                self.clear_qr("cancelled", token)
                return {"state": "cancelled"}, 200
            require_keys(payload, "owner_confirmed")
            confirmed = payload["owner_confirmed"]
            if type(confirmed) is not bool:
                raise invalid()
            qr = self.active_qr(ident, token)
            if not confirmed or monotonic() < qr["retry"]:
                return {"state": "pending", "retry_after_seconds": 1}, 202
            try:
                result = read_fixture(self.executor, ("auth", "complete"))
                if result != {"state": "completed"}:
                    raise OwnPostError(502, "malformed_output", "无法核对合成授权。")
            except OwnPostError:
                self.clear_qr("cancelled", token)
                raise
            self.executor.authorized = True
            self.clear_qr("completed", token)
            return {"state": "completed"}, 200

    def close(self):
        with self.app.gate:
            if self.qr:
                self.clear_qr("cancelled", self.qr["token"])



def guard_offline(event, args):
    if event in {"subprocess.Popen", "os.system", "os.startfile"}:
        raise PermissionError("Own-post fixtures cannot launch processes.")
    if event == "socket.getaddrinfo" and args[0] not in (None, "localhost", "127.0.0.1", "::1"):
        raise PermissionError("Own-post fixtures require loopback.")
    if event == "socket.connect" and (not isinstance(args[1], tuple) or args[1][0] not in ("127.0.0.1", "::1")):
        raise PermissionError("Own-post fixtures require loopback.")
