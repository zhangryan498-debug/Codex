"use strict";

// F1/F2/F3 check (A1.1 findings). Starts two throwaway workbenches through the F4 guard:
//  - customer mode on a fresh bava-tokenplan-new-test-customer-qa-* profile (loopback catalogue stand-in):
//    no sample buttons, sample-load request refused, profile byte-for-byte unchanged, no preview wording;
//  - preview mode on a fresh bava-tokenplan-new-test-design-qa-* profile: samples and preview wording kept.
// Both: GET /favicon.ico is not a 404.
// F1b: a headless system browser (Chrome or Edge, fresh throwaway browser profile, driven over the DevTools
// protocol with Node's built-in WebSocket) opens each workbench, clicks through every navigation view and every
// role-tool site x tool pair, and collects the 预览/测试 wording a person can actually see (rendered text, options of
// visible selects, and aria-label/placeholder/title/alt of visible elements). Customer mode may only show the
// listed functional and server-owned strings; preview mode must still show its preview/test wording.
// Node built-ins, project Python and an installed browser only. Never touches 8788.

const assert = require("node:assert/strict");
const {spawn} = require("node:child_process");
const crypto = require("node:crypto");
const fs = require("node:fs");
const http = require("node:http");
const os = require("node:os");
const path = require("node:path");
const isolation = require("./qa-isolation.cjs");
const standIn = require("./customer-stand-in.cjs");

