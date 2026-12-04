"""Exercise synthetic Flow media through the real Workbench HTTP handler."""
from base64 import b64encode
from contextlib import contextmanager
from hashlib import sha256
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic, sleep
import unittest
from uuid import uuid4

from PIL import Image

from run_workbench_tests import bind_qa_port, reserved_ports
from verify_media_task_execution import SyntheticFlow
from provider_google_flow import GoogleFlowAdapter, ImageQuota, VideoQuote
from provider_model_workspace import FLOW_MODELS, TOKEN_PLAN_MEDIA_UNSUPPORTED
from server import Handler, Workbench


PROJECT = Path(__file__).resolve().parents[2]
MODELS = "/api/model-workspace"


def loopback_only(event, args):
    if event == "socket.connect" and (not isinstance(args[1], tuple) or args[1][0] != "127.0.0.1"):
        raise PermissionError("Synthetic loopback only")
    if event == "subprocess.Popen":
        raise PermissionError("Synthetic Flow runs in process")


@contextmanager
def workbench(profile, flow=None):
    profile.mkdir(exist_ok=True)
    adapter = GoogleFlowAdapter(flow, None, lambda: flow.now) if flow else None
    app = Workbench(profile, PROJECT, PROJECT, "node", foreground_token_plan=True,
                    customer_model_workspace=True, flow_fixture_adapter=adapter)
    if flow:
        flow.operations = app.provider_tasks
    with bind_qa_port(lambda port: ThreadingHTTPServer(("127.0.0.1", port), Handler)) as server:
        assert server.server_port not in reserved_ports()
        print(f"Fixture listening on unreserved loopback port {server.server_port}", flush=True)
        server.workbench = app
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield app, server.server_port
        finally:
            server.shutdown()
            thread.join()
            app.customer_models.close()


def http(port, path, payload=None, *, method=None, origin=True, local=True):
    headers = {"Content-Type": "application/json"}
    if origin:
        headers["Origin"] = f"http://127.0.0.1:{port}"
    if local:
        headers["X-DT-Local"] = "1"
    connection = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request(method or ("GET" if payload is None else "POST"), path,
                           None if payload is None else json.dumps(payload).encode(), headers)
        with connection.getresponse() as response:
            content = response.read()
            if response.headers.get_content_type() == "application/json":
                content = json.loads(content)
            return response.status, content, response.headers
    finally:
        connection.close()


