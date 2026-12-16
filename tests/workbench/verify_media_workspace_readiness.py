"""Offline workspace contract for the two independent media assignments."""

from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import socket
import sys
import unittest
from contextlib import contextmanager
from dataclasses import replace
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "dt-client-poster-mvp"))
from provider_google_flow import Evidence, GoogleFlowAdapter
from provider_model_workspace import ProviderModelWorkspace, WorkspaceError
from server import Handler


CONNECT = socket.socket.connect


FIXTURE = json.loads((Path(__file__).parent / "fixtures/media_readiness/cases.json").read_text(encoding="utf-8"))


class ProbeOnly:
    def __init__(self):
        self.probes = []
        self.submissions = 0
        self.change = {}
        self.missing = False

    def probe(self, selection):
        self.probes.append(selection)
        _, _, operation = FIXTURE["flow"][selection.modality]
        evidence = Evidence(
            "synthetic-profile", frozenset({operation, "tasks/get", "gflow_download_media"}),
            True, False, frozenset({(selection.model, selection.mode)}), True, None,
        )
        changes = self.change.get(selection.modality, {})
        return None if self.missing else replace(evidence, **changes)

    def submit(self, *_):
        self.submissions += 1
        raise AssertionError("readiness cannot submit")

    def quote(self, *_):
        raise AssertionError("readiness cannot request a quote")


