"use strict";

// A1 (Unified Draft v2): full customer journey on a throwaway copy, Node built-ins only.
// connect stand-in model -> saved product task -> confirm -> produce -> download -> cold reopen,
// plus five refused requests. Uses the F4 guard: free non-reserved port, fresh
// bava-tokenplan-new-test-design-qa-* profile, both torn down at the end. Never touches 8788.

const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const fs = require("node:fs");
const http = require("node:http");
const os = require("node:os");
const path = require("node:path");
const zlib = require("node:zlib");
const isolation = require("./qa-isolation.cjs");

let plan;
try {
  plan = isolation.refuseUnsafe(process.argv.slice(2));
  if (plan.options.mode === "isolation") throw new isolation.IsolationRefused("usage", "--isolation-only is not used by this script.");
  if (plan.options.mode !== "plan") plan.python = isolation.requireServerInputs();
} catch (error) {
  if (!(error instanceof isolation.IsolationRefused)) throw error;
  console.error("REFUSED " + error.code + ": " + error.message);
  process.exit(2);
}
// ---- Nothing above this line writes. ----

const registry = plan.registry;
const runTag = crypto.randomBytes(5).toString("hex");
const out = fs.mkdtempSync(path.join(os.tmpdir(), "dt-a1-journey-"));
const sha = bytes => crypto.createHash("sha256").update(bytes).digest("hex");
const mask = text => text.replace(/[a-f0-9]{32}/g, "<id>");
// Counts only requests this script sends; the server's own outbound traffic is not measured here.
const proof = {scope: "throwaway_profile_local_stand_in_model_only", client_requests_outside_origin: null,
  real_customer_acceptance: false, pass: false, steps: [], refusals: [], supplementary_refusals: [], requests: []};
let origin = null;
const throwawayOrigins = new Set();
let server = null;
let profile = null;

function step(name, detail) {
  proof.steps.push({step: name, ...detail});
  console.log("PASS " + name + (detail && Object.keys(detail).length ? " | " + JSON.stringify(detail) : ""));
}

// ---- Synthetic PNG without pngjs ----
const CRC_TABLE = (() => {
  const table = new Uint32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    table[n] = c >>> 0;
  }
  return table;
})();
function crc32(buffer) {
  let c = 0xffffffff;
  for (const byte of buffer) c = CRC_TABLE[(c ^ byte) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}
function pngChunk(type, data) {
  const length = Buffer.alloc(4);
  length.writeUInt32BE(data.length);
  const body = Buffer.concat([Buffer.from(type, "ascii"), data]);
  const crc = Buffer.alloc(4);
  crc.writeUInt32BE(crc32(body));
  return Buffer.concat([length, body, crc]);
}
function syntheticPng(variant) {
  const width = 360, height = 360, stride = width * 4 + 1;
  const raw = Buffer.alloc(stride * height);
  for (let y = 0; y < height; y++) {
    raw[y * stride] = 0;
    for (let x = 0; x < width; x++) {
      const offset = y * stride + 1 + x * 4;
      const object = x > 84 && x < 275 && y > 120 && y < 236;
      raw[offset] = object ? 35 + 14 * variant : 229;
      raw[offset + 1] = object ? 96 + Math.floor(y / 8) : 240;
      raw[offset + 2] = object ? 175 - 17 * variant : 236;
      raw[offset + 3] = 255;
    }
  }
  const header = Buffer.alloc(13);
  header.writeUInt32BE(width, 0);
  header.writeUInt32BE(height, 4);
  header.set([8, 6, 0, 0, 0], 8);
  return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), pngChunk("IHDR", header),
    pngChunk("IDAT", zlib.deflateSync(raw)), pngChunk("IEND", Buffer.alloc(0))]);
}

