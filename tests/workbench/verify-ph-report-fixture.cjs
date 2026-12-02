"use strict";

// Sealed PH report fixture (Unified Draft v2, on F1b 7976257). Runs the PH report paths end to end through the real
// server in customer mode and in preview (QA/test) mode, each twice from a fresh throwaway profile:
//   PH eight-section report -> PH director intake        (workflow_teardown_report.py:292, 323, 339)
//   warehouse stock record   -> mall stock intake         (workflow_shop_stock_handoff.py:127, 129)
//   FastMoss stock check     -> PH mall stock readback    (workflow_ph_stock_readback.py:88)
//   poster version delivery  -> PH shop archive takeout   (workflow_poster_delivery.py:178, 263)
// Two upstream records are seeded into each throwaway profile, not produced by the server, and the run says so:
// the PH clip frame task (producing it needs FFmpeg, which is not installed and may not be added) and one saved
// PH P02 poster version (header-valid PNG/PSD stand-ins; no Photoshop render).
// Evidence per line: a test-only sitecustomize (fixtures/ph-report/net-guard) reports the first execution of each
// target line from inside the server process (sys.monitoring), and the mode's wording is asserted in the stored bytes.
// Sealed: Python and Node network guards refuse any non-loopback connect or lookup (self-tested first); Python writes
// outside the run's profile are reported and fail the run; the worktree status and the temp folder are compared before
// and after. Saved reports: downloads equal the stored bytes, receipts hash those bytes, and a restarted server on the
// same profile serves the same bytes after re-checking them. Node built-ins and project Python only. Never touches 8788.
// Self-tests of the fixture's own failure paths (off by default; each must exit non-zero):
//   PHFX_SELFTEST_FAULT=restart-drop-report   the restarted server's PH report record loses its "report" download
//   PHFX_SELFTEST_FAULT=standin-exit-timeout  the customer stand-in's exit is not observed before the deadline
//   PHFX_GIT=<missing file>                   no usable git: refused (exit 2) before any profile or server exists

const guard = require("./fixtures/ph-report/net-guard.cjs");
const assert = require("node:assert/strict");
const {spawn, spawnSync} = require("node:child_process");
const crypto = require("node:crypto");
const dns = require("node:dns");
const fs = require("node:fs");
const http = require("node:http");
const net = require("node:net");
const os = require("node:os");
const path = require("node:path");
const zlib = require("node:zlib");
const isolation = require("./qa-isolation.cjs");
const standIn = require("./customer-stand-in.cjs");

let customerPlan;
let previewPlan;
let python;
let git;
const FAULTS = ["restart-drop-report", "standin-exit-timeout"];
const FAULT = process.env.PHFX_SELFTEST_FAULT || "";
try {
  if (process.argv.length > 2) throw new isolation.IsolationRefused("usage", "This script takes no options; it picks its own profiles and ports.");
  if (FAULT && !FAULTS.includes(FAULT)) throw new isolation.IsolationRefused("usage", "PHFX_SELFTEST_FAULT must be unset or one of " + FAULTS.join(", ") + ".");
  // The worktree comparison is part of the seal, so a usable git is required before anything starts.
  git = findGit();
  if (!git) throw new isolation.IsolationRefused("git_missing", "No usable git (PHFX_GIT if set, else git on PATH, else the bundled runtime git); the worktree check cannot be skipped.");
  const inside = spawnSync(git, ["-C", path.resolve(__dirname, "..", ".."), "rev-parse", "--is-inside-work-tree"], {encoding: "utf8", windowsHide: true});
  if (inside.status !== 0 || inside.stdout.trim() !== "true") throw new isolation.IsolationRefused("git_missing", "git cannot read the worktree: " + String(inside.stderr || "").trim());
  customerPlan = isolation.refuseUnsafe([], undefined, {profileKind: "customer"});
  previewPlan = isolation.refuseUnsafe([], undefined, {profileKind: "preview"});
  python = isolation.requireServerInputs();
} catch (error) {
  if (!(error instanceof isolation.IsolationRefused)) throw error;
  console.error("REFUSED " + error.code + ": " + error.message);
  process.exit(2);
}
// ---- Nothing above this line writes. ----

const registry = customerPlan.registry;
const PROJECT = path.resolve(__dirname, "..", "..");
const TOOL_DIR = path.join(PROJECT, "tools", "dt-client-poster-mvp");
const GUARD_DIR = path.join(__dirname, "fixtures", "ph-report", "net-guard");
const NODE_GUARD = path.join(__dirname, "fixtures", "ph-report", "net-guard.cjs");
const runTag = "phfx" + crypto.randomBytes(4).toString("hex");
const sha = bytes => crypto.createHash("sha256").update(bytes).digest("hex");
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const SYNTHETIC = "synthetic_offline";
let checks = 0;
const running = [];

function pass(name, detail) {
  checks += 1;
  console.log("PASS " + name + (detail === undefined ? "" : " | " + JSON.stringify(detail)));
}

// ---- Target lines and the wording each mode must store ----

const LINES = {
  "workflow_poster_delivery.py": {178: ["say(", "未在本次打包测试复测"], 263: ["say(", "测试收件岗位"]},
  "workflow_shop_stock_handoff.py": {127: ["say(", "合成离线测试。"], 129: ["say(", "测试岗位 "]},
  "workflow_ph_stock_readback.py": {88: ["say(", "商城测试收件角色"]},
  "workflow_teardown_report.py": {292: ["say(", "合成测试素材"], 323: ["say(", "本机测试角色回执。"],
    339: ["closing_line", "本机测试角色回执。"]},
};
const REQUIRED_LINES = ["workflow_poster_delivery.py:178", "workflow_poster_delivery.py:263",
  "workflow_shop_stock_handoff.py:127", "workflow_shop_stock_handoff.py:129", "workflow_ph_stock_readback.py:88",
  "workflow_teardown_report.py:292"];
