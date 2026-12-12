"use strict";

// M1-C customer choice panel verifier (slice 3). Design: work/2026-12-12/m1-wave4/m1-c-evidence/02-qa-slice2.md.
// Two throwaway workbenches, each on its own QA profile (qa-isolation prefix) and free port (never 8788):
//  - "main": a mapped selection-offline-screen screening with no decision yet;
//  - "stop": the pass-two STOP case, where the server blocks every choice (can_save false).
// Each one is served by an inline Python harness that builds Workbench with an injected m1_clock (Python-only test
// hook, never over HTTP) and reuses the D2 steps of verify_m1_seller_mapping.MappingTest. A headless Chrome/Edge,
// driven over the DevTools protocol, walks the panel through every data-m1c-state:
//   loading, load-failed, no-decision, review, deferred, blocked, saving,
//   failed-409, failed-422, failed-network, saved, plus undo and reload persistence.
// Real server responses: 409 (stale parent: an in-process save lands while the browser POST is held), 422 (the
// harness clock moves past the evidence review time, so the server rejects the evidence), blocked (STOP).
// Browser-side only: load-failed (fulfilled 500 on GET, labelled), failed-network (Fetch.failRequest), saving (held POST).
// Every browser POST to /api/m1/decision must carry exactly the five POST_FIELDS keys and no clock.
// Round 2 (slice B, Role 2 item 7): every foreign request is failed with BlockedByClient (a probe proves it);
// failed-network/409/422 assert empty status, unchanged history, preserved draft and focus on .m1c-alert; a third
// workbench ("pair") walks real browser saves r1 prepare -> r2 defer -> r3 prepare, where r3's post-save GET is a
// fulfilled 500 that must not read as saved and recovers via 重新读取 with focus inside the panel; a dirty
// sessionStorage draft survives a full Page.reload; a CN screening shows no panel and makes no decision call;
// object-shaped dimensions/counterevidence/gates never render "[object Object]"; four distinct accessible names and
// the unknown returns row in every loaded state; every control :disabled while a save is in flight.
// Node built-ins, project Python and an installed browser only. Exit 0 = all assertions passed.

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
const POST_KEYS = ["actor_choice", "idempotency_key", "parent_decision_id", "reason", "screening"];
const STATES = ["loading", "load-failed", "no-decision", "review", "deferred", "blocked", "saving",
  "failed-409", "failed-422", "failed-network", "saved"];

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
const evidenceDir = process.env.DT_M1C_EVIDENCE_DIR || path.join(os.tmpdir(), "dt-m1c-evidence-" + runTag);
const reached = new Set();
const posts = [];
const artifacts = [];
const labels = [];
const focusTrail = [];
const foreign = [];
const blocked = [];
const ariaByState = {};
const PROBE = "http://qa-foreign.invalid/m1c-probe";
const NAME_PREFIX = {"no-decision": "待决定", review: "待审核", deferred: "已暂缓", blocked: "已阻止"};
const profiles = [];
const harnesses = [];
let browser = null;
let checks = 0;

function check(condition, message) {
  assert.ok(condition, message);
  checks += 1;
}

function port8788Closed() {
  return new Promise(resolve => {
    const socket = net.connect({host: "127.0.0.1", port: 8788});
    socket.once("connect", () => { socket.destroy(); resolve(false); });
    socket.once("error", () => resolve(true));
    socket.setTimeout(1500, () => { socket.destroy(); resolve(true); });
  });
}