// ---- Loopback-only HTTP client that behaves like the workbench page ----
function call(method, pathname, body) {
  assert(origin, "No QA server is running");
  const target = new URL(pathname, origin);
  assert.equal(target.origin, origin.origin, "Only the throwaway origin may be called");
  assert(!registry.reservedPorts.includes(Number(target.port)), "Reserved port in request");
  const data = body === undefined ? null : Buffer.from(JSON.stringify(body));
  const headers = {};
  if (data) Object.assign(headers, {"Content-Type": "application/json", "X-DT-Local": "1", "Origin": origin.origin,
    "Content-Length": String(data.length)});
  proof.requests.push(mask(target.origin + target.pathname));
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
        resolve({status: res.statusCode, headers: res.headers, buffer, json});
      });
    });
    request.on("timeout", () => request.destroy(new Error(method + " " + pathname + " timed out")));
    request.on("error", reject);
    if (data) request.write(data);
    request.end();
  });
}
async function ok(method, pathname, body, expected = [200, 202]) {
  const res = await call(method, pathname, body);
  assert(expected.includes(res.status), method + " " + mask(pathname) + " returned " + res.status + " " +
    JSON.stringify(res.json?.error || null));
  return res;
}
async function refused(list, kind, method, pathname, body, status, code) {
  const res = await call(method, pathname, body);
  const got = {kind, request: method + " " + mask(pathname), status: res.status, code: res.json?.error?.code ?? null};
  list.push(got);
  assert.equal(res.status, status, kind + ": expected HTTP " + status + ", got " + JSON.stringify(got));
  assert.equal(got.code, code, kind + ": expected " + code + ", got " + JSON.stringify(got));
  console.log("PASS refused " + kind + " | HTTP " + got.status + " " + got.code);
  return got;
}
async function task(id) {
  return (await ok("GET", "/api/tasks/" + id)).json.task;
}
async function waitFor(id, label, predicate, seconds) {
  const deadline = Date.now() + seconds * 1000;
  let last;
  while (Date.now() < deadline) {
    last = await task(id);
    if (predicate(last)) return last;
    await new Promise(resolve => setTimeout(resolve, 750));
  }
  throw new Error(label + " not reached within " + seconds + " s; status=" + last?.status + " message=" + last?.message);
}
function attachmentName(res) {
  return /filename="([^"]+)"/.exec(res.headers["content-disposition"] || "")?.[1] || null;
}

async function boot(port) {
  server = isolation.startServer({python: plan.python, profile: profile.dir, port, registry});
  origin = await server.ready;
  throwawayOrigins.add(origin.origin);
  const session = (await ok("GET", "/api/session")).json;
  assert.equal(session.profile, profile.name, "The QA server is not using this run's profile");
  assert(session.profile.startsWith(registry.qaPrefix) && session.model_workspace_preview, "Fresh QA preview profile required");
  return session;
}

async function downloads(taskId, mall) {
  const files = {};
  for (const kind of ["png", "psd"]) {
    const res = await ok("GET", "/api/tasks/" + taskId + "/versions/1/" + kind + "?download=1", undefined, [200]);
    files[kind] = {bytes: res.buffer, name: attachmentName(res)};
  }
  for (const kind of ["mall_main_bundle", "mall_detail_bundle", "mall_combined_receipt"]) {
    const res = await ok("GET", "/api/tasks/" + mall + "/files/" + kind + "?download=1", undefined, [200]);
    assert(res.buffer.length > 0, "Empty takeout " + kind);
    files[kind] = {bytes: res.buffer, name: attachmentName(res)};
  }
  assert.equal(files.psd.bytes.subarray(0, 4).toString(), "8BPS", "PSD signature");
  assert.equal(files.png.bytes.readUInt32BE(16), 720);
  assert.equal(files.png.bytes.readUInt32BE(20), 880);
  for (const kind of ["mall_main_bundle", "mall_detail_bundle"]) assert.equal(files[kind].bytes.subarray(0, 2).toString(), "PK");
  const receipt = JSON.parse(files.mall_combined_receipt.bytes.toString("utf8"));
  assert.equal(receipt.binding.task_id, taskId, "Receipt task id does not match the task");
  assert.equal(receipt.binding.version, 1, "Receipt version does not match the task version");
  assert.equal(receipt.mall_task_id, mall);
  assert.equal(receipt.archive_sha256.main, sha(files.mall_main_bundle.bytes));
  assert.equal(receipt.archive_sha256.detail, sha(files.mall_detail_bundle.bytes));
  assert.equal(receipt.publish_authorized, false);
  assert.match(files.psd.name || "", /-v1-/, "PSD download name is not bound to v1");
  return files;
}
const hashes = files => Object.fromEntries(Object.entries(files).map(([kind, value]) => [kind, sha(value.bytes)]));