const ALL_LINES = Object.entries(LINES).flatMap(([file, rows]) => Object.keys(rows).map(line => file + ":" + line));
const WORDS = {
  292: {preview: "该原片明确为合成测试素材，未验证发布、母语、商品、商业许可或转化。",
    customer: "该原片明确为合成素材，未验证发布、母语、商品、商业许可或转化。"},
  323: {preview: "本机测试角色回执。原音画、商品关联、实际 COD、成交、母语或发布均未确认。",
    customer: "本机角色回执。原音画、商品关联、实际 COD、成交、母语或发布均未确认。"},
  127: {preview: "合成离线测试。商城正库存仅可形成此流程的本机上架草稿。",
    customer: "合成离线流程。商城正库存仅可形成此流程的本机上架草稿。"},
  129: {preview: "测试岗位 ", customer: "岗位 "},
  88: {preview: "商城测试收件角色", customer: "商城收件角色"},
  178: {preview: "按清单核对尺寸与哈希。字体二进制文件未包含，Photoshop 应用内兼容性未在本次打包测试复测。",
    customer: "按清单核对尺寸与哈希。字体二进制文件未包含，Photoshop 应用内兼容性未在本次打包时复测。"},
  263: {preview: "测试收件岗位", customer: "收件岗位"},
};

// F1b CUSTOMER_ALLOWED at 7976257, copied verbatim (keys only) and checked against verify-customer-mode-surfaces.cjs
// below, so this fixture can neither widen nor drift from it.
const WORDING = /预览|测试/;
const CUSTOMER_ALLOWED = ["结果预览", "下载商详预览", "转写文本预览", "没有可预览的成品", "模板预览", "Manila 预览",
  "不同测试值", "测试假设", "单变量测试", "测试许可", "本地制作测试", "测试组", "可复用测试", "可比测试口径",
  "测试物料", "测试的对照组", "测试草案", "测试未执行", "测试情绪假设"];
const residue = text => CUSTOMER_ALLOWED.reduce((left, phrase) => left.split(phrase).join(""), text);
const stringsIn = value => typeof value === "string" ? [value]
  : Array.isArray(value) ? value.flatMap(stringsIn)
  : value && typeof value === "object" ? Object.entries(value).flatMap(([key, item]) => [key, ...stringsIn(item)]) : [];