// DT_QA_BROWSER may name another Chromium-based browser executable.
const BROWSERS = [process.env.DT_QA_BROWSER,
  "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
  "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
  path.join(process.env.LOCALAPPDATA || "", "Google", "Chrome", "Application", "chrome.exe"),
  "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
  "C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe",
  "/usr/bin/google-chrome", "/usr/bin/chromium", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"];

let plan;
let previewPlan;
let browserPath;
try {
  const argv = process.argv.slice(2);
  if (argv.length) throw new isolation.IsolationRefused("usage", "This script takes no options; it picks its own profiles and ports.");
  plan = isolation.refuseUnsafe([], undefined, {profileKind: "customer"});
  previewPlan = isolation.refuseUnsafe([], undefined, {profileKind: "preview"});
  plan.python = isolation.requireServerInputs();
  browserPath = BROWSERS.find(file => file && fs.existsSync(file));
  if (!browserPath) throw new isolation.IsolationRefused("browser_missing", "No Chrome or Edge found. Set DT_QA_BROWSER to a Chromium-based browser.");
  if (typeof WebSocket !== "function") throw new isolation.IsolationRefused("node_too_old", "Node with a built-in WebSocket (22 or later) is required.");
} catch (error) {
  if (!(error instanceof isolation.IsolationRefused)) throw error;
  console.error("REFUSED " + error.code + ": " + error.message);
  process.exit(2);
}
// ---- Nothing above this line writes. ----

const registry = plan.registry;
const runTag = crypto.randomBytes(5).toString("hex");
const sha = bytes => crypto.createHash("sha256").update(bytes).digest("hex");
const PREVIEW_WORDS = ["独立预览", "这份预览"];
const SAMPLE_REFUSAL = {status: 403, code: "samples_unavailable_in_customer_workspace",
  message: "客户工作区不提供模拟样例，请上传本机商品原图。"};
let checks = 0;
const running = [];

// F1b. Wording a customer may still see, each with its reason. Anything else matching 预览/测试 fails.
const WORDING = /预览|测试/;
const CUSTOMER_ALLOWED = new Map([
  // Functional: names the poster result area, not a preview build.
  ["aria-label|结果预览", "functional: accessible name of the poster result area"],
]);
// Server-owned role-tool catalogue (session.role_tools from the workflow modules). Out of F1b's web/ scope; listed
// exactly so a new one fails, and printed as OPEN for a separate decision.
const SERVER_OWNED_OPEN = new Set([
  "option|负责人：接收经营证据（本机测试）",
  "option|现场测试岗｜领取拍摄清单",
  "option|现场测试岗｜按镜号回交",
  "description|按 D&T 内部测试口径检查模拟的画面与口播线索。证据不足或存在独立风险时保留提醒，提交人工复核。",
  "description|使用同站已完成的本机任务号；下方编号是示例，需替换成真实测试回执。",
  "description|商城测试岗领取已签发的 P02 原 ZIP，并核对海报、交付任务、版本及 PNG／PSD 指纹。",
  "description|核对独立测试角色、竞品任务、版次和结果哈希后收件。",
]);
// Customer-reachable web wording removed by F1b, and its customer replacement.
const LONG_DETAIL_SCOPE = {preview: "本机合成测试。菲律宾文案使用英文，价格使用 PHP。",
  customer: "仅支持本机离线合成任务。菲律宾文案使用英文，价格使用 PHP。"};
const CUSTOMER_ONLY_SCRIPT_WORDS = ["当前测试账户"];
// Preview-only wording that preview mode must still render (kind|text).
const PREVIEW_VISIBLE = [
  "text|这份预览暂时没有已保存任务。保存商品信息后，可以在这里接着做。",
  "text|当前为原工作台的独立预览。任务、账户配置与产物保存到本机测试目录。",
  "text|商品照片和成品存在本机。当前预览的模型也只在本机运行。",
  "text|测试替身返回",
  "placeholder|仅本机测试凭据",
  "text|本机不保存 API Key。预览尚未启用系统安全保存。删除账户会清除其本机配置和用途分配。",
  "scope|" + LONG_DETAIL_SCOPE.preview,
];
let browser = null;

function pass(name, detail) {
  checks += 1;
  console.log("PASS " + name + (detail === undefined ? "" : " | " + JSON.stringify(detail)));
}

function call(origin, method, pathname, body) {
  const target = new URL(pathname, origin);
  assert.equal(target.origin, origin.origin, "Only the throwaway origin may be called");
  assert(!registry.reservedPorts.includes(Number(target.port)), "Reserved port in request");
  const data = body === undefined ? null : Buffer.from(JSON.stringify(body));
  const headers = data ? {"Content-Type": "application/json", "X-DT-Local": "1", "Origin": origin.origin,
    "Content-Length": String(data.length)} : {};
  return new Promise((resolve, reject) => {
    const request = http.request(target, {method, headers, timeout: 30000}, res => {
      const chunks = [];
      res.on("data", chunk => chunks.push(chunk));
      res.on("end", () => {
        const buffer = Buffer.concat(chunks);
        let json = null;
        if (/json/.test(res.headers["content-type"] || "")) {
          try { json = JSON.parse(buffer.toString("utf8")); } catch {}
        }
        resolve({status: res.statusCode, buffer, text: buffer.toString("utf8"), json});
      });
    });
    request.on("timeout", () => request.destroy(new Error(method + " " + pathname + " timed out")));
    request.on("error", reject);
    if (data) request.write(data);
    request.end();
  });
}

// Every file and folder under the profile: relative path, size, mtime and SHA-256 of the bytes.
function snapshot(dir) {
  const rows = [];
  (function walk(relative) {
    const entries = fs.readdirSync(path.join(dir, relative), {withFileTypes: true})
      .sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
    for (const entry of entries) {
      const rel = path.join(relative, entry.name);
      const stat = fs.lstatSync(path.join(dir, rel));
      if (entry.isDirectory()) {
        rows.push(rel + "/\tdir\t" + stat.mtimeMs);
        walk(rel);
      } else {
        let digest;
        try { digest = sha(fs.readFileSync(path.join(dir, rel))); } catch (error) { digest = "unreadable:" + error.code; }
        rows.push(rel + "\t" + stat.size + "\t" + stat.mtimeMs + "\t" + digest);
      }
    }
  })("");
  return rows;
}

function startStandIn() {
  const child = spawn(process.execPath, [path.join(__dirname, "customer-stand-in.cjs"), "0", "success"],
    {stdio: ["ignore", "pipe", "pipe"], windowsHide: true});
  const exited = new Promise(resolve => child.once("exit", code => resolve(code)));
  const ready = new Promise((resolve, reject) => {
    let text = "";
    const timer = setTimeout(() => reject(new Error("The stand-in model did not start within 10 s.")), 10000);
    child.stdout.on("data", chunk => {
      text += chunk;
      const match = new RegExp("^" + standIn.tag + " (\\d+)\\s*$", "m").exec(text);
      if (!match) return;
      clearTimeout(timer);
      try { resolve("http://127.0.0.1:" + isolation.checkPort(Number(match[1]), registry)); } catch (error) { reject(error); }
    });
    child.once("exit", code => { clearTimeout(timer); reject(new Error("The stand-in model exited (" + code + ").")); });
  });
  return {child, exited, ready};
}

async function boot(kind, runPlan, customer) {
  const profile = isolation.createProfile(runPlan, runTag);
  const entry = {kind, profile, server: null};
  running.push(entry);
  const port = await isolation.freePort(registry);
  entry.server = isolation.startServer({python: plan.python, profile: profile.dir, port, registry, customer});
  const origin = await entry.server.ready;
  const session = (await call(origin, "GET", "/api/session")).json;
  assert.equal(session.profile, profile.name, kind + ": the QA server is not using this run's profile");
  assert(session.profile.startsWith(isolation.qaPrefixFor(registry, kind)), kind + ": fresh QA profile required");
  return {origin, session, profile, port: Number(origin.port)};
}

async function surfaces(origin) {
  const page = await call(origin, "GET", "/");
  assert.equal(page.status, 200, "GET / returned " + page.status);
  const scripts = [];
  for (const file of ["/app.js", "/workspace-design.js"]) {
    const res = await call(origin, "GET", file);
    assert.equal(res.status, 200, "GET " + file + " returned " + res.status);
    scripts.push(res.text);
  }
  return {html: page.text, scripts};
}

function sampleBody(site, extra = {}) {
  return {site, title: site === "CN" ? "QA 样例 " + runTag : "QA sample " + runTag,
    facts: "QA F2 sample-load request", request_id: "qa-f2-" + site.toLowerCase() + "-" + crypto.randomUUID(),
    fixture: site, ...extra};
}

async function favicon(kind, origin) {
  const res = await call(origin, "GET", "/favicon.ico");
  assert([200, 204].includes(res.status), kind + ": GET /favicon.ico returned " + res.status);
  pass(kind + " favicon", {request: "GET /favicon.ico", status: res.status});
}

// ---- F1b: headless browser over the DevTools protocol (Node built-ins only) ----

function getVersion(port) {
  return new Promise((resolve, reject) => {
    const request = http.get({host: "127.0.0.1", port, path: "/json/version", timeout: 2000}, res => {
      let text = "";
      res.on("data", chunk => { text += chunk; });
      res.on("end", () => { try { resolve(JSON.parse(text)); } catch (error) { reject(error); } });
    });
    request.on("timeout", () => request.destroy(new Error("timeout")));
    request.on("error", reject);
  });
}

class DevTools {
  constructor(url) {
    this.url = url;
    this.nextId = 0;
    this.pending = new Map();
    this.listeners = new Set();
  }
  open() {
    this.ws = new WebSocket(this.url);
    this.ws.onmessage = event => {
      const message = JSON.parse(typeof event.data === "string" ? event.data : Buffer.from(event.data).toString("utf8"));
      if (message.id !== undefined && this.pending.has(message.id)) {
        const {resolve, reject, timer} = this.pending.get(message.id);
        this.pending.delete(message.id);
        clearTimeout(timer);
        if (message.error) reject(new Error("DevTools " + JSON.stringify(message.error)));
        else resolve(message.result);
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
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(new Error("DevTools " + method + " timed out after " + timeoutMs + " ms"));
      }, timeoutMs);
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
    "--disable-default-apps", "--no-pings", "--metrics-recording-only", "about:blank"],
  {stdio: ["ignore", "ignore", "ignore"], windowsHide: true});
  const exited = new Promise(resolve => child.once("exit", code => resolve(code)));
  browser = {child, exited, dataDir, port, devtools: null};
  running.push({kind: "browser", browser});
  let version = null;
  for (const started = Date.now(); !version; ) {
    if (child.exitCode !== null) throw new Error("The browser exited before DevTools was ready (" + child.exitCode + ").");
    if (Date.now() - started > 20000) throw new Error("The browser DevTools endpoint did not answer within 20 s.");
    try { version = await getVersion(port); } catch { await new Promise(resolve => setTimeout(resolve, 250)); }
  }
  const socket = new URL(version.webSocketDebuggerUrl);
  assert.equal(socket.hostname, "127.0.0.1", "browser: DevTools must be on loopback");
  isolation.checkPort(Number(socket.port), registry);
  browser.devtools = new DevTools(version.webSocketDebuggerUrl);
  await browser.devtools.open();
  return {browser: version.Browser, devtools_port: port};
}

