"use strict";

// M1-P draft preview & revision history verifier (slice 2).
// Spec: work/2026-12-12/m1-wave5/m1-p-evidence/00-interaction-spec-and-gap.md (r2) §10; plan final-plan-r1.md line 126.
// Three throwaway workbenches ("main", "race", "fail"), each on its own QA profile and free port (never 8788), served
// by an inline Python harness that provisions the merged M1-L2 draft route exactly as verify_m1_draft_route.py does
// (DraftRouteTest.provision) with an injected m1_clock (Python-only hook, never over HTTP). The server runs as merged;
// delayed and failing responses come only from client-side CDP Fetch interception. Every check prints a PASS line;
// every line-126 item must collect at least one PASS. Node built-ins, project Python and an installed browser only.
// Exit 0 = all assertions passed.

const assert = require("node:assert/strict");
const {spawn} = require("node:child_process");
const crypto = require("node:crypto");
const fs = require("node:fs");
const net = require("node:net");
const os = require("node:os");
const path = require("node:path");
const readline = require("node:readline");
const isolation = require("./qa-isolation.cjs");

const ROOT = path.resolve(__dirname, "..", "..");
const BROWSERS = [process.env.DT_QA_BROWSER,
  "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
  "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
  path.join(process.env.LOCALAPPDATA || "", "Google", "Chrome", "Application", "chrome.exe"),
  "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
  "C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe",
  "/usr/bin/google-chrome", "/usr/bin/chromium"];
const ITEMS = {
  isolated: "Isolated QA run exits 0", egress: "0 outbound requests", keyboard: "1366x768 keyboard",
  touch: "390x844 touch", schemes: "Light & Dark", motion: "prefers-reduced-motion", overflow: "0px overflow",
  render: "one action renders supported seller title and dimensions",
  historical: "revision 2 marks Pass-1 draft historical", reuse: "and disables reuse",
  race: "a delayed Pass-1 response cannot re-enable preparation", overwrite: "or overwrite revision-2 state",
  p500a: "POST 500 (a) real publish -> auto-reconcile verifies shown",
  p500b: "POST 500 (b) failed reconciliation stays error",
  p500c: "POST 500 (c) Pass-2 renewal during recovery never re-enables prepare",
  p500d: "POST 500 (d) delayed/stale POST 500 dropped",
  errors: "errors preserved", input: "input preserved", focus: "focus preserved"};
const ERROR_500 = {error: {code: "internal_error", message: "本机程序未完成请求。"}};

let plan;
let browserPath;
try {
  if (process.argv.length > 2) throw new isolation.IsolationRefused("usage", "This script takes no options.");
  plan = isolation.refuseUnsafe([], undefined, {profileKind: "preview"});
  plan.python = isolation.requireServerInputs();
  browserPath = BROWSERS.find(file => file && fs.existsSync(file));
  if (!browserPath) throw new isolation.IsolationRefused("browser_missing", "No Chrome or Edge found. Set DT_QA_BROWSER.");
  if (typeof WebSocket !== "function") throw new isolation.IsolationRefused("node_too_old", "Node 22+ is required.");
} catch (error) {
  if (!(error instanceof isolation.IsolationRefused)) throw error;
  console.error("REFUSED " + error.code + ": " + error.message);
  process.exit(2);
}
// ---- Nothing above this line writes. ----

const registry = plan.registry;
const runTag = crypto.randomBytes(5).toString("hex");
const sha = bytes => crypto.createHash("sha256").update(bytes).digest("hex").toUpperCase();
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const evidenceDir = process.env.DT_M1P_EVIDENCE_DIR || path.join(os.tmpdir(), "dt-m1p-evidence-" + runTag);
const artifacts = [];
const labels = [];
const foreign = [];
const draftPosts = [];
const itemHits = Object.fromEntries(Object.keys(ITEMS).map(k => [k, 0]));
const profiles = [];
const harnesses = [];
let browser = null;
let checks = 0;

function check(condition, message, ...items) {
  assert.ok(condition, message);
  checks += 1;
  for (const item of items) itemHits[item] += 1;
  console.log("PASS " + (items.length ? "[" + items.join(",") + "] " : "") + message);
}

function port8788Closed() {
  return new Promise(resolve => {
    const socket = net.connect({host: "127.0.0.1", port: 8788});
    socket.once("connect", () => { socket.destroy(); resolve(false); });
    socket.once("error", () => resolve(true));
    socket.setTimeout(1500, () => { socket.destroy(); resolve(true); });
  });
}

// ---------- Python harness: the merged draft route, provisioned as verify_m1_draft_route.py does ----------
const HARNESS = String.raw`
import json, sys, threading
from pathlib import Path
from unittest.mock import patch
from http.server import ThreadingHTTPServer
mode, profile, port = sys.argv[1], Path(sys.argv[2]).resolve(), int(sys.argv[3])
assert port != 8788
import verify_m1_seller_mapping as vm
import verify_m1_draft_route as dr
sys.addaudithook(vm.guard)
def shape(result):
    if isinstance(result, dict) and "decision" in result:
        return result
    if isinstance(result, (tuple, list)) and len(result) == 2:
        return {"decision": result[0], "created": result[1]}
    return {"decision": result, "created": None}
def out(**fields):
    print("M1P " + json.dumps(fields, ensure_ascii=False), flush=True)
t = dr.DraftRouteTest()
t.profile, t.now = profile, vm.FIRST
clean = False
try:
    app, screen, crosswalk, source = t.provision()
    spec = source.sources[source.spec_ref]["values"]
    fixture = {"title": source.copy["PC-TITLE-COMPOSED"]["text"], "dimensions_cm": spec["dimensions_cm"],
               "forbidden": [*vm.evidence.EXACT, "near-match"]}
    with patch("socket.getfqdn", return_value="127.0.0.1"):
        server = ThreadingHTTPServer(("127.0.0.1", port), vm.Handler)
    server.workbench = app
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    out(url=f"http://127.0.0.1:{server.server_port}", screening=screen, fixture=fixture, attempts=len(vm.EGRESS_ATTEMPTS))
    for line in sys.stdin:
        command = json.loads(line)
        try:
            if command["cmd"] == "save":
                out(ok=True, result=shape(app.m1.save(command["payload"], now=t.now)))
            elif command["cmd"] == "renew":
                t.now = vm.LATER
                candidate = vm.evidence.selection_input(2)["candidates"][0]
                candidate["boolean_gates"]["unstable_supply"]["hit"] = False
                second = t.screening(app, 2, candidate_changes=candidate)
                app.intake_m1_seller_mapping(second, crosswalk, previous_screening=screen)
                out(ok=True, screening=second)
            elif command["cmd"] == "redline":
                # Real Pass-2 ELIMINATE_RED_LINE: selection_input(2) unchanged keeps unstable_supply.hit == True.
                t.now = vm.LATER
                candidate = vm.evidence.selection_input(2)["candidates"][0]
                assert candidate["boolean_gates"]["unstable_supply"]["hit"] is True
                second = t.screening(app, 2)
                app.intake_m1_seller_mapping(second, crosswalk, previous_screening=screen)
                out(ok=True, screening=second, unstable_supply_hit=True)
            elif command["cmd"] == "sysstop":
                stop, created = app.record_m1_system_stop(command["screening"], parent_decision_id=command["parent"],
                                                          idempotency_key=command["key"], reason="QA sourced supply hit.")
                out(ok=True, created=created, actor_choice=stop["actor_choice"], decision_id=stop["decision_id"],
                    revision=stop["decision_revision"])
            elif command["cmd"] == "stop":
                break
        except Exception as error:
            out(ok=False, error=repr(error))
    server.shutdown()
    server.server_close()
    clean = True
finally:
    try:
        t.doCleanups()
    except Exception as error:
        clean = False
        print("cleanup failed: " + repr(error), file=sys.stderr, flush=True)
    out(closed=True, clean=clean, attempts=len(vm.EGRESS_ATTEMPTS), events=list(vm.EGRESS_ATTEMPTS))
`;

