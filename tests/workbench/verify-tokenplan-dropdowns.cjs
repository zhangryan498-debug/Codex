"use strict";

// Token Plan model dropdowns (fix/tokenplan-model-dropdowns). Node built-ins and project Python; the optional
// browser pass uses an installed Chrome/Edge (fresh throwaway browser profile, DevTools protocol over Node's
// built-in WebSocket). Never types a key anywhere: with --account-catalog-fixture the catalogue child reports
// credential "ready" by itself and opens no window, so the check only waits for that state.
// Starts the loopback catalogue stand-in and a throwaway customer-mode workbench through the F4 guard (fresh
// bava-tokenplan-new-test-customer-qa-* profile; reserved ports such as 8788 are refused), connects
// bailian / personal-token-plan, fetches the catalogue, then checks:
//  - API contract: models_by_purpose 6/2/2, generation_capabilities image/video unsupported with the reason;
//  - the shipped dropdown logic (the v2-purpose-choices block of web/workspace-design.js, evaluated as is):
//    Language 6 selectable, Image 2 and Video 2 disabled, each with the reason;
//  - the served page has the notice slots (role=status) wired to the selects with aria-describedby, and the served
//    script is byte-identical to the file and maps token_plan_media_unsupported to the reason;
//  - assigning a language model outside the original four succeeds; image/video assign and manual entry are
//    refused with HTTP 400 token_plan_media_unsupported and the same reason;
//  - language manual/assign with an invalid model ID (syntax, "://" URL, key-shaped dummy) is refused with HTTP 400
//    invalid_model_id and the exact message, leaving provider-model-assignment.json byte-unchanged;
//  - with --browser-evidence <dir>: the rendered page at 360/768/1280 px in light (motion allowed) and dark
//    (reduced motion) shows 6 selectable language options, 2+2 disabled media options, the visible notice and the
//    add-channel button with no horizontal overflow of the notice; Tab order language -> image -> add-channel ->
//    video -> add-channel; Enter on the add-channel button focuses the provider select. Screenshots + JSON go to <dir>.
// Usage: node tests/workbench/verify-tokenplan-dropdowns.cjs [--port 8790] [--stand-in-port 8791] [--browser-evidence <dir>]

const assert = require("node:assert/strict");
const {spawn} = require("node:child_process");
const crypto = require("node:crypto");
const fs = require("node:fs");
const http = require("node:http");
const os = require("node:os");
const path = require("node:path");
const isolation = require("./qa-isolation.cjs");
const standIn = require("./customer-stand-in.cjs");

const WEB = path.join(__dirname, "..", "..", "tools", "dt-client-poster-mvp", "web");
const REASON = "百炼 Token Plan 兼容端点不支持图片或视频生成。请使用单独的 DashScope API Key 或其他支持图片、视频生成的渠道。";
const EXPECTED = {language: 6, image: 2, video: 2};
const ORIGINAL_FOUR = new Set(["qwen3.8-max", "qwen3.8-flash", "qwen3.7-max", "qwen3.7-plus"]);
const BROWSERS = [process.env.DT_QA_BROWSER,
  "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
  "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
  path.join(process.env.LOCALAPPDATA || "", "Google", "Chrome", "Application", "chrome.exe"),
  "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
  "C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe"];

function takeOption(list, name) {
  const at = list.indexOf(name);
  if (at < 0) return [list, null];
  return [list.filter((_, index) => index !== at && index !== at + 1), list[at + 1]];
}
let argv = process.argv.slice(2);
let standInArg, evidenceArg;
[argv, standInArg] = takeOption(argv, "--stand-in-port");
[argv, evidenceArg] = takeOption(argv, "--browser-evidence");
const standInPort = standInArg ? Number(standInArg) : 0;
const evidenceDir = evidenceArg ? path.resolve(evidenceArg) : null;
let plan;
try {
  plan = isolation.refuseUnsafe(argv, undefined, {profileKind: "customer"});
  if (["isolation", "plan"].includes(plan.options.mode)) throw new isolation.IsolationRefused("usage", "This check always runs the workbench.");
  if (standInPort) isolation.checkPort(standInPort, plan.registry);
  plan.python = isolation.requireServerInputs();
} catch (error) {
  if (!(error instanceof isolation.IsolationRefused)) throw error;
  console.error("REFUSED " + error.code + ": " + error.message);
  process.exit(2);
}
// ---- Nothing above this line writes. ----