async function closeBrowser(item) {
  const b = item.browser;
  if (b.devtools) {
    try { await b.devtools.send("Browser.close", {}, undefined, 5000); } catch {}
    b.devtools.close();
  }
  let code = await Promise.race([b.exited, new Promise(resolve => setTimeout(() => resolve("timeout"), 10000))]);
  if (code === "timeout") {
    b.child.kill();
    code = await Promise.race([b.exited, new Promise(resolve => setTimeout(() => resolve("timeout"), 5000))]);
  }
  const stopped = code !== "timeout";
  fs.rmSync(b.dataDir, {recursive: true, force: true, maxRetries: 10, retryDelay: 300});
  return {kind: "browser", profile: path.basename(b.dataDir), server_stopped: stopped, profile_removed: !fs.existsSync(b.dataDir)};
}

// Runs inside the page. Opens every view and every role site x tool, and returns what a person can see.
async function pageSweep() {
  const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
  const started = Date.now();
  while (!(typeof context === "object" && context && context.session && document.querySelector("#role-site option"))) {
    if (Date.now() - started > 30000) throw new Error("The workbench session did not load within 30 s.");
    await sleep(200);
  }
  await sleep(500);
  const rows = new Map();
  const views = [];
  const seen = el => (el.checkVisibility ? el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true}) : el.offsetParent !== null);
  const add = (kind, value, where) => {
    const text = String(value || "").replace(/\s+/g, " ").trim();
    if (text && !rows.has(kind + "|" + text)) rows.set(kind + "|" + text, [kind, text, where]);
  };
  const collect = (where, root) => {
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      const parent = node.parentElement;
      if (!parent || ["SCRIPT", "STYLE", "OPTION", "TEMPLATE", "NOSCRIPT"].includes(parent.tagName) || !seen(parent)) continue;
      add("text", node.textContent, where);
    }
    for (const el of root.querySelectorAll("*")) {
      if (!seen(el)) continue;
      if (el.tagName === "SELECT") for (const option of el.options) add("option", option.textContent, where);
      for (const attribute of ["aria-label", "placeholder", "title", "alt"]) {
        if (el.hasAttribute(attribute)) add(attribute, el.getAttribute(attribute), where);
      }
    }
  };
  for (const button of document.querySelectorAll("nav button[data-view]")) {
    if (!seen(button)) continue;
    button.click();
    await sleep(900);
    collect("view:" + button.dataset.view, document.body);
    views.push({view: button.dataset.view, text: document.body.innerText});
  }
  const role = document.querySelector('nav button[data-view="role"]');
  const scopes = [];
  if (role && seen(role)) {
    role.click();
    await sleep(400);
    const site = document.getElementById("role-site");
    const tool = document.getElementById("role-tool");
    const roleView = document.getElementById("role-view");
    for (const siteValue of [...site.options].map(option => option.value)) {
      site.value = siteValue;
      site.dispatchEvent(new Event("change", {bubbles: true}));
      await sleep(60);
      for (const toolValue of [...tool.options].map(option => option.value)) {
        tool.value = toolValue;
        tool.dispatchEvent(new Event("change", {bubbles: true}));
        await sleep(60);
        const where = "role:" + siteValue + "/" + toolValue;
        collect(where, roleView);
        const scope = document.getElementById("role-scope");
        scopes.push({site: siteValue, tool: toolValue, scope: seen(scope) ? scope.textContent : null});
        views.push({view: where, text: roleView.innerText});
      }
    }
  }
  return {rows: [...rows.values()], views, scopes};
}