async function startHarness(tag) {
  const profile = isolation.createProfile(plan, runTag + "-" + tag);
  profiles.push(profile);
  const port = await isolation.freePort(registry);
  isolation.checkPort(port, registry);
  check(port !== 8788, tag + ": QA port " + port + " is not 8788", "isolated");
  const env = {...process.env, PYTHONDONTWRITEBYTECODE: "1",
    PYTHONPATH: [path.join(ROOT, "tools", "dt-client-poster-mvp"), path.join(ROOT, "tests", "workbench")].join(path.delimiter)};
  const child = spawn(plan.python, ["-B", "-X", "utf8", "-c", HARNESS, tag, profile.dir, String(port)],
    {cwd: ROOT, env, stdio: ["pipe", "pipe", "pipe"], windowsHide: true});
  const harness = {tag, child, profile, port, queue: [], waiters: [], stderr: "", final: null};
  harnesses.push(harness);
  child.stderr.on("data", chunk => { harness.stderr += chunk; });
  const lines = readline.createInterface({input: child.stdout});
  harness.drained = new Promise(resolve => lines.once("close", resolve));
  lines.on("line", line => {
    if (!line.startsWith("M1P ")) return;
    const message = JSON.parse(line.slice(4));
    if (message.closed) { harness.final = message; return; }
    const waiter = harness.waiters.shift();
    if (waiter) waiter(message); else harness.queue.push(message);
  });
  harness.next = (timeout = 60000) => new Promise((resolve, reject) => {
    if (harness.queue.length) return resolve(harness.queue.shift());
    const timer = setTimeout(() => reject(new Error(tag + " harness silent; stderr:\n" + harness.stderr.slice(-3000))), timeout);
    child.once("exit", code => { clearTimeout(timer); reject(new Error(tag + " harness exited " + code + ":\n" + harness.stderr.slice(-3000))); });
    harness.waiters.push(message => { clearTimeout(timer); resolve(message); });
  });
  harness.send = async command => {
    child.stdin.write(JSON.stringify(command) + "\n");
    const reply = await harness.next();
    if (!reply.ok) throw new Error(tag + " harness " + command.cmd + " failed: " + reply.error);
    return reply;
  };
  const ready = await harness.next(180000);
  check(ready.url === "http://127.0.0.1:" + port, tag + ": harness bound the selected QA port", "isolated");
  check(ready.attempts === 0, tag + ": egress audit guard active, 0 attempts through provisioning", "egress");
  Object.assign(harness, {url: ready.url, screening: ready.screening, fixture: ready.fixture});
  return harness;
}

async function stopHarness(harness) {
  if (harness.child.exitCode === null) {
    try { harness.child.stdin.write(JSON.stringify({cmd: "stop"}) + "\n"); harness.child.stdin.end(); } catch {}
    const done = await Promise.race([new Promise(resolve => harness.child.once("exit", () => resolve(true))), sleep(15000)]);
    if (!done) harness.child.kill();
  }
  await Promise.race([harness.drained, sleep(3000)]);
  return harness.final;
}

// ---------- DevTools ----------
class DevTools {
  constructor(url) { this.url = url; this.nextId = 0; this.pending = new Map(); this.listeners = new Set(); }
  open() {
    this.ws = new WebSocket(this.url);
    this.ws.onmessage = event => {
      const message = JSON.parse(typeof event.data === "string" ? event.data : Buffer.from(event.data).toString("utf8"));
      if (message.id !== undefined && this.pending.has(message.id)) {
        const {resolve, reject, timer} = this.pending.get(message.id);
        this.pending.delete(message.id);
        clearTimeout(timer);
        if (message.error) reject(new Error("DevTools " + JSON.stringify(message.error))); else resolve(message.result);
      } else if (message.method) for (const listener of this.listeners) listener(message);
    };
    return new Promise((resolve, reject) => {
      this.ws.onopen = () => resolve();
      this.ws.onerror = () => reject(new Error("The DevTools socket failed to open."));
    });
  }
  send(method, params = {}, sessionId, timeoutMs = 30000) {
    const id = ++this.nextId;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => { this.pending.delete(id); reject(new Error("DevTools " + method + " timed out")); }, timeoutMs);
      this.pending.set(id, {resolve, reject, timer});
      this.ws.send(JSON.stringify(sessionId ? {id, method, params, sessionId} : {id, method, params}));
    });
  }
  close() { try { this.ws.close(); } catch {} }
}

async function launchBrowser() {
  const port = await isolation.freePort(registry);
  const dataDir = fs.mkdtempSync(path.join(os.tmpdir(), "dt-qa-browser-" + runTag + "-"));
  const child = spawn(browserPath, ["--headless=new", "--remote-debugging-address=127.0.0.1",
    "--remote-debugging-port=" + port, "--user-data-dir=" + dataDir, "--no-first-run", "--no-default-browser-check",
    "--disable-background-networking", "--disable-component-update", "--disable-sync", "--disable-extensions",
    "--disable-default-apps", "--no-pings", "about:blank"], {stdio: "ignore", windowsHide: true});
  browser = {child, dataDir, devtools: null};
  let version = null;
  for (const started = Date.now(); !version; ) {
    if (child.exitCode !== null) throw new Error("The browser exited before DevTools was ready.");
    if (Date.now() - started > 20000) throw new Error("The browser DevTools endpoint did not answer within 20 s.");
    try { version = await (await fetch("http://127.0.0.1:" + port + "/json/version")).json(); } catch { await sleep(250); }
  }
  check(new URL(version.webSocketDebuggerUrl).hostname === "127.0.0.1", "browser: DevTools on loopback, disposable profile", "isolated");
  browser.devtools = new DevTools(version.webSocketDebuggerUrl);
  await browser.devtools.open();
  return version.Browser;
}

async function closeBrowser() {
  if (!browser) return;
  if (browser.devtools) {
    try { await browser.devtools.send("Browser.close", {}, undefined, 5000); } catch {}
    browser.devtools.close();
  }
  await Promise.race([new Promise(resolve => browser.child.exitCode !== null ? resolve() : browser.child.once("exit", resolve)), sleep(8000)]);
  if (browser.child.exitCode === null) browser.child.kill();
  try { fs.rmSync(browser.dataDir, {recursive: true, force: true, maxRetries: 5, retryDelay: 200}); } catch {}
}

const pathOf = request => new URL(request.url).pathname;
async function openPage(origin) {
  const dt = browser.devtools;
  const {targetId} = await dt.send("Target.createTarget", {url: "about:blank"});
  const {sessionId} = await dt.send("Target.attachToTarget", {targetId, flatten: true});
  const page = {sessionId, targetId, origin, holds: [], calls: []};
  page.send = (method, params, timeout) => dt.send(method, params, sessionId, timeout);
  dt.listeners.add(message => {
    if (message.sessionId !== sessionId || message.method !== "Fetch.requestPaused") return;
    const {requestId, request} = message.params;
    const stage = message.params.responseStatusCode !== undefined || message.params.responseErrorReason ? "response" : "request";
    if (!request.url.startsWith(origin + "/")) {
      foreign.push(request.url);
      page.send("Fetch.failRequest", {requestId, errorReason: "BlockedByClient"}).catch(() => {});
      return;
    }
    if (stage === "request" && pathOf(request).startsWith("/api/m1/")) {
      page.calls.push(request.method + " " + pathOf(request));
      if (request.method === "POST" && pathOf(request) === "/api/m1/draft") draftPosts.push({keys: Object.keys(JSON.parse(request.postData)).sort(), query: new URL(request.url).search});
    }
    const index = page.holds.findIndex(h => h.stage === stage && h.match(request));
    if (index >= 0) {
      const [h] = page.holds.splice(index, 1);
      h.resolve({requestId, request, status: message.params.responseStatusCode});
    } else page.send("Fetch.continueRequest", {requestId}).catch(() => {});
  });
  await page.send("Page.enable");
  await page.send("Runtime.enable");
  await page.send("Fetch.enable", {patterns: [{urlPattern: "*", requestStage: "Request"},
    {urlPattern: "*/api/m1/draft*", requestStage: "Response"}]});
  return page;
}

const isCall = (method, route) => request => request.method === method && pathOf(request) === route;
const hold = (page, match, stage = "request") => new Promise(resolve => page.holds.push({match, stage, resolve}));
const count = (page, call) => page.calls.filter(c => c === call).length;
const fulfil = (page, requestId, code, value) => page.send("Fetch.fulfillRequest", {requestId, responseCode: code,
  responseHeaders: [{name: "Content-Type", value: "application/json; charset=utf-8"}],
  body: Buffer.from(JSON.stringify(value)).toString("base64")});