const registry = plan.registry;
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const passed = [];
const pass = (name, detail = "") => { passed.push(name); console.log("PASS " + name + (detail ? " | " + detail : "")); };

function startStandIn() {
  const child = spawn(process.execPath, [path.join(__dirname, "customer-stand-in.cjs"), String(standInPort)],
    {stdio: ["ignore", "pipe", "pipe"], windowsHide: true});
  const exited = new Promise(resolve => child.once("exit", code => resolve(code)));
  const ready = new Promise((resolve, reject) => {
    let text = "";
    const timer = setTimeout(() => reject(new Error("The stand-in did not start within 10 s.")), 10000);
    child.stdout.on("data", chunk => {
      text += chunk;
      const match = new RegExp("^" + standIn.tag + " (\\d+)\\s*$", "m").exec(text);
      if (!match) return;
      clearTimeout(timer);
      try { resolve("http://127.0.0.1:" + isolation.checkPort(Number(match[1]), registry)); } catch (error) { reject(error); }
    });
    child.once("exit", code => { clearTimeout(timer); reject(new Error("The stand-in exited (" + code + ").")); });
  });
  return {child, exited, ready};
}

function call(origin, method, pathname, body) {
  return new Promise((resolve, reject) => {
    const data = body === undefined ? null : Buffer.from(JSON.stringify(body));
    // Like the page: X-DT-Local and Origin equal to "http://" + Host on every write.
    const headers = {Origin: origin.origin, ...(data ? {"Content-Type": "application/json", "X-DT-Local": "1", "Content-Length": data.length} : {})};
    const req = http.request(new URL(pathname, origin), {method, headers}, res => {
      const chunks = [];
      res.on("data", chunk => chunks.push(chunk));
      res.on("end", () => {
        const text = Buffer.concat(chunks).toString("utf8");
        let json = null;
        try { json = JSON.parse(text); } catch {}
        resolve({status: res.statusCode, text, json});
      });
    });
    req.on("error", reject);
    if (data) req.write(data);
    req.end();
  });
}

function shippedChoices(source) {
  const block = /\/\/ v2-purpose-choices:start[^\n]*\n([\s\S]*?)\/\/ v2-purpose-choices:end/.exec(source);
  assert(block, "v2-purpose-choices block missing from workspace-design.js");
  return new Function(block[1] + "\nreturn v2PurposeChoices;")();
}

const FACTS = `(() => {
  const vis = el => !!el && !el.hidden && el.getClientRects().length > 0 && getComputedStyle(el).visibility !== "hidden";
  const width = document.documentElement.clientWidth;
  const out = {viewport: width, scheme: matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light",
    reducedMotion: matchMedia("(prefers-reduced-motion: reduce)").matches,
    pageOverflowX: document.documentElement.scrollWidth > width};
  for (const p of ["language", "image", "video"]) {
    const s = document.getElementById("mc-v2-assign-" + p);
    const opts = [...s.options].filter(o => o.value);
    const r = s.getBoundingClientRect();
    out[p] = {options: opts.length, selectable: opts.filter(o => !o.disabled).length, disabled: opts.filter(o => o.disabled).length,
      ids: opts.map(o => JSON.parse(o.value)[1]), selectVisible: vis(s), selectDisabled: s.disabled,
      selectOverflow: r.right > width + 1, describedby: s.getAttribute("aria-describedby")};
    const n = document.getElementById("mc-v2-support-" + p);
    if (n) {
      const nr = n.getBoundingClientRect();
      const cs = getComputedStyle(n);
      Object.assign(out[p], {notice: vis(n) ? n.textContent : null, noticeRole: n.getAttribute("role"),
        noticeOverflow: nr.right > width + 1, noticeColor: cs.color, noticeBackground: cs.backgroundColor,
        addChannel: vis(document.getElementById("mc-v2-add-channel-" + p))});
    }
  }
  return out;
})()`;