function staticChecks() {
  const surfaces = fs.readFileSync(path.join(__dirname, "verify-customer-mode-surfaces.cjs"), "utf8");
  const block = /const CUSTOMER_ALLOWED = new Map\(\[([\s\S]*?)\n\]\);/.exec(surfaces);
  assert(block, "CUSTOMER_ALLOWED not found in verify-customer-mode-surfaces.cjs");
  const keys = [...block[1].matchAll(/\["([^"]+)",/g)].map(match => match[1]);
  assert.deepEqual(keys, CUSTOMER_ALLOWED, "this fixture's CUSTOMER_ALLOWED differs from the F1b list");
  pass("customer allow-list equals F1b CUSTOMER_ALLOWED", {phrases: keys.length});
  const at = {};
  for (const [file, rows] of Object.entries(LINES)) {
    const source = fs.readFileSync(path.join(TOOL_DIR, file), "utf8").split(/\r?\n/);
    for (const [line, parts] of Object.entries(rows)) {
      const text = source[Number(line) - 1] || "";
      assert(parts.every(part => text.includes(part)), file + ":" + line + " no longer holds " + JSON.stringify(parts)
        + ": " + JSON.stringify(text.trim()));
      at[file + ":" + line] = text.trim().slice(0, 60);
    }
  }
  pass("target lines hold the expected say() calls", {lines: Object.keys(at).length});
}

// ---- Seal: guards, self-tests, worktree and temp snapshots ----

const childEnv = profileDir => ({...process.env, PYTHONPATH: GUARD_DIR, PHFX_GUARD: "1", PHFX_PROFILE: profileDir || "",
  PHFX_TOOL_DIR: TOOL_DIR, PHFX_LINES: ALL_LINES.join(","),
  NODE_OPTIONS: ((process.env.NODE_OPTIONS || "") + " --require " + JSON.stringify(NODE_GUARD.split(path.sep).join("/"))).trim()});

function guardSelfTest() {
  // Node, in this process: connect and lookup to a documentation address are refused before any packet is sent.
  assert.equal(guard.active, true);
  assert.throws(() => net.connect({host: "192.0.2.1", port: 9}), {code: "PHFX_NET_DENIED"});
  assert.throws(() => net.connect(9, "192.0.2.1"), {code: "PHFX_NET_DENIED"});
  assert.throws(() => dns.lookup("example.invalid", () => {}), {code: "PHFX_NET_DENIED"});
  // Node, child process with the guard from NODE_OPTIONS.
  const env = childEnv(null);
  const node = spawnSync(process.execPath, ["-e", "require('node:net').connect(9, '192.0.2.1')"],
    {env, cwd: os.tmpdir(), encoding: "utf8", windowsHide: true, timeout: 30000});
  assert.notEqual(node.status, 0, "child Node connected to 192.0.2.1");
  assert.match(node.stderr, /PHFX-NET node active/);
  assert.match(node.stderr, /PHFX-NET deny node connect 192\.0\.2\.1/);
  // Python, child process with the guard as sitecustomize: lookup and raw connect refused, loopback still allowed.
  const code = [
    "import socket",
    "out = []",
    "for name, act in (('lookup', lambda: socket.create_connection(('192.0.2.1', 9), timeout=2)),",
    "                  ('connect', lambda: socket.socket().connect(('192.0.2.1', 9))),",
    "                  ('name', lambda: socket.gethostbyname('example.invalid'))):",
    "    try:",
    "        act(); out.append(name + ':CONNECTED')",
    "    except PermissionError as error:",
    "        out.append(name + ':DENIED' if 'PHFX' in str(error) else name + ':OTHER')",
    "s = socket.socket(); s.bind(('127.0.0.1', 0)); s.listen(1)",
    "c = socket.create_connection(s.getsockname(), timeout=2); out.append('loopback:OK'); c.close(); s.close()",
    "print(' '.join(out))",
  ].join("\n");
  const py = spawnSync(python, ["-B", "-c", code], {env, cwd: os.tmpdir(), encoding: "utf8", windowsHide: true, timeout: 60000});
  assert.equal(py.status, 0, "python guard self-test failed: " + py.stderr);
  assert.equal(py.stdout.trim(), "lookup:DENIED connect:DENIED name:DENIED loopback:OK");
  assert.match(py.stderr, /PHFX-NET active/);
  assert.match(py.stderr, /PHFX-NET deny socket\.getaddrinfo '192\.0\.2\.1'/);
  assert.match(py.stderr, /PHFX-NET deny socket\.connect \('192\.0\.2\.1', 9\)/);
  pass("network guards refuse non-loopback (self-test)", {node_in_process: 3, node_child: "denied", python: py.stdout.trim()});
}

function findGit() {
  // An explicit PHFX_GIT is used alone, so a wrong setting is refused instead of silently replaced.
  const candidates = process.env.PHFX_GIT ? [process.env.PHFX_GIT] : ["git",
    path.join(os.homedir(), ".cache", "codex-runtimes", "codex-primary-runtime", "dependencies", "native", "git", "cmd", "git.exe")];
  for (const file of candidates) {
    const probe = spawnSync(file, ["--version"], {encoding: "utf8", windowsHide: true});
    if (probe.status === 0) return file;
  }
  return null;
}

function worktreeState(git) {
  const run = spawnSync(git, ["-C", PROJECT, "status", "--porcelain=v1", "--untracked-files=all", "--ignored"],
    {encoding: "utf8", windowsHide: true});
  assert.equal(run.status, 0, "git status failed: " + run.stderr);
  return run.stdout;
}

const tempLeftovers = () => fs.readdirSync(os.tmpdir()).filter(name => name.includes(runTag));

// ---- Deterministic seeds (two upstream records the server cannot produce here) ----

const SEED_TIME = "2026-11-20T02:00:00Z";
const CLIP = "teardown-local-video-review";
const CLIP_ID = sha("phfx-seed-ph-clip-v1").slice(0, 32);
const POSTER_ID = sha("phfx-seed-ph-poster-p02-v1").slice(0, 32);
// SHA-256 over the sorted (path, sha256) list of every seeded file. Change only together with the seed builder.
const SEED_PIN = "63f7166e3baa2d8282b7ca226498bdd4101fe0eb303fa24b701e5a2ffc01a8a0";

function pngChunk(type, data) {
  const length = Buffer.alloc(4);
  length.writeUInt32BE(data.length);
  const body = Buffer.concat([Buffer.from(type, "ascii"), data]);
  const crc = Buffer.alloc(4);
  crc.writeUInt32BE(zlib.crc32(body) >>> 0);
  return Buffer.concat([length, body, crc]);
}

function png(width, height, shade) {
  const header = Buffer.alloc(13);
  header.writeUInt32BE(width, 0);
  header.writeUInt32BE(height, 4);
  header[8] = 8; // 8-bit greyscale
  const row = Buffer.alloc(width + 1, shade);
  row[0] = 0;
  const raw = Buffer.concat(new Array(height).fill(row));
  return Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), pngChunk("IHDR", header),
    pngChunk("IDAT", zlib.deflateSync(raw, {level: 9})), pngChunk("IEND", Buffer.alloc(0))]);
}

function psdHeaderOnly(width, height) {
  // Header (26 bytes) plus empty colour-mode, resource and layer sections. Only the header is read here.
  const out = Buffer.alloc(26 + 12 + 2);
  out.write("8BPS", 0, "ascii");
  out.writeUInt16BE(1, 4);
  out.writeUInt16BE(3, 12);
  out.writeUInt32BE(height, 14);
  out.writeUInt32BE(width, 18);
  out.writeUInt16BE(8, 22);
  out.writeUInt16BE(3, 24);
  return out;
}

const jpeg = n => Buffer.concat([Buffer.from([0xff, 0xd8, 0xff, 0xfe, 0x00, 0x12]),
  Buffer.from("PHFX frame " + String(n).padStart(3, "0") + "\0\0\0\0", "latin1").subarray(0, 16), Buffer.from([0xff, 0xd9])]);
const mp4 = () => Buffer.concat([Buffer.from([0, 0, 0, 0x18]), Buffer.from("ftypisom", "ascii"), Buffer.from([0, 0, 2, 0]),
  Buffer.from("isomiso2", "ascii"), Buffer.from([0, 0, 0, 0x1c]), Buffer.from("free", "ascii"),
  Buffer.from("PHFX synthetic local clip", "ascii").subarray(0, 20)]);
const json = value => Buffer.from(JSON.stringify(value), "utf8");