async function evaluate(page, expression) {
  const result = await page.send("Runtime.evaluate", {expression, awaitPromise: true, returnByValue: true});
  if (result.exceptionDetails) throw new Error("page: " + (result.exceptionDetails.exception?.description || result.exceptionDetails.text));
  return result.result.value;
}
async function waitFor(page, expression, what, timeout = 20000) {
  for (const started = Date.now(); ; ) {
    const value = await evaluate(page, expression).catch(() => null);
    if (value) return value;
    if (Date.now() - started > timeout) throw new Error("Timed out waiting for " + what + "; m1p=" + JSON.stringify(await m1p(page).catch(() => null)));
    await sleep(80);
  }
}
const fetchJson = (page, url) => evaluate(page, "fetch(" + JSON.stringify(url) + ", {cache: 'no-store'}).then(r => r.json())");

const M1C_STATE = "document.querySelector('.m1c-panel')?.dataset.m1cState";
const M1P_STATE = "document.querySelector('.m1p-draft')?.dataset.m1pState";
const m1p = page => evaluate(page, `(() => {
  const s = document.querySelector('.m1p-draft'); if (!s) return null;
  const b = s.querySelector('.m1p-prepare'), r = s.querySelector('.m1p-reload'), a = s.querySelector('.m1p-alert');
  const e = document.activeElement || document.body;
  const active = e === document.body ? 'body' : e === b ? 'prepare' : e === r ? 'reload' : e === a ? 'alert'
    : e.matches('.m1p-card-title') ? 'card-title' : e.matches('.m1p-draft > h4') ? 'heading'
    : e.matches('.m1c-panel textarea') ? 'm1c-reason' : s.contains(e) ? 'm1p-other'
    : document.querySelector('.m1c-panel')?.contains(e) ? 'm1c:' + e.tagName + (e.dataset?.revision ? ':' + e.dataset.revision : '') : 'other:' + e.tagName;
  const rr = r.getBoundingClientRect();
  return {state: s.dataset.m1pState, verified: s.dataset.m1pVerified, dropped: +s.dataset.m1pDropped, hidden: s.hidden,
    label: s.getAttribute('aria-label'), busy: s.getAttribute('aria-busy'), prepareDisabled: b.disabled,
    prepareAria: b.getAttribute('aria-disabled'), prepareCount: document.querySelectorAll('.m1p-prepare').length,
    reloadHidden: r.hidden, reloadSize: [rr.width, rr.height], reloadTab: r.tabIndex, alertHidden: a.hidden,
    alertRole: a.getAttribute('role'), alert: a.textContent, status: s.querySelector('.m1p-status').textContent,
    hint: s.querySelector('.m1p-hint').textContent, empty: s.querySelector('.m1p-empty')?.textContent ?? null,
    cards: [...s.querySelectorAll('.m1p-card')].map(c => ({state: c.dataset.draftState, rev: c.dataset.revision,
      reuse: c.dataset.reuseAllowed, locked: c.dataset.m1pLocked || null, badge: c.querySelector('.m1p-badge').textContent,
      title: c.querySelector('.m1p-title').textContent, dts: [...c.querySelectorAll('.m1p-dims dt')].map(d => d.textContent),
      dims: [...c.querySelectorAll('.m1p-dims dd')].map(d => d.textContent), text: c.textContent,
      struck: getComputedStyle(c.querySelector('.m1p-card-title')).textDecorationLine})),
    revisions: [...s.querySelectorAll('.m1p-revisions li')].map(l => l.textContent), text: s.textContent, active,
    reason: document.querySelector('.m1c-panel textarea')?.value ?? null,
    liveControls: [...s.querySelectorAll('button, a[href], input, select, textarea, [role=button], [role=link]')]
      .filter(x => !x.hidden && !x.disabled && x.getClientRects().length).map(x => x.textContent)}; })()`);
// Unverified section: no visible current-absence claim; the affected revision reads 未核实. Unrelated history is allowed.
const revRow = (v, rev) => v.revisions.find(t => t.startsWith("第 " + rev + " 版 ")) ?? null;
const unverifiedClaims = (v, rev) => {
  const bad = [];
  if (/没有本地草稿/.test(v.hint)) bad.push("hint=" + v.hint);
  if (v.empty !== null && v.empty !== "草稿状态未核实") bad.push("empty=" + v.empty);
  if (v.empty === null && !v.cards.length) bad.push("no placeholder and no card");
  if (/还没有本地草稿/.test(v.text)) bad.push("section text claims no draft");
  if (!(revRow(v, rev) || "").endsWith("草稿：未核实")) bad.push("rev" + rev + "=" + revRow(v, rev));
  return bad;
};
const visible = v => JSON.stringify({state: v.state, verified: v.verified, label: v.label, busy: v.busy, prepareDisabled: v.prepareDisabled,
  prepareAria: v.prepareAria, reloadHidden: v.reloadHidden, alertHidden: v.alertHidden, alert: v.alert, status: v.status,
  hint: v.hint, cards: v.cards, revisions: v.revisions, active: v.active, reason: v.reason});

async function expectM1p(page, state, extra = "true") {
  await waitFor(page, `${M1P_STATE} === ${JSON.stringify(state)} && (${extra})`, "data-m1p-state=" + state);
  return m1p(page);
}

const KEYS = {Tab: {key: "Tab", code: "Tab", windowsVirtualKeyCode: 9},
  Space: {key: " ", code: "Space", windowsVirtualKeyCode: 32, text: " "},
  Enter: {key: "Enter", code: "Enter", windowsVirtualKeyCode: 13, text: "\r"}};
async function key(page, name) {
  const spec = KEYS[name];
  await page.send("Input.dispatchKeyEvent", {type: "keyDown", ...spec});
  await page.send("Input.dispatchKeyEvent", {type: "keyUp", key: spec.key, code: spec.code, windowsVirtualKeyCode: spec.windowsVirtualKeyCode});
}
const focus = (page, selector) => evaluate(page, "(e => (e.focus(), document.activeElement === e))(document.querySelector(" + JSON.stringify(selector) + "))");
async function tap(page, selector) {
  const point = await evaluate(page, `(e => { e.scrollIntoView({block: 'center'}); const b = e.getBoundingClientRect();
    return {x: b.left + b.width / 2, y: b.top + b.height / 2}; })(document.querySelector(${JSON.stringify(selector)}))`);
  await page.send("Input.dispatchTouchEvent", {type: "touchStart", touchPoints: [{x: point.x, y: point.y}]});
  await page.send("Input.dispatchTouchEvent", {type: "touchEnd", touchPoints: []});
}
const SEL = {prepare: ".m1c-panel input[value=prepare]", defer: ".m1c-panel input[value=defer]",
  reason: ".m1c-panel textarea", save: ".m1c-panel .m1c-button.primary", m1p: ".m1p-draft .m1p-prepare", reload: ".m1p-draft .m1p-reload"};

async function emulate(page, {width, height, mobile, scheme, motion}) {
  await page.send("Emulation.setDeviceMetricsOverride", {width, height, deviceScaleFactor: 1, mobile});
  await page.send("Emulation.setTouchEmulationEnabled", {enabled: mobile, maxTouchPoints: mobile ? 5 : 1});
  await page.send("Emulation.setEmulatedMedia", {features: [
    {name: "prefers-color-scheme", value: scheme}, {name: "prefers-reduced-motion", value: motion}]});
}
const MATRIX = [
  {name: "1366-light", width: 1366, height: 768, mobile: false, scheme: "light", motion: "no-preference"},
  {name: "1366-dark", width: 1366, height: 768, mobile: false, scheme: "dark", motion: "no-preference"},
  {name: "390-light", width: 390, height: 844, mobile: true, scheme: "light", motion: "no-preference"},
  {name: "390-dark", width: 390, height: 844, mobile: true, scheme: "dark", motion: "no-preference"},
  {name: "1366-light-reduce", width: 1366, height: 768, mobile: false, scheme: "light", motion: "reduce"},
  {name: "390-dark-reduce", width: 390, height: 844, mobile: true, scheme: "dark", motion: "reduce"}];

async function shot(page, name) {
  await evaluate(page, "document.querySelector('.m1p-draft')?.scrollIntoView({block: 'start'}), true");
  await sleep(120);
  const {data} = await page.send("Page.captureScreenshot", {format: "png"});
  const bytes = Buffer.from(data, "base64");
  fs.mkdirSync(evidenceDir, {recursive: true});
  fs.writeFileSync(path.join(evidenceDir, name + ".png"), bytes);
  artifacts.push({file: name + ".png", sha256: sha(bytes), bytes: bytes.length});
}

