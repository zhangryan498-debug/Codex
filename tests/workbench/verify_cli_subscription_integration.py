"""Isolated workbench CLI task integration. No installed CLI or external connection."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, RLock, Thread
from time import monotonic
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/dt-client-poster-mvp"))
import local_cli_subscription as adapter
import provider_model_workspace as workspace
from local_cli_subscription import CLIError, ProbeResult, language_stdin
from provider_task_routes import TaskModelError, TaskModelOperations, task_binding
from provider_task_state import OperationSpec, OperationStore
from prototype_models import WorkspaceError
from server import APIError, Handler


TASK_ID = "1" * 32
MODEL = "synthetic-model"
VERSION = "99.0.0"
ASSET = "a" * 64
CANDIDATE = {"title": "Sample", "subtitle": "Plain sample item"}
TASK = {"id": TASK_ID, "source": {"kind": "local_upload", "sha256": ASSET, "image": "unapproved-media"},
        "site": "CN", "title": "Sample item", "facts": "A plain item."}
MODELS = "/api/model-workspace"
OPERATIONS = f"/api/tasks/{TASK_ID}/provider-operations"
OPENER = build_opener(ProxyHandler({}))
APPROVAL = {"approved": True}
RECEIPT_FIELDS = {"id", "purpose", "state", "account_id", "model_id", "task_version", "revision",
                  "job_id", "error", "fixture"}
CLI_RECEIPT_FIELDS = RECEIPT_FIELDS | {"submission_may_have_started"}


def restrict_network(event, args):
    if event == "socket.getaddrinfo" and args[0] not in ("127.0.0.1", "localhost"):
        raise PermissionError("Synthetic loopback only")
    if event == "socket.connect" and (not isinstance(args[1], tuple) or args[1][0] != "127.0.0.1"):
        raise PermissionError("Synthetic loopback only")


sys.addaudithook(restrict_network)


@contextmanager
def harness(profile, runner, state="session_confirmed", *, probe=None, fixture_compatibility=True):
    def lookup(task_id):
        if task_id != TASK_ID:
            raise APIError(404, "missing_task", "当前本机工作区没有此任务。")
        return TASK

    assert "customer-profiles" not in profile.parts
    models = workspace.ProviderModelWorkspace(profile)
    installations = profile / "synthetic-installations"
    installations.mkdir(exist_ok=True)
    for method in workspace.CLI_METHODS:
        (installations / f"{method}.exe").write_bytes(b"synthetic placeholder")
    models.cli_roots = (installations,)
    models.cli_node = None
    service = TaskModelOperations(profile, models, lookup, RLock())
    with ExitStack() as stack:
        detect = stack.enter_context(patch.object(models.cli_probe, "detect", wraps=models.cli_probe.detect))
        if fixture_compatibility:
            stack.enter_context(patch.object(adapter, "probe_installation",
                                             side_effect=probe or (lambda *_: ProbeResult(True, VERSION, state))))
            stack.enter_context(patch.object(workspace, "version_supported",
                                             side_effect=lambda method, value: value == VERSION))
        run = stack.enter_context(patch.object(workspace, "run_language_task", side_effect=runner))
        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as http:
            assert http.server_port != 8788
            http.workbench = SimpleNamespace(customer_models=models, model_workspace=None,
                                             own_post=None,
                                             provider_tasks=service, fresh_foreground=True)
            worker = Thread(target=http.serve_forever, daemon=True)
            worker.start()
            try:
                yield f"http://127.0.0.1:{http.server_port}", models, service, run, detect
            finally:
                http.shutdown()
                models.close()
                service.wait_for_cli_workers()
                worker.join()


def http(origin, route, payload=None, *, with_origin=True):
    headers = {'Content-Type': 'application/json', 'Sec-Fetch-Site': 'same-origin', 'X-DT-Local': '1'}
    if with_origin:
        headers["Origin"] = origin
    if payload is not None and not isinstance(payload, bytes):
        payload = json.dumps(payload).encode()
    req = Request(origin + route, data=payload, headers=headers)
    try:
        response = OPENER.open(req, timeout=10)
    except HTTPError as error:
        response = error
    with response:
        return response.status, json.load(response)


def configure(origin, method):
    status, body = http(origin, MODELS + "/open", {"provider": workspace.CLI_PROVIDER, "method": method})
    assert status == 200, body
    account_id = body["accounts"][-1]["id"]
    pick = {"purpose": "language", "account_id": account_id, "model_id": MODEL}
    for action, payload in (("manual", pick), ("assign", pick), ("cli-detect", {"account_id": account_id})):
        status, body = http(origin, MODELS + "/" + action, payload)
        assert status == 200, body
    return body["assignments"]["language"]


def start_body(pick):
    version, revision = task_binding(TASK)
    return {"approved": True, "purpose": "language", "account_id": pick["account_id"], "model_id": MODEL,
            "prompt": "", "task_version": version, "revision": revision, "cli_revision": pick["cli_revision"],
            "attempt_id": uuid4().hex}


def synthetic_run(method, model_id, payload, selection, *, before_write, **_):
    assert selection.method == method
    text = language_stdin("language", payload)
    assert b"unapproved-media" not in text and b"tool_calls" not in text and b"A plain" in text
    if before_write:
        before_write()
    candidate = json.dumps(CANDIDATE)
    if method == "codex":
        thread, turn = "synthetic-thread", "synthetic-turn"
        events = [
            {"method": "item/completed", "params": {"threadId": thread, "turnId": turn,
                                                   "item": {"type": "agentMessage", "text": candidate}}},
            {"method": "turn/completed", "params": {"threadId": thread, "turn": {"id": turn, "status": "completed"}}},
        ]
        return SimpleNamespace(returncode=0, stdout=b"\n".join(json.dumps(row).encode() for row in events),
                               thread_id=thread, turn_id=turn)
    if method == "claude":
        result = {"type": "result", "subtype": "success", "is_error": False,
                  "result": candidate, "modelUsage": {model_id: {}}}
    else:
        result = {"response": candidate, "stats": {"models": {model_id: {}}}}
    return SimpleNamespace(returncode=0, stdout=json.dumps(result).encode())


def crash_worker(profile):
    def interrupted(*args, before_write, **kwargs):
        before_write()
        print("submitting", flush=True)
        Event().wait(25)
        raise CLIError("interrupted")

    with harness(profile, interrupted) as (origin, *_):
        pick = configure(origin, "claude")
        request = start_body(pick)
        print(json.dumps(request), flush=True)
        status, _ = http(origin, OPERATIONS, request)
        assert status == 202
        Event().wait(25)


class Integration(unittest.TestCase):
    def test_both_execution_states_and_three_adapters(self):
        for method, state in (("codex", "session_confirmed"), ("claude", "login_unknown"),
                              ("gemini", "session_confirmed")):
            with self.subTest(method=method, state=state), TemporaryDirectory() as temp:
                profile = Path(temp)
                with harness(profile, synthetic_run, state) as (origin, models, service, run, detect):
                    pick = configure(origin, method)
                    self.assertEqual(pick["execution"], workspace.CLI_EXECUTION[state])
                    self.assertEqual(detect.call_count, 1)
                    request = start_body(pick)
                    status, response = http(origin, OPERATIONS, request)
                    self.assertEqual(status, 202, response)
                    service.wait_for_cli_workers()
                    receipt = http(origin, OPERATIONS)[1]["operations"][0]
                    self.assertEqual(receipt["state"], "succeeded", receipt)
                    self.assertTrue(receipt["submission_may_have_started"])
                    self.assertEqual(http(origin, receipt["output_href"]), (200, CANDIDATE))
                    self.assertEqual(http(origin, OPERATIONS, request)[1]["operation"], receipt)
                    self.assertEqual(run.call_count, 1)
                    saved = json.loads(models.path.read_text(encoding="utf-8"))
                    self.assertEqual(set(saved["accounts"][0]), {"id", "label", "method", "provider", "manual"})
                    self.assertEqual(saved["accounts"][0]["manual"], {MODEL: ["language"]})

    def test_same_version_replacement_during_probe_invalidates_session(self):
        replace_installation = False

        def probe(method, argv, private_dir):
            if replace_installation:
                Path(argv[0]).write_bytes(b"different executable, identical version")
            return ProbeResult(True, VERSION, "session_confirmed")

        with TemporaryDirectory() as temp, harness(Path(temp), synthetic_run, probe=probe) as (
                origin, _, service, run, _):
            original = configure(origin, "claude")
            self.assertEqual(original["execution"], "cli_session_confirmed")
            replace_installation = True
            status, snapshot = http(origin, MODELS + "/cli-detect", {
                "account_id": original["account_id"], "refresh": True,
            })
            self.assertEqual(status, 200)
            current = snapshot["assignments"]["language"]
            self.assertEqual(current["execution"], "not_wired")
            self.assertEqual(snapshot["accounts"][0]["probe"],
                             {"installed": True, "version": VERSION, "state": "error"})
            for pick in (original, current):
                status, error = http(origin, OPERATIONS, start_body(pick))
                self.assertEqual((status, error["error"]["code"]), (400, "selection_changed"))
            run.assert_not_called()
            self.assertEqual(service.db.operations_by_task(TASK_ID), [])

    def test_probe_on_another_identity_is_rejected_if_original_returns(self):
        with TemporaryDirectory() as temp, harness(Path(temp), synthetic_run) as (
                origin, models, service, run, detect):
            original = configure(origin, "claude")
            alternate = Path(temp) / "alternate" / "claude.exe"
            alternate.parent.mkdir()
            alternate.write_bytes(b"alternate installation, identical version")

            def detect_on_alternate(*args, **kwargs):
                with patch.object(adapter, "resolve_installation", return_value=(str(alternate),)):
                    return detect(*args, **kwargs)

            with patch.object(models.cli_probe, "detect", side_effect=detect_on_alternate):
                status, snapshot = http(origin, MODELS + "/cli-detect", {
                    "account_id": original["account_id"], "refresh": True,
                })
            self.assertEqual(status, 200)
            current = snapshot["assignments"]["language"]
            self.assertEqual(current["execution"], "not_wired")
            status, error = http(origin, OPERATIONS, start_body(current))
            self.assertEqual((status, error["error"]["code"]), (400, "selection_changed"))
            run.assert_not_called()
            self.assertEqual(service.db.operations_by_task(TASK_ID), [])

    def test_media_blocked_at_data_route_and_child(self):
        with TemporaryDirectory() as temp, harness(Path(temp), synthetic_run) as (origin, models, service, run, _):
            pick = configure(origin, "claude")
            request = start_body(pick)
            for purpose in ("image", "video"):
                media = {"purpose": purpose, "account_id": pick["account_id"], "model_id": MODEL}
                for action in ("manual", "assign"):
                    status, error = http(origin, MODELS + "/" + action, media)
                    self.assertEqual((status, error["error"]["code"]), (400, "cli_language_only"))
                models.state["assignments"][purpose] = dict(media)
                self.assertIsNone(models.snapshot()["assignments"][purpose])
                status, error = http(origin, OPERATIONS, {**request, "purpose": purpose})
                self.assertEqual((status, error["error"]["code"]), (400, "cli_language_only"))
                with self.assertRaises(WorkspaceError) as raised:
                    models.operation_child(purpose, pick["account_id"], MODEL, continuation=True)
                self.assertEqual(raised.exception.code, "cli_language_only")
            child = models.operation_child("language", pick["account_id"], MODEL, cli_revision=pick["cli_revision"])
            try:
                for purpose in ("image", "video_submit", "video_status"):
                    with self.assertRaisesRegex(CLIError, "^cli_language_only$"):
                        child.operate(purpose, MODEL, {})
            finally:
                child.operation_gate.release()
            self.assertEqual(service.db.operations_by_task(TASK_ID), [])
            run.assert_not_called()

    def test_background_start_returns_pending_and_completes_once(self):
        started, release = Event(), Event()

        def held_run(*args, **kwargs):
            started.set()
            if not release.wait(10):
                raise CLIError("timeout")
            return synthetic_run(*args, **kwargs)

        with TemporaryDirectory() as temp, harness(Path(temp), held_run) as (origin, _, service, run, _):
            request = start_body(configure(origin, "claude"))
            try:
                pending = service.start(TASK_ID, request)
                self.assertTrue(started.wait(5))
                self.assertEqual(pending["state"], "submitting")
                self.assertFalse(pending["submission_may_have_started"])
                self.assertEqual(http(origin, OPERATIONS)[1]["operations"], [pending])
                self.assertEqual(service.start(TASK_ID, request), pending)
            finally:
                release.set()

            service.wait_for_cli_workers()
            receipt, = http(origin, OPERATIONS)[1]["operations"]
            self.assertEqual(receipt["id"], pending["id"])
            self.assertEqual(receipt["state"], "succeeded", receipt)
            self.assertTrue(receipt["submission_may_have_started"])
            self.assertEqual(http(origin, receipt["output_href"]), (200, CANDIDATE))
            self.assertEqual(service.start(TASK_ID, request), receipt)
            run.assert_called_once()

    def test_background_start_rejects_unsupported_version_with_real_gate(self):
        version = SimpleNamespace(returncode=0, stdout=f"{VERSION} (Claude Code)".encode("ascii"))
        with (
            TemporaryDirectory() as temp,
            patch.object(adapter, "run_bounded", return_value=version) as subprocess_run,
            harness(Path(temp), synthetic_run, fixture_compatibility=False) as (origin, _, service, run, _),
        ):
            pick = configure(origin, "claude")
            account, = http(origin, MODELS)[1]["accounts"]
            self.assertEqual(account["probe"], {"installed": True, "version": VERSION, "state": "version_unsupported"})
            self.assertEqual(pick["execution"], "not_wired")
            with self.assertRaises(WorkspaceError) as rejected:
                service.start(TASK_ID, start_body(pick))
            self.assertEqual(rejected.exception.code, "selection_changed")
            subprocess_run.assert_called_once()
            self.assertEqual(subprocess_run.call_args.args[0][-1], "--version")
            run.assert_not_called()
            self.assertEqual(service.db.operations_by_task(TASK_ID), [])

    def test_user_start_stale_confirmation_and_quota_test(self):
        with TemporaryDirectory() as temp, harness(Path(temp), synthetic_run, "login_unknown") as (
                origin, models, service, run, detect):
            pick = configure(origin, "claude")
            request = start_body(pick)
            for invalid in ({"approved": 1}, {"attempt_id": "invalid"}):
                with self.assertRaises(TaskModelError) as background:
                    service.start(TASK_ID, {**request, **invalid})
                self.assertEqual((background.exception.status, background.exception.code), (400, "approval_required"))
            for kwargs in ({}, {"visual_session": True}, {"continuation": True}):
                with self.assertRaises(WorkspaceError) as raised:
                    models.operation_child("language", pick["account_id"], MODEL, **kwargs)
                self.assertEqual(raised.exception.code, "cli_interactive_only")
            self.assertEqual(http(origin, OPERATIONS, request, with_origin=False)[0], 403)
            self.assertEqual(http(origin, OPERATIONS, {**request, "approved": 1})[0], 400)
            self.assertEqual(http(origin, OPERATIONS, {**request, "revision": "0" * 64})[1]["error"]["code"],
                             "task_changed")
            http(origin, MODELS + "/cli-detect", {"account_id": pick["account_id"], "refresh": True})
            self.assertTrue(detect.call_args.kwargs["refresh"])
            self.assertEqual(http(origin, OPERATIONS, request)[1]["error"]["code"], "selection_changed")
            with self.assertRaises(WorkspaceError) as stale:
                service.start(TASK_ID, request)
            self.assertEqual(stale.exception.code, "selection_changed")
            self.assertEqual(service.db.operations_by_task(TASK_ID), [])
            run.assert_not_called()
            pick = http(origin, MODELS)[1]["assignments"]["language"]
            quota = {key: pick[key] for key in ("account_id", "model_id", "cli_revision")}
            self.assertEqual(http(origin, MODELS + "/cli-test", {**quota, "approved": False})[0], 400)
            self.assertEqual(http(origin, MODELS + "/cli-test", {**quota, "approved": True})[0], 200)
            self.assertEqual(run.call_count, 1)
            self.assertIn("Synthetic preview", run.call_args.args[2]["messages"][1]["content"])
            duplicate = http(origin, MODELS + "/cli-test", {**quota, "approved": True})
            self.assertEqual(duplicate[1]["error"]["code"], "cli_test_already_requested")
            self.assertEqual(run.call_count, 1)
            self.assertEqual(service.db.operations_by_task(TASK_ID), [])

    def test_literal_errors_no_draft_and_distinct_retry(self):
        def fail(*args, **kwargs):
            raise CLIError("cli_language_only")

        with TemporaryDirectory() as temp, harness(Path(temp), fail) as (origin, _, service, run, _):
            request = start_body(configure(origin, "gemini"))
            self.assertEqual(http(origin, OPERATIONS, request)[0], 202)
            service.wait_for_cli_workers()
            receipt = http(origin, OPERATIONS)[1]["operations"][0]
            self.assertEqual(receipt["error"], "cli_cli_language_only")
            self.assertEqual(receipt["state"], "failed")
            self.assertFalse(receipt["submission_may_have_started"])
            self.assertNotIn("output_href", receipt)
            self.assertEqual(service.db.lookup(TASK_ID, receipt["id"])["reason_code"], "cli_cli_language_only")
            retry = {**request, "attempt_id": uuid4().hex}
            new_id = http(origin, OPERATIONS, retry)[1]["operation"]["id"]
            service.wait_for_cli_workers()
            self.assertNotEqual(new_id, receipt["id"])
            self.assertEqual(http(origin, OPERATIONS, retry)[1]["operation"]["id"], new_id)
            self.assertEqual(run.call_count, 2)
            self.assertEqual(len(service.db.operations_by_task(TASK_ID)), 2)

    def test_server_restart_recovers_cli_after_disconnect_without_replay(self):
        with TemporaryDirectory() as temp:
            profile = Path(temp)
            env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR") if key in os.environ}
            with subprocess.Popen([sys.executable, "-B", __file__, "--crash-worker", str(profile)],
                                  stdout=subprocess.PIPE, env=env, text=True) as child:
                try:
                    request = json.loads(child.stdout.readline())
                    self.assertEqual(child.stdout.readline().strip(), "submitting")
                finally:
                    child.kill()
                    child.wait(timeout=5)
            stored = OperationStore(profile / "provider-task-operations")
            self.assertEqual(stored.operations_by_task(TASK_ID)[0]["state"], "submitting")
            workspace.ProviderModelWorkspace(profile).path.unlink()
            api = OperationSpec("2" * 32, 1, "b" * 64, "language", "api", MODEL, "c" * 64, ASSET)
            stored.start(api)
            with harness(profile, synthetic_run) as (origin, _, service, run, detect):
                recovered = service.db.operations_by_task(TASK_ID)[0]
                self.assertEqual((recovered["state"], recovered["reason_code"]), ("failed", "cli_interrupted"))
                self.assertEqual(service.db.get(api)["state"], "submitting")
                receipt = http(origin, OPERATIONS)[1]["operations"][0]
                self.assertTrue(receipt["submission_may_have_started"])
                self.assertEqual(set(receipt), CLI_RECEIPT_FIELDS)
                self.assertEqual(http(origin, f"{OPERATIONS}/{receipt['id']}/stop", APPROVAL), (200, receipt))
                self.assertEqual(http(origin, OPERATIONS, request)[1]["operation"]["id"], receipt["id"])
                run.assert_not_called()
                detect.assert_not_called()

    def test_active_stop_waits_for_cleanup_and_wins_against_uncommitted_success(self):
        for return_success in (False, True):
            with self.subTest(return_success=return_success), TemporaryDirectory() as temp:
                started, cleaned_up, both_signalled = Event(), Event(), Event()

                def running(*args, before_write, **kwargs):
                    if return_success:
                        before_write()
                    started.set()
                    if not cleaned_up.wait(10):
                        raise CLIError("timeout")
                    if return_success:
                        return synthetic_run(*args, before_write=None, **kwargs)
                    before_write()
                    raise CLIError("cancelled")

                with harness(Path(temp), running) as (origin, models, service, run, _):
                    status, start = http(origin, OPERATIONS, start_body(configure(origin, "claude")))
                    self.assertEqual(status, 202, start)
                    receipt = start["operation"]
                    self.assertEqual(set(receipt), CLI_RECEIPT_FIELDS)
                    self.assertEqual(receipt["state"], "submitting")
                    self.assertIs(receipt["submission_may_have_started"], False)
                    self.assertTrue(started.wait(5))
                    route = f"{OPERATIONS}/{receipt['id']}/stop"
                    cancel = run.call_args.kwargs["cancel"]
                    original_cancel = cancel.cancel
                    count = 0

                    def signal_cancel():
                        nonlocal count
                        original_cancel()
                        count += 1
                        if count == 2:
                            both_signalled.set()

                    with patch.object(cancel, "cancel", side_effect=signal_cancel) as signal, ThreadPoolExecutor(2) as pool:
                        stops = [pool.submit(http, origin, route, APPROVAL) for _ in range(2)]
                        try:
                            self.assertTrue(both_signalled.wait(5))
                            self.assertTrue(all(not stop.done() for stop in stops))
                            running_receipt = http(origin, OPERATIONS)[1]["operations"][0]
                            self.assertEqual(running_receipt["state"], "submitting")
                            self.assertIs(running_receipt["submission_may_have_started"], return_success)
                            self.assertTrue(models.cli_gates["claude"].locked())
                        finally:
                            cleaned_up.set()
                        finished = {**running_receipt, "state": "failed", "error": "cli_cancelled"}
                        for stop in stops:
                            self.assertEqual(stop.result(timeout=5), (200, finished))
                        self.assertEqual(http(origin, route, APPROVAL), (200, finished))
                        self.assertEqual(signal.call_count, 2)
                    self.assertFalse(models.cli_gates["claude"].locked())
                    self.assertNotIn(receipt["id"], service.active)
                    self.assertEqual(http(origin, OPERATIONS)[1]["operations"], [finished])

    def test_stop_preserves_committed_success_and_output(self):
        with TemporaryDirectory() as temp, harness(Path(temp), synthetic_run) as (origin, _, service, run, _):
            request = start_body(configure(origin, "gemini"))
            status, _ = http(origin, OPERATIONS, request)
            self.assertEqual(status, 202)
            service.wait_for_cli_workers()
            receipt = http(origin, OPERATIONS)[1]["operations"][0]
            self.assertEqual(set(receipt), CLI_RECEIPT_FIELDS | {"sha256", "output_href", "preview"})
            self.assertEqual(receipt["state"], "succeeded")
            self.assertIs(receipt["submission_may_have_started"], True)
            self.assertEqual(receipt["preview"], CANDIDATE["title"] + "\n" + CANDIDATE["subtitle"])
            route = f"{OPERATIONS}/{receipt['id']}/stop"
            for _ in range(2):
                self.assertEqual(http(origin, route, APPROVAL), (200, receipt))
            self.assertEqual(http(origin, receipt["output_href"]), (200, CANDIDATE))
            self.assertEqual(run.call_count, 1)

    def test_stop_rejects_non_cli_without_altering_receipts(self):
        with TemporaryDirectory() as temp, harness(Path(temp), synthetic_run) as (origin, _, service, run, _):
            for purpose in ("language", "image"):
                spec = OperationSpec(TASK_ID, 1, "b" * 64, purpose, "api", MODEL, "c" * 64, ASSET)
                stored, _ = service.db.start(spec)
                result = http(origin, f"{OPERATIONS}/{spec.operation_id}/stop", APPROVAL)
                self.assertEqual(result, (409, {"error": {"code": "not_cli_language_operation",
                    "message": "只有本地命令行订阅的文案任务可以在这里停止，该任务记录保持不变。"}}))
                self.assertEqual(service.db.get(spec), stored)
                service.db.failed(spec, "synthetic_failure")
            for receipt in http(origin, OPERATIONS)[1]["operations"]:
                self.assertEqual(set(receipt), RECEIPT_FIELDS)
            run.assert_not_called()

    def test_inactive_submitting_recovers_on_stop_or_summary(self):
        with TemporaryDirectory() as temp, harness(Path(temp), synthetic_run) as (origin, models, service, run, _):
            with models.cli_gates["claude"]:
                for access, submitted in (("stop", True), ("summary", False)):
                    spec = OperationSpec(TASK_ID, 1, "b" * 64, "language", "disconnected", MODEL,
                                         "c" * 64, ASSET, uuid4().hex)
                    service.db.start(spec)
                    if submitted:
                        service.db.mark_cli_submission(spec)
                    route = f"{OPERATIONS}/{spec.operation_id}/stop"
                    if access == "stop":
                        status, receipt = http(origin, route, APPROVAL)
                    else:
                        status, summary = http(origin, OPERATIONS)
                        receipt = next(row for row in summary["operations"] if row["id"] == spec.operation_id)
                    self.assertEqual(status, 200)
                    self.assertEqual(set(receipt), CLI_RECEIPT_FIELDS)
                    self.assertEqual((receipt["state"], receipt["error"]), ("failed", "cli_interrupted"))
                    self.assertIs(receipt["submission_may_have_started"], submitted)
                    stored = service.db.get(spec)
                    self.assertEqual((stored["state"], stored["reason_code"]), ("failed", "cli_interrupted"))
                    self.assertEqual(http(origin, route, APPROVAL), (200, receipt))
                    self.assertEqual(service.db.get(spec), stored)
                    self.assertTrue(models.cli_gates["claude"].locked())
            run.assert_not_called()

    def test_stop_inherits_request_validation_and_task_binding(self):
        with TemporaryDirectory() as temp, harness(Path(temp), synthetic_run) as (origin, _, service, run, _):
            spec = OperationSpec("2" * 32, 1, "b" * 64, "language", "disconnected", MODEL,
                                 "c" * 64, ASSET, uuid4().hex)
            stored, _ = service.db.start(spec)
            route = f"{OPERATIONS}/{spec.operation_id}/stop"
            for payload in (b"{!", []):
                status, body = http(origin, route, payload)
                self.assertEqual((status, body["error"]["code"]), (400, "invalid_payload"))
            for payload in ({}, {"approved": False}, {"approved": 1}, {"approved": True, "extra": True}):
                status, body = http(origin, route, payload)
                self.assertEqual((status, body["error"]["code"]), (400, "approval_required"))
            for path, payload, expected in (
                (route, None, (405, "method_not_allowed")),
                (route, APPROVAL, (404, "missing_operation")),
                (route.replace(TASK_ID, spec.task_id), APPROVAL, (404, "missing_task")),
                (f"{OPERATIONS}/{'Z' * 64}/stop", APPROVAL, (404, "not_found")),
            ):
                status, body = http(origin, path, payload)
                self.assertEqual((status, body["error"]["code"]), expected)
            self.assertEqual(service.db.get(spec), stored)
            run.assert_not_called()


if __name__ == "__main__":
    if sys.argv[1:2] == ["--crash-worker"]:
        crash_worker(Path(sys.argv[2]))
    else:
        unittest.main(verbosity=2)
