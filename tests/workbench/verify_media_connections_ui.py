#!/usr/bin/env python3
"""Headless-browser verifier for Model Connections image/video readiness (Frontend Slice 1).

Serves the worktree web/ directory plus synthetic /api/session and a stateful
/api/model-workspace fixture from a stdlib ThreadingHTTPServer on 127.0.0.1:0,
then drives headless Chrome over the DevTools protocol (Node built-in WebSocket).

No external network, no real provider calls, no gflow calls, no secrets. Every
browser profile, driver script and screenshot lives in a throwaway temp
directory that is removed in `finally`. Pass --evidence-dir to keep a JSON
report and screenshots; a default run writes nothing into the repository.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
WEB = (ROOT / "tools" / "dt-client-poster-mvp" / "web").resolve()
FIXTURE = HERE / "fixtures" / "media_connections_ui" / "snapshots.json"
MEDIA = ("image", "video")
PURPOSES = ("language", "image", "video")
TOKEN_PLAN = {"personal-token-plan", "team-token-plan"}
FLOW = {"google-flow", "gflow"}
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".json": "application/json; charset=utf-8",
         ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".ico": "image/x-icon",
         ".woff2": "font/woff2", ".webp": "image/webp"}


def error(code: str) -> dict:
    return {"error": {"code": code, "message": code}}


class FixtureState:
    """Stateful synthetic model workspace. Mirrors the snapshot shape only."""

    def __init__(self, fixture: dict) -> None:
        self.fixture = fixture
        self.lock = threading.Lock()
        self.log: list[dict] = []
        self.snapshot: dict = {}
        self.reset({})

    def reset(self, options: dict) -> None:
        self.snapshot = copy.deepcopy(self.fixture["snapshot"])
        if "fixture" in options:
            self.snapshot["fixture"] = bool(options["fixture"])
        for purpose, value in (options.get("assignments") or {}).items():
            if purpose not in PURPOSES:
                continue
            if value is None:
                self.snapshot["assignments"][purpose] = None
                continue
            extra = {key: item for key, item in value.items() if key not in ("account_id", "model_id")}
            self.snapshot["assignments"][purpose] = self.assignment(value["account_id"], value["model_id"], extra)
        self.log = []

    def account(self, account_id):
        return next((item for item in self.snapshot["accounts"] if item["id"] == account_id), None)

    def assignment(self, account_id: str, model_id: str, extra: dict | None = None) -> dict:
        account = self.account(account_id) or {}
        model = next((item for item in account.get("models", []) if item["id"] == model_id), {})
        flow = account.get("provider") in FLOW
        result = {"account_id": account_id, "model_id": model_id, "provider": account.get("provider"),
                  "method": account.get("method"), "label": account.get("label"), "state": "ready",
                  "source": model.get("source", "catalog"),
                  "execution": "flow_ready" if flow and model.get("runnable") is True else "provider_fixture_ready"}
        for key in ("quota_summary", "credit_quote", "protocol_state"):
            if key in model:
                result[key] = model[key]
        result.update(extra or {})
        return {key: item for key, item in result.items() if item is not None}

    def api(self, method: str, path: str, body) -> tuple[int, dict]:
        if path == "/api/session":
            return 200, self.fixture["session"]
        if path == "/api/tasks":
            return 200, {"tasks": []}
        if path == "/api/model-workspace":
            return 200, self.snapshot
        prefix = "/api/model-workspace/"
        if method != "POST" or not path.startswith(prefix):
            return 404, error("not_found")
        action = path[len(prefix):]
        body = body if isinstance(body, dict) else {}
        if action == "assign":
            purpose = body.get("purpose")
            if purpose not in PURPOSES:
                return 400, error("invalid_purpose")
            if not body.get("model_id"):
                self.snapshot["assignments"][purpose] = None
                return 200, self.snapshot
            account = self.account(body.get("account_id"))
            if account is None:
                return 400, error("unknown_account")
            if purpose in MEDIA and account.get("method") in TOKEN_PLAN:
                return 400, error("token_plan_media_unsupported")
            self.snapshot["assignments"][purpose] = self.assignment(account["id"], body["model_id"])
            return 200, self.snapshot
        if action == "manual":
            account = self.account(body.get("account_id"))
            purpose = body.get("purpose")
            model_id = str(body.get("model_id") or "").strip()
            if account is None or purpose not in PURPOSES or not model_id:
                return 400, error("invalid_manual_model")
            if purpose in MEDIA and account.get("method") in TOKEN_PLAN:
                return 400, error("token_plan_media_unsupported")
            if purpose in MEDIA and account.get("provider") in FLOW:
                return 400, error("model_workspace_blocked")
            if not any(item["id"] == model_id for item in account["models"]):
                account["models"].append({"id": model_id, "capabilities": [], "source": "manual",
                                          "capability_source": "manual", "manual_purposes": [purpose]})
            return 200, self.snapshot
        if action in ("open", "catalog", "close"):
            return 200, self.snapshot
        return 404, error("not_found")


def make_handler(state: FixtureState):
    class Handler(BaseHTTPRequestHandler):
        server_version = "MediaUiFixture/1"

        def log_message(self, *args) -> None:  # keep the console clean
            pass

        def send_bytes(self, status: int, data: bytes, kind: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def send_json(self, status: int, payload) -> None:
            self.send_bytes(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"), TYPES[".json"])

        def read_body(self):
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b""
            try:
                return json.loads(raw.decode("utf-8")) if raw else {}
            except ValueError:
                return None

        def do_GET(self) -> None:
            self.route("GET", None)

        def do_POST(self) -> None:
            self.route("POST", self.read_body())

        def route(self, method: str, body) -> None:
            path = urlsplit(self.path).path
            if path == "/__test/log":
                with state.lock:
                    return self.send_json(200, list(state.log))
            if path == "/__test/reset" and method == "POST":
                with state.lock:
                    state.reset(body if isinstance(body, dict) else {})
                return self.send_json(200, {"ok": True})
            if path.startswith("/api/"):
                with state.lock:
                    state.log.append({"method": method, "path": path, "body": body})
                    status, payload = state.api(method, path, body)
                    return self.send_json(status, copy.deepcopy(payload))
            if method != "GET":
                return self.send_json(405, error("method_not_allowed"))
            rel = "index.html" if path in ("", "/") else unquote(path.lstrip("/"))
            target = (WEB / rel).resolve()
            if WEB not in target.parents or not target.is_file():
                return self.send_json(404, error("not_found"))
            self.send_bytes(200, target.read_bytes(), TYPES.get(target.suffix.lower(), "application/octet-stream"))

    return Handler


def find_node() -> str | None:
    candidates = [os.environ.get("DT_NODE"), shutil.which("node"), r"C:\Program Files\nodejs\node.exe"]
    return next((item for item in candidates if item and Path(item).is_file()), None)


def find_chrome() -> str | None:
    candidates = [os.environ.get("DT_CHROME"),
                  r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                  r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                  shutil.which("google-chrome"), shutil.which("chromium"), shutil.which("chromium-browser")]
    return next((item for item in candidates if item and Path(item).is_file()), None)


def remove_tree(path: str) -> None:
    for _ in range(20):
        shutil.rmtree(path, ignore_errors=True)
        if not os.path.exists(path):
            return
        time.sleep(0.25)


DRIVER = r'''"use strict";
const {spawn} = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const [origin, chromePath, userDir, shotsDir] = process.argv.slice(2);
const results = [];
const timings = {};
const env = {viewports: [], themes: {}};
const external = [];
const record = (check, name, ok, detail = "") => results.push({check, name, ok: Boolean(ok),
  detail: typeof detail === "string" ? detail : JSON.stringify(detail)});
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const key = (account, model) => JSON.stringify([account, model]);
const lit = (value) => JSON.stringify(value);
const ms = (value) => Math.round(value * 10) / 10;
const TP = "百炼 Token Plan 兼容端点不支持图片或视频生成。请使用单独的 DashScope API Key 或其他支持图片、视频生成的渠道。";
const NOT_WIRED = "当前工作台未接入此连接方式的图片或视频生成。请选择支持相应用途的连接。";
const LANG = key("payg-main", "qwen3.8-max");

async function api(route, body) {
  const response = await fetch(origin + route, body === undefined ? {} : {method: "POST",
    headers: {"content-type": "application/json"}, body: JSON.stringify(body)});
  return response.json();
}
async function posts(base, route) {
  return (await api("/__test/log")).slice(base).filter((item) => item.method === "POST" && item.path === route);
}
const logLength = async () => (await api("/__test/log")).length;

function launch() {
  return new Promise((resolve, reject) => {
    const chrome = spawn(chromePath, ["--headless=new", "--remote-debugging-port=0", "--user-data-dir=" + userDir,
      "--no-first-run", "--no-default-browser-check", "--disable-background-networking", "--disable-component-update",
      "--disable-sync", "--disable-extensions", "--disable-default-apps", "--mute-audio",
      "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1", "about:blank"], {stdio: ["ignore", "ignore", "pipe"]});
    let buffer = "";
    const timer = setTimeout(() => reject(new Error("chrome_start_timeout " + buffer.slice(-300))), 20000);
    chrome.stderr.on("data", (data) => {
      buffer += data;
      const match = buffer.match(/DevTools listening on (ws:\/\/\S+)/);
      if (match) { clearTimeout(timer); resolve({chrome, url: match[1]}); }
    });
    chrome.on("exit", (code) => { clearTimeout(timer); reject(new Error("chrome_exit " + code + " " + buffer.slice(-300))); });
  });
}

class Cdp {
  constructor(url) {
    this.ws = new WebSocket(url);
    this.id = 0;
    this.pending = new Map();
    this.listeners = [];
    this.ws.addEventListener("message", (event) => {
      const message = JSON.parse(typeof event.data === "string" ? event.data : event.data.toString());
      if (message.id && this.pending.has(message.id)) {
        const {resolve, reject} = this.pending.get(message.id);
        this.pending.delete(message.id);
        if (message.error) reject(new Error(message.error.message)); else resolve(message.result);
      } else if (message.method) {
        for (const listener of this.listeners) listener(message);
      }
    });
  }
  open() {
    return new Promise((resolve, reject) => {
      this.ws.addEventListener("open", resolve, {once: true});
      this.ws.addEventListener("error", reject, {once: true});
    });
  }
  send(method, params = {}, sessionId) {
    const id = ++this.id;
    this.ws.send(JSON.stringify({id, method, params, ...(sessionId ? {sessionId} : {})}));
    return new Promise((resolve, reject) => {
      this.pending.set(id, {resolve, reject});
      setTimeout(() => { if (this.pending.delete(id)) reject(new Error("cdp_timeout " + method)); }, 30000);
    });
  }
}

let cdp;
let sid;
const send = (method, params) => cdp.send(method, params, sid);
async function evaluate(expression) {
  const reply = await send("Runtime.evaluate", {expression, awaitPromise: true, returnByValue: true, userGesture: true});
  if (reply.exceptionDetails) throw new Error("eval: " + (reply.exceptionDetails.exception?.description || reply.exceptionDetails.text));
  return reply.result.value;
}
async function waitFor(expression, timeout = 8000) {
  const end = Date.now() + timeout;
  let last;
  while (Date.now() < end) {
    try { last = await evaluate(expression); if (last) return last; } catch (error) { last = error.message; }
    await sleep(50);
  }
  throw new Error("wait_timeout: " + expression.slice(0, 140) + " last=" + JSON.stringify(last));
}
async function press(name) {
  const k = name === "Tab" ? {key: "Tab", code: "Tab", windowsVirtualKeyCode: 9}
    : {key: "Enter", code: "Enter", windowsVirtualKeyCode: 13, text: "\r"};
  await send("Input.dispatchKeyEvent", {type: "keyDown", ...k});
  await send("Input.dispatchKeyEvent", {type: "keyUp", key: k.key, code: k.code, windowsVirtualKeyCode: k.windowsVirtualKeyCode});
  await sleep(60);
}

const PRELUDE = `window.__mc = {
  sel: (p) => document.getElementById("mc-v2-assign-" + p),
  info: (p, k) => { const o = Array.from(window.__mc.sel(p).options).find((item) => item.value === k);
    return o ? {disabled: o.disabled, code: o.dataset.readiness || "", text: o.textContent} : null; },
  text: (id) => { const n = document.getElementById(id); return n ? n.textContent : null; },
  shown: (id) => { const n = document.getElementById(id); return Boolean(n && !n.hidden && n.getClientRects().length); },
  idle: () => !document.getElementById("mc-v2-refresh").disabled,
  cell: (acc, model, col = 3) => { const row = document.querySelector('[data-v2-account="' + acc + '"]'); if (!row) return null;
    const tr = Array.from(row.querySelectorAll("details.ws-model-list tbody tr")).find((r) => r.cells[0].textContent === model);
    return tr ? tr.cells[col].textContent : null; },
  assign: (p, k) => new Promise((resolve) => {
    const status = document.getElementById("mc-v2-assign-status");
    const select = window.__mc.sel(p);
    const t0 = performance.now();
    select.value = k;
    select.dispatchEvent(new Event("change", {bubbles: true}));
    const tick = () => document.getElementById("mc-v2-refresh").disabled ? setTimeout(tick, 5)
      : resolve({ms: performance.now() - t0, status: status.textContent, shown: !status.hidden, value: window.__mc.sel(p).value});
    tick();
  })
}; true`;

async function load() {
  await evaluate("window.__stale = true");
  await send("Page.navigate", {url: origin + "/"});
  await waitFor(`!window.__stale && document.readyState === "complete" && Boolean(document.getElementById("mc-v2-assign-image"))`, 15000);
  await evaluate(PRELUDE);
  await waitFor(`window.__mc.sel("image").options.length > 1 && window.__mc.idle()`, 15000);
  await evaluate(`(() => { const b = document.querySelector('button[data-view="models"]') || document.getElementById("workspace-image-models"); if (b) b.click(); return true; })()`);
  // Entering "models" calls v2Change() synchronously (dt-view handler), which disables #mc-v2-refresh
  // before its request; wait for that refresh to settle (re-enabled + v2Render done) so a later
  // assign() is not dropped by the in-flight guard and the select is not reset under it.
  await waitFor(`window.__mc.shown("mc-v2-assign-image") && window.__mc.shown("mc-v2-assign-video") && window.__mc.idle()`, 8000);
}
async function scenario(options = {}) { await api("/__test/reset", options); await load(); }
const payloadIs = (body, purpose, account, model) => Boolean(body) && body.purpose === purpose
  && body.account_id === account && body.model_id === model && Object.keys(body).length === 3;
async function optionCases(check, cases) {
  for (const [purpose, account, model, blocked, code, fragment] of cases) {
    const info = await evaluate(`window.__mc.info(${lit(purpose)}, ${lit(key(account, model))})`);
    const ok = info && info.disabled === blocked && info.code === code && (!blocked || info.text.includes("不可选"))
      && (!fragment || info.text.includes(fragment));
    record(check, `${purpose} ${account}/${model} ${blocked ? "disabled" : "selectable"} (${code})`, ok, info);
  }
}

async function checkA() {
  await scenario();
  const base = await logLength();
  const image = await evaluate(`window.__mc.assign("image", ${lit(key("payg-main", "wan2.6-t2i"))})`);
  const video = await evaluate(`window.__mc.assign("video", ${lit(key("payg-main", "wan2.7-t2v"))})`);
  timings.assign_image_feedback_ms = ms(image.ms);
  timings.assign_video_feedback_ms = ms(video.ms);
  const state = await evaluate(`({lang: window.__mc.sel("language").value, image: window.__mc.sel("image").value, video: window.__mc.sel("video").value})`);
  let sent = await posts(base, "/api/model-workspace/assign");
  record("a", "image pick POSTs {purpose:image, payg-main, wan2.6-t2i}", payloadIs(sent[0]?.body, "image", "payg-main", "wan2.6-t2i"), sent[0]);
  record("a", "video pick POSTs {purpose:video, payg-main, wan2.7-t2v}", payloadIs(sent[1]?.body, "video", "payg-main", "wan2.7-t2v"), sent[1]);
  record("a", "exactly 2 assign requests, none for language", sent.length === 2, sent.length);
  record("a", "assign feedback in #mc-v2-assign-status", image.status === "已保存此用途。" && image.shown && video.status === "已保存此用途。", [image, video]);
  record("a", "image kept after video pick; language untouched",
    state.image === key("payg-main", "wan2.6-t2i") && state.video === key("payg-main", "wan2.7-t2v") && state.lang === LANG, state);
  const before = await logLength();
  const clear = await evaluate(`window.__mc.assign("image", "")`);
  sent = await posts(before, "/api/model-workspace/assign");
  const snap = await api("/api/model-workspace");
  record("a", "clearing image sends {image,null,null} only; video and language kept",
    sent.length === 1 && payloadIs(sent[0].body, "image", null, null) && clear.status === "此用途已清除。"
    && snap.assignments.image === null && snap.assignments.video?.model_id === "wan2.7-t2v"
    && snap.assignments.language?.model_id === "qwen3.8-max", {sent, status: clear.status});
}

async function checkB() {
  await scenario();
  await optionCases("b", [
    ["image", "flow-ready", "NARWHAL", false, "ready"],
    ["image", "flow-ready", "flow-pending", true, "flow_not_ready"],
    ["image", "flow-ready", "imagen4", true, "model_unsupported"],
    ["image", "flow-ready", "IMAGEN_3_5", true, "model_unsupported"],
    ["image", "flow-busy", "NARWHAL", true, "flow_busy"],
    ["video", "flow-ready", "veo-lite", false, "ready"],
    ["video", "flow-ready", "omni-1.2-flash", false, "protocol_fixture", "协议替身步骤"],
    ["video", "flow-ready", "veo-fast", true, "model_retired", "2026-12-05"],
    ["video", "flow-out", "veo-lite", true, "flow_logged_out"],
  ]);
  const base = await logLength();
  await evaluate(`window.__mc.assign("image", ${lit(key("flow-ready", "NARWHAL"))})`);
  await evaluate(`window.__mc.assign("video", ${lit(key("flow-ready", "omni-1.2-flash"))})`);
  const sent = await posts(base, "/api/model-workspace/assign");
  record("b", "Flow picks POST NARWHAL and omni-1.2-flash with credential not_connected",
    sent.length === 2 && payloadIs(sent[0].body, "image", "flow-ready", "NARWHAL") && payloadIs(sent[1].body, "video", "flow-ready", "omni-1.2-flash"), sent);
  const notes = await evaluate(`({image: window.__mc.text("mc-v2-note-image"), video: window.__mc.text("mc-v2-note-video")})`);
  // S2 mixed-fixture: catalog-fixture workspace, but NARWHAL is a non-fixture Flow binding -> truthful non-runnable copy.
  record("b", "#mc-v2-note-image: non-fixture Flow under catalog fixture is not runnable (S2 mixed-fixture)",
    notes.image === "已保存。当前工作台尚未启用此用途的真实调用。", notes.image);
  // S2 (flow-launch-ui): fixture Video now has a task entry (flow-video-launch-ui), so it claims fixture task use only.
  record("b", "#mc-v2-note-video: synthetic note claims fixture task use, no live-charge claim", notes.video.includes("可在商品任务中确认后使用。")
    && notes.video.includes("当前为协议替身步骤，不会发起真实调用。") && !notes.video.includes("商品任务暂未开放此用途的入口。") && !notes.video.includes("每次生成前仍需本人确认"), notes.video);
  await scenario({fixture: false, assignments: {image: {account_id: "flow-ready", model_id: "NARWHAL"}, video: {account_id: "flow-ready", model_id: "veo-lite"}}});
  const live = await evaluate(`({image: window.__mc.text("mc-v2-note-image"), video: window.__mc.text("mc-v2-note-video")})`);
  // S2 (flow-launch-ui): live Flow has no reviewed launch route, so it must not promise generation.
  const S2_OFF = "已保存。当前工作台尚未启用此用途的真实调用。";
  record("b", "non-fixture snapshot: truthful not-wired note, no live or synthetic claim (S2)",
    [live.image, live.video].every((text) => text === S2_OFF), live);
}

async function checkC() {
  await scenario();
  await optionCases("c", [
    ["image", "tp-personal", "wan2.7-image", true, "token_plan_media_unsupported"],
    ["image", "payg-caller", "wan2.6-t2i", true, "caller_restricted", "不可选 · "],
    ["image", "openai-main", "gpt-image-2", true, "not_wired"],
    ["image", "custom-main", "custom-image-1", true, "not_wired"],
    ["image", "payg-main", "wan2.7-image", true, "not_wired", "不可选 · "],
    ["image", "payg-main", "wan2.6-t2i", false, "ready"],
    ["video", "payg-main", "wan2.7-t2v", false, "ready"],
    ["image", "payg-off", "wan2.6-t2i", true, "credential_required", "不可选 · "],
    ["image", "payg-ent", "ent-unverified-image", false, "entitlement_unverified", "账号调用权限尚未验证。"],
    ["video", "payg-ent", "ent-rejected-video", true, "entitlement_rejected", "替身服务商返回"],
    ["image", "payg-ent", "fixture-image", false, "protocol_fixture", "协议替身步骤"],
  ]);
  const support = await evaluate(`({image: window.__mc.text("mc-v2-support-image"), video: window.__mc.text("mc-v2-support-video"),
    imageShown: window.__mc.shown("mc-v2-support-image"), videoShown: window.__mc.shown("mc-v2-support-video")})`);
  record("c", "#mc-v2-support-image lists Token Plan + not-wired reasons", support.imageShown && support.image.includes(TP) && support.image.includes(NOT_WIRED), support.image);
  record("c", "#mc-v2-support-video lists rejected + retired reasons", support.videoShown && support.video.includes("替身服务商返回") && support.video.includes("2026-12-05"), support.video);
  const cells = [
    ["tp-personal", "wan2.7-image", "不可选 · " + TP],
    ["tp-team", "team-unknown-image", "不可选 · " + TP],
    ["openai-main", "gpt-image-2", "不可选 · " + NOT_WIRED],
    ["custom-main", "custom-image-1", "不可选 · " + NOT_WIRED],
    ["payg-main", "wan2.7-image", "不可选 · "],
    ["payg-off", "wan2.6-t2i", "不可选 · "],
    ["payg-caller", "wan2.6-t2i", "不可选 · "],
    ["payg-ent", "ent-unverified-image", "账号调用权限尚未验证。"],
    ["payg-ent", "ent-rejected-video", "不可选 · 替身服务商返回"],
    ["payg-ent", "fixture-image", "协议替身步骤，不会发起真实调用。"],
    ["flow-ready", "veo-fast", "不可选 · 此模型"],
    ["flow-ready", "imagen4", "不可选 · Google Flow 不支持此模型。"],
    ["flow-out", "veo-lite", "不可选 · "],
    ["payg-main", "wan2.6-t2i", "调用权限未验证"],
  ];
  for (const [account, model, prefix] of cells) {
    const text = await evaluate(`window.__mc.cell(${lit(account)}, ${lit(model)})`);
    record("c", `table 验证状态 ${account}/${model}`, typeof text === "string" && text.startsWith(prefix)
      && (model !== "veo-fast" || text.includes("2026-12-05 停用")), text);
  }
}

async function checkD() {
  await scenario({assignments: {image: {account_id: "payg-main", model_id: "wan2.6-t2i"}}});
  const tp = await evaluate(`["image", "video"].flatMap((p) => Array.from(window.__mc.sel(p).options)
    .filter((o) => o.value.startsWith('["tp-')).map((o) => ({p, value: o.value, disabled: o.disabled, code: o.dataset.readiness})))`);
  record("d", "all 7 Token Plan media options disabled (personal + team, runnable/manual included)",
    tp.length === 7 && tp.every((o) => o.disabled && o.code === "token_plan_media_unsupported"), tp);
  const base = await logLength();
  const tries = [["image", "tp-personal", "wan2.7-image-pro", key("payg-main", "wan2.6-t2i")], ["image", "tp-team", "team-unknown-image", key("payg-main", "wan2.6-t2i")],
    ["video", "tp-team", "wan3.0-video", ""], ["video", "tp-personal", "wan3.0-video", ""]];
  for (const [purpose, account, model, saved] of tries) {
    const result = await evaluate(`window.__mc.assign(${lit(purpose)}, ${lit(key(account, model))})`);
    timings.guard_revert_feedback_ms = Math.max(timings.guard_revert_feedback_ms || 0, ms(result.ms));
    record("d", `programmatic change to ${account}/${model} reverted with reason`, result.value === saved && result.shown && result.status === TP, result);
  }
  record("d", "0 /assign requests for blocked Token Plan picks", (await posts(base, "/api/model-workspace/assign")).length === 0);
  const manual = [["tp-personal", "wan2.7-image-pro", "image", TP], ["tp-team", "wan3.0-video", "video", TP],
    ["flow-ready", "narwhal-manual", "image", "Google Flow 模型只能从已就绪的目录中选择，不能手动填入。"]];
  for (const [account, model, purpose, reason] of manual) {
    await evaluate(`(() => { const f = document.querySelector('[data-v2-manual="${account}"]'); f.elements.model_id.value = ${lit(model)};
      f.elements.purpose.value = ${lit(purpose)}; f.elements.purpose.dispatchEvent(new Event("change", {bubbles: true})); f.elements.model_id.focus(); return true; })()`);
    await press("Enter");
    const after = await evaluate(`({guard: window.__mc.text("mc-v2-manual-guard-${account}"), shown: window.__mc.shown("mc-v2-manual-guard-${account}"),
      focus: document.activeElement?.name, form: document.activeElement?.closest?.("[data-v2-manual]")?.dataset.v2Manual})`);
    record("d", `manual ${purpose} on ${account} blocked by #mc-v2-manual-guard-${account}`, after.shown && after.guard === reason && after.focus === "purpose" && after.form === account, after);
  }
  record("d", "0 /manual requests for Token Plan and Flow media entries", (await posts(base, "/api/model-workspace/manual")).length === 0);
  const control = await logLength();
  await evaluate(`(() => { const f = document.querySelector('[data-v2-manual="payg-main"]'); f.elements.model_id.value = "manual-language-control";
    f.elements.purpose.value = "language"; f.elements.purpose.dispatchEvent(new Event("change", {bubbles: true})); f.elements.model_id.focus(); return true; })()`);
  await press("Enter");
  await waitFor(`window.__mc.idle()`);
  const sent = await posts(control, "/api/model-workspace/manual");
  record("d", "control: keyboard Enter does submit an allowed language entry (proves the 0 counts)",
    sent.length === 1 && sent[0].body?.purpose === "language" && sent[0].body?.model_id === "manual-language-control", sent);
}

const SAVED = [
  {image: {account_id: "payg-off", model_id: "wan2.6-t2i", state: "credential_required"},
   video: {account_id: "flow-ready", model_id: "veo-fast", state: "ready", execution: "flow_ready"},
   expect: {image: ["credential_required", "mc-v2-provider"], video: ["model_retired", "mc-v2-assign-video"]}},
  {image: {account_id: "flow-ready", model_id: "flow-pending", state: "flow_not_ready"},
   video: {account_id: "flow-out", model_id: "veo-lite", state: "ready", execution: "flow_ready"},
   expect: {image: ["flow_not_ready", "mc-v2-provider"], video: ["flow_logged_out", "mc-v2-provider"]}},
  {image: {account_id: "payg-caller", model_id: "wan2.6-t2i", state: "caller_restricted"},
   video: {account_id: "payg-main", model_id: "wan-gone-video", state: "model_unavailable"},
   expect: {image: ["caller_restricted", "mc-v2-assign-image"], video: ["model_unavailable", "mc-v2-assign-video"]}},
  {image: {account_id: "payg-ent", model_id: "ent-rejected-runnable-image", state: "entitlement_rejected"},
   video: {account_id: "payg-main", model_id: "wan-retiring-video", state: "ready", execution: "provider_ready"},
   expect: {image: ["entitlement_rejected", "mc-v2-assign-image"], video: ["model_retired", "mc-v2-assign-video"]}},
];

// Track A Round 2 probes (Role 1 remediation items 1-3): blocks at every level, row-only positive decision.
async function checkR() {
  await scenario();
  await optionCases("r", [
    ["image", "flow-missing", "NARWHAL", true, "flow_not_ready"],
    ["video", "flow-unknown", "veo-lite", true, "flow_not_ready"],
    ["image", "flow-busy", "NARWHAL", true, "flow_busy"],
    ["video", "flow-ready", "veo-shared-only", true, "flow_not_ready"],
    ["image", "payg-shared", "shared-only-image", true, "not_wired"],
    ["image", "payg-ent", "ent-rejected-runnable-image", true, "entitlement_rejected"],
    ["image", "payg-ent", "ent-rejected-bare-image", true, "entitlement_rejected"],
    ["image", "payg-main", "wan-wired-claim-image", true, "not_wired"],
    ["video", "payg-main", "wan-retiring-video", true, "model_retired"],
    ["image", "payg-main", "wan2.6-t2i", false, "ready"],
    ["video", "payg-main", "wan2.7-t2v", false, "ready"],
    ["video", "payg-main", "wan2.7-t2v-2026-06-12", false, "ready"],
    ["image", "flow-ready", "flow-curated-image", false, "ready"],
    ["video", "payg-ent", "fixture-unverified-video", false, "protocol_fixture", "协议替身步骤，不会发起真实调用。账号调用权限尚未验证。"],
  ]);
  const base = await logLength();
  const blocked = [["image", "flow-missing", "NARWHAL"], ["video", "flow-unknown", "veo-lite"], ["image", "flow-busy", "NARWHAL"],
    ["video", "flow-ready", "veo-shared-only"], ["image", "payg-shared", "shared-only-image"],
    ["image", "payg-ent", "ent-rejected-runnable-image"], ["image", "payg-ent", "ent-rejected-bare-image"],
    ["image", "payg-main", "wan-wired-claim-image"], ["video", "payg-main", "wan-retiring-video"]];
  for (const [purpose, account, model] of blocked) {
    const result = await evaluate(`window.__mc.assign(${lit(purpose)}, ${lit(key(account, model))})`);
    record("r", `programmatic change to ${account}/${model} reverted with reason`, result.value === "" && result.shown && Boolean(result.status), result);
  }
  record("r", "0 /assign requests for all blocked probes", (await posts(base, "/api/model-workspace/assign")).length === 0);
  const prov = await evaluate(`({curated: window.__mc.cell("flow-ready", "flow-curated-image", 2), fixture: window.__mc.cell("payg-ent", "fixture-unverified-video", 2),
    fixtureState: window.__mc.cell("payg-ent", "fixture-unverified-video", 3)})`);
  record("r", "table 来源 shows curated provenance", prov.curated === "官方参考 · 未验证", prov);
  record("r", "table 来源/验证状态 keep protocol fixture + unverified visible", prov.fixture === "协议替身 · 合成条目"
    && prov.fixtureState.includes("协议替身步骤") && prov.fixtureState.includes("账号调用权限尚未验证。"), prov);
  const support = await evaluate(`window.__mc.text("mc-v2-support-image")`);
  record("r", "#mc-v2-support-image states the not-wired sentence once", support.split(NOT_WIRED).length - 1 === 1, support);
  await scenario({fixture: false, assignments: {video: {account_id: "payg-ent", model_id: "fixture-unverified-video"}}});
  const snap = await api("/api/model-workspace");
  const live = await evaluate(`({option: window.__mc.info("video", ${lit(key("payg-ent", "fixture-unverified-video"))}),
    source: window.__mc.cell("payg-ent", "fixture-unverified-video", 2), state: window.__mc.cell("payg-ent", "fixture-unverified-video", 3),
    note: window.__mc.text("mc-v2-note-video"), value: window.__mc.sel("video").value})`);
  record("r", "snapshot.fixture === false: per-model protocol fixture stays synthetic in option, table and note",
    snap.fixture === false && live.option && !live.option.disabled && live.option.text.includes("协议替身步骤")
    && live.option.text.includes("账号调用权限尚未验证。") && live.source === "协议替身 · 合成条目"
    && live.state.includes("协议替身步骤") && live.note.includes("协议替身步骤，不会发起真实调用。")
    && !live.note.includes("每次生成前仍需本人确认"), {fixture: snap.fixture, ...live});
}

// Track A Round 3 probes (Role 1 Round 2 items 1-3): runnable-only positive, multi-level retirement, fixture-first provenance.
async function checkR3() {
  await scenario();
  const blocked = [
    ["video", "flow-ready", "veo-exec-only", "flow_not_ready"],
    ["video", "flow-ready", "veo-readiness-only", "flow_not_ready"],
    ["video", "flow-ready", "veo-readiness-obj", "flow_not_ready"],
    ["video", "payg-main", "wan-exec-only-video", "not_wired"],
    ["video", "payg-main", "wan-readiness-only-video", "not_wired"],
    ["video", "payg-shared", "wan2.7-t2v", "not_wired"],
    ["video", "payg-retiring", "acct-retiring-video", "model_retired"],
    ["video", "payg-purpose-retire", "purpose-retire-video", "model_retired", "2026-12-05"],
  ];
  await optionCases("r3", blocked.map(([p, a, m, code, frag]) => [p, a, m, true, code, frag]));
  const base = await logLength();
  for (const [purpose, account, model] of blocked) {
    const result = await evaluate(`window.__mc.assign(${lit(purpose)}, ${lit(key(account, model))})`);
    record("r3", `programmatic change to ${account}/${model} reverted with reason`, result.value === "" && result.shown && Boolean(result.status), result);
  }
  record("r3", "0 /assign requests for all Round 3 blocked probes", (await posts(base, "/api/model-workspace/assign")).length === 0);
  const curated = await evaluate(`window.__mc.info("image", ${lit(key("flow-ready", "flow-curated-image"))})`);
  record("r3", "flow-curated-image dropdown option shows 官方参考 · 未验证", Boolean(curated) && curated.text.includes("官方参考 · 未验证"), curated);
  await scenario({fixture: false});
  const snap = await api("/api/model-workspace");
  const manual = await evaluate(`({option: window.__mc.info("image", ${lit(key("payg-ent", "manual-fixture-image"))}),
    source: window.__mc.cell("payg-ent", "manual-fixture-image", 2)})`);
  record("r3", "snapshot.fixture === false: manual + protocol_fixture row labelled synthetic in option and 来源",
    snap.fixture === false && Boolean(manual.option) && manual.option.text.includes("协议替身 · 合成条目")
    && !manual.option.text.includes("手动填入") && manual.source === "协议替身 · 合成条目", {fixture: snap.fixture, ...manual});
}

// Track A Round 4 probes (Role 1 Round 3 items 1-3): non-boolean legacy runnable, parent-level not_wired,
// effective fixture provenance across option / 来源 / saved note, and catalog_source fallback.
async function checkR4() {
  await scenario();
  const blocked = [
    ["video", "payg-nonbool", "wan2.7-t2v"], ["image", "payg-nonbool", "wan2.6-t2i"], ["video", "payg-nonbool", "wan2.7-t2v-2026-06-12"],
    ["video", "payg-nonbool2", "wan2.7-t2v"], ["image", "payg-nonbool2", "wan2.6-t2i"], ["video", "payg-nonbool2", "wan2.7-t2v-2026-06-12"],
    ["video", "payg-acct-notwired", "acct-notwired-video"], ["video", "payg-purpose-notwired", "pnw-video"],
  ];
  await optionCases("r4", blocked.map(([p, a, m]) => [p, a, m, true, "not_wired"]));
  await optionCases("r4", [["image", "payg-purpose-notwired", "pnw-image", false, "ready"]]);
  const base = await logLength();
  for (const [purpose, account, model] of blocked) {
    const result = await evaluate(`window.__mc.assign(${lit(purpose)}, ${lit(key(account, model))})`);
    record("r4", `programmatic change to ${account}/${model} reverted with reason`, result.value === "" && result.shown && Boolean(result.status), result);
  }
  record("r4", "0 /assign requests for all Round 4 blocked probes", (await posts(base, "/api/model-workspace/assign")).length === 0);
  const legacy = await evaluate(`window.__mc.info("video", ${lit(key("payg-main", "wan2.7-t2v"))})`);
  record("r4", "unannotated legacy payg-main/wan2.7-t2v stays enabled", Boolean(legacy) && legacy.disabled === false, legacy);
  const base2 = await logLength();
  await evaluate(`window.__mc.assign("video", ${lit(key("payg-main", "wan2.7-t2v"))})`);
  await evaluate(`window.__mc.assign("image", ${lit(key("payg-purpose-notwired", "pnw-image"))})`);
  const sent = await posts(base2, "/api/model-workspace/assign");
  record("r4", "unannotated legacy wan2.7-t2v and unaffected image purpose on not_wired-video account assign (2 /assign)",
    sent.length === 2 && payloadIs(sent[0]?.body, "video", "payg-main", "wan2.7-t2v")
    && payloadIs(sent[1]?.body, "image", "payg-purpose-notwired", "pnw-image"), sent);
  await scenario({fixture: false, assignments: {image: {account_id: "payg-purpose-fixture", model_id: "pf-manual-image", execution: "flow_ready"}}});
  const snap = await api("/api/model-workspace");
  const saved = snap.assignments.image || {};
  const view = await evaluate(`({option: window.__mc.info("image", ${lit(key("payg-purpose-fixture", "pf-manual-image"))}),
    source: window.__mc.cell("payg-purpose-fixture", "pf-manual-image", 2), note: window.__mc.text("mc-v2-note-image"),
    ws: window.__mc.info("image", ${lit(key("payg-catalog-ws", "ws-omit-image"))}), wsCell: window.__mc.cell("payg-catalog-ws", "ws-omit-image", 2),
    cur: window.__mc.info("video", ${lit(key("payg-catalog-curated", "cur-omit-video"))}), curCell: window.__mc.cell("payg-catalog-curated", "cur-omit-video", 2)})`);
  record("r4", "snapshot.fixture === false; saved assignment carries no fixture keys",
    snap.fixture === false && saved.execution === "flow_ready" && saved.protocol_state === undefined && saved.source !== "fixture", saved);
  record("r4", "purpose-level protocol_fixture manual row: option + 来源 show 协议替身 · 合成条目",
    Boolean(view.option) && view.option.text.includes("协议替身 · 合成条目") && !view.option.text.includes("手动填入")
    && view.source === "协议替身 · 合成条目", view);
  record("r4", "saved purpose-level fixture note is synthetic, never production confirmation",
    typeof view.note === "string" && view.note.includes("当前为协议替身步骤，不会发起真实调用。")
    && !view.note.includes("每次生成前仍需本人确认，提交后无法取消。"), view.note);
  record("r4", "omitted model.source falls back to catalog_source workspace (option + 来源)",
    Boolean(view.ws) && view.ws.text.includes("接口返回 · 工作空间目录") && view.wsCell === "接口返回 · 工作空间目录", [view.ws, view.wsCell]);
  record("r4", "omitted model.source falls back to catalog_source curated (option + 来源)",
    Boolean(view.cur) && view.cur.text.includes("官方参考 · 未验证") && view.curCell === "官方参考 · 未验证", [view.cur, view.curCell]);
}

// Track A Round 5 probe (Role 1 Round 4 finding): v2TaskLabel calls v2Execution without `ready`, so a
// catalog-row-only fixture marker must still resolve via v2MediaReadiness in Product/Video task views.
const SYNTH = "当前为协议替身步骤，不会发起真实调用。";
const LIVE = "每次生成前仍需本人确认，提交后无法取消。";
async function taskViews() {
  await evaluate(`(() => { for (const id of ["workspace-image-new", "workspace-video-new"]) { const box = document.getElementById(id);
    box.checked = true; box.dispatchEvent(new Event("change", {bubbles: true})); } return true; })()`);
  await sleep(80);
  return evaluate(`({noteImage: window.__mc.text("mc-v2-note-image"), noteVideo: window.__mc.text("mc-v2-note-video"),
    summary: window.__mc.text("workspace-image-summary"), imageNeed: window.__mc.text("workspace-image-need"),
    videoNeed: window.__mc.text("workspace-video-need"), ops: window.__mc.text("workspace-task-provider-operations")})`);
}
async function checkR5() {
  const strip = {source: "catalog", protocol_state: null, execution: "flow_ready"};
  await scenario({fixture: false, assignments: {
    image: {account_id: "payg-ent", model_id: "fixture-image", ...strip},
    video: {account_id: "flow-ready", model_id: "omni-1.2-flash", ...strip}}});
  const snap = await api("/api/model-workspace");
  const img = snap.assignments.image || {}, vid = snap.assignments.video || {};
  record("r5", "snapshot.fixture === false; image/video assignments carry no fixture keys (marker only on catalog row)",
    snap.fixture === false && [img, vid].every((a) => a.execution === "flow_ready" && a.source !== "fixture"
      && a.protocol_state === undefined) && img.model_id === "fixture-image" && vid.model_id === "omni-1.2-flash", [img, vid]);
  const fx = await taskViews();
  const synthetic = (text) => typeof text === "string" && text.includes(SYNTH) && !text.includes(LIVE);
  record("r5", "row-only fixture: Model Connections image + video notes synthetic", synthetic(fx.noteImage) && synthetic(fx.noteVideo), fx);
  record("r5", "row-only fixture: #workspace-image-summary synthetic (image-new checked)",
    synthetic(fx.summary) && fx.summary.includes("fixture-image"), fx.summary);
  record("r5", "row-only fixture: #workspace-image-need synthetic", synthetic(fx.imageNeed), fx.imageNeed);
  record("r5", "row-only fixture: #workspace-video-need synthetic", synthetic(fx.videoNeed) && fx.videoNeed.includes("omni-1.2-flash"), fx.videoNeed);
  record("r5", "row-only fixture: task provider operations image/video labels synthetic, never production",
    typeof fx.ops === "string" && fx.ops.includes("fixture-image") && fx.ops.includes("omni-1.2-flash")
    && fx.ops.split(SYNTH).length - 1 >= 2 && !fx.ops.includes(LIVE), fx.ops);
  await scenario({fixture: false, assignments: {
    image: {account_id: "flow-ready", model_id: "NARWHAL", ...strip},
    video: {account_id: "flow-ready", model_id: "veo-lite", ...strip}}});
  const prod = await taskViews();
  // S2 (flow-launch-ui): production Flow without a wired launch route shows the truthful not-wired note.
  const live = (text) => typeof text === "string" && text.includes("当前工作台尚未启用此用途的真实调用。")
    && !text.includes(LIVE) && !text.includes("协议替身");
  record("r5", "production control: Model Connections image + video notes truthful not-wired (S2)", live(prod.noteImage) && live(prod.noteVideo), prod);
  record("r5", "production control: #workspace-image-summary truthful not-wired (S2)", live(prod.summary), prod.summary);
  record("r5", "production control: #workspace-image-need + #workspace-video-need truthful not-wired (S2)",
    live(prod.imageNeed) && live(prod.videoNeed), [prod.imageNeed, prod.videoNeed]);
  record("r5", "0 /assign requests during Round 5 task-view probes", (await posts(0, "/api/model-workspace/assign")).length === 0);
}

async function checkE() {
  for (const item of SAVED) {
    await scenario({assignments: {image: item.image, video: item.video}});
    await evaluate(`(() => { document.getElementById("mc-v2-label").value = "draft-label";
      const f = document.querySelector('[data-v2-manual="payg-main"]'); f.elements.model_id.value = "draft-keep"; f.elements.purpose.value = "language"; return true; })()`);
    const before = (await api("/api/model-workspace")).assignments;
    const base = await logLength();
    for (const purpose of ["image", "video"]) {
      const saved = item[purpose];
      const [code, target] = item.expect[purpose];
      const view = await evaluate(`(() => { const s = window.__mc.sel(${lit(purpose)}); const o = s.options[s.selectedIndex];
        const r = document.getElementById("mc-v2-repair-${purpose}");
        return {value: s.value, optionDisabled: Boolean(o && o.disabled), optionText: o ? o.textContent : "", note: window.__mc.text("mc-v2-note-${purpose}"),
          repairShown: window.__mc.shown("mc-v2-repair-${purpose}"), code: r ? r.dataset.code : null}; })()`);
      record("e", `${purpose} saved ${saved.model_id} stays visible, 未自动替换, Repair code ${code}`,
        view.value === key(saved.account_id, saved.model_id) && view.optionDisabled && view.optionText.includes(saved.model_id)
        && view.note.includes("已保存 " + saved.model_id) && view.note.includes("未自动替换") && view.repairShown && view.code === code, view);
      const click = await evaluate(`(() => { document.activeElement?.blur?.(); const t0 = performance.now();
        document.getElementById("mc-v2-repair-${purpose}").click();
        return {ms: performance.now() - t0, focus: document.activeElement?.id, status: window.__mc.text("mc-v2-assign-status"), shown: window.__mc.shown("mc-v2-assign-status")}; })()`);
      timings.repair_click_feedback_ms = Math.max(timings.repair_click_feedback_ms || 0, ms(click.ms));
      record("e", `${purpose} Repair click → focus #${target} + status`, click.focus === target && click.shown && click.status.includes("保持不变"), click);
      await evaluate(`(() => { document.activeElement?.blur?.(); document.getElementById("mc-v2-repair-${purpose}").focus(); return document.activeElement.id; })()`);
      await press("Enter");
      const key2 = await evaluate(`({focus: document.activeElement?.id, status: window.__mc.text("mc-v2-assign-status")})`);
      record("e", `${purpose} Repair Enter key → focus #${target}`, key2.focus === target && key2.status.includes("保持不变"), key2);
    }
    const after = (await api("/api/model-workspace")).assignments;
    const writes = (await api("/__test/log")).slice(base).filter((entry) => entry.method === "POST");
    const drafts = await evaluate(`(() => { const f = document.querySelector('[data-v2-manual="payg-main"]');
      return {label: document.getElementById("mc-v2-label").value, model: f.elements.model_id.value, purpose: f.elements.purpose.value}; })()`);
    record("e", `${item.expect.image[0]}+${item.expect.video[0]}: saved assignments and drafts unchanged, 0 writes`,
      JSON.stringify(before) === JSON.stringify(after) && writes.length === 0 && drafts.label === "draft-label"
      && drafts.model === "draft-keep" && drafts.purpose === "language", {writes: writes.length, drafts});
  }
}

async function checkF() {
  await scenario({assignments: {image: SAVED[0].image, video: SAVED[0].video}});
  const combos = [[1280, "light", "no-preference"], [1280, "dark", "reduce"], [360, "light", "reduce"], [360, "dark", "no-preference"]];
  for (const [width, scheme, motion] of combos) {
    const label = `${width}px ${scheme} ${motion}`;
    await send("Emulation.setDeviceMetricsOverride", {width, height: 900, deviceScaleFactor: 1, mobile: width < 600});
    await send("Emulation.setEmulatedMedia", {features: [{name: "prefers-color-scheme", value: scheme}, {name: "prefers-reduced-motion", value: motion}]});
    await sleep(250);
    await evaluate(`document.getElementById("mc-v2-assign-image").scrollIntoView({block: "center"}); true`);
    await sleep(100);
    const layout = await evaluate(`(() => { const d = document.documentElement;
      const ids = ["mc-v2-provider", "mc-v2-assign-language", "mc-v2-assign-image", "mc-v2-repair-image", "mc-v2-note-image",
        "mc-v2-support-image", "mc-v2-assign-video", "mc-v2-repair-video", "mc-v2-note-video", "mc-v2-assign-status"];
      const controls = ids.map((id) => { const n = document.getElementById(id); if (!n || n.hidden) return null; const r = n.getBoundingClientRect();
        return r.width ? {id, left: Math.round(r.left), right: Math.round(r.right)} : null; }).filter(Boolean);
      return {scrollWidth: d.scrollWidth, clientWidth: d.clientWidth, innerWidth: window.innerWidth, controls,
        dark: matchMedia("(prefers-color-scheme: dark)").matches, reduce: matchMedia("(prefers-reduced-motion: reduce)").matches,
        bg: getComputedStyle(document.body).backgroundColor, color: getComputedStyle(document.body).color,
        selectBg: getComputedStyle(document.getElementById("mc-v2-assign-image")).backgroundColor}; })()`);
    env.viewports.push({label, scrollWidth: layout.scrollWidth, clientWidth: layout.clientWidth});
    env.themes[label] = {bg: layout.bg, color: layout.color, selectBg: layout.selectBg};
    const outside = layout.controls.filter((c) => c.left < 0 || c.right > layout.innerWidth);
    record("f", `${label}: no horizontal overflow`, layout.scrollWidth <= layout.clientWidth, {scrollWidth: layout.scrollWidth, clientWidth: layout.clientWidth});
    record("f", `${label}: ${layout.controls.length} controls inside viewport`, layout.controls.length >= 8 && outside.length === 0, outside);
    record("f", `${label}: media query emulation applied`, layout.dark === (scheme === "dark") && layout.reduce === (motion === "reduce"), layout);
    const shot = await send("Page.captureScreenshot", {format: "png"});
    fs.writeFileSync(path.join(shotsDir, `f-${width}-${scheme}-${motion}.png`), Buffer.from(shot.data, "base64"));
    await evaluate(`document.getElementById("mc-v2-assign-language").focus(); true`);
    const order = [await evaluate("document.activeElement.id")];
    const t0 = Date.now();
    for (let index = 0; index < 4; index += 1) { await press("Tab"); order.push(await evaluate("document.activeElement.id")); }
    timings["tab_step_ms_" + width] = Math.round((Date.now() - t0) / 4);
    const expected = ["mc-v2-assign-language", "mc-v2-assign-image", "mc-v2-repair-image", "mc-v2-assign-video", "mc-v2-repair-video"];
    record("f", `${label}: Tab order language → image → repair-image → video → repair-video`, JSON.stringify(order) === JSON.stringify(expected), order);
    const repair = await evaluate(`(() => { document.activeElement?.blur?.(); document.getElementById("mc-v2-repair-image").click(); return document.activeElement?.id; })()`);
    record("f", `${label}: Repair moves focus synchronously to #mc-v2-provider`, repair === "mc-v2-provider", repair);
  }
  const light = env.themes["1280px light no-preference"];
  const dark = env.themes["1280px dark reduce"];
  env.theme_follows_scheme = Boolean(light && dark && (light.bg !== dark.bg || light.color !== dark.color));
  await send("Emulation.setEmulatedMedia", {features: []});
}

(async () => {
  let chrome;
  try {
    const launched = await launch();
    chrome = launched.chrome;
    cdp = new Cdp(launched.url);
    await cdp.open();
    env.chrome = (await cdp.send("Browser.getVersion")).product;
    const {targetId} = await cdp.send("Target.createTarget", {url: "about:blank"});
    sid = (await cdp.send("Target.attachToTarget", {targetId, flatten: true})).sessionId;
    cdp.listeners.push((message) => {
      if (message.method !== "Network.requestWillBeSent" || message.sessionId !== sid) return;
      const url = message.params.request.url;
      if (!url.startsWith(origin) && !/^(data|about|blob|chrome|devtools):/.test(url)) external.push(url);
    });
    await send("Page.enable");
    await send("Network.enable");
    await send("Runtime.enable");
    await send("Emulation.setDeviceMetricsOverride", {width: 1280, height: 900, deviceScaleFactor: 1, mobile: false});
    for (const [name, run] of [["a", checkA], ["b", checkB], ["c", checkC], ["d", checkD], ["e", checkE], ["f", checkF], ["r", checkR], ["r3", checkR3], ["r4", checkR4], ["r5", checkR5]]) {
      try { await run(); } catch (error) { record(name, "section completed", false, error.message); }
    }
    record("net", "zero non-loopback requests from the page", external.length === 0, external.slice(0, 5));
  } catch (error) {
    record("setup", "browser setup", false, error.stack || error.message);
  } finally {
    try { await Promise.race([cdp?.send("Browser.close"), sleep(3000)]); } catch {}
    try { cdp?.ws.close(); } catch {}
    if (chrome && chrome.exitCode === null) {
      chrome.kill();
      await new Promise((resolve) => { chrome.once("exit", resolve); setTimeout(resolve, 5000); });
    }
  }
  process.stdout.write(JSON.stringify({env, timings, results}) + "\n");
})();
'''


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--evidence-dir", help="optional directory for report.json and screenshots (outside the repo)")
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    node, chrome = find_node(), find_chrome()
    if not node or not chrome:
        print(f"NOT RUN: node={node!r} chrome={chrome!r} (set DT_NODE / DT_CHROME)")
        return 2
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    state = FixtureState(fixture)
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state))
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    temp = tempfile.mkdtemp(prefix="dt-media-ui-")
    report: dict = {"env": {}, "timings": {}, "results": []}
    try:
        thread.start()
        origin = f"http://127.0.0.1:{server.server_address[1]}"
        driver = Path(temp) / "driver.cjs"
        driver.write_text(DRIVER, encoding="utf-8")
        profile = Path(temp) / "chrome-profile"
        shots = Path(temp) / "shots"
        profile.mkdir()
        shots.mkdir()
        started = time.perf_counter()
        try:
            proc = subprocess.run([node, str(driver), origin, chrome, str(profile), str(shots)], cwd=temp,
                                  capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=420)
            lines = [line for line in proc.stdout.splitlines() if line.startswith("{")]
            if lines:
                report = json.loads(lines[-1])
            else:
                report["results"].append({"check": "setup", "name": "driver output", "ok": False,
                                          "detail": (proc.stderr or proc.stdout)[-1200:]})
        except subprocess.TimeoutExpired:
            report["results"].append({"check": "setup", "name": "driver finished in 420 s", "ok": False, "detail": "timeout"})
        report["env"]["os"] = f"{platform.system()} {platform.release()} ({platform.version()})"
        report["env"]["python"] = platform.python_version()
        report["env"]["origin"] = "http://127.0.0.1:<ephemeral>"
        report["timings"]["total_run_s"] = round(time.perf_counter() - started, 1)
        if args.evidence_dir:
            evidence = Path(args.evidence_dir)
            evidence.mkdir(parents=True, exist_ok=True)
            for shot in shots.glob("*.png"):
                shutil.copy2(shot, evidence / shot.name)
            (evidence / "media-connections-ui-report.json").write_text(
                json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    finally:
        server.shutdown()
        server.server_close()
        remove_tree(temp)
    results = report.get("results", [])
    for item in results:
        line = f"{'PASS' if item['ok'] else 'FAIL'} [{item['check']}] {item['name']}"
        if not item["ok"] and item.get("detail"):
            line += f" :: {item['detail'][:600]}"
        print(line)
    env = report.get("env", {})
    print(f"ENV os={env.get('os')} chrome={env.get('chrome')} python={env.get('python')}")
    print("ENV viewports=" + json.dumps(env.get("viewports", []), ensure_ascii=False))
    print("ENV theme_follows_scheme=" + json.dumps(env.get("theme_follows_scheme")))
    print("TIMINGS " + json.dumps(report.get("timings", {}), ensure_ascii=False))
    passed = sum(1 for item in results if item["ok"])
    failed = len(results) - passed
    print(json.dumps({"passed": passed, "failed": failed}))
    return 0 if results and failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