class MediaReadinessTests(unittest.TestCase):
    def setUp(self):
        scratch = self.enterContext(TemporaryDirectory(prefix="dt-readiness-"))
        def connect(sock, address):
            if not isinstance(address, tuple) or address[0] != "127.0.0.1" or address[1] == 8788:
                raise AssertionError("Only the disposable loopback server is allowed")
            return CONNECT(sock, address)
        self.enterContext(patch.object(socket.socket, "connect", connect))
        self.probe = ProbeOnly()
        self.addCleanup(lambda: self.assertEqual(self.probe.submissions, 0))
        self.workspace = ProviderModelWorkspace(
            Path(scratch), flow_adapter=GoogleFlowAdapter(self.probe, None, lambda: 0),
            flow_fixture=True,
        )

    def open(self, provider, method, **extra):
        return self.workspace.mutate("open", dict(provider=provider, method=method, **extra))["accounts"][-1]

    def select(self, account, purpose, ident, expected="ready", error=None):
        pick = {"account_id": account["id"], "purpose": purpose, "model_id": ident}
        if expected == "ready":
            saved = self.workspace.mutate("assign", pick)["assignments"][purpose]
            self.assertEqual(saved["state"], "ready")
            return saved["execution"]
        before = self.workspace.state["assignments"].copy()
        with self.assertRaises(WorkspaceError) as failed:
            self.workspace.mutate("assign", pick)
        self.assertEqual(failed.exception.code, error or expected)
        self.assertEqual(self.workspace.state["assignments"], before)

    @contextmanager
    def loopback(self, workspace, handler=Handler):
        with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
            server.workbench = SimpleNamespace(customer_models=workspace, provider_tasks=None, fresh_foreground=False, own_post=None)
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                def call(action=None, payload=None):
                    with_connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                    try:
                        path = "/api/model-workspace" + ("/" + action if action else "")
                        headers = {"X-DT-Local": "1", "Content-Type": "application/json",
                                   "Origin": f"http://127.0.0.1:{server.server_port}"}
                        with_connection.request("POST" if action else "GET", path,
                                                json.dumps(payload) if action else None, headers)
                        response = with_connection.getresponse()
                        return response.status, json.load(response)
                    finally:
                        with_connection.close()

                yield server, call
            finally:
                server.shutdown()
                thread.join()

    def test_http_fixture_dispatch_with_flow_account(self):
        requests = []
        message = {"role": "assistant", "content": "Synthetic response"}

        class FixtureHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                requests.append((self.path, payload))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({"choices": [{"message": message}]}).encode("utf-8"))

        with self.loopback(None, FixtureHandler) as (fixture, _), self.loopback(self.workspace) as (_, call):
            self.workspace.fixture = f"http://127.0.0.1:{fixture.server_port}"
            with patch("provider_model_workspace.CatalogueChild"):
                api = self.open("openai", "api")
            self.api_catalog(api, [{"id": "fixture-language", "capabilities": ["language", "tools"],
                                    "source": "fixture"}], source="fixture")
            flow = self.open("google-flow", "gflow-cli")
            self.assertNotIn("credential", flow)
            self.assertEqual(self.select(api, "language", "fixture-language"), "fixture_ready")

            status, result = call("dispatch-test", {"purpose": "language"})
            route = "/compatible-mode/v1/chat/completions"
            self.assertEqual((status, result), (200, {
                "mode": "fixture", "purpose": "language", "account_id": api["id"],
                "model_id": "fixture-language", "route": route, "result": {"message": message},
            }))
            self.assertEqual(len(requests), 1)
            self.assertEqual(requests[0][0], route)
            self.assertEqual(requests[0][1]["model"], "fixture-language")
            self.assertEqual(requests[0][1]["tools"][0]["function"]["name"], "synthetic_check")

    def test_http_account_wide_busy_and_logged_out(self):
        account = self.open("google-flow", "gflow-cli")
        raw = self.workspace.account(account["id"])
        raw["flow_profile"] = "synthetic-profile"
        picks = {purpose: dict(account_id=account["id"], purpose=purpose, model_id=choice[0])
                 for purpose, choice in FIXTURE["flow"].items()}
        with self.loopback(self.workspace) as (_, call):
            for purpose, pick in picks.items():
                status, snapshot = call("assign", pick)
                self.assertEqual(status, 200)
                self.assertEqual(snapshot["assignments"][purpose]["execution"], "flow_ready")
            saved_bytes = self.workspace.path.read_bytes()
            for change, local, fragment in (({"busy": True}, "busy", "正被占用"),
                                            ({"signed_in": False}, "logged_out", "尚未登录")):
                with self.subTest(local=local):
                    self.probe.change = {"video": change}
                    status, snapshot = call()
                    self.assertEqual(status, 200)
                    public = snapshot["accounts"][0]
                    self.assertEqual(public["local_readiness"], local)
                    for purpose, pick in picks.items():
                        shared = public["media_readiness"][purpose]
                        model = next(row for row in public["models"] if row["id"] == pick["model_id"])
                        saved = snapshot["assignments"][purpose]
                        self.assertEqual((shared["local_readiness"], shared["state"]), (local, "flow_not_ready"))
                        self.assertEqual((model["local_readiness"], model["runnable"]), (local, False))
                        self.assertEqual(model["media_readiness"][purpose], "flow_not_ready")
                        self.assertEqual((saved["account_id"], saved["model_id"]), (account["id"], pick["model_id"]))
                        self.assertEqual((saved["state"], saved["execution"]), ("flow_not_ready", "not_wired"))
                        status, rejected = call("assign", pick)
                        self.assertEqual((status, rejected["error"]["code"]), (400, "flow_not_ready"))
                        self.assertIn(fragment, shared["reason"])
                        self.assertEqual(model["reason"], shared["reason"])
                        self.assertEqual(saved["reason"], shared["reason"])
                        self.assertEqual(rejected["error"]["message"], shared["reason"])
                    self.assertEqual(self.workspace.path.read_bytes(), saved_bytes)

            self.probe.change = {"video": {"model_modes": frozenset({("veo_lite", "i2v")})}}
            status, snapshot = call()
            self.assertEqual(status, 200)
            self.assertEqual(snapshot["accounts"][0]["local_readiness"], "ready")
            self.assertEqual(snapshot["assignments"]["image"]["execution"], "flow_ready")
            self.assertEqual(snapshot["assignments"]["video"]["state"], "model_unavailable")
            self.assertEqual(call("assign", picks["image"])[0], 200)

            for metadata, expected in (({"caller_state": "caller_restricted"}, "caller_restricted"),
                                       ({"entitlement_state": "rejected_by_provider"}, "entitlement_rejected"),
                                       ({"lifecycle": "retired"}, "model_retired")):
                with self.subTest(blocker=expected):
                    raw["media_readiness"] = {"image": metadata}
                    self.probe.change = {"video": {"busy": True}}
                    status, snapshot = call()
                    self.assertEqual(status, 200)
                    public = snapshot["accounts"][0]
                    self.assertEqual(public["local_readiness"], "busy")
                    self.assertEqual(public["media_readiness"]["image"]["state"], expected)
                    self.assertEqual(snapshot["assignments"]["image"]["state"], expected)
                    status, rejected = call("assign", picks["image"])
                    self.assertEqual((status, rejected["error"]["code"]), (400, expected))

    def test_http_unknown_flow_model_and_cold_saved_pick(self):
        flow = self.open("google-flow", "gflow-cli")
        self.workspace.account(flow["id"])["flow_profile"] = "synthetic-profile"
        with patch("provider_model_workspace.CatalogueChild"):
            payg = self.open("bailian", "workspace-payg", workspace_id="synthetic")
        self.api_catalog(payg, [])
        with self.loopback(self.workspace) as (server, call):
            status, snapshot = call()
            self.assertEqual(status, 200)
            self.assertEqual(snapshot["accounts"][0]["local_readiness"], "ready")
            for purpose in FIXTURE["flow"]:
                legacy = dict(account_id=flow["id"], model_id=f"missing-{purpose}", source="manual")
                status, rejected = call("assign", dict(account_id=flow["id"], purpose=purpose, model_id=legacy["model_id"]))
                self.assertEqual((status, rejected["error"]["code"]), (400, "model_unavailable"))
                self.assertIn("不支持所选用途", rejected["error"]["message"])
                status, rejected = call("assign", dict(account_id=payg["id"], purpose=purpose, model_id=legacy["model_id"]))
                self.assertEqual((status, rejected["error"]["code"]), (400, "catalog_required"))
                self.assertIsNone(self.workspace.state["assignments"][purpose])
                self.workspace.state["assignments"][purpose] = legacy

            self.workspace.save()
            saved_bytes = self.workspace.path.read_bytes()
            server.workbench.customer_models = ProviderModelWorkspace(
                self.workspace.path.parent, flow_adapter=self.workspace.flow_adapter, flow_fixture=True)
            status, snapshot = call()
            self.assertEqual(status, 200)
            for purpose in FIXTURE["flow"]:
                legacy = self.workspace.state["assignments"][purpose]
                saved = snapshot["assignments"][purpose]
                self.assertEqual({key: saved[key] for key in legacy}, legacy)
                self.assertEqual((saved["state"], saved["execution"]), ("model_unavailable", "not_wired"))
                self.assertIn("不支持所选用途", saved["reason"])
            self.assertEqual(self.workspace.path.read_bytes(), saved_bytes)

    def test_http_projection_and_assignment(self):
        account = self.open("google-flow", "gflow-cli")
        raw = self.workspace.account(account["id"])
        raw["flow_profile"] = "synthetic-profile"
        with self.loopback(self.workspace) as (_, call):
            status, snapshot = call()
            self.assertEqual(status, 200)
            self.assertTrue(all(row["runnable"] is True for row in snapshot["accounts"][0]["models"]))
            for purpose, (ident, _, _) in FIXTURE["flow"].items():
                payload = dict(account_id=account["id"], purpose=purpose, model_id=ident)
                status, snapshot = call("assign", payload)
                self.assertEqual(status, 200)
                self.assertEqual(snapshot["assignments"][purpose]["execution"], "flow_ready")
            raw["local_readiness"] = "locked"
            for purpose, (ident, _, _) in FIXTURE["flow"].items():
                status, rejection = call("assign", dict(account_id=account["id"], purpose=purpose, model_id=ident))
                self.assertEqual((status, rejection["error"]["code"]), (400, "flow_not_ready"))
                self.assertIn("已锁定", rejection["error"]["message"])
            status, snapshot = call()
            self.assertEqual(status, 200)
            for purpose, (ident, _, _) in FIXTURE["flow"].items():
                saved = snapshot["assignments"][purpose]
                self.assertEqual((saved["model_id"], saved["execution"]), (ident, "not_wired"))
                row = next(row for row in snapshot["accounts"][0]["models"] if row["id"] == ident)
                shared = snapshot["accounts"][0]["media_readiness"][purpose]
                self.assertIn("已锁定", shared["reason"])
                self.assertEqual(row["reason"], shared["reason"])

    def test_http_flow_language_rejection_and_legacy_repair(self):
        workspace = ProviderModelWorkspace(self.workspace.path.parent)
        with self.loopback(workspace) as (server, call):
            status, opened = call("open", dict(provider="google-flow", method="gflow-cli"))
            self.assertEqual(status, 200)
            flow_id = opened["accounts"][0]["id"]
            status, opened = call("open", dict(provider="cli-subscription", method="codex"))
            self.assertEqual(status, 200)
            cli_pick = dict(account_id=opened["accounts"][-1]["id"], purpose="language", model_id="synthetic-model")
            self.assertEqual(call("manual", cli_pick)[0], 200)
            self.assertEqual(call("assign", cli_pick)[0], 200)
            legacy_pick = dict(account_id=flow_id, model_id="synthetic-language", source="manual")
            manual = {legacy_pick["model_id"]: ["language"], FIXTURE["flow"]["image"][0]: ["language"]}
            workspace.account(flow_id)["manual"] = manual
            workspace.save()
            before = call()
            self.assertEqual(before[0], 200)
            self.assertEqual(before[1]["assignments"]["language"]["account_id"], cli_pick["account_id"])
            saved = workspace.path.read_bytes()

            for action, ident in (("manual", "new-language"), ("assign", legacy_pick["model_id"])):
                with self.subTest(action=action):
                    status, body = call(action, dict(account_id=flow_id, purpose="language", model_id=ident))
                    self.assertEqual(status, 400)
                    self.assertEqual(body["error"]["code"], "model_unavailable")
                    self.assertEqual(body["error"]["message"], "此模型当前不支持所选用途。请选择支持此用途的模型。")
                    self.assertEqual(call(), before)
                    self.assertEqual(workspace.path.read_bytes(), saved)

            workspace.state["assignments"]["language"] = legacy_pick
            workspace.save()
            saved = workspace.path.read_bytes()
            server.workbench.customer_models = ProviderModelWorkspace(workspace.path.parent)
            status, snapshot = call()
            self.assertEqual(status, 200)
            flow = snapshot["accounts"][0]
            self.assertEqual(flow["models_by_purpose"]["language"], [])
            for purpose, (ident, _, _) in FIXTURE["flow"].items():
                self.assertEqual(flow["models_by_purpose"][purpose], [ident])
            self.assertEqual(server.workbench.customer_models.account(flow_id)["manual"], manual)
            selection = snapshot["assignments"]["language"]
            self.assertEqual({key: selection[key] for key in legacy_pick}, legacy_pick)
            self.assertEqual((selection["state"], selection["execution"]), ("model_unavailable", "not_wired"))
            self.assertEqual(workspace.path.read_bytes(), saved)
            status, repaired = call("assign", dict(account_id=None, model_id=None, purpose="language"))
            self.assertEqual(status, 200)
            self.assertIsNone(repaired["assignments"]["language"])
            server.workbench.customer_models = ProviderModelWorkspace(workspace.path.parent)
            status, reloaded = call()
            self.assertEqual(status, 200)
            self.assertEqual(reloaded["assignments"], repaired["assignments"])

    def test_flow_rows_and_assignments(self):
        account = self.open("google-flow", "gflow-cli")
        self.workspace.account(account["id"])["flow_profile"] = "synthetic-profile"
        snapshot = self.workspace.snapshot()
        self.assertIs(snapshot["fixture"], False)
        public = snapshot["accounts"][0]
        self.assertEqual(public["local_readiness"], "ready")
        self.assertNotIn("flow_profile", public)
        self.assertNotIn("credential", public)
        for purpose, (ident, mode, _) in FIXTURE["flow"].items():
            with self.subTest(purpose=purpose):
                row = next(row for row in public["models"] if row["id"] == ident)
                self.assertIs(row["runnable"], True)
                self.assertEqual(row["input_modes"], [mode])
                self.assertEqual(row["source"], "fixture")
                self.assertEqual(row["protocol_state"], "protocol_fixture")
                self.assertEqual(row["entitlement_state"], "unverified")
                self.assertEqual(self.select(account, purpose, ident), "flow_ready")
        self.assertEqual({(p.modality, p.model, p.mode) for p in self.probe.probes
                          if p.profile == "synthetic-profile"},
                         {(p, *values[:2]) for p, values in FIXTURE["flow"].items()})

    def test_flow_requires_evidence_and_keeps_disabled_saved_picks(self):
        account = self.open("google-flow", "gflow-cli")
        raw = self.workspace.account(account["id"])
        raw["flow_profile"] = "synthetic-profile"
        for purpose, (ident, _, _) in FIXTURE["flow"].items():
            self.select(account, purpose, ident)
        for local in FIXTURE["local"]:
            raw["local_readiness"] = local
            self.assert_flow_blocked(account)
        raw.pop("local_readiness")
        self.probe.missing = True
        self.assert_flow_blocked(account)
        self.assert_flow_reasons("尚未取得")
        self.probe.missing = False
        self.probe.change = {p: {"signed_in": False} for p in FIXTURE["flow"]}
        self.assert_flow_blocked(account)
        self.assertEqual(self.workspace.snapshot()["accounts"][0]["local_readiness"], "logged_out")
        self.assert_flow_reasons("尚未登录")
        self.probe.change = {p: {"busy": True} for p in FIXTURE["flow"]}
        self.assert_flow_blocked(account)
        self.assertEqual(self.workspace.snapshot()["accounts"][0]["local_readiness"], "busy")
        self.assert_flow_reasons("正被占用")
        self.workspace.flow_adapter = None
        self.assert_flow_blocked(account)
        saved = ProviderModelWorkspace(self.workspace.path.parent).snapshot()["assignments"]
        for purpose, (ident, _, _) in FIXTURE["flow"].items():
            self.assertEqual((saved[purpose]["account_id"], saved[purpose]["model_id"]), (account["id"], ident))

    def assert_flow_reasons(self, fragment):
        for row in self.workspace.snapshot()["accounts"][0]["models"]:
            self.assertIn(fragment, row["reason"])
            self.assertNotIn("synthetic-profile", row["reason"])

    def assert_flow_blocked(self, account):
        snapshot = self.workspace.snapshot()
        self.assertTrue(all(row["runnable"] is False for row in snapshot["accounts"][0]["models"]))
        for purpose, (ident, _, _) in FIXTURE["flow"].items():
            with self.subTest(purpose=purpose):
                saved = snapshot["assignments"][purpose]
                self.assertEqual((saved["account_id"], saved["model_id"]), (account["id"], ident))
                self.assertEqual((saved["state"], saved["execution"]), ("flow_not_ready", "not_wired"))
                self.select(account, purpose, ident, "flow_not_ready")

    def test_flow_rejects_wrong_mode_and_retirement_and_keeps_other_purpose(self):
        account = self.open("google-flow", "gflow-cli")
        raw = self.workspace.account(account["id"])
        raw.update(flow_profile="synthetic-profile", last_outcome="unstructured upstream details")
        self.probe.change = {"image": {"model_modes": frozenset({("nano2", "i2i")})}}
        self.select(account, "image", "nano2", "model_unavailable")
        self.assertEqual(self.select(account, "video", "veo_lite"), "flow_ready")
        self.probe.change = {"video": {"retires_on": date(2027, 1, 1)}}
        self.select(account, "video", "veo_lite", "model_retired")
        self.assertNotIn("last_outcome", self.workspace.snapshot()["accounts"][0])
        raw["media_readiness"] = {"image": {"runnable": True, "local_readiness": "locked"}}
        self.select(account, "image", "nano2", "flow_not_ready")

    def test_unwired_fixture_keeps_provenance_and_cannot_be_assigned(self):
        account = self.open("google-flow", "gflow-cli")
        self.workspace.account(account["id"])["flow_profile"] = "synthetic-profile"
        payload = dict(account_id=account["id"], purpose="image", model_id="nano2-preview")
        snapshot = self.workspace.mutate("manual", payload)
        row = next(row for row in snapshot["accounts"][0]["models"] if row["id"] == payload["model_id"])
        self.assertEqual((row["runnable"], row["protocol_state"], row["source"]), (False, "unsupported", "fixture"))
        self.assertIn("不支持所选用途", row["reason"])
        self.select(account, "image", payload["model_id"], "model_unavailable")
        self.assertTrue(all(pick is None for pick in self.workspace.state["assignments"].values()))

    def api_catalog(self, account, rows, *, credential="ready", source="workspace"):
        self.workspace.children[account["id"]] = SimpleNamespace(
            models=rows, refresh=lambda: None, credential=credential, window_state="closed",
            catalog_state="listed", catalog_source=source, code=None,
        )

    def test_exact_payg_routes_and_blockers(self):
        with patch.object(self.workspace, "close_account"), patch("provider_model_workspace.CatalogueChild"):
            account = self.open("bailian", "workspace-payg", workspace_id="synthetic")
        rows = [dict(id=ident, capabilities=[purpose], source="workspace")
                for purpose, model_ids in FIXTURE["payg"].items() for ident in model_ids]
        rows += [dict(id="wan2.6-t2i-extra", capabilities=["image"], source="workspace", protocol_state="wired", runnable=True),
                 dict(id="wan2.6-t2i-wrong", capabilities=["video"], source="workspace", protocol_state="wired")]
        self.api_catalog(account, rows)
        for purpose, model_ids in FIXTURE["payg"].items():
            for ident in model_ids:
                with self.subTest(purpose=purpose, model=ident):
                    self.assertEqual(self.select(account, purpose, ident), "provider_ready")
                    self.select(account, "video" if purpose == "image" else "image", ident, "model_unavailable")
        self.select(account, "image", "wan2.6-t2i-extra", "model_unavailable")
        self.select(account, "video", "wan2.6-t2i-wrong", "model_unavailable")
        rows[0]["entitlement_state"] = "rejected_by_provider"
        self.select(account, "image", rows[0]["id"], "entitlement_rejected")
        rows[0].pop("entitlement_state")
        rows[0]["protocol_state"] = "unsupported"
        self.select(account, "image", rows[0]["id"], "model_unavailable")
        rows[0].pop("protocol_state")
        self.api_catalog(account, rows, credential="not_connected")
        self.select(account, "image", rows[0]["id"], "credential_required")
        public = self.workspace.snapshot()["accounts"][0]
        self.assertIn("重新连接", public["media_readiness"]["image"]["reason"])
        self.assertIn("重新连接", public["models"][0]["reason"])
        self.api_catalog(account, rows, source="fixture")
        self.assertEqual(self.select(account, "image", rows[0]["id"]), "provider_fixture_ready")

    def test_cross_purpose_manual_record_cannot_disable_or_reuse_exact_choice(self):
        flow = self.open("google-flow", "gflow-cli")
        self.workspace.account(flow["id"])["flow_profile"] = "synthetic-profile"
        with patch.object(self.workspace, "close_account"), patch("provider_model_workspace.CatalogueChild"):
            payg = self.open("bailian", "workspace-payg", workspace_id="synthetic")
        payg_rows = [dict(id=ids[0], capabilities=[purpose], source="workspace")
                     for purpose, ids in FIXTURE["payg"].items()]
        self.api_catalog(payg, payg_rows)
        for account, choices in ((flow, FIXTURE["flow"]), (payg, FIXTURE["payg"])):
            for purpose, ids in choices.items():
                other = "video" if purpose == "image" else "image"
                ident = ids[0]
                with self.subTest(provider=account["provider"], purpose=purpose):
                    self.select(account, purpose, ident)
                    snapshot = self.workspace.mutate("manual", dict(account_id=account["id"], purpose=other, model_id=ident))
                    public = next(row for row in snapshot["accounts"] if row["id"] == account["id"])
                    model = next(row for row in public["models"] if row["id"] == ident)
                    self.assertEqual(model["manual_purposes"], [other])
                    self.assertIs(model["runnable"], True)
                    self.assertIn(ident, public["models_by_purpose"][purpose])
                    self.assertNotIn(ident, public["models_by_purpose"][other])
                    self.assertEqual(snapshot["assignments"][purpose]["state"], "ready")
                    self.assertEqual(snapshot["assignments"][purpose]["model_id"], ident)
                    self.select(account, other, ident, "model_unavailable")
                    self.assertEqual(self.workspace.account(account["id"])["manual"][ident], [other])

    def test_caller_block_overrides_permissive_fixture_metadata(self):
        for method in FIXTURE["plans"]:
            with self.subTest(method=method), patch("provider_model_workspace.CatalogueChild"):
                account = self.open("bailian", method)
                rows = [dict(id=ids[0], capabilities=[purpose], source="fixture", protocol_state="protocol_fixture",
                             runnable=True, caller_state="ok", entitlement_state="entitled_verified")
                        for purpose, ids in FIXTURE["payg"].items()]
                self.api_catalog(account, rows)
                for row in rows:
                    purpose = row["capabilities"][0]
                    self.workspace.state["assignments"][purpose] = dict(account_id=account["id"], model_id=row["id"])
                    self.select(account, purpose, row["id"], "caller_restricted", "token_plan_media_unsupported")
                    saved = self.workspace.snapshot()["assignments"][purpose]
                    self.assertEqual((saved["state"], saved["execution"]), ("caller_restricted", "not_wired"))
                    with self.assertRaises(WorkspaceError) as failed:
                        self.workspace.operation_child(purpose, account["id"], row["id"])
                    self.assertEqual(failed.exception.code, "token_plan_media_unsupported")
                self.assertTrue(all(row["runnable"] is False for row in self.workspace.snapshot()["accounts"][-1]["models"]))


if __name__ == "__main__":
    unittest.main()