// ---------- Python harness (in-process clock, real D2 functions) ----------
const HARNESS = String.raw`
import json, sys, threading
from pathlib import Path
from unittest.mock import patch
from http.server import ThreadingHTTPServer
mode, profile, port = sys.argv[1], Path(sys.argv[2]).resolve(), int(sys.argv[3])
assert port != 8788
import verify_m1_seller_mapping as vm
# R3 P2 item 2: the D2 audit guard (verify_m1_seller_mapping.guard) is active before provisioning and serving.
sys.addaudithook(vm.guard)
def shape(result):
    if isinstance(result, dict) and "decision" in result:
        return result
    if isinstance(result, (tuple, list)) and len(result) == 2:
        return {"decision": result[0], "created": result[1]}
    return {"decision": result, "created": None}
def out(**fields):
    print("M1C " + json.dumps(fields), flush=True)
t = vm.MappingTest()
t.profile, t.now = profile, vm.FIRST
clean = False
try:
    app = t.configured()
    screen = t.screening(app)
    if mode == "main":
        app.intake_m1_seller_mapping(screen, t.crosswalk())
        target = screen
    else:
        source = vm.draft_fixture.SellerDraftTest()
        source.setUp()
        t.addCleanup(source.doCleanups)
        crosswalk = t.crosswalk()
        seller = crosswalk["seller_identity"] = {**source.seller, "workspace_id": t.context["workspace_id"],
                                                  "seller_shop": t.context["seller_shop"]}
        source.seller = seller
        for item in source.sources.values():
            item["seller_identity"] = seller
        store = vm.draft_fixture.seller_draft.SellerDraftStore(app.m1.decisions, load_seller_source=source.sources.get)
        dossier_input = source.dossier()
        dossier_input["as_of"] = vm.FIRST
        for item in source.sources.values():
            item["observed_at"] = vm.evidence.CAPTURED_AT
        dossier_input["evidence"]["observed_at"] = vm.evidence.CAPTURED_AT
        store.save_dossier(vm.draft_fixture.DOSSIER, dossier_input, seller, mode="offline", now=vm.FIRST)
        crosswalk["dossier_task_id"] = vm.draft_fixture.DOSSIER
        app.intake_m1_seller_mapping(screen, crosswalk)
        first = shape(app.m1.save(t.post(screen), now=t.now))["decision"]
        store.save("clip-case", first["decision_id"], mode="offline", now=vm.FIRST)
        t.now = vm.LATER
        later = t.screening(app, 2)
        app.intake_m1_seller_mapping(later, crosswalk, previous_screening=screen)
        target = later
    with patch("socket.getfqdn", return_value="127.0.0.1"):
        server = ThreadingHTTPServer(("127.0.0.1", port), vm.Handler)
    server.workbench = app
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    out(url=f"http://127.0.0.1:{server.server_port}", screening=target, now=t.now, attempts=len(vm.EGRESS_ATTEMPTS))
    clocks = {"FIRST": vm.FIRST, "LATER": vm.LATER, "REVIEW_AT": vm.evidence.REVIEW_AT}
    for line in sys.stdin:
        command = json.loads(line)
        try:
            if command["cmd"] == "now":
                t.now = clocks[command["value"]]
                out(ok=True, now=t.now)
            elif command["cmd"] == "save":
                result = shape(app.m1.save(command["payload"], now=t.now))
                out(ok=True, result=result)
            elif command["cmd"] == "egress_probe":
                # Synthetic denied event for the isolated negative test: only the audit event is raised;
                # no socket is created and nothing is sent.
                sys.audit("socket.gethostbyaddr", "qa-synthetic-denied.invalid")
                out(ok=True)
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

async function startHarness(mode, tag = mode) {
  const profile = isolation.createProfile(plan, runTag + "-" + tag);
  profiles.push(profile);
  const port = await isolation.freePort(registry);
  isolation.checkPort(port, registry);
  check(port !== 8788, mode + ": QA port is not 8788");
  const env = {...process.env, PYTHONDONTWRITEBYTECODE: "1",
    PYTHONPATH: [path.join(ROOT, "tools", "dt-client-poster-mvp"), path.join(ROOT, "tests", "workbench")].join(path.delimiter)};
  const child = spawn(plan.python, ["-B", "-X", "utf8", "-c", HARNESS, mode, profile.dir, String(port)],
    {cwd: ROOT, env, stdio: ["pipe", "pipe", "pipe"], windowsHide: true});
  const harness = {mode, tag, child, profile, port, queue: [], waiters: [], stderr: "", final: null};
  harnesses.push(harness);
  child.stderr.on("data", chunk => { harness.stderr += chunk; });
  const lines = readline.createInterface({input: child.stdout});
  harness.drained = new Promise(resolve => lines.once("close", resolve));
  lines.on("line", line => {
    if (!line.startsWith("M1C ")) return;
    const message = JSON.parse(line.slice(4));
    // Item 2: the shutdown record (egress attempt count + clean flag) is kept for the gate, not handed to a waiter.
    if (message.closed) { harness.final = message; return; }
    const waiter = harness.waiters.shift();
    if (waiter) waiter(message); else harness.queue.push(message);
  });
  harness.next = (timeout = 60000) => new Promise((resolve, reject) => {
    if (harness.queue.length) return resolve(harness.queue.shift());
    const timer = setTimeout(() => reject(new Error(mode + " harness silent; stderr:\n" + harness.stderr.slice(-3000))), timeout);
    child.once("exit", code => { clearTimeout(timer); reject(new Error(mode + " harness exited " + code + ":\n" + harness.stderr.slice(-3000))); });
    harness.waiters.push(message => { clearTimeout(timer); resolve(message); });
  });
  harness.send = async command => {
    child.stdin.write(JSON.stringify(command) + "\n");
    const reply = await harness.next();
    if (!reply.ok) throw new Error(mode + " harness " + command.cmd + " failed: " + reply.error);
    return reply;
  };
  const ready = await harness.next(120000);
  check(ready.url === "http://127.0.0.1:" + port, mode + ": harness bound the selected QA port");
  check(ready.attempts === 0, tag + ": D2 audit guard active, 0 egress attempts through provisioning (" + ready.attempts + ")");
  harness.url = ready.url;
  harness.screening = ready.screening;
  return harness;
}

async function stopHarness(harness) {
  if (harness.child.exitCode === null) {
    try {
      harness.child.stdin.write(JSON.stringify({cmd: "stop"}) + "\n");
      harness.child.stdin.end();
    } catch {}
    const done = await Promise.race([new Promise(resolve => harness.child.once("exit", () => resolve(true))), sleep(15000)]);
    if (!done) harness.child.kill();
  }
  await Promise.race([harness.drained, sleep(3000)]);
  return harness.final;
}

// R3 P2 item 2: per-harness egress gate. Missing count, nonzero count or unclean shutdown -> failure text.
function egressGate(final) {
  if (!final || typeof final.attempts !== "number") return "egress count missing";
  if (final.attempts !== 0) return "egress attempts=" + final.attempts + " " + JSON.stringify(final.events || []);
  if (final.clean !== true) return "harness did not shut down cleanly";
  return null;
}
const egressReport = [];
let egressNegative = null;

// Isolated negative test: a synthetic denied audit event (no socket, no traffic) must be counted and must fail the gate.
async function walkEgressNegative() {
  const neg = await startHarness("main", "egress-neg");
  neg.child.stdin.write(JSON.stringify({cmd: "egress_probe"}) + "\n");
  const reply = await neg.next();
  check(reply.ok === false && /Unexpected outbound call: socket\.gethostbyaddr/.test(reply.error),
    "egress-neg: synthetic denied event raised by the guard " + JSON.stringify(reply));
  const final = await stopHarness(neg);
  check(final && final.attempts === 1 && (final.events || []).join() === "socket.gethostbyaddr" && final.clean === true,
    "egress-neg: harness reports attempts=1 and still shuts down cleanly " + JSON.stringify(final));
  const verdict = egressGate(final);
  let failed = false;
  try { assert.ok(verdict === null, "egress gate: " + verdict); } catch { failed = true; }
  check(failed && verdict.startsWith("egress attempts=1"), "egress-neg: a nonzero count fails the verifier gate (" + verdict + ")");
  const missing = [egressGate(null), egressGate({closed: true, clean: true}), egressGate({closed: true, clean: false, attempts: 0})];
  check(missing[0] === "egress count missing" && missing[1] === "egress count missing" && missing[2] === "harness did not shut down cleanly",
    "egress-neg: missing count and unclean shutdown fail the gate " + JSON.stringify(missing));
  egressNegative = {tag: neg.tag, reply, final, verdict, missing, foreign_requests_during: foreign.length};
  fs.mkdirSync(evidenceDir, {recursive: true});
  fs.writeFileSync(path.join(evidenceDir, "egress-negative-test.json"), JSON.stringify(egressNegative, null, 2) + "\n");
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
  const socket = new URL(version.webSocketDebuggerUrl);
  check(socket.hostname === "127.0.0.1", "browser: DevTools on loopback");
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

async function openPage(origin) {
  const dt = browser.devtools;
  const {targetId} = await dt.send("Target.createTarget", {url: "about:blank"});
  const {sessionId} = await dt.send("Target.attachToTarget", {targetId, flatten: true});
  const page = {sessionId, targetId, origin, holds: [], decisionCalls: []};
  page.send = (method, params, timeout) => dt.send(method, params, sessionId, timeout);
  dt.listeners.add(message => {
    if (message.sessionId !== sessionId || message.method !== "Fetch.requestPaused") return;
    const {requestId, request} = message.params;
    if (!request.url.startsWith(origin + "/")) {
      // Never let a foreign request leave the machine: fail it in the browser and record it.
      foreign.push(request.url);
      page.send("Fetch.failRequest", {requestId, errorReason: "BlockedByClient"})
        .then(() => blocked.push(request.url), () => {});
      return;
    }
    if (new URL(request.url).pathname === "/api/m1/decision") page.decisionCalls.push(request.method + " " + request.url);
    const hold = page.holds.findIndex(h => h.match(request));
    if (hold >= 0) {
      const [h] = page.holds.splice(hold, 1);
      h.resolve({requestId, request});
    } else page.send("Fetch.continueRequest", {requestId}).catch(() => {});
  });
  await page.send("Page.enable");
  await page.send("Runtime.enable");
  await page.send("Fetch.enable", {patterns: [{urlPattern: "*", requestStage: "Request"}]});
  return page;
}

const isDecision = method => request => request.method === method && new URL(request.url).pathname === "/api/m1/decision";

function hold(page, match) {
  return new Promise(resolve => page.holds.push({match, resolve}));
}

function capture(request) {
  const url = new URL(request.url);
  const body = JSON.parse(request.postData);
  posts.push({keys: Object.keys(body).sort(), query: url.search, body});
  return body;
}

async function evaluate(page, expression) {
  const result = await page.send("Runtime.evaluate", {expression, awaitPromise: true, returnByValue: true});
  if (result.exceptionDetails) throw new Error("page: " + (result.exceptionDetails.exception?.description || result.exceptionDetails.text));
  return result.result.value;
}

async function waitFor(page, expression, what, timeout = 20000) {
  for (const started = Date.now(); ; ) {
    const value = await evaluate(page, expression).catch(() => null);
    if (value) return value;
    if (Date.now() - started > timeout) throw new Error("Timed out waiting for " + what);
    await sleep(100);
  }
}

const STATE = "document.querySelector('.m1c-panel')?.dataset.m1cState";
// Same pattern as verify-m1v-decision-view.cjs:37.
const LIVE_CONTROL = /(publish|purchase|buy|checkout|order|pay|上架|发布|购买|下单|支付|结算)/i;
async function expectState(page, state, loaded = true) {
  await waitFor(page, STATE + " === " + JSON.stringify(state), "data-m1c-state=" + state);
  check((await evaluate(page, STATE)) === state, "panel reaches " + state);
  reached.add(state);
  if (!loaded) return;
  // Item 4: once a view has loaded, the unknown returns row is present in every state.
  const f = await form(page);
  check(f.returnsRow, state + ": unknown returns/after-sales row present");
  check(!f.evidence.includes("[object Object]"), state + ": no [object Object] in the evidence");
  // R2 item 3c: zero live publish/purchase controls inside .m1c-panel (regex from verify-m1v-decision-view.cjs:37).
  const live = await evaluate(page, `(() => { const re = ${LIVE_CONTROL.toString()};
    return [...document.querySelectorAll(".m1c-panel a[href], .m1c-panel button, .m1c-panel input, .m1c-panel select, .m1c-panel textarea, .m1c-panel [role=button], .m1c-panel [role=link], .m1c-panel [role=menuitem]")]
      .filter(e => !e.hidden && !e.disabled && e.getClientRects().length)
      .map(e => [e.textContent, e.value, e.name, e.id, e.getAttribute("href"), e.getAttribute("aria-label"), e.getAttribute("data-action")].filter(Boolean).join(" "))
      .filter(t => re.test(t)); })()`);
  check(Array.isArray(live) && live.length === 0, state + ": zero live publish/purchase controls in .m1c-panel " + JSON.stringify(live));
  if (NAME_PREFIX[state]) {
    check(f.label.startsWith(NAME_PREFIX[state] + "："), state + ": accessible name " + JSON.stringify(f.label));
    ariaByState[state] = f.label;
  }
}

async function assertFailed(page, state, before, expect) {
  const f = await form(page);
  check(f.status === "", state + ": status is empty, got " + JSON.stringify(f.status));
  check(f.history.join() === before.join(), state + ": history unchanged " + JSON.stringify(f.history));
  check(f.draft && f.draft.choice === expect.choice && f.draft.reason === expect.reason, state + ": stored draft preserved " + JSON.stringify(f.draft));
  check(f[expect.choice] && f.reason === expect.reason, state + ": form keeps the draft");
  check(f.alertFocused && !f.alertHidden, state + ": focus on .m1c-alert");
  return f;
}

const KEYS = {Tab: {key: "Tab", code: "Tab", windowsVirtualKeyCode: 9},
  Space: {key: " ", code: "Space", windowsVirtualKeyCode: 32, text: " "},
  Enter: {key: "Enter", code: "Enter", windowsVirtualKeyCode: 13, text: "\r"}};
async function key(page, name) {
  const spec = KEYS[name];
  await page.send("Input.dispatchKeyEvent", {type: "keyDown", ...spec});
  await page.send("Input.dispatchKeyEvent", {type: "keyUp", key: spec.key, code: spec.code, windowsVirtualKeyCode: spec.windowsVirtualKeyCode});
  const active = await evaluate(page, "(e => e ? e.tagName.toLowerCase() + (e.type ? '[' + e.type + ']' : '') + (e.value && e.type === 'radio' ? '=' + e.value : '') + (e.textContent && e.tagName === 'BUTTON' ? ':' + e.textContent : '') : 'none')(document.activeElement)");
  focusTrail.push(name + " -> " + active);
}
const focus = (page, selector) => evaluate(page, "document.querySelector(" + JSON.stringify(selector) + ").focus(), document.activeElement === document.querySelector(" + JSON.stringify(selector) + ")");
const typeText = (page, text) => page.send("Input.insertText", {text});

const SEL = {prepare: ".m1c-panel input[value=prepare]", defer: ".m1c-panel input[value=defer]",
  reason: ".m1c-panel textarea", save: ".m1c-panel .m1c-button.primary",
  undo: ".m1c-panel .m1c-actions .m1c-button:not(.primary)", retry: ".m1c-panel > button.m1c-button"};
const form = page => evaluate(page, `(() => { const q = s => document.querySelector(s); return {
  prepare: q(${JSON.stringify(SEL.prepare)}).checked, defer: q(${JSON.stringify(SEL.defer)}).checked,
  prepareDisabled: q(${JSON.stringify(SEL.prepare)}).matches(":disabled"), deferDisabled: q(${JSON.stringify(SEL.defer)}).matches(":disabled"),
  reasonDisabled: q(${JSON.stringify(SEL.reason)}).matches(":disabled"),
  reason: q(${JSON.stringify(SEL.reason)}).value, saveDisabled: q(${JSON.stringify(SEL.save)}).disabled,
  busy: q(${JSON.stringify(SEL.save)}).getAttribute("aria-busy"), undoHidden: q(${JSON.stringify(SEL.undo)}).hidden,
  undoDisabled: q(${JSON.stringify(SEL.undo)}).disabled, retryDisabled: q(${JSON.stringify(SEL.retry)}).disabled,
  label: q(".m1c-panel").getAttribute("aria-label"), evidence: q(".m1c-evidence").textContent,
  returnsRow: [...document.querySelectorAll(".m1c-evidence dt")].some(dt => dt.textContent === "退货与售后"
    && (dt.nextElementSibling?.textContent || "").startsWith("unknown")),
  draft: (k => k ? JSON.parse(sessionStorage.getItem(k)) : null)(Object.keys(sessionStorage).find(k => k.startsWith("m1c-draft:"))),
  alertFocused: document.activeElement === q(".m1c-alert"),
  inPanel: document.activeElement !== document.body && q(".m1c-panel").contains(document.activeElement),
  active: document.activeElement?.value ?? document.activeElement?.tagName ?? null,
  retryHidden: q(${JSON.stringify(SEL.retry)}).hidden, alertHidden: q(".m1c-alert").hidden, alert: q(".m1c-alert").textContent,
  status: q(".m1c-status").textContent, current: q(".m1c-current").textContent,
  history: [...document.querySelectorAll(".m1c-history li[data-revision]")].map(li => li.dataset.revision),
  focused: document.activeElement?.dataset?.revision ?? null }; })()`);

async function shot(page, name) {
  await evaluate(page, "document.querySelector('.m1c-panel')?.scrollIntoView({block: 'start'}), true");
  await sleep(150);
  const {data} = await page.send("Page.captureScreenshot", {format: "png"});
  const bytes = Buffer.from(data, "base64");
  fs.mkdirSync(evidenceDir, {recursive: true});
  const file = path.join(evidenceDir, name + ".png");
  fs.writeFileSync(file, bytes);
  artifacts.push({file: path.basename(file), sha256: sha(bytes), bytes: bytes.length});
}

async function emulate(page, {width, height, mobile, scheme, motion}) {
  await page.send("Emulation.setDeviceMetricsOverride", {width, height, deviceScaleFactor: 1, mobile});
  await page.send("Emulation.setTouchEmulationEnabled", {enabled: mobile, maxTouchPoints: mobile ? 5 : 1});
  await page.send("Emulation.setEmulatedMedia", {features: [
    {name: "prefers-color-scheme", value: scheme}, {name: "prefers-reduced-motion", value: motion}]});
}

async function openScreening(page, harness) {
  await page.send("Page.navigate", {url: harness.url + "/"});
  await waitFor(page, "document.readyState === 'complete' && typeof openTask === 'function'", "workbench boot");
  await evaluate(page, "openTask(" + JSON.stringify(harness.screening) + ", true), true");
}

// ---------- Walk ----------
async function walkMain(harness) {
  const page = await openPage(harness.url);
  await emulate(page, {width: 1366, height: 768, mobile: false, scheme: "light", motion: "no-preference"});

  // loading -> load-failed (fulfilled 500, browser-side) -> retry -> no-decision
  const firstGet = hold(page, isDecision("GET"));
  await openScreening(page, harness);
  const held = await firstGet;
  await expectState(page, "loading", false);
  check(new URL(held.request.url).searchParams.get("screening") === harness.screening, "GET names the screening only");
  check(!new URL(held.request.url).searchParams.has("now"), "GET carries no clock");
  const f0 = await form(page);
  check(f0.prepareDisabled && f0.deferDisabled && f0.reasonDisabled && f0.saveDisabled && f0.undoHidden,
    "loading: form locked (prepare/defer/reason/save disabled, undo hidden) while view === null");
  await shot(page, "01-loading-desktop-light");
  labels.push("load-failed: FULFILLED 500 (browser-side response on GET; a server read failure is not the subject)");
  await page.send("Fetch.fulfillRequest", {requestId: held.requestId, responseCode: 500,
    responseHeaders: [{name: "Content-Type", value: "application/json"}],
    body: Buffer.from(JSON.stringify({error: {code: "QA_FULFILLED_500", message: "QA fulfilled 500"}})).toString("base64")});
  await expectState(page, "load-failed", false);
  let f = await form(page);
  check(!f.retryHidden && !f.alertHidden && f.alert.includes("500"), "load-failed shows alert with status and retry");
  check(f.prepareDisabled && f.deferDisabled && f.reasonDisabled && f.saveDisabled && f.undoHidden,
    "initial load-failed: form locked (prepare/defer/reason/save disabled, undo hidden) while view === null");
  check(await evaluate(page, "document.activeElement === document.querySelector('.m1c-alert')"), "load-failed moves focus to the alert");
  await shot(page, "02-load-failed-desktop-light");
  await focus(page, SEL.retry);
  await key(page, "Enter");
  await expectState(page, "no-decision");
  check((await form(page)).inPanel, "load-failed retry: focus stays inside .m1c-panel");
  f = await form(page);
  check(!f.prepare && !f.defer && f.reason === "" && f.undoHidden && f.saveDisabled, "no-decision: empty form, undo hidden, save disabled");
  check(f.current.includes("尚未决定") && f.history.length === 0, "no-decision: no current decision and empty history");
  await shot(page, "03-no-decision-desktop-light");

  // undo (keyboard): choose + type, then undo returns to the committed (empty) form
  check(await focus(page, SEL.prepare), "prepare radio focusable");
  await key(page, "Space");
  await key(page, "Tab");
  await typeText(page, "QA undo draft");
  await key(page, "Tab");
  await key(page, "Tab");
  f = await form(page);
  check(f.prepare && f.reason === "QA undo draft" && !f.undoHidden && !f.saveDisabled, "dirty form enables save and undo");
  check(await evaluate(page, `document.activeElement === document.querySelector(${JSON.stringify(SEL.undo)})`), "Tab order reaches undo");
  await key(page, "Enter");
  f = await form(page);
  check(!f.prepare && f.reason === "" && f.undoHidden && f.saveDisabled && f.status === "已撤销未保存的修改。", "undo restores the committed form");
  check((await evaluate(page, STATE)) === "no-decision", "undo keeps state no-decision");
  check(await evaluate(page, "Object.keys(sessionStorage).filter(k => k.startsWith('m1c-draft:')).length === 0"), "undo clears the stored draft");

  // failed-network (Fetch.failRequest)
  await focus(page, SEL.prepare);
  await key(page, "Space");
  await key(page, "Tab");
  await typeText(page, "QA keyboard reason");
  await key(page, "Tab");
  check(await evaluate(page, `document.activeElement === document.querySelector(${JSON.stringify(SEL.save)})`), "Tab order reaches save");
  const netPost = hold(page, isDecision("POST"));
  await key(page, "Enter");
  const failed = await netPost;
  const netBody = capture(failed.request);
  await page.send("Fetch.failRequest", {requestId: failed.requestId, errorReason: "InternetDisconnected"});
  await expectState(page, "failed-network");
  await assertFailed(page, "failed-network", [], {choice: "prepare", reason: "QA keyboard reason"});
  f = await form(page);
  check(f.prepare && f.reason === "QA keyboard reason" && !f.alertHidden, "failed-network keeps the draft and shows the alert");
  check(netBody.parent_decision_id === null && netBody.actor_choice === "prepare", "first POST: no parent, prepare");
  await shot(page, "04-failed-network-desktop-light");

  // saving (held POST) -> real 409 (stale parent: an in-process save lands first)
  const heldPost = hold(page, isDecision("POST"));
  await focus(page, SEL.save);
  await key(page, "Enter");
  const pending = await heldPost;
  const retryBody = capture(pending.request);
  await expectState(page, "saving");
  f = await form(page);
  check(f.saveDisabled && f.busy === "true" && f.status === "正在保存…", "saving: save disabled, aria-busy, status text");
  check(f.prepareDisabled && f.deferDisabled && f.reasonDisabled && f.undoDisabled && f.retryDisabled,
    "saving: choices, reason, undo and retry :disabled while the POST is in flight " + JSON.stringify(f));
  check(retryBody.idempotency_key === netBody.idempotency_key, "retry of the same draft reuses the idempotency key");
  await shot(page, "05-saving-desktop-light");
  const outside = await harness.send({cmd: "save", payload: {screening: harness.screening, parent_decision_id: null,
    idempotency_key: "qa-outside-" + runTag, actor_choice: "prepare", reason: "Outside save makes the page parent stale."}});
  check(outside.result.created === true, "in-process save created revision 1 (stale parent for the page)");
  await page.send("Fetch.continueRequest", {requestId: pending.requestId});
  await expectState(page, "failed-409");
  await assertFailed(page, "failed-409", [], {choice: "prepare", reason: "QA keyboard reason"});
  f = await form(page);
  check(!f.retryHidden && f.alert.includes("409") && f.prepare && f.reason === "QA keyboard reason", "failed-409: retry shown, draft kept");
  await shot(page, "06-failed-409-desktop-light");

  // review (current = prepare)
  await focus(page, SEL.retry);
  await key(page, "Enter");
  await expectState(page, "review");
  check((await form(page)).inPanel, "failed-409 retry: focus stays inside .m1c-panel");
  f = await form(page);
  check(f.current.includes("准备") && f.current.includes("第 1 版") && f.history.join() === "1", "review shows revision 1 prepare");
  check(f.reason === "QA keyboard reason" && !f.undoHidden, "review restores the unsaved draft over the new parent");
  await shot(page, "07-review-desktop-light");

  // real 422: harness clock moves to the evidence review time; the server rejects the evidence
  await harness.send({cmd: "now", value: "REVIEW_AT"});
  await focus(page, SEL.defer);
  await key(page, "Space");
  const post422 = hold(page, isDecision("POST"));
  await focus(page, SEL.save);
  await key(page, "Enter");
  const p422 = await post422;
  const body422 = capture(p422.request);
  check(body422.parent_decision_id === outside.result.decision.decision_id && body422.actor_choice === "defer", "422 POST names the new parent");
  await page.send("Fetch.continueRequest", {requestId: p422.requestId});
  await expectState(page, "failed-422");
  await assertFailed(page, "failed-422", ["1"], {choice: "defer", reason: "QA keyboard reason"});
  f = await form(page);
  check(f.alert.includes("422") && f.defer, "failed-422: alert with status, draft kept");
  labels.push("failed-422: REAL server 422 (evidence past REVIEW_AT via the Python-only m1_clock hook)");
  await shot(page, "08-failed-422-desktop-light");
  await harness.send({cmd: "now", value: "FIRST"});

  // saved
  const okPost = hold(page, isDecision("POST"));
  await focus(page, SEL.save);
  await key(page, "Enter");
  const pOk = await okPost;
  capture(pOk.request);
  await page.send("Fetch.continueRequest", {requestId: pOk.requestId});
  await expectState(page, "saved");
  f = await form(page);
  check(f.status === "已保存第 2 版。" && f.history.join() === "1,2" && f.focused === "2", "saved: status, history 1,2, focus on revision 2");
  check(await evaluate(page, "Object.keys(sessionStorage).filter(k => k.startsWith('m1c-draft:')).length === 0"), "saved clears the draft");
  await shot(page, "09-saved-desktop-light");

  // reload persistence -> deferred
  await page.send("Page.reload", {ignoreCache: true});
  await waitFor(page, "document.readyState === 'complete' && typeof openTask === 'function'", "reload boot");
  await evaluate(page, "openTask(" + JSON.stringify(harness.screening) + ", true), true");
  await expectState(page, "deferred");
  f = await form(page);
  check(f.current.includes("暂缓") && f.current.includes("第 2 版") && f.history.join() === "1,2" && f.defer && f.undoHidden,
    "reload: deferred revision 2 persists from the server");
  reached.add("reload");
  await shot(page, "10-deferred-reload-desktop-light");

  // schemes, narrow viewport, reduced motion
  const light = await evaluate(page, "getComputedStyle(document.querySelector('.m1c-panel')).backgroundColor");
  await emulate(page, {width: 1366, height: 768, mobile: false, scheme: "dark", motion: "no-preference"});
  await sleep(200);
  check(await evaluate(page, "matchMedia('(prefers-color-scheme: dark)').matches"), "dark scheme emulated");
  const dark = await evaluate(page, "getComputedStyle(document.querySelector('.m1c-panel')).backgroundColor");
  check(light !== dark, "panel background follows the colour scheme (" + light + " vs " + dark + ")");
  await shot(page, "11-deferred-desktop-dark");
  await assertNoOverflow(page, "1366x768 dark deferred");
  for (const scheme of ["light", "dark"]) {
    await emulate(page, {width: 390, height: 844, mobile: true, scheme, motion: "no-preference"});
    await sleep(250);
    const layout = await evaluate(page, `(() => {
      const panel = document.querySelector('.m1c-panel');
      const small = [...panel.querySelectorAll('label.m1c-choice, button.m1c-button, textarea')]
        .filter(e => !e.hidden && e.offsetParent !== null)
        .map(e => [e.tagName + ':' + e.textContent.trim(), e.getBoundingClientRect()])
        .filter(([, r]) => r.width < 44 || r.height < 44).map(([n, r]) => n + ' ' + r.width + 'x' + r.height);
      return {small, doc: document.documentElement.scrollWidth - document.documentElement.clientWidth,
              panel: panel.scrollWidth - panel.clientWidth}; })()`);
    check(layout.small.length === 0, "390x844 " + scheme + ": every panel target >= 44x44 " + JSON.stringify(layout.small));
    check(layout.doc <= 0 && layout.panel <= 0, "390x844 " + scheme + ": no horizontal overflow " + JSON.stringify(layout));
    await shot(page, "12-deferred-narrow-" + scheme);
  }
  await emulate(page, {width: 1366, height: 768, mobile: false, scheme: "light", motion: "reduce"});
  await sleep(200);
  const motion = await evaluate(page, `({m: matchMedia('(prefers-reduced-motion: reduce)').matches,
    t: getComputedStyle(document.querySelector('.m1c-button')).transitionDuration,
    a: getComputedStyle(document.querySelector('.m1c-panel')).animationName})`);
  check(motion.m && motion.t.split(",").every(v => parseFloat(v) === 0) && motion.a === "none", "reduced motion: no transitions or animations " + JSON.stringify(motion));
  await shot(page, "13-deferred-desktop-reduced-motion");
  await assertNoOverflow(page, "1366x768 light deferred");
}

const fulfillJson = (page, requestId, code, value) => page.send("Fetch.fulfillRequest", {requestId, responseCode: code,
  responseHeaders: [{name: "Content-Type", value: "application/json"}],
  body: Buffer.from(JSON.stringify(value)).toString("base64")});
const fetchJson = (page, url) => evaluate(page, "fetch(" + JSON.stringify(url) + ", {cache: 'no-store'}).then(r => r.json())");
async function bootOnly(page, harness) {
  await page.send("Page.navigate", {url: harness.url + "/"});
  await waitFor(page, "document.readyState === 'complete' && typeof openTask === 'function'", "workbench boot");
}
async function replaceReason(page, text) {
  await focus(page, SEL.reason);
  await evaluate(page, "document.querySelector(" + JSON.stringify(SEL.reason) + ").select(), true");
  await typeText(page, text);
}
async function browserSave(page, {after} = {}) {
  const post = hold(page, isDecision("POST"));
  await focus(page, SEL.save);
  await key(page, "Enter");
  const p = await post;
  const body = capture(p.request);
  const readback = after ? hold(page, isDecision("GET")) : null;
  await page.send("Fetch.continueRequest", {requestId: p.requestId});
  if (readback) await after(await readback);
  return body;
}

// Item 3: object-shaped dimensions, counterevidence and gates (browser-fulfilled view on top of the real one).
async function walkShapes(harness) {
  const page = await openPage(harness.url);
  await emulate(page, {width: 1366, height: 768, mobile: false, scheme: "light", motion: "no-preference"});
  await bootOnly(page, harness);
  const real = await fetchJson(page, "/api/m1/decision?screening=" + encodeURIComponent(harness.screening));
  check(real && real.loop_product_id, "shapes: real decision view read");
  const reason = {...(real.screening_reason || {})};
  reason.missing_dimensions = {qa_object_dim: {label: {zh: "QA维度"}, review_state: "pending", rating: {score: 2}, reason: "QA dim reason"},
    qa_raw_dim: {nested: {deep: 1}}};
  reason.counterevidence = [{against: "QA claim", state: "open", reason: "QA counter reason", resolution: null}, {odd: {shape: true}}];
  reason.pending_gates = [{gate: "QA pending gate"}, "QA string gate"];
  const shaped = {...real, screening_reason: reason, hit_gates: [{gate: "QA hit gate", level: {sev: "high"}}]};
  const get = hold(page, isDecision("GET"));
  await evaluate(page, "openTask(" + JSON.stringify(harness.screening) + ", true), true");
  const g = await get;
  await fulfillJson(page, g.requestId, 200, shaped);
  labels.push("shapes: FULFILLED 200 view = real view + object-shaped missing_dimensions/counterevidence/pending_gates/hit_gates");
  await waitFor(page, STATE + " && " + STATE + " !== 'loading'", "shapes view rendered");
  const f = await form(page);
  check(!f.evidence.includes("[object Object]"), "shapes: no [object Object] " + JSON.stringify(f.evidence.slice(0, 400)));
  for (const text of ["缺口：", "QA dim reason", "反证：QA claim", "QA counter reason", "处理：unknown", "待核门槛", "QA pending gate",
    "QA string gate", "命中门槛", "QA hit gate", "退货与售后"]) check(f.evidence.includes(text), "shapes: renders " + text);
  check(f.returnsRow, "shapes: unknown returns row present");
  await shot(page, "15-object-shapes-desktop-light");
}

async function walkPair(harness) {
  const page = await openPage(harness.url);
  await emulate(page, {width: 1366, height: 768, mobile: false, scheme: "light", motion: "no-preference"});
  await bootOnly(page, harness);

  // (a) foreign probe from a policy-free about:blank page (the workbench CSP would refuse it before interception):
  // the request reaches Fetch, is failed with BlockedByClient, and the browser sees the refusal.
  const cspProbe = await evaluate(page, "fetch(" + JSON.stringify(PROBE + "-csp") + ", {mode: 'no-cors'}).then(() => 'loaded', e => 'rejected:' + e.name)");
  check(cspProbe.startsWith("rejected"), "workbench page also refuses a foreign fetch: " + cspProbe);
  const blank = await openPage(harness.url);
  const probe = await evaluate(blank,"fetch(" + JSON.stringify(PROBE) + ", {cache: 'no-store', mode: 'no-cors'}).then(() => 'loaded', e => 'rejected:' + e.name)");
  check(probe.startsWith("rejected"), "foreign probe refused in the browser: " + probe);
  await sleep(300);
  await browser.devtools.send("Target.closeTarget", {targetId: blank.targetId}).catch(() => {});
  await page.send("Page.bringToFront");
  check(blocked.includes(PROBE), "foreign probe failed with BlockedByClient " + JSON.stringify({foreign, blocked}));

  // Item 1: a CN screening shows no panel and makes no /api/m1/decision call.
  const taskBody = await fetchJson(page, "/api/tasks/" + encodeURIComponent(harness.screening));
  check(taskBody.task?.site === "PH" && taskBody.task?.source?.tool_id === "selection-offline-screen" && taskBody.task?.status === "ready",
    "CN: real screening task is a ready PH selection-offline-screen (control)");
  const before = page.decisionCalls.length;
  const taskGet = hold(page, request => request.method === "GET"
    && new URL(request.url).pathname === "/api/tasks/" + encodeURIComponent(harness.screening));
  await evaluate(page, "openTask(" + JSON.stringify(harness.screening) + ", true), true");
  const tg = await taskGet;
  await fulfillJson(page, tg.requestId, 200, {...taskBody, task: {...taskBody.task, site: "CN"}});
  labels.push("CN: FULFILLED 200 task = real ready screening with site CN");
  await sleep(1500);
  check((await evaluate(page, "document.querySelectorAll('.m1c-panel').length")) === 0, "CN: 0 decision panels");
  check(page.decisionCalls.length === before, "CN: 0 /api/m1/decision calls " + JSON.stringify(page.decisionCalls.slice(before)));
  await shot(page, "16-cn-no-panel-desktop-light");

  // (c) real browser saves: r1 prepare, then r2 defer.
  await bootOnly(page, harness);
  await evaluate(page, "openTask(" + JSON.stringify(harness.screening) + ", true), true");
  await expectState(page, "no-decision");
  await focus(page, SEL.prepare);
  await key(page, "Space");
  await replaceReason(page, "QA r1 prepare");
  const b1 = await browserSave(page);
  await expectState(page, "saved");
  let f = await form(page);
  check(b1.actor_choice === "prepare" && b1.parent_decision_id === null, "r1: browser POST prepare with no parent");
  check(f.status === "已保存第 1 版。" && f.history.join() === "1" && f.current.includes("准备") && f.focused === "1",
    "r1: saved revision 1 prepare, focus on revision 1");
  await focus(page, SEL.defer);
  await key(page, "Space");
  await replaceReason(page, "QA r2 defer");
  const b2 = await browserSave(page);
  await expectState(page, "saved");
  f = await form(page);
  check(b2.actor_choice === "defer" && typeof b2.parent_decision_id === "string" && b2.parent_decision_id, "r2: browser POST defer names r1 as parent");
  check(f.status === "已保存第 2 版。" && f.history.join() === "1,2" && f.current.includes("暂缓") && f.current.includes("第 2 版"),
    "r2: saved revision 2 defer");
  labels.push("pair: REAL browser saves r1 prepare -> r2 defer -> r3 prepare (r3 readback FULFILLED 500)");
  await shot(page, "17-pair-r2-saved-desktop-light");

  // Item 2: r3 saves, but a 500 on the post-save GET must not read as saved; 重新读取 recovers (item 6 focus).
  await focus(page, SEL.prepare);
  await key(page, "Space");
  await replaceReason(page, "QA r3 prepare");
  await browserSave(page, {after: g => fulfillJson(page, g.requestId, 500, {error: {code: "QA_FULFILLED_500", message: "QA readback 500"}})});
  await expectState(page, "load-failed");
  await sleep(500);
  f = await form(page);
  check((await evaluate(page, STATE)) === "load-failed" && f.status !== "已保存第 3 版。", "readback 500: state stays load-failed, never saved");
  check(f.alert.includes("第 3 版已保存") && f.alert.includes("重新读取") && !f.retryHidden && !f.retryDisabled, "readback 500: alert names r3 and offers 重新读取");
  check(f.prepareDisabled && f.deferDisabled && f.reasonDisabled && f.saveDisabled, "readback 500: edits locked on the stale view");
  check(f.undoHidden && f.undoDisabled, "readback 500: committed revision is not locally undoable (undo hidden + disabled)");
  await shot(page, "18-readback-500-desktop-light");
  await focus(page, SEL.retry);
  await key(page, "Enter");
  await expectState(page, "review");
  f = await form(page);
  check(f.history.join() === "1,2,3" && f.current.includes("准备") && f.current.includes("第 3 版"), "retry: revision 3 prepare read back");
  check(f.inPanel && f.active === "prepare", "retry: final focus inside .m1c-panel on the checked choice (" + f.active + ")");

  // (d) dirty sessionStorage draft survives a full Page.reload.
  await focus(page, SEL.defer);
  await key(page, "Space");
  await replaceReason(page, "QA dirty reload");
  f = await form(page);
  check(f.draft && f.draft.choice === "defer" && f.draft.reason === "QA dirty reload", "dirty draft stored before reload");
  await page.send("Page.reload", {ignoreCache: true});
  await waitFor(page, "document.readyState === 'complete' && typeof openTask === 'function'", "dirty reload boot");
  await evaluate(page, "openTask(" + JSON.stringify(harness.screening) + ", true), true");
  await expectState(page, "review");
  f = await form(page);
  check(f.defer && f.reason === "QA dirty reload" && !f.undoHidden && !f.saveDisabled && f.current.includes("第 3 版"),
    "dirty reload: draft restored over committed revision 3");
  reached.add("dirty-reload");
  await shot(page, "19-dirty-reload-desktop-light");
}

// R3 P2 item 1: an explicit reopen re-reads D2 every time (A -> B -> external revision of A -> reopen A without a
// browser reload, then same-task reopen), keeps local edits and an in-flight save, ignores a late response and locks a
// stale view as unverified when the re-read is rejected.
async function walkReopen(harness) {
  const page = await openPage(harness.url);
  await emulate(page, {width: 1366, height: 768, mobile: false, scheme: "light", motion: "no-preference"});
  await bootOnly(page, harness);
  const A = harness.screening;
  const gets = () => page.decisionCalls.filter(call => call.startsWith("GET ")).length;
  const open = id => evaluate(page, "openTask(" + JSON.stringify(id) + ", true), true");
  const verifiedAttr = () => evaluate(page, "document.querySelector('.m1c-panel')?.dataset.m1cVerified ?? null");
  const taskBody = await fetchJson(page, "/api/tasks/" + encodeURIComponent(A));
  let g = gets();
  await open(A);
  await expectState(page, "no-decision");
  check(gets() === g + 1, "reopen: first open of A issues exactly one D2 GET (" + (gets() - g) + ")");
  await focus(page, SEL.prepare);
  await key(page, "Space");
  await replaceReason(page, "QA reopen draft");
  let f = await form(page);
  check(f.prepare && f.reason === "QA reopen draft" && !f.saveDisabled, "reopen: unsaved local edit on A");

  // B: another role result. FULFILLED task = the real screening task with another id and site CN, so it has no panel.
  const B = "qa-reopen-b-" + runTag;
  const bGet = hold(page, request => request.method === "GET" && new URL(request.url).pathname === "/api/tasks/" + encodeURIComponent(B));
  g = gets();
  await open(B);
  const bg = await bGet;
  await fulfillJson(page, bg.requestId, 200, {...taskBody, task: {...taskBody.task, id: B, site: "CN"}});
  labels.push("reopen: FULFILLED 200 task B = real screening task with another id and site CN");
  await waitFor(page, "document.querySelectorAll('.m1c-panel').length === 0", "task B shown without the A panel");
  check(gets() === g, "reopen: opening B makes no D2 call");

  // External revision of A, written server-side while B is shown; no browser reload follows.
  const ext1 = await harness.send({cmd: "save", payload: {screening: A, parent_decision_id: null,
    idempotency_key: "qa-reopen-ext1-" + runTag, actor_choice: "defer", reason: "QA external revision 1"}});
  check(ext1.result.created === true, "reopen: external revision 1 (defer) written server-side");
  const viewR1 = await fetchJson(page, "/api/m1/decision?screening=" + encodeURIComponent(A));
  g = gets();
  await open(A);
  await expectState(page, "deferred");
  f = await form(page);
  check(gets() === g + 1, "reopen A after B: exactly one fresh D2 GET (" + (gets() - g) + ")");
  check(f.current.includes("暂缓") && f.current.includes("第 1 版") && f.history.join() === "1",
    "reopen A after B: latest current decision (revision 1 defer) and history " + JSON.stringify(f.history));
  check(f.prepare && f.reason === "QA reopen draft" && !f.undoHidden && !f.saveDisabled, "reopen A after B: unsaved edit preserved and actionable");
  check(f.draft && f.draft.parent === ext1.result.decision.decision_id, "reopen A after B: draft rebased on the latest parent");
  check(await verifiedAttr() === "true", "reopen A after B: view marked verified");
  await shot(page, "20-reopen-after-external-desktop-light");

  // Same-task reopen: task JSON unchanged, external revision 2 exists.
  const ext2 = await harness.send({cmd: "save", payload: {screening: A, parent_decision_id: ext1.result.decision.decision_id,
    idempotency_key: "qa-reopen-ext2-" + runTag, actor_choice: "prepare", reason: "QA external revision 2"}});
  check(ext2.result.created === true, "reopen: external revision 2 (prepare) written server-side");
  g = gets();
  await open(A);
  await expectState(page, "review");
  f = await form(page);
  check(gets() === g + 1, "same-task reopen: exactly one fresh D2 GET with unchanged task JSON (" + (gets() - g) + ")");
  check(f.current.includes("准备") && f.current.includes("第 2 版") && f.history.join() === "1,2", "same-task reopen: revision 2 and history 1,2");
  check(f.prepare && f.reason === "QA reopen draft" && f.draft?.parent === ext2.result.decision.decision_id,
    "same-task reopen: edit preserved, draft on the latest parent");

  // Late, out-of-order response: the older GET answers after the newer one and is ignored.
  const h1 = hold(page, isDecision("GET"));
  g = gets();
  await open(A);
  const r1 = await h1;
  f = await form(page);
  check((await evaluate(page, STATE)) === "loading" && f.prepareDisabled && f.deferDisabled && f.reasonDisabled && f.saveDisabled
    && f.prepare && f.reason === "QA reopen draft", "re-read in flight: stale view locked, edits kept");
  check(await verifiedAttr() === "pending", "re-read in flight: view marked pending");
  const h2 = hold(page, isDecision("GET"));
  await open(A);
  const r2 = await h2;
  check(gets() === g + 2, "two reopens issue two D2 GETs (" + (gets() - g) + ")");
  await page.send("Fetch.continueRequest", {requestId: r2.requestId});
  await expectState(page, "review");
  await fulfillJson(page, r1.requestId, 200, viewR1);
  labels.push("reopen: FULFILLED 200 late GET = earlier real view (revision 1), delivered after the newer read");
  await sleep(800);
  f = await form(page);
  check((await evaluate(page, STATE)) === "review" && f.history.join() === "1,2" && f.current.includes("第 2 版")
    && f.prepare && f.reason === "QA reopen draft" && !f.saveDisabled, "late out-of-order response is ignored");

  // In-flight save: a reopen during the POST neither clobbers the save nor starts a competing read.
  const post = hold(page, isDecision("POST"));
  await focus(page, SEL.save);
  await key(page, "Enter");
  const p = await post;
  const body = capture(p.request);
  check(body.parent_decision_id === ext2.result.decision.decision_id && body.actor_choice === "prepare",
    "in-flight save POST names the latest parent");
  g = gets();
  await open(A);
  await sleep(800);
  f = await form(page);
  check(gets() === g && (await evaluate(page, STATE)) === "saving" && f.busy === "true" && f.prepare && f.reason === "QA reopen draft",
    "reopen during the POST: save not clobbered, no competing read");
  await page.send("Fetch.continueRequest", {requestId: p.requestId});
  await expectState(page, "saved");
  f = await form(page);
  check(gets() === g + 1 && f.history.join() === "1,2,3" && f.status === "已保存第 3 版。",
    "in-flight save completes; its post-save GET is the reopen's fresh read");

  // Rejected re-read on reopen: stale decision stays visible only as unverified and locked; edits are preserved.
  await focus(page, SEL.defer);
  await key(page, "Space");
  await replaceReason(page, "QA locked edit");
  const hf = hold(page, isDecision("GET"));
  g = gets();
  await open(A);
  const rf = await hf;
  await fulfillJson(page, rf.requestId, 500, {error: {code: "QA_FULFILLED_500", message: "QA reopen read 500"}});
  labels.push("reopen: FULFILLED 500 on the reopen GET");
  await expectState(page, "load-failed");
  f = await form(page);
  check(gets() === g + 1, "rejected reopen read: one D2 GET");
  check(f.prepareDisabled && f.deferDisabled && f.reasonDisabled && f.saveDisabled && f.undoHidden, "rejected reopen read: controls locked");
  check(await verifiedAttr() === "false" && f.current.startsWith("未核实") && f.label.startsWith("未核实：")
    && !f.retryHidden && f.alert.includes("500"), "rejected reopen read: stale decision shown as unverified");
  check(f.defer && f.reason === "QA locked edit" && f.draft?.choice === "defer" && f.draft?.reason === "QA locked edit",
    "rejected reopen read: edits preserved");
  check(await evaluate(page, "(() => { const r = document.querySelector('.m1c-panel input[value=prepare]'); r.click(); return !r.checked; })()"),
    "rejected reopen read: a click cannot change the choice");
  await shot(page, "21-reopen-read-rejected-desktop-light");
  await focus(page, SEL.retry);
  await key(page, "Enter");
  await expectState(page, "review");
  f = await form(page);
  check(!f.deferDisabled && !f.reasonDisabled && !f.saveDisabled && f.defer && f.reason === "QA locked edit"
    && f.current.startsWith("当前决定") && f.history.join() === "1,2,3" && await verifiedAttr() === "true",
    "retry after rejected read: verified, unlocked, edits kept");

  // R4 P2 item 2a: held POST + external write + same-task reopen, then release to a real stale-parent 409.
  const rev3 = (await fetchJson(page, "/api/m1/decision?screening=" + encodeURIComponent(A))).parent_decision_id;
  const post409 = hold(page, isDecision("POST"));
  await focus(page, SEL.save);
  await key(page, "Enter");
  const p409 = await post409;
  const body409 = capture(p409.request);
  check(body409.parent_decision_id === rev3 && body409.actor_choice === "defer", "combined 409: held POST names revision 3 as parent");
  const ext4 = await harness.send({cmd: "save", payload: {screening: A, parent_decision_id: rev3,
    idempotency_key: "qa-reopen-ext4-" + runTag, actor_choice: "prepare", reason: "QA external revision 4"}});
  check(ext4.result.created === true, "combined 409: external revision 4 written while the POST is held");
  g = gets();
  await open(A);
  await sleep(800);
  f = await form(page);
  check(gets() === g && (await evaluate(page, STATE)) === "saving" && f.busy === "true",
    "combined 409: reopen during the held POST starts no competing GET");
  await page.send("Fetch.continueRequest", {requestId: p409.requestId});
  await expectState(page, "review");
  f = await form(page);
  check(gets() === g + 1, "combined 409: exactly one D2 GET after the POST settled (" + (gets() - g) + ")");
  // Verifier-side readback (counted as a page GET, so taken only after the panel's count is asserted).
  const view4 = await fetchJson(page, "/api/m1/decision?screening=" + encodeURIComponent(A));
  check(view4.parent_decision_id === ext4.result.decision.decision_id && f.history.join() === "1,2,3,4"
    && f.current.includes("准备") && f.current.includes("第 4 版"), "combined 409: latest history 1-4 and current revision 4 " + JSON.stringify(f.history));
  check(f.draft?.parent === ext4.result.decision.decision_id, "combined 409: draft rebased on the latest parent (revision 4)");
  check(f.defer && f.reason === "QA locked edit" && f.draft?.choice === "defer" && f.draft?.reason === "QA locked edit"
    && !f.saveDisabled, "combined 409: edits retained and actionable on the new parent");
  check(!f.alertHidden && f.alert.includes("409") && !f.status.includes("已保存") && await verifiedAttr() === "true",
    "combined 409: failure feedback kept, no false success, view verified");
  await shot(page, "24-reopen-during-post-409-desktop-light");

  // R4 P2 item 2b: network-lost POST + external write + reopen -> rejected refresh -> successful retry.
  const postNet = hold(page, isDecision("POST"));
  await focus(page, SEL.save);
  await key(page, "Enter");
  const pNet = await postNet;
  const bodyNet = capture(pNet.request);
  check(bodyNet.parent_decision_id === ext4.result.decision.decision_id, "network case: held POST names revision 4 as parent");
  const ext5 = await harness.send({cmd: "save", payload: {screening: A, parent_decision_id: ext4.result.decision.decision_id,
    idempotency_key: "qa-reopen-ext5-" + runTag, actor_choice: "defer", reason: "QA external revision 5"}});
  check(ext5.result.created === true, "network case: external revision 5 written while the POST is held");
  g = gets();
  await open(A);
  await sleep(800);
  check(gets() === g && (await evaluate(page, STATE)) === "saving", "network case: reopen during the held POST starts no competing GET");
  const refresh = hold(page, isDecision("GET"));
  await page.send("Fetch.failRequest", {requestId: pNet.requestId, errorReason: "InternetDisconnected"});
  const rr = await refresh;
  await fulfillJson(page, rr.requestId, 500, {error: {code: "QA_FULFILLED_500", message: "QA refresh after lost POST 500"}});
  labels.push("reopen: FULFILLED 500 on the refresh GET after a network-lost POST");
  await expectState(page, "load-failed");
  f = await form(page);
  check(gets() === g + 1, "network case: exactly one D2 GET after the POST settled (" + (gets() - g) + ")");
  check(f.prepareDisabled && f.deferDisabled && f.reasonDisabled && f.saveDisabled && f.undoHidden,
    "network case: rejected refresh locks stale controls");
  check(await verifiedAttr() === "false" && f.current.startsWith("未核实") && !f.retryHidden
    && f.alert.includes("保存未完成") && f.alert.includes("500") && !f.status.includes("已保存"),
    "network case: visibly unverified, save failure and read failure shown, retry offered, no false success");
  check(f.defer && f.reason === "QA locked edit" && f.draft?.reason === "QA locked edit", "network case: edits retained");
  await shot(page, "25-reopen-during-lost-post-refresh-rejected-desktop-light");
  g = gets();
  await focus(page, SEL.retry);
  await key(page, "Enter");
  await expectState(page, "deferred");
  f = await form(page);
  check(gets() === g + 1 && f.history.join() === "1,2,3,4,5" && f.current.includes("第 5 版") && await verifiedAttr() === "true",
    "network case retry: one GET, latest history 1-5, verified");
  check(f.draft?.parent === ext5.result.decision.decision_id && f.reason === "QA locked edit" && !f.reasonDisabled,
    "network case retry: edits kept on the latest parent and unlocked");
}

// R3 P2 item 3: page and panel horizontal overflow, shared by the 390x844 touch walk and the 1366x768 checks.
const OVERFLOW = `(() => { const panel = document.querySelector('.m1c-panel');
  return {doc: document.documentElement.scrollWidth - document.documentElement.clientWidth,
          panel: panel.scrollWidth - panel.clientWidth, width: innerWidth, height: innerHeight}; })()`;
const overflowChecks = [];
async function assertNoOverflow(page, what) {
  const o = await evaluate(page, OVERFLOW);
  overflowChecks.push({what, ...o});
  check(o.doc <= 0 && o.panel <= 0, what + ": page and panel horizontal overflow = 0 " + JSON.stringify(o));
}

// Real emulated touch: hit-test the element centre, then Input.dispatchTouchEvent touchStart/touchEnd there.
const touchTrail = [];
const touchPosts = [];
async function tap(page, selector, what) {
  const hit = await evaluate(page, `(() => { const e = document.querySelector(${JSON.stringify(selector)});
    if (!e) return null; e.scrollIntoView({block: 'center'}); const r = e.getBoundingClientRect();
    const x = r.left + r.width / 2, y = r.top + r.height / 2, top = document.elementFromPoint(x, y);
    return {x, y, w: r.width, h: r.height, inView: x >= 0 && y >= 0 && x <= innerWidth && y <= innerHeight,
            reachable: !!top && (top === e || e.contains(top)), top: top ? top.tagName.toLowerCase() + '.' + top.className : null}; })()`);
  check(hit && hit.inView && hit.reachable && hit.w >= 44 && hit.h >= 44,
    what + ": touch target in view, >= 44x44 and hit-tested as reachable " + JSON.stringify(hit));
  const point = [{x: hit.x, y: hit.y, radiusX: 4, radiusY: 4, force: 1, id: 1}];
  await page.send("Input.dispatchTouchEvent", {type: "touchStart", touchPoints: point});
  await sleep(40);
  await page.send("Input.dispatchTouchEvent", {type: "touchEnd", touchPoints: []});
  await sleep(150);
  touchTrail.push(what + " @" + Math.round(hit.x) + "," + Math.round(hit.y) + " -> " + hit.top);
}
async function touchSave(page, what) {
  const post = hold(page, isDecision("POST"));
  await tap(page, SEL.save, what);
  const p = await post;
  const body = JSON.parse(p.request.postData);
  touchPosts.push({what, keys: Object.keys(body).sort(), query: new URL(p.request.url).search, body});
  await page.send("Fetch.continueRequest", {requestId: p.requestId});
  return body;
}
async function touchReason(page, text, what) {
  await tap(page, SEL.reason, what);
  await evaluate(page, "document.querySelector(" + JSON.stringify(SEL.reason) + ").select(), true");
  await typeText(page, text);
}
const choiceLabel = value => ".m1c-panel label.m1c-choice:has(input[value=" + value + "])";

async function walkTouch(harness, scheme) {
  const page = await openPage(harness.url);
  await emulate(page, {width: 390, height: 844, mobile: true, scheme, motion: "no-preference"});
  await bootOnly(page, harness);
  check(await evaluate(page, "matchMedia('(pointer: coarse)').matches || navigator.maxTouchPoints > 0"), "touch " + scheme + ": touch emulated");
  await evaluate(page, "openTask(" + JSON.stringify(harness.screening) + ", true), true");
  await expectState(page, "no-decision");
  await assertNoOverflow(page, "390x844 " + scheme + " touch no-decision");
  await tap(page, choiceLabel("prepare"), scheme + " tap prepare");
  let f = await form(page);
  check(f.prepare && !f.defer, "touch " + scheme + ": tap selects prepare");
  await touchReason(page, "QA touch r1 prepare " + scheme, scheme + " tap reason r1");
  const b1 = await touchSave(page, scheme + " tap save r1");
  await expectState(page, "saved");
  f = await form(page);
  check(b1.actor_choice === "prepare" && b1.parent_decision_id === null, "touch " + scheme + ": r1 POST prepare, no parent");
  check(f.status === "已保存第 1 版。" && f.history.join() === "1" && f.current.includes("准备"), "touch " + scheme + ": saved revision 1 prepare");
  await assertNoOverflow(page, "390x844 " + scheme + " touch r1 saved");
  await tap(page, choiceLabel("defer"), scheme + " tap defer");
  f = await form(page);
  check(f.defer && !f.prepare, "touch " + scheme + ": tap switches to defer");
  await touchReason(page, "QA touch r2 defer " + scheme, scheme + " tap reason r2");
  const b2 = await touchSave(page, scheme + " tap save r2");
  await expectState(page, "saved");
  f = await form(page);
  check(b2.actor_choice === "defer" && typeof b2.parent_decision_id === "string" && b2.parent_decision_id, "touch " + scheme + ": r2 POST defer names r1");
  check(f.status === "已保存第 2 版。" && f.history.join() === "1,2" && f.current.includes("暂缓") && f.current.includes("第 2 版"),
    "touch " + scheme + ": saved revision 2 defer");
  await assertNoOverflow(page, "390x844 " + scheme + " touch r2 saved");
  await shot(page, "22-touch-r2-saved-390-" + scheme);
  await page.send("Page.reload", {ignoreCache: true});
  await waitFor(page, "document.readyState === 'complete' && typeof openTask === 'function'", "touch reload boot");
  await evaluate(page, "openTask(" + JSON.stringify(harness.screening) + ", true), true");
  await expectState(page, "deferred");
  f = await form(page);
  check(f.current.includes("暂缓") && f.current.includes("第 2 版") && f.history.join() === "1,2" && f.defer,
    "touch " + scheme + ": reload shows deferred revision 2 from the server");
  await assertNoOverflow(page, "390x844 " + scheme + " touch reload");
  await shot(page, "23-touch-reload-390-" + scheme);
  await emulate(page, {width: 1366, height: 768, mobile: false, scheme, motion: "no-preference"});
  await sleep(250);
  await assertNoOverflow(page, "1366x768 " + scheme + " after touch reload");
}

async function walkStop(harness) {
  const page = await openPage(harness.url);
  await emulate(page, {width: 1366, height: 768, mobile: false, scheme: "light", motion: "no-preference"});
  await openScreening(page, harness);
  await expectState(page, "blocked");
  const f = await form(page);
  check(f.prepareDisabled && f.deferDisabled && f.reasonDisabled && f.saveDisabled && f.undoHidden,
    "blocked: choices, reason and save disabled (effective :disabled, fieldset-inherited)");
  check(await evaluate(page, "(() => { const r = document.querySelector('.m1c-panel input[value=prepare]'); r.click(); return !r.checked; })()"),
    "blocked: a click cannot select a choice");
  check(f.current.startsWith("系统停止（不是客户拒绝）") && f.history.join() === "1", "blocked: system stop wording and history kept");
  labels.push("blocked: REAL server can_save=false (pass-two STOP)");
  await shot(page, "14-blocked-desktop-light");
}

async function main() {
  const startedClosed = await port8788Closed();
  check(startedClosed, "port 8788 is not bound at start");
  const browserName = await launchBrowser();
  await walkEgressNegative();
  const main = await startHarness("main");
  await walkMain(main);
  await walkShapes(main);
  const pair = await startHarness("main", "pair");
  await walkPair(pair);
  const reopen = await startHarness("main", "reopen");
  await walkReopen(reopen);
  const stop = await startHarness("stop");
  await walkStop(stop);
  for (const scheme of ["light", "dark"]) await walkTouch(await startHarness("main", "touch-" + scheme), scheme);

  check(touchPosts.length === 4, "four touch POSTs (r1 prepare + r2 defer, light and dark), got " + touchPosts.length);
  for (const post of touchPosts) {
    check(JSON.stringify(post.keys) === JSON.stringify(POST_KEYS) && !("now" in post.body) && !/now/i.test(post.query),
      post.what + ": keys exactly " + POST_KEYS.join(",") + ", no clock");
  }
  // Item 2: every normal harness (main/pair/reopen/stop/touch) stops cleanly with 0 egress attempts, before PASS.
  for (const harness of harnesses) {
    if (harness.tag === "egress-neg") continue;
    const final = await stopHarness(harness);
    egressReport.push({tag: harness.tag, mode: harness.mode, attempts: final?.attempts ?? null, clean: final?.clean ?? null});
    const verdict = egressGate(final);
    check(verdict === null, harness.tag + ": egress gate " + (verdict || "attempts=0, clean shutdown"));
  }
  check(egressReport.length === 6 && egressNegative && egressNegative.final.attempts === 1,
    "egress: six normal harnesses gated, isolated negative test ran " + JSON.stringify(egressReport));

  for (const state of STATES) check(reached.has(state), "state reached and asserted: " + state);
  check(reached.has("reload") && reached.has("dirty-reload"), "reload persistence and dirty-draft reload asserted");
  const names = Object.keys(NAME_PREFIX).map(state => ariaByState[state]);
  check(names.every(Boolean) && new Set(names).size === names.length, "distinct accessible names per state " + JSON.stringify(ariaByState));
  check(posts.length === 10, "ten browser POSTs captured (network, 409, 422, saved, r1, r2, r3, reopen in-flight, reopen 409, reopen lost), got " + posts.length);
  check(blocked.includes(PROBE), "foreign requests are failed with BlockedByClient (probe)");
  const leaked = foreign.filter(url => url !== PROBE);
  for (const [i, post] of posts.entries()) {
    check(JSON.stringify(post.keys) === JSON.stringify(POST_KEYS), "POST " + (i + 1) + " keys exactly " + POST_KEYS.join(","));
    check(!("now" in post.body) && !/now/i.test(post.query), "POST " + (i + 1) + " has no clock");
  }
  check(leaked.length === 0, "no browser request outside the QA origin besides the probe: " + JSON.stringify(leaked));
  check(await port8788Closed(), "port 8788 is not bound at end");
  return {browserName};
}

async function cleanup() {
  for (const harness of harnesses) await stopHarness(harness);
  await closeBrowser();
  const left = [];
  for (const profile of profiles) if (!isolation.removeProfile(profile)) left.push(profile.dir);
  return left;
}

main().then(async ({browserName}) => {
  const left = await cleanup();
  check(left.length === 0, "no QA profile left behind " + JSON.stringify(left));
  check(await port8788Closed(), "port 8788 is not bound after cleanup");
  const summary = {result: "PASS", checks, browser: browserName, states: [...reached], posts: posts.map(p => p.keys),
    labels, accessible_names: ariaByState, foreign_blocked: blocked, focus_trail: focusTrail, egress: egressReport, egress_negative: egressNegative,
    touch_trail: touchTrail, touch_posts: touchPosts.map(p => ({what: p.what, keys: p.keys, actor_choice: p.body.actor_choice})),
    overflow: overflowChecks, evidence_dir: evidenceDir, artifacts, profiles_left: left, port_8788_bound: false};
  fs.mkdirSync(evidenceDir, {recursive: true});
  fs.writeFileSync(path.join(evidenceDir, "verifier-summary.json"), JSON.stringify(summary, null, 2) + "\n");
  console.log(JSON.stringify(summary, null, 2));
  console.log("PASS checks=" + checks + " states=" + reached.size + " posts=" + posts.length + " profiles_left=0");
}, async error => {
  const left = await cleanup().catch(() => ["cleanup failed"]);
  console.error("FAIL after " + checks + " checks: " + (error.stack || error));
  console.error("states reached: " + [...reached].join(", ") + "; profiles left: " + JSON.stringify(left));
  for (const harness of harnesses) if (harness.stderr) console.error("[" + harness.mode + " stderr tail]\n" + harness.stderr.slice(-2000));
  process.exit(1);
});