// Overflow, targets, contrast and motion on the current emulation.
async function layout(page, label, env) {
  const r = await evaluate(page, `(() => {
    const s = document.querySelector('.m1p-draft'); const vw = document.documentElement.clientWidth;
    const canvas = document.createElement('canvas'); canvas.width = canvas.height = 1; const ctx = canvas.getContext('2d', {willReadFrequently: true});
    const rgba = c => { ctx.clearRect(0, 0, 1, 1); ctx.fillStyle = '#000'; ctx.fillStyle = c; ctx.fillRect(0, 0, 1, 1); const d = ctx.getImageData(0, 0, 1, 1).data; return [d[0], d[1], d[2], d[3] / 255]; };
    const over = (a, b) => [0, 1, 2].map(i => a[i] * a[3] + b[i] * (1 - a[3])).concat(1);
    const bgOf = el => { const layers = []; for (let n = el; n; n = n.parentElement) { const c = rgba(getComputedStyle(n).backgroundColor); if (c[3] > 0) { layers.push(c); if (c[3] >= 1) break; } }
      let base = matchMedia('(prefers-color-scheme: dark)').matches ? [0, 0, 0, 1] : [255, 255, 255, 1]; if (layers.length && layers[layers.length - 1][3] >= 1) base = layers.pop();
      for (const l of layers.reverse()) base = over(l, base); return base; };
    const lum = c => { const f = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]); };
    const ratio = el => { const bg = bgOf(el); const fg = over(rgba(getComputedStyle(el).color), bg); const [a, b] = [lum(fg), lum(bg)].sort((x, y) => y - x); return +((a + 0.05) / (b + 0.05)).toFixed(2); };
    const targets = [...s.querySelectorAll('.m1p-title, .m1p-badge, .m1p-note, .m1p-source, .m1p-hint, .m1p-alert, h4, .m1p-card-title, dd')]
      .filter(e => !e.hidden && e.getClientRects().length && e.textContent.trim());
    const contrast = targets.map(e => [e.className || e.tagName, ratio(e)]);
    const sc = document.scrollingElement;
    const right = [...s.querySelectorAll('*')].filter(e => e.getClientRects().length && e.getBoundingClientRect().right > vw + 0.5).map(e => e.className || e.tagName);
    const small = [...s.querySelectorAll('button')].filter(b => !b.hidden && b.getClientRects().length).map(b => [b.textContent, b.getBoundingClientRect()])
      .filter(([, x]) => x.width < 44 || x.height < 44).map(([t, x]) => t + ' ' + x.width + 'x' + x.height);
    const moving = [s, ...s.querySelectorAll('*')].filter(e => { const cs = getComputedStyle(e);
      return cs.transitionDuration.split(',').some(v => parseFloat(v) > 0) || (cs.animationName !== 'none' && cs.animationDuration.split(',').some(v => parseFloat(v) > 0)); }).map(e => e.className || e.tagName);
    return {doc: sc.scrollWidth - sc.clientWidth, right, small, moving, contrast, low: contrast.filter(([, v]) => v < 4.5),
      dark: matchMedia('(prefers-color-scheme: dark)').matches, reduce: matchMedia('(prefers-reduced-motion: reduce)').matches,
      bg: getComputedStyle(s.closest('.m1c-panel')).backgroundColor, hasBadge: !!s.querySelector('.m1p-badge')}; })()`);
  check(r.dark === (env.scheme === "dark") && r.reduce === (env.motion === "reduce"), label + ": emulation active " + env.name, "schemes");
  check(r.doc === 0 && r.right.length === 0, label + ": 0px horizontal overflow " + JSON.stringify({doc: r.doc, right: r.right}), "overflow");
  check(r.small.length === 0, label + ": every visible M1-P button >= 44x44 " + JSON.stringify(r.small), env.mobile ? "touch" : "keyboard");
  check(r.contrast.length > 0 && r.low.length === 0, label + ": text contrast >= 4.5:1 " + JSON.stringify(r.contrast), "schemes");
  if (env.motion === "reduce") check(r.moving.length === 0, label + ": reduced motion, no transition/animation > 0 on .m1p-draft * " + JSON.stringify(r.moving), "motion");
  return r;
}
async function sweep(page, stateName) {
  const backgrounds = {};
  for (const env of MATRIX) {
    await emulate(page, env);
    await sleep(200);
    const r = await layout(page, stateName + " " + env.name, env);
    backgrounds[env.scheme] = r.bg;
    await shot(page, stateName + "-" + env.name);
  }
  check(backgrounds.light !== backgrounds.dark, stateName + ": panel background follows the scheme " + JSON.stringify(backgrounds), "schemes");
}

async function openScreening(page, harness, screening = harness.screening) {
  await page.send("Page.navigate", {url: harness.url + "/"});
  await waitFor(page, "document.readyState === 'complete' && typeof openTask === 'function'", "workbench boot");
  await evaluate(page, "openTask(" + JSON.stringify(screening) + ", true), true");
}
async function m1cSave(page, choice, reasonText) {
  await focus(page, SEL[choice]);
  await key(page, "Space");
  if (reasonText !== undefined) {
    await focus(page, SEL.reason);
    await evaluate(page, "document.querySelector(" + JSON.stringify(SEL.reason) + ").select(), true");
    await page.send("Input.insertText", {text: reasonText});
  }
  await focus(page, SEL.save);
  await key(page, "Enter");
  await waitFor(page, M1C_STATE + " === 'saved'", "M1-C saved");
}
const draftView = (page, harness, screening = harness.screening) => fetchJson(page, "/api/m1/draft?screening=" + encodeURIComponent(screening));
const decisionPayload = (harness, choice, parent, key) => ({screening: harness.screening, parent_decision_id: parent,
  idempotency_key: key + "-" + runTag, actor_choice: choice, reason: "QA in-process decision " + key});
const noReuse = v => v.liveControls.every(t => t === "准备本地草稿" || t === "重新读取")
  && !/复用|reuse|复制|copy|发布|上架|购买|publish|purchase/i.test(v.liveControls.join(" "));

