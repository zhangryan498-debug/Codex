"use strict";
// Browser layer for 复盘近期抖音作品 against the REAL server.py fixture backend.
// Starts server.py on --port 0 with disposable ab-test-douyin-own-post-* profiles under a temp dir.
// Part A: unmocked end-to-end (every /api call reaches the real fixture server).
// Part B: INJECTED contract responses (page.route) for fault and empty/partial cases the fixture cannot
//         be steered into from the browser; each case is labelled "injected".
// Every non-loopback request is aborted and counted. Never touches :8788, never runs a Douyin CLI.
// Usage: node tests/workbench/verify-douyin-review.cjs [python]
const {spawn} = require("node:child_process");
const crypto = require("node:crypto");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const assert = require("node:assert/strict");
const ROOT = path.resolve(__dirname, "..", "..");
const RESERVED = new Set([8788, 8775]);
const runtimeNode = process.env.DT_QA_NODE_MODULES || path.join(process.env.USERPROFILE || "", ".cache", "codex-runtimes",
  "codex-primary-runtime", "dependencies", "node", "node_modules");
const {chromium} = require(path.join(runtimeNode, "playwright"));
const chrome = process.env.DT_QA_CHROME || "C:/Program Files/Google/Chrome/Application/chrome.exe";
const core = require(path.join(ROOT, "tools", "dt-client-poster-mvp", "web", "douyin-review.js"));
const PY = process.argv[2] || process.env.DT_WORKBENCH_PYTHON || "python";
const results = [];
const traffic = {external: [], loopback: 0};
const pageErrors = [];
const contrastLog = [];
const servers = new Set();

function startServer(profile, fixture) {
  const args = ["-B", "tools/dt-client-poster-mvp/server.py", "--project", ".", "--engine", "tools/dt-client-poster-mvp",
    "--profile", profile, "--port", "0", ...(fixture ? ["--douyin-own-post-fixture"] : ["--foreground-token-plan"])];
  const child = spawn(PY, args, {cwd: ROOT, stdio: ["ignore", "pipe", "pipe"], windowsHide: true});
  servers.add(child);
  return new Promise((resolve, reject) => {
    let log = "";
    const timer = setTimeout(() => reject(new Error("server did not print an origin:\n" + log)), 20000);
    const onData = d => { log += d; const m = /(http:\/\/127\.0\.0\.1:(\d+))/.exec(log);
      if (m) { clearTimeout(timer); if (RESERVED.has(Number(m[2]))) reject(new Error("reserved port")); else resolve({child, origin: m[1]}); } };
    child.stdout.on("data", onData); child.stderr.on("data", onData);
    child.on("exit", code => { clearTimeout(timer); reject(new Error("server exited " + code + ":\n" + log)); });
  });
}
async function stop(srv) {
  if (!srv || srv.child.exitCode !== null || srv.child.killed) { if (srv) servers.delete(srv.child); return; }
  srv.child.removeAllListeners("exit");
  const done = new Promise(r => srv.child.once("exit", r));
  srv.child.kill(); await Promise.race([done, new Promise(r => setTimeout(r, 3000))]); servers.delete(srv.child);
}
const sr = {}; // structured screen-reader semantics evidence, printed in the final JSON
async function api(origin, method, p, body) {
  const res = await fetch(new URL(p, origin), {method, headers: method === "POST" ? {"Content-Type": "application/json", "X-DT-Local": "1"} : {},
    body: method === "POST" ? JSON.stringify(body || {}) : undefined});
  return {status: res.status, data: await res.json()};
}
async function check(name, fn) {
  try { await fn(); results.push({name, pass: true}); console.log("PASS " + name); }
  catch (e) { process.exitCode = 1; results.push({name, pass: false, error: String(e && e.stack || e)}); console.log("FAIL " + name + " :: " + String(e && e.message)); }
}
function findFiles(dir, needle, out = []) {
  for (const ent of fs.readdirSync(dir, {withFileTypes: true})) {
    const p = path.join(dir, ent.name);
    if (ent.isDirectory()) findFiles(p, needle, out);
    else if (ent.isFile()) { try { if (fs.statSync(p).size < 2e6 && fs.readFileSync(p, "utf8").includes(needle)) out.push(p); }
      catch (e) { if (!["EBUSY", "EPERM", "EACCES"].includes(e.code)) throw e; } }
  }
  return out;
}
// Compact sorted-key UTF-8 JSON with literal Unicode (contract digest rule), used only to build injected evidence.
const canon = v => Array.isArray(v) ? "[" + v.map(canon).join(",") + "]" : v && typeof v === "object"
  ? "{" + Object.keys(v).sort().map(k => JSON.stringify(k) + ":" + canon(v[k])).join(",") + "}" : JSON.stringify(v);
const digest = s => crypto.createHash("sha256").update(canon(s), "utf8").digest("hex");

function contrastProbe(selectors) {
  const cv = document.createElement("canvas"); cv.width = cv.height = 1;
  const g = cv.getContext("2d", {willReadFrequently: true});
  const rgba = c => { g.clearRect(0, 0, 1, 1); g.fillStyle = "rgba(0,0,0,0)"; g.fillStyle = c; g.fillRect(0, 0, 1, 1);
    const d = g.getImageData(0, 0, 1, 1).data; return {r: d[0], g: d[1], b: d[2], a: d[3] / 255}; };
  const over = (t, b) => ({r: t.r * t.a + b.r * (1 - t.a), g: t.g * t.a + b.g * (1 - t.a), b: t.b * t.a + b.b * (1 - t.a), a: 1});
  const dark = matchMedia("(prefers-color-scheme: dark)").matches && /dark/.test(getComputedStyle(document.documentElement).colorScheme);
  const bgOf = el => { const layers = [];
    for (let e = el; e; e = e.parentElement) { const c = rgba(getComputedStyle(e).backgroundColor); if (c.a > 0) layers.push(c); if (c.a >= 1) break; }
    let base = dark ? {r: 18, g: 18, b: 18, a: 1} : {r: 255, g: 255, b: 255, a: 1};
    for (let i = layers.length - 1; i >= 0; i--) base = over(layers[i], base); return base; };
  const lum = c => { const f = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    return 0.2126 * f(c.r) + 0.7152 * f(c.g) + 0.0722 * f(c.b); };
  return selectors.map(sel => { const el = document.querySelector(sel);
    if (!el || !el.offsetParent || el.disabled) return {sel, skipped: true};
    const bg = bgOf(el); const fg = over(rgba(getComputedStyle(el).color), bg);
    const [a, b] = [lum(fg), lum(bg)].sort((x, y) => y - x);
    return {sel, ratio: Math.round(((a + 0.05) / (b + 0.05)) * 100) / 100}; });
}
const CONTRAST_SELECTORS = ["#dy-title", ".dy-readonly", ".dy-meta dd", ".dy-meta dt", '[data-dy="alert"]', '[data-dy="snapshot-state"]',
  '[data-dy="refresh"]', '[data-dy="handoff"]', '[data-dy="m-add"]', '[data-dy="notes"]', '[data-dy="m-id"]', '[data-dy="status"]', '[data-dy="draft-state"]'];

