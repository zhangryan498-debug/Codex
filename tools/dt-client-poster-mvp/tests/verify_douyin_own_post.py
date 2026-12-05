"""§5 offline matrix using the workbench HTTP handler and disposable profiles."""
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from io import BytesIO
import json
from pathlib import Path
from select import select
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic
import unittest
from unittest.mock import patch
from uuid import uuid4

from PIL import Image

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))
import douyin_own_post as own
from server import Handler, ThreadingHTTPServer, Workbench, atomic_write, read_json

COUNTS = {"loopback": 0, "blocked_external": 0, "blocked_process": 0, "external": 0, "process": 0}


def audit(event, args):
    try:
        own.guard_offline(event, args)
    except PermissionError:
        COUNTS["blocked_external" if event.startswith("socket.") else "blocked_process"] += 1
        raise
    if event == "socket.connect":
        COUNTS["loopback" if args[1][0] == "127.0.0.1" else "external"] += 1
    if event == "subprocess.Popen":
        COUNTS["process"] += 1


class Matrix(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="dt-own-post-")
        self.addCleanup(temp.cleanup)
        self.profile = Path(temp.name) / (own.PREFIX + "matrix")
        self.profile.mkdir()
        self.http = None
        self.start()
        self.addCleanup(self.stop)

    def start(self, enabled=True):
        self.app = Workbench(self.profile, APP.parents[1], APP, None, douyin_own_post_fixture=enabled)
        self.review = self.app.own_post
        self.executor = self.review.executor if enabled else None
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.http.workbench = self.app
        self.worker = Thread(target=self.http.serve_forever, kwargs={"poll_interval": .01})
        self.worker.start()

    def stop(self):
        if self.http:
            self.http.shutdown()
            self.worker.join()
            self.http.server_close()
            self.http = None
            if self.review:
                self.review.close()
            self.app.executor.shutdown()

    def request(self, path, body=None, token=None, origin=None):
        headers = {}
        if token is not None:
            headers["X-DT-Own-Post-Session"] = token
        if origin is not None:
            headers["Origin"] = origin
        if body is not None:
            headers.update({"X-DT-Local": "1", "Content-Type": "application/json"})
        connection = HTTPConnection("127.0.0.1", self.http.server_port, timeout=4)
        try:
            wire = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
            if wire is not None and len(wire) > own.MAX_BODY:
                headers["Content-Length"] = str(len(wire))
                wire = ""
            connection.request("GET" if body is None else "POST", path, wire, headers)
            response = connection.getresponse()
            raw = response.read()
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            return response.status, json.loads(raw) if response.getheader("Content-Type").startswith("application/json") else raw
        finally:
            connection.close()

    def error(self, response, status, code, message=None):
        self.assertEqual(response[0], status, response)
        self.assertEqual(response[1]["error"]["code"], code, response)
        if message is not None:
            self.assertEqual(response[1]["error"]["message"], message)

    def create_payload(self, request_id=None):
        return {"tool_id": own.TOOL, "site": "CN", "request_id": request_id or uuid4().hex,
                "input": {"account_ref": own.ACCOUNT}}

    def create(self, request_id=None):
        status, data = self.request("/api/tasks/role", self.create_payload(request_id))
        self.assertEqual(status, 202, data)
        return f"/api/tasks/{data['task']['id']}/own-post"

    def begin(self, path):
        status, data = self.request(path + "/qr-begin", {})
        self.assertEqual(status, 202, data)
        return data

    def authorize(self, path):
        qr = self.begin(path)
        self.review.qr["retry"] = monotonic() - 1
        self.assertEqual(self.request(path + "/qr-complete", {"owner_confirmed": True}, qr["qr_session"]),
                         (200, {"state": "completed"}))
        return qr

    def refresh(self, path, request_id=None):
        return self.request(path + "/refresh", {"request_id": request_id or uuid4().hex})

    def ready(self, path, scenario="success"):
        self.executor.scenario = scenario
        status, data = self.refresh(path)
        self.assertEqual(status, 200, data)
        return data["receipt"]

    def pin(self, receipt):
        return {k: v for k, v in receipt["binding"].items() if k != "task_id"} | {
            "snapshot_sha256": receipt["snapshot_sha256"]}

    def test_gate_allowlist_audit(self):
        path = self.create()
        not_found = "找不到对应的本机功能。"
        self.assertEqual(self.request("/api/session")[1]["douyin_own_post"], self.review.capability())
        self.error(self.request(path + "/publish", {}), 404, "not_found", not_found)
        self.error(self.request("/api/tasks/poster", {}), 404, "not_found", not_found)
        self.error(self.request(path + "/refresh", {"request_id": uuid4().hex, "mode": "live"}), 400,
                   "invalid_own_post_request")
        self.error(self.request(path + "/refresh", {"request_id": "x" * 9000}), 400, "invalid_payload")
        self.error(self.request(path, origin="https://outside.invalid"), 403, "invalid_origin")
        with self.assertRaises(own.OwnPostError):
            self.executor.run(("posts", "publish"))
        self.assertEqual((sum(self.executor.calls.values()), self.executor.rejected), (0, 1))
        for event, args in (("socket.getaddrinfo", ("outside.invalid",)),
                            ("socket.connect", (None, ("192.0.2.1", 443))),
                            ("subprocess.Popen", ("live-cli",))):
            with self.assertRaises(PermissionError):
                sys.audit(event, *args)
        self.stop()
        self.start(False)
        self.assertNotIn("douyin_own_post", self.request("/api/session")[1])
        task_paths = set(self.app.tasks_dir.iterdir())
        self.error(self.request("/api/tasks/role", self.create_payload()), 400, "invalid_role_tool")
        self.assertEqual(self.request("/api/tasks"), (200, {"tasks": []}))
        self.assertEqual(set(self.app.tasks_dir.iterdir()), task_paths)
        self.error(self.request(path), 404, "not_found", not_found)
        self.error(self.request(path + "/refresh", {}), 404, "not_found", not_found)

    def test_create_rejects_invalid_tool_before_deduplication_or_persistence(self):
        request_id = uuid4().hex
        path = self.create(request_id)
        ident = path.split("/")[3]
        task_file = self.app.tasks_dir / ident / "task.json"
        stored = task_file.read_bytes()
        for tool_id in ("other-role-tool", 1, None):
            for payload in (self.create_payload(request_id), self.create_payload()):
                with self.subTest(tool_id=tool_id, known=payload["request_id"] == request_id):
                    self.error(self.request("/api/tasks/role", {**payload, "tool_id": tool_id}),
                               400, "invalid_own_post_request")
        self.assertEqual(list(self.app.store), [ident])
        self.assertEqual(list(self.app.tasks_dir.iterdir()), [task_file.parent])
        self.assertEqual(task_file.read_bytes(), stored)

    def test_route_suffix_and_method_errors(self):
        path = self.create()
        for suffix in ("/unknown", "/unknown/nested"):
            self.error(self.request(path + suffix), 404, "not_found")
            self.error(self.request(path + suffix, {}), 404, "not_found")
        for suffix in ("", "/qr-image"):
            self.error(self.request(path + suffix, {}), 405, "method_not_allowed")
        for suffix in ("/draft", "/qr-begin", "/qr-complete", "/qr-cancel", "/refresh", "/evidence", "/handoff"):
            self.error(self.request(path + suffix), 405, "method_not_allowed")
        self.assertEqual(sum(self.executor.calls.values()), 0)

    def test_rejected_post_bodies_over_http(self):
        path = self.create()
        task_file = self.app.tasks_dir / path.split("/")[3] / "task.json"
        stored = task_file.read_bytes()
        tasks = set(self.app.tasks_dir.iterdir())
        cases = ((path + "/unknown", 404, "not_found"),
                 ("/api/tasks/poster", 404, "not_found"),
                 (path, 405, "method_not_allowed"),
                 (path + "/qr-image", 405, "method_not_allowed"))
        for target, status, code in cases:
            for body in (b'{"ordinary":true}', b"!" * own.MAX_BODY):
                with self.subTest(target=target, length=len(body)):
                    self.error(self.framed_post(target, str(len(body)), body, split=True), status, code)
        self.assertEqual(set(self.app.tasks_dir.iterdir()), tasks)
        self.assertEqual(task_file.read_bytes(), stored)
        self.assertEqual((sum(self.executor.calls.values()), self.executor.rejected), (0, 0))

    def test_bad_post_framing_leaves_fixture_responsive(self):
        path = self.create()
        for length, body in (("invalid", b""), (str(own.MAX_BODY + 1), b""), ("32", b"{}")):
            with self.subTest(length=length):
                self.error(self.framed_post(path + "/draft", length, body), 400, "invalid_payload")
                self.assertEqual(self.request(path)[0], 200)
        self.error(self.framed_post(path + "/unknown", "32", b"{}"), 404, "not_found")
        draft = {"revision": 0, "notes": "fixture control"}
        self.assertEqual(self.request(path + "/draft", draft), (200, {**draft, "revision": 1}))
        self.assertEqual((sum(self.executor.calls.values()), self.executor.rejected), (0, 0))

    def framed_post(self, path, length, body, *, split=False):
        connection = HTTPConnection("127.0.0.1", self.http.server_port, timeout=4)
        try:
            connection.putrequest("POST", path)
            connection.putheader("X-DT-Local", "1")
            connection.putheader("Content-Type", "application/json")
            connection.putheader("Content-Length", length)
            if split:
                connection.endheaders()
                self.assertFalse(select([connection.sock], [], [], 0.25)[0],
                                 "server responded before the framed body arrived")
                connection.send(body)
            else:
                connection.endheaders(body)
            response = connection.getresponse()
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def test_qr_begin_rejects_mismatched_result(self):
        path = self.create()
        output = json.dumps({"version": own.VERSION, "result": {"state": "completed"}}).encode()
        with patch.object(self.executor, "run", return_value=(output, b"")) as run, \
                patch.object(own, "token_hex") as token, patch.object(own, "Timer") as timer:
            self.error(self.request(path + "/qr-begin", {}), 502, "malformed_output")
            run.assert_called_once_with(("auth", "begin"))
            token.assert_not_called()
            timer.assert_not_called()
        self.assertIsNone(self.review.qr)
        self.assertEqual(self.review.qr_states, {})
        summary = self.request(path)[1]
        self.assertEqual((summary["authorization"], summary["qr_state"]), ("required", None))
        self.error(self.request(path + "/qr-image", token="0" * 64), 404, "qr_unavailable")
        self.assertFalse(list(self.profile.rglob("*.png")))

    def test_success_notice_empty_partial_and_ids(self):
        path = self.create()
        self.authorize(path)
        scenarios = {"success": ("success", 1), "empty": ("empty", 0),
                     "partial": ("partial", 1), "duplicate": ("success", 1)}
        for scenario, (state, count) in scenarios.items():
            with self.subTest(scenario=scenario):
                receipt = self.ready(path, scenario)
                status, packet = self.request(path + "/evidence", self.pin(receipt))
                self.assertEqual(status, 200)
                snapshot = packet["snapshot"]
                self.assertEqual((snapshot["state"], len(snapshot["posts"])), (state, count))
                if count:
                    self.assertEqual(snapshot["posts"][0]["post_id"], "90071992547409931")
                if state == "partial":
                    fields = snapshot["posts"][0]["fields"]
                    self.assertEqual(fields["likes"]["value"], 0)
                    self.assertEqual((fields["views"]["status"], fields["views"]["value"]), ("unavailable", None))
        self.executor.scenario = "conflict"
        self.error(self.refresh(path), 502, "malformed_output")
        self.assertEqual(self.executor.calls[("identity",)], 5)
        self.assertEqual(self.executor.calls[("posts", "list")], 5)
        disk = b"".join(p.read_bytes() for p in self.profile.rglob("*.json"))
        for sentinel in (b"DROP_RAW_SENTINEL", b"Daily update", b"qr_session", b"fixture stderr"):
            self.assertNotIn(sentinel, disk)

    def test_single_flight(self):
        create_id = uuid4().hex
        path = self.create(create_id)
        self.assertEqual(self.create(create_id), path)
        other = self.create()
        self.authorize(path)
        self.executor.scenario = "slow"
        first, second = uuid4().hex, uuid4().hex
        with ThreadPoolExecutor(1) as worker:
            pending = worker.submit(self.refresh, path, first)
            try:
                self.assertTrue(self.executor.started.wait(2))
                running = (202, {"state": "running", "operation_id": first})
                self.assertEqual(self.refresh(path, first), running)
                self.assertEqual(self.refresh(path, second), running)
                busy = "请等待当前账户的读取完成。"
                self.error(self.refresh(other), 409, "account_busy", busy)
                for _ in range(62):
                    self.assertEqual(self.refresh(path), running)
                self.error(self.refresh(path), 409, "account_busy", busy)
                self.assertEqual(self.refresh(path, second), running)
            finally:
                self.executor.release.set()
            result = pending.result(3)
        self.assertEqual(result[0], 200)
        self.assertEqual(self.refresh(path, second), result)
        self.assertEqual(self.executor.calls[("posts", "list")], 1)

    def test_auth_identity_timeout_rate_schema_and_retention(self):
        path = self.create()
        self.error(self.refresh(path), 403, "authorization_required")
        self.authorize(path)
        good = self.ready(path)
        for scenario, status, code in (("wrong-account", 403, "account_mismatch"), ("revoked", 403, "authorization_revoked"),
                                        ("timeout", 504, "fixture_timeout"), ("malformed", 502, "malformed_output"),
                                        ("version-drift", 502, "version_drift"), ("rate-limit", 429, "rate_limited")):
            with self.subTest(scenario=scenario):
                self.executor.authorized = True
                self.executor.scenario = scenario
                before = self.executor.calls[("posts", "list")]
                response = self.refresh(path)
                self.error(response, status, code)
                self.assertEqual(self.executor.calls[("posts", "list")], before + (status != 403 and scenario != "version-drift"))
                self.assertEqual(response[1]["manual_fallback"], own.FALLBACK)
                summary = self.request(path)[1]
                self.assertTrue(summary["stale"])
                self.assertEqual(summary["latest_receipt"], good)
        self.assertEqual(response[1]["error"]["retry_after_seconds"], 2)
        before = sum(self.executor.calls.values())
        self.error(self.refresh(path), 429, "rate_limited")
        self.assertEqual(sum(self.executor.calls.values()), before)
        self.review.retry_at = monotonic() - 1
        command = self.executor.run

        def unexpected_diagnostic(args):
            stdout, stderr = command(args)
            return stdout, b"unrecognized stderr" if args == ("posts", "list") else stderr

        self.executor.scenario = "success"
        with patch.object(self.executor, "run", side_effect=unexpected_diagnostic):
            self.error(self.refresh(path), 502, "unexpected_diagnostic")
        self.assertEqual(self.request(path)[1]["latest_receipt"], good)
        self.assertEqual(self.ready(path)["binding"]["revision"], 2)

    def test_qr_lifecycle(self):
        path = self.create()
        other = self.create()
        qr = self.begin(path)
        token, image = qr["qr_session"], qr["qr_image_path"]
        self.error(self.request(image), 404, "qr_unavailable")
        self.error(self.request(other + "/qr-image", token=token), 404, "qr_unavailable")
        self.error(self.request(image, token=token, origin="https://outside.invalid"), 403, "invalid_origin")
        code, pixels = self.request(image, token=token)
        self.assertEqual(code, 200)
        with Image.open(BytesIO(pixels)) as png:
            png.verify()
        self.review.qr["retry"] = monotonic() + 30
        for value in ("true", 1, None):
            with self.subTest(owner_confirmed=value):
                self.error(self.request(path + "/qr-complete", {"owner_confirmed": value}, token),
                           400, "invalid_own_post_request")
        for value in (False, True):
            self.assertEqual(self.request(path + "/qr-complete", {"owner_confirmed": value}, token),
                             (202, {"state": "pending", "retry_after_seconds": 1}))
        self.assertEqual(self.executor.calls[("auth", "complete")], 0)
        self.review.qr["expiry"] = monotonic() - 1
        self.error(self.request(image, token=token), 410, "qr_expired")
        self.assertEqual(self.request(path)[1]["qr_state"], "expired")
        token = self.begin(path)["qr_session"]
        self.assertEqual(self.request(path + "/qr-cancel", {}, token), (200, {"state": "cancelled"}))
        self.error(self.request(image, token=token), 404, "qr_unavailable")
        token = self.begin(path)["qr_session"]
        self.stop()
        self.start()
        self.error(self.request(image, token=token), 404, "qr_unavailable")
        token = self.begin(path)["qr_session"]
        self.review.qr["retry"] = monotonic() - 1
        self.executor.scenario = "version-drift"
        completion = {"owner_confirmed": True}
        self.error(self.request(path + "/qr-complete", completion, token), 502, "version_drift")
        summary = self.request(path)[1]
        self.assertEqual((summary["authorization"], summary["qr_state"]), ("required", "cancelled"))
        self.error(self.request(image, token=token), 404, "qr_unavailable")
        self.error(self.request(path + "/qr-complete", completion, token), 404, "qr_unavailable")
        self.executor.scenario = "success"
        self.error(self.refresh(path), 403, "authorization_required")
        self.assertEqual(self.executor.calls[("posts", "list")], 0)
        new_qr = self.authorize(path)
        self.error(self.request(image, token=new_qr["qr_session"]), 404, "qr_unavailable")
        self.assertEqual(self.request(path)[1]["qr_state"], "completed")
        self.assertFalse(list(self.profile.rglob("*.png")))

    def test_restart_binding_tamper_draft_and_director(self):
        path = self.create()
        self.authorize(path)
        first = self.ready(path)
        latest = self.ready(path, "partial")
        other = self.create()
        pin = self.pin(first)
        self.error(self.request(other + "/evidence", pin), 409, "evidence_mismatch")
        for key, value in (("profile_ref", "other"), ("account_ref", "other"), ("revision", 2),
                           ("snapshot_sha256", "0" * 64)):
            self.error(self.request(path + "/evidence", {**pin, key: value}), 409, "evidence_mismatch")
        draft_path = path + "/draft"
        for notes in ("", "changed"):
            self.error(self.request(draft_path, {"revision": -1, "notes": notes}),
                       400, "invalid_own_post_request")
        notes = "\u00e9" * 2048
        self.error(self.request(draft_path, {"revision": 0, "notes": notes + "x"}),
                   400, "invalid_own_post_request")
        task_file = self.app.tasks_dir / first["binding"]["task_id"] / "task.json"
        self.assertEqual(read_json(task_file)["own_post_draft"], {"revision": 0, "notes": ""})
        draft = {"revision": 0, "notes": notes}
        expected = {"revision": 1, "notes": notes}
        self.assertEqual(self.request(path + "/draft", draft), (200, expected))
        self.assertEqual(self.request(path + "/draft", draft), (200, expected))
        self.error(self.request(path + "/draft", {**draft, "notes": "stale tab"}), 409, "draft_conflict")
        self.executor.scenario = "timeout"
        self.error(self.refresh(path), 504, "fixture_timeout")
        self.request("/api/tasks")
        self.assertEqual(self.request(path)[1]["draft"], expected)
        self.stop()
        self.start()
        summary = self.request(path)[1]
        self.assertEqual((summary["latest_receipt"], summary["stale"], summary["draft"]), (latest, True, expected))
        self.assertEqual(self.request(path + "/evidence", pin)[1]["receipt"], first)
        handoff = self.request(path + "/handoff", pin)[1]
        self.assertEqual((handoff["role"], handoff["state"], handoff["receipt"]),
                         ("douyin-video-director", "prepared", first))
        self.assertFalse(handoff["manual_fallback"]["automatic"])
        self.stop()
        file = self.profile / "tasks" / first["binding"]["task_id"] / "task.json"
        stored = read_json(file)
        stored["own_post_evidence"][0]["snapshot"]["posts"][0]["fields"]["likes"]["value"] = 10
        atomic_write(file, stored)
        self.start()
        for action in ("evidence", "handoff"):
            self.error(self.request(path + "/" + action, pin), 409, "evidence_mismatch")


if __name__ == "__main__":
    sys.addaudithook(audit)
    result = unittest.main(verbosity=2, exit=False).result
    print("OFFLINE AUDIT", json.dumps(COUNTS, sort_keys=True), flush=True)
    sys.exit(not result.wasSuccessful() or COUNTS["external"] or COUNTS["process"])