// ---------- main: keyboard 1366x768, one action -> shown -> revision 2 -> historical ----------
async function walkMain(h) {
  const page = await openPage(h.url);
  await emulate(page, MATRIX[0]);
  await openScreening(page, h);
  await waitFor(page, M1C_STATE + " === 'no-decision'", "M1-C no-decision");
  let v = await m1p(page);
  check(v.hidden === true && v.prepareCount === 1, "main: no prepare decision and no drafts -> section hidden, one button in DOM", "render");

  await m1cSave(page, "prepare", "QA rev1 reason");
  v = await expectM1p(page, "idle");
  check(v.verified === "true" && !v.prepareDisabled && v.prepareAria === "false" && v.label.startsWith("本地草稿：待准备："),
    "main: rev 1 prepare -> idle, verified, button enabled " + v.label, "keyboard");
  check(v.hint === "当前决定还没有本地草稿。", "main: idle hint", "render");

  // Dirty M1-C reason before the draft action; it must survive success.
  await focus(page, SEL.reason);
  await evaluate(page, "document.querySelector(" + JSON.stringify(SEL.reason) + ").select(), true");
  await page.send("Input.insertText", {text: "QA m1p keep reason"});
  const trail = [];
  for (let i = 0; i < 10 && (await m1p(page)).active !== "prepare"; i++) { await key(page, "Tab"); trail.push((await m1p(page)).active); }
  check((await m1p(page)).active === "prepare", "main: Tab from the M1-C reason reaches 准备本地草稿 " + JSON.stringify(trail), "keyboard");
  const posts = draftPosts.length;
  await key(page, "Enter");
  v = await expectM1p(page, "shown", "document.querySelector('.m1p-draft').dataset.m1pVerified === 'true'");
  const fx = h.fixture;
  const current = v.cards.filter(c => c.state === "CURRENT");
  check(draftPosts.length === posts + 1 && draftPosts.at(-1).keys.join() === "decision_id,screening" && draftPosts.at(-1).query === "",
    "main: one action = exactly one POST /api/m1/draft with {screening, decision_id} only, no query/clock", "render");
  check(v.prepareCount === 1 && current.length === 1, "main: exactly one .m1p-prepare and one CURRENT card", "render");
  check(current[0].title === "标题：" + fx.title, "main: title === seller fixture title " + JSON.stringify(fx.title), "render");
  check(JSON.stringify(current[0].dts) === JSON.stringify(["长", "宽", "高"])
    && JSON.stringify(current[0].dims) === JSON.stringify(fx.dimensions_cm.map(n => n + " cm")),
    "main: three dimensions === seller fixture dimensions_cm " + JSON.stringify(current[0].dims), "render");
  check(fx.forbidden.every(t => !v.text.includes(t)), "main: competitor/near-match strings absent " + JSON.stringify(fx.forbidden), "render");
  check(v.status === "已准备本地草稿。" && v.label.startsWith("本地草稿：当前：") && v.prepareDisabled, "main: success status, label 当前, button disabled", "render");
  check(v.active === "card-title", "main: focus after success moves to the current card heading (button disabled) -> " + v.active, "focus", "keyboard");
  check(v.reason === "QA m1p keep reason", "main: M1-C reason typed before the action is unchanged after success", "input");
  const server1 = await draftView(page, h);
  check(server1.current_draft?.title === fx.title && server1.can_reuse === true, "main: server view agrees (current draft, can_reuse true)", "render");
  await sweep(page, "shown");

  await emulate(page, MATRIX[0]);
  await m1cSave(page, "defer");
  v = await expectM1p(page, "historical", "document.querySelector('.m1p-draft').dataset.m1pVerified === 'true'");
  const pass1 = v.cards.find(c => c.rev === "1");
  check(pass1 && pass1.state === "HISTORICAL" && pass1.badge === "historical · 已失效"
    && pass1.text.includes("第 1 版决定的草稿，已被第 2 版取代，不能复用。") && pass1.struck.includes("line-through"),
    "main: revision 2 marks the Pass-1 card historical (badge, note, struck heading)", "historical");
  check(v.label.startsWith("本地草稿：historical：") && v.revisions.some(t => t.startsWith("第 2 版"))
    && v.revisions.some(t => t.startsWith("第 1 版") && t.includes("historical · 已失效")), "main: label and revision history list " + JSON.stringify(v.revisions), "historical");
  check(pass1.reuse === "false" && v.prepareDisabled && v.prepareAria === "true" && noReuse(v),
    "main: data-reuse-allowed=false, prepare disabled, no reuse/copy control " + JSON.stringify(v.liveControls), "reuse");
  const server2 = await draftView(page, h);
  check(server2.current_decision_revision === 2 && server2.can_reuse === false && server2.can_prepare === false
    && server2.drafts.every(d => d.reuse_allowed === false && d.draft_state === "HISTORICAL"), "main: server reuse_allowed false, can_reuse false", "reuse");
  await sweep(page, "historical");

  await emulate(page, MATRIX[0]);
  await page.send("Page.reload", {ignoreCache: true});
  await waitFor(page, "document.readyState === 'complete' && typeof openTask === 'function'", "reload boot");
  await evaluate(page, "openTask(" + JSON.stringify(h.screening) + ", true), true");
  v = await expectM1p(page, "historical", "document.querySelector('.m1p-draft').dataset.m1pVerified === 'true'");
  check(v.cards.length === 1 && v.cards[0].state === "HISTORICAL" && v.prepareDisabled, "main: reload re-reads GET and stays historical", "historical");
}

// ---------- race: a held Pass-1 response, revision 2 lands, release -> dropped ----------
async function walkRace(h) {
  const page = await openPage(h.url);
  const env = {name: "1366-dark-reduce", width: 1366, height: 768, mobile: false, scheme: "dark", motion: "reduce"};
  await emulate(page, env);
  await h.send({cmd: "save", payload: decisionPayload(h, "prepare", null, "race-r1")});
  await openScreening(page, h);
  let v = await expectM1p(page, "idle", "document.querySelector('.m1p-draft').dataset.m1pVerified === 'true'");
  check(!v.prepareDisabled, "race: rev 1 prepare -> idle", "race");

  // The server publishes Pass-1; its 200 response is held in the browser (CDP Fetch, response stage).
  const held = hold(page, isCall("POST", "/api/m1/draft"), "response");
  check(await focus(page, SEL.m1p), "race: 准备本地草稿 focusable", "keyboard");
  await key(page, "Enter");
  const pass1 = await held;
  v = await expectM1p(page, "preparing");
  check(v.busy === "true" && v.prepareDisabled && v.prepareAria === "true" && v.status === "正在准备本地草稿…" && v.active === "heading",
    "race: preparing (aria-busy, disabled, status, focus on section heading) " + v.active, "keyboard", "focus");
  await layout(page, "race preparing " + env.name, env);
  await shot(page, "race-preparing-" + env.name);
  check(pass1.status === 200, "race: Pass-1 response held at response stage after a real publish (status " + pass1.status + ")", "race");

  await m1cSave(page, "defer");
  v = await expectM1p(page, "historical", "document.querySelector('.m1p-draft').dataset.m1pVerified === 'true'");
  check(v.cards.length === 1 && v.cards[0].state === "HISTORICAL" && v.prepareDisabled, "race: revision 2 saved while Pass-1 is held -> historical", "historical");
  const before = await m1p(page);
  await page.send("Fetch.continueRequest", {requestId: pass1.requestId});
  await waitFor(page, "+document.querySelector('.m1p-draft').dataset.m1pDropped === " + (before.dropped + 1), "Pass-1 drop");
  await sleep(800);
  const after = await m1p(page);
  check(after.dropped === before.dropped + 1, "race: released Pass-1 200 dropped (m1pDropped +1)", "race");
  check(after.prepareDisabled && after.prepareAria === "true", "race: Pass-1 release cannot re-enable preparation", "race");
  check(visible(after) === visible(before), "race: section state/text/focus after release === snapshot before release", "overwrite", "focus");
  labels.push("race: REAL Pass-1 POST 200 held at CDP response stage, released after a browser M1-C revision-2 save");

  // (d) a delayed/stale POST 500: rev 3 prepare -> hold POST -> rev 4 defer -> fulfil 500.
  await m1cSave(page, "prepare");
  v = await expectM1p(page, "idle", "document.querySelector('.m1p-draft').dataset.m1pVerified === 'true'");
  const heldD = hold(page, isCall("POST", "/api/m1/draft"));
  await focus(page, SEL.m1p);
  await key(page, "Enter");
  const stale = await heldD;
  await m1cSave(page, "defer", "QA stale keep reason");
  v = await expectM1p(page, "historical", "document.querySelector('.m1p-draft').dataset.m1pVerified === 'true'");
  const beforeD = await m1p(page);
  const calls = page.calls.length;
  await fulfil(page, stale.requestId, 500, ERROR_500);
  await waitFor(page, "+document.querySelector('.m1p-draft').dataset.m1pDropped === " + (beforeD.dropped + 1), "stale 500 drop");
  await sleep(1500);
  const afterD = await m1p(page);
  check(page.calls.length === calls, "(d): stale POST 500 starts no recovery (0 further /api/m1 calls)", "p500d");
  check(visible(afterD) === visible(beforeD), "(d): state, alert and focus unchanged after the stale 500 (" + afterD.active + ")", "p500d", "errors", "focus");
  check(afterD.reason === "QA stale keep reason" && afterD.prepareDisabled, "(d): M1-C input preserved and preparation still disabled", "input", "p500d");
  labels.push("(d): FULFILLED 500 (exact contract body) on a POST held at request stage until revision 4 landed");
}

