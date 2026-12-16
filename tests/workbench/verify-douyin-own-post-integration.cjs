"use strict";
// Integration layer: real server.py (--port 0, disposable ab-test-douyin-own-post-* profiles) + the
// frontend pure core from web/douyin-review.js. Synthetic fixture only; loopback only; no CLI, no QR to Douyin.
// Usage: node tests/workbench/verify-douyin-own-post-integration.cjs [python]
const {spawn} = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const assert = require("node:assert/strict");
const ROOT = path.resolve(__dirname, "..", "..");
const core = require(path.join(ROOT, "tools", "dt-client-poster-mvp", "web", "douyin-review.js"));
const PY = process.argv[2] || process.env.DT_WORKBENCH_PYTHON || "python";
const results = [];
const servers = new Set();

function startServer(profile, fixture) {
  const args = ["-B", "tools/dt-client-poster-mvp/server.py", "--project", ".", "--engine", "tools/dt-client-poster-mvp",
    "--profile", profile, "--port", "0", ...(fixture ? ["--douyin-own-post-fixture"] : ["--foreground-token-plan"])];
  const child = spawn(PY, args, {cwd: ROOT, stdio: ["ignore", "pipe", "pipe"], windowsHide: true});
  servers.add(child);
  return new Promise((resolve, reject) => {
    let log = "";
    const timer = setTimeout(() => reject(new Error("server did not print an origin:\n" + log)), 20000);
    const onData = d => {
      log += d;
      const m = /(http:\/\/127\.0\.0\.1:\d+)/.exec(log);
      if (m) { clearTimeout(timer); resolve({child, origin: m[1]}); }
    };
    child.stdout.on("data", onData); child.stderr.on("data", onData);
    child.on("exit", code => { clearTimeout(timer); reject(new Error("server exited " + code + ":\n" + log)); });
  });
}
async function stop(srv) {
  srv.child.removeAllListeners("exit");
  const done = new Promise(r => srv.child.once("exit", r));
  srv.child.kill(); await done; servers.delete(srv.child);
}
function client(origin) {
  const external = [];
  async function req(method, p, body, headers) {
    const url = new URL(p, origin);
    if (url.hostname !== "127.0.0.1") { external.push(url.href); throw new Error("non-loopback request blocked: " + url.href); }
    const res = await fetch(url, {method, headers: {...(method === "POST" ? {"Content-Type": "application/json", "X-DT-Local": "1"} : {}), ...(headers || {})},
      body: method === "POST" ? JSON.stringify(body || {}) : undefined});
    const type = res.headers.get("content-type") || "";
    const data = type.includes("json") ? await res.json() : Buffer.from(await res.arrayBuffer());
    return {status: res.status, data, headers: res.headers};
  }
  return {req, external};
}
async function check(name, layer, fn) {
  try { await fn(); results.push({name, layer, ok: true}); console.log("PASS", layer, name); }
  catch (e) { results.push({name, layer, ok: false, error: String(e && e.stack || e)}); console.log("FAIL", layer, name, "\n ", e && e.message); }
}
const sleep = ms => new Promise(r => setTimeout(r, ms));
function findFiles(dir, needle, out = []) {
  for (const ent of fs.readdirSync(dir, {withFileTypes: true})) {
    const p = path.join(dir, ent.name);
    if (ent.isDirectory()) findFiles(p, needle, out);
    else if (ent.isFile()) {
      try { if (fs.statSync(p).size < 2e6 && fs.readFileSync(p, "utf8").includes(needle)) out.push(p); }
      catch (e) { if (!["EBUSY", "EPERM", "EACCES"].includes(e.code)) throw e; }
    }
  }
  return out;
}