async function browserEvidence(origin, dir) {
  const exe = BROWSERS.find(item => item && fs.existsSync(item));
  assert(exe, "No Chrome or Edge found. Set DT_QA_BROWSER.");
  fs.mkdirSync(dir, {recursive: true});
  const userDir = fs.mkdtempSync(path.join(os.tmpdir(), "dt-tokenplan-browser-"));
  const chrome = spawn(exe, ["--headless=new", "--remote-debugging-port=0", "--user-data-dir=" + userDir, "--no-first-run",
    "--no-default-browser-check", "--disable-extensions", "about:blank"], {stdio: ["ignore", "ignore", "pipe"], windowsHide: true});
  let ws;
  try {
    const wsUrl = await new Promise((resolve, reject) => {
      let text = "";
      const timer = setTimeout(() => reject(new Error("The browser did not start within 20 s.")), 20000);
      chrome.stderr.on("data", chunk => {
        text += chunk;
        const match = /DevTools listening on (ws:\/\/\S+)/.exec(text);
        if (match) { clearTimeout(timer); resolve(match[1]); }
      });
    });
    ws = new WebSocket(wsUrl);
    await new Promise((resolve, reject) => { ws.onopen = resolve; ws.onerror = reject; });
    let next = 0;
    const waiting = new Map();
    ws.onmessage = event => {
      const msg = JSON.parse(event.data);
      if (!msg.id || !waiting.has(msg.id)) return;
      const {resolve, reject} = waiting.get(msg.id);
      waiting.delete(msg.id);
      if (msg.error) reject(new Error(msg.error.message)); else resolve(msg.result);
    };
    const send = (method, params = {}, sessionId) => new Promise((resolve, reject) => {
      const id = ++next;
      waiting.set(id, {resolve, reject});
      ws.send(JSON.stringify({id, method, params, ...(sessionId ? {sessionId} : {})}));
    });
    const {targetId} = await send("Target.createTarget", {url: "about:blank"});
    const {sessionId} = await send("Target.attachToTarget", {targetId, flatten: true});
    const page = (method, params) => send(method, params, sessionId);
    const evaluate = async expression => {
      const result = await page("Runtime.evaluate", {expression, awaitPromise: true, returnByValue: true});
      if (result.exceptionDetails) throw new Error("page: " + (result.exceptionDetails.exception?.description || result.exceptionDetails.text));
      return result.result.value;
    };
    const waitFor = async (expression, ms = 15000) => {
      const end = Date.now() + ms;
      while (Date.now() < end) {
        try { if (await evaluate(expression)) return; } catch {}
        await sleep(150);
      }
      throw new Error("Timed out waiting for " + expression);
    };
    const key = async (keyName, code, keyCode, text) => {
      await page("Input.dispatchKeyEvent", {type: "keyDown", key: keyName, code, windowsVirtualKeyCode: keyCode, ...(text ? {text} : {})});
      await page("Input.dispatchKeyEvent", {type: "keyUp", key: keyName, code, windowsVirtualKeyCode: keyCode});
    };
    await page("Page.enable");
    await page("Runtime.enable");
    const runs = [];
    for (const [scheme, motion] of [["light", "no-preference"], ["dark", "reduce"]]) {
      for (const width of [360, 768, 1280]) {
        await page("Emulation.setDeviceMetricsOverride", {width, height: 900, deviceScaleFactor: 1, mobile: width < 600});
        await page("Emulation.setEmulatedMedia", {features: [{name: "prefers-color-scheme", value: scheme}, {name: "prefers-reduced-motion", value: motion}]});
        await page("Page.navigate", {url: origin.href});
        await waitFor("document.readyState === 'complete' && !!document.getElementById('workspace-image-models')");
        await evaluate("document.getElementById('workspace-image-models').click()");
        await waitFor("document.getElementById('mc-v2-assign-language').options.length > 1 && !document.getElementById('mc-v2-support-image').hidden");
        const facts = await evaluate(FACTS);
        const tag = scheme + "-" + width;
        assert.equal(facts.scheme, scheme, tag + " scheme");
        assert.equal(facts.reducedMotion, motion === "reduce", tag + " reduced motion");
        assert.equal(facts.language.selectable, 6, tag + " language selectable");
        assert.equal(facts.language.disabled, 0, tag + " language disabled");
        for (const p of ["image", "video"]) {
          assert.equal(facts[p].options, 2, tag + " " + p + " options");
          assert.equal(facts[p].selectable, 0, tag + " " + p + " selectable");
          assert.equal(facts[p].selectDisabled, false, tag + " " + p + " select must stay focusable");
          assert.equal(facts[p].notice, REASON, tag + " " + p + " notice visible with the reason");
          assert.equal(facts[p].noticeRole, "status", tag + " " + p + " role");
          assert(facts[p].describedby.split(" ").includes("mc-v2-support-" + p), tag + " " + p + " aria-describedby");
          assert.equal(facts[p].addChannel, true, tag + " " + p + " add-channel button");
          assert.equal(facts[p].noticeOverflow, false, tag + " " + p + " notice overflows");
          assert.equal(facts[p].selectOverflow, false, tag + " " + p + " select overflows");
        }
        await evaluate("document.getElementById('mc-v2-assign-title').scrollIntoView({block: 'start'})");
        await sleep(200);
        const shot = await page("Page.captureScreenshot", {format: "png"});
        const file = path.join(dir, "dropdowns-" + tag + ".png");
        fs.writeFileSync(file, Buffer.from(shot.data, "base64"));
        runs.push({tag, file, facts});
      }
    }
    // Keyboard at 1280 px, still dark + reduced motion.
    await evaluate("document.getElementById('mc-v2-assign-language').focus()");
    const order = [await evaluate("document.activeElement.id")];
    for (let i = 0; i < 4; i++) {
      await key("Tab", "Tab", 9);
      order.push(await evaluate("document.activeElement.id"));
    }
    assert.deepEqual(order, ["mc-v2-assign-language", "mc-v2-assign-image", "mc-v2-add-channel-image",
      "mc-v2-assign-video", "mc-v2-add-channel-video"], "Tab order " + JSON.stringify(order));
    await evaluate("document.getElementById('mc-v2-add-channel-image').focus()");
    await key("Enter", "Enter", 13, "\r");
    await sleep(300);
    const afterEnter = await evaluate("document.activeElement.id");
    assert.equal(afterEnter, "mc-v2-provider", "Enter on add-channel must focus the provider select");
    const keyboard = {tabOrder: order, enterOnAddChannelFocuses: afterEnter};
    const report = path.join(dir, "browser-evidence.json");
    fs.writeFileSync(report, JSON.stringify({origin: origin.origin, browser: path.basename(exe), keyboard, runs}, null, 2));
    pass("browser evidence", runs.length + " renders (360/768/1280 x light/dark+reduced motion), keyboard order + Enter -> " + report);
  } finally {
    try { ws?.close(); } catch {}
    chrome.kill();
    await sleep(500);
    try { fs.rmSync(userDir, {recursive: true, force: true}); } catch {}
  }
}

