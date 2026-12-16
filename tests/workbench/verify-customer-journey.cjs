"use strict";

// A1 (Unified Draft v2): full ordinary customer journey on a throwaway copy, Node built-ins only.
// The server runs in customer mode (--customer-model-workspace) against the loopback stand-in
// model (customer-stand-in.cjs): connect model -> saved product task -> start through
// POST /api/tasks/{id}/ordinary-visual-chain -> confirm -> produce -> download -> cold reopen,
// plus five refused requests. Uses the F4 guard: free non-reserved port, fresh
// bava-tokenplan-new-test-customer-qa-* profile, both torn down at the end. Never touches 8788.
// --force-preview-boot: negative check; boots a preview-mode server and must FAIL the customer assertion.

const assert = require("node:assert/strict");
const {spawn} = require("node:child_process");
const crypto = require("node:crypto");
const fs = require("node:fs");
const http = require("node:http");
const os = require("node:os");
const path = require("node:path");
const zlib = require("node:zlib");
const isolation = require("./qa-isolation.cjs");
const standIn = require("./customer-stand-in.cjs");

const argv = process.argv.slice(2);
const forcePreview = argv.includes("--force-preview-boot");
const profileKind = forcePreview ? "preview" : "customer";
let plan;
try {
  plan = isolation.refuseUnsafe(argv.filter(arg => arg !== "--force-preview-boot"), undefined, {profileKind});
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
const proof = {scope: "throwaway_profile_customer_mode_local_stand_in_model_only", mode: profileKind,
  client_requests_outside_origin: null, real_customer_acceptance: false, pass: false, steps: [], refusals: [],
  supplementary_refusals: [], requests: []};
let origin = null;
const throwawayOrigins = new Set();
let server = null;
let profile = null;
let stand = null;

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
function call(method, pathname, body, {originHeader} = {}) {
  assert(origin, "No QA server is running");
  const target = new URL(pathname, origin);
  assert.equal(target.origin, origin.origin, "Only the throwaway origin may be called");
  assert(!registry.reservedPorts.includes(Number(target.port)), "Reserved port in request");
  const data = body === undefined ? null : Buffer.from(JSON.stringify(body));
  const headers = {};
  // Like the page: Origin equals "http://" + Host (server.py ordinary-visual-chain check).
  if (data) Object.assign(headers, {"Content-Type": "application/json", "X-DT-Local": "1",
    "Origin": originHeader || origin.origin, "Content-Length": String(data.length)});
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
async function refused(list, kind, method, pathname, body, status, code, options) {
  const res = await call(method, pathname, body, options);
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

// Loopback stand-in model on its own free, non-reserved port; killed in teardown.
function startStandIn(modes) {
  const child = spawn(process.execPath, [path.join(__dirname, "customer-stand-in.cjs"), "0", modes.join(",")],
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

// Customer-mode assertion. A preview-mode boot must fail it (--force-preview-boot).
function assertCustomer(session) {
  proof.session_flags = {model_workspace_customer: session.model_workspace_customer,
    ordinary_visual_chain: session.ordinary_visual_chain, model_workspace_preview: session.model_workspace_preview,
    model_workspace_catalog_fixture: session.model_workspace_catalog_fixture};
  assert.equal(session.model_workspace_customer, true, "Customer mode required: model_workspace_customer=" +
    session.model_workspace_customer + " ordinary_visual_chain=" + session.ordinary_visual_chain);
  assert.equal(session.ordinary_visual_chain, true, "Customer mode required: ordinary_visual_chain=" + session.ordinary_visual_chain);
  assert.equal(session.model_workspace_preview, false, "Preview model workspace must be off in customer mode");
}

async function boot(port) {
  const customer = forcePreview ? null : {catalogFixture: proof.stand_in.origin};
  server = isolation.startServer({python: plan.python, profile: profile.dir, port, registry, customer});
  origin = await server.ready;
  throwawayOrigins.add(origin.origin);
  const session = (await ok("GET", "/api/session")).json;
  assert.equal(session.profile, profile.name, "The QA server is not using this run's profile");
  assert(session.profile.startsWith(isolation.qaPrefixFor(registry, profileKind)), "Fresh QA profile required");
  assertCustomer(session);
  return session;
}

async function waitWorkspace(label, predicate, seconds = 30) {
  const deadline = Date.now() + seconds * 1000;
  let last;
  while (Date.now() < deadline) {
    last = (await ok("GET", "/api/model-workspace")).json;
    const found = predicate(last);
    if (found) return found;
    await new Promise(resolve => setTimeout(resolve, 300));
  }
  throw new Error(label + " not reached within " + seconds + " s");
}

const PRODUCT_IMAGE = {name: "synthetic-product.png", data: syntheticPng(0).toString("base64")};
async function savedTask(ref) {
  const {opening} = standIn;
  const created = (await ok("POST", "/api/tasks/poster", {
    site: "CN", title: opening.product, facts: opening.facts.join("\n"), request_id: crypto.randomUUID(),
    image: PRODUCT_IMAGE, product_ref: ref,
    detail: Object.fromEntries(Object.entries(opening.detail_facts).map(([key, fact]) => [key, {fact, image: "original"}])),
  })).json.task;
  assert.match(created.id, /^[a-f0-9]{32}$/);
  assert.equal(created.versions.length, 0);
  const saved = await task(created.id);
  assert.equal(saved.token_plan_acceptance.detail.ready, true, "Detail evidence not complete");
  assert.equal(saved.token_plan_acceptance.can_start, true, "Task cannot start");
  const binding = (await ok("GET", "/api/tasks/" + created.id + "/provider-operations")).json;
  assert(Number.isInteger(binding.version) && typeof binding.revision === "string", "No task binding");
  return {id: created.id, version: binding.version, revision: binding.revision};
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
  proof.isolation = {profile: profile.name, mode: profileKind, reserved_ports: registry.reservedPorts};
  if (plan.options.mode === "plan") {
    proof.isolation.port = plan.options.port || await isolation.freePort(registry);
    proof.pass = true;
    return;
  }
  const port = plan.options.port || await isolation.freePort(registry);
  if (forcePreview) {
    // Negative check: a preview-mode boot must not pass as the customer workspace.
    proof.negative_check = "preview_boot_must_fail_customer_assertion";
    await boot(port);
    throw new Error("Preview boot passed the customer assertion");
  }
  // Session 1 replies with model tool calls; session 2 replies with plain text only (no tool call).
  stand = startStandIn(["success", "no-tool"]);
  proof.stand_in = {origin: await stand.ready, source: "tests/workbench/customer-stand-in.cjs", modes: ["success", "no-tool"]};
  await boot(port);
  proof.isolation.port = Number(origin.port);
  const initial = (await ok("GET", "/api/model-workspace")).json;
  assert.equal(initial.fixture, true, "Customer model workspace is not on the loopback stand-in");
  for (const purpose of ["language", "image", "video"]) assert(!initial.assignments[purpose], "QA profile is not fresh");
  step("1 throwaway customer-mode server", {port: Number(origin.port), profile: profile.name, ...proof.session_flags});

  // 1. Connect the loopback stand-in account, list its catalogue, assign qwen-plus to language.
  const label = "QA A1 " + runTag;
  await ok("POST", "/api/model-workspace/open", {provider: "bailian", method: "workspace-payg", workspace_id: "llm-a1-qa", label});
  const account = (await waitWorkspace("stand-in account ready",
    ws => ws.accounts.find(row => row.label === label && row.credential === "ready"))).id;
  await ok("POST", "/api/model-workspace/catalog", {account_id: account});
  await waitWorkspace("stand-in catalogue listed",
    ws => ws.accounts.find(row => row.id === account && row.catalog_state === "listed" && row.models.some(m => m.id === "qwen-plus")));
  await ok("POST", "/api/model-workspace/assign", {account_id: account, purpose: "language", model_id: "qwen-plus"});
  const chosen = await waitWorkspace("language assignment",
    ws => ws.assignments.language?.account_id === account && ws.assignments.language?.model_id === "qwen-plus" &&
      ws.assignments.language.execution === "provider_fixture_ready" && ws.assignments.language);
  step("2 connect stand-in model", {provider: "bailian", method: "workspace-payg", model: chosen.model_id,
    execution: chosen.execution, stand_in: true});

  // 2. Saved product task.
  const main = await savedTask("QA-A1-" + runTag);
  const taskId = main.id;
  const base = "/api/tasks/" + taskId;
  const chain = base + "/ordinary-visual-chain";
  assert((await ok("GET", "/api/tasks")).json.tasks.some(item => item.id === taskId), "Task missing from list");
  step("3 saved product task", {versions: 0, task_version: main.version});

  // Refusals before the start. Nothing may be produced.
  const consent = {approved: true, account_id: account, model_id: "qwen-plus", task_version: main.version, revision: main.revision};
  await refused(proof.refusals, "old Token Plan entry (/token-plan-foreground)", "POST", base + "/token-plan-foreground",
    {start: true}, 403, "token_plan_direct_disabled");
  await refused(proof.supplementary_refusals, "start without consent (approved=false)", "POST", chain,
    {...consent, approved: false}, 400, "visual_chain_explicit_only");
  await refused(proof.supplementary_refusals, "start bound to a stale task version", "POST", chain,
    {...consent, task_version: main.version + 1}, 409, "task_changed");
  await refused(proof.supplementary_refusals, "start with Origin different from Host", "POST", chain,
    consent, 403, "invalid_origin", {originHeader: "http://127.0.0.1:1"});
  await refused(proof.supplementary_refusals, "old direct settings entry", "POST", "/api/settings", {}, 403,
    "preview_model_path_blocked");
  assert.equal((await task(taskId)).versions.length, 0, "Output produced by a refused request");

  // 3. Start through the ordinary visual chain and wait for the review gate.
  const started = (await ok("POST", chain, consent, [202])).json.task;
  assert.equal(started.id, taskId);
  const review = await waitFor(taskId, "review gate",
    t => t.status === "awaiting_layout_review" && t.plan_gate?.plan_sha256 && t.plan_binding, 120);
  assert.deepEqual(review.confirmed_copy, {title: standIn.opening.facts[0], subtitle: standIn.opening.facts[1]});
  assert.equal(review.versions.length, 0, "Output produced before confirmation");
  assert.equal(review.agent_session?.transport, "ordinary_api_visual_chain");
  step("4 ordinary visual chain drafted via model tool calls; waiting for review",
    {route: "POST /api/tasks/<id>/ordinary-visual-chain", transport: review.agent_session.transport, versions: 0});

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
  assert.equal((await task(taskId)).versions.length, 0);

  // 4. Confirm and produce.
  await ok("POST", base + "/layout-review", approval(true));
  const produced = await waitFor(taskId, "production",
    t => t.token_plan_acceptance?.state === "completed" && t.versions?.length === 1, 240);
  assert.equal(produced.versions[0].version, 1);
  assert.equal(produced.token_plan_acceptance.real_acceptance_passed, false);
  assert.equal(produced.token_plan_acceptance.proof_scope, "ordinary_api_loopback");
  const mall = produced.token_plan_acceptance.mall_task_id;
  assert.match(mall, /^[a-f0-9]{32}$/);
  step("5 confirmed and produced", {version: 1, proof_scope: produced.token_plan_acceptance.proof_scope});

  // 5. Download; check task and version binding.
  const before = await downloads(taskId, mall);
  proof.download = {task_matches: true, version: 1, psd_name_bound_to_v1: true, before: hashes(before)};
  step("6 download matches task and version", {receipt_task_id_matches: true, receipt_version: 1});

  const stranger = crypto.randomBytes(16).toString("hex");
  await refused(proof.refusals, "wrong task", "GET", "/api/tasks/" + stranger + "/versions/1/psd", undefined, 404, "missing_task");
  await refused(proof.refusals, "wrong version", "GET", base + "/versions/2/psd", undefined, 404, "missing_version");
  await refused(proof.supplementary_refusals, "wrong task for package takeout", "GET",
    "/api/tasks/" + stranger + "/files/mall_main_bundle", undefined, 404, "missing_task");

  // No valid tool call: the stand-in answers session 2 with plain text. Production must stay blocked.
  const bare = await savedTask("QA-A1-NOTOOL-" + runTag);
  await ok("POST", "/api/tasks/" + bare.id + "/ordinary-visual-chain",
    {...consent, task_version: bare.version, revision: bare.revision}, [202]);
  const blocked = await waitFor(bare.id, "no-tool block", t => t.token_plan_acceptance?.state === "blocked", 120);
  // Blocked for the right cause only: a fixture mismatch or chain error must not pass as "no tool call".
  assert.equal(blocked.token_plan_acceptance.reason, "model_did_not_call_tool",
    "No-tool task blocked for another reason: " + JSON.stringify(blocked.token_plan_acceptance.reason));
  assert.equal(blocked.versions.length, 0, "No-tool reply produced a version");
  assert(!blocked.token_plan_acceptance.mall_task_id, "No-tool reply produced Mall output");
  assert(!blocked.confirmed_copy, "No-tool reply produced copy");
  const noTool = await refused(proof.refusals, "no valid tool call (stand-in replied without a tool call)", "GET",
    "/api/tasks/" + bare.id + "/versions/1/psd", undefined, 404, "missing_version");
  noTool.task_state = "blocked";
  noTool.blocked_reason = blocked.token_plan_acceptance.reason ?? null;
  console.log("PASS no-tool production blocked | state blocked, reason " + JSON.stringify(noTool.blocked_reason) + ", versions 0");

  // 6. Cold reopen: kill the server, start a new one on the same profile and port.
  const pick = ws => ({account_id: ws.assignments.language?.account_id, model_id: ws.assignments.language?.model_id});
  const assignments = pick((await ok("GET", "/api/model-workspace")).json);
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
  assert.deepEqual(pick((await ok("GET", "/api/model-workspace")).json), assignments);
  const after = await downloads(taskId, mall);
  assert.deepEqual(hashes(after), proof.download.before, "Cold-reopen downloads differ");
  proof.cold_reopen = {server_killed_and_restarted: true, same_profile: true, port: reopenPort, after: hashes(after),
    hash_parity: true, customer_mode_after_reopen: proof.session_flags};
  step("7 cold reopen hash parity", {files: Object.keys(after).length});
  await refused(proof.supplementary_refusals, "wrong version after cold reopen", "GET", base + "/versions/2/psd",
    undefined, 404, "missing_version");
  assert.equal((await task(bare.id)).versions.length, 0, "No-tool task gained a version after reopen");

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
  const standInStopped = await isolation.stopServer(stand);
  let removed = false;
  try { removed = isolation.removeProfile(profile); } catch (error) { proof.teardownError = String(error.message); }
  if (proof.isolation) proof.isolation.teardown = {server_stopped: stopped, stand_in_stopped: standInStopped, profile_removed: removed};
  if (profile && (!stopped || !standInStopped || !removed)) proof.pass = false;
  proof.client_requests_outside_origin = proof.requests.filter(line => {
    try { return !throwawayOrigins.has(new URL(line).origin); } catch { return true; }
  }).length;
  fs.writeFileSync(path.join(out, "verification.json"), JSON.stringify(proof, null, 2) + "\n", {flag: "wx"});
  if (proof.isolation) console.log("QA-ISOLATION " + JSON.stringify(proof.isolation));
  if (plan.options.mode !== "plan" && !forcePreview) {
    console.log("A1-REFUSALS " + proof.refusals.filter(item => item.status >= 400).length + "/5");
  }
  console.log(path.join(out, "verification.json") + (proof.pass ? " PASS" : " FAIL"));
  process.exitCode = proof.pass ? 0 : 1;
});