async function browserSweep(kind, origin) {
  const devtools = browser.devtools;
  const {targetId} = await devtools.send("Target.createTarget", {url: "about:blank"});
  const {sessionId} = await devtools.send("Target.attachToTarget", {targetId, flatten: true});
  const requests = [];
  const listener = message => {
    if (message.sessionId === sessionId && message.method === "Network.requestWillBeSent") requests.push(message.params.request.url);
  };
  devtools.listeners.add(listener);
  try {
    await devtools.send("Network.enable", {}, sessionId);
    await devtools.send("Page.enable", {}, sessionId);
    const navigation = await devtools.send("Page.navigate", {url: new URL("/", origin).href}, sessionId);
    assert(!navigation.errorText, kind + ": navigation failed " + navigation.errorText);
    const evaluated = await devtools.send("Runtime.evaluate", {expression: "(" + pageSweep.toString() + ")()",
      awaitPromise: true, returnByValue: true}, sessionId, 180000);
    if (evaluated.exceptionDetails) {
      throw new Error(kind + ": page sweep failed " + JSON.stringify(evaluated.exceptionDetails.exception?.description ||
        evaluated.exceptionDetails.text));
    }
    const result = evaluated.result.value;
    const foreign = requests.filter(url => !/^(data|blob|about):/.test(url) && new URL(url).origin !== origin.origin);
    assert.deepEqual(foreign, [], kind + ": the page requested something outside the throwaway origin");
    result.requests = requests.length;
    return result;
  } finally {
    devtools.listeners.delete(listener);
    try { await devtools.send("Target.closeTarget", {targetId}); } catch {}
  }
}

