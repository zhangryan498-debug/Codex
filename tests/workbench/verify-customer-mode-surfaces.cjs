"use strict";

// F1/F2/F3 check (A1.1 findings). Starts two throwaway workbenches through the F4 guard:
//  - customer mode on a fresh bava-tokenplan-new-test-customer-qa-* profile (loopback catalogue stand-in):
//    no sample buttons, sample-load request refused, profile byte-for-byte unchanged, no preview wording;
//  - preview mode on a fresh bava-tokenplan-new-test-design-qa-* profile: samples and preview wording kept.
// Both: GET /favicon.ico is not a 404. Node built-ins and project Python only. Never touches 8788.

const assert = require("node:assert/strict");
const {spawn} = require("node:child_process");
const crypto = require("node:crypto");
const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const isolation = require("./qa-isolation.cjs");
const standIn = require("./customer-stand-in.cjs");

let plan;
let previewPlan;
try {
  const argv = process.argv.slice(2);
  if (argv.length) throw new isolation.IsolationRefused("usage", "This script takes no options; it picks its own profiles and ports.");
  plan = isolation.refuseUnsafe([], undefined, {profileKind: "customer"});
  previewPlan = isolation.refuseUnsafe([], undefined, {profileKind: "preview"});
  plan.python = isolation.requireServerInputs();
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