// ---------- fail: 390x844 touch, POST 500 (a)(b)(c), focus origins ----------
async function walkFail(h) {
  const page = await openPage(h.url);
  const env = MATRIX[3];
  await emulate(page, env);
  const r1 = await h.send({cmd: "save", payload: decisionPayload(h, "prepare", null, "fail-r1")});
  await openScreening(page, h);
  await expectM1p(page, "idle", "document.querySelector('.m1p-draft').dataset.m1pVerified === 'true'");

  // (a) real publish, then the browser sees 500; one read-only reconciliation verifies shown.
  const resp = hold(page, isCall("POST", "/api/m1/draft"), "response");
  const recon = hold(page, isCall("GET", "/api/m1/decision"));
  const posts = draftPosts.length;
  await tap(page, SEL.m1p);
  const a = await resp;
  await fulfil(page, a.requestId, 500, ERROR_500);
  const g = await recon;
  let v = await expectM1p(page, "error");
  check(v.verified === "false" && v.prepareDisabled && v.cards.every(c => c.state !== "CURRENT") && !v.status.includes("已准备")
    && v.alertRole === "alert" && !v.alertHidden && v.alert.includes("本机程序未完成请求。"),
    "(a): while reconciling: error, unverified, disabled, no current card, no success notice, safe alert", "p500a", "errors");
  check(!/没有保存|未保存|未创建|未生成|nothing was saved/i.test(v.alert), "(a): alert does not claim nothing was saved " + JSON.stringify(v.alert), "p500a");
  check(v.active === "alert", "(a): focus from the tapped button moves to role=alert -> " + v.active, "focus", "touch");
  let bad = unverifiedClaims(v, 1);
  check(!bad.length, "(a): held recovery shows no current absence claim (hint, placeholder 草稿状态未核实, rev 1 未核实) " + JSON.stringify(bad), "p500a");
  await shot(page, "fail-a-reconciling-" + env.name);
  await page.send("Fetch.continueRequest", {requestId: g.requestId});
  v = await expectM1p(page, "shown", "document.querySelector('.m1p-draft').dataset.m1pVerified === 'true'");
  check(draftPosts.length === posts + 1, "(a): zero automatic POST during reconciliation", "p500a");
  check(v.cards.filter(c => c.state === "CURRENT").length === 1 && v.cards[0].title === "标题：" + h.fixture.title,
    "(a): reconciliation verifies the really-published draft as shown", "p500a");
  check(!v.alertHidden && v.alert.includes("已重新读取最新记录，以下为核实后的状态。") && !v.status.includes("已准备"),
    "(a): failure notice kept with the reconciled line, no 已准备 notice", "p500a", "errors");
  check(v.active !== "body", "(a): focus never dropped to body -> " + v.active, "focus");
  check(v.hint === "" && v.empty === null && revRow(v, 1) === "第 1 版 · 准备 · 草稿：当前",
    "(a): verified read restores the actual state (rev 1 草稿：当前) " + JSON.stringify([v.hint, v.empty, revRow(v, 1)]), "p500a");
  await layout(page, "(a) shown " + env.name, env);
  await shot(page, "fail-a-shown-" + env.name);
  labels.push("(a): REAL publish, response replaced at CDP response stage by the exact contract 500 body");

  // (b) rev 2 prepare; POST 500 (nothing published) + failed reconciliation GET.
  await h.send({cmd: "save", payload: decisionPayload(h, "prepare", r1.result.decision.decision_id, "fail-r2")});
  await openScreening(page, h);
  await expectM1p(page, "idle", "document.querySelector('.m1p-draft').dataset.m1pVerified === 'true'");
  const reqB = hold(page, isCall("POST", "/api/m1/draft"));
  const reconB = hold(page, isCall("GET", "/api/m1/decision"));
  await tap(page, SEL.m1p);
  await fulfil(page, (await reqB).requestId, 500, ERROR_500);
  await fulfil(page, (await reconB).requestId, 500, ERROR_500);
  v = await expectM1p(page, "error", "!document.querySelector('.m1p-draft .m1p-reload').hidden");
  check(v.verified === "false" && v.prepareDisabled && v.prepareAria === "true" && !v.alertHidden && !v.reloadHidden,
    "(b): failed reconciliation -> error, data-m1p-verified=false, actions disabled, alert + 重新读取", "p500b", "errors");
  check(v.reloadSize[0] >= 44 && v.reloadSize[1] >= 44 && v.reloadTab >= 0, "(b): 重新读取 >= 44x44 and keyboard reachable " + JSON.stringify(v.reloadSize), "p500b", "touch");
  check(v.cards.length > 0 && v.cards.every(c => c.state === "HISTORICAL" && c.locked === "true" && c.badge.startsWith("未核实 · historical")),
    "(b): earlier historical cards shown locked as 未核实 · historical · 已失效", "p500b");
  check(v.active === "alert", "(b): focus on role=alert -> " + v.active, "focus");
  bad = unverifiedClaims(v, 2);
  check(!bad.length, "(b): failed recovery shows no current absence claim (hint, placeholder, rev 2 未核实) " + JSON.stringify(bad), "p500b");
  await layout(page, "(b) error " + env.name, env);
  await shot(page, "fail-b-error-" + env.name);
  await tap(page, SEL.reload);
  v = await expectM1p(page, "idle", "document.querySelector('.m1p-draft').dataset.m1pVerified === 'true'");
  check(!v.prepareDisabled && v.alertHidden, "(b): 重新读取 recovers to a verified idle", "p500b");
  check(v.hint === "当前决定还没有本地草稿。" && revRow(v, 2) === "第 2 版 · 准备 · 草稿：无",
    "(b): verified read restores the actual state (idle hint, rev 2 草稿：无) " + JSON.stringify([v.hint, revRow(v, 2)]), "p500b");
  labels.push("(b): FULFILLED 500 on POST (request stage) and FULFILLED 500 on the reconciliation GET /api/m1/decision");

  // Focus origin inside M1-C + input preservation on error.
  const reqF = hold(page, isCall("POST", "/api/m1/draft"));
  await tap(page, SEL.m1p);
  const f = await reqF;
  await focus(page, SEL.reason);
  await evaluate(page, "document.querySelector(" + JSON.stringify(SEL.reason) + ").select(), true");
  await page.send("Input.insertText", {text: "QA fail keep reason"});
  await fulfil(page, f.requestId, 500, ERROR_500);
  v = await expectM1p(page, "idle", "document.querySelector('.m1p-draft').dataset.m1pVerified === 'true' && !document.querySelector('.m1p-draft .m1p-alert').hidden");
  check(v.active === "m1c-reason", "(focus): error while focus is in M1-C keeps focus in M1-C -> " + v.active, "focus");
  check(v.reason === "QA fail keep reason", "(input): M1-C reason typed during the request survives the error and reconciliation", "input");
  check(v.alert.includes("本机程序未完成请求。"), "(errors): failure notice stays in the alert after reconciliation", "errors");

  // (c) Pass-2 renewal during recovery.
  const reqC = hold(page, isCall("POST", "/api/m1/draft"));
  const reconC = hold(page, isCall("GET", "/api/m1/decision"));
  await tap(page, SEL.m1p);
  await fulfil(page, (await reqC).requestId, 500, ERROR_500);
  const gc = await reconC;
  const renewed = await h.send({cmd: "renew"});
  check(typeof renewed.screening === "string" && renewed.screening !== h.screening, "(c): Pass-2 renewal recorded in-process during recovery", "p500c");
  await page.send("Fetch.continueRequest", {requestId: gc.requestId});
  const seen = [];
  for (let i = 0; i < 25; i++) { const s = await m1p(page); seen.push(s.state + ":" + s.prepareDisabled); await sleep(100); }
  check(seen.every(s => s.endsWith(":true")), "(c): preparation never re-enabled during/after the renewal reconciliation " + JSON.stringify([...new Set(seen)]), "p500c");
  await evaluate(page, "openTask(" + JSON.stringify(renewed.screening) + ", true), true");
  v = await expectM1p(page, "historical", "document.querySelector('.m1p-draft').dataset.m1pVerified === 'true'");
  check(v.prepareDisabled && v.hint.includes("RENEWAL_PENDING") && v.cards.length > 0 && v.cards.every(c => c.state === "HISTORICAL" && c.reuse === "false"),
    "(c): renewed screening reconciles to historical (RENEWAL_PENDING), prepare disabled, no reuse", "p500c", "historical", "reuse");
  await layout(page, "(c) historical " + env.name, env);
  await shot(page, "fail-c-renewed-historical-" + env.name);
  labels.push("(c): FULFILLED 500 on POST; reconciliation GET held while the harness recorded a non-red-line Pass-2 renewal");
}