const textOf = key => key.slice(key.indexOf("|") + 1);
const SERVER_OWNED_TEXT = new Set([...SERVER_OWNED_OPEN].map(textOf));

async function customerBrowserChecks(origin, scripts) {
  const sweep = await browserSweep("customer", origin);
  const flagged = sweep.rows.filter(([, text]) => WORDING.test(text));
  const allowed = [];
  const open = [];
  const violations = [];
  for (const [kind, text, where] of flagged) {
    if (CUSTOMER_ALLOWED.has(kind + "|" + text)) allowed.push({kind, text, where, reason: CUSTOMER_ALLOWED.get(kind + "|" + text)});
    else if (SERVER_OWNED_TEXT.has(text)) open.push({kind, text, where});
    else violations.push({kind, text, where});
  }
  assert.deepEqual(violations, [], "customer: preview/test wording visible in customer mode");
  pass("customer browser sweep", {visible_strings: sweep.rows.length, views: sweep.views.length,
    role_pairs: sweep.scopes.length, requests_all_same_origin: sweep.requests});
  pass("customer no unlisted preview/test wording", {matched: flagged.length, allowed_functional: allowed.length,
    server_owned_open: open.length});
  for (const row of allowed) console.log("ALLOWED " + JSON.stringify(row));
  for (const row of open) console.log("OPEN " + JSON.stringify(row));

  const longDetail = sweep.scopes.filter(row => row.tool === "long-product-detail");
  assert(longDetail.length > 0, "customer: the long-detail role tool was not reached");
  for (const row of longDetail) assert.equal(row.scope, LONG_DETAIL_SCOPE.customer, "customer: long-detail scope on " + row.site);
  pass("customer long-detail scope", {sites: longDetail.map(row => row.site), scope: LONG_DETAIL_SCOPE.customer});

  // Customer-only code path (ordinary visual chain, blank account label): proven from the served script.
  for (const word of CUSTOMER_ONLY_SCRIPT_WORDS) {
    scripts.forEach((text, i) => assert(!text.includes(word), "customer: script " + i + " contains " + word));
  }
  pass("customer account fallback wording", {absent: CUSTOMER_ONLY_SCRIPT_WORDS});
}

