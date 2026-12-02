"use strict";

// Token Plan model dropdowns (fix/tokenplan-model-dropdowns). Node built-ins and project Python only; no browser.
// Starts the loopback catalogue stand-in and a throwaway customer-mode workbench through the F4 guard (fresh
// bava-tokenplan-new-test-customer-qa-* profile; reserved ports such as 8788 are refused), connects
// bailian / personal-token-plan, fetches the catalogue, then checks:
//  - API contract: models_by_purpose 6/2/2, generation_capabilities image/video unsupported with the reason;
//  - the shipped dropdown logic (the v2-purpose-choices block of web/workspace-design.js, evaluated as is):
//    Language 6 selectable, Image 2 and Video 2 disabled, each with the reason;
//  - the served page has the notice slots (role=status) wired to the selects with aria-describedby, and the served
//    script is byte-identical to the file and maps token_plan_media_unsupported to the reason;
//  - assigning a language model outside the original four succeeds; image/video assign and manual entry are
//    refused with HTTP 400 token_plan_media_unsupported and the same reason.
// Usage: node tests/workbench/verify-tokenplan-dropdowns.cjs [--port 8790] [--stand-in-port 8791]

const assert = require("node:assert/strict");
const {spawn} = require("node:child_process");
const crypto = require("node:crypto");
const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const isolation = require("./qa-isolation.cjs");
const standIn = require("./customer-stand-in.cjs");

const WEB = path.join(__dirname, "..", "..", "tools", "dt-client-poster-mvp", "web");
const REASON = "百炼 Token Plan 兼容端点不支持图片或视频生成。请使用单独的 DashScope API Key 或其他支持图片、视频生成的渠道。";
const EXPECTED = {language: 6, image: 2, video: 2};
const ORIGINAL_FOUR = new Set(["qwen3.8-max", "qwen3.8-flash", "qwen3.7-max", "qwen3.7-plus"]);

const raw = process.argv.slice(2);
const at = raw.indexOf("--stand-in-port");
const standInPort = at >= 0 ? Number(raw[at + 1]) : 0;
const argv = at >= 0 ? raw.filter((_, index) => index !== at && index !== at + 1) : raw;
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
    pass("customer workbench", origin.origin + " · stand-in " + standOrigin + " · profile " + path.basename(profile.dir));

    let snap = (await ok("POST", "/api/model-workspace/open", {provider: "bailian", method: "personal-token-plan", label: "Token Plan QA"})).json;
    let account = snap.accounts.find(item => item.provider === "bailian" && item.method === "personal-token-plan");
    assert(account, "Token Plan account not created");
    snap = (await ok("POST", "/api/model-workspace/catalog", {account_id: account.id})).json;
    for (let i = 0; i < 75 && snap.accounts.find(item => item.id === account.id).catalog_state === "loading"; i++) {
      await sleep(200);
      snap = (await ok("GET", "/api/model-workspace")).json;
    }
    account = snap.accounts.find(item => item.id === account.id);
    assert.equal(account.catalog_state, "listed", "catalog_state " + account.catalog_state + " code " + account.code);
    pass("token plan catalogue listed", account.models.length + " models");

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
    pass("dropdown logic", "language 6 selectable · image " + media.image.join(",") + " disabled · video " + media.video.join(",") + " disabled · reason shown");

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
