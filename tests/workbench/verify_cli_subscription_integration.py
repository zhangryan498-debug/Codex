"""Isolated workbench CLI task integration. No installed CLI or external connection."""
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
from server import Handler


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


def restrict_network(event, args):
    if event == "socket.getaddrinfo" and args[0] not in ("127.0.0.1", "localhost"):
        raise PermissionError("Synthetic loopback only")
    if event == "socket.connect" and (not isinstance(args[1], tuple) or args[1][0] != "127.0.0.1"):
        raise PermissionError("Synthetic loopback only")


sys.addaudithook(restrict_network)


@contextmanager
def harness(profile, runner, state="session_confirmed", *, probe=None):
    assert "customer-profiles" not in profile.parts
    models = workspace.ProviderModelWorkspace(profile)
    installations = profile / "synthetic-installations"
    installations.mkdir(exist_ok=True)
    for method in workspace.CLI_METHODS:
        (installations / f"{method}.exe").write_bytes(b"synthetic placeholder")
    models.cli_roots = (installations,)
    models.cli_node = None
    service = TaskModelOperations(profile, models, lambda _: TASK, RLock())
    with ExitStack() as stack:
        detect = stack.enter_context(patch.object(models.cli_probe, "detect", wraps=models.cli_probe.detect))
        stack.enter_context(patch.object(adapter, "probe_installation",
                                         side_effect=probe or (lambda *_: ProbeResult(True, VERSION, state))))
        stack.enter_context(patch.object(workspace, "version_supported", side_effect=lambda method, value: value == VERSION))
        run = stack.enter_context(patch.object(workspace, "run_language_task", side_effect=runner))
        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as http:
            assert http.server_port != 8788
            http.workbench = SimpleNamespace(customer_models=models, provider_tasks=service, fresh_foreground=True)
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
    req = Request(origin + route, data=json.dumps(payload).encode() if payload is not None else None, headers=headers)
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

    def test_user_start_stale_confirmation_and_quota_test(self):
        with TemporaryDirectory() as temp, harness(Path(temp), synthetic_run, "login_unknown") as (
                origin, models, service, run, detect):
            pick = configure(origin, "claude")
            request = start_body(pick)
            with self.assertRaises(TaskModelError) as background:
                service.start(TASK_ID, request)
            self.assertEqual(background.exception.code, "cli_interactive_only")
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
                self.assertIn("submission_notice", receipt)
                self.assertNotIn("output_href", receipt)
                self.assertEqual(http(origin, OPERATIONS, request)[1]["operation"]["id"], receipt["id"])
                run.assert_not_called()
                detect.assert_not_called()


if __name__ == "__main__":
    if sys.argv[1:2] == ["--crash-worker"]:
        crash_worker(Path(sys.argv[2]))
    else:
        unittest.main(verbosity=2)