async function previewBrowserChecks(origin) {
  const sweep = await browserSweep("preview", origin);
  const keys = new Set(sweep.rows.map(([kind, text]) => kind + "|" + text));
  const allText = sweep.views.map(view => view.text.replace(/\s+/g, " ")).join("\n");
  const missing = PREVIEW_VISIBLE.filter(key => {
    if (key.startsWith("scope|")) return !sweep.scopes.some(row => row.scope === textOf(key));
    if (key.startsWith("text|")) return !keys.has(key) && !allText.includes(textOf(key));
    return !keys.has(key);
  });
  assert.deepEqual(missing, [], "preview: preview/test wording no longer visible in preview mode");
  pass("preview browser wording kept", {visible_strings: sweep.rows.length, kept: PREVIEW_VISIBLE.length,
    preview_test_strings: sweep.rows.filter(([, text]) => WORDING.test(text)).length, requests_all_same_origin: sweep.requests});
}

async function customerRun() {
  const stand = startStandIn();
  running.push({kind: "stand-in", stand});
  const standOrigin = await stand.ready;
  const {origin, session, profile, port} = await boot("customer", plan, {catalogFixture: standOrigin});
  assert.equal(session.model_workspace_customer, true, "customer: model_workspace_customer must be true");
  assert.equal(session.model_workspace_preview, false, "customer: model_workspace_preview must be false");
  pass("customer boot", {port, profile: profile.name, model_workspace_customer: true});

  // F2, UI: no usable sample buttons (the page has none, and the session offers no samples to enable).
  const {html, scripts} = await surfaces(origin);
  assert.deepEqual(session.fixtures, {}, "customer: session.fixtures must be empty");
  assert(!/data-fixture=/.test(html), "customer: page still contains a data-fixture button");
  for (const label of ["载入中国模拟样例", "载入菲律宾模拟样例", "sample-actions"]) {
    assert(!html.includes(label), "customer: page still contains " + label);
  }
  pass("customer sample buttons absent", {data_fixture_buttons: 0, session_fixtures: 0});

  // F1: no preview/test wording in the page or its scripts; neutral customer wording instead.
  for (const word of PREVIEW_WORDS) {
    assert(!html.includes(word), "customer: page contains " + word);
    scripts.forEach((text, i) => assert(!text.includes(word), "customer: script " + i + " contains " + word));
  }
  for (const text of ["这里还没有已保存的任务。", "任务、账户配置与产物保存在这台电脑的本机工作区。"]) {
    assert(html.includes(text), "customer: page lacks the customer wording " + text);
  }
  pass("customer wording", {absent: PREVIEW_WORDS});

  // F2, server: the sample-load request is refused and the profile does not change.
  const before = snapshot(profile.dir);
  const refusals = [];
  for (const [label, pathname, body] of [
    ["CN sample", "/api/tasks", sampleBody("CN")],
    ["PH sample", "/api/tasks", sampleBody("PH")],
    ["CN sample via poster route", "/api/tasks/poster", sampleBody("CN", {product_ref: "QA-F2-" + runTag})],
  ]) {
    const res = await call(origin, "POST", pathname, body);
    const got = {label, request: "POST " + pathname, status: res.status, code: res.json?.error?.code ?? null,
      message: res.json?.error?.message ?? null};
    refusals.push(got);
    assert.equal(got.status, SAMPLE_REFUSAL.status, label + ": " + JSON.stringify(got));
    assert.equal(got.code, SAMPLE_REFUSAL.code, label + ": " + JSON.stringify(got));
    assert.equal(got.message, SAMPLE_REFUSAL.message, label + ": " + JSON.stringify(got));
    pass("customer refused " + label, got);
  }
  const tasks = (await call(origin, "GET", "/api/tasks")).json.tasks;
  assert.equal(tasks.length, 0, "customer: a task was created");
  const after = snapshot(profile.dir);
  assert.deepEqual(after, before, "customer: the profile changed after the refused requests");
  pass("customer profile unchanged", {entries: before.length,
    hashed_files: before.filter(row => /\t[0-9a-f]{64}$/.test(row)).length,
    unreadable: before.filter(row => row.includes("\tunreadable:")).map(row => row.split("\t")[0] + " " + row.split("\t").pop()),
    listing_sha256: sha(before.join("\n")),
    after_sha256: sha(after.join("\n")), tasks: tasks.length});

  await favicon("customer", origin);

  pass("browser launched", await launchBrowser());
  await customerBrowserChecks(origin, scripts);
}