class MediaHTTP(unittest.TestCase):
    def json(self, port, route, payload=None, *, status=200, **kwargs):
        actual, body, _ = http(port, route, payload, **kwargs)
        self.assertEqual(actual, status, body)
        return body

    def rejected(self, port, route, payload, status, code, **kwargs):
        self.assertEqual(self.json(port, route, payload, status=status, **kwargs)["error"]["code"], code)

    def saved_task(self, port):
        source = BytesIO()
        Image.new("RGB", (32, 32), "white").save(source, "PNG")
        image = b64encode(source.getvalue()).decode("ascii")
        return self.json(port, "/api/tasks/poster", {
            "request_id": uuid4().hex, "site": "CN", "title": "Synthetic product",
            "facts": "A plain sample.", "image": {"data": image},
        }, status=202)["task"]["id"]

    def configure(self, app, port, purpose):
        opened = self.json(port, MODELS + "/open", {"provider": "google-flow", "method": "gflow-cli"})
        account = opened["accounts"][0]["id"]
        model, mode = FLOW_MODELS[purpose]
        selection = {"purpose": purpose, "model_id": model, "account_id": account}
        configured = self.json(port, MODELS + "/assign", selection)
        self.assertEqual(configured["assignments"][purpose]["execution"], "flow_ready")
        # Seed saved provider records without opening a native credential window.
        for method in ("personal-token-plan", "team-token-plan"):
            app.customer_models.state["accounts"].append({
                "id": method, "provider": "bailian", "method": method, "manual": {},
                "label": method, "workspace_id": None, "base_url": None,
            })
        app.customer_models.save()
        return {**selection, "mode": mode, "prompt": "A plain synthetic sample",
                "project_id": "fixture-project", "aspect": "9:16", "count": 1,
                "duration": 8 if purpose == "video" else None}

    def settled(self, app, port, root, ident):
        deadline = monotonic() + 5
        while monotonic() < deadline:
            with app.gate:
                idle = ident not in app.provider_tasks.active
            if idle:
                return next(row for row in self.json(port, root)["operations"] if row["id"] == ident)
            sleep(0.01)
        self.fail("Flow fixture worker failed to settle")

    def exercise_media(self, profile, purpose):
        flow = SyntheticFlow()
        with workbench(profile, flow) as (app, port):
            task_id = self.saved_task(port)
            root = f"/api/tasks/{task_id}/provider-operations"
            offer_url, confirm_url = root + "/media-offer", root + "/media-confirm"
            request = self.configure(app, port, purpose)
            summary = self.json(port, root)
            request.update(task_version=summary["version"], revision=summary["revision"])
            for account in ("personal-token-plan", "team-token-plan"):
                blocked = {**request, "account_id": account}
                self.rejected(port, offer_url, blocked, 409, TOKEN_PLAN_MEDIA_UNSUPPORTED)
                self.rejected(port, confirm_url, {**blocked, "offer_id": uuid4().hex, "approved": True},
                              409, TOKEN_PLAN_MEDIA_UNSUPPORTED)
            # These guards run before body reads. Unread bytes can reset the connection on Windows.
            self.rejected(port, offer_url, None, 403, "model_workspace_origin", method="POST", origin=False)
            self.rejected(port, offer_url, None, 403, "invalid_request", method="POST", local=False)
            offer = self.json(port, offer_url, request)
            self.assertTrue(offer["fixture"])
            self.assertEqual(offer["count"], 1)
            approved = {**request, "offer_id": offer["offer_id"], "approved": True}
            self.rejected(port, confirm_url, None, 403, "model_workspace_origin", method="POST", origin=False)
            self.rejected(port, confirm_url, {**approved, "approved": False}, 400, "approval_required")
            self.rejected(port, confirm_url, {**approved, "prompt": "Changed"}, 409, "consent_required")
            flow.busy = True
            self.rejected(port, confirm_url, approved, 409, "flow_not_ready")
            flow.busy = False
            saved_quota, saved_quote = flow.image_quota, flow.video_quote
            flow.image_quota, flow.video_quote = ImageQuota("new-window", 19), VideoQuote(6, True)
            self.rejected(port, confirm_url, approved, 409, "billing_changed")
            flow.image_quota, flow.video_quote = saved_quota, saved_quote
            flow.now = offer["expires_at"]
            self.rejected(port, confirm_url, approved, 409, "consent_stale")
            self.assertEqual(self.json(port, root)["operations"], [])
            self.assertEqual(flow.plans, [])

            approved["offer_id"] = self.json(port, offer_url, request)["offer_id"]
            another = {**approved, "offer_id": self.json(port, offer_url, request)["offer_id"]}
            flow.free_submit.clear()
            try:
                first = self.json(port, confirm_url, approved, status=202)["operation"]
                self.assertTrue(flow.submit_ready.wait(5))
                ident = first["id"]
                duplicate = self.json(port, confirm_url, approved, status=202)["operation"]
                self.assertEqual(duplicate["id"], ident)
                self.rejected(port, confirm_url, another, 409, "media_operation_busy")
            finally:
                flow.free_submit.set()
            submitted = self.settled(app, port, root, ident)
            self.assertEqual(submitted["state"], "submitted")
            self.assertEqual(len(flow.plans), 1)

        with workbench(profile, flow) as (app, port):
            self.assertEqual(self.json(port, root)["operations"], [submitted])
            self.assertEqual(self.json(port, confirm_url, approved, status=202)["operation"], submitted)
            with app.gate:
                task = app.task(task_id)
                task["versions"] = [{"version": 1}, {"version": 2}]
                app.save_task(task)
            self.assertEqual(self.json(port, root)["version"], 2)
            self.rejected(port, confirm_url, approved, 409, "task_changed")
            output = root + "/" + ident + "/output"
            self.rejected(port, output, None, 409, "output_unavailable")
            poll = root + "/" + ident + "/poll"
            flow.pickup_error = True
            self.json(port, poll, {"approved": True}, status=202)
            pending = self.settled(app, port, root, ident)
            self.assertEqual((pending["state"], pending["error"]), ("pending", "media_pickup_pending"))
            self.rejected(port, output, None, 409, "output_unavailable")
            flow.pickup_error = False

        with workbench(profile, flow) as (app, port):
            self.assertEqual(self.json(port, root)["operations"][0]["job_id"], submitted["job_id"])
            self.json(port, poll, {"approved": True}, status=202)
            final = self.settled(app, port, root, ident)
            self.assertEqual((final["state"], final["task_version"], final["revision"]),
                             ("succeeded", request["task_version"], request["revision"]))
            self.assertEqual(final["output_href"], output)
            status, data, headers = http(port, output)
            expected_mime, extension = ("image/jpeg", "jpg") if purpose == "image" else ("video/mp4", "mp4")
            self.assertEqual((status, data, headers.get_content_type()), (200, flow.bytes[purpose], expected_mime))
            self.assertEqual(headers["Content-Disposition"], f'attachment; filename="{purpose}-v1.{extension}"')
            self.assertEqual((final["size"], final["sha256"]), (len(data), sha256(data).hexdigest()))
            self.assertEqual((len(flow.plans), len(flow.pickups)), (1, 2))
            self.assertEqual({job for _, job in flow.lookups}, {submitted["job_id"]})
            print(f"{purpose}: job={final['job_id']} bytes={len(data)} sha256={final['sha256']} submits=1")

        with workbench(profile) as (_, port):
            self.rejected(port, offer_url, None, 404, "not_found", method="POST")
            self.rejected(port, confirm_url, None, 404, "not_found", method="POST")
            self.assertEqual(len(flow.plans), 1)
            snapshot = self.json(port, MODELS)
            self.assertNotEqual(snapshot["assignments"][purpose]["execution"], "flow_ready")

    def test_image_and_video_offer_confirmation_resume_and_output(self):
        with TemporaryDirectory() as folder:
            for purpose in FLOW_MODELS:
                with self.subTest(purpose=purpose):
                    self.exercise_media(Path(folder) / f"bava-tokenplan-new-test-customer-{purpose}", purpose)

    def test_fixture_adapter_requires_explicit_isolated_profile(self):
        with TemporaryDirectory() as folder:
            profile = Path(folder) / "bava-tokenplan-new-customer-ordinary"
            with self.assertRaisesRegex(ValueError, "dedicated customer test profile"):
                Workbench(profile, PROJECT, PROJECT, "node", foreground_token_plan=True,
                          customer_model_workspace=True, flow_fixture_adapter=object())
            self.assertFalse(profile.exists())


if __name__ == "__main__":
    sys.addaudithook(loopback_only)
    unittest.main()