function seedFiles() {
  const files = {};
  // PH clip frame task, as teardown-local-video-review would leave it (synthetic local clip, three frames).
  const media = mp4();
  const frames = [[1, 1.0], [2, 2.5], [3, 4.5]].map(([n, seconds]) => {
    const bytes = jpeg(n);
    const file = "frame-" + String(n).padStart(3, "0") + ".jpg";
    files["tasks/" + CLIP_ID + "/teardown/" + file] = bytes;
    return {id: "F" + String(n).padStart(3, "0"), file, actual_seconds: seconds, target_seconds: seconds, sha256: sha(bytes)};
  });
  const clipResult = {task_id: CLIP_ID, site: "PH", tool_id: CLIP, source_name: "phfx-synthetic-clip.mp4",
    source_sha256: sha(media), source_kind_declared: "local_clip", synthetic_material: true, duration_seconds: 6,
    frames};
  const clipJson = json(clipResult);
  const clipReport = Buffer.from("# 菲律宾合成原片抽帧 · PHFX\n\n本机合成原片，3 帧，用于八段报告来源绑定。\n", "utf8");
  files["tasks/" + CLIP_ID + "/assets/asset-0.mp4"] = media;
  files["tasks/" + CLIP_ID + "/teardown/evidence.json"] = clipJson;
  files["tasks/" + CLIP_ID + "/teardown/report.md"] = clipReport;
  files["tasks/" + CLIP_ID + "/teardown/receipt.json"] = json({task_id: CLIP_ID, source_sha256: sha(media),
    artifacts: {json: {sha256: sha(clipJson)}, report: {sha256: sha(clipReport)}}});
  files["tasks/" + CLIP_ID + "/task.json"] = json({id: CLIP_ID, kind: "role_tool", site: "PH",
    title: "菲律宾合成原片抽帧 · PHFX", source: {tool_id: CLIP, assets: [{name: "phfx-synthetic-clip.mp4",
      file: "assets/asset-0.mp4", sha256: sha(media)}]},
    status: "ready", message: "已完成。", created_at: SEED_TIME, updated_at: SEED_TIME,
    request_id: "phfx-seed-ph-clip-v1", request_hash: sha("phfx-seed-ph-clip-v1"),
    local_files: {json: "teardown/evidence.json", report: "teardown/report.md", receipt: "teardown/receipt.json"},
    result: clipResult});

  // PH P02 poster, version 1, as a saved poster task would hold it (header-valid PNG/PSD stand-ins, 720x880).
  const [width, height] = [720, 880];
  const product = png(64, 64, 0x80);
  const original = png(width, height, 0xf0);
  const review = png(width, height, 0xe0);
  const psd = psdHeaderOnly(width, height);
  const title = "PHFX 海报标题";
  const font = "NotoSansSC-Regular";
  const layout = {task_id: POSTER_ID, site: "PH", id: "P02", scope: "local_poster", width, height, elements: [
    {id: "product", type: "image", role: "product", asset_sha256: sha(product)},
    {id: "title", type: "text", text: title, psdFontName: font, fontSize: 48}]};
  const manifest = {layoutId: "P02", width, height, original_png_sha256: sha(original),
    psd: {sha256: sha(psd), status: "EXPORTED_AND_READ_BACK"}, exportIntegrity: {pass: true},
    elementIds: ["product", "title"], layers: [{internalId: "product", asset: {sha256: sha(product)}},
      {internalId: "title", qualifiedReference: "P02/title"}],
    nativeText: {texts: [{text: title, style: {font: {name: font}}}]}};
  const art = "tasks/" + POSTER_ID + "/artwork/v1/";
  Object.assign(files, {
    ["tasks/" + POSTER_ID + "/product.png"]: product,
    [art + "original.png"]: original, [art + "layered.psd"]: psd, [art + "review-numbered.png"]: review,
    [art + "review-numbered.json"]: json({piece: "P02", artwork: {width, height},
      entries: [{internalId: "product"}, {internalId: "title"}]}),
    [art + "layout.json"]: json(layout), [art + "manifest.json"]: json(manifest),
    [art + "export-integrity.json"]: json({pass: true}),
  });
  files["tasks/" + POSTER_ID + "/task.json"] = json({id: POSTER_ID, site: "PH", title: "PHFX 海报",
    facts: "PHFX 合成商品事实", source: {kind: "local_upload", name: "product.png", sha256: sha(product)},
    status: "ready", message: "海报已保存在本机。", created_at: SEED_TIME, updated_at: SEED_TIME,
    request_id: "phfx-seed-ph-poster-v1", request_hash: sha("phfx-seed-ph-poster-v1"),
    run: {mode: "user_copy", workflow: {copy_route: "USER"}},
    versions: [{version: 1, piece: "P02", selected_elements: [{id: "P02/title", text: title}],
      files: {png: "artwork/v1/original.png", psd: "artwork/v1/layered.psd", review: "artwork/v1/review-numbered.png"}}]});
  return files;
}

function writeSeeds(profileDir) {
  const files = seedFiles();
  for (const [rel, bytes] of Object.entries(files)) {
    const target = path.join(profileDir, ...rel.split("/"));
    fs.mkdirSync(path.dirname(target), {recursive: true});
    fs.writeFileSync(target, bytes, {flag: "wx"});
  }
  const digest = sha(Object.keys(files).sort().map(rel => rel + "\t" + sha(files[rel])).join("\n"));
  for (const text of Object.values(files).map(bytes => bytes.toString("utf8"))) {
    assert(!WORDING.test(text), "seed files must not carry 预览/测试");
  }
  return {count: Object.keys(files).length, digest};
}

// ---- Server, stand-in, HTTP ----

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
        let parsed = null;
        if (/json/.test(res.headers["content-type"] || "")) {
          try { parsed = JSON.parse(buffer.toString("utf8")); } catch {}
        }
        resolve({status: res.statusCode, buffer, json: parsed});
      });
    });
    request.on("timeout", () => request.destroy(new Error(method + " " + pathname + " timed out")));
    request.on("error", reject);
    if (data) request.write(data);
    request.end();
  });
}

function startStandIn() {
  const child = spawn(process.execPath, [path.join(__dirname, "customer-stand-in.cjs"), "0", "success"],
    {stdio: ["ignore", "pipe", "pipe"], windowsHide: true, env: childEnv(null)});
  const exited = new Promise(resolve => child.once("exit", code => resolve(code)));
  let stderr = "";
  child.stderr.on("data", chunk => { stderr += chunk; });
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
  return {child, exited, ready, stderr: () => stderr};
}