// ---------- redline: real Pass-2 ELIMINATE_RED_LINE pre/post stop; detached S1 POST; radio focus into blocked ----------
async function walkRedline(h) {
  const env = MATRIX[0];
  const ready = "document.querySelector('.m1p-draft').dataset.m1pVerified === 'true'";
  const r1 = await h.send({cmd: "save", payload: decisionPayload(h, "prepare", null, "red-r1")});
  const rev1 = r1.result.decision.decision_id;
  // Pages A and B each hold one S1 POST /api/m1/draft at request stage (it never reaches the server).
  const pages = {};
  for (const name of ["A", "B"]) {
    const p = await openPage(h.url);
    await emulate(p, env);
    await openScreening(p, h);
    await expectM1p(p, "idle", ready);
    const held = hold(p, isCall("POST", "/api/m1/draft"));
    check(await focus(p, SEL.m1p), "redline " + name + ": 准备本地草稿 focusable", "keyboard");
    await key(p, "Enter");
    pages[name] = {page: p, post: await held};
    await expectM1p(p, "preparing");
  }
  // Page M publishes the real Pass-1 draft for decision revision 1.
  const page = await openPage(h.url);
  await emulate(page, env);
  await openScreening(page, h);
  await expectM1p(page, "idle", ready);
  await focus(page, SEL.m1p);
  await key(page, "Enter");
  let v = await expectM1p(page, "shown", ready);
  check(v.cards.filter(c => c.state === "CURRENT" && c.rev === "1").length === 1, "redline: real Pass-1 draft published for decision revision 1", "render");

  const red = await h.send({cmd: "redline"});
  const S2 = red.screening;
  check(typeof S2 === "string" && S2 !== h.screening && red.unstable_supply_hit === true,
    "redline: real Pass-2 screening recorded with unstable_supply.hit == True", "historical");
  const pre = await draftView(page, h, S2);
  check(String(pre.system_block).includes("ELIMINATE_RED_LINE") && pre.current_decision_revision === 1 && pre.can_prepare === false
    && pre.drafts.every(d => d.draft_state === "HISTORICAL" && d.reuse_allowed === false),
    "redline pre-stop: server system_block " + pre.system_block + ", current revision 1, Pass-1 draft historical, no reuse", "historical", "reuse");
  await evaluate(page, "openTask(" + JSON.stringify(S2) + ", true), true");
  await waitFor(page, M1C_STATE + " === 'blocked'", "pre-stop M1-C blocked");
  v = await expectM1p(page, "historical", ready);
  const preCard = v.cards.find(c => c.rev === "1");
  check(preCard && preCard.state === "HISTORICAL" && preCard.reuse === "false" && !preCard.text.includes("已被第 1 版取代")
    && preCard.text.includes("第 1 版决定的草稿，因筛选或状态更新已失效，不能复用。"),
    "redline pre-stop: Pass-1 card historical without self-superseding wording " + JSON.stringify(preCard?.text), "historical", "reuse");
  check(v.prepareDisabled && v.prepareAria === "true" && noReuse(v) && v.hint.includes("ELIMINATE_RED_LINE"),
    "redline pre-stop: prepare and reuse disabled, hint names ELIMINATE_RED_LINE " + JSON.stringify(v.hint), "reuse");
  for (const e of [MATRIX[0], MATRIX[1]]) { await emulate(page, e); await sleep(200); await layout(page, "redline pre-stop " + e.name, e); }
  await shot(page, "redline-prestop-1366-dark");

  // Item 2: S1's held POST resolves (500) after the user switched to S2 -> dropped, no follow-up calls.
  {
    const {page: pa, post} = pages.A;
    await evaluate(pa, "window.__s1m1p = document.querySelector('.m1p-draft'), true");
    const s1Dropped = +(await evaluate(pa, "window.__s1m1p.dataset.m1pDropped"));
    await evaluate(pa, "openTask(" + JSON.stringify(S2) + ", true), true");
    await waitFor(pa, M1C_STATE + " === 'blocked'", "A: S2 M1-C blocked");
    await expectM1p(pa, "historical", ready);
    await sleep(500);
    const before = await m1p(pa);
    const calls = pa.calls.length;
    await fulfil(pa, post.requestId, 500, ERROR_500);
    await waitFor(pa, "+window.__s1m1p.dataset.m1pDropped === " + (s1Dropped + 1), "detached S1 POST 500 drop");
    await sleep(1500);
    const after = await m1p(pa);
    check(await evaluate(pa, "!window.__s1m1p.isConnected"), "item 2: S1 draft section detached after openTask(S2)", "race");
    check(pa.calls.length === calls, "item 2: detached S1 POST 500 -> 0 follow-up /api/m1 calls " + JSON.stringify(pa.calls.slice(calls)), "p500d", "race");
    check(visible(after) === visible(before), "item 2: S2 state/focus/inputs unchanged after the S1 POST 500 (" + after.active + ")", "overwrite", "focus", "input", "errors");
    labels.push("item 2: S1 POST held at CDP request stage, openTask(S2, true), then FULFILLED 500 (exact contract body)");
  }

  // Item 3: an M1-C radio keeps focus through a reconciliation re-read that lands in blocked -> panel h3, never body.
  {
    const {page: pb, post} = pages.B;
    const blockedBody = await fetchJson(pb, "/api/m1/decision?screening=" + encodeURIComponent(S2));
    check(blockedBody.can_save === false, "item 3: real server S2 decision view is blocked (can_save false, " + blockedBody.blocked_reason + ")", "focus");
    check(await focus(pb, SEL.defer), "item 3: M1-C radio focused while S1 POST is held", "focus", "keyboard");
    const recon = hold(pb, isCall("GET", "/api/m1/decision"));
    await fulfil(pb, post.requestId, 500, ERROR_500);
    const g = await recon;
    await fulfil(pb, g.requestId, 200, blockedBody);
    await waitFor(pb, M1C_STATE + " === 'blocked'", "B: M1-C re-read into blocked");
    await sleep(500);
    const f = await m1p(pb);
    const radioDisabled = await evaluate(pb, "document.querySelector(" + JSON.stringify(SEL.defer) + ").matches(':disabled')");
    check(radioDisabled && f.active === "m1c:H3", "item 3: radio-focused re-read into blocked -> focus on the M1-C panel h3, not body -> " + f.active, "focus");
    labels.push("item 3: reconciliation GET held at request stage and FULFILLED 200 with the real server S2 blocked view");
  }

  // Post-stop: trusted record_m1_system_stop -> revision 2 with actor_choice null.
  const stop = await h.send({cmd: "sysstop", screening: S2, parent: rev1, key: "red-stop-" + runTag});
  check(stop.created === true && stop.actor_choice === null && stop.revision === 2, "redline: record_m1_system_stop -> revision 2, actor_choice null", "historical");
  await emulate(page, env);
  await page.send("Page.reload", {ignoreCache: true});
  await waitFor(page, "document.readyState === 'complete' && typeof openTask === 'function'", "reload boot");
  await evaluate(page, "openTask(" + JSON.stringify(S2) + ", true), true");
  await waitFor(page, M1C_STATE + " === 'blocked'", "post-stop M1-C blocked");
  v = await expectM1p(page, "historical", ready + " && document.querySelector('.m1p-draft .m1p-revisions li')?.dataset.revision === '2'");
  const post = await draftView(page, h, S2);
  check(post.current_decision_revision === 2 && post.current_actor_choice === null && post.current_draft === null,
    "redline post-stop: server current revision 2, actor_choice null, no current draft", "historical");
  check(v.hidden === false, "redline post-stop: section.m1p-draft stays visible with actor_choice null", "historical");
  const postCard = v.cards.find(c => c.rev === "1");
  check(v.cards.length === 1 && postCard.state === "HISTORICAL" && postCard.reuse === "false" && postCard.text.includes("已被第 2 版取代"),
    "redline post-stop: Pass-1 card HISTORICAL, data-reuse-allowed=false", "historical", "reuse");
  check(v.revisions[0] === "第 2 版 · 系统停止 · 草稿：无" && v.revisions[1] === "第 1 版 · 准备 · 草稿：historical · 已失效",
    "redline post-stop: revision history " + JSON.stringify(v.revisions), "historical");
  check(v.prepareDisabled && v.prepareAria === "true" && noReuse(v) && v.hint.includes("ELIMINATE_RED_LINE"),
    "redline post-stop: prepare and reuse disabled, hint names ELIMINATE_RED_LINE " + JSON.stringify(v.hint), "reuse");
  for (const e of MATRIX.slice(0, 4)) {
    await emulate(page, e);
    await sleep(200);
    await layout(page, "redline post-stop " + e.name, e);
    await shot(page, "redline-poststop-" + e.name);
  }
  labels.push("redline: REAL Pass-2 ELIMINATE_RED_LINE (unstable_supply.hit True) + record_m1_system_stop, pre- and post-stop");
}