(async () => {
  profile = isolation.createProfile(plan, runTag);
  proof.isolation = {profile: profile.name, reserved_ports: registry.reservedPorts};
  if (plan.options.mode === "plan") {
    proof.isolation.port = plan.options.port || await isolation.freePort(registry);
    proof.pass = true;
    return;
  }
  const port = plan.options.port || await isolation.freePort(registry);
  await boot(port);
  proof.isolation.port = Number(origin.port);
  const initial = (await ok("GET", "/api/model-workspace")).json;
  assert.equal(initial.prototype, true);
  assert.deepEqual(initial.assignments, {language: null, image: null, video: null}, "QA profile is not fresh");
  step("1 throwaway server", {port: Number(origin.port), profile: profile.name});

  // 1. Connect the local stand-in model and assign it to language.
  const label = "QA " + runTag + " language";
  const connected = (await ok("POST", "/api/model-workspace/connect",
    {provider: "bailian", plan: "token-personal", workspace: "", label, key: "demo-local-ok"})).json;
  assert.equal(connected.prototype, true);
  assert(!JSON.stringify(connected).includes("demo-local-ok"), "Stand-in credential echoed back");
  const account = connected.accounts.find(item => item.label === label);
  assert(account, "Connect did not save the stand-in account");
  const assigned = (await ok("POST", "/api/model-workspace/assign",
    {purpose: "language", account_id: account.id, model_id: "qwen3.8-max"})).json;
  assert.deepEqual(assigned.assignments.language, {account_id: account.id, model_id: "qwen3.8-max"});
  step("2 connect stand-in model", {provider: "bailian", plan: "token-personal", model: "qwen3.8-max", stand_in: true});

  // 2. Saved product task.
  const data = buffer => buffer.toString("base64");
  const title = "合成夹具 " + runTag;
  const created = (await ok("POST", "/api/tasks/poster", {
    site: "CN", title, facts: "硅胶夹具\n圆角夹口", request_id: crypto.randomUUID(),
    image: {name: "synthetic-product.png", data: data(syntheticPng(0))}, product_ref: "QA-" + runTag,
    detail: {
      fit: {fact: "可夹圆杆", image: "original"},
      quality: {fact: "外层为硅胶", image: {name: "synthetic-structure.png", data: data(syntheticPng(1))}},
      spec: {fact: "长度十厘米", image: "original"},
      use: {fact: "捏住柄部压合", image: "original"},
    },
  })).json.task;
  const taskId = created.id;
  assert.match(taskId, /^[a-f0-9]{32}$/);
  const saved = await task(taskId);
  assert.equal(saved.token_plan_acceptance.detail.ready, true, "Detail evidence not complete");
  assert.equal(saved.token_plan_acceptance.can_start, true, "Task cannot start");
  assert((await ok("GET", "/api/tasks")).json.tasks.some(item => item.id === taskId), "Task missing from list");
  step("3 saved product task", {versions: saved.versions.length});

  // 3. Start the stand-in model session and wait for the review gate.
  await ok("POST", "/api/tasks/" + taskId + "/token-plan-foreground", {start: true});
  const review = await waitFor(taskId, "review gate",
    t => t.agent_session?.state === "waiting_for_review" && t.plan_gate?.plan_sha256 && t.plan_binding, 90);
  assert.equal(review.versions.length, 0, "Output produced before confirmation");
  step("4 model drafted layout via tool call; waiting for review", {versions: 0});

  // Refusals that need the review gate. The task must stay unproduced afterwards.
  const base = "/api/tasks/" + taskId;
  await refused(proof.refusals, "no valid tool call (layout not from the model session)", "POST", base + "/layout-plan",
    {elements: []}, 409, "foreground_layout_only");
  const approval = checked => ({binding: review.plan_binding, plan_sha256: review.plan_gate.plan_sha256,
    copy_checked: checked, asset_checked: checked, plan_checked: checked});
  await refused(proof.refusals, "not yet confirmed (review boxes unchecked)", "POST", base + "/layout-review",
    approval(false), 409, "invalid_poster_plan_evidence");
  await refused(proof.supplementary_refusals, "confirm bound to wrong task", "POST", base + "/layout-review",
    {...approval(true), binding: {...review.plan_binding, task_id: crypto.randomBytes(16).toString("hex")}}, 409,
    "invalid_poster_plan_evidence");
  await refused(proof.supplementary_refusals, "confirm bound to wrong version", "POST", base + "/layout-review",
    {...approval(true), binding: {...review.plan_binding, version: 2}}, 409, "invalid_poster_plan_evidence");
  await refused(proof.supplementary_refusals, "download before confirmation", "GET", base + "/versions/1/psd",
    undefined, 404, "missing_version");
  const still = await task(taskId);
  assert.equal(still.versions.length, 0);
  assert.equal(still.agent_session.state, "waiting_for_review");

  // 4. Confirm and produce.
  await ok("POST", base + "/layout-review", approval(true));
  const produced = await waitFor(taskId, "production",
    t => t.token_plan_acceptance?.state === "completed" && t.versions?.length === 1, 240);
  assert.equal(produced.versions[0].version, 1);
  assert.equal(produced.token_plan_acceptance.real_acceptance_passed, false);
  const mall = produced.token_plan_acceptance.mall_task_id;
  assert.match(mall, /^[a-f0-9]{32}$/);
  step("5 confirmed and produced", {version: 1});

  // 5. Download; check task and version binding.
  const before = await downloads(taskId, mall);
  proof.download = {task_matches: true, version: 1, psd_name_bound_to_v1: true, before: hashes(before)};
  step("6 download matches task and version", {receipt_task_id_matches: true, receipt_version: 1});

  // Remaining refusals.
  const stranger = crypto.randomBytes(16).toString("hex");
  await refused(proof.refusals, "wrong task", "GET", "/api/tasks/" + stranger + "/versions/1/psd", undefined, 404, "missing_task");
  await refused(proof.refusals, "wrong version", "GET", base + "/versions/2/psd", undefined, 404, "missing_version");
  await refused(proof.refusals, "old Token Plan entry (direct settings)", "POST", "/api/settings", {}, 403,
    "preview_model_path_blocked");
  await refused(proof.supplementary_refusals, "old Token Plan agent session", "POST", base + "/agent-session", {}, 403,
    "preview_model_path_blocked");
  await refused(proof.supplementary_refusals, "wrong task for package takeout", "GET",
    "/api/tasks/" + stranger + "/files/mall_main_bundle", undefined, 404, "missing_task");

  // 6. Cold reopen: kill the server, start a new one on the same profile and port.
  const assignments = (await ok("GET", "/api/model-workspace")).json.assignments;
  const reopenPort = Number(origin.port);
  assert(await isolation.stopServer(server), "QA server did not stop");
  server = null;
  origin = null;
  await boot(reopenPort);
  const reopened = await task(taskId);
  assert.equal(reopened.versions.length, 1);
  assert.equal(reopened.versions[0].version, 1);
  assert.equal(reopened.token_plan_acceptance.state, "completed");
  assert.equal(reopened.token_plan_acceptance.mall_task_id, mall);
  assert.deepEqual((await ok("GET", "/api/model-workspace")).json.assignments, assignments);
  const after = await downloads(taskId, mall);
  assert.deepEqual(hashes(after), proof.download.before, "Cold-reopen downloads differ");
  proof.cold_reopen = {server_killed_and_restarted: true, same_profile: true, port: reopenPort, after: hashes(after),
    hash_parity: true};
  step("7 cold reopen hash parity", {files: Object.keys(after).length});
  await refused(proof.supplementary_refusals, "wrong version after cold reopen", "GET", base + "/versions/2/psd",
    undefined, 404, "missing_version");

  for (const name of Object.keys(after)) fs.writeFileSync(path.join(out, name + (name === "psd" ? ".psd" : name === "png" ? ".png" :
    name.endsWith("bundle") ? ".zip" : ".json")), after[name].bytes, {flag: "wx"});
  assert.equal(proof.refusals.length, 5);
  proof.pass = true;
})().catch(error => {
  proof.error = String(error.stack || error).replace(/demo-local-(?:ok|empty|denied|failed)/g, "<fixture-scenario>");
  proof.pass = false;
  console.log("FAIL " + proof.error.split("\n")[0]);
}).finally(async () => {
  const stopped = await isolation.stopServer(server);
  let removed = false;
  try { removed = isolation.removeProfile(profile); } catch (error) { proof.teardownError = String(error.message); }
  if (proof.isolation) proof.isolation.teardown = {server_stopped: stopped, profile_removed: removed};
  if (profile && (!stopped || !removed)) proof.pass = false;
  proof.client_requests_outside_origin = proof.requests.filter(line => {
    try { return !throwawayOrigins.has(new URL(line).origin); } catch { return true; }
  }).length;
  fs.writeFileSync(path.join(out, "verification.json"), JSON.stringify(proof, null, 2) + "\n", {flag: "wx"});
  if (proof.isolation) console.log("QA-ISOLATION " + JSON.stringify(proof.isolation));
  if (plan.options.mode !== "plan") {
    console.log("A1-REFUSALS " + proof.refusals.filter(item => item.status >= 400).length + "/5");
  }
  console.log(path.join(out, "verification.json") + (proof.pass ? " PASS" : " FAIL"));
  process.exitCode = proof.pass ? 0 : 1;
});