async function boot(entry, phase, standOrigin) {
  const port = await isolation.freePort(registry);
  const saved = {...process.env};
  Object.assign(process.env, childEnv(entry.profile.dir));
  let server;
  try {
    server = isolation.startServer({python, profile: entry.profile.dir, port, registry,
      customer: entry.kind === "customer" ? {catalogFixture: standOrigin} : null});
  } finally {
    for (const key of Object.keys(process.env)) if (!(key in saved)) delete process.env[key];
    Object.assign(process.env, saved);
  }
  const record = {phase, port, server, stderr: ""};
  server.child.stderr.on("data", chunk => { record.stderr += chunk; });
  entry.servers.push(record);
  const origin = await server.ready;
  const session = (await call(origin, "GET", "/api/session")).json;
  assert.equal(session.profile, entry.profile.name, entry.kind + ": the server is not using this run's profile");
  assert(session.profile.startsWith(isolation.qaPrefixFor(registry, entry.kind)));
  assert.equal(session.model_workspace_customer, entry.kind === "customer", entry.kind + ": model_workspace_customer");
  assert.equal(session.model_workspace_preview, entry.kind === "preview", entry.kind + ": model_workspace_preview");
  record.origin = origin;
  return record;
}

async function readback(origin, id) {
  const res = await call(origin, "GET", "/api/tasks/" + id);
  assert.equal(res.status, 200, "GET /api/tasks/" + id + " returned " + res.status);
  return res.json.task ?? res.json;
}

async function createRole(label, origin, tool, input) {
  const res = await call(origin, "POST", "/api/tasks/role", {tool_id: tool, site: "PH", input, media: [],
    request_id: "phfx-" + crypto.randomUUID()});
  assert([200, 202].includes(res.status), label + ": create returned " + res.status + " " + JSON.stringify(res.json?.error || null));
  const id = res.json.task.id;
  let task = res.json.task;
  const deadline = Date.now() + 120000;
  while (task.status !== "ready" && !/fail|error|interrupt/.test(task.status) && Date.now() < deadline) {
    await sleep(200);
    task = await readback(origin, id);
  }
  assert.equal(task.status, "ready", label + ": task " + id + " is " + task.status + ": " + task.message);
  return task;
}

// Downloads every artifact twice; both must equal the stored file the task names.
async function artifacts(label, entry, origin, task) {
  const stored = JSON.parse(fs.readFileSync(path.join(entry.profile.dir, "tasks", task.id, "task.json"), "utf8"));
  const files = {};
  const downloaded = [];
  // A saved poster task has no local_files; its version files are checked on disk only (the role tools read them).
  const named = stored.local_files || Object.fromEntries(Object.entries(stored.versions?.[0]?.files || {})
    .map(([kind, rel]) => ["v1-" + kind, rel]));
  for (const [kind, rel] of Object.entries(named)) {
    const bytes = fs.readFileSync(path.join(entry.profile.dir, "tasks", task.id, ...rel.split("/")));
    files[kind] = bytes;
    if (!task.artifacts?.[kind]) continue;
    for (const round of [1, 2]) {
      const got = await call(origin, "GET", task.artifacts[kind]);
      assert.equal(got.status, 200, label + ": download " + kind + " (" + round + ") returned " + got.status);
      assert(got.buffer.equals(bytes), label + ": download " + kind + " (" + round + ") differs from the stored " + rel);
    }
    downloaded.push(kind);
  }
  if (stored.local_files) {
    for (const kind of Object.keys(stored.local_files)) assert(task.artifacts?.[kind], label + ": no download for " + kind);
  }
  const receipt = files.receipt ? JSON.parse(files.receipt) : {};
  if ("report_sha256" in receipt) assert.equal(receipt.report_sha256, sha(files.report), label + ": receipt report_sha256");
  if ("result_sha256" in receipt) assert.equal(receipt.result_sha256, sha(files.json), label + ": receipt result_sha256");
  if ("bundle_sha256" in receipt) assert.equal(receipt.bundle_sha256, sha(files.bundle), label + ": receipt bundle_sha256");
  return {files, downloaded, localFiles: named, message: stored.message, title: stored.title};
}

function reportLines(files) {
  return files.report.toString("utf8").replace(/\n$/, "").split("\n");
}

// ---- One mode, one run ----