(async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "dt-own-post-ui-"));
  const fxProfile = path.join(tmp, "ab-test-douyin-own-post-ui-" + core.requestId().slice(0, 8));
  const defProfile = path.join(tmp, "bava-tokenplan-new-test-design-dyop-ui-" + core.requestId().slice(0, 8));
  const browser = await chromium.launch({executablePath: chrome, headless: true});
  let srv = null;
  const st = {};
  async function open(origin, opts = {}) {
    const port = Number(new URL(origin).port);
    const ctx = await browser.newContext({viewport: opts.viewport || {width: 1320, height: 900}, hasTouch: Boolean(opts.touch),
      colorScheme: opts.scheme || "light", reducedMotion: opts.motion || "no-preference"});
    await ctx.route("**/*", route => {
      const u = new URL(route.request().url());
      if (u.protocol === "data:" || u.protocol === "blob:") return route.continue();
      if (u.hostname !== "127.0.0.1" || Number(u.port) !== port) { traffic.external.push(u.origin); return route.abort("blockedbyclient"); }
      traffic.loopback++; return route.continue();
    });
    const page = await ctx.newPage();
    page.on("pageerror", e => pageErrors.push((opts.label || "main") + ": " + e.message));
    await page.goto(origin + "/");
    await page.waitForFunction(() => window.DTDouyinReview && document.readyState === "complete");
    await page.waitForTimeout(300);
    return {ctx, page};
  }
  const gotoVideo = async page => { await page.click('nav button[data-view="video"]'); await page.waitForSelector("#video-view:not([hidden])"); };
  const text = (page, dy) => page.locator('#workspace-video-douyin [data-dy="' + dy + '"]').innerText();
  const idle = page => page.waitForFunction(() => !document.querySelector('[data-dy="refresh"]').hasAttribute("aria-busy"), null, {timeout: 20000});
  const hex64 = page => page.waitForFunction(() => /^[0-9a-f]{64}$/.test(document.querySelector('[data-dy="digest"]').textContent), null, {timeout: 20000});
  const vis = page => page.evaluate(() => Object.fromEntries(["workspace-video-local", "workspace-video-cloud", "workspace-video-douyin"]
    .map(id => [id, Boolean(document.getElementById(id)) && !document.getElementById(id).hidden])));
  const alertIs = async (page, code) => { const want = (core.AUTH_ERRORS || {})[code]; const got = await page.locator('[role="alert"][data-dy="alert"]').innerText();
    assert.ok(got.trim().length > 0, code + ": alert empty"); if (want) assert.ok(got.includes(want), code + ": alert " + got); };
  async function authorize(page) {
    await page.click('[data-dy="qr-begin"]');
    await page.waitForSelector('[data-dy="qr-slot"] img[alt*="模拟授权二维码"]');
    assert.match(await page.locator('[data-dy="qr-slot"] img').getAttribute("src"), /^blob:/);
    await page.check('[data-dy="qr-owner"]'); await page.click('[data-dy="qr-complete"]');
    await page.waitForFunction(() => document.querySelector('[data-dy="qr"]').hidden, null, {timeout: 15000});
    assert.equal(await page.evaluate(() => document.activeElement.dataset.dy), "refresh");
    // focus moves before the summary reload finishes; wait for the rendered authorization label
    await page.waitForFunction(() => /已授权/.test(document.querySelector('[data-dy="auth"]').textContent), null, {timeout: 15000});
  }

  try {
    // ---------------- Part A: unmocked, real fixture server ----------------
    await check("A default profile: entry absent, open() fails closed (real server)", async () => {
      const d = await startServer(defProfile, false);
      try { const {ctx, page} = await open(d.origin, {label: "default"}); await gotoVideo(page);
        assert.equal(await page.locator("#workspace-video-douyin-review, #workspace-video-douyin").count(), 0);
        assert.equal(await page.evaluate(() => Boolean(window.DTDouyinReview.mounted)), false);
        await ctx.close(); } finally { await stop(d); }
    });
    srv = await startServer(fxProfile, true);
    const A = await open(srv.origin, {label: "partA"}); const page = A.page;
    await check("A keyboard: skip link → video nav → radio arrows to 复盘近期抖音作品; real task created", async () => {
      await page.keyboard.press("Tab");
      assert.equal(await page.evaluate(() => document.activeElement.className), "skip");
      await gotoVideo(page);
      await page.focus("#workspace-video-existing");
      await page.keyboard.press("ArrowDown"); await page.keyboard.press("ArrowDown");
      assert.equal(await page.evaluate(() => document.activeElement.id), "workspace-video-douyin-review");
      assert.deepEqual(await vis(page), {"workspace-video-local": false, "workspace-video-cloud": false, "workspace-video-douyin": true});
      await page.waitForFunction(() => /^[0-9a-f]{32}$/.test(window.DTDouyinReview.taskId() || ""));
      st.task = await page.evaluate(() => window.DTDouyinReview.taskId());
      const t = await api(srv.origin, "GET", "/api/tasks/" + st.task); assert.equal(core.isOwnPostTask(t.data.task), true);
      assert.equal(await text(page, "account"), "fixture-51fb8743");
    });
    await check("A refresh before auth → 403 authorization_required, QR panel + manual fallback link (not auto-opened)", async () => {
      await page.click('[data-dy="refresh"]'); await idle(page);
      await alertIs(page, "authorization_required");
      assert.equal(await page.isVisible('[data-dy="qr"]'), true);
      assert.equal(await page.getAttribute('[data-dy="m-open"]', "href"), "https://creator.douyin.com/");
      assert.equal(await page.getAttribute('[data-dy="m-open"]', "rel"), "noopener noreferrer");
    });
    await check("A QR: blob image, cancel revokes + refocuses, leaving view cancels, owner-confirmed complete", async () => {
      await page.click('[data-dy="qr-begin"]'); await page.waitForSelector('[data-dy="qr-slot"] img');
      const url1 = await page.evaluate(() => window.DTDouyinReview.objectUrl());
      const img = await page.evaluate(() => { const i = document.querySelector('[data-dy="qr-slot"] img');
        return {alt: i.getAttribute("alt"), expiry: document.querySelector('[data-dy="qr-expiry"]').textContent}; });
      assert.ok(img.alt && img.alt.length > 4); assert.match(img.expiry, /秒后过期/);
      sr.qrImgAlt = img.alt; sr.qrExpiryText = img.expiry;
      const cancelled = page.waitForResponse(r => r.url().endsWith("/own-post/qr-cancel"), {timeout: 15000});
      await page.click('[data-dy="qr-cancel"]'); await cancelled;
      assert.equal(await page.locator('[data-dy="qr-slot"] img').count(), 0);
      assert.equal(await page.evaluate(() => document.activeElement.dataset.dy), "qr-begin");
      sr.qrCancelFocusReturn = "qr-begin";
      assert.equal(await page.evaluate(u => fetch(u).then(() => "live", () => "revoked"), url1), "revoked");
      await page.click('[data-dy="qr-begin"]'); await page.waitForSelector('[data-dy="qr-slot"] img');
      const left = page.waitForResponse(r => r.url().endsWith("/own-post/qr-cancel"), {timeout: 15000});
      await page.click('nav button[data-view="home"]'); await left;
      await page.waitForFunction(() => !window.DTDouyinReview.qrActive());
      await gotoVideo(page); await page.check("#workspace-video-douyin-review");
      await authorize(page);
      assert.match(await text(page, "auth"), /已授权/);
    });
    await check("A refresh: real receipt, frontend digest == server receipt, posts + availability rendered, live status", async () => {
      await page.click('[data-dy="refresh"]'); await idle(page); await hex64(page);
      const s = await api(srv.origin, "GET", "/api/tasks/" + st.task + "/own-post");
      st.sha1 = s.data.latest_receipt.snapshot_sha256;
      assert.equal(await text(page, "digest"), st.sha1);
      assert.match(await page.locator('[role="status"][aria-live="polite"][data-dy="status"]').innerText(), /已读取并核验 \d+ 条作品/);
      assert.match(await text(page, "snapshot-state"), /已按摘要核验/);
      assert.ok(await page.locator('[data-dy="posts"] [data-field-status]').count() > 0);
      st.rec = await page.evaluate(() => window.DTDouyinReview.record());
      st.ev = (await api(srv.origin, "POST", "/api/tasks/" + st.task + "/own-post/evidence", st.rec.pin)).data;
    });
    await check("A rapid clicks collapse into one flight (one new revision)", async () => {
      const before = st.rec.pin.revision;
      await page.evaluate(() => { const b = document.querySelector('[data-dy="refresh"]'); for (let i = 0; i < 5; i++) b.click(); });
      await idle(page); await page.waitForTimeout(300);
      const s = await api(srv.origin, "GET", "/api/tasks/" + st.task + "/own-post");
      assert.equal(s.data.latest_receipt.binding.revision, before + 1);
      st.rec = await page.evaluate(() => window.DTDouyinReview.record());
      assert.equal(await text(page, "digest"), s.data.latest_receipt.snapshot_sha256);
    });
    await check("A drafts: save acknowledged by server; view switch keeps unsaved notes", async () => {
      await page.fill('[data-dy="notes"]', "复盘备注：钩子 A");
      assert.match(await text(page, "draft-state"), /未保存/);
      await page.click('[data-dy="draft-save"]');
      await page.waitForFunction(() => /已保存第 1 版/.test(document.querySelector('[data-dy="draft-state"]').textContent));
      const s = await api(srv.origin, "GET", "/api/tasks/" + st.task + "/own-post");
      assert.deepEqual(s.data.draft, {revision: 1, notes: "复盘备注：钩子 A"});
      await page.fill('[data-dy="notes"]', "复盘备注：钩子 A + 未保存");
      await page.check("#workspace-video-new");
      assert.deepEqual(await vis(page), {"workspace-video-local": false, "workspace-video-cloud": true, "workspace-video-douyin": false});
      await page.click('nav button[data-view="home"]'); await gotoVideo(page); await page.check("#workspace-video-douyin-review");
      assert.equal(await page.inputValue('[data-dy="notes"]'), "复盘备注：钩子 A + 未保存");
      await page.fill('[data-dy="notes"]', "复盘备注：钩子 A");
    });
    await check("A director handoff: prepared (not dispatched), exact pin, manual rows tagged creator-center-manual", async () => {
      await page.fill('[data-dy="m-id"]', "cc-001"); await page.fill('[data-dy="m-plays"]', "0"); await page.click('[data-dy="m-add"]');
      await page.click('[data-dy="handoff"]'); await page.waitForSelector('[data-dy="handoff-wrap"]:not([hidden])');
      const pkt = JSON.parse(await page.locator('[data-dy="handoff-out"]').innerText());
      assert.equal(pkt.cli_snapshot_bound, true); assert.equal(pkt.state, "prepared"); assert.equal(pkt.target_role, "douyin-video-director");
      assert.deepEqual(pkt.pin, st.rec.pin); assert.equal(pkt.task_id, st.task);
      assert.equal(pkt.manual_rows[0].source, "creator-center-manual");
      assert.match(await text(page, "status"), /未派发、未发布/);
    });
    await A.ctx.close();
    await check("A server restart: history UI reopen shows same verified digest + draft, auth reset", async () => {
      await stop(srv); srv = await startServer(fxProfile, true);
      const {ctx, page: p} = await open(srv.origin, {label: "restart"});
      await p.click('nav button[data-view="tasks"]');
      await p.click('#task-rows button[data-task-id="' + st.task + '"]');
      await p.waitForFunction(x => document.querySelector('[data-dy="digest"]')?.textContent === x, st.rec.pin.snapshot_sha256, {timeout: 15000});
      assert.equal(await p.isChecked("#workspace-video-douyin-review"), true);
      assert.match(await text(p, "status"), /已重新打开任务（第 \d+ 版），摘要核验通过/);
      assert.equal(await p.inputValue('[data-dy="notes"]'), "复盘备注：钩子 A");
      assert.match(await text(p, "auth"), /需要扫码授权/);
      await ctx.close();
    });
    await check("A warm same-task invalid evidence → CLI handoff blocked, snapshot stale/read-only, notes kept, deliberate manual-only", async () => {
      const {ctx, page: p} = await open(srv.origin, {label: "warm-tamper"});
      await p.click('nav button[data-view="tasks"]');
      await p.click('#task-rows button[data-task-id="' + st.task + '"]');
      await p.waitForFunction(x => document.querySelector('[data-dy="digest"]')?.textContent === x, st.rec.pin.snapshot_sha256, {timeout: 15000});
      const notes = "复盘备注：钩子 A（未保存的补充）";
      await p.fill('[data-dy="notes"]', notes);
      assert.equal(await p.isDisabled('[data-dy="handoff-manual"]'), true, "manual-only disabled with no manual rows");
      try {
        // The running server keeps verified evidence in memory, so an on-disk tamper only surfaces after restart (cold
        // case below). Warm case: corrupt the in-session evidence pin (revision) so the REAL server answers 409.
        await p.evaluate(() => { window.DTDouyinReview.record().pin.revision += 1000; });
        const res = p.waitForResponse(r => r.url().endsWith("/own-post/handoff"), {timeout: 15000});
        await p.click('[data-dy="handoff"]');
        const r409 = await res; assert.equal(r409.status(), 409, "real server rejects tampered evidence");
        assert.equal((await r409.json()).error.code, "evidence_mismatch");
        await p.waitForFunction(() => !document.querySelector('[data-dy="alert"]').hidden, null, {timeout: 15000});
        assert.equal(await p.getAttribute('[data-dy="alert"]', "role"), "alert");
        assert.equal(await p.isVisible('[data-dy="handoff-wrap"]'), false, "no silent downgrade");
        assert.match(await text(p, "snapshot-state"), /只读，已过期/);
        assert.equal(await text(p, "digest"), st.rec.pin.snapshot_sha256, "prior snapshot stays visible");
        assert.equal(await p.inputValue('[data-dy="notes"]'), notes, "unsaved notes preserved");
        await p.fill('[data-dy="m-id"]', "cc-warm-1"); await p.fill('[data-dy="m-plays"]', "0"); await p.click('[data-dy="m-add"]');
        assert.equal(await p.isDisabled('[data-dy="handoff-manual"]'), false);
        await p.focus('[data-dy="handoff-manual"]'); await p.keyboard.press("Enter");
        await p.waitForFunction(() => !document.querySelector('[data-dy="handoff-wrap"]').hidden, null, {timeout: 5000});
        const pkt = JSON.parse(await p.locator('[data-dy="handoff-out"]').innerText());
        assert.equal(pkt.cli_snapshot_bound, false); assert.equal(pkt.source, "creator-center-manual");
        assert.equal(pkt.snapshot_sha256, null); assert.equal(pkt.receipt, null); assert.equal("pin" in pkt, false);
        for (const k of ["posts", "cli_version", "captured_at", "observation_window", "field_availability"]) assert.equal(k in pkt, false, k);
        assert.equal(pkt.draft_notes, notes); assert.equal(pkt.manual_rows[0].post_id, "cc-warm-1");
        assert.match(await text(p, "snapshot-state"), /只读，已过期/, "snapshot still labelled stale after manual-only");
        const box = await p.locator('[data-dy="handoff-manual"]').boundingBox(); assert.ok(box.height >= 44, "≥44px target");
      } finally { await ctx.close(); }
    });
    await check("A on-disk tamper (server stopped) → history reopen fails closed; manual-only handoff unbound", async () => {
      await stop(srv);
      const files = findFiles(fxProfile, st.rec.pin.snapshot_sha256).filter(f => fs.readFileSync(f, "utf8").includes("\"posts\""));
      assert.ok(files.length > 0, "stored evidence");
      st.copies = files.map(f => [f, fs.readFileSync(f)]);
      for (const f of files) fs.writeFileSync(f, fs.readFileSync(f, "utf8").replace(/"captured_at":\s*"/g, "$&1"));
      srv = await startServer(fxProfile, true);
      const {ctx, page: p} = await open(srv.origin, {label: "tamper"});
      await p.click('nav button[data-view="tasks"]');
      await p.click('#task-rows button[data-task-id="' + st.task + '"]');
      await p.waitForFunction(() => !document.querySelector('[data-dy="alert"]').hidden, null, {timeout: 15000});
      assert.equal(await text(p, "digest"), "—");
      assert.equal(await p.isDisabled('[data-dy="handoff"]'), true);
      assert.equal(await p.isVisible('[data-dy="handoff-wrap"]'), false);
      await p.fill('[data-dy="m-id"]', "cc-009"); await p.fill('[data-dy="m-plays"]', "15"); await p.click('[data-dy="m-add"]');
      await p.click('[data-dy="handoff"]');
      const pkt = JSON.parse(await p.locator('[data-dy="handoff-out"]').innerText());
      assert.equal(pkt.cli_snapshot_bound, false); assert.equal(pkt.source, "creator-center-manual"); assert.equal(pkt.snapshot_sha256, null);
      await ctx.close();
      await stop(srv);
      for (const [f, b] of st.copies) fs.writeFileSync(f, b); // restore for Part B
      srv = await startServer(fxProfile, true);
    });

    // ---------------- Part B: injected contract responses (labelled) ----------------
    let B = null, pb = null, good = null; // guarded: an upstream failure is recorded, never bypasses summary/exit code
    await check("B setup: reopen verified task in a fresh context, authorize, local notes", async () => {
      B = await open(srv.origin, {label: "partB"}); pb = B.page;
      await pb.click('nav button[data-view="tasks"]'); await pb.click('#task-rows button[data-task-id="' + st.task + '"]');
      await pb.waitForFunction(x => document.querySelector('[data-dy="digest"]')?.textContent === x, st.rec.pin.snapshot_sha256, {timeout: 15000});
      await authorize(pb);
      await pb.fill('[data-dy="notes"]', "草稿：保留");
      good = st.rec.pin.snapshot_sha256;
    });
    const fb = {source: "creator-center-manual", label: "抖音创作者中心", url: "https://creator.douyin.com/", automatic: false};
    const errBody = (code, extra) => ({error: {code, message: "注入：" + code, ...(extra || {})}, manual_fallback: fb});
    async function inject(suffix, status, body, fn) {
      const glob = "**/api/tasks/*/own-post/" + suffix;
      await pb.route(glob, r => r.fulfill({status, json: body, headers: {"cache-control": "no-store"}}));
      await pb.evaluate(() => { const a = document.querySelector('[data-dy="alert"]'); a.hidden = true; a.textContent = ""; }); // a prior alert must not satisfy the next wait
      try { await fn(); } finally { await pb.unroute(glob); }
    }
    for (const [status, code, extra] of [[403, "account_mismatch"], [403, "authorization_revoked"], [409, "account_busy"],
      [502, "malformed_output"], [502, "version_drift"], [502, "unexpected_diagnostic"], [504, "fixture_timeout"], [429, "rate_limited", {retry_after_seconds: 2}]]) {
      await check("B injected " + status + " " + code + ": good snapshot kept as stale, notes kept, alert text", async () => {
        await pb.waitForFunction(() => !document.querySelector('[data-dy="refresh"]').disabled, null, {timeout: 5000});
        await inject("refresh", status, errBody(code, extra), async () => { await pb.click('[data-dy="refresh"]'); await idle(pb); });
        await alertIs(pb, code);
        assert.equal(await text(pb, "digest"), good);
        assert.match(await text(pb, "snapshot-state"), /只读，已过期/);
        assert.equal(await pb.inputValue('[data-dy="notes"]'), "草稿：保留");
        if (status === 403) assert.equal(await pb.isVisible('[data-dy="qr"]'), true);
        if (code === "rate_limited") { assert.equal(await pb.isDisabled('[data-dy="refresh"]'), true); assert.match(await text(pb, "status"), /请等待 \d 秒/); }
      });
    }
    await check("B injected 409 draft_conflict: local notes kept, marked unsaved", async () => {
      await inject("draft", 409, errBody("draft_conflict"), async () => { await pb.click('[data-dy="draft-save"]');
        await pb.waitForFunction(() => !document.querySelector('[data-dy="alert"]').hidden); });
      await alertIs(pb, "draft_conflict");
      assert.equal(await pb.inputValue('[data-dy="notes"]'), "草稿：保留");
      assert.match(await text(pb, "draft-state"), /未保存/);
    });
    // Re-show the QR panel: the authorized fixture profile hides it, so inject an authorization_required read first.
    async function showQr() { await inject("refresh", 403, errBody("authorization_required"), async () => { await pb.click('[data-dy="refresh"]'); await idle(pb); });
      await pb.waitForSelector('[data-dy="qr"]:not([hidden])', {timeout: 5000}); }
    await check("B injected 410 qr_expired on image fetch: no image, token purged, 重新扫码", async () => {
      await showQr();
      // qr-begin is injected too: the authorized fixture profile would refuse a real QR session.
      await pb.route("**/api/tasks/*/own-post/qr-begin", r => r.fulfill({status: 202, json: {state: "pending", qr_session: "inj-410",
        expires_in_seconds: 60, retry_after_seconds: 1, qr_image_path: "/api/tasks/inj/own-post/qr-image"}}));
      try {
        await inject("qr-image", 410, errBody("qr_expired"), async () => { await pb.click('[data-dy="qr-begin"]');
          await pb.waitForFunction(() => !document.querySelector('[data-dy="alert"]').hidden); });
      } finally { await pb.unroute("**/api/tasks/*/own-post/qr-begin"); }
      assert.equal(await pb.locator('[data-dy="qr-slot"] img').count(), 0);
      assert.equal(await pb.evaluate(() => window.DTDouyinReview.qrActive()), false);
      await alertIs(pb, "qr_expired");
    });
    await check("B injected qr-begin with cross-origin qr_image_path is refused (same-origin guard)", async () => {
      let hit = 0; await pb.route("https://evil.invalid/**", r => { hit++; return r.abort(); });
      await inject("qr-begin", 202, {state: "pending", qr_session: "s", expires_in_seconds: 30, retry_after_seconds: 1, qr_image_path: "https://evil.invalid/q.png"},
        async () => { await pb.click('[data-dy="qr-begin"]'); await pb.waitForFunction(() => !document.querySelector('[data-dy="alert"]').hidden); });
      await pb.unroute("https://evil.invalid/**");
      assert.equal(hit, 0); assert.equal(await pb.locator('[data-dy="qr-slot"] img').count(), 0);
    });
    const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==", "base64");
    async function injectedQr(completeHandler, fn) {
      await pb.route("**/api/tasks/*/own-post/qr-begin", r => r.fulfill({status: 202, json: {state: "pending", qr_session: "inj-s",
        expires_in_seconds: 60, retry_after_seconds: 1, qr_image_path: "/api/tasks/inj/own-post/qr-image"}}));
      await pb.route("**/api/tasks/*/own-post/qr-image", r => r.fulfill({status: 200, body: PNG, headers: {"content-type": "image/png", "cache-control": "no-store"}}));
      await pb.route("**/api/tasks/*/own-post/qr-complete", completeHandler);
      await pb.route("**/api/tasks/*/own-post/qr-cancel", r => r.fulfill({status: 200, json: {state: "cancelled"}}));
      await pb.evaluate(() => { const a = document.querySelector('[data-dy="alert"]'); a.hidden = true; a.textContent = ""; });
      try { await fn(); } finally { for (const s of ["qr-begin", "qr-image", "qr-complete", "qr-cancel"]) await pb.unroute("**/api/tasks/*/own-post/" + s); }
    }
    await check("B injected qr-complete 202 pending honours retry_after_seconds, then 200 authorized", async () => {
      if (await pb.isHidden('[data-dy="qr"]')) await showQr();
      const at = [];
      await injectedQr(r => { at.push(Date.now()); return at.length === 1
        ? r.fulfill({status: 202, json: {state: "pending", retry_after_seconds: 1}})
        : r.fulfill({status: 200, json: {state: "authorized"}}); }, async () => {
        await pb.click('[data-dy="qr-begin"]'); await pb.waitForSelector('[data-dy="qr-slot"] img');
        await pb.check('[data-dy="qr-owner"]'); await pb.click('[data-dy="qr-complete"]');
        await pb.waitForFunction(() => /等待扫码确认/.test(document.querySelector('[data-dy="status"]').textContent), null, {timeout: 5000});
        await pb.waitForFunction(() => /授权已确认/.test(document.querySelector('[data-dy="status"]').textContent), null, {timeout: 10000});
      });
      assert.equal(at.length, 2); assert.ok(at[1] - at[0] >= 900, "poll waited retry_after_seconds: " + (at[1] - at[0]) + "ms");
      assert.equal(await pb.evaluate(() => window.DTDouyinReview.qrActive()), false);
      assert.equal(await pb.locator('[data-dy="qr-slot"] img').count(), 0);
    });
    await check("B injected qr-complete 410 qr_expired: image/token purged, alert, focus on 重新扫码", async () => {
      await showQr();
      await injectedQr(r => r.fulfill({status: 410, json: errBody("qr_expired")}), async () => {
        await pb.click('[data-dy="qr-begin"]'); await pb.waitForSelector('[data-dy="qr-slot"] img');
        await pb.click('[data-dy="qr-complete"]');
        await pb.waitForFunction(() => !document.querySelector('[data-dy="alert"]').hidden, null, {timeout: 5000});
      });
      await alertIs(pb, "qr_expired");
      assert.equal(await pb.locator('[data-dy="qr-slot"] img').count(), 0);
      assert.equal(await pb.evaluate(() => window.DTDouyinReview.qrActive()), false);
      assert.equal(await pb.evaluate(() => document.activeElement.dataset.dy), "qr-begin");
      assert.equal(await text(pb, "qr-begin"), "重新扫码");
      sr.qrExpiredFocusReturn = "qr-begin";
    });
    async function injectedEvidence(label, mutate) {
      const snap = JSON.parse(JSON.stringify(st.ev.snapshot)); const rc = JSON.parse(JSON.stringify(st.ev.receipt));
      mutate(snap, rc); rc.snapshot_sha256 = digest(snap);
      const opId = "f".repeat(32);
      await pb.route("**/api/tasks/*/own-post/evidence", r => r.fulfill({json: {snapshot: snap, receipt: rc}}));
      try { await inject("refresh", 200, {state: "completed", operation_id: opId, receipt: rc}, async () => { await pb.click('[data-dy="refresh"]'); await idle(pb); }); }
      finally { await pb.unroute("**/api/tasks/*/own-post/evidence"); }
      return rc.snapshot_sha256;
    }
    await check("B injected empty snapshot: valid 0-post state + manual fallback visible", async () => {
      await pb.waitForFunction(() => !document.querySelector('[data-dy="refresh"]').disabled, null, {timeout: 5000});
      const sha = await injectedEvidence("empty", (s, r) => { s.state = "empty"; s.posts = []; r.posts = []; });
      assert.equal(await text(pb, "digest"), sha);
      assert.match(await text(pb, "posts"), /0 条作品/);
      assert.equal(await pb.isVisible('[data-dy="manual"]'), true);
    });
    await check("B injected partial snapshot: unavailable vs verified 0 distinguished", async () => {
      const sha = await injectedEvidence("partial", (s, r) => {
        s.state = "partial"; const p = s.posts[0];
        p.fields.likes = {...p.fields.likes, value: null, status: "unavailable", reason: "not_provided"};
        p.fields.views = {...p.fields.views, value: 0, status: "verified", reason: null};
        const rp = r.posts.find(x => x.post_id === p.post_id);
        if (rp && rp.fields) { rp.fields.likes = {...rp.fields.likes, status: "unavailable", reason: "not_provided"}; rp.fields.views = {...rp.fields.views, status: "verified", reason: null}; }
      });
      assert.equal(await text(pb, "digest"), sha);
      const first = pb.locator('[data-dy="posts"] .dy-posts > li').first();
      assert.equal(await first.locator('[data-field="likes"]').getAttribute("data-field-status"), "unavailable");
      assert.equal(await first.locator('[data-field="views"]').getAttribute("data-field-status"), "verified");
    });
    if (B) await B.ctx.close();

    // ---------------- Part A (continued): multi-task A -> B -> A via task history, real fixture server ----------------
    const T = {};
    const mkTask = async () => { const r = await api(srv.origin, "POST", "/api/tasks/role", {tool_id: core.TOOL_ID, site: "CN",
      request_id: core.requestId(), input: {account_ref: "fixture-51fb8743"}}); assert.ok(core.isOwnPostTask(r.data.task), JSON.stringify(r.data)); return r.data.task.id; };
    const ownPost = async id => (await api(srv.origin, "GET", "/api/tasks/" + id + "/own-post")).data;
    async function hist(p, id, {expect = "ok"} = {}) {
      await p.evaluate(() => { document.querySelector('[data-dy="status"]').textContent = "";
        const a = document.querySelector('[data-dy="alert"]'); a.textContent = ""; a.hidden = true; });
      await p.click('nav button[data-view="tasks"]');
      await p.click('#task-rows button[data-task-id="' + id + '"]');
      if (expect === "ok") await p.waitForFunction(x => window.DTDouyinReview.taskId() === x &&
        /已重新打开任务/.test(document.querySelector('[data-dy="status"]').textContent), id, {timeout: 15000});
      else await p.waitForFunction(() => !document.querySelector('[data-dy="alert"]').hidden, null, {timeout: 15000});
    }
    async function handoffVia(p, btn) {
      await p.evaluate(() => { document.querySelector('[data-dy="handoff-wrap"]').hidden = true; });
      await p.click('[data-dy="' + btn + '"]'); await p.waitForSelector('[data-dy="handoff-wrap"]:not([hidden])', {timeout: 15000});
      return JSON.parse(await p.locator('[data-dy="handoff-out"]').innerText());
    }
    const rowIds = async p => (await p.locator('[data-dy="m-list"] li').allInnerTexts()).map(t => t.split(" ")[0]);
    const NOTES_A = "A 未保存备注：钩子改为反问", NOTES_B = "B 已保存备注：结尾加评论引导";
    await check("A task switch setup: two real tasks read + verified, B notes saved, A unsaved notes + manual row", async () => {
      T.A = await mkTask(); T.B = await mkTask();
      T.o = await open(srv.origin, {label: "task-switch"}); const p = T.o.page;
      await hist(p, T.A);
      if (await p.isVisible('[data-dy="qr"]')) await authorize(p);
      await p.click('[data-dy="refresh"]'); await idle(p); await hex64(p);
      T.shaA = (await ownPost(T.A)).latest_receipt.snapshot_sha256; assert.equal(await text(p, "digest"), T.shaA);
      await hist(p, T.B);
      await p.click('[data-dy="refresh"]'); await idle(p);
      T.shaB = (await ownPost(T.B)).latest_receipt.snapshot_sha256; assert.notEqual(T.shaA, T.shaB);
      await p.waitForFunction(x => document.querySelector('[data-dy="digest"]').textContent === x, T.shaB, {timeout: 15000});
      await p.fill('[data-dy="notes"]', NOTES_B); await p.click('[data-dy="draft-save"]');
      await p.waitForFunction(() => /已保存第 \d+ 版/.test(document.querySelector('[data-dy="draft-state"]').textContent));
      assert.equal((await ownPost(T.B)).draft.notes, NOTES_B);
      await hist(p, T.A);
      assert.equal(await text(p, "digest"), T.shaA);
      await p.fill('[data-dy="notes"]', NOTES_A);
      await p.fill('[data-dy="m-id"]', "cc-A-1"); await p.fill('[data-dy="m-plays"]', "12"); await p.click('[data-dy="m-add"]');
      await p.fill('[data-dy="m-id"]', "cc-A-half");
      assert.match(await text(p, "draft-state"), /未保存/);
      assert.notEqual((await ownPost(T.A)).draft.notes, NOTES_A, "A notes never reached the server");
    });
    await check("A task switch A -> B (history UI): only B's saved notes/digest, no A rows; B save + both handoffs carry zero A data", async () => {
      const p = T.o.page;
      await hist(p, T.B);
      assert.equal(await p.inputValue('[data-dy="notes"]'), NOTES_B);
      assert.match(await text(p, "draft-state"), /已保存第 \d+ 版/);
      assert.equal(await text(p, "digest"), T.shaB);
      assert.deepEqual(await rowIds(p), []);
      assert.equal(await p.isDisabled('[data-dy="handoff-manual"]'), true);
      assert.equal(await p.inputValue('[data-dy="m-id"]'), "", "half-typed A input does not bleed into B");
      await p.click('[data-dy="draft-save"]');
      await p.waitForFunction(() => /草稿已保存/.test(document.querySelector('[data-dy="status"]').textContent), null, {timeout: 15000});
      assert.equal(await p.inputValue('[data-dy="notes"]'), NOTES_B);
      assert.equal((await ownPost(T.B)).draft.notes, NOTES_B, "B save did not consume A's unsaved notes");
      assert.notEqual((await ownPost(T.A)).draft.notes, NOTES_A);
      const cli = await handoffVia(p, "handoff");
      assert.equal(cli.task_id, T.B); assert.equal(cli.cli_snapshot_bound, true); assert.equal(cli.pin.snapshot_sha256, T.shaB);
      assert.deepEqual(cli.manual_rows, []); assert.equal(cli.draft_notes, NOTES_B);
      await p.fill('[data-dy="m-id"]', "cc-B-1"); await p.fill('[data-dy="m-plays"]', "5"); await p.click('[data-dy="m-add"]');
      const man = await handoffVia(p, "handoff-manual");
      assert.equal(man.task_id, T.B); assert.deepEqual(man.manual_rows.map(r => r.post_id), ["cc-B-1"]); assert.equal(man.draft_notes, NOTES_B);
      const both = JSON.stringify([cli, man]); assert.ok(!both.includes("cc-A") && !both.includes(NOTES_A), "zero A data in B packets");
    });
    await check("A task switch B -> A (history UI): A's unsaved notes (still unsaved) and manual rows restored and handed off", async () => {
      const p = T.o.page;
      await hist(p, T.A);
      assert.equal(await p.inputValue('[data-dy="notes"]'), NOTES_A);
      assert.match(await text(p, "draft-state"), /未保存/);
      assert.equal(await text(p, "digest"), T.shaA);
      assert.deepEqual(await rowIds(p), ["cc-A-1"]);
      assert.equal(await p.inputValue('[data-dy="m-id"]'), "cc-A-half");
      const man = await handoffVia(p, "handoff-manual");
      assert.equal(man.task_id, T.A); assert.deepEqual(man.manual_rows.map(r => r.post_id), ["cc-A-1"]); assert.equal(man.draft_notes, NOTES_A);
      const cli = await handoffVia(p, "handoff");
      assert.equal(cli.task_id, T.A); assert.equal(cli.pin.snapshot_sha256, T.shaA);
      assert.deepEqual(cli.manual_rows.map(r => r.post_id), ["cc-A-1"]); assert.equal(cli.draft_notes, NOTES_A);
    });
    await check("A same-task reopen keeps dirty notes and manual rows", async () => {
      const p = T.o.page;
      await hist(p, T.A);
      assert.equal(await p.inputValue('[data-dy="notes"]'), NOTES_A);
      assert.match(await text(p, "draft-state"), /未保存/);
      assert.deepEqual(await rowIds(p), ["cc-A-1"]);
    });
    await check("A failed cross-task reopen A -> B (B digest mismatch) fails closed; A notes, rows and snapshot kept", async () => {
      const p = T.o.page; const glob = "**/api/tasks/" + T.B + "/own-post/evidence";
      await p.route(glob, async r => { const res = await r.fetch(); const j = await res.json(); j.snapshot.injected_tamper = 1; await r.fulfill({response: res, json: j}); });
      try { await hist(p, T.B, {expect: "fail"}); } finally { await p.unroute(glob); }
      await alertIs(p, "evidence_mismatch");
      assert.equal(await p.evaluate(() => window.DTDouyinReview.taskId()), T.A);
      assert.equal(await text(p, "digest"), T.shaA);
      assert.match(await text(p, "snapshot-state"), /只读，已过期/);
      assert.equal(await p.inputValue('[data-dy="notes"]'), NOTES_A);
      assert.match(await text(p, "draft-state"), /未保存/);
      assert.deepEqual(await rowIds(p), ["cc-A-1"]);
    });
    await check("A in-flight race: held A draft save + A refresh resolve after switch to B; B refresh runs meanwhile; B untouched", async () => {
      const p = T.o.page; let release; const held = new Promise(r => { release = r; });
      const globs = ["draft", "refresh"].map(s => "**/api/tasks/" + T.A + "/own-post/" + s);
      for (const g of globs) await p.route(g, async r => { await held; await r.continue().catch(() => {}); });
      try {
        await p.click('[data-dy="draft-save"]'); await p.click('[data-dy="refresh"]');
        assert.equal(await p.getAttribute('[data-dy="refresh"]', "aria-busy"), "true");
        await hist(p, T.B);
        assert.equal(await p.getAttribute('[data-dy="refresh"]', "aria-busy"), null, "A's flight does not mark B busy");
        assert.equal(await p.isDisabled('[data-dy="refresh"]'), false);
        await p.click('[data-dy="refresh"]'); await idle(p);
        T.shaB2 = (await ownPost(T.B)).latest_receipt.snapshot_sha256;
        await p.waitForFunction(x => document.querySelector('[data-dy="digest"]').textContent === x, T.shaB2, {timeout: 15000});
        const draftDone = p.waitForResponse(r => r.url().endsWith("/api/tasks/" + T.A + "/own-post/draft"), {timeout: 15000});
        const readDone = p.waitForResponse(r => r.url().endsWith("/api/tasks/" + T.A + "/own-post/refresh"), {timeout: 15000});
        release(); await Promise.all([draftDone, readDone]);
        await p.waitForTimeout(2500); // let A's operation polling and evidence fetch settle
      } finally { release(); for (const g of globs) await p.unroute(g); }
      assert.equal(await p.evaluate(() => window.DTDouyinReview.taskId()), T.B);
      assert.equal(await p.inputValue('[data-dy="notes"]'), NOTES_B);
      assert.match(await text(p, "draft-state"), /已保存第 \d+ 版/);
      assert.equal(await text(p, "digest"), T.shaB2);
      assert.equal(await p.getAttribute('[data-dy="refresh"]', "aria-busy"), null);
      assert.equal(await p.isHidden('[data-dy="alert"]'), true);
      assert.doesNotMatch(await text(p, "status"), /草稿已保存/);
      assert.deepEqual(await rowIds(p), ["cc-B-1"]);
      assert.equal((await ownPost(T.B)).draft.notes, NOTES_B, "B's saved draft untouched");
      assert.equal((await ownPost(T.A)).draft.notes, NOTES_A, "A's delayed save landed on A only");
      await hist(p, T.A);
      assert.equal(await p.inputValue('[data-dy="notes"]'), NOTES_A);
      assert.match(await text(p, "draft-state"), /已保存第 \d+ 版/, "A's late ack recorded against A");
      assert.deepEqual(await rowIds(p), ["cc-A-1"]);
    });
    await check("A refresh A -> B -> A before A's held flight settles: no stuck aria-busy, new click not swallowed", async () => {
      const p = T.o.page; let release; const held = new Promise(r => { release = r; });
      const g = "**/api/tasks/" + T.A + "/own-post/refresh"; let n = 0;
      const notBusy = () => p.waitForFunction(() => !document.querySelector('[data-dy="refresh"]').hasAttribute("aria-busy"), null, {timeout: 15000});
      await p.route(g, async r => { if (n++ === 0) await held; await r.continue().catch(() => {}); });
      let sha;
      try {
        await p.click('[data-dy="refresh"]');
        assert.equal(await p.getAttribute('[data-dy="refresh"]', "aria-busy"), "true");
        await hist(p, T.B); await hist(p, T.A);
        assert.equal(await p.getAttribute('[data-dy="refresh"]', "aria-busy"), null, "superseded flight does not mark A busy");
        await p.click('[data-dy="refresh"]');
        await p.waitForFunction(() => /已读取并核验/.test(document.querySelector('[data-dy="status"]').textContent), null, {timeout: 15000});
        assert.equal(n, 2, "the new click started its own request instead of joining the superseded flight");
        await notBusy();
        sha = (await ownPost(T.A)).latest_receipt.snapshot_sha256;
        assert.equal(await text(p, "digest"), sha);
        const late = p.waitForResponse(r => r.url().endsWith("/api/tasks/" + T.A + "/own-post/refresh"), {timeout: 15000});
        release(); await late; await p.waitForTimeout(2500); // let the superseded flight's polling settle
        assert.equal(await p.getAttribute('[data-dy="refresh"]', "aria-busy"), null, "settled superseded flight leaves no stuck busy");
        assert.equal(await text(p, "digest"), sha, "superseded flight renders nothing");
      } finally { release(); await p.unroute(g); }
      assert.equal(await p.evaluate(() => window.DTDouyinReview.taskId()), T.A);
      assert.equal(await p.isHidden('[data-dy="alert"]'), true);
      assert.doesNotMatch(await text(p, "snapshot-state"), /已过期/);
      await p.click('[data-dy="refresh"]'); await notBusy();
      const sha2 = (await ownPost(T.A)).latest_receipt.snapshot_sha256;
      await p.waitForFunction(x => document.querySelector('[data-dy="digest"]').textContent === x, sha2, {timeout: 15000});
      assert.equal(await p.inputValue('[data-dy="notes"]'), NOTES_A);
      assert.deepEqual(await rowIds(p), ["cc-A-1"]);
    });
    await check("A out-of-order draft acks: a late lower-revision reply neither downgrades the revision nor marks saved notes unsaved", async () => {
      const p = T.o.page; let release, landed; const held = new Promise(r => { release = r; }), done = new Promise(r => { landed = r; });
      const g = "**/api/tasks/" + T.A + "/own-post/draft"; let n = 0;
      await p.route(g, async r => { if (n++ === 0) { const res = await r.fetch(); await held; await r.fulfill({response: res}).catch(() => {}); landed(); } else await r.continue().catch(() => {}); });
      const R = (await ownPost(T.A)).draft.revision;
      const saved = v => p.waitForFunction(x => document.querySelector('[data-dy="draft-state"]').textContent === "已保存第 " + x + " 版。", v, {timeout: 15000});
      try {
        await p.fill('[data-dy="notes"]', "A-r1"); await p.click('[data-dy="draft-save"]');
        for (let i = 0; i < 100 && (await ownPost(T.A)).draft.revision !== R + 1; i++) await p.waitForTimeout(100);
        assert.equal((await ownPost(T.A)).draft.revision, R + 1, "save 1 reached the server; its reply is held");
        await p.fill('[data-dy="notes"]', "A-r2"); await p.click('[data-dy="draft-save"]');
        await p.waitForSelector('[data-dy="alert"]', {state: "visible", timeout: 15000}); // stale base -> real draft_conflict
        await p.click('[data-dy="draft-save"]'); await saved(R + 2);
        release(); await done; await p.waitForTimeout(800);
        assert.equal(await text(p, "draft-state"), "已保存第 " + (R + 2) + " 版。", "late rev " + (R + 1) + " ack did not downgrade");
        assert.equal(await p.inputValue('[data-dy="notes"]'), "A-r2");
      } finally { release(); await p.unroute(g); }
      await p.fill('[data-dy="notes"]', "A-r4"); await p.click('[data-dy="draft-save"]'); await saved(R + 3);
      const d = (await ownPost(T.A)).draft; assert.equal(d.revision, R + 3); assert.equal(d.notes, "A-r4");
      assert.equal(await p.isHidden('[data-dy="alert"]'), true, "next save after the late ack hits no bogus conflict");
    });
    await check("A hold-order: A's rev-2 ack lands while B active, then A's held older rev-1 summary never downgrades reopened A", async () => {
      const p = T.o.page;
      const saved = v => p.waitForFunction(x => document.querySelector('[data-dy="draft-state"]').textContent === "已保存第 " + x + " 版。", v, {timeout: 15000});
      const r1 = (await ownPost(T.A)).draft.revision + 1;
      await p.fill('[data-dy="notes"]', "A-hold-r1"); await p.click('[data-dy="draft-save"]'); await saved(r1);
      const d1 = (await ownPost(T.A)).draft; assert.equal(d1.revision, r1); assert.equal(d1.notes, "A-hold-r1");
      const bBefore = (await ownPost(T.B)).draft;
      let relSave, relGet, gotGet; const heldSave = new Promise(r => { relSave = r; }), heldGet = new Promise(r => { relGet = r; });
      const getFetched = new Promise(r => { gotGet = r; });
      const gSave = "**/api/tasks/" + T.A + "/own-post/draft", gGet = "**/api/tasks/" + T.A + "/own-post"; let nGet = 0, getRev = null;
      await p.route(gSave, async r => { await heldSave; await r.continue().catch(() => {}); }); // held before it reaches the server
      await p.route(gGet, async r => { if (r.request().method() !== "GET" || nGet++ !== 0) return r.continue().catch(() => {});
        const res = await r.fetch(); const j = await res.json(); getRev = j.draft.revision; gotGet();
        await heldGet; await r.fulfill({response: res, json: j}).catch(() => {}); });
      try {
        await p.fill('[data-dy="notes"]', "A-hold-r2"); await p.click('[data-dy="draft-save"]'); // rev-2 save held
        await hist(p, T.B);
        await p.evaluate(() => { document.querySelector('[data-dy="status"]').textContent = ""; });
        await p.click('nav button[data-view="tasks"]'); await p.click('#task-rows button[data-task-id="' + T.A + '"]');
        await getFetched; assert.equal(getRev, r1, "captured A summary is the real rev-1 server response");
        assert.equal(await p.evaluate(() => window.DTDouyinReview.taskId()), T.B, "B still active while A's summary is held");
        const ack = p.waitForResponse(r => r.url().endsWith("/api/tasks/" + T.A + "/own-post/draft"), {timeout: 15000});
        relSave(); const ackRes = await ack; assert.equal(ackRes.status(), 200);
        const aj = await ackRes.json(); assert.equal((aj.draft || aj).revision, r1 + 1);
        assert.equal(await p.evaluate(() => window.DTDouyinReview.taskId()), T.B, "rev-2 ack landed while B active");
        relGet();
        await p.waitForFunction(x => window.DTDouyinReview.taskId() === x &&
          /已重新打开任务/.test(document.querySelector('[data-dy="status"]').textContent), T.A, {timeout: 15000});
      } finally { relSave(); relGet(); await p.unroute(gSave); await p.unroute(gGet); }
      assert.equal(await text(p, "draft-state"), "已保存第 " + (r1 + 1) + " 版。", "stale rev-1 summary did not downgrade the saved label");
      assert.equal(await p.inputValue('[data-dy="notes"]'), "A-hold-r2", "stale rev-1 summary did not overwrite acked notes");
      const man = await handoffVia(p, "handoff-manual");
      assert.equal(man.task_id, T.A); assert.equal(man.draft_notes, "A-hold-r2");
      const next = p.waitForResponse(r => r.url().endsWith("/api/tasks/" + T.A + "/own-post/draft"), {timeout: 15000});
      await p.fill('[data-dy="notes"]', "A-hold-r3"); await p.click('[data-dy="draft-save"]');
      const nr = await next;
      assert.equal(nr.request().postDataJSON().revision, r1 + 1, "next save submits base rev 2");
      assert.equal(nr.status(), 200); const nj = await nr.json(); assert.equal((nj.draft || nj).revision, r1 + 2);
      await saved(r1 + 2);
      const dA = (await ownPost(T.A)).draft; assert.equal(dA.revision, r1 + 2); assert.equal(dA.notes, "A-hold-r3");
      assert.equal(await p.isHidden('[data-dy="alert"]'), true, "no draft_conflict alert");
      assert.deepEqual((await ownPost(T.B)).draft, bBefore, "B's server draft untouched");
      await hist(p, T.B);
      assert.equal(await p.inputValue('[data-dy="notes"]'), NOTES_B);
      assert.match(await text(p, "draft-state"), /已保存第 \d+ 版/);
      assert.deepEqual(await rowIds(p), ["cc-B-1"]);
      await T.o.ctx.close();
    });

    for (const [label, opts] of [["desktop 1320x900 light", {}], ["narrow 768x840 dark", {viewport: {width: 768, height: 840}, scheme: "dark"}],
      ["mobile 390x844 touch reduced-motion dark", {viewport: {width: 390, height: 844}, touch: true, motion: "reduce", scheme: "dark"}]]) {
      await check("A layout " + label + ": no overflow, ≥44px targets, contrast ≥4.5, scheme/motion honoured", async () => {
        const o = await open(srv.origin, {...opts, label});
        await gotoVideo(o.page);
        if (opts.touch) await o.page.tap("#workspace-video-douyin-review"); else await o.page.check("#workspace-video-douyin-review");
        await o.page.waitForFunction(() => /^[0-9a-f]{32}$/.test(window.DTDouyinReview.taskId() || ""));
        if (opts.touch) await o.page.tap('[data-dy="refresh"]'); else await o.page.click('[data-dy="refresh"]');
        await idle(o.page);
        const m = await o.page.evaluate(() => ({over: document.documentElement.scrollWidth - document.documentElement.clientWidth,
          host: (() => { const h = document.getElementById("workspace-video-douyin"); return h.scrollWidth - h.clientWidth; })(),
          small: [...document.querySelectorAll("#workspace-video-douyin button:not([hidden])")].filter(b => b.offsetParent && b.getBoundingClientRect().height < 44).length,
          dark: matchMedia("(prefers-color-scheme: dark)").matches, reduce: matchMedia("(prefers-reduced-motion: reduce)").matches}));
        assert.ok(m.over <= 1, "page overflow " + m.over); assert.ok(m.host <= 1, "panel overflow " + m.host); assert.equal(m.small, 0);
        assert.equal(m.dark, opts.scheme === "dark"); assert.equal(m.reduce, opts.motion === "reduce");
        await o.page.fill('[data-dy="m-id"]', "cc-layout"); await o.page.fill('[data-dy="m-plays"]', "1");
        if (opts.touch) await o.page.tap('[data-dy="m-add"]'); else await o.page.click('[data-dy="m-add"]');
        assert.equal(await o.page.isDisabled('[data-dy="handoff-manual"]'), false);
        const c = await o.page.evaluate(contrastProbe, [...CONTRAST_SELECTORS, '[data-dy="handoff-manual"]', "#dy-manual-handoff-note"]);
        const measured = c.filter(x => !x.skipped);
        contrastLog.push({label, min: Math.min(...measured.map(x => x.ratio)), measured: measured.length});
        assert.equal(measured.filter(x => x.ratio < 4.5).length, 0, "low contrast " + JSON.stringify(measured.filter(x => x.ratio < 4.5)));
        await o.ctx.close();
      });
    }
    await check("A screen-reader semantics: live regions, landmarks, aria-busy, non-color labels, keyboard activation", async () => {
      const o = await open(srv.origin, {label: "screen-reader"}); const p = o.page;
      await gotoVideo(p); await p.check("#workspace-video-douyin-review");
      await p.waitForFunction(() => /^[0-9a-f]{32}$/.test(window.DTDouyinReview.taskId() || ""));
      const sem = await p.evaluate(() => {
        const q = s => document.querySelector(s); const host = q("#workspace-video-douyin");
        const bound = el => { const id = el.getAttribute("aria-labelledby"); const h = id && document.getElementById(id); return Boolean(h && h.textContent.trim()); };
        const secs = [...host.querySelectorAll("section")];
        return {status: {role: q('[data-dy="status"]').getAttribute("role"), live: q('[data-dy="status"]').getAttribute("aria-live")},
          alertRole: q('[data-dy="alert"]').getAttribute("role"), hostLabelled: bound(host),
          sections: secs.length, sectionsLabelled: secs.filter(bound).length,
          manualHandoffDescribedBy: q('[data-dy="handoff-manual"]').getAttribute("aria-describedby"),
          manualNoteText: (document.getElementById("dy-manual-handoff-note") || {}).textContent || ""};
      });
      assert.deepEqual(sem.status, {role: "status", live: "polite"}); assert.equal(sem.alertRole, "alert");
      assert.equal(sem.hostLabelled, true); assert.ok(sem.sections >= 6); assert.equal(sem.sectionsLabelled, sem.sections);
      assert.equal(sem.manualHandoffDescribedBy, "dy-manual-handoff-note"); assert.ok(sem.manualNoteText.length > 0);
      await p.evaluate(() => { window.__busy = []; new MutationObserver(() => window.__busy.push(document.querySelector('[data-dy="refresh"]').getAttribute("aria-busy")))
        .observe(document.querySelector('[data-dy="refresh"]'), {attributes: true, attributeFilter: ["aria-busy"]}); });
      await p.focus('[data-dy="refresh"]'); await p.keyboard.press("Enter"); await idle(p);
      const busy = await p.evaluate(() => ({seen: window.__busy, now: document.querySelector('[data-dy="refresh"]').getAttribute("aria-busy")}));
      assert.ok(busy.seen.includes("true"), "aria-busy=true during refresh"); assert.equal(busy.now, null);
      await p.fill('[data-dy="m-id"]', "cc-sr"); await p.fill('[data-dy="m-plays"]', ""); await p.focus('[data-dy="m-add"]'); await p.keyboard.press("Enter");
      assert.equal(await p.evaluate(() => document.activeElement.dataset.dy), "m-id", "focus returns to 作品 ID after add");
      assert.match(await p.locator('[data-dy="m-list"]').innerText(), /不可用|未填写/);
      await p.focus('[data-dy="handoff-manual"]'); await p.keyboard.press("Space");
      await p.waitForFunction(() => !document.querySelector('[data-dy="handoff-wrap"]').hidden, null, {timeout: 5000});
      const unit = [core.fieldText(core.field({status: "unavailable", reason: "x"}, "douyin-open-cli")), core.fieldText(core.field(0, "douyin-open-cli"))];
      assert.notEqual(unit[0], unit[1]); assert.match(unit[1], /0/);
      Object.assign(sr, sem, {ariaBusy: busy, nonColorLabels: {unavailable: unit[0], measuredZero: unit[1]},
        keyboard: {refreshEnter: true, manualAddEnterFocusReturn: "m-id", manualOnlyHandoffSpace: true,
          skipLinkToRadio: results.some(r => r.pass && r.name.startsWith("A keyboard"))}});
      await o.ctx.close();
    });
    await check("A zero external requests and zero page errors across all contexts", async () => {
      assert.equal(traffic.external.length, 0, [...new Set(traffic.external)].join(","));
      assert.equal(pageErrors.length, 0, pageErrors.slice(0, 5).join(" | "));
    });
  } finally {
    await browser.close();
    await stop(srv);
    for (const c of servers) c.kill();
    try { fs.rmSync(tmp, {recursive: true, force: true}); } catch { /* best effort */ }
  }
  const pass = results.filter(r => r.pass).length;
  console.log(JSON.stringify({layer: "real-server-browser", pass, fail: results.length - pass, total: results.length,
    externalRequests: traffic.external.length, loopbackRequests: traffic.loopback, pageErrors: pageErrors.length, contrast: contrastLog, screenReader: sr,
    partA: {pass: results.filter(r => r.pass && r.name.startsWith("A ")).length, total: results.filter(r => r.name.startsWith("A ")).length},
    partB: {pass: results.filter(r => r.pass && r.name.startsWith("B ")).length, total: results.filter(r => r.name.startsWith("B ")).length},
    failures: results.filter(r => !r.pass).map(r => ({name: r.name, error: r.error.split("\n").slice(0, 4).join(" | ")}))}));
  process.exit(results.length === pass ? 0 : 1);
})().catch(e => { console.error(e); for (const c of servers) c.kill(); process.exit(2); });