async function main() {
  let stand, server, profile;
  try {
    stand = startStandIn();
    const standOrigin = await stand.ready;
    profile = isolation.createProfile(plan, crypto.randomBytes(5).toString("hex"));
    const port = plan.options.port || await isolation.freePort(registry);
    server = isolation.startServer({python: plan.python, profile: profile.dir, port, registry, customer: {catalogFixture: standOrigin}});
    const origin = await server.ready;
    const ok = async (method, pathname, body) => {
      const res = await call(origin, method, pathname, body);
      assert([200, 202].includes(res.status), method + " " + pathname + " -> " + res.status + " " + JSON.stringify(res.json?.error || null));
      return res;
    };
    const session = (await ok("GET", "/api/session")).json;
    assert.equal(session.model_workspace_customer, true, "customer mode required");
    assert.equal(session.model_workspace_catalog_fixture, true, "catalogue fixture required (no key, no window)");
    pass("customer workbench", origin.origin + " · stand-in " + standOrigin + " · profile " + path.basename(profile.dir));

    let snap = (await ok("POST", "/api/model-workspace/open", {provider: "bailian", method: "personal-token-plan", label: "Token Plan QA"})).json;
    let account = snap.accounts.find(item => item.provider === "bailian" && item.method === "personal-token-plan");
    assert(account, "Token Plan account not created");
    // The fixture child reports "ready" on its own; no window opens and nothing is typed.
    for (let i = 0; i < 75 && account.credential === "pending"; i++) {
      await sleep(200);
      account = (await ok("GET", "/api/model-workspace")).json.accounts.find(item => item.id === account.id);
    }
    assert.equal(account.credential, "ready", "fixture credential " + account.credential + " code " + account.code);
    assert.notEqual(account.window_state, "visible", "no window may be shown");
    snap = (await ok("POST", "/api/model-workspace/catalog", {account_id: account.id})).json;
    for (let i = 0; i < 75 && snap.accounts.find(item => item.id === account.id).catalog_state === "loading"; i++) {
      await sleep(200);
      snap = (await ok("GET", "/api/model-workspace")).json;
    }
    account = snap.accounts.find(item => item.id === account.id);
    assert.equal(account.catalog_state, "listed", "catalog_state " + account.catalog_state + " code " + account.code);
    pass("token plan catalogue listed", account.models.length + " models · window_state " + account.window_state);

    const counts = Object.fromEntries(Object.keys(EXPECTED).map(p => [p, (account.models_by_purpose?.[p] || []).length]));
    assert.deepEqual(counts, EXPECTED, "models_by_purpose " + JSON.stringify(counts));
    for (const p of ["image", "video"]) assert.deepEqual(account.generation_capabilities?.[p], {supported: false, reason: REASON}, p);
    pass("api contract", JSON.stringify(counts) + " · image/video supported=false with reason");

    const file = fs.readFileSync(path.join(WEB, "workspace-design.js"), "utf8");
    const choices = shippedChoices(file);
    const language = choices(account, "language");
    assert.equal(language.models.length, 6);
    assert.equal(language.disabled, false);
    assert(language.models.some(model => !ORIGINAL_FOUR.has(model.id)), "language list must go beyond the original four");
    const media = {};
    for (const p of ["image", "video"]) {
      const choice = choices(account, p);
      assert.equal(choice.models.length, 2, p + " count");
      assert.equal(choice.disabled, true, p + " options must be disabled");
      assert.equal(choice.reason, REASON, p + " reason");
      media[p] = choice.models.map(model => model.id);
    }
    pass("dropdown logic", "language " + language.models.map(m => m.id).join(",") + " selectable · image " + media.image.join(",") +
      " disabled · video " + media.video.join(",") + " disabled · reason shown");

    const page = (await ok("GET", "/")).text;
    for (const p of ["image", "video"]) {
      assert(page.includes('<select id="mc-v2-assign-' + p + '" aria-describedby="mc-v2-note-' + p + ' mc-v2-support-' + p + '">'), p + " select wiring");
      assert(page.includes('<p id="mc-v2-support-' + p + '" class="notice" role="status" hidden></p>'), p + " notice slot");
      assert(page.includes('id="mc-v2-add-channel-' + p + '"'), p + " add-channel button");
    }
    const src = /<script[^>]+src="([^"]*workspace-design\.js[^"]*)"/.exec(page);
    assert(src, "workspace-design.js script tag");
    const served = (await ok("GET", new URL(src[1], origin).pathname)).text;
    assert.equal(served, file, "served workspace-design.js differs from the file");
    assert(served.includes("token_plan_media_unsupported: \"" + REASON + "\""), "refusal code mapped to the reason");
    pass("served page", "notice slots + aria-describedby + add-channel button; script identical; refusal mapped");

    const extra = account.models_by_purpose.language.find(id => !ORIGINAL_FOUR.has(id));
    snap = (await ok("POST", "/api/model-workspace/assign", {account_id: account.id, purpose: "language", model_id: extra})).json;
    assert.equal(snap.assignments.language?.model_id, extra);
    pass("assign language outside the original four", extra);

    for (const p of ["image", "video"]) {
      for (const [action, model] of [["assign", account.models_by_purpose[p][0]], ["manual", "qa-manual-" + p]]) {
        const res = await call(origin, "POST", "/api/model-workspace/" + action, {account_id: account.id, purpose: p, model_id: model});
        assert.equal(res.status, 400, action + " " + p + " status");
        assert.equal(res.json?.error?.code, "token_plan_media_unsupported", action + " " + p + " code");
        assert.equal(res.json?.error?.message, REASON, action + " " + p + " message");
      }
    }
    pass("media assign/manual refused", "HTTP 400 token_plan_media_unsupported with the reason (4 requests)");

    // invalid_model_id (provider_model_workspace.py:129-131 usable_id, :941-942 refusal; MODEL_ID from
    // provider_inference_wire.py:20; KEY_LIKE from provider_model_workspace.py:60). Dummy strings only, never a real key.
    // Each refusal must leave the persisted provider-model-assignment.json byte-unchanged.
    const stateFile = path.join(profile.dir, "provider-model-assignment.json");
    assert(fs.existsSync(stateFile), "persisted workspace snapshot missing: " + stateFile);
    const TOKEN_PLAN_MODEL_ID = /^[A-Za-z0-9][A-Za-z0-9_.:\/-]{0,199}$/;
    const INVALID_BRANCHES = [
      ["syntax", ["bad model", "-bad-start"], id => !TOKEN_PLAN_MODEL_ID.test(id)],
      ["url", ["https://example.invalid/qa-model"], id => TOKEN_PLAN_MODEL_ID.test(id) && id.includes("://")],
      ["key-like", ["sk-qadummy00000000"], id => TOKEN_PLAN_MODEL_ID.test(id) && !id.includes("://")],
    ];
    for (const action of ["manual", "assign"]) {
      for (const [branch, ids, reaches] of INVALID_BRANCHES) {
        for (const id of ids) {
          assert(reaches(id), branch + " input " + JSON.stringify(id) + " does not isolate its usable_id branch");
          const before = fs.readFileSync(stateFile);
          const res = await call(origin, "POST", "/api/model-workspace/" + action, {account_id: account.id, purpose: "language", model_id: id});
          const tag = action + " " + branch + " " + JSON.stringify(id);
          assert.equal(res.status, 400, tag + " status");
          assert.equal(res.json?.error?.code, "invalid_model_id", tag + " code");
          assert.equal(res.json?.error?.message, "请填写准确模型 ID，勿填写地址或密钥。", tag + " message");
          assert(fs.readFileSync(stateFile).equals(before), tag + " changed the persisted workspace snapshot");
        }
        pass("invalid_model_id " + action + " " + branch, ids.length + " refusal(s) · HTTP 400 · exact message · snapshot byte-unchanged");
      }
    }

    if (evidenceDir) await browserEvidence(origin, evidenceDir);
  } finally {
    if (server) await isolation.stopServer(server);
    if (stand) await isolation.stopServer(stand);
    if (profile) isolation.removeProfile(profile);
  }
}

main().then(() => {
  console.log("TOKENPLAN-DROPDOWNS " + JSON.stringify({passed: passed.length, failed: 0}));
}, error => {
  console.error("FAIL " + (error && error.message || error));
  console.log("TOKENPLAN-DROPDOWNS " + JSON.stringify({passed: passed.length, failed: 1}));
  process.exit(1);
});