async function runMode(kind, ordinal, standOrigin) {
  const plan = kind === "customer" ? customerPlan : previewPlan;
  const profile = isolation.createProfile(plan, runTag);
  const entry = {kind, ordinal, profile, servers: []};
  running.push(entry);
  const label = kind + " run " + ordinal;
  const seeds = writeSeeds(profile.dir);
  assert.equal(seeds.digest, SEED_PIN, label + ": seed bytes differ from the pinned seed");
  const first = await boot(entry, "create", standOrigin);
  const origin = first.origin;
  const w = key => WORDS[key][kind];
  const steps = [];
  const keep = async (step, tool, task) => {
    const got = await artifacts(label + " " + step, entry, origin, task);
    steps.push({step, tool, id: task.id, ...got});
    return got;
  };

  // Seeds are served and re-checked like saved tasks.
  for (const id of [CLIP_ID]) await keep("seed clip", CLIP, await readback(origin, id));

  // 1. PH eight-section report -> PH director intake.
  const report = await createRole(label + " PH report", origin, "ph-teardown-eight-section-report", phReportInput());
  const reportFiles = (await keep("ph report", "ph-teardown-eight-section-report", report)).files;
  assert(reportLines(reportFiles).includes(w(292)), label + ": PH report lacks the line 292 wording " + w(292));
  const intake = await createRole(label + " PH intake", origin, "ph-director-eight-section-intake", {site: "PH",
    scope: SYNTHETIC, job_id: "PHFX-TD-INTAKE-1", report_task_id: report.id, report_revision: 1,
    report_sha256: sha(reportFiles.json), receipt_sha256: sha(reportFiles.receipt), recipient: "tiktok-video-director",
    purpose: "internal_director_reference"});
  const intakeFiles = (await keep("ph intake", "ph-director-eight-section-intake", intake)).files;
  assert.equal(JSON.parse(intakeFiles.json).closing_line, w(323), label + ": intake closing_line (line 323)");
  assert.equal(reportLines(intakeFiles).pop(), w(323), label + ": intake report last line (line 339)");

  // 2. Warehouse stock record -> mall stock intake.
  const common = {site: "PH", scope: SYNTHETIC, warehouse_id: "PHFX-WH-1", sku_id: "PHFX-SKU-1", revision: 1};
  const at = "2026-11-21T10:00:00+08:00";
  const warehouse = await createRole(label + " warehouse", origin, "warehouse-listing-stock-record", {...common,
    job_id: "PHFX-WAREHOUSE-1", owner: "PHFX-WAREHOUSE", as_of: at, expires_at: "2026-11-21T12:00:00+08:00",
    count: {...common, source_ref: "PHFX-COUNT", observed_at: at, units: 24},
    reservation: {...common, source_ref: "PHFX-RESERVE", observed_at: at, units: 6}});
  const warehouseLines = reportLines((await keep("warehouse", "warehouse-listing-stock-record", warehouse)).files);
  const shop = await createRole(label + " mall intake", origin, "shop-listing-stock-intake", {...common,
    job_id: "PHFX-MALL-1", owner: "PHFX-MALL", as_of: at, warehouse_task_id: warehouse.id});
  const shopLines = reportLines((await keep("mall intake", "shop-listing-stock-intake", shop)).files);
  for (const [which, lines, owner] of [["warehouse", warehouseLines, "PHFX-WAREHOUSE"], ["mall", shopLines, "PHFX-MALL"]]) {
    assert.equal(lines[2], w(127), label + " " + which + ": line 127 wording");
    assert.equal(lines[4], w(129) + owner + " · " + at, label + " " + which + ": line 129 wording");
  }
  assert.equal(JSON.parse(steps.at(-1).files.json).available_units, 18, label + ": mall net units");

  // 3. FastMoss stock check (synthetic) -> PH mall stock readback.
  const stock = await createRole(label + " stock check", origin, "fastmoss-stock-reconciliation", fastmossInput());
  const stockFiles = (await keep("stock check", "fastmoss-stock-reconciliation", stock)).files;
  const snapshot = stock.result.result.source.canonical_payload_sha256;
  const readbackTask = await createRole(label + " stock readback", origin, "ph-shop-competitor-stock-readback", {site: "PH",
    scope: SYNTHETIC, job_id: "PHFX-C12-1", handoff_version: 1, receiver: "PH-MALL-QA", source_task_id: stock.id,
    source_result_sha256: sha(stockFiles.json), snapshot_sha256: snapshot, product_id: "DT-DEMO-PRODUCT", sku_id: "DT-DEMO-A"});
  const readLines = reportLines((await keep("stock readback", "ph-shop-competitor-stock-readback", readbackTask)).files);
  assert.equal(readLines[2], w(88) + " PH-MALL-QA。竞品任务 " + stock.id + "；快照 " + snapshot + "。", label + ": line 88 wording");

  // 4. Poster version delivery (seeded PH P02 v1) -> PH shop archive takeout.
  await keep("seed poster", "poster", {id: POSTER_ID, artifacts: {}});
  const delivery = await createRole(label + " poster delivery", origin, "visual-poster-version-delivery",
    {site: "PH", job_id: "PHFX-POSTER-DELIVERY-1", poster_task_id: POSTER_ID, piece: "P02", version: 1});
  const deliveryFiles = (await keep("poster delivery", "visual-poster-version-delivery", delivery)).files;
  assert.equal(reportLines(deliveryFiles)[3], w(178), label + ": line 178 wording");
  const inventory = JSON.parse(deliveryFiles.json).inventory;
  const takeout = await createRole(label + " archive takeout", origin, "ph-shop-poster-archive-takeout", {site: "PH",
    job_id: "SYN-PH-SHOP-ARCHIVE", receiver: "SYN-PH-SHOP-REVIEW", delivery_task_id: delivery.id, poster_task_id: POSTER_ID,
    piece: "P02", version: 1, expected_hashes: {bundle_sha256: sha(deliveryFiles.bundle),
      original_png_sha256: inventory["original.png"].sha256, layered_psd_sha256: inventory["layered.psd"].sha256}});
  const takeoutFiles = (await keep("archive takeout", "ph-shop-poster-archive-takeout", takeout)).files;
  assert.equal(reportLines(takeoutFiles)[2], w(263) + " SYN-PH-SHOP-REVIEW，源交付 " + delivery.id + "，原海报 " + POSTER_ID + "。",
    label + ": line 263 wording");
  assert(takeoutFiles.bundle.equals(deliveryFiles.bundle), label + ": takeout bundle differs from the issued bundle");

  // Customer mode: nothing the app wrote may carry 预览/测试 beyond the F1b allow-list.
  if (kind === "customer") {
    const found = [];
    for (const row of steps.filter(row => !row.step.startsWith("seed"))) {
      const texts = [row.message, row.title];
      for (const [fileKind, bytes] of Object.entries(row.files)) {
        if (fileKind === "bundle") continue;
        texts.push(bytes.toString("utf8"));
        if (/\.json$/.test(row.localFiles[fileKind])) texts.push(...stringsIn(JSON.parse(bytes)));
      }
      for (const text of texts.filter(item => typeof item === "string")) {
        const left = residue(text);
        if (WORDING.test(left)) found.push(row.step + ": " + (left.match(/.{0,24}(预览|测试).{0,24}/) || [""])[0]);
      }
    }
    assert.deepEqual([...new Set(found)], [], label + ": unlisted 预览/测试 wording in customer output");
  }
  const created = steps.filter(row => !row.step.startsWith("seed"));
  pass(label + " chains complete", {profile: profile.name, port: first.port, seeds: seeds.count, seed_digest: seeds.digest,
    tasks: created.map(row => row.step + " " + row.id)});

  // Restart on the same profile: a fresh process re-checks every saved task and serves the same bytes.
  const stopped = await isolation.stopServer(first.server);
  assert(stopped, label + ": the first server did not stop");
  const second = await boot(entry, "restart", standOrigin);
  const hashes = {};
  for (const row of steps) {
    const task = await readback(second.origin, row.id);
    if (FAULT === "restart-drop-report" && row.step === "ph report" && task.artifacts) delete task.artifacts.report;
    assert.equal(task.status, "ready", label + " restart: " + row.step + " is " + task.status);
    // Every artifact downloaded before the restart must still be offered and serve the same bytes; none is skipped.
    for (const fileKind of row.downloaded) {
      const bytes = row.files[fileKind];
      assert(task.artifacts?.[fileKind], label + " restart: " + row.step + " no longer offers " + fileKind + ", which was downloaded before the restart");
      const got = await call(second.origin, "GET", task.artifacts[fileKind]);
      assert.equal(got.status, 200, label + " restart: " + row.step + " " + fileKind + " returned " + got.status);
      assert(got.buffer.equals(bytes), label + " restart: " + row.step + " " + fileKind + " changed after restart");
      hashes[row.step + " " + fileKind] = sha(got.buffer);
    }
  }
  assert(await isolation.stopServer(second.server), label + ": the restarted server did not stop");
  pass(label + " saved reports re-check to the same bytes after restart", {restart_port: second.port,
    files: Object.keys(hashes).length, ph_report_md: hashes["ph report report"], ph_intake_md: hashes["ph intake report"]});

  // Line evidence from the server processes, and the seal.
  const lines = {};
  for (const record of entry.servers) {
    const pid = record.server.child.pid;
    assert(new RegExp("^PHFX-NET active pid=" + pid + "\\s*$", "m").test(record.stderr), label + " " + record.phase + ": network guard not active in the server");
    assert(new RegExp("^PHFX-TRACE active targets=" + ALL_LINES.length + "\\s*$", "m").test(record.stderr), label + " " + record.phase + ": line evidence not active");
    const denied = record.stderr.split(/\r?\n/).filter(line => line.startsWith("PHFX-NET deny"));
    assert.deepEqual(denied, [], label + " " + record.phase + ": network access was attempted");
    const outside = record.stderr.split(/\r?\n/).filter(line => line.startsWith("PHFX-WRITE-OUTSIDE"));
    assert.deepEqual(outside, [], label + " " + record.phase + ": the server wrote outside its throwaway profile");
    lines[record.phase] = [...record.stderr.matchAll(/^PHFX-LINE (\S+) pid=(\d+)\s*$/gm)]
      .filter(match => Number(match[2]) === pid).map(match => match[1]).sort();
  }
  const missing = ALL_LINES.filter(line => !lines.create.includes(line));
  assert.deepEqual(missing, [], label + ": target lines not executed by the server");
  assert(lines.restart.includes("workflow_teardown_report.py:339"), label + ": restart did not re-render the PH intake report");
  pass(label + " target lines executed in the server process", {create: lines.create, restart: lines.restart,
    required: REQUIRED_LINES.every(line => lines.create.includes(line))});

  return {lines, seeds, normalized: normalize(steps), hashes};
}

