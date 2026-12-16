"""Synthetic Flow receipts through the saved-task operations lifecycle."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, RLock, current_thread
from time import monotonic, sleep
import unittest
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/dt-client-poster-mvp"))
from provider_google_flow import Evidence, GoogleFlowAdapter, ImageQuota, MediaReceipt, Result, VideoQuote
from provider_model_workspace import FLOW_MODELS, TOKEN_PLAN_MEDIA_UNSUPPORTED, ProviderModelWorkspace
from provider_task_routes import TaskModelError, TaskModelOperations, task_binding
from provider_task_state import FlowOperationState

TASK_ID = "1" * 32
OTHER_TASK_ID = "2" * 32


class SyntheticFlow:
    def __init__(self):
        jpeg = BytesIO()
        Image.new("RGB", (2, 2), "white").save(jpeg, "JPEG")
        self.bytes = {
            "image": jpeg.getvalue(),
            "video": bytes.fromhex("00000014667479706d703432000000006d703432"),
        }
        self.now = 1000
        self.busy = False
        self.image_quota = ImageQuota("test-window", 20)
        self.video_quote = VideoQuote(5, True)
        self.plans = []
        self.lookups = []
        self.pickups = []
        self.submit_ready = Event()
        self.free_submit = Event()
        self.free_submit.set()
        self.submit_timeout = False
        self.blocked_reason = None
        self.job_id_override = None
        self.lookup_override = None
        self.pickup_error = False
        self.by_scope = {}

    def probe(self, selection):
        return Evidence(selection.profile, frozenset({
            "gflow_generate_image", "gflow_generate_video", "tasks/get", "gflow_download_media",
        }), True, self.busy, frozenset(FLOW_MODELS.values()), True, None)

    def quote(self, request):
        return self.image_quota if request.modality == "image" else self.video_quote

    def submit(self, command):
        scope = command.request.scope
        row, spec = self.operations.find(scope.task_id, scope.operation_id)
        assert row["state"] == "submitting"
        assert self.operations.flow_result(spec) is None
        assert FlowOperationState(self.operations.db, spec).read(scope.operation_id).scope == scope
        assert command.request.count == 1 and self.now < command.consent_expires_at
        assert command.billing == self.quote(command.request)
        assert command.max_credits == (self.video_quote.credits if command.request.modality == "video" else None)
        self.plans.append(command)
        if self.blocked_reason:
            return Result(scope, "blocked", self.blocked_reason)
        data = self.bytes[command.request.modality]
        mime = "image/jpeg" if command.request.modality == "image" else "video/mp4"
        receipt = MediaReceipt("fixture-media", mime, len(data), sha256(data).hexdigest())
        job_id = self.job_id_override or f"fixture-{command.request.modality}-{len(self.plans)}"
        completed = Result(scope, "completed", provider_job_id=job_id, media=receipt)
        self.by_scope[scope] = completed, data
        self.submit_ready.set()
        if not self.free_submit.wait(5):
            raise OSError("fixture timeout")
        if self.submit_timeout:
            raise OSError("ambiguous reply")
        return replace(completed, status="submitted", media=None)

    def lookup(self, scope, job_id):
        self.lookups.append((scope, job_id))
        return self.lookup_override or self.by_scope[scope][0]

    def pickup(self, scope, receipt, job_id, *, max_bytes):
        self.pickups.append((scope, job_id, max_bytes))
        completed, data = self.by_scope[scope]
        assert completed.media == receipt and completed.provider_job_id == job_id and max_bytes == len(data)
        if self.pickup_error:
            return b"wrong bytes"
        return data


class MediaTaskTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory(prefix="dt-media-task-")))
        self.enterContext(patch.object(socket.socket, "connect", side_effect=AssertionError("network denied")))
        self.enterContext(patch.object(subprocess, "Popen", side_effect=AssertionError("subprocess denied")))
        self.transport = SyntheticFlow()
        self.task = {"id": TASK_ID, "source": {"kind": "local_upload", "sha256": "a" * 64},
                     "site": "CN", "title": "Fixture", "facts": "Synthetic item", "versions": [{"version": 1}]}
        self.tasks = {TASK_ID: self.task, OTHER_TASK_ID: {**self.task, "id": OTHER_TASK_ID}}
        self.gate = RLock()
        self.workspace = self.open_workspace()
        self.workspace.mutate("open", {"provider": "google-flow", "method": "gflow-cli"})
        account = self.workspace.state["accounts"][0]
        account["flow_profile"] = "fixture-profile"
        self.account_id = account["id"]
        for purpose, (ident, _) in FLOW_MODELS.items():
            self.workspace.mutate("assign", {"purpose": purpose, "account_id": self.account_id, "model_id": ident})
        self.ops = self.operations()
        self.transport.operations = self.ops

    def open_workspace(self):
        return ProviderModelWorkspace(
            self.root, flow_adapter=GoogleFlowAdapter(self.transport, None, lambda: self.transport.now),
            flow_fixture=True,
        )

    def operations(self, workspace=None, gate=None):
        return TaskModelOperations(self.root, workspace or self.workspace, self.tasks.__getitem__, gate or self.gate)

    def request(self, purpose):
        model, mode = FLOW_MODELS[purpose]
        version, revision = task_binding(self.task)
        return {"purpose": purpose, "model_id": model, "mode": mode, "account_id": self.account_id,
                "task_version": version, "revision": revision, "prompt": "A plain synthetic sample",
                "project_id": "fixture-project", "aspect": "9:16", "count": 1,
                "duration": 8 if purpose == "video" else None}

    def approval(self, purpose, ops=None):
        request = self.request(purpose)
        offer = (ops or self.ops).media_offer(TASK_ID, request)
        self.assertEqual(offer["count"], 1)
        self.assertTrue(offer["fixture"])
        return {**request, "offer_id": offer["offer_id"], "approved": True}

    def wait(self, ops, operation):
        deadline = monotonic() + 5
        while monotonic() < deadline:
            with ops.gate:
                if operation not in ops.active:
                    return next(row for row in ops.summary(TASK_ID)["operations"] if row["id"] == operation)
            sleep(0.005)
        self.fail("synthetic worker did not finish")

    def reject(self, code, action, *args, **kwargs):
        with self.assertRaises(TaskModelError) as rejected:
            action(*args, **kwargs)
        self.assertEqual(rejected.exception.code, code)

    def test_consent_and_current_assignment_reject_before_submit(self):
        for purpose in FLOW_MODELS:
            approved = self.approval(purpose)
            self.reject("approval_required", self.ops.start_media, TASK_ID, approved)
            for change in ({"count": 2}, {"aspect": "16:9"}, {"project_id": "different-project"},
                           {"prompt": "Different synthetic prompt"}):
                self.reject("consent_required", self.ops.start_media, TASK_ID,
                            {**approved, **change}, interactive=True)
            self.reject("model_unavailable", self.ops.start_media, TASK_ID,
                        {**approved, "mode": "different-mode"}, interactive=True)
            account = self.workspace.account(self.account_id)
            account["flow_profile"] = "other-profile"
            self.reject("consent_required", self.ops.start_media, TASK_ID, approved, interactive=True)
            account["flow_profile"] = "fixture-profile"
            self.transport.busy = True
            self.reject("flow_not_ready", self.ops.start_media, TASK_ID, approved, interactive=True)
            self.transport.busy = False
            self.workspace.state["assignments"][purpose] = None
            self.reject("selection_changed", self.ops.start_media, TASK_ID, approved, interactive=True)
            self.workspace.mutate("assign", {key: approved[key] for key in ("account_id", "model_id", "purpose")})
            self.transport.now += 120
            self.reject("consent_stale", self.ops.start_media, TASK_ID, approved, interactive=True)
        approved = self.approval("video")
        self.transport.video_quote = VideoQuote(6, True)
        self.reject("billing_changed", self.ops.start_media, TASK_ID, approved, interactive=True)
        approved = self.approval("image")
        self.transport.image_quota = ImageQuota("new-window", 19)
        self.reject("billing_changed", self.ops.start_media, TASK_ID, approved, interactive=True)
        for method in ("personal-token-plan", "team-token-plan"):
            plan = {"id": method, "provider": "bailian", "method": method}
            self.workspace.state["accounts"].append(plan)
            for purpose in FLOW_MODELS:
                self.reject(TOKEN_PLAN_MEDIA_UNSUPPORTED, self.ops.media_offer, TASK_ID,
                            {**self.request(purpose), "account_id": plan["id"]})
        self.assertEqual(self.transport.plans, [])
        self.assertEqual(self.ops.summary(TASK_ID)["operations"], [])

    def test_reopen_fences_intent_before_transport_claim(self):
        for purpose in FLOW_MODELS:
            approved = self.approval(purpose)
            with patch.object(self.ops, "launch_media") as worker:
                row = self.ops.start_media(TASK_ID, approved, interactive=True)
            spec, request, consent = worker.call_args.args
            reopened = self.operations(self.open_workspace())
            reopened.poll(TASK_ID, row["id"], {"approved": True})
            self.assertEqual(self.wait(reopened, row["id"])["error"], "submission_not_started")
            late_worker = reopened.media_adapter(spec)
            self.assertEqual(late_worker.submit(request, consent).reason, "operation_already_claimed")
            self.assertEqual(reopened.start_media(TASK_ID, approved, interactive=True)["id"], row["id"])
        self.assertEqual(self.transport.plans, [])
        self.assertEqual(self.transport.lookups, [])

    def test_claim_rechecks_task_and_assignment_after_final_quote(self):
        quote = self.transport.quote
        test_thread = current_thread()
        for purpose in FLOW_MODELS:
            for changed in ("version", "revision", "assignment", "profile"):
                with self.subTest(purpose=purpose, changed=changed):
                    approved = self.approval(purpose)
                    entered, resume = Event(), Event()
                    account = self.workspace.account(self.account_id)
                    assignment = self.workspace.state["assignments"][purpose]

                    def held_quote(request):
                        if current_thread() is not test_thread:
                            entered.set()
                            if not resume.wait(5):
                                raise OSError("test did not resume final quote")
                        return quote(request)

                    with patch.object(self.transport, "quote", side_effect=held_quote):
                        row = self.ops.start_media(TASK_ID, approved, interactive=True)
                        try:
                            self.assertTrue(entered.wait(5))
                            with self.gate, self.workspace.lock:
                                if changed == "version":
                                    self.task["versions"].append({"version": 2})
                                elif changed == "revision":
                                    self.task["facts"] = "Revised synthetic facts"
                                elif changed == "assignment":
                                    self.workspace.state["assignments"][purpose] = None
                                else:
                                    account["flow_profile"] = "changed-profile"
                        finally:
                            resume.set()
                        refused = self.wait(self.ops, row["id"])
                    reason = "task_changed" if changed in {"version", "revision"} else "selection_changed"
                    self.assertEqual((refused["state"], refused["error"]), ("failed", reason))
                    _, spec = self.ops.find(TASK_ID, row["id"])
                    self.assertIsNone(FlowOperationState(self.ops.db, spec).read(row["id"]))
                    self.assertEqual((len(self.transport.plans), len(self.transport.pickups)), (0, 0))
                    with self.gate, self.workspace.lock:
                        self.task["versions"] = [{"version": 1}]
                        self.task["facts"] = "Synthetic item"
                        self.workspace.state["assignments"][purpose] = assignment
                        account["flow_profile"] = "fixture-profile"

    def test_reopen_settles_persisted_blocked_receipt(self):
        for purpose in FLOW_MODELS:
            with self.subTest(purpose=purpose):
                self.transport.plans.clear()
                self.transport.blocked_reason = "billing_changed"
                approved = self.approval(purpose)
                with patch.object(self.ops.db, "failed", side_effect=OSError("before failure commit")):
                    row = self.ops.start_media(TASK_ID, approved, interactive=True)
                    self.wait(self.ops, row["id"])
                stored, spec = self.ops.find(TASK_ID, row["id"])
                self.assertEqual(stored["state"], "submitting")
                self.assertEqual(self.ops.flow_result(spec), Result(
                    FlowOperationState(self.ops.db, spec).scope, "blocked", "billing_changed"))

                reopened = self.operations(self.open_workspace())
                self.transport.operations = reopened
                settled = reopened.poll(TASK_ID, row["id"], {"approved": True})
                self.assertEqual((settled["state"], settled["error"]), ("failed", "billing_changed"))
                self.assertEqual(reopened.db.get(spec)["state"], "failed")
                self.assertNotIn(row["id"], reopened.active)
                self.assertEqual((len(self.transport.plans), len(self.transport.pickups)), (1, 0))
                self.assertEqual(self.transport.lookups, [])

                self.transport.blocked_reason = None
                fresh = self.approval(purpose, reopened)
                accepted = reopened.start_media(TASK_ID, fresh, interactive=True)
                self.assertEqual(self.wait(reopened, accepted["id"])["state"], "submitted")
                self.assertEqual((len(self.transport.plans), len(self.transport.pickups)), (2, 0))
                self.assertEqual(self.transport.lookups, [])
                self.transport.operations = self.ops

    def test_duplicate_job_id_cannot_take_first_versions_output(self):
        for purpose in FLOW_MODELS:
            with self.subTest(purpose=purpose):
                self.transport.plans.clear()
                self.transport.pickups.clear()
                self.task["versions"] = [{"version": 1}]
                first = self.ops.start_media(TASK_ID, self.approval(purpose), interactive=True)
                first = self.wait(self.ops, first["id"])
                self.assertEqual(first["state"], "submitted")
                self.ops.poll(TASK_ID, first["id"], {"approved": True})
                self.assertEqual(self.wait(self.ops, first["id"])["state"], "succeeded")
                original = self.ops.output(TASK_ID, first["id"])

                self.task["versions"].append({"version": 2})
                self.transport.job_id_override = first["job_id"]
                second = self.ops.start_media(TASK_ID, self.approval(purpose), interactive=True)
                rejected = self.wait(self.ops, second["id"])
                self.assertEqual((rejected["state"], rejected["error"]), ("failed", "provider_job_already_bound"))
                self.assertIsNone(rejected["job_id"])
                self.assertNotIn("output_href", rejected)

                reopened = self.operations(self.open_workspace())
                self.assertEqual(reopened.poll(TASK_ID, second["id"], {"approved": True}), rejected)
                self.reject("output_unavailable", reopened.output, TASK_ID, second["id"])
                self.assertEqual(reopened.output(TASK_ID, first["id"]), original)
                self.assertEqual(original[0], self.transport.bytes[purpose])
                self.assertEqual((len(self.transport.plans), len(self.transport.pickups)), (2, 1))
                self.transport.job_id_override = None

    def complete(self, purpose, *, timeout):
        approved = self.approval(purpose)
        fresh = self.approval(purpose)
        self.transport.submit_timeout = timeout
        self.transport.free_submit.clear()
        self.addCleanup(self.transport.free_submit.set)
        concurrent = self.operations(self.open_workspace(), RLock())
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(self.ops.start_media, TASK_ID, approved, interactive=True).result(5)
            self.assertTrue(self.transport.submit_ready.wait(5))
            duplicate = pool.submit(concurrent.start_media, TASK_ID, approved, interactive=True).result(5)
            self.assertEqual(duplicate["id"], first["id"])
            self.reject("media_operation_busy", self.ops.start_media, TASK_ID, fresh, interactive=True)
            self.transport.free_submit.set()
        ident = first["id"]
        row = self.wait(self.ops, ident)
        self.assertEqual(row["state"], "unknown" if timeout else "submitted")
        self.assertEqual(len(self.transport.plans), 1)
        command, = self.transport.plans
        scope = command.request.scope
        self.assertEqual((scope.profile, scope.task_id, scope.operation_id),
                         ("fixture-profile", TASK_ID, ident))
        job_id = None if timeout else f"fixture-{purpose}-1"
        self.assertEqual(row["job_id"], job_id)
        reopened = self.operations(self.open_workspace())
        self.assertEqual(reopened.start_media(TASK_ID, approved, interactive=True)["id"], ident)
        self.task["versions"].append({"version": 2})
        self.reject("task_changed", reopened.start_media, TASK_ID, approved, interactive=True)
        self.reject("missing_operation", reopened.poll, OTHER_TASK_ID, ident, {"approved": True})
        self.reject("missing_operation", reopened.output, OTHER_TASK_ID, ident)
        self.reject("not_cli_language_operation", reopened.stop, TASK_ID, ident, {"approved": True})
        reopened.models.account(self.account_id)["flow_profile"] = "other-profile"
        reopened.poll(TASK_ID, ident, {"approved": True})
        self.assertEqual(self.wait(reopened, ident)["error"], "selection_changed")
        self.assertEqual(self.transport.lookups, [])
        reopened.models.account(self.account_id)["flow_profile"] = scope.profile
        completion, data = self.transport.by_scope[scope]
        self.transport.lookup_override = replace(completion, scope=replace(scope, project_id="wrong-project"))
        reopened.poll(TASK_ID, ident, {"approved": True})
        self.assertIn(self.wait(reopened, ident)["state"], {"submitted", "unknown"})
        self.assertEqual(self.transport.pickups, [])
        if job_id:
            self.transport.lookup_override = replace(completion, provider_job_id="wrong-job")
            reopened.poll(TASK_ID, ident, {"approved": True})
            self.assertEqual(self.wait(reopened, ident)["job_id"], job_id)
            self.assertEqual(self.transport.pickups, [])
        self.transport.lookup_override = replace(completion, media=replace(completion.media, content_type="text/html"))
        reopened.poll(TASK_ID, ident, {"approved": True})
        self.assertEqual(self.wait(reopened, ident)["state"], "pending")
        self.assertEqual(self.transport.pickups, [])
        self.transport.lookup_override = None
        self.transport.pickup_error = True
        reopened.poll(TASK_ID, ident, {"approved": True})
        pending = self.wait(reopened, ident)
        self.assertEqual((pending["state"], pending["error"]), ("pending", "media_pickup_pending"))
        self.assertEqual(self.transport.lookups[0], (scope, job_id))
        self.assertEqual(self.transport.lookups[-1], (scope, completion.provider_job_id))
        self.reject("output_unavailable", reopened.output, TASK_ID, ident)
        self.transport.pickup_error = False
        again = self.operations(self.open_workspace())
        again.poll(TASK_ID, ident, {"approved": True})
        final = self.wait(again, ident)
        self.assertEqual(final["state"], "succeeded")
        self.assertEqual(final["task_version"], 1)
        self.assertEqual(final["revision"], approved["revision"])
        self.assertEqual((final["sha256"], final["size"]), (sha256(data).hexdigest(), len(data)))
        extension = "jpg" if purpose == "image" else "mp4"
        output = (data, completion.media.content_type, f"{purpose}-v1.{extension}")
        self.assertEqual(again.output(TASK_ID, ident), output)
        self.assertEqual(self.operations().output(TASK_ID, ident), output)
        self.assertEqual(len(self.transport.pickups), 2)
        self.assertEqual(len(self.transport.plans), 1)
        print(f"{purpose}: job={final['job_id']} size={len(data)} sha256={final['sha256']} submits=1")

    def test_image_timeout_scope_recovery_and_same_jpeg(self):
        self.complete("image", timeout=True)

    def test_video_known_job_recovery_and_same_mp4(self):
        self.complete("video", timeout=False)


if __name__ == "__main__":
    unittest.main()