async function previewRun() {
  const {origin, session, profile, port} = await boot("preview", previewPlan, null);
  assert.equal(session.model_workspace_preview, true, "preview: model_workspace_preview must be true");
  assert.equal(session.model_workspace_customer, false, "preview: model_workspace_customer must be false");
  pass("preview boot", {port, profile: profile.name, model_workspace_preview: true});

  const {html} = await surfaces(origin);
  assert.deepEqual(Object.keys(session.fixtures).sort(), ["CN", "PH"], "preview: session must offer both samples");
  for (const site of ["CN", "PH"]) assert(html.includes('data-fixture="' + site + '"'), "preview: missing " + site + " sample button");
  pass("preview sample buttons present", {sites: ["CN", "PH"]});
  for (const word of PREVIEW_WORDS) assert(html.includes(word), "preview: page lost " + word);
  pass("preview wording kept", {present: PREVIEW_WORDS});
  // Before the sample load below, so the empty task list still shows its preview wording.
  await previewBrowserChecks(origin);

  const res = await call(origin, "POST", "/api/tasks", sampleBody("CN"));
  assert.equal(res.status, 202, "preview: sample load returned " + res.status + " " + JSON.stringify(res.json?.error || null));
  const created = res.json.task;
  assert.match(created.id, /^[a-f0-9]{32}$/);
  assert.equal(created.source.kind, "synthetic_fixture", "preview: the task is not from the sample");
  assert.equal(created.source.simulated, true);
  pass("preview sample loads", {status: res.status, source: created.source.kind, simulated: created.source.simulated});

  await favicon("preview", origin);
}

async function teardown() {
  const result = [];
  for (const item of running.reverse()) {
    if (item.browser) {
      result.push(await closeBrowser(item));
      continue;
    }
    if (item.stand) {
      if (item.stand.child.exitCode === null) item.stand.child.kill();
      await Promise.race([item.stand.exited, new Promise(resolve => setTimeout(resolve, 5000))]);
      continue;
    }
    const stopped = await isolation.stopServer(item.server);
    result.push({kind: item.kind, profile: item.profile.name, server_stopped: stopped,
      profile_removed: stopped && isolation.removeProfile(item.profile)});
  }
  return result;
}

(async () => {
  let failed = null;
  try {
    await customerRun();
    await previewRun();
  } catch (error) {
    failed = error;
  }
  const cleanup = await teardown();
  console.log("QA-ISOLATION " + JSON.stringify({reserved_ports: registry.reservedPorts, teardown: cleanup}));
  if (cleanup.some(row => !row.server_stopped || !row.profile_removed)) failed ||= new Error("Teardown incomplete");
  if (failed) {
    console.error("FAIL " + String(failed.stack || failed));
    process.exit(1);
  }
  console.log("F123 ALL PASS (" + checks + " checks)");
})();