// IDs and hashes become ordinal tokens so two runs can be compared; everything else must match byte for byte.
function normalize(steps) {
  const tokens = new Map();
  const token = (prefix, value) => {
    if (!tokens.has(value)) tokens.set(value, prefix + tokens.size);
    return tokens.get(value);
  };
  const norm = text => text.replace(/[a-f0-9]{64}/g, value => token("H", value))
    .replace(/(?<![a-f0-9])[a-f0-9]{32}(?![a-f0-9])/g, value => token("I", value));
  return steps.map(row => ({step: row.step, tool: row.tool, id: norm(row.id), message: norm(String(row.message)),
    files: Object.fromEntries(Object.entries(row.files).map(([kind, bytes]) =>
      [kind, kind === "bundle" ? "zip " + bytes.length + " bytes (member hashes are in json)" : norm(bytes.toString("utf8"))]))}));
}

// ---- Inputs ----

function phReportInput() {
  const note = (text, ...frame_ids) => ({text, frame_ids});
  return {site: "PH", scope: SYNTHETIC, job_id: "PHFX-TD-REPORT-1", owner: "PHFX 审阅人", source_task_id: CLIP_ID,
    source_sha256: JSON.parse(seedFiles()["tasks/" + CLIP_ID + "/teardown/evidence.json"]).source_sha256, revision: 1,
    sections: {
      hook: {observation: note("开场先出现商品外观和手部动作", "F001", "F002"), hypothesis: "先交代商品身份可能减少早退"},
      structure: [
        {start_ms: 0, end_ms: 3000, observation: note("前段展示商品", "F001", "F002"), intended_role: "建立商品身份"},
        {start_ms: 3000, end_ms: 6000, observation: note("后段展示使用场景", "F003"), intended_role: "给出使用场景"}],
      elements: [
        {category: "hook", observation: note("开场手部动作", "F001"), mechanism: "动作吸引注意", condition: "需自有获准素材"},
        {category: "emotion", observation: note("人物表情放松", "F002"), mechanism: "情绪带入", condition: "需本地场景复核"},
        {category: "cta", observation: note("结尾出现行动提示", "F003"), mechanism: "明确下一步", condition: "需另核商品卡"}],
      conversion: {frame_ids: ["F003"], search_proposal: "搜索词草案待核", product_card_proposal: "商品卡标题草案待核"},
      attribution: {frame_ids: ["F002"], limitation: "仅有合成原片，无经营数据", comparison_needed: "需同期对照素材"},
      reuse: {
        borrow: [note("先给商品身份", "F001"), note("中段给使用场景", "F003"), note("结尾给行动提示", "F003")],
        avoid: [note("不照搬人物形象", "F002"), note("不照搬原片文案", "F001")],
        test: {frame_ids: ["F001"], variable: "开场顺序", control: "先展示外观", variant: "先展示动作",
          metric: "三秒留存", materials: ["自有获准商品素材"]}},
      risk: [note("原片为合成素材，结论只作方法参考", "F002")],
      archive: {frame_ids: ["F003"], reference: "PHFX-ARCHIVE-1"}},
    localization: [
      {category: "hook", difficulty: "replace_language", cultural_precondition: "local_wording"},
      {category: "emotion", difficulty: "replace_culture", cultural_precondition: "audience_expectation"},
      {category: "cta", difficulty: "direct_with_review", cultural_precondition: "none_observed"}],
    cod_risks: ["eligibility", "returns"]};
}

