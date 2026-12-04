#!/usr/bin/env python3
"""End-to-end offline verifier: Flow fixture Image launch from the real Workbench entry point.

Mounts the read-only fixture backend (056c3db: server.Handler, Workbench, SyntheticFlow) via
sys.path, serves this worktree's web/ (or the unchanged c2d2ae7 web/ for the S2 "before" run)
and drives headless Chrome over CDP. Loopback only; no gflow, no provider calls, no Flow spend.

Usage: python verify_media_flow_launch_ui.py [--evidence-dir DIR]
Env overrides: DT_FLOW_FIXTURE_ROOT, DT_FLOW_BEFORE_WEB.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from base64 import b64encode
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit
from uuid import uuid4

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
FIX = Path(os.environ.get("DT_FLOW_FIXTURE_ROOT") or ROOT.parent / "media-protocol-workbench-fixture")
WEB_AFTER = ROOT / "tools" / "dt-client-poster-mvp" / "web"
WEB_BEFORE = Path(os.environ.get("DT_FLOW_BEFORE_WEB")
                  or ROOT.parent / "media-protocol-ui-slice1" / "tools" / "dt-client-poster-mvp" / "web")
sys.path.insert(0, str(FIX / "tools" / "dt-client-poster-mvp"))
sys.path.insert(0, str(FIX / "tests" / "workbench"))

NET, SPAWNED = [], []
_connect = socket.socket.connect


def guarded_connect(sock, address):
    NET.append(repr(address))
    if not isinstance(address, tuple) or address[0] != "127.0.0.1" or address[1] == 8788:
        raise PermissionError(f"blocked non-loopback connect {address!r}")
    return _connect(sock, address)


_popen = subprocess.Popen


class GuardedPopen(_popen):
    def __init__(self, args, *a, **k):
        SPAWNED.append(str(args)[:160])
        if "gflow" in str(args).lower():
            raise PermissionError("gflow spawn blocked")
        super().__init__(args, *a, **k)


socket.socket.connect = guarded_connect
subprocess.Popen = GuardedPopen

from http.server import ThreadingHTTPServer  # noqa: E402

from PIL import Image  # noqa: E402

import server  # noqa: E402
import provider_model_workspace as pmw  # noqa: E402
from provider_google_flow import GoogleFlowAdapter, ImageQuota  # noqa: E402
from provider_model_workspace import ProviderModelWorkspace, TOKEN_PLAN_MEDIA_UNSUPPORTED  # noqa: E402
from run_workbench_tests import bind_qa_port, reserved_ports  # noqa: E402
from verify_media_task_execution import SyntheticFlow  # noqa: E402
from verify_media_workspace_readiness import ProbeOnly  # noqa: E402
from verify_media_workbench_routes import http  # noqa: E402

spec = importlib.util.spec_from_file_location("vmc_flow_launch", HERE / "verify_media_connections_ui.py")
vmc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vmc)

PROMPT = "A plain synthetic sample"
S = {"web": WEB_AFTER, "use": "fixture"}


def customer_index(web: Path) -> bytes:
    page = (web / "index.html").read_text(encoding="utf-8")
    for old, new in server.CUSTOMER_PAGE_EDITS:
        if page.count(old) == 1:
            page = page.replace(old, new)
    return page.encode("utf-8")


class FlowUI(server.Handler):
    def log_message(self, *a):
        pass

    def _raw(self, status, data, kind):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = urlsplit(self.path).path
        if not path.startswith(("/api/", "/__ctl/")):
            web = S["web"]
            rel = "index.html" if path in ("", "/") else path.lstrip("/")
            target = (web / rel).resolve()
            if web.resolve() in target.parents and target.is_file():
                data = customer_index(web) if rel == "index.html" else target.read_bytes()
                return self._raw(200, data, vmc.TYPES.get(target.suffix.lower(), "application/octet-stream"))
        return super().do_GET()

    def do_POST(self):
        path = urlsplit(self.path).path
        if not path.startswith("/__ctl/"):
            return super().do_POST()
        size = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(size) or b"{}")
        reply = CTL(path, body)
        self._raw(200, json.dumps(reply, default=str).encode(), "application/json")


def make_s2(tmp: Path, name="s2", catalog=None):
    # catalog=<loopback origin> turns on the catalog fixture (snapshot.fixture true) while Flow stays non-fixture.
    path = tmp / f"bava-tokenplan-new-test-customer-{name}"
    path.mkdir()
    ws = ProviderModelWorkspace(path, catalog,
                                flow_adapter=GoogleFlowAdapter(ProbeOnly(), None, lambda: 0), flow_fixture=False)
    with patch.object(ws, "close_account"), patch("provider_model_workspace.CatalogueChild"):
        acct = ws.mutate("open", dict(provider=pmw.FLOW_ROUTE[0], method=pmw.FLOW_ROUTE[1]))["accounts"][-1]
    ws.account(acct["id"])["flow_profile"] = "synthetic-profile"
    rows = {}
    for purpose, (model, _) in pmw.FLOW_MODELS.items():
        rows[purpose] = ws.mutate("assign", {"purpose": purpose, "account_id": acct["id"], "model_id": model})[
            "assignments"][purpose]
    return ws, rows


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence-dir")
    args = parser.parse_args()
    node, chrome = vmc.find_node(), vmc.find_chrome()
    if not node or not chrome:
        print("SKIP: node or chrome missing")
        return 2
    tmp = Path(tempfile.mkdtemp(prefix="flowui-"))
    profile = tmp / "bava-tokenplan-new-test-customer-flowui"
    profile.mkdir()
    flow = SyntheticFlow()
    flow.now = time.time()
    saved = {"now": flow.now, "quota": flow.image_quota, "vquote": flow.video_quote}
    app = server.Workbench(profile, FIX, FIX, "node", foreground_token_plan=True, customer_model_workspace=True,
                           flow_fixture_adapter=GoogleFlowAdapter(flow, None, lambda: flow.now))
    flow.operations = app.provider_tasks
    fixture_models = app.customer_models
    s2_ws, s2_rows = make_s2(tmp)
    mixed_ws, _ = make_s2(tmp, "mixed", "http://127.0.0.1:9")
    py = []

    def check(name, ok, detail=None):
        py.append({"name": name, "ok": bool(ok), "detail": detail})

    with bind_qa_port(lambda port: ThreadingHTTPServer(("127.0.0.1", port), FlowUI)) as srv:
        port = srv.server_port
        assert port not in reserved_ports() and port != 8788
        srv.workbench = app
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        origin = f"http://127.0.0.1:{port}"
        img = BytesIO()
        Image.new("RGB", (32, 32), "white").save(img, "PNG")
        status, created, _ = http(port, "/api/tasks/poster", {
            "request_id": uuid4().hex, "site": "CN", "title": "Synthetic product", "facts": "A plain sample.",
            "image": {"data": b64encode(img.getvalue()).decode("ascii")}})
        task_id = created["task"]["id"]
        root = f"/api/tasks/{task_id}/provider-operations"
        opened = http(port, "/api/model-workspace/open", {"provider": "google-flow", "method": "gflow-cli"})[1]
        flow_account = opened["accounts"][0]["id"]
        for method in ("personal-token-plan", "team-token-plan"):
            app.customer_models.state["accounts"].append({
                "id": method, "provider": "bailian", "method": method, "manual": {}, "label": method,
                "workspace_id": None, "base_url": None})
        app.customer_models.save()

        def op_state(purpose="image"):
            ops = [o for o in http(port, root)[1]["operations"] if o["purpose"] == purpose]
            return ops[-1] if ops else {}

        def ctl(path, body):
            if path == "/__ctl/web":
                S["web"] = WEB_BEFORE if body["which"] == "before" else WEB_AFTER
            elif path == "/__ctl/use":
                S["use"] = body["name"]
                app.customer_models = {"s2": s2_ws, "mixed": mixed_ws}.get(body["name"], fixture_models)
            elif path == "/__ctl/flow":
                if "busy" in body:
                    flow.busy = body["busy"]
                if body.get("quota") == "changed":
                    flow.image_quota = ImageQuota("new-window", 19)
                elif body.get("quota") == "restore":
                    flow.image_quota = saved["quota"]
                if body.get("vquote") == "changed":
                    flow.video_quote = type(saved["vquote"])(saved["vquote"].credits + 1, True)
                elif body.get("vquote") == "restore":
                    flow.video_quote = saved["vquote"]
                if body.get("expire") is True:
                    flow.now = time.time() + 3600
                elif body.get("expire") is False:
                    flow.now = time.time()
            op = op_state() if S["use"] == "fixture" else {}
            vop = op_state("video") if S["use"] == "fixture" else {}
            return {"task_id": task_id, "flow_account": flow_account, "plans": len(flow.plans),
                    "pickups": len(flow.pickups), "op": {k: op.get(k) for k in (
                        "id", "state", "output_href", "size", "sha256", "job_id")},
                    "vop": {k: vop.get(k) for k in ("id", "state", "output_href", "size", "sha256", "job_id")},
                    "flow_vsha": sha256(flow.bytes["video"]).hexdigest(), "flow_vbytes": len(flow.bytes["video"]),
                    "flow_sha": sha256(flow.bytes["image"]).hexdigest(), "flow_bytes": len(flow.bytes["image"])}

        global CTL
        CTL = ctl
        prefix = vmc.DRIVER[:vmc.DRIVER.index("async function scenario")]
        driver = tmp / "driver.cjs"
        driver.write_text(prefix + TAIL, encoding="utf-8")
        shots = tmp / "shots"
        shots.mkdir()
        res = subprocess.run([node, str(driver), origin, chrome, str(tmp / "chrome"), str(shots)],
                             capture_output=True, text=True, encoding="utf-8", timeout=300)
        try:
            browser = json.loads(res.stdout.strip().splitlines()[-1])
        except Exception:
            browser = {"results": [{"name": "driver output", "ok": False, "detail": res.stdout[-3000:]}]}
        ctl("/__ctl/use", {"name": "fixture"})

        try:
            api_checks(port, root, flow_account, app, flow, check)
        except Exception as error:  # record, keep the browser results
            check("P0 API contract phase", False, repr(error))
        srv.shutdown()
    app.customer_models = fixture_models
    fixture_models.close()
    finish_offline(profile, root, check)
    s2_ws.close()
    return report_out(args, browser, res, s2_rows, py, tmp)


def api_checks(port, root, flow_account, app, flow, check):
    def offer(req):
        st, body, _ = http(port, root + "/media-offer", req)
        if st != 200:
            raise AssertionError(f"offer {st} {body}")
        return body["offer_id"]
    if True:
        http(port, "/api/model-workspace/assign", {"purpose": "image", "model_id": "nano2", "account_id": flow_account})
        summary = http(port, root)[1]
        req = {"purpose": "image", "account_id": flow_account, "model_id": "nano2", "mode": "t2i", "prompt": PROMPT,
               "project_id": "fixture-project", "aspect": "9:16", "count": 1, "duration": None,
               "task_version": summary["version"], "revision": summary["revision"]}
        for account in ("personal-token-plan", "team-token-plan"):
            st, body, _ = http(port, root + "/media-offer", {**req, "account_id": account})
            check(f"P1 Token Plan {account} media offer 409 {TOKEN_PLAN_MEDIA_UNSUPPORTED}",
                  st == 409 and body["error"]["code"] == TOKEN_PLAN_MEDIA_UNSUPPORTED, [st, body])
        plans0 = len(flow.plans)
        first = {**req, "offer_id": offer(req), "approved": True}
        second = {**req, "offer_id": offer(req), "approved": True}
        flow.free_submit.clear()
        try:
            st1, b1, _ = http(port, root + "/media-confirm", first)
            flow.submit_ready.wait(5)
            st2, b2, _ = http(port, root + "/media-confirm", first)
            st3, b3, _ = http(port, root + "/media-confirm", second)
        finally:
            flow.free_submit.set()
        check("P2 duplicate confirm returns the same operation (no duplicate submit)",
              st1 == st2 == 202 and b1["operation"]["id"] == b2["operation"]["id"], [st1, st2])
        check("P3 concurrent second offer 409 media_operation_busy",
              st3 == 409 and b3["error"]["code"] == "media_operation_busy", [st3, b3])
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and app.provider_tasks.active:
            time.sleep(0.02)
        check("P4 exactly one new submit for the busy/duplicate sequence", len(flow.plans) == plans0 + 1,
              [plans0, len(flow.plans)])
        stale = {**req, "offer_id": offer(req), "approved": True}
        with app.gate:
            task = app.task(root.split("/")[3])
            task["versions"] = [{"version": 1}, {"version": 2}]
            app.save_task(task)
        st, body, _ = http(port, root + "/media-confirm", stale)
        check("P5 confirm after task change 409 task_changed", st == 409 and body["error"]["code"] == "task_changed",
              [st, body])


def finish_offline(profile, root, check):

    off = server.Workbench(profile, FIX, FIX, "node", foreground_token_plan=True, customer_model_workspace=True)
    with bind_qa_port(lambda port: ThreadingHTTPServer(("127.0.0.1", port), server.Handler)) as srv:
        srv.workbench = off
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        for route in ("/media-offer", "/media-confirm"):
            st, body, _ = http(srv.server_port, root + route, None, method="POST")
            check(f"P6 fixture off {route} 404 not_found", st == 404 and body["error"]["code"] == "not_found", [st, body])
        srv.shutdown()
    off.customer_models.close()


def report_out(args, browser, res, s2_rows, py, tmp):
    def check(name, ok, detail=None):
        py.append({"name": name, "ok": bool(ok), "detail": detail})

    check("G1 S2 backend snapshot is non-fixture flow_ready (precondition)",
          all(r.get("execution") == "flow_ready" for r in s2_rows.values()), s2_rows)
    check("G2 no gflow spawn", not any("gflow" in s.lower() for s in SPAWNED), SPAWNED)
    check("G3 in-process connects loopback only, never 8788",
          all("127.0.0.1" in a and ", 8788)" not in a for a in NET), sorted(set(NET)))
    results = browser.get("results", []) + py
    report = {"port_note": "isolated unreserved loopback", "results": results, "browser": browser,
              "node_exit": res.returncode, "node_stderr_tail": res.stderr[-2000:], "spawned": SPAWNED,
              "inproc_connects": sorted(set(NET)), "web_before": str(WEB_BEFORE), "web_after": str(WEB_AFTER)}
    if args.evidence_dir:
        Path(args.evidence_dir).mkdir(parents=True, exist_ok=True)
        (Path(args.evidence_dir) / "flow-launch-ui.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        npass = sum(r["ok"] for r in results)
        lines = ["# Flow fixture launch UI receipt (Image + Video)", "",
                 f"- Result: {npass}/{len(results)} passed", f"- node exit: {res.returncode}",
                 f"- gflow spawns: {sum('gflow' in s.lower() for s in SPAWNED)}",
                 f"- In-process connects: {', '.join(sorted(set(NET)))}", "",
                 "## Video journey", "```json",
                 json.dumps(browser.get("video_journey"), ensure_ascii=False, indent=1, default=str), "```",
                 "## Image journey", "```json",
                 json.dumps(browser.get("journey"), ensure_ascii=False, indent=1, default=str), "```",
                 "## Checks"] + [("- PASS " if r["ok"] else "- FAIL ") + r["name"] for r in results]
        (Path(args.evidence_dir) / "receipt.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    for r in results:
        print(("PASS " if r["ok"] else "FAIL ") + r["name"] + ("" if r["ok"] else "  " + json.dumps(
            r.get("detail"), ensure_ascii=False, default=str)[:600]))
    passed = sum(r["ok"] for r in results)
    print(f"{passed}/{len(results)} passed")
    vmc.remove_tree(str(tmp))
    return 0 if passed == len(results) and results else 1


CTL = None
TAIL = r'''
// ---- flow launch tail ----
const ctl = async (route, body) => (await fetch(origin + route, {method: "POST",
  headers: {"content-type": "application/json"}, body: JSON.stringify(body || {})})).json();
const errors = [], requests = [], responses = [], flowResults = [];
const rec = (name, ok, detail) => flowResults.push({name, ok: Boolean(ok), detail});
const DIALOG = `document.getElementById("workspace-task-provider-confirm")`;
async function keyPress(name) {
  const map = {Tab: 9, Enter: 13, Escape: 27};
  const base = {key: name, code: name, windowsVirtualKeyCode: map[name]};
  await send("Input.dispatchKeyEvent", {type: "keyDown", ...base, ...(name === "Enter" ? {text: "\r"} : {})});
  await send("Input.dispatchKeyEvent", {type: "keyUp", ...base});
  await sleep(100);
}
async function tclick(id) {
  const r = await evaluate(`(() => { const n = document.getElementById(${lit(id)}); if (!n) return null;
    n.scrollIntoView({block: "center"}); const b = n.getBoundingClientRect();
    return {x: b.x + b.width / 2, y: b.y + b.height / 2, ok: !n.hidden && !n.disabled && b.width > 0}; })()`);
  if (!r || !r.ok) throw new Error("not clickable " + id + " " + JSON.stringify(r));
  await send("Input.dispatchMouseEvent", {type: "mouseMoved", x: r.x, y: r.y});
  await send("Input.dispatchMouseEvent", {type: "mousePressed", x: r.x, y: r.y, button: "left", clickCount: 1});
  await send("Input.dispatchMouseEvent", {type: "mouseReleased", x: r.x, y: r.y, button: "left", clickCount: 1});
  await sleep(100);
}
const shownId = (id) => evaluate(`window.__mc.shown(${lit(id)})`);
const txt = (id) => evaluate(`window.__mc.text(${lit(id)})`);
const count = (suffix) => responses.filter((r) => r.url.endsWith(suffix)).length;
async function nextResp(suffix, n0, timeout = 8000) {
  const end = Date.now() + timeout;
  while (Date.now() < end) {
    const m = responses.filter((r) => r.url.endsWith(suffix));
    if (m.length > n0) { await sleep(200); return m[m.length - 1]; }
    await sleep(50);
  }
  throw new Error("no response " + suffix);
}
async function respBody(r) {
  try { return JSON.parse((await send("Network.getResponseBody", {requestId: r.requestId})).body); }
  catch (e) { return String(e); }
}
async function gotoTask(taskId) {
  await evaluate(`document.querySelector('button[data-view="tasks"]').click(), true`);
  const sel = `document.querySelector('button[data-task-id="' + ${lit(taskId)} + '"]')`;
  await waitFor(`Boolean(${sel})`, 10000);
  await evaluate(`${sel}.click(), true`);
  await waitFor(`!document.getElementById("poster-view").hidden
    && Boolean(document.getElementById("workspace-task-operation-version").textContent)`, 10000);
  await sleep(300);
}
async function fillPrompt(purpose = "image", value = "A plain synthetic sample") {
  await evaluate(`(() => { const t = document.getElementById("workspace-task-prompt-" + ${lit(purpose)}); t.value = ${lit(value)};
    t.dispatchEvent(new Event("input", {bubbles: true})); return true; })()`);
}
const reqBody = async (r) => { try { return JSON.parse((await send("Network.getRequestPostData", {requestId: r.requestId})).postData); }
  catch (e) { return String(e); } };
async function openOffer(purpose = "image") {
  const n0 = count("/media-offer");
  // After a rejected confirm the app asks the user to refresh receipts before relaunching; do exactly that.
  await evaluate(`(() => { const n = document.getElementById("workspace-task-start-" + ${lit(purpose)});
    if (n && n.disabled) document.getElementById("workspace-task-operations-refresh").click(); return true; })()`);
  await waitFor(`(() => { const n = document.getElementById("workspace-task-start-" + ${lit(purpose)}); return n && !n.hidden && !n.disabled; })()`, 10000);
  await tclick("workspace-task-start-" + purpose);
  await waitFor(`${DIALOG}.open`, 8000);
  const r = await nextResp("/media-offer", n0);
  return {r, b: await respBody(r), title: await txt("workspace-task-provider-confirm-title"),
    details: await txt("workspace-task-provider-confirm-details"),
    charges: await txt("workspace-task-provider-confirm-charges")};
}
async function approve() {
  await tclick("workspace-task-provider-approve");
  await waitFor(`!${DIALOG}.open`, 5000);
}
const overflow = () => evaluate(`({sw: document.documentElement.scrollWidth, iw: window.innerWidth})`);
async function untilOp(pred, timeout = 10000) {
  const end = Date.now() + timeout; let st;
  while (Date.now() < end) {
    st = await ctl("/__ctl/state");
    if (pred(st)) return st;
    await evaluate(`document.getElementById("workspace-task-operations-refresh").click(), true`);
    await sleep(300);
  }
  return st;
}
const keyFor = (opts, acct, model) => (opts.find((o) => { try { const [a, m] = JSON.parse(o.v);
  return a === acct && m === model; } catch { return false; } }) || null);
const OPTS = (p) => `Array.from(window.__mc.sel(${lit(p)}).options).map((o) => ({v: o.value, t: o.textContent, d: o.disabled}))`;

(async () => {
  let chrome;
  const out = {};
  try {
    const launched = await launch(); chrome = launched.chrome;
    cdp = new Cdp(launched.url); await cdp.open();
    const {targetId} = await cdp.send("Target.createTarget", {url: "about:blank"});
    ({sessionId: sid} = await cdp.send("Target.attachToTarget", {targetId, flatten: true}));
    cdp.listeners.push((m) => {
      if (m.sessionId !== sid) return;
      if (m.method === "Runtime.exceptionThrown") errors.push("exception: " + (m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text));
      if (m.method === "Runtime.consoleAPICalled" && m.params.type === "error") errors.push("console: " + JSON.stringify(m.params.args.map((a) => a.value ?? a.description)));
      if (m.method === "Log.entryAdded" && m.params.entry.level === "error") errors.push("log: " + m.params.entry.text + " " + (m.params.entry.url || ""));
      if (m.method === "Network.requestWillBeSent") requests.push(m.params.request.url);
      if (m.method === "Network.responseReceived") responses.push({url: m.params.response.url.split("?")[0], status: m.params.response.status, requestId: m.params.requestId});
    });
    await send("Runtime.enable"); await send("Page.enable"); await send("Log.enable"); await send("Network.enable");
    const info = await ctl("/__ctl/state");

    // ---- Fixture Image journey from the real entry point ----
    await ctl("/__ctl/use", {name: "fixture"}); await ctl("/__ctl/web", {which: "after"});
    await load();
    const img = keyFor(await evaluate(OPTS("image")), info.flow_account, "nano2");
    rec("A1 Model Connections: Flow fixture nano2 selectable", img && !img.d, img);
    const savedImg = await evaluate(`window.__mc.assign("image", ${lit(img?.v || "")})`);
    rec("A2 Image pick nano2 saved through the UI", savedImg.value === img?.v, savedImg);
    const vid = keyFor(await evaluate(OPTS("video")), info.flow_account, "veo_lite");
    const savedVid = await evaluate(`window.__mc.assign("video", ${lit(vid?.v || "")})`);
    const vnote = await txt("mc-v2-note-video");
    rec("T1 fixture Video veo_lite selectable and saved; note offers the task launch with 协议替身, no live-charge claim",
      vid && !vid.d && savedVid.value === vid?.v && vnote.includes("可在商品任务中确认后使用") && vnote.includes("协议替身")
      && !vnote.includes("商品任务暂未开放此用途的入口") && !vnote.includes("每次生成前仍需本人确认"), {vid, savedVid, vnote});
    await gotoTask(info.task_id);
    rec("T2 fixture Video prompt and launch control shown on the Poster task",
      (await shownId("workspace-task-start-video")) && (await shownId("workspace-task-prompt-video")), null);
    rec("A3 Image launch control shown on the Poster task", await shownId("workspace-task-start-image"), null);
    await fillPrompt();

    // ---- Keyboard: Tab / Enter / Escape ----
    await evaluate(`document.getElementById("workspace-task-prompt-image").focus(), true`);
    await keyPress("Tab");
    const f1 = await evaluate("document.activeElement.id");
    rec("K1 Tab from prompt reaches the launch button", f1 === "workspace-task-start-image", f1);
    const k0 = count("/media-offer");
    await keyPress("Enter");
    await waitFor(`${DIALOG}.open`, 8000);
    const kr = await nextResp("/media-offer", k0);
    rec("K2 Enter opens the confirm dialog after a real media-offer 200", kr.status === 200, kr.status);
    await keyPress("Escape");
    await waitFor(`!${DIALOG}.open`, 5000);
    const f2 = await evaluate("document.activeElement.id");
    rec("K3 Escape closes the dialog and focus returns to the launch button", f2 === "workspace-task-start-image", f2);
    rec("K4 Escape submitted nothing", count("/media-confirm") === 0, count("/media-confirm"));
    // K5 (Role 1 R2 #2): Enter on the launch button while Flow is busy -> real media-offer 409; focus stays on the button.
    await ctl("/__ctl/flow", {busy: true});
    await evaluate(`document.getElementById("workspace-task-start-image").focus(), true`);
    const k5o = count("/media-offer"), k5c = count("/media-confirm");
    await keyPress("Enter");
    const k5r = await nextResp("/media-offer", k5o);
    const k5b = await respBody(k5r);
    await waitFor(`(() => { const n = document.getElementById("workspace-task-start-image"); return n && !n.disabled; })()`, 8000);
    await sleep(200);
    const k5 = await evaluate(`({open: ${DIALOG}.open, focus: document.activeElement && document.activeElement.id,
      notice: document.getElementById("workspace-task-operation-status").textContent})`);
    await ctl("/__ctl/flow", {busy: false});
    rec("K5 Enter on busy Flow: media-offer 409 flow_not_ready, guidance shown, dialog closed, focus back on launch button, 0 confirms",
      k5r.status === 409 && k5b?.error?.code === "flow_not_ready" && !k5.open && k5.focus === "workspace-task-start-image"
      && Boolean(k5.notice && k5.notice.trim()) && count("/media-confirm") === k5c, {status: k5r.status, code: k5b?.error?.code, ...k5});

    // ---- 390x844 + rejected confirms surfaced in the UI ----
    await send("Emulation.setDeviceMetricsOverride", {width: 390, height: 844, deviceScaleFactor: 2, mobile: true});
    await sleep(400);
    const o1 = await overflow();
    rec("N1 390x844 Poster task: no horizontal overflow", o1.sw <= o1.iw, o1);
    for (const [code, set, reset] of [["flow_not_ready", {busy: true}, {busy: false}],
      ["billing_changed", {quota: "changed"}, {quota: "restore"}], ["consent_stale", {expire: true}, {expire: false}]]) {
      const d = await openOffer();
      if (code === "flow_not_ready") { const o2 = await overflow(); rec("N2 390x844 confirm dialog: no horizontal overflow", o2.sw <= o2.iw, o2); }
      await ctl("/__ctl/flow", set);
      const c0 = count("/media-confirm");
      await approve();
      const r = await nextResp("/media-confirm", c0);
      const b = await respBody(r);
      await ctl("/__ctl/flow", reset);
      await sleep(300);
      const notice = await txt("workspace-task-operation-status");
      rec(`E ${code}: real media-confirm 409 surfaced with guidance`, r.status === 409 && b?.error?.code === code
        && Boolean(notice && notice.trim()), {status: r.status, code: b?.error?.code, notice, offer: d.r.status});
    }
    rec("E zero submits after the rejected confirms", (await ctl("/__ctl/state")).plans === 0, null);
    const o3 = await overflow();
    rec("N3 390x844 after error notices: no horizontal overflow", o3.sw <= o3.iw, o3);
    await send("Emulation.clearDeviceMetricsOverride", {});
    await sleep(300);

    // ---- Success path ----
    const d = await openOffer();
    const bill = d.b?.billing || {};
    rec("A4 media-offer 200; dialog shows 协议替身, window_id, remaining and a readable expiry",
      d.r.status === 200 && /^[0-9a-f]{32}$/.test(d.b?.offer_id || "") && d.b?.fixture === true
      && d.title.includes("协议替身") && d.details.includes(String(bill.window_id)) && d.details.includes(String(bill.remaining))
      && /确认有效至 \d\d:\d\d:\d\d/.test(d.details) && !d.details.includes(String(d.b?.expires_at)), {title: d.title, details: d.details, charges: d.charges, offer: d.b});
    const c1 = count("/media-confirm");
    await approve();
    const rc = await nextResp("/media-confirm", c1);
    rec("A5 media-confirm 202", rc.status === 202, rc.status);
    const st1 = await untilOp((s) => s.plans === 1 && s.op.state);
    rec("A6 exactly one Flow plan after confirm", st1.plans === 1, st1);
    await untilOp(() => false, 600);
    let pollShown = false;
    for (let i = 0; i < 30 && !pollShown; i += 1) {
      pollShown = await shownId("workspace-task-poll-image");
      if (!pollShown) { await evaluate(`document.getElementById("workspace-task-operations-refresh").click(), true`); await sleep(300); }
    }
    const row = await txt("workspace-task-result-image");
    rec("A7 poll control shown with the 协议替身 label", pollShown && row.includes("协议替身"), row);
    const p0 = count("/poll");
    await tclick("workspace-task-poll-image");
    await waitFor(`${DIALOG}.open`, 8000);
    const ptitle = await txt("workspace-task-provider-confirm-title");
    const pcharges = await txt("workspace-task-provider-confirm-charges");
    await approve();
    const rp = await nextResp("/poll", p0);
    rec("A8 poll 202; poll dialog title and charges carry 协议替身, no live billing copy",
      rp.status === 202 && ptitle.includes("协议替身") && pcharges.includes("协议替身") && !pcharges.includes("费用按该服务商账户规则计算"),
      {status: rp.status, title: ptitle, charges: pcharges});
    const st2 = await untilOp((s) => s.op.state === "succeeded");
    const LINK = `document.querySelector('#workspace-task-result-image a[data-workspace-task-download="image"]')`;
    let dom = null;
    for (let i = 0; i < 30; i += 1) {
      dom = await evaluate(`(() => { const a = ${LINK}; const r = document.getElementById("workspace-task-result-image");
        return a ? {href: a.getAttribute("href"), visible: a.getClientRects().length > 0, row: r.textContent} : null; })()`);
      if (dom) break;
      await evaluate(`document.getElementById("workspace-task-operations-refresh").click(), true`);
      await sleep(300);
    }
    rec("A9 operation succeeded; DOM shows 已返回结果 + 协议替身 and a download link to the output",
      st2.op.state === "succeeded" && dom && dom.visible && dom.href === st2.op.output_href
      && dom.row.includes("已返回结果") && dom.row.includes("协议替身"), {op: st2.op, dom});
    const res = await fetch(origin + (dom ? dom.href : "/__missing_download_link"));
    const buf = Buffer.from(await res.arrayBuffer());
    const hash = require("crypto").createHash("sha256").update(buf).digest("hex");
    rec("A10 output fetched via the rendered link: image/jpeg; bytes and SHA-256 match", res.status === 200 && (res.headers.get("content-type") || "").startsWith("image/jpeg")
      && buf.length === st2.op.size && buf.length === st2.flow_bytes && hash === st2.op.sha256 && hash === st2.flow_sha,
      {status: res.status, type: res.headers.get("content-type"), bytes: buf.length, sha256: hash});
    rec("A11 one submit total for the UI journey", st2.plans === 1, st2.plans);
    out.journey = {offer: d.b, op: st2.op, output_sha256: hash, output_bytes: buf.length};

    // ---- Fixture Video journey (veo_lite) ----
    const DLG_STATE = `({open: ${DIALOG}.open, focus: document.activeElement && document.activeElement.id,
      notice: document.getElementById("workspace-task-operation-status").textContent})`;
    await fillPrompt("video", "");
    const ve0 = count("/media-offer");
    await tclick("workspace-task-start-video");
    await sleep(300);
    const ve = await evaluate(DLG_STATE);
    rec("V0 empty Video prompt: no media-offer, guidance shown, focus on the Video prompt",
      count("/media-offer") === ve0 && !ve.open && ve.focus === "workspace-task-prompt-video" && Boolean(ve.notice && ve.notice.trim()), ve);
    await fillPrompt("video", "A plain synthetic clip");
    await evaluate(`document.getElementById("workspace-task-prompt-video").focus(), true`);
    await keyPress("Tab");
    const vf1 = await evaluate("document.activeElement.id");
    rec("VK1 Tab from the Video prompt reaches the Video launch button", vf1 === "workspace-task-start-video", vf1);
    const vk0 = count("/media-offer"), vkc = count("/media-confirm");
    await keyPress("Enter");
    await waitFor(`${DIALOG}.open`, 8000);
    const vkr = await nextResp("/media-offer", vk0);
    const vreq = await reqBody(vkr);
    rec("VK2 Enter opens the Video confirm after media-offer 200 with the exact 056c3db1 payload",
      vkr.status === 200 && vreq.purpose === "video" && vreq.model_id === "veo_lite" && vreq.mode === "t2v" && vreq.aspect === "9:16"
      && vreq.count === 1 && vreq.duration === 8 && Boolean(vreq.project_id) && vreq.task_version != null && vreq.revision != null
      && vreq.prompt === "A plain synthetic clip", {status: vkr.status, request: vreq});
    await keyPress("Escape");
    await waitFor(`!${DIALOG}.open`, 5000);
    const vf2 = await evaluate("document.activeElement.id");
    rec("VK3 Escape closes the Video dialog, focus back on the Video launch button, 0 confirms",
      vf2 === "workspace-task-start-video" && count("/media-confirm") === vkc, vf2);
    await ctl("/__ctl/flow", {busy: true});
    await evaluate(`document.getElementById("workspace-task-start-video").focus(), true`);
    const vk4 = count("/media-offer");
    await keyPress("Enter");
    const vk4r = await nextResp("/media-offer", vk4);
    const vk4b = await respBody(vk4r);
    await waitFor(`(() => { const n = document.getElementById("workspace-task-start-video"); return n && !n.disabled; })()`, 8000);
    await sleep(200);
    const vk4s = await evaluate(DLG_STATE);
    await ctl("/__ctl/flow", {busy: false});
    rec("VK4 rejected Video offer (409 flow_not_ready): guidance, dialog closed, focus back on the Video launch button, 0 confirms",
      vk4r.status === 409 && vk4b?.error?.code === "flow_not_ready" && !vk4s.open && vk4s.focus === "workspace-task-start-video"
      && Boolean(vk4s.notice && vk4s.notice.trim()) && count("/media-confirm") === vkc, {status: vk4r.status, code: vk4b?.error?.code, ...vk4s});

    await send("Emulation.setDeviceMetricsOverride", {width: 390, height: 844, deviceScaleFactor: 2, mobile: true});
    await sleep(400);
    const vo1 = await overflow();
    const vplans0 = (await ctl("/__ctl/state")).plans;
    const vb = await openOffer("video");
    const vo2 = await overflow();
    await ctl("/__ctl/flow", {vquote: "changed"});
    const vc0 = count("/media-confirm");
    await approve();
    const vbr = await nextResp("/media-confirm", vc0);
    const vbb = await respBody(vbr);
    await ctl("/__ctl/flow", {vquote: "restore"});
    await sleep(300);
    const vbn = await txt("workspace-task-operation-status");
    const vo3 = await overflow();
    const vbPlans = (await ctl("/__ctl/state")).plans;
    rec("VB1 video_quote changed between offer and confirm: media-confirm 409 billing_changed, guidance shown, 0 new submits",
      vb.r.status === 200 && vbr.status === 409 && vbb?.error?.code === "billing_changed" && Boolean(vbn && vbn.trim()) && vbPlans === vplans0,
      {offer: vb.r.status, status: vbr.status, code: vbb?.error?.code, notice: vbn, plans: [vplans0, vbPlans], quote: vb.b?.billing});
    rec("VN1 390x844 Video task, Video confirm dialog and error notice: no horizontal overflow",
      [vo1, vo2, vo3].every((o) => o.sw <= o.iw), [vo1, vo2, vo3]);
    await send("Emulation.clearDeviceMetricsOverride", {});
    await sleep(300);
    const refreshNeeded = await evaluate(`document.getElementById("workspace-task-start-video").disabled`);
    const r0 = count("/provider-operations");

    const vd = await openOffer("video");
    const vbill = vd.b?.billing || {};
    rec("V1 media-offer 200; title 确认生成视频 + 协议替身; video_quote credits/exact_enforcement, count, readable expiry; fixture charges",
      vd.r.status === 200 && vd.b?.fixture === true && vd.title.includes("确认生成视频") && vd.title.includes("协议替身")
      && vbill.credits != null && vd.details.includes("预计 " + vbill.credits + " 积分") && vbill.exact_enforcement != null
      && vd.details.includes(vbill.exact_enforcement ? "按确切额度执行" : "额度为估算") && vd.details.includes("生成数量 " + vd.b.count)
      && /确认有效至 \d\d:\d\d:\d\d/.test(vd.details) && !vd.details.includes(String(vd.b?.expires_at))
      && vd.charges.includes("协议替身") && !vd.charges.includes("费用按该服务商账户规则计算"),
      {title: vd.title, details: vd.details, charges: vd.charges, offer: vd.b, refresh_needed: refreshNeeded, receipt_refreshes: count("/provider-operations") - r0});
    const vc1 = count("/media-confirm");
    await approve();
    const vrc = await nextResp("/media-confirm", vc1);
    const vs1 = await untilOp((s) => s.plans === vplans0 + 1 && s.vop.state);
    rec("V2 media-confirm 202 and exactly one new submit", vrc.status === 202 && vs1.plans === vplans0 + 1,
      {status: vrc.status, plans: vs1.plans, vplans0});
    await untilOp(() => false, 600);
    let vpoll = false;
    for (let i = 0; i < 30 && !vpoll; i += 1) {
      vpoll = await shownId("workspace-task-poll-video");
      if (!vpoll) { await evaluate(`document.getElementById("workspace-task-operations-refresh").click(), true`); await sleep(300); }
    }
    const vrow = await txt("workspace-task-result-video");
    rec("V3 #workspace-task-poll-video shown with the 协议替身 label", vpoll && vrow.includes("协议替身"), vrow);
    const vp0 = count("/poll");
    await tclick("workspace-task-poll-video");
    await waitFor(`${DIALOG}.open`, 8000);
    const vptitle = await txt("workspace-task-provider-confirm-title");
    const vpcharges = await txt("workspace-task-provider-confirm-charges");
    await approve();
    const vrp = await nextResp("/poll", vp0);
    rec("V4 poll 202; title 确认查询视频进度 + 协议替身; fixture charges, no live billing copy",
      vrp.status === 202 && vptitle.includes("确认查询视频进度") && vptitle.includes("协议替身") && vpcharges.includes("协议替身")
      && !vpcharges.includes("费用按该服务商账户规则计算"), {status: vrp.status, title: vptitle, charges: vpcharges});
    const vs2 = await untilOp((s) => s.vop.state === "succeeded");
    const VLINK = `document.querySelector('#workspace-task-result-video a[data-workspace-task-download="video"]')`;
    let vdom = null;
    for (let i = 0; i < 30; i += 1) {
      vdom = await evaluate(`(() => { const a = ${VLINK}; const r = document.getElementById("workspace-task-result-video");
        return a ? {href: a.getAttribute("href"), visible: a.getClientRects().length > 0, row: r.textContent} : null; })()`);
      if (vdom) break;
      await evaluate(`document.getElementById("workspace-task-operations-refresh").click(), true`);
      await sleep(300);
    }
    rec("V5 Video succeeded; DOM shows 已返回结果 + 协议替身 and a visible download link === op.output_href",
      vs2.vop.state === "succeeded" && vdom && vdom.visible && vdom.href === vs2.vop.output_href
      && vdom.row.includes("已返回结果") && vdom.row.includes("协议替身"), {op: vs2.vop, dom: vdom});
    const vres = await fetch(origin + (vdom ? vdom.href : "/__missing_download_link"));
    const vbuf = Buffer.from(await vres.arrayBuffer());
    const vhash = require("crypto").createHash("sha256").update(vbuf).digest("hex");
    const vtype = vres.headers.get("content-type") || "", vdisp = vres.headers.get("content-disposition") || "";
    rec("V6 video fetched via the rendered link: 200 video/mp4, video-v1.mp4, bytes and SHA-256 match op and SyntheticFlow",
      vres.status === 200 && vtype.startsWith("video/mp4") && vdisp.includes("video-v1.mp4")
      && vbuf.length === vs2.vop.size && vbuf.length === vs2.flow_vbytes && vhash === vs2.vop.sha256 && vhash === vs2.flow_vsha,
      {status: vres.status, type: vtype, disposition: vdisp, bytes: vbuf.length, sha256: vhash});
    rec("V7 Video journey added exactly one submit", vs2.plans === vplans0 + 1, [vplans0, vs2.plans]);
    out.video_journey = {request: vreq, offer: vd.b, op: vs2.vop, content_type: vtype, content_disposition: vdisp,
      output_bytes: vbuf.length, output_sha256: vhash, flow_sha256: vs2.flow_vsha,
      billing_changed: {status: vbr.status, code: vbb?.error?.code, notice: vbn}};

    // ---- S2: non-fixture flow_ready snapshot, after vs unchanged c2d2ae7 ----
    out.s2 = {};
    for (const which of ["after", "before"]) {
      await ctl("/__ctl/web", {which}); await ctl("/__ctl/use", {name: "s2"});
      await load();
      const notes = {image: await txt("mc-v2-note-image"), video: await txt("mc-v2-note-video")};
      await gotoTask(info.task_id);
      out.s2[which] = {notes, start_image: await shownId("workspace-task-start-image"), start_video: await shownId("workspace-task-start-video")};
    }
    const NR = "已保存。当前工作台尚未启用此用途的真实调用。";
    const a = out.s2.after, b = out.s2.before;
    rec("S2 after: non-runnable copy, no launch, no 协议替身", a.notes.image === NR && a.notes.video === NR && !a.start_image && !a.start_video, a);
    rec("S2 before (c2d2ae7): live copy promises a launch that does not exist (bug reproduced)",
      b.notes.image.includes("可在商品任务中确认后使用") && !b.start_image, b);
    // ---- M (Role 1 R2 #1): catalog fixture on (snapshot.fixture true) + non-fixture Flow -> no launch, no offer ----
    await ctl("/__ctl/web", {which: "after"}); await ctl("/__ctl/use", {name: "mixed"});
    const m0 = count("/media-offer");
    await load();
    const mnotes = {image: await txt("mc-v2-note-image"), video: await txt("mc-v2-note-video")};
    await gotoTask(info.task_id);
    await sleep(400);
    out.mixed = {notes: mnotes, start_image: await shownId("workspace-task-start-image"),
      start_video: await shownId("workspace-task-start-video"), offers: count("/media-offer") - m0};
    rec("M1 mixed fixture: Image/Video notes are the non-runnable copy, no 协议替身, no task claim",
      mnotes.image === NR && mnotes.video === NR, out.mixed);
    rec("M2 mixed fixture: no Image or Video launch control and 0 media-offer requests",
      !out.mixed.start_image && !out.mixed.start_video && out.mixed.offers === 0, out.mixed);
    await ctl("/__ctl/web", {which: "after"}); await ctl("/__ctl/use", {name: "fixture"});

    const external = requests.filter((u) => !u.startsWith(origin) && !/^(data|about|blob|chrome|devtools):/.test(u));
    rec("X0 zero external requests", external.length === 0, external);
    // Chrome logs every non-2xx fetch; only the six 409s this run provokes on purpose are expected:
    // Image 3 confirms + 1 offer (K5), Video 1 offer (VK4) + 1 confirm (VB1 billing_changed).
    const expected = (e) => /favicon\.ico/.test(e) || /^log: Failed to load resource: .* 409 \(Conflict\) .*\/provider-operations\/media-(confirm|offer)$/.test(e);
    const appErrors = errors.filter((e) => !expected(e));
    rec("X1 zero console errors / page exceptions (deliberate 409 network logs excluded)",
      appErrors.length === 0 && errors.filter((e) => !appErrors.includes(e) && !/favicon/.test(e)).length === 6, errors);
    out.request_count = requests.length;
  } catch (error) {
    rec("driver", false, String(error.stack || error));
  } finally {
    try { chrome?.kill(); } catch {}
    process.stdout.write(JSON.stringify({results: flowResults, errors, ...out}) + "\n");
    process.exit(0);
  }
})();
'''

if __name__ == "__main__":
    sys.exit(main())