(async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "dt-own-post-int-"));
  const fxProfile = path.join(tmp, "ab-test-douyin-own-post-int-" + core.requestId().slice(0, 8));
  // The non-fixture launcher only accepts a dedicated preview profile; this is a new disposable one under temp.
  const defProfile = path.join(tmp, "bava-tokenplan-new-test-design-dyop-default-" + core.requestId().slice(0, 8));
  let ctx = {};
  try {
    await check("default profile hides entry (session gate fails closed)", "real HTTP", async () => {
      const srv = await startServer(defProfile, false);
      try {
        const {req} = client(srv.origin);
        const s = await req("GET", "/api/session");
        assert.equal(s.status, 200); assert.equal("douyin_own_post" in s.data, false); assert.equal(core.ownPostGate(s.data), false);
        const c = await req("POST", "/api/tasks/role", {tool_id: core.TOOL_ID, site: "CN", request_id: core.requestId(), input: {account_ref: "fixture-51fb8743"}});
        assert.equal(c.status, 400); assert.equal(c.data.error.code, "invalid_role_tool");
      } finally { await stop(srv); }
    });

    let srv = await startServer(fxProfile, true);
    let api = client(srv.origin);
    await check("fixture discovery gate + role task create (request_id reuse)", "real HTTP", async () => {
      const s = await api.req("GET", "/api/session");
      assert.equal(core.ownPostGate(s.data), true, JSON.stringify(s.data.douyin_own_post));
      ctx.gate = s.data.douyin_own_post;
      const rid = core.requestId();
      const body = {tool_id: core.TOOL_ID, site: "CN", request_id: rid, input: {account_ref: ctx.gate.account_ref}};
      const a = await api.req("POST", "/api/tasks/role", body);
      const b = await api.req("POST", "/api/tasks/role", body);
      assert.equal(a.status, 202); assert.equal(core.isOwnPostTask(a.data.task), true); assert.equal(a.data.task.status, "ready");
      assert.equal(b.data.task.id, a.data.task.id, "retry with same request_id must not create a second task");
      assert.equal(a.data.task.source.profile_ref, ctx.gate.profile_ref);
      ctx.task = a.data.task.id; ctx.base = "/api/tasks/" + ctx.task + "/own-post";
    });
    await check("refresh before auth -> 403 authorization_required with manual fallback", "real HTTP", async () => {
      const r = await api.req("POST", ctx.base + "/refresh", {request_id: core.requestId()});
      assert.equal(r.status, 403); assert.equal(r.data.error.code, "authorization_required");
      assert.deepEqual(r.data.manual_fallback, {source: "creator-center-manual", label: "抖音创作者中心", url: "https://creator.douyin.com/", automatic: false});
    });
    await check("QR lifecycle: begin -> PNG blob -> cancel -> re-begin -> owner-confirmed complete", "real HTTP", async () => {
      const b1 = await api.req("POST", ctx.base + "/qr-begin", {});
      assert.equal(b1.status, 202); assert.equal(b1.data.state, "pending");
      const img = await api.req("GET", b1.data.qr_image_path, null, {"X-DT-Own-Post-Session": b1.data.qr_session});
      assert.equal(img.status, 200); assert.equal(img.headers.get("content-type"), "image/png");
      assert.equal(img.data.subarray(0, 8).toString("hex"), "89504e470d0a1a0a");
      assert.match(img.headers.get("cache-control") || "", /no-store/);
      assert.equal((await api.req("GET", b1.data.qr_image_path)).status, 404, "image without session header");
      const cancel = await api.req("POST", ctx.base + "/qr-cancel", {}, {"X-DT-Own-Post-Session": b1.data.qr_session});
      assert.equal(cancel.status, 200); assert.equal(cancel.data.state, "cancelled");
      assert.equal((await api.req("GET", b1.data.qr_image_path, null, {"X-DT-Own-Post-Session": b1.data.qr_session})).status, 404);
      const b2 = await api.req("POST", ctx.base + "/qr-begin", {});
      assert.equal(b2.status, 202); assert.notEqual(b2.data.qr_session, b1.data.qr_session);
      const h = {"X-DT-Own-Post-Session": b2.data.qr_session};
      const unconfirmed = await api.req("POST", ctx.base + "/qr-complete", {owner_confirmed: false}, h);
      assert.ok([202].includes(unconfirmed.status), "unconfirmed must stay pending: " + unconfirmed.status);
      let done = null;
      for (let i = 0; i < 10 && !done; i++) {
        await sleep(1100);
        const c = await api.req("POST", ctx.base + "/qr-complete", {owner_confirmed: true}, h);
        if (c.status === 200) done = c; else assert.equal(c.status, 202);
      }
      assert.ok(done && done.data.state === "completed", "owner-confirmed completion");
      assert.equal((await api.req("GET", b2.data.qr_image_path, null, h)).status, 404, "token invalid after completion");
      const s = await api.req("GET", ctx.base);
      assert.equal(s.data.authorization, "authorized"); assert.equal(s.data.qr_state, "completed");
      assert.equal(JSON.stringify(s.data).includes(b2.data.qr_session), false, "token never in summary");
    });
    const refresh = rid => api.req("POST", ctx.base + "/refresh", {request_id: rid});
    async function settle(r) {
      if (r.status === 200) return {operation_id: r.data.operation_id, receipt: r.data.receipt, http: 200};
      assert.equal(r.status, 202, "refresh status " + r.status + " " + JSON.stringify(r.data));
      for (let i = 0; i < 60; i++) {
        await sleep(250);
        const s = await api.req("GET", ctx.base); const op = s.data.operation;
        if (op && op.operation_id === r.data.operation_id && op.state === "completed") return {operation_id: op.operation_id, receipt: op.receipt || s.data.latest_receipt, http: 202};
        if (op && op.operation_id === r.data.operation_id && op.state === "failed") throw new Error("operation failed " + op.error_code);
      }
      throw new Error("operation did not settle");
    }
    await check("refresh: same request_id dedup, overlapping single-flight, revisions + operation_ids, digest recomputed", "real HTTP + unit core", async () => {
      const rid = core.requestId();
      const [a, b] = await Promise.all([refresh(rid), refresh(rid)]);
      const da = await settle(a), db = await settle(b);
      assert.equal(da.operation_id, db.operation_id, "same request_id must map to one operation");
      assert.equal(da.receipt.snapshot_sha256, db.receipt.snapshot_sha256);
      const [c, d] = await Promise.all([refresh(core.requestId()), refresh(core.requestId())]);
      const dc = await settle(c), dd = await settle(d);
      ctx.refreshLog = [da, db, dc, dd].map(x => ({http: x.http, operation_id: x.operation_id, revision: x.receipt.binding.revision, sha: x.receipt.snapshot_sha256.slice(0, 12)}));
      const byRev = new Map();
      for (const x of [da, db, dc, dd]) byRev.set(x.receipt.binding.revision, x.receipt);
      for (const [rev, receipt] of byRev) {
        const pin = core.pinOf(receipt);
        const ev = await api.req("POST", ctx.base + "/evidence", pin);
        assert.equal(ev.status, 200, "evidence revision " + rev);
        assert.equal(await core.verifyEvidence(pin, ctx.task, ev.data), true, "frontend digest must equal backend snapshot_sha256 (rev " + rev + ")");
        for (const p of ev.data.snapshot.posts) for (const k of Object.keys(core.AUTH_FIELDS)) {
          const f = p.fields[k]; assert.ok(["verified", "unavailable"].includes(f.status)); assert.equal(f.source_path, "metrics." + k);
          if (f.status === "unavailable") assert.equal(f.value, null);
        }
        const bad = JSON.parse(JSON.stringify(ev.data));
        if (bad.snapshot.posts[0]) { bad.snapshot.posts[0].post_id += "x"; assert.equal(await core.verifyEvidence(pin, ctx.task, bad), false); }
        ctx.snapshots = ctx.snapshots || {}; ctx.snapshots[rev] = ev.data.snapshot;
      }
      ctx.pins = [...byRev.values()].map(core.pinOf).sort((x, y) => x.revision - y.revision);
      ctx.pin = ctx.pins[ctx.pins.length - 1]; ctx.snapshot = ctx.snapshots[ctx.pin.revision];
      const s = await api.req("GET", ctx.base);
      assert.equal(s.data.latest_receipt.snapshot_sha256, ctx.pin.snapshot_sha256, "latest_receipt is the highest revision");
    });
    await check("mismatched pin fails closed", "real HTTP", async () => {
      for (const over of [{revision: ctx.pin.revision + 1}, {snapshot_sha256: "0".repeat(64)}, {account_ref: "fixture-other"}]) {
        const r = await api.req("POST", ctx.base + "/evidence", {...ctx.pin, ...over});
        assert.notEqual(r.status, 200, JSON.stringify(over));
      }
    });
    await check("drafts: acknowledged revision, identical retry, 409 draft_conflict, 4096-byte cap", "real HTTP", async () => {
      const s = await api.req("GET", ctx.base);
      const r0 = s.data.draft.revision;
      const a = await api.req("POST", ctx.base + "/draft", {revision: r0, notes: "复盘备注 v1"});
      assert.equal(a.status, 200);
      const ack = a.data.draft || a.data; assert.equal(ack.revision, r0 + 1);
      const again = await api.req("POST", ctx.base + "/draft", {revision: r0, notes: "复盘备注 v1"});
      assert.equal(again.status, 200); assert.equal((again.data.draft || again.data).revision, r0 + 1);
      const conflict = await api.req("POST", ctx.base + "/draft", {revision: r0, notes: "另一份"});
      assert.equal(conflict.status, 409); assert.equal(conflict.data.error.code, "draft_conflict");
      const big = await api.req("POST", ctx.base + "/draft", {revision: r0 + 1, notes: "字".repeat(1366)});
      assert.equal(big.status, 400);
      ctx.draftRevision = r0 + 1;
    });
    await check("director handoff prepared (no dispatch) with exact pin", "real HTTP", async () => {
      const h = await api.req("POST", ctx.base + "/handoff", ctx.pin);
      assert.equal(h.status, 200); assert.equal(h.data.role, "douyin-video-director"); assert.equal(h.data.state, "prepared");
      assert.equal(await core.verifyEvidence(ctx.pin, ctx.task, {snapshot: ctx.snapshot, receipt: h.data.receipt}), true);
      assert.equal(h.data.manual_fallback.automatic, false);
      const manualOnly = core.manualOnlyPacket(ctx.task, ctx.gate, [core.manualRow("cc-1", "0", "")], "n");
      assert.equal(manualOnly.cli_snapshot_bound, false); assert.equal(manualOnly.source, "creator-center-manual"); assert.equal(manualOnly.snapshot_sha256, null);
    });
    await check("server restart: history reopen, latest + every earlier pinned revision verify, draft retained", "real HTTP", async () => {
      await stop(srv);
      srv = await startServer(fxProfile, true); api = client(srv.origin);
      const t = await api.req("GET", "/api/tasks/" + ctx.task);
      assert.equal(t.status, 200); assert.equal(core.isOwnPostTask(t.data.task), true);
      const s = await api.req("GET", ctx.base);
      assert.equal(s.data.authorization, "required", "restart clears synthetic authorization");
      assert.equal(s.data.draft.revision, ctx.draftRevision); assert.equal(s.data.draft.notes, "复盘备注 v1");
      assert.equal(s.data.latest_receipt.snapshot_sha256, ctx.pin.snapshot_sha256);
      assert.equal(s.data.latest_receipt.binding.revision, ctx.pin.revision);
      for (const pin of ctx.pins) {
        const ev = await api.req("POST", ctx.base + "/evidence", pin);
        assert.equal(ev.status, 200, "revision " + pin.revision);
        assert.equal(await core.verifyEvidence(pin, ctx.task, ev.data), true, "revision " + pin.revision);
      }
    });
    await check("on-disk evidence tamper (server stopped) fails closed after restart; handoff blocked", "real HTTP", async () => {
      await stop(srv);
      const files = findFiles(fxProfile, ctx.pin.snapshot_sha256).filter(f => fs.readFileSync(f, "utf8").includes("\"posts\""));
      assert.ok(files.length > 0, "stored evidence file");
      ctx.tamperedFiles = files.map(f => path.relative(fxProfile, f));
      for (const f of files) fs.writeFileSync(f, fs.readFileSync(f, "utf8").replace(/"captured_at":\s*"/g, "$&1"));
      srv = await startServer(fxProfile, true); api = client(srv.origin);
      const ev = await api.req("POST", ctx.base + "/evidence", ctx.pin);
      if (ev.status === 200) assert.equal(await core.verifyEvidence(ctx.pin, ctx.task, ev.data), false, "tampered evidence must not verify");
      else assert.ok(ev.status >= 400 && ev.data.error, "error body");
      ctx.tamperStatus = ev.status + " " + (ev.data.error ? ev.data.error.code : "verify=false");
      const h = await api.req("POST", ctx.base + "/handoff", ctx.pin);
      assert.notEqual(h.status, 200, "handoff must be blocked on tampered evidence");
      ctx.tamperHandoff = h.status + " " + (h.data.error ? h.data.error.code : "");
    });
    await stop(srv);
  } finally {
    for (const c of servers) c.kill();
    try { fs.rmSync(tmp, {recursive: true, force: true}); } catch { /* best effort */ }
  }
  const failed = results.filter(r => !r.ok);
  console.log(JSON.stringify({pass: results.length - failed.length, fail: failed.length, tamper: ctx.tamperStatus, tamperHandoff: ctx.tamperHandoff,
    tamperedFiles: ctx.tamperedFiles, refreshLog: ctx.refreshLog, results}, null, 1));
  process.exit(failed.length ? 1 : 0);
})().catch(e => { console.error(e); for (const c of servers) c.kill(); process.exit(2); });