function fastmossInput() {
  return {site: "PH", scope: SYNTHETIC, snapshot: {product_id: "DT-DEMO-PRODUCT",
    sku_variants: [{sku_id: "DT-DEMO-A", stock_units: 80}, {sku_id: "DT-DEMO-B", stock_units: null}]},
  warehouse_readback: {target_sku: "DT-DEMO-A", evaluation_time: "2026-11-20T15:30:00+08:00",
    receipt: {site: "PH", product_id: "DT-DEMO-PRODUCT", sku_id: "DT-DEMO-A", warehouse_id: null, source_ref: null,
      observed_at: null, quantity_basis: null, reported_units: null, reserved_units: null}}};
}

// ---- Main ----

async function teardown() {
  const result = [];
  for (const item of running.reverse()) {
    if (item.stand) {
      if (item.stand.child.exitCode === null && item.stand.child.signalCode === null) item.stand.child.kill();
      // Only an observed exit counts; a sent signal is not proof. The self-test waits on an exit that never comes.
      const timeout = FAULT === "standin-exit-timeout";
      const exit = timeout ? new Promise(() => {}) : item.stand.exited;
      const exited = await Promise.race([exit.then(() => true), sleep(timeout ? 1000 : 5000).then(() => false)]);
      result.push({kind: "stand-in", signal_sent: item.stand.child.killed, exited_before_deadline: exited});
      continue;
    }
    let stopped = true;
    for (const record of item.servers) stopped = (await isolation.stopServer(record.server)) && stopped;
    result.push({kind: item.kind, run: item.ordinal, profile: item.profile.name, ports: item.servers.map(row => row.port),
      server_stopped: stopped, profile_removed: stopped && isolation.removeProfile(item.profile)});
  }
  return result;
}

(async () => {
  let failed = null;
  let cleanup = [];
  if (FAULT) console.log("PHFX SELF-TEST FAULT " + FAULT + ": this run must fail");
  const before = worktreeState(git);
  const tempBefore = tempLeftovers();
  const runs = {};
  try {
    staticChecks();
    guardSelfTest();
    const stand = startStandIn();
    running.push({kind: "stand-in", stand});
    const standOrigin = await stand.ready;
    assert.match(stand.stderr(), /PHFX-NET node active/, "stand-in: network guard not loaded");
    pass("customer stand-in on loopback with the network guard", {origin: standOrigin});
    for (const ordinal of [1, 2]) {
      for (const kind of ["customer", "preview"]) runs[kind + ordinal] = await runMode(kind, ordinal, standOrigin);
    }
    for (const kind of ["customer", "preview"]) {
      assert.equal(runs[kind + "1"].seeds.digest, runs[kind + "2"].seeds.digest, kind + ": seed bytes differ between runs");
      assert.deepEqual(runs[kind + "2"].normalized, runs[kind + "1"].normalized, kind + ": the two clean runs differ");
      pass(kind + " two clean runs give the same result", {steps: runs[kind + "1"].normalized.length,
        normalized_sha256: sha(JSON.stringify(runs[kind + "1"].normalized)), seed_digest: runs[kind + "1"].seeds.digest});
    }
  } catch (error) {
    failed = error;
  }
  cleanup = await teardown();
  console.log("QA-ISOLATION " + JSON.stringify({run_tag: runTag, reserved_ports: registry.reservedPorts, teardown: cleanup}));
  try {
    const incomplete = cleanup.filter(row => row.kind === "stand-in" ? row.exited_before_deadline !== true
      : row.server_stopped !== true || row.profile_removed !== true);
    if (incomplete.length) throw new Error("Teardown incomplete: " + JSON.stringify(incomplete));
    assert.deepEqual(tempLeftovers(), tempBefore, "temp folder still holds entries of this run");
    {
      assert.equal(worktreeState(git), before, "the worktree changed during the run (tracked, untracked or ignored files)");
      pass("sealed: worktree and temp folder unchanged, profiles removed", {worktree_status_entries: before.split("\n").filter(Boolean).length,
        temp_entries_left: 0, profiles_removed: cleanup.filter(row => row.profile_removed).length});
    }
  } catch (error) {
    failed ||= error;
  }
  if (failed) {
    console.error("FAIL " + (FAULT ? "[self-test " + FAULT + "] " : "") + (failed.stack || failed.message));
    process.exit(1);
  }
  if (FAULT) {
    console.error("FAIL self-test fault " + FAULT + " was injected but the run did not fail");
    process.exit(1);
  }
  console.log("PHFX ALL PASS (" + checks + " checks)");
})();
