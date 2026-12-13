"use strict";

// M1-Q real M1-P preview & seller-evidence capturer.
// Runs the merged M1-P workbench UI in headless Chrome/Edge over loopback on a disposable QA profile
// and free port (!= 8788), backed by the exact merged M1-L2/M1-P DraftRouteTest.provision() server harness.
// Captures intact Pass-1 active preview, Pass-2 ELIMINATE_RED_LINE pre-stop preview, Pass-2 post-stop
// superseded preview, server /api/m1/draft responses, registered seller source evidence, and Pass-1
// persisted draft file SHA-256 digests (to prove pass1_bytes_preserved).
// Node built-ins, project Python, and an installed browser only. Zero new dependencies.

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
const BROWSERS = [
  process.env.DT_QA_BROWSER,
  "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
  "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
  path.join(process.env.LOCALAPPDATA || "", "Google", "Chrome", "Application", "chrome.exe"),
  "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
  "C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe",
  "/usr/bin/google-chrome",
  "/usr/bin/chromium",
];

let outPath = null;
let plan;
let browserPath;
try {
  const argv = process.argv.slice(2);
  for (let i = 0; i < argv.length; i += 1) {
    if (argv[i] === "--out" && i + 1 < argv.length) {
      outPath = path.resolve(argv[i + 1]);
      i += 1;
    } else {
      throw new isolation.IsolationRefused("usage", "Usage: node capture-m1q-real-previews.cjs [--out <json-path>]");
    }
  }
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

const registry = plan.registry;
const runTag = crypto.randomBytes(5).toString("hex");
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const foreign = [];
const draftPosts = [];
const profiles = [];
const harnesses = [];
let browser = null;

function port8788Closed() {
  return new Promise(resolve => {
    const socket = net.connect({host: "127.0.0.1", port: 8788});
    socket.once("connect", () => { socket.destroy(); resolve(false); });
    socket.once("error", () => resolve(true));
    socket.setTimeout(1500, () => { socket.destroy(); resolve(true); });
  });
}

// Inline Python harness reusing the exact merged M1-P/M1-L2 server provisioning path.
const HARNESS = String.raw`
import hashlib, json, sys, threading
from pathlib import Path
from unittest.mock import patch
from http.server import ThreadingHTTPServer

mode, profile, port = sys.argv[1], Path(sys.argv[2]).resolve(), int(sys.argv[3])
assert port != 8788
import verify_m1_seller_mapping as vm
import verify_m1_draft_route as dr
import workflow_ph_listing_library as listing
from workflow_lead_weekly import encode

sys.addaudithook(vm.guard)

def out(**fields):
    print("M1Q " + json.dumps(fields, ensure_ascii=False), flush=True)

def draft_file_hashes(app, decision_id):
    folder = app.tasks_dir / app.m1_draft.store.draft_task_id(decision_id)
    if not folder.is_dir():
        return None
    hashes = {}
    for key, name in listing.FILES.items():
        fp = folder / name
        if fp.is_file():
            hashes[name] = hashlib.sha256(fp.read_bytes()).hexdigest()
    return {"folder_name": folder.name, "files": hashes}

t = dr.DraftRouteTest()
t.profile, t.now = profile, vm.FIRST
clean = False
try:
    app, screen, crosswalk, source = t.provision()
    with patch("socket.getfqdn", return_value="127.0.0.1"):
        server = ThreadingHTTPServer(("127.0.0.1", port), vm.Handler)
    server.workbench = app
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    out(url=f"http://127.0.0.1:{server.server_port}", screening=screen, attempts=len(vm.EGRESS_ATTEMPTS))
    for line in sys.stdin:
        command = json.loads(line)
        try:
            cmd = command["cmd"]
            if cmd == "evidence":
                sources_out = {}
                for ref in sorted(source.sources):
                    loaded = app.m1_draft.load_seller_source(ref)
                    digest = hashlib.sha256(encode(loaded)).hexdigest() if loaded is not None else None
                    sources_out[ref] = {"record": loaded, "canonical_sha256": digest}
                decision_id = command.get("decision_id")
                file_hashes = draft_file_hashes(app, decision_id) if decision_id else None
                out(ok=True, seller_sources=sources_out, draft_files=file_hashes)
            elif cmd == "redline":
                t.now = vm.LATER
                candidate = vm.evidence.selection_input(2)["candidates"][0]
                assert candidate["boolean_gates"]["unstable_supply"]["hit"] is True
                second = t.screening(app, 2)
                app.intake_m1_seller_mapping(second, crosswalk, previous_screening=screen)
                out(ok=True, screening=second, unstable_supply_hit=True)
            elif cmd == "sysstop":
                stop, created = app.record_m1_system_stop(
                    command["screening"],
                    parent_decision_id=command["parent"],
                    idempotency_key=command["key"],
                    reason="M1-Q real Pass-2 sourced supply hit.",
                )
                out(
                    ok=True,
                    created=created,
                    actor_choice=stop["actor_choice"],
                    decision_id=stop["decision_id"],
                    revision=stop["decision_revision"],
                )
            elif cmd == "stop":
                break
            else:
                out(ok=False, error=f"unknown cmd: {cmd}")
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
  const profile = isolation.createProfile(plan, "m1q-" + runTag + "-" + tag);
  profiles.push(profile);
  const port = await isolation.freePort(registry);
  isolation.checkPort(port, registry);
  assert.ok(port !== 8788, "QA port must never be 8788");
  const env = {
    ...process.env,
    PYTHONDONTWRITEBYTECODE: "1",
    PYTHONPATH: [path.join(ROOT, "tools", "dt-client-poster-mvp"), path.join(ROOT, "tests", "workbench")].join(path.delimiter),
  };
  const child = spawn(plan.python, ["-B", "-X", "utf8", "-c", HARNESS, tag, profile.dir, String(port)], {
    cwd: ROOT,
    env,
    stdio: ["pipe", "pipe", "pipe"],
    windowsHide: true,
  });
  const harness = {tag, child, profile, port, queue: [], waiters: [], stderr: "", final: null};
  harnesses.push(harness);
  child.stderr.on("data", chunk => { harness.stderr += chunk; });
  const lines = readline.createInterface({input: child.stdout});
  harness.drained = new Promise(resolve => lines.once("close", resolve));
  lines.on("line", line => {
    if (!line.startsWith("M1Q ")) return;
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
  assert.equal(ready.url, "http://127.0.0.1:" + port);
  assert.equal(ready.attempts, 0);
  Object.assign(harness, {url: ready.url, screening: ready.screening});
  return harness;
}

async function stopHarness(harness) {
  if (harness.child.exitCode === null) {
    try {
      harness.child.stdin.write(JSON.stringify({cmd: "stop"}) + "\n");
      harness.child.stdin.end();
    } catch {}
    const done = await Promise.race([
      new Promise(resolve => harness.child.once("exit", () => resolve(true))),
      sleep(15000),
    ]);
    if (!done) harness.child.kill();
  }
  await Promise.race([harness.drained, sleep(3000)]);
  return harness.final;
}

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
      } else if (message.method) {
        for (const listener of this.listeners) listener(message);
      }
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
  const dataDir = fs.mkdtempSync(path.join(os.tmpdir(), "dt-m1q-browser-" + runTag + "-"));
  const child = spawn(browserPath, [
    "--headless=new",
    "--remote-debugging-address=127.0.0.1",
    "--remote-debugging-port=" + port,
    "--user-data-dir=" + dataDir,
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-background-networking",
    "--disable-component-update",
    "--disable-sync",
    "--disable-extensions",
    "--disable-default-apps",
    "--no-pings",
    "about:blank",
  ], {stdio: "ignore", windowsHide: true});
  browser = {child, dataDir, devtools: null};
  let version = null;
  for (const started = Date.now(); !version; ) {
    if (child.exitCode !== null) throw new Error("The browser exited before DevTools was ready.");
    if (Date.now() - started > 20000) throw new Error("The browser DevTools endpoint did not answer within 20 s.");
    try { version = await (await fetch("http://127.0.0.1:" + port + "/json/version")).json(); } catch { await sleep(250); }
  }
  assert.equal(new URL(version.webSocketDebuggerUrl).hostname, "127.0.0.1");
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
  await Promise.race([
    new Promise(resolve => browser.child.exitCode !== null ? resolve() : browser.child.once("exit", resolve)),
    sleep(8000),
  ]);
  if (browser.child.exitCode === null) browser.child.kill();
  try { fs.rmSync(browser.dataDir, {recursive: true, force: true, maxRetries: 5, retryDelay: 200}); } catch {}
}

const pathOf = request => new URL(request.url).pathname;

async function openPage(origin) {
  const dt = browser.devtools;
  const {targetId} = await dt.send("Target.createTarget", {url: "about:blank"});
  const {sessionId} = await dt.send("Target.attachToTarget", {targetId, flatten: true});
  const page = {sessionId, targetId, origin};
  page.send = (method, params, timeout) => dt.send(method, params, sessionId, timeout);
  dt.listeners.add(message => {
    if (message.sessionId !== sessionId || message.method !== "Fetch.requestPaused") return;
    const {requestId, request} = message.params;
    if (!request.url.startsWith(origin + "/")) {
      foreign.push(request.url);
      page.send("Fetch.failRequest", {requestId, errorReason: "BlockedByClient"}).catch(() => {});
      return;
    }
    if (request.method === "POST" && pathOf(request) === "/api/m1/draft") {
      draftPosts.push({keys: Object.keys(JSON.parse(request.postData)).sort(), query: new URL(request.url).search});
    }
    page.send("Fetch.continueRequest", {requestId}).catch(() => {});
  });
  await page.send("Page.enable");
  await page.send("Runtime.enable");
  await page.send("Fetch.enable", {patterns: [{urlPattern: "*", requestStage: "Request"}]});
  await page.send("Emulation.setDeviceMetricsOverride", {width: 1366, height: 768, deviceScaleFactor: 1, mobile: false});
  await page.send("Emulation.setEmulatedMedia", {
    features: [
      {name: "prefers-color-scheme", value: "light"},
      {name: "prefers-reduced-motion", value: "no-preference"},
    ],
  });
  return page;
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
    await sleep(80);
  }
}

const fetchJson = (page, url) => evaluate(page, "fetch(" + JSON.stringify(url) + ", {cache: 'no-store'}).then(r => r.json())");

const KEYS = {
  Space: {key: " ", code: "Space", windowsVirtualKeyCode: 32, text: " "},
  Enter: {key: "Enter", code: "Enter", windowsVirtualKeyCode: 13, text: "\r"},
};
async function key(page, name) {
  const spec = KEYS[name];
  await page.send("Input.dispatchKeyEvent", {type: "keyDown", ...spec});
  await page.send("Input.dispatchKeyEvent", {type: "keyUp", key: spec.key, code: spec.code, windowsVirtualKeyCode: spec.windowsVirtualKeyCode});
}
const focus = (page, selector) => evaluate(page, "(e => (e.focus(), document.activeElement === e))(document.querySelector(" + JSON.stringify(selector) + "))");

const M1C_STATE = "document.querySelector('.m1c-panel')?.dataset.m1cState";
const M1P_STATE = "document.querySelector('.m1p-draft')?.dataset.m1pState";
const READY = "document.querySelector('.m1p-draft')?.dataset.m1pVerified === 'true'";

const captureDom = page => evaluate(page, `(() => {
  const s = document.querySelector('.m1p-draft');
  if (!s) return null;
  const isVisible = el => {
    if (!el || el.hidden) return false;
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) <= 0) return false;
    const r = el.getBoundingClientRect();
    return el.getClientRects().length > 0 && r.width > 0 && r.height > 0;
  };
  const visibleText = el => {
    if (!isVisible(el)) return '';
    const rendered = String(el.innerText ?? '').trim();
    if (!rendered) return '';
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    const parts = [];
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      let cur = node.parentElement;
      let shown = Boolean(cur);
      while (cur && cur !== el) {
        if (!isVisible(cur)) { shown = false; break; }
        cur = cur.parentElement;
      }
      if (shown && node.nodeValue) parts.push(node.nodeValue);
    }
    const walked = parts.join('').replace(/\\s+/g, ' ').trim();
    return walked.length <= rendered.length ? walked : rendered;
  };
  const b = s.querySelector('.m1p-prepare');
  return {
    state: s.dataset.m1pState,
    verified: s.dataset.m1pVerified,
    hidden: s.hidden,
    sectionVisible: isVisible(s),
    ariaLabel: s.getAttribute('aria-label'),
    prepareDisabled: b ? b.disabled : null,
    prepareAriaDisabled: b ? b.getAttribute('aria-disabled') : null,
    statusText: s.querySelector('.m1p-status')?.textContent ?? '',
    hintText: s.querySelector('.m1p-hint')?.textContent ?? '',
    cards: [...s.querySelectorAll('.m1p-card')].map(c => {
      const badgeEl = c.querySelector('.m1p-badge');
      const titleEl = c.querySelector('.m1p-title');
      const cardTitleEl = c.querySelector('.m1p-card-title');
      const sourceEl = c.querySelector('.m1p-source');
      const noteEl = c.querySelector('.m1p-note');
      const badgeRect = badgeEl ? badgeEl.getBoundingClientRect() : null;
      return {
        draftState: c.dataset.draftState,
        revision: c.dataset.revision,
        reuseAllowed: c.dataset.reuseAllowed,
        locked: c.dataset.m1pLocked || null,
        cardVisible: isVisible(c),
        cardTitleText: cardTitleEl ? cardTitleEl.textContent : '',
        cardTitleStruck: cardTitleEl ? getComputedStyle(cardTitleEl).textDecorationLine : '',
        badgeText: badgeEl ? badgeEl.textContent : '',
        badgeVisibleText: visibleText(badgeEl),
        badgeVisible: isVisible(badgeEl),
        badgeRect: badgeRect ? {width: +badgeRect.width.toFixed(2), height: +badgeRect.height.toFixed(2)} : null,
        titleText: titleEl ? titleEl.textContent : '',
        dimsDt: [...c.querySelectorAll('.m1p-dims dt')].map(d => d.textContent),
        dimsDd: [...c.querySelectorAll('.m1p-dims dd')].map(d => d.textContent),
        sourceText: sourceEl ? sourceEl.textContent : '',
        noteText: noteEl ? noteEl.textContent : null,
        cardText: c.textContent,
      };
    }),
    revisions: [...s.querySelectorAll('.m1p-revisions li')].map(li => ({
      revision: li.dataset.revision || null,
      text: li.textContent,
    })),
    liveControls: [...s.querySelectorAll('button, a[href], input, select, textarea, [role=button], [role=link]')]
      .filter(x => !x.hidden && !x.disabled && x.getClientRects().length)
      .map(x => x.textContent),
    sectionText: s.textContent,
  };
})()`);

async function run() {
  const port8788ClosedBefore = await port8788Closed();
  assert.equal(port8788ClosedBefore, true, "Port 8788 must be closed before capture.");
  const browserVersion = await launchBrowser();
  const h = await startHarness("m1q");
  let finalHarness = null;
  try {
    const page = await openPage(h.url);
    await page.send("Page.navigate", {url: h.url + "/"});
    await waitFor(page, "document.readyState === 'complete' && typeof openTask === 'function'", "workbench boot");
    await evaluate(page, "openTask(" + JSON.stringify(h.screening) + ", true), true");
    await waitFor(page, M1C_STATE + " === 'no-decision'", "M1-C no-decision");

    // Pass-1: save customer prepare decision via real M1-C UI, then trigger real M1-P draft preview.
    assert.equal(await focus(page, ".m1c-panel input[value=prepare]"), true);
    await key(page, "Space");
    assert.equal(await focus(page, ".m1c-panel textarea"), true);
    await evaluate(page, "document.querySelector('.m1c-panel textarea').select(), true");
    await page.send("Input.insertText", {text: "M1-Q real Pass-1 prepare decision"});
    assert.equal(await focus(page, ".m1c-panel .m1c-button.primary"), true);
    await key(page, "Enter");
    await waitFor(page, M1C_STATE + " === 'saved'", "M1-C saved");
    await waitFor(page, M1P_STATE + " === 'idle' && " + READY, "M1-P idle");

    assert.equal(await focus(page, ".m1p-draft .m1p-prepare"), true);
    await key(page, "Enter");
    await waitFor(page, M1P_STATE + " === 'shown' && " + READY, "M1-P Pass-1 shown");

    const pass1Dom = await captureDom(page);
    const pass1Api = await fetchJson(page, "/api/m1/draft?screening=" + encodeURIComponent(h.screening));
    const pass1DecisionId = pass1Api.current_decision_id;
    const pass1Evidence = await h.send({cmd: "evidence", decision_id: pass1DecisionId});

    // Pass-2 pre-stop: real ELIMINATE_RED_LINE screening (unstable_supply.hit == True).
    const red = await h.send({cmd: "redline"});
    const screening2 = red.screening;
    await evaluate(page, "openTask(" + JSON.stringify(screening2) + ", true), true");
    await waitFor(page, M1C_STATE + " === 'blocked'", "Pass-2 pre-stop M1-C blocked");
    await waitFor(page, M1P_STATE + " === 'historical' && " + READY, "Pass-2 pre-stop M1-P historical");
    const pass2PreStopDom = await captureDom(page);
    const pass2PreStopApi = await fetchJson(page, "/api/m1/draft?screening=" + encodeURIComponent(screening2));
    const pass2PreStopEvidence = await h.send({cmd: "evidence", decision_id: pass1DecisionId});

    // Pass-2 post-stop: real record_m1_system_stop (revision 2, actor_choice null).
    const stopReply = await h.send({
      cmd: "sysstop",
      screening: screening2,
      parent: pass1DecisionId,
      key: "m1q-sysstop-" + runTag,
    });
    await page.send("Page.reload", {ignoreCache: true});
    await waitFor(page, "document.readyState === 'complete' && typeof openTask === 'function'", "reload boot");
    await evaluate(page, "openTask(" + JSON.stringify(screening2) + ", true), true");
    await waitFor(page, M1C_STATE + " === 'blocked'", "Pass-2 post-stop M1-C blocked");
    await waitFor(
      page,
      M1P_STATE + " === 'historical' && " + READY + " && document.querySelector('.m1p-draft .m1p-revisions li')?.dataset.revision === '2'",
      "Pass-2 post-stop M1-P historical rev 2",
    );
    const pass2PostStopDom = await captureDom(page);
    const pass2PostStopApi = await fetchJson(page, "/api/m1/draft?screening=" + encodeURIComponent(screening2));
    const pass2PostStopEvidence = await h.send({cmd: "evidence", decision_id: pass1DecisionId});

    finalHarness = await stopHarness(h);
    const port8788ClosedAfter = await port8788Closed();
    assert.equal(port8788ClosedAfter, true, "Port 8788 must remain closed after capture.");
    assert.ok(finalHarness && finalHarness.clean === true && finalHarness.attempts === 0, "Harness must shut down cleanly with 0 egress attempts.");
    assert.equal(foreign.length, 0, "Browser must make 0 foreign requests.");

    const bundle = {
      schema_version: "m1q-real-m1p-preview-bundle-v1",
      capture_mode: "real_m1p_browser_and_server",
      provenance: {
        browser: browserVersion,
        port: h.port,
        port_is_not_8788: h.port !== 8788,
        port_8788_closed_before: port8788ClosedBefore,
        port_8788_closed_after: port8788ClosedAfter,
        disposable_profile: true,
        egress_attempts: finalHarness.attempts,
        foreign_requests: foreign,
        draft_posts: draftPosts,
        harness_clean_shutdown: finalHarness.clean,
        pass1_screening: h.screening,
        pass2_screening: screening2,
        pass2_unstable_supply_hit: red.unstable_supply_hit,
        pass2_system_stop: {
          created: stopReply.created,
          actor_choice: stopReply.actor_choice,
          decision_id: stopReply.decision_id,
          revision: stopReply.revision,
        },
      },
      pass_1_active: {
        dom: pass1Dom,
        api_draft_view: pass1Api,
        seller_evidence: {
          seller_sources: pass1Evidence.seller_sources,
          draft_files: pass1Evidence.draft_files,
        },
      },
      pass_2_pre_stop: {
        dom: pass2PreStopDom,
        api_draft_view: pass2PreStopApi,
        seller_evidence: {
          seller_sources: pass2PreStopEvidence.seller_sources,
          draft_files: pass2PreStopEvidence.draft_files,
        },
      },
      pass_2_superseded: {
        dom: pass2PostStopDom,
        api_draft_view: pass2PostStopApi,
        seller_evidence: {
          seller_sources: pass2PostStopEvidence.seller_sources,
          draft_files: pass2PostStopEvidence.draft_files,
        },
      },
    };

    const encoded = JSON.stringify(bundle, null, 2) + "\n";
    if (outPath) {
      fs.mkdirSync(path.dirname(outPath), {recursive: true});
      fs.writeFileSync(outPath, encoded, "utf8");
    } else {
      process.stdout.write(encoded);
    }
  } finally {
    if (!finalHarness) {
      try { await stopHarness(h); } catch {}
    }
  }
}

let exitCode = 0;
run().catch(error => {
  exitCode = 1;
  console.error("CAPTURE_FAILED " + (error && error.stack ? error.stack : String(error)));
}).finally(async () => {
  await closeBrowser();
  for (const h of harnesses) {
    if (h.child.exitCode === null) h.child.kill();
  }
  for (const profile of profiles) {
    try {
      isolation.removeProfile ? isolation.removeProfile(profile) : fs.rmSync(profile.dir, {recursive: true, force: true});
    } catch {}
  }
  process.exit(exitCode);
});