// ---------- recover: 390x844 touch, isolated R3 case ----------
// Real publish of rev 1 -> browser sees 500 -> held GET /api/m1/decision -> another writer saves rev 2 (prepare) on the
// same screening -> release the decision GET -> GET /api/m1/draft fails 500. Rev 1 must never read "草稿：无".
async function walkRecover(h) {
  const page = await openPage(h.url);
  const env = MATRIX[3];
  await emulate(page, env);
  const r1 = await h.send({cmd: "save", payload: decisionPayload(h, "prepare", null, "recover-r1")});
  await openScreening(page, h);
  await expectM1p(page, "idle", "document.querySelector('.m1p-draft').dataset.m1pVerified === 'true'");
  const resp = hold(page, isCall("POST", "/api/m1/draft"), "response");
  const recon = hold(page, isCall("GET", "/api/m1/decision"));
  const posts = draftPosts.length;
  await tap(page, SEL.m1p);
  await fulfil(page, (await resp).requestId, 500, ERROR_500);
  const g = await recon;
  const r2 = await h.send({cmd: "save", payload: decisionPayload(h, "prepare", r1.result.decision.decision_id, "recover-r2")});
  check(r2.result?.decision?.decision_id && r2.result.decision.decision_id !== r1.result.decision.decision_id,"(e): same-screening prepare revision 2 saved while the decision GET is held", "p500a");
  const draftGet = hold(page, isCall("GET", "/api/m1/draft"));
  await page.send("Fetch.continueRequest", {requestId: g.requestId});
  await fulfil(page, (await draftGet).requestId, 500, ERROR_500);
  let v = await expectM1p(page, "error", "!document.querySelector('.m1p-draft .m1p-reload').hidden");
  const bad = unverifiedClaims(v, 1);
  check(!bad.length, "(e): failed rev-2 draft read keeps rev 1 未核实, no absence claim " + JSON.stringify(bad), "p500a");
  check(v.verified === "false" && v.prepareDisabled && v.prepareAria === "true" && !v.reloadHidden && !v.alertHidden,
    "(e): unverified, preparation disabled, 重新读取 visible, alert shown", "p500a", "errors");
  check(draftPosts.length === posts + 1, "(e): zero automatic POST during recovery", "p500a");
  await layout(page, "(e) error " + env.name, env);
  await shot(page, "recover-e-error-" + env.name);
  await tap(page, SEL.reload);
  v = await expectM1p(page, "idle", "document.querySelector('.m1p-draft').dataset.m1pVerified === 'true'");
  check(revRow(v, 1) === "第 1 版 · 准备 · 草稿：historical · 已失效" && revRow(v, 2) === "第 2 版 · 准备 · 草稿：无"
    && v.hint === "当前决定还没有本地草稿。" && !v.prepareDisabled,
    "(e): verified retry -> rev 1 historical, rev 2 idle " + JSON.stringify([revRow(v, 1), revRow(v, 2), v.hint]), "p500a");
  check(draftPosts.length === posts + 1, "(e): retry is read-only (no POST)", "p500a");
  await shot(page, "recover-e-retried-" + env.name);
  labels.push("(e): REAL publish + 500, decision GET held across a same-screening rev-2 save, then FULFILLED 500 on GET /api/m1/draft");
}

// ---------- hidden-alert: 390x844 touch, isolated R4 case ----------
// Request-stage POST 500 (never reaches the server, nothing persisted) -> held GET /api/m1/decision -> same-screening
// rev 2 DEFER saved -> release -> GET /api/m1/draft succeeds with the verified blocked view and no drafts.
// The section must stay visible so the alert (500 message + reconciliation notice) is actually rendered.
async function walkHiddenAlert(h) {
  const page = await openPage(h.url);
  const env = MATRIX[3];
  await emulate(page, env);
  const r1 = await h.send({cmd: "save", payload: decisionPayload(h, "prepare", null, "hidden-r1")});
  await openScreening(page, h);
  await expectM1p(page, "idle", "document.querySelector('.m1p-draft').dataset.m1pVerified === 'true'");
  const req = hold(page, isCall("POST", "/api/m1/draft"));
  const recon = hold(page, isCall("GET", "/api/m1/decision"));
  const posts = draftPosts.length;
  await tap(page, SEL.m1p);
  await fulfil(page, (await req).requestId, 500, ERROR_500);
  const g = await recon;
  const r2 = await h.send({cmd: "save", payload: decisionPayload(h, "defer", r1.result.decision.decision_id, "hidden-r2")});
  check(r2.result?.decision?.decision_id && r2.result.decision.decision_id !== r1.result.decision.decision_id,
    "(f): same-screening DEFER revision 2 saved while the decision GET is held", "p500a");
  await page.send("Fetch.continueRequest", {requestId: g.requestId});
  const v = await expectM1p(page, "blocked", "document.querySelector('.m1p-draft').dataset.m1pVerified === 'true'");
  const server = await draftView(page, h, h.screening);
  check(server.current_decision_revision === 2 && server.current_actor_choice === "defer" && !(server.drafts || []).length
    && server.current_draft === null, "(f): server view rev 2 defer, zero drafts (request-stage 500 persisted nothing)", "p500a");
  const rects = await evaluate(page, "(() => { const s = document.querySelector('.m1p-draft'), a = s.querySelector('.m1p-alert');"
    + " return {section: s.getClientRects().length, alert: a.getClientRects().length, alertHeight: a.getBoundingClientRect().height,"
    + " display: getComputedStyle(s).display}; })()");
  check(v.verified === "true" && v.state === "blocked" && v.cards.length === 0,
    "(f): verified blocked readback, zero cards " + JSON.stringify({state: v.state, verified: v.verified, cards: v.cards.length}), "p500a");
  check(v.hidden === false && rects.section > 0 && rects.display !== "none",
    "(f): section stays visible while its alert is shown " + JSON.stringify({hidden: v.hidden, ...rects}), "p500a", "errors");
  check(!v.alertHidden && v.alertRole === "alert" && v.alert.includes("准备本地草稿未完成") && v.alert.includes("本机程序未完成请求。")
    && v.alert.includes("已重新读取最新记录，以下为核实后的状态。") && rects.alert > 0 && rects.alertHeight > 0,
    "(f): alert rendered with the 500 message and the reconciliation text, nonempty client rects " + JSON.stringify(v.alert), "errors");
  check(v.status === "" && !/已准备本地草稿/.test(v.text), "(f): no success notice " + JSON.stringify(v.status), "errors");
  check(v.prepareDisabled && v.prepareAria === "true" && noReuse(v), "(f): preparation disabled, no reuse control", "p500a");
  check(draftPosts.length === posts + 1, "(f): exactly one POST /api/m1/draft (no automatic retry)", "p500a");
  await layout(page, "(f) blocked " + env.name, env);
  await shot(page, "hidden-alert-f-blocked-" + env.name);
  labels.push("(f): request-stage POST 500, decision GET held across a same-screening rev-2 DEFER save, draft GET 200 blocked");
}

// ---------- Run ----------
let failure = null;
const egress = [];
(async () => {
  check(await port8788Closed(), "port 8788 closed before the run", "isolated");
  const version = await launchBrowser();
  labels.push("browser " + version);
  const only = process.env.DT_M1P_ONLY;
  const walks = [["main", walkMain], ["race", walkRace], ["fail", walkFail], ["recover", walkRecover], ["hidden", walkHiddenAlert], ["redline", walkRedline]];
  for (const [tag, walk] of walks.filter(([tag]) => !only || tag === only)) {
    const h = await startHarness(tag);
    try { await walk(h); } finally {
      const final = await stopHarness(h);
      egress.push({tag, final});
      check(final && final.attempts === 0 && final.clean === true, tag + ": harness shut down cleanly with 0 egress attempts", "egress");
    }
  }
  check(foreign.length === 0, "0 foreign browser requests " + JSON.stringify(foreign), "egress");
  check(draftPosts.every(p => p.keys.join() === "decision_id,screening" && p.query === ""), "every POST /api/m1/draft body = {screening, decision_id}, no clock", "isolated");
  check(await port8788Closed(), "port 8788 still closed after the run", "isolated");
})().catch(error => { failure = error; }).finally(async () => {
  await closeBrowser();
  for (const h of harnesses) if (h.child.exitCode === null) h.child.kill();
  for (const profile of profiles) { try { isolation.removeProfile ? isolation.removeProfile(profile) : fs.rmSync(profile.dir, {recursive: true, force: true}); } catch {} }
  const missing = Object.keys(ITEMS).filter(k => itemHits[k] === 0);
  if (!failure) for (const k of Object.keys(ITEMS)) if (itemHits[k]) console.log("PASS L126 " + k + " — " + ITEMS[k] + " (" + itemHits[k] + " checks)");
  fs.mkdirSync(evidenceDir, {recursive: true});
  fs.writeFileSync(path.join(evidenceDir, "m1p-verifier-summary.json"), JSON.stringify({checks, itemHits, missing, labels,
    draftPosts, foreign, egress, artifacts, failure: failure ? String(failure.stack || failure) : null}, null, 2) + "\n");
  if (failure || missing.length) {
    console.error("FAIL " + (failure ? (failure.stack || failure) : "line-126 items without a PASS: " + missing.join(", ")));
    process.exit(1);
  }
  console.log("M1-P verifier: " + checks + " checks passed; evidence " + evidenceDir);
  process.exit(0);
});
