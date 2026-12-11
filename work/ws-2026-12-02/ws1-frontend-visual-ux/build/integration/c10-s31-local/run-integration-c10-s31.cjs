"use strict";
// C-10 Slice 31 INTEGRATED - Option (a) isolated runtime QA for CN-only cn-director-teardown-method-intake on c6a3f8d (cherry-pick -x of d91f1d6 onto 123b6cb); adapted from sealed slice31-draft/C10-slice31c-qa.cjs
// (preflight C10-slice31a-preflight.md r2 §§4-5 Option (a); Slice 31b commit). Derived from slice30-draft/C10-slice30c-qa.cjs
// (pre-gate, snapshot, qa-isolation, python audit guard, origin confinement, disposable detached checkout, PID-owned teardown).
// Synthetic offline only. EMPTY isolated task store: no upstream seeding (approved pins are hard-coded; originals are not sourced).
// No product source edits, no commits/branches/refs. Ruling: "Keep 填入示例 for empty examples".
const {execFileSync, spawnSync} = require("node:child_process");
const {createHash, randomUUID} = require("node:crypto");
const fs = require("node:fs");
const net = require("node:net");
const os = require("node:os");
const path = require("node:path");

const ROOT = "C:/Users/Administrator/Documents/D&T";
// L42 slice 2c route (b) (Wen ruling, target mode only): the live :8788 / PID 15944 precondition becomes an observe-only invariant
// (state recorded before and after, fail if either changed); the integration-worktree SHA precondition is re-pointed to --target-sha
// (integration worktree HEAD/ref observed only, before == after). Default mode (no --target) behaves exactly as before.
// L42 slice 2b extraction-target mode (opt-in): --target=<dir> --target-sha=<40 hex> --target-digest=<64 hex>.
// Without --target the original QA_SHA git-worktree mode runs unchanged. In target mode the extracted package is used
// in place (no git worktree add/remove); the two checkout checks bind to the extraction instead of a detached worktree,
// and teardown proves the extraction is unchanged (tree digest) instead of removing it. No assertion is added or removed.
const TARGET_OPTS = Object.fromEntries(process.argv.slice(2).filter(a => /^--target(-sha|-digest)?=/.test(a)).map(a => [a.slice(2, a.indexOf("=")), a.slice(a.indexOf("=") + 1)]));
const TARGET_DIR = TARGET_OPTS.target ? path.resolve(TARGET_OPTS.target) : null;
const TARGET_SHA = TARGET_OPTS["target-sha"] || null;
const TARGET_DIGEST = TARGET_OPTS["target-digest"] ? TARGET_OPTS["target-digest"].toUpperCase() : null;
if (TARGET_DIR && (!/^[0-9a-f]{40}$/.test(TARGET_SHA || "") || !/^[0-9A-F]{64}$/.test(TARGET_DIGEST || ""))) { console.error("target mode needs --target-sha=<40 hex> and --target-digest=<64 hex>"); process.exit(2); }
// Same algorithm as the L42 drivers' tree_digest (sorted rglob, posix relpath NUL sha256), run by the pinned Python.
const TREE_DIGEST_PY = "import hashlib,sys\nfrom pathlib import Path\nr=Path(sys.argv[1]);h=hashlib.sha256();n=0\nfor p in sorted(r.rglob('*')):\n    if p.is_file():\n        h.update(str(p.relative_to(r)).replace('\\\\','/').encode()+b'\\0'+hashlib.sha256(p.read_bytes()).digest());n+=1\nprint(h.hexdigest().upper(),n)";
const treeDigest = dir => { const [digest, files] = execFileSync(PY, ["-I", "-B", "-c", TREE_DIGEST_PY, dir], {encoding: "utf8", timeout: 300000}).trim().split(/\s+/); return {digest, files: Number(files)}; };
const targetInPlaceOk = dir => fs.existsSync(dir) && fs.statSync(dir).isDirectory() && !fs.existsSync(path.join(dir, ".git")) &&
  !(dir.toLowerCase() + path.sep).startsWith(path.resolve(ROOT).toLowerCase() + path.sep);
const OUT = path.resolve(__dirname);
const C10 = path.join(ROOT, "work/ws-2026-12-02/ws1-frontend-visual-ux/build/c10"); // sealed source evidence root (read-only)
const SRC = path.join(C10, "slice31-draft"); // sealed Slice 31 source packet (read-only)
const CONCURRENT = /(^|\/)(slice3[2-9]|C10-slice3[2-9])/i; // independent Slice 32+ movement under build/c10 (observed/attributed, not compared)
const INT_WT = path.join(ROOT, ".local/ws1-integration-c10-remaining"); // integration target worktree (strict)
const ROLE_WT = path.join(ROOT, ".local/ws1-c10-role-fields");
const GIT = "C:/Users/Administrator/.cache/codex-runtimes/codex-primary-runtime/dependencies/native/git/cmd/git.exe";
const PY = "C:/Users/Administrator/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe";
const NODE_MODULES = path.join(process.env.USERPROFILE || "", ".cache", "codex-runtimes", "codex-primary-runtime", "dependencies", "node", "node_modules");
const CHROME = "C:/Program Files/Google/Chrome/Application/chrome.exe";
const QA_SHA = "c6a3f8da23c228c5a0cedefffce9f5eb18708ea4"; // integrated SHA (cherry-pick -x of SOURCE_SHA)
const SOURCE_SHA = "d91f1d68e17cb73a2a5011a0d8162495dd6bcf1a"; // dual-approved source (Slice 31b)
const PARENT = "123b6cba8d9ece428fa51a00d34616ebe7937f81"; // approved integration parent
const MAIN = "88b3b1dfb66f9661220d4fd16b10939167430988";
const TARGET_REF = "refs/heads/feat/ws1-integration-c10-remaining"; // integration target ref (strict)
const SOURCE_REF = "refs/heads/feat/ws1-c10-role-fields"; // source branch (observed/attributed only)
const TOOL = "cn-director-teardown-method-intake";
// --target only (Wen slice 2d ruling): the ONLY role tools allowed to differ from the c6a3f8d baseline; any other added/removed tool fails.
const TARGET_ALLOW = ["ph-local-listing-draft-intake", "ph-live-stage-talkbook-intake"], TARGET_ALLOW_PAIRS = TARGET_ALLOW.map(id => id + ":PH");
const SITE = "CN";
const APP = "tools/dt-client-poster-mvp/web/app.js";
const RULING = "Keep 填入示例 for empty examples";
const EMPTY_LIST = path.join(C10, "slice26-draft", "C10-slice26a-empty-pairs.txt");
const P30 = path.join(C10, "slice30-draft", "C10-slice30c-proof-attempt1.json");
const P30_INT = path.join(ROOT, "work/ws-2026-12-02/ws1-frontend-visual-ux/build/integration/c10-s30-local/integration-c10-s30-proof-attempt1.json"); // Role 2 R1 dual-pin: sealed integration-line proof
const P30_INT_SHA = "1c197b88dc44a277ed1e5845cead1c46df75390bd9028ce94e22b260b75ff47c";
const F1B_IDS = new Set(["ad-competitor-channel-intake"]); // F1b/S12 (blob 022d4ece, integrated 17-text-field baseline) pairs pinned to P30_INT only
const ADAPTER_PINS = {
  "work/ws-2026-12-02/ws1-frontend-visual-ux/build/c10/C10-slice31-track-a-r1-disposition.md": "160ffa48afb55311619ed58a4a5a89fb78f0b1ad9147fe6f4ceb7123fc6aa0ba",
  "work/ws-2026-12-02/ws1-frontend-visual-ux/build/c10/slice31-draft/C10-slice31c-sha256.txt": "8af6c617d3b72dae8a774a3aff4ef928de59dccfd48d32ef2e77c32ac6fd923b",
  "work/ws-2026-12-02/ws1-frontend-visual-ux/build/c10/slice31-draft/C10-slice31c-proof-attempt1.json": "67e9be17527729fd68a90af76c6a2d429e1517d5e8f7976c5f7250253b22a7b0",
  "work/ws-2026-12-02/ws1-frontend-visual-ux/build/integration/c10-s30-local/integration-c10-s30-proof-attempt1.json": "1c197b88dc44a277ed1e5845cead1c46df75390bd9028ce94e22b260b75ff47c",
  "work/ws-2026-12-02/ws1-frontend-visual-ux/build/integration/c10-s30-local/SHA256SUMS.txt": "96e3961dbb2eda3ec6ff06e5330f3f18ecfe039c76d7268e552514e7ce8c2d41",
};
const PINNED = {
  "slice31-draft/C10-slice31a-preflight.md": "9a57b2948be3742654825ccc832427201b7abc26d39fcc779d53b007ee2ef7b6",
  "slice31-draft/C10-slice31b-sha256.txt": "9dea52f7989a91377e221c98ce1ebba8720f07284207ec0e43cf93f9aeb49e99",
  "slice30-draft/C10-slice30c-proof-attempt1.json": "6a09c5a8eb0e5e16ac6d446346ad9164790a41a7e0b63f3095248e8a547b05d0",
  "slice26-draft/C10-slice26a-empty-pairs.txt": "4952fddfb8813a241647a868f36d8eb6f33a33fafbbca227e8e7283e6aaf137b",
};
const LEAF_ORDER = ["site", "scope", "job_id", "report_task_id", "report_revision", "report_sha256", "recipient", "purpose", "include_original_media", "publish_externally"];
const TYPES = ["string", "string", "string", "string", "string", "string", "string", "string", "boolean", "boolean"];
const BOOLS = ["include_original_media", "publish_externally"];
const PIN_A = {report_task_id: "4e3798dae9f848909132b98ead2b4d87", report_revision: "archived-original", report_sha256: "12ee755cf131bdce2c2e55ccc730454af55ad8e3a4c1d7c0445b6c46670e24b0"};
const PIN_B = {report_task_id: "ad845dbc7ead40b6b4c38372ed519e35", report_revision: "archived-original", report_sha256: "80a5c669a0cf60239cfad1f6b229003bb612fd6bcf51167e77fa9e55d4ce5967"};
const M = {jobId: "编导收件编号标识无效。", keys: "编导拆解方法收件字段不符。缺失内容需显式填写 null。", scope: "只允许中国站编导接收本机内部方法。",
  flags: "仅接收通用方法，原音画、截图、下载链接及外部发布均未授权。", taskId: "上游八段报告任务标识无效。", unreg: "此报告任务未登记本机方法交接。",
  pins: "提交的报告版本或结果 SHA-256 不匹配。", bulletin: "仅引用本站正确类型的本机留档。"};
const runId = randomUUID().replace(/-/g, "").slice(0, 10);
const checkout = path.join(OUT, "checkout-s31i-" + runId);

const sha = b => createHash("sha256").update(b).digest("hex");
const fileSha = f => sha(fs.readFileSync(f));
const pause = ms => new Promise(r => setTimeout(r, ms));
const git = (args, cwd = ROOT, enc = "utf8") => execFileSync(GIT, ["-c", "core.longpaths=true", ...args],
  {cwd, encoding: enc, stdio: ["ignore", "pipe", "pipe"], timeout: 120000, maxBuffer: 64 << 20});
const logLines = [];
const log = s => { const l = new Date().toISOString() + " " + s; logLines.push(l); console.log(l); };
const proof = {slice: "C-10 Slice 31 INTEGRATED Option (a) isolated runtime QA (cn-director-teardown-method-intake, CN) on c6a3f8d", option: "a", runId, QA_SHA, PARENT, SOURCE_SHA, integrationRef: TARGET_REF, ruling: RULING, checkout,
  integrationTally: "Accepted integrated coverage stays 68 covered / 165 under Ryan's ruling (Keep \u586b\u5165\u793a\u4f8b for empty examples) / 67 remaining until formal same-round Track A review of c6a3f8d (Role 2 <-> Role 1); projection 69 / 165 / 66.",
  startedUTC: new Date().toISOString(), checks: [], failures: [], stages: [], requests: {node: [], browser: 0},
  offOrigin: {browserBlocked: [], count: 0, to8788: 0}, ui: {}, runs: {}, negative: {}, teardown: {},
  tally: "Accepted source tally remains 68 covered / 165 under Ryan's ruling / 67 remaining through this QA checkpoint (runtime projection on d91f1d6 reads 69 / 165 / 66).",
  deferred: {
    reason: "Requires one intact pinned archived upstream folder (4e3798dae9f848909132b98ead2b4d87 or ad845dbc7ead40b6b4c38372ed519e35, with task.json + teardown-review.json/.md/-receipt.json); the empty isolated store cannot hold it and pins are hard-coded (not forgeable). Not sourced from the live :8788 profile.",
    items: ["P3 persisted role-input.json parity", "P4 202 -> ready success path", "P5 /files/{json,report,receipt} downloads and digest ties"]}};
const check = (name, ok, detail) => { proof.checks.push({name, ok: !!ok, ...(detail === undefined ? {} : {detail})}); if (!ok) { proof.failures.push(name); log("FAIL " + name); } return !!ok; };
function canon(v) { if (Array.isArray(v)) return v.map(canon); if (v && typeof v === "object") return Object.fromEntries(Object.keys(v).sort().map(k => [k, canon(v[k])])); return v; }
const deep = (a, b) => JSON.stringify(canon(a)) === JSON.stringify(canon(b));
const clone = v => JSON.parse(JSON.stringify(v));
const stage = s => { proof.stages.push(s); proof.operation = s; log("stage " + s); };
const leaves = (v, p = [], out = []) => { if (v && typeof v === "object") { for (const k of Object.keys(v)) leaves(v[k], [...p, Array.isArray(v) ? Number(k) : k], out); } else out.push(p); return out; };
const example = (tool, site) => tool.input_examples?.[site] ?? tool.input_example;
const isRootEmpty = v => Boolean(v) && typeof v === "object" && !Array.isArray(v) && Object.keys(v).length === 0;
const readJson = f => JSON.parse(fs.readFileSync(f, "utf8"));
function listener8788() {
  const cmd = "$r=Get-NetTCPConnection -State Listen -LocalPort 8788 -ErrorAction " + (TARGET_DIR ? "SilentlyContinue" : "Stop") + "; @($r | Sort-Object LocalAddress,OwningProcess | ForEach-Object { $p=Get-Process -Id $_.OwningProcess -ErrorAction Stop; [pscustomobject]@{address=$_.LocalAddress;port=$_.LocalPort;pid=$_.OwningProcess;process=$p.ProcessName;startUTC=$p.StartTime.ToUniversalTime().ToString('o')} }) | ConvertTo-Json -Compress";
  const t = execFileSync("powershell.exe", ["-NoProfile", "-Command", cmd], {encoding: "utf8", timeout: 20000}).trim();
  return TARGET_DIR && !t ? [] : [].concat(JSON.parse(t));
}
function connectionsOf(pid) {
  const cmd = "@(Get-NetTCPConnection -OwningProcess " + Number(pid) + " -ErrorAction SilentlyContinue | ForEach-Object { [pscustomobject]@{local=$_.LocalAddress;lport=$_.LocalPort;remote=$_.RemoteAddress;rport=$_.RemotePort;state=[string]$_.State} }) | ConvertTo-Json -Compress";
  const t = execFileSync("powershell.exe", ["-NoProfile", "-Command", cmd], {encoding: "utf8", timeout: 20000}).trim();
  return t ? [].concat(JSON.parse(t)) : [];
}
function pidAlive(pid) { try { execFileSync("powershell.exe", ["-NoProfile", "-Command", "Get-Process -Id " + Number(pid) + " -ErrorAction Stop | Out-Null"], {stdio: "ignore", timeout: 20000}); return true; } catch { return false; } }
function sealedFiles() {
  const found = {};
  const w = (dir, depth) => {
    for (const e of fs.readdirSync(dir, {withFileTypes: true})) {
      const full = path.join(dir, e.name);
      if (e.isDirectory()) { if (depth < 4 && !/^checkout-/.test(e.name) && e.name !== "node_modules") w(full, depth + 1); }
      else if (!CONCURRENT.test(path.relative(C10, full).replace(/\\/g, "/"))) found[path.relative(C10, full).replace(/\\/g, "/")] = fileSha(full);
    }
  };
  w(C10, 0); return found;
}
const refOf = (refs, name) => (refs.split(/\r?\n/).find(l => l.startsWith(name + " ")) || "").split(" ")[1] || null;
function snapshot() {
  return {
    refs: git(["for-each-ref", "--format=%(refname) %(objectname)"]).split(/\r?\n/).filter(l => !l.startsWith(SOURCE_REF + " ")).join("\n"),
    worktrees: git(["worktree", "list", "--porcelain"]).split(/\r?\n\r?\n/).filter(b => !/ws1-c10-role-fields/.test(b)).join("\n\n"),
    mainCheckoutHead: git(["rev-parse", "HEAD"]).trim(),
    mainStatus: git(["status", "--porcelain=v1"]).split(/\r?\n/).filter(l => l && !l.includes("build/integration/c10-s31-local/") && !CONCURRENT.test(l.replace(/^.. /, "").replace(/^work\/ws-2026-12-02\/ws1-frontend-visual-ux\/build\/c10\//, ""))).join("\n"),
    roleFieldsHead: git(["rev-parse", "HEAD"], INT_WT).trim(), // integration worktree (key name kept for strict-list parity)
    roleFieldsStatus: git(["status", "--porcelain"], INT_WT),
    roleFieldsWorktreeEntry: git(["worktree", "list", "--porcelain"]).split(/\r?\n\r?\n/).find(b => /ws1-integration-c10-remaining\r?\n/.test(b + "\n")) || null,
    seals: sealedFiles(),
    listener8788: listener8788(),
  };
}

function observeSource() { // concurrent source-branch observation (never compared as protected state, never touched)
  const ref = git(["rev-parse", SOURCE_REF]).trim();
  let sourceIsAncestor = true; try { git(["merge-base", "--is-ancestor", SOURCE_SHA, ref]); } catch { sourceIsAncestor = false; }
  return {ref, worktreeHead: git(["rev-parse", "HEAD"], ROLE_WT).trim(), worktreePorcelainLines: git(["status", "--porcelain"], ROLE_WT).split(/\r?\n/).filter(Boolean).length, sourceIsAncestor};
}

let origin;
async function request(route, packet) {
  const url = new URL(route, origin);
  if (url.origin !== origin.origin || url.hostname !== "127.0.0.1" || url.port === "8788") throw new Error("origin confinement violated: " + url.href);
  const opts = {redirect: "error", signal: AbortSignal.timeout(15000)};
  if (packet) Object.assign(opts, {method: "POST", headers: {"Content-Type": "application/json", "X-DT-Local": "1"}, body: JSON.stringify(packet)});
  const res = await fetch(url, opts);
  const bytes = Buffer.from(await res.arrayBuffer());
  proof.requests.node.push({method: opts.method || "GET", path: url.pathname, status: res.status});
  return {status: res.status, bytes, headers: Object.fromEntries(res.headers)};
}
function portClosed(port) {
  return new Promise(resolve => { const s = net.connect({host: "127.0.0.1", port}); s.setTimeout(2000);
    s.once("connect", () => { s.destroy(); resolve(false); }); s.once("timeout", () => { s.destroy(); resolve(false); });
    s.once("error", e => resolve(e.code === "ECONNREFUSED")); });
}
const errCode = reply => reply && (typeof reply.error === "string" ? reply.error : reply.error?.code ?? reply.code ?? null);
const errText = reply => JSON.stringify(reply ?? null);
const setOf = text => JSON.parse("[" + text.match(/const roleFieldTools = new Set\(\[(.*?)\]\);/s)[1] + "]");
const listTasks = async () => JSON.parse((await request("/api/tasks")).bytes).tasks;
const taskCount = async () => (await listTasks()).length;
const walkCount = dir => { let n = 0; if (!fs.existsSync(dir)) return 0; for (const e of fs.readdirSync(dir, {withFileTypes: true})) n += e.isDirectory() ? 1 + walkCount(path.join(dir, e.name)) : 1; return n; };

async function main() {
  let isolation, plan, profile, server, browser, checkoutRegistered = false, audit, guardDir, resolved, qaPid, tasksDir;
  const oldEnv = Object.fromEntries(["PYTHONPATH", "PYTHONNOUSERSITE", "PYTHONDONTWRITEBYTECODE", "DT_REPLAY_AUDIT", "DT_POSTER_PYTHON"].map(k => [k, process.env[k]]));
  try {
    stage("pre-gate");
    proof.pinnedInputs = Object.fromEntries(Object.entries(PINNED).map(([n, want]) => [n, {want, got: fileSha(path.join(C10, n))}]));
    for (const [n, v] of Object.entries(proof.pinnedInputs)) check("pinned input " + n, v.want === v.got, v);
    proof.seal31b = {};
    for (const line of fs.readFileSync(path.join(SRC, "C10-slice31b-sha256.txt"), "utf8").split(/\r?\n/)) {
      const m = line.match(/^([0-9a-f]{64})\s+\*?(.+)$/); if (!m) continue;
      const rel = m[2].trim(); const f = path.isAbsolute(rel) ? rel : path.resolve(SRC, rel);
      proof.seal31b[rel] = {want: m[1], got: fs.existsSync(f) ? fileSha(f) : null};
    }
    check("Slice 31b seal: every member re-verifies unchanged", Object.keys(proof.seal31b).length >= 1 && Object.values(proof.seal31b).every(v => v.want === v.got), proof.seal31b);
    proof.adapterPins = Object.fromEntries(Object.entries(ADAPTER_PINS).map(([n, want]) => [n, {want, got: fs.existsSync(path.join(ROOT, n)) ? fileSha(path.join(ROOT, n)) : null}]));
    for (const [n, v] of Object.entries(proof.adapterPins)) check("adapter pin " + n, v.want === v.got, v);
    proof.slice31abBefore = Object.fromEntries(fs.readdirSync(SRC).filter(n => /^C10-slice31[ab]-/.test(n)).map(n => [n, fileSha(path.join(SRC, n))]));

    stage("S1 scope proof");
    const parents = git(["rev-list", "--parents", "-n", "1", QA_SHA]).trim().split(/\s+/);
    const numstat = git(["diff", "--numstat", PARENT, QA_SHA]).trim();
    const stat = git(["diff", "--stat", PARENT, QA_SHA]).trim();
    const u0 = git(["diff", "-U0", PARENT, QA_SHA]).split(/\r?\n/);
    const minus = u0.filter(l => l.startsWith("-") && !l.startsWith("---")), plus = u0.filter(l => l.startsWith("+") && !l.startsWith("+++"));
    const before = setOf(git(["show", PARENT + ":" + APP])), after = setOf(git(["show", QA_SHA + ":" + APP]));
    const added = after.filter(x => !before.includes(x)), removed = before.filter(x => !after.includes(x));
    proof.s1 = {parents, stat, numstat, minus, plus, sizeBefore: before.length, sizeAfter: after.length, added, removed, orderPreserved: deep(after.slice(0, before.length), before)};
    check("H4 QA_SHA sole parent 123b6cb", parents.length === 2 && parents[0] === QA_SHA && parents[1] === PARENT, parents);
    check("S1 diff: web/app.js only, 1 insertion / 1 deletion", numstat === "1\t1\t" + APP && minus.length === 1 && plus.length === 1, proof.s1.numstat);
    check("S1 ID-only: roleFieldTools 40 -> 41, added [" + TOOL + "], removed [], prior order preserved", before.length === 40 && after.length === 41 && deep(added, [TOOL]) && removed.length === 0 && proof.s1.orderPreserved &&
      plus[0].slice(1).replace(/,\s*"cn-director-teardown-method-intake"/, "") === minus[0].slice(1), {added, removed});

    stage("pre-state snapshot");
    proof.before = snapshot();
    check(TARGET_DIR ? "H4 [target] --target-sha is a commit object; integration worktree HEAD observed only (before == after, strict)" : "H4 integration worktree HEAD == c6a3f8d (before)",
      TARGET_DIR ? git(["cat-file", "-t", TARGET_SHA]).trim() === "commit" : proof.before.roleFieldsHead === QA_SHA);
    check("H4 integration worktree porcelain 0 lines (before)", proof.before.roleFieldsStatus.trim() === "");
    check("H4 refs/heads/main == 88b3b1d (before)", refOf(proof.before.refs, "refs/heads/main") === MAIN);
    check(TARGET_DIR ? "H4 [target] " + TARGET_REF + " observed only (before == after)" : "H4 " + TARGET_REF + " == c6a3f8d (before)",
      TARGET_DIR ? refOf(proof.before.refs, TARGET_REF) !== null : refOf(proof.before.refs, TARGET_REF) === QA_SHA);
    proof.integrationRefBefore = refOf(proof.before.refs, "refs/heads/feat/ws1-integration-c10-remaining");
    proof.sourceBefore = observeSource();
    const l = proof.before.listener8788;
    if (TARGET_DIR) proof.liveGuard = {before: {listener8788: l, pid15944Alive: pidAlive(15944)}};
    check(TARGET_DIR ? "H2 [target] :8788 listener + PID 15944 state recorded (before, observe-only)" : "H2 :8788 LISTEN 127.0.0.1 PID 15944 (before, socket table only)",
      TARGET_DIR ? true : l.length >= 1 && l.every(x => x.pid === 15944 && x.address === "127.0.0.1"), TARGET_DIR ? proof.liveGuard.before : l);
    check("no checkout-s31i before run", !fs.readdirSync(OUT).some(n => /^checkout-s31i-/.test(n)));
    if (proof.failures.length) throw new Error("pre-gate failed: " + proof.failures.join("; "));

    stage("disposable detached checkout");
    resolved = TARGET_DIR || path.resolve(checkout);
    // Role 1 P2 (PR #79): validate the extraction location before hashing it; a failed location or digest aborts here,
    // before qa-isolation.cjs is required, before any profile or server; teardown never re-reads a rejected location.
    const gateAbort = why => { proof.target.rejected = why;
      proof.targetGate = {rejected: why, qaIsolationLoaded: Object.keys(require.cache).some(k => /qa-isolation\.cjs$/i.test(k)), isolation: !!isolation, profile: !!profile, server: !!server};
      return new Error("target " + why + " rejected: abort before qa-isolation, profile and server"); };
    if (TARGET_DIR) proof.target = {dir: TARGET_DIR, sha: TARGET_SHA, wantDigest: TARGET_DIGEST, locationOk: targetInPlaceOk(TARGET_DIR)};
    check(TARGET_DIR ? "target extraction dir exists outside repo, no .git" : "checkout parent == c10-s31-local",
      TARGET_DIR ? proof.target.locationOk : path.dirname(resolved) === OUT && !fs.existsSync(resolved));
    if (TARGET_DIR && !proof.target.locationOk) throw gateAbort("location");
    if (TARGET_DIR) proof.target.before = treeDigest(TARGET_DIR);
    if (!TARGET_DIR) {
    git(["worktree", "add", "--detach", resolved, QA_SHA]);
    checkoutRegistered = true;
    proof.checkoutHead = git(["rev-parse", "HEAD"], resolved).trim();
    }
    check(TARGET_DIR ? "H1 target tree digest == --target-digest (before)" : "H1 checkout detached at QA_SHA",
      TARGET_DIR ? proof.target.before.digest === TARGET_DIGEST : proof.checkoutHead === QA_SHA && git(["rev-parse", "--abbrev-ref", "HEAD"], resolved).trim() === "HEAD");
    if (TARGET_DIR && proof.target.before.digest !== TARGET_DIGEST) throw gateAbort("digest");
    if (proof.failures.length) throw new Error("checkout gate failed: " + proof.failures.join("; "));

    stage("H1 qa-isolation");
    process.env.DT_POSTER_PYTHON = PY;
    isolation = require(path.join(resolved, "tests/workbench/qa-isolation.cjs"));
    plan = isolation.refuseUnsafe(["--port", "0"]);
    proof.registry = {reservedPorts: plan.registry.reservedPorts, qaPrefix: plan.registry.qaPrefix, launcherRoot: plan.registry.launcherRoot};
    proof.reservedPortRefusals = {};
    for (const port of plan.registry.reservedPorts) {
      try { isolation.refuseUnsafe(["--port", String(port)]); proof.reservedPortRefusals[port] = {port, code: null, message: "NOT REFUSED"}; }
      catch (e) { proof.reservedPortRefusals[port] = {port, code: e.code, message: e.message, isolationRefused: e instanceof isolation.IsolationRefused}; }
    }
    check("H1 every reserved port refused (incl. 8788) port_reserved", plan.registry.reservedPorts.includes(8788) && Object.values(proof.reservedPortRefusals).every(r => r.code === "port_reserved" && r.isolationRefused));
    const python = isolation.requireServerInputs();
    profile = isolation.createProfile(plan, "c10s31i-" + runId);
    proof.profile = {dir: profile.dir, name: profile.name, outsideLauncherRoot: !path.resolve(profile.dir).toLowerCase().startsWith(path.resolve(plan.registry.launcherRoot).toLowerCase())};
    check("H1 owned disposable qaPrefix profile outside launcherRoot", profile.name.startsWith(plan.registry.qaPrefix) && profile.name.includes("c10s31i-" + runId) && proof.profile.outsideLauncherRoot, proof.profile);
    tasksDir = path.join(profile.dir, "tasks");
    proof.storeBefore = {exists: fs.existsSync(tasksDir), entries: walkCount(tasksDir)};
    check("H1 disposable task store empty before start (no seeding, Option (a))", proof.storeBefore.entries === 0, proof.storeBefore);

    stage("audit guard + server");
    guardDir = fs.mkdtempSync(path.join(os.tmpdir(), "c10s31i-guard-"));
    audit = path.join(guardDir, "audit.log");
    fs.writeFileSync(path.join(guardDir, "sitecustomize.py"), [
      "import os, socket, sys",
      "log_path = os.environ['DT_REPLAY_AUDIT']",
      "def record(value):",
      "    with open(log_path, 'a', encoding='utf-8') as log:",
      "        log.write(value + '\\n')",
      "def prevent_outbound(event, args):",
      "    if event == 'ctypes.dlopen' and str(args[0]).lower() in {'kernel32', 'kernel32.dll'}:",
      "        return",
      "    if event == 'ctypes.dlsym' and str(getattr(args[0], '_name', '')).lower() in {'kernel32', 'kernel32.dll'} and args[1] == 'GetLastError':",
      "        return",
      "    if event in {'socket.connect', 'socket.getaddrinfo', 'socket.gethostbyname', 'socket.gethostbyaddr',",
      "                 'socket.getnameinfo', 'socket.sendto', 'socket.sendmsg', 'subprocess.Popen',",
      "                 'os.system', 'os.startfile', 'os.startfile/2', 'os.exec', 'os.posix_spawn', 'ctypes.dlopen', 'ctypes.dlsym', 'ctypes.dlsym/handle'}:",
      "        record(event)",
      "        raise PermissionError('Offline replay guard denied ' + event)",
      "original_gethostbyaddr = socket.gethostbyaddr",
      "def resolve_qa_loopback(address):",
      "    if address == '127.0.0.1':",
      "        return ('localhost', [], [address])",
      "    return original_gethostbyaddr(address)",
      "socket.gethostbyaddr = resolve_qa_loopback",
      "sys.addaudithook(prevent_outbound)",
      "record('active:' + str(os.getpid()))",
      ""].join("\n"), {flag: "wx"});
    Object.assign(process.env, {PYTHONPATH: guardDir, PYTHONNOUSERSITE: "1", PYTHONDONTWRITEBYTECODE: "1", DT_REPLAY_AUDIT: audit});
    server = isolation.startServer({python, profile: profile.dir, port: 0, registry: plan.registry});
    origin = await server.ready;
    qaPid = server.child.pid; proof.qaOrigin = origin.origin; proof.qaPid = qaPid;
    const port = Number(origin.port);
    check("H1 loopback port != 8788 and not reserved", origin.hostname === "127.0.0.1" && port !== 8788 && !plan.registry.reservedPorts.includes(port), origin.origin);
    const pi = server.child.spawnargs.indexOf("--project");
    proof.selfProject = pi >= 0 ? server.child.spawnargs[pi + 1] : null;
    check("server --project == disposable checkout at QA_SHA", proof.selfProject && path.resolve(proof.selfProject).toLowerCase() === resolved.toLowerCase(), proof.selfProject);
    check("python audit guard active in run-owned server", fs.readFileSync(audit, "utf8").trim().split(/\r?\n/)[0] === "active:" + qaPid);

    const session = JSON.parse((await request("/api/session")).bytes);
    check("session profile is the disposable QA profile", session.profile === profile.name);
    const tasks0 = await listTasks();
    check("H1 isolated server task store empty at start (0 tasks)", tasks0.length === 0, tasks0.map(t => t.id));
    const catalog = Object.fromEntries(session.role_tools.map(t => [t.id, t]));
    const tool = catalog[TOOL];
    check("tool registered CN-only, max_media_files 0, single input_example", tool && JSON.stringify(tool.sites) === '["CN"]' && tool.max_media_files === 0 && !tool.input_examples, tool && {sites: tool.sites, media: tool.max_media_files});
    const ex = example(tool, SITE);
    check("example leaf order == §4.2 (10 leaves, 8 string + 2 boolean)", deep(Object.keys(ex), LEAF_ORDER) && Object.keys(ex).every((k, i) => k === LEAF_ORDER[i]) && LEAF_ORDER.every((k, i) => typeof ex[k] === TYPES[i]), ex);

    stage("coverage");
    const appText = fs.readFileSync(path.join(resolved, APP), "utf8");
    const roleFieldTools = setOf(appText);
    const allPairs = [];
    for (const t of session.role_tools) for (const site of (t.sites || Object.keys(t.input_examples || {}))) allPairs.push({id: t.id, site, empty: isRootEmpty(example(t, site)), missing: example(t, site) == null});
    const covered = allPairs.filter(p => roleFieldTools.includes(p.id));
    const emptyPairs = allPairs.filter(p => p.empty).map(p => p.id + ":" + p.site);
    const overlap = [...new Set(emptyPairs.map(p => p.split(":")[0]))].filter(id => roleFieldTools.includes(id));
    const remaining = allPairs.filter(p => !p.missing && !p.empty && !roleFieldTools.includes(p.id));
    const listRaw = fs.readFileSync(EMPTY_LIST);
    const listedPairs = listRaw.toString("utf8").split(/\r?\n/).map(x => x.trim()).filter(x => /^[a-z0-9-]+:(CN|PH)$/.test(x));
    const cv = proof.coverage = {roleFieldTools: roleFieldTools.length, toolGated: roleFieldTools.includes(TOOL), coveredPairs: covered.length, rootEmptyPairs: emptyPairs.length,
      remainingPairs: remaining.length, overlap, emptyListSha: sha(listRaw), emptyListCount: listedPairs.length, emptyListMatchesCatalog: deep([...listedPairs].sort(), [...emptyPairs].sort()),
      toolAbsentFromList: !listedPairs.some(x => x.startsWith(TOOL + ":")), runtimeProjection: "69 / 165 / 66 (projection only)", sourceTally: "68 / 165 / 67 accepted source tally (unchanged by this QA)"};
    if (TARGET_DIR) { // baseline = c6a3f8d roleFieldTools; delta must be exactly the named allow-list (added only), then counts = baseline + allow-list
      const baseTools = setOf(git(["show", QA_SHA + ":" + APP]));
      const added = roleFieldTools.filter(id => !baseTools.includes(id)).sort(), removed = baseTools.filter(id => !roleFieldTools.includes(id)).sort();
      const extraPairs = covered.filter(p => !baseTools.includes(p.id)).map(p => p.id + ":" + p.site).sort();
      cv.targetBaseline = {sha: QA_SHA, baseTools: baseTools.length, allowList: TARGET_ALLOW_PAIRS, added, removed, extraPairs};
      check("[target] role-tool delta vs c6a3f8d baseline (41) == exactly allow-list [" + TARGET_ALLOW_PAIRS.join(", ") + "]: added only, removed [], no other pair", baseTools.length === 41 && deep(added, [...TARGET_ALLOW].sort()) && removed.length === 0 && deep(extraPairs, [...TARGET_ALLOW_PAIRS].sort()), cv.targetBaseline);
      check("[target] runtime coverage " + (69 + TARGET_ALLOW_PAIRS.length) + " covered / 165 empty / " + (66 - TARGET_ALLOW_PAIRS.length) + " remaining (= c6a3f8d 69/165/66 + allow-list), tool gated", cv.toolGated && cv.roleFieldTools === 41 + TARGET_ALLOW.length && cv.coveredPairs === 69 + TARGET_ALLOW_PAIRS.length && cv.rootEmptyPairs === 165 && cv.remainingPairs === 66 - TARGET_ALLOW_PAIRS.length, cv);
    } else
    check("runtime coverage 69 covered / 165 empty / 66 remaining (projection; source tally 68/165/67 unchanged), tool gated", cv.toolGated && cv.roleFieldTools === 41 && cv.coveredPairs === 69 && cv.rootEmptyPairs === 165 && cv.remainingPairs === 66, cv);
    check("R2 list sealed digest, 165 entries, matches catalog, tool absent, overlap []", cv.emptyListSha === PINNED["slice26-draft/C10-slice26a-empty-pairs.txt"] && listedPairs.length === 165 && cv.emptyListMatchesCatalog && cv.toolAbsentFromList && overlap.length === 0, cv);

    stage("browser");
    const {chromium} = require(path.join(NODE_MODULES, "playwright"));
    browser = await chromium.launch({executablePath: CHROME, headless: true, chromiumSandbox: true,
      args: ["--disable-background-networking", "--disable-sync", "--no-first-run", "--disable-component-update", "--disable-domain-reliability"]});
    const ctx = await browser.newContext({serviceWorkers: "block", viewport: {width: 1320, height: 900}});
    const submissions = [];
    await ctx.route("**/*", async route => {
      const req = route.request(); const url = new URL(req.url());
      proof.requests.browser++;
      if (url.origin !== origin.origin) { proof.offOrigin.count++; proof.offOrigin.browserBlocked.push(url.href); if (url.port === "8788") proof.offOrigin.to8788++; return route.abort(); }
      if (req.method() === "POST" && url.pathname === "/api/tasks/role") submissions.push(req.postDataJSON());
      return route.continue();
    });
    const page = await ctx.newPage();
    proof.pageErrors = [];
    page.on("pageerror", e => proof.pageErrors.push("[" + proof.operation + "] " + String(e.message).slice(0, 200)));
    await page.goto(origin.href, {waitUntil: "domcontentloaded"});
    const view = await page.evaluate(() => document.getElementById("role-form")?.closest('[id$="-view"]')?.id?.replace(/-view$/, ""));
    const showRoleView = async () => { if (view && !(await page.locator("#role-form").isVisible())) await page.locator('button[data-view="' + view + '"]').first().click(); };
    await showRoleView();
    await page.locator("#role-form").waitFor({state: "visible", timeout: 15000});
    const ctl = i => page.locator("#role-fields [data-role-path]").nth(i);
    const fld = k => page.locator("#role-fields [data-role-path='" + JSON.stringify([k]) + "']");
    const setDetails = open => page.evaluate(o => { const d = document.getElementById("role-raw-json"); if (d) d.open = o; }, open);
    const rawText = () => page.locator("#role-input").inputValue();
    const rawJson = async () => { try { return JSON.parse(await rawText()); } catch { return undefined; } };
    const setRaw = v => page.evaluate(x => { const i = document.getElementById("role-input"); i.value = x; i.dispatchEvent(new Event("input", {bubbles: true})); }, v);
    const idle = () => page.waitForFunction(() => !document.getElementById("role-submit").disabled, null, {timeout: 60000}).catch(() => {});
    const pick = async (site, toolId) => { if (site) await page.locator("#role-site").selectOption(site); if (toolId) await page.locator("#role-tool").selectOption(toolId); };
    const toolOptions = () => page.$$eval("#role-tool option", os => os.map(o => o.value));
    const gotoTool = async (site, toolId) => { await showRoleView(); await pick(site); await pick(null, toolId);
      if (!(await ctl(0).isVisible().catch(() => false))) { const other = (await toolOptions()).find(o => o && o !== toolId); if (other) { await pick(null, other); await pick(null, toolId); } }
      await ctl(0).waitFor({state: "visible", timeout: 10000}); };
    const uiState = () => page.evaluate(() => { const box = document.getElementById("role-fields"); const controls = box ? [...box.querySelectorAll("[data-role-path]")] : []; const mf = document.getElementById("role-media-field"); const md = document.getElementById("role-media");
      return {detailsOpen: document.getElementById("role-raw-json")?.open, fields: controls.length, unlabeled: controls.filter(x => !x.labels?.length).length,
        paths: controls.map(x => JSON.parse(x.dataset.rolePath)), types: controls.map(x => x.dataset.roleType ?? null), labels: controls.map(x => x.labels?.[0]?.textContent.trim() ?? null), values: controls.map(x => x.value),
        text: controls.filter(x => x.tagName === "INPUT" && x.type === "text").length, number: controls.filter(x => x.tagName === "INPUT" && x.type === "number").length,
        selectPaths: controls.filter(x => x.tagName === "SELECT").map(x => JSON.parse(x.dataset.rolePath).join(".")),
        selectOptions: controls.filter(x => x.tagName === "SELECT").map(x => [...x.options].map(o => [o.textContent.trim(), o.value])),
        select: box ? box.querySelectorAll("select").length : 0, textarea: box ? box.querySelectorAll("textarea").length : 0, stepAttrs: box ? box.querySelectorAll("[step]").length : 0,
        labelFor: box ? box.querySelectorAll("label[for]").length : 0, labelForUnresolved: box ? [...box.querySelectorAll("label[for]")].filter(x => !document.getElementById(x.htmlFor)).length : 0,
        mediaHidden: mf ? (mf.hidden || !mf.offsetParent) : true, mediaDisabled: md ? md.disabled : null, ariaInvalid: document.getElementById("role-input").getAttribute("aria-invalid")}; });
    const focusId = () => page.evaluate(() => { const a = document.activeElement; if (!a || a === document.body) return "body";
      if (a.dataset?.rolePath) return JSON.parse(a.dataset.rolePath).join("."); if (a.tagName === "SUMMARY") return "summary"; return a.id ? "#" + a.id : a.tagName.toLowerCase(); });
    async function post(trigger) {
      const before = submissions.length;
      const responseP = page.waitForResponse(r => new URL(r.url()).pathname === "/api/tasks/role" && r.request().method() === "POST", {timeout: 20000});
      responseP.catch(() => {});
      if (trigger) await trigger(); else await page.locator("#role-submit").click({timeout: 8000});
      const response = await responseP; let reply = null; try { reply = await response.json(); } catch {}
      await idle();
      return {status: response.status(), reply, wire: submissions.slice(before)};
    }
    const fillPins = async (job, pins = PIN_A) => { await fld("job_id").fill(job); for (const [k, v] of Object.entries(pins)) await fld(k).fill(String(v)); await page.waitForTimeout(150); };
    const freshForm = async () => { await gotoTool(SITE, TOOL); await setRaw(JSON.stringify(ex)); await setDetails(false); await page.waitForTimeout(150); };

    // ---- P1 ----
    stage("P1");
    await showRoleView(); await pick("PH"); const phOpts = await toolOptions(); await pick("CN"); const cnOpts = await toolOptions();
    proof.ui.availability = {onCN: cnOpts.includes(TOOL), onPH: phOpts.includes(TOOL)};
    check("P1 CN-only availability: selectable on CN, absent on PH", proof.ui.availability.onCN && !proof.ui.availability.onPH, proof.ui.availability);
    await freshForm();
    { const ui = await uiState(); const U = proof.ui.P1 = ui;
      check("P1 10 controls = 8 input[type=text] + 2 select (include_original_media, publish_externally; 是/否; initial false), 0 number, 0 textarea, no step", ui.fields === 10 && ui.text === 8 && ui.number === 0 && ui.select === 2 && ui.textarea === 0 && ui.stepAttrs === 0 &&
        deep(ui.selectPaths, BOOLS) && ui.selectOptions.every(o => deep(o, [["是", "true"], ["否", "false"]])) && ui.values[8] === "false" && ui.values[9] === "false", U);
      check("P1 every label[for] resolves, label text == path, DOM order == §4.2, data-role-type string x8 / boolean x2", ui.unlabeled === 0 && ui.labelFor === 10 && ui.labelForUnresolved === 0 &&
        deep(ui.labels, LEAF_ORDER) && deep(ui.paths.map(p => p.join(".")), LEAF_ORDER) && deep(ui.types, TYPES), U);
      check("P1 no media UI (#role-media-field hidden, #role-media disabled), #role-raw-json collapsed", ui.mediaHidden === true && ui.mediaDisabled === true && ui.detailsOpen === false, {mediaHidden: ui.mediaHidden, mediaDisabled: ui.mediaDisabled, detailsOpen: ui.detailsOpen}); }

    // ---- P2 ----
    stage("P2");
    { await freshForm(); await ctl(0).focus(); const seq = [await focusId()];
      for (let i = 1; i < 10; i++) { await page.keyboard.press("Tab"); seq.push(await focusId()); }
      await page.keyboard.press("Tab"); const afterLast = await focusId();
      await page.keyboard.press("Tab"); const afterSummary = await focusId();
      const K = proof.ui.P2 = {seq, afterLast, afterSummary};
      check("P2 Tab walks 10 controls in §4.2 order -> #role-raw-json summary -> #role-submit", deep(seq, LEAF_ORDER) && afterLast === "summary" && afterSummary === "#role-submit", K);
      // select keyboard change
      const sel = fld("include_original_media"); await sel.focus();
      await page.keyboard.press("ArrowUp"); await page.waitForTimeout(150); const vUp = await sel.inputValue(); const rUp = (await rawJson())?.include_original_media;
      await page.keyboard.press("ArrowDown"); await page.waitForTimeout(150); const vDown = await sel.inputValue(); const rDown = (await rawJson())?.include_original_media;
      K.select = {focused: await focusId(), vUp, rUp, vDown, rDown};
      check("P2 select reachable and changeable via Arrow keys (否->是->否), raw JSON boolean follows (true/false)", K.select.focused === "include_original_media" && vUp === "true" && rUp === true && vDown === "false" && rDown === false, K.select);
      await freshForm();
      const t0 = await taskCount();
      const enter = await post(async () => { await fld("job_id").focus(); await page.keyboard.press("Enter"); });
      await freshForm();
      const space = await post(async () => { await page.locator("#role-submit").focus(); await page.keyboard.press("Space"); });
      K.enter = {http: enter.status, posts: enter.wire.length, code: errCode(enter.reply)}; K.space = {http: space.status, posts: space.wire.length, code: errCode(space.reply)};
      K.tasksDelta = (await taskCount()) - t0;
      check("P2 Enter in a text input submits (1 POST) and Space on focused submit submits (1 POST); unedited example -> 400, 0 tasks", enter.wire.length === 1 && space.wire.length === 1 &&
        enter.status === 400 && space.status === 400 && K.tasksDelta === 0, K); }

    // ---- P3 (up to wire) + P4 (Option (a): 409) ----
    stage("P3");
    { await freshForm(); const job = "qa-31c-p4-" + runId; await fillPins(job);
      const want = {...clone(ex), job_id: job, ...PIN_A};
      const D = proof.runs.P3 = {want};
      await fld("publish_externally").selectOption("true"); await page.waitForTimeout(120); D.boolTrue = (await rawJson())?.publish_externally;
      await fld("publish_externally").selectOption("false"); await page.waitForTimeout(120); D.boolFalse = (await rawJson())?.publish_externally;
      check("P3 booleans stay JSON booleans via select (true -> true, false -> false)", D.boolTrue === true && D.boolFalse === false, {t: D.boolTrue, f: D.boolFalse});
      const other = (await toolOptions()).find(o => o && o !== TOOL);
      D.switchedTo = other; await pick(null, other); await page.waitForTimeout(200); await pick(null, TOOL); await ctl(0).waitFor({state: "visible", timeout: 10000}); await page.waitForTimeout(150);
      const back = await uiState(); D.valuesAfterSwitch = back.values; D.rawAfterSwitch = await rawJson();
      check("P3 CN draft retained across tool switch-away/back (all 10 values + raw JSON)", other && deep(D.rawAfterSwitch, want) && deep(back.values, LEAF_ORDER.map(k => String(want[k]))), {other, values: back.values});
      const raw = await rawJson();
      check("P3 raw JSON == intended typed input; report_revision string 'archived-original'; booleans JSON false", deep(raw, want) && raw.report_revision === "archived-original" && raw.include_original_media === false && raw.publish_externally === false, raw);

      stage("P4");
      const t0 = await taskCount();
      const r = await post();
      const wire = r.wire[0] || {};
      const R = proof.runs.P4 = {http: r.status, code: errCode(r.reply), reply: r.reply, posts: r.wire.length, wire};
      R.tasksDelta = (await taskCount()) - t0;
      check("P3 parity: UI controls -> raw JSON -> HTTP POST wire input deep-equal; wire tool/site CN, media none", r.wire.length === 1 && deep(wire.input, raw) && deep(wire.input, want) && wire.tool_id === TOOL && wire.site === SITE && (!wire.media || wire.media.length === 0),
        {wire: wire.input, tool: wire.tool_id, site: wire.site, media: wire.media});
      check("P4 approved pin A (4e3798.. / archived-original / 12ee755c..) in empty store -> HTTP 409 bulletin_source_unavailable, 0 tasks", r.status === 409 && R.code === "bulletin_source_unavailable" && errText(r.reply).includes(M.bulletin) && R.tasksDelta === 0, {http: R.http, code: R.code, reply: R.reply, tasksDelta: R.tasksDelta}); }

    // ---- N1 ----
    stage("N1");
    { await freshForm();
      for (const [k, bad] of [["malformed", '{"site":'], ["array", "[]"], ["null", "null"]]) {
        const s0 = submissions.length; const t0 = await taskCount();
        await setRaw(bad); await page.waitForTimeout(150);
        await page.evaluate(() => document.getElementById("role-form").requestSubmit()); await page.waitForTimeout(600);
        const s = await uiState(); const t1 = await taskCount();
        await setRaw(JSON.stringify(ex)); await page.waitForTimeout(150); const rec = await uiState();
        const r = proof.negative["N1_" + k] = {posts: submissions.length - s0, tasksDelta: t1 - t0, fields: s.fields, detailsOpen: s.detailsOpen, ariaInvalid: s.ariaInvalid, recoveredFields: rec.fields, recoveredPaths: rec.paths.map(p => p.join("."))};
        check("N1 " + k + ": controls cleared, raw panel open, 0 POSTs, 0 tasks; valid JSON recovery restores 10 controls", r.posts === 0 && r.tasksDelta === 0 && r.fields === 0 && r.detailsOpen === true && r.recoveredFields === 10 && deep(r.recoveredPaths, LEAF_ORDER), r);
      }
      await setDetails(false); }

    // ---- N2 ----
    stage("N2");
    { const good = {...clone(ex), job_id: "qa-31c-n2-" + runId, ...PIN_A}; const t0 = await taskCount();
      for (const [k, packet, want] of [["site_PH", {tool_id: TOOL, site: "PH", input: {...good, site: "PH"}}, "wrong_tool_site"], ["site_US", {tool_id: TOOL, site: "US", input: {...good, site: "US"}}, "wrong_tool_site"],
        ["media_obj", {tool_id: TOOL, site: SITE, input: good, media: [{}]}, "invalid_media_count"], ["media_str", {tool_id: TOOL, site: SITE, input: good, media: "x"}, "invalid_media"]]) {
        const r = await request("/api/tasks/role", packet); let reply = null; try { reply = JSON.parse(r.bytes); } catch {}
        const N = proof.negative["N2_" + k] = {http: r.status, code: errCode(reply), reply, want};
        check("N2 " + k + " -> 400 " + want, r.status === 400 && N.code === want, N);
      }
      const t1 = await taskCount(); proof.negative.N2_tasksDelta = t1 - t0;
      check("N2 0 unintended tasks", t1 === t0, {t0, t1}); }

    // ---- N3 / N4 (through the normal intake form) ----
    async function failRun(key, prep, wantHttp, wantCode, wantMsg) {
      stage(key);
      await freshForm();
      const N = proof.negative[key] = {};
      await prep(N); await page.waitForTimeout(150);
      N.raw = await rawJson();
      const t0 = await taskCount();
      const r = await post(async () => { await page.evaluate(() => document.getElementById("role-form").requestSubmit()); });
      N.http = r.status; N.posts = r.wire.length; N.code = errCode(r.reply); N.reply = r.reply; N.wireInput = r.wire[0]?.input;
      N.tasksDelta = (await taskCount()) - t0;
      check(key + " -> " + wantHttp + " " + wantCode + (wantMsg ? " (" + wantMsg + ")" : "") + ", 1 POST, 0 tasks", N.http === wantHttp && N.code === wantCode && N.posts === 1 && N.tasksDelta === 0 && (!wantMsg || errText(r.reply).includes(wantMsg)),
        {http: N.http, code: N.code, reply: N.reply, posts: N.posts, tasksDelta: N.tasksDelta});
      await setRaw(JSON.stringify(ex));
    }
    const job = "qa-31c-neg-" + runId;
    const without = (o, k) => { const c = clone(o); delete c[k]; return c; };
    const neg = [
      ["N3_unedited_example", async () => {}, 400, "invalid_role_packet", M.jobId],
      ["N3_extra_key", async () => { await setRaw(JSON.stringify({...ex, job_id: job, ...PIN_A, qa_extra_key: "x"})); }, 400, "invalid_role_packet", M.keys],
      ["N3_missing_key", async () => { await setRaw(JSON.stringify(without({...ex, job_id: job, ...PIN_A}, "publish_externally"))); }, 400, "invalid_role_packet", M.keys],
      ["N3_scope_changed", async () => { await fillPins(job); await fld("scope").fill("authorized_local_review"); }, 400, "invalid_role_packet", M.scope],
      ["N3_recipient_changed", async () => { await fillPins(job); await fld("recipient").fill("tiktok-video-director"); }, 400, "invalid_role_packet", M.scope],
      ["N3_purpose_changed", async () => { await fillPins(job); await fld("purpose").fill("commercial_reuse"); }, 400, "invalid_role_packet", M.scope],
      ["N3_include_original_media_true", async N => { await fillPins(job); await fld("include_original_media").selectOption("true"); await page.waitForTimeout(120); N.serialised = (await rawJson())?.include_original_media; }, 400, "invalid_role_packet", M.flags],
      ["N3_publish_externally_true", async N => { await fillPins(job); await fld("publish_externally").selectOption("true"); await page.waitForTimeout(120); N.serialised = (await rawJson())?.publish_externally; }, 400, "invalid_role_packet", M.flags],
      ["N3_report_task_id_not_hex", async () => { await fillPins(job); await fld("report_task_id").fill("not-a-32-hex-task-id"); }, 400, "invalid_role_packet", M.taskId],
      ["N3_report_task_id_unregistered", async () => { await fillPins(job); await fld("report_task_id").fill("0123456789abcdef0123456789abcdef"); }, 400, "invalid_role_packet", M.unreg],
      ["N3_wrong_report_revision", async () => { await fillPins(job); await fld("report_revision").fill("archived-revised"); }, 400, "invalid_role_packet", M.pins],
      ["N3_wrong_report_sha256", async () => { await fillPins(job); await fld("report_sha256").fill("0".repeat(64)); }, 400, "invalid_role_packet", M.pins],
      ["N4_pin_A_empty_store", async () => { await fillPins(job, PIN_A); }, 409, "bulletin_source_unavailable", M.bulletin],
      ["N4_pin_B_empty_store", async () => { await fillPins(job, PIN_B); }, 409, "bulletin_source_unavailable", M.bulletin],
    ];
    for (const [key, prep, h, c, msg] of neg) { try { await failRun(key, prep, h, c, msg); } catch (e) { check(key + " completed without exception", false, String(e.message).slice(0, 300)); } }
    check("N3 select true serialises to JSON boolean true on the wire (not string)", proof.negative.N3_include_original_media_true?.wireInput?.include_original_media === true && proof.negative.N3_publish_externally_true?.wireInput?.publish_externally === true,
      {a: proof.negative.N3_include_original_media_true?.wireInput?.include_original_media, b: proof.negative.N3_publish_externally_true?.wireInput?.publish_externally});

    // ---- R1: 68 prior covered pairs vs sealed Slice 30c attempt-1 proof ----
    stage("R1");
    const p30 = readJson(P30), p30i = readJson(P30_INT);
    const prior = covered.filter(p => p.id !== TOOL);
    const reg = proof.r1 = {pairs: prior.length, baseline: path.relative(C10, P30).replace(/\\/g, "/"), baselineSha: fileSha(P30), intBaseline: path.relative(ROOT, P30_INT).replace(/\\/g, "/"), intBaselineSha: fileSha(P30_INT), mode: "render-only exact control counts/types (fields/text/number/select/textarea)", failed: [], results: {}};
    for (const p of prior) {
      const key = p.id + ":" + p.site; const exp = example(catalog[p.id], p.site);
      try {
        await showRoleView(); await pick(p.site, p.id); await ctl(0).waitFor({state: "visible", timeout: 10000}); await setRaw(JSON.stringify(exp)); await setDetails(false); await page.waitForTimeout(80); const ui = await uiState();
        const pick30 = j => key === "ph-director-eight-section-intake:PH" ? j.ui?.P1 : j.r1?.results?.[key]?.got;
        const b = pick30(p30), bi = pick30(p30i), f1b = F1B_IDS.has(p.id);
        const got = {fields: ui.fields, text: ui.text, number: ui.number, select: ui.select, textarea: ui.textarea};
        const norm = x => x && {fields: x.fields, text: x.text, number: x.number, select: x.select ?? 0, textarea: x.textarea ?? 0};
        const base = f1b ? null : norm(b), baseInt = norm(bi);
        const uiOk = ui.unlabeled === 0 && ui.labelForUnresolved === 0 && ui.fields === leaves(exp).length;
        if (TARGET_DIR && TARGET_ALLOW_PAIRS.includes(key)) reg.results[key] = {pass: uiOk, got, baseline: null, intBaseline: null, pin: "[target] allow-list pair: no c6a3f8d / Slice 30 baseline exists; uiOk (0 unlabeled, 0 unresolved label[for], fields == example leaves)", uiOk, allowList: true};
        else
        reg.results[key] = {pass: Boolean(baseInt) && deep(got, baseInt) && (f1b || (Boolean(base) && deep(got, base))) && uiOk, got, baseline: base, intBaseline: baseInt, pin: f1b ? "P30_INT only (F1b/S12 integrated 17-text-field baseline)" : "P30 + P30_INT", uiOk};
      } catch (e) { reg.results[key] = {pass: false, error: String(e.message).slice(0, 200)}; }
      if (!reg.results[key].pass) reg.failed.push(key);
    }
    if (TARGET_DIR) { const allowSeen = Object.keys(reg.results).filter(k => reg.results[k].allowList).sort(); reg.allowList = allowSeen;
      check("[target] R1 " + (68 + TARGET_ALLOW_PAIRS.length) + "/" + (68 + TARGET_ALLOW_PAIRS.length) + " prior covered pairs: 68 c6a3f8d pairs exact control signatures == sealed c10-s30-local integrated attempt-1 proof AND sealed Slice 30c attempt-1 proof (66 non-F1b/S12) [Role 2 dual-pin] + allow-list [" + TARGET_ALLOW_PAIRS.join(", ") + "] uiOk", reg.pairs === 68 + TARGET_ALLOW_PAIRS.length && deep(allowSeen, [...TARGET_ALLOW_PAIRS].sort()) && reg.failed.length === 0 && reg.baselineSha === PINNED["slice30-draft/C10-slice30c-proof-attempt1.json"] && reg.intBaselineSha === P30_INT_SHA, {pairs: reg.pairs, allowList: allowSeen, failed: reg.failed.slice(0, 10)});
    } else
    check("R1 68/68 prior covered pairs: exact control signatures == sealed c10-s30-local integrated attempt-1 proof (68) and sealed Slice 30c attempt-1 proof (66 non-F1b/S12) [Role 2 dual-pin]", reg.pairs === 68 && reg.failed.length === 0 && reg.baselineSha === PINNED["slice30-draft/C10-slice30c-proof-attempt1.json"] && reg.intBaselineSha === P30_INT_SHA, {pairs: reg.pairs, failed: reg.failed.slice(0, 10)});

    // ---- R2: 165/165 ruling sweep ----
    stage("R2");
    const btn = () => page.evaluate(() => { const b = document.getElementById("role-example"); return {visible: Boolean(b.offsetParent), text: b.textContent.trim()}; });
    const er = proof.r2 = {ruling: RULING, source: path.relative(C10, EMPTY_LIST).replace(/\\/g, "/"), shaBefore: fileSha(EMPTY_LIST), total: listedPairs.length, passed: 0, failures: []};
    for (const pair of listedPairs) {
      try {
        await showRoleView(); const [tId, tSite] = pair.split(":"); await pick(tSite, tId);
        const sent = JSON.stringify({sweep_draft: "c10s31c", pair}); await setRaw(sent);
        const f0 = (await uiState()).fields; const b0 = await btn();
        await page.locator("#role-example").click(); const fill = await rawJson(); const b1 = await btn(); const f1 = (await uiState()).fields;
        await page.locator("#role-example").click(); const back = await rawText(); const b2 = await btn();
        const ok = f0 === 0 && f1 === 0 && b0.visible && b0.text === "填入示例" && deep(fill, {}) && b1.text === "撤回示例" && back === sent && b2.text === "填入示例";
        if (ok) er.passed++; else er.failures.push({pair, f0, f1, b0, fill, b1, back, b2});
      } catch (e) { er.failures.push({pair, error: String(e.message).slice(0, 200)}); }
    }
    er.shaAfter = fileSha(EMPTY_LIST);
    check("R2 165/165 填入示例 inserts {} -> 撤回示例 -> undo restores exact draft, 0 role-field controls, list sha before/after", er.total === 165 && er.passed === 165 && er.shaBefore === PINNED["slice26-draft/C10-slice26a-empty-pairs.txt"] && er.shaAfter === er.shaBefore, {passed: er.passed, failures: er.failures.slice(0, 5)});

    stage("final task census");
    const finalTasks = (await listTasks()).map(t => t.id);
    proof.taskCensus = {final: finalTasks, expected: [], storeEntriesOnDisk: walkCount(tasksDir)};
    check("0 tasks and 0 task files across the whole run (empty store stays empty)", finalTasks.length === 0 && proof.taskCensus.storeEntriesOnDisk === 0, proof.taskCensus);

    stage("H2 network");
    proof.serverConnections = connectionsOf(qaPid);
    const loop = a => a === "127.0.0.1" || a === "0.0.0.0" || a === "::" || a === "::1";
    check("H2 QA server PID: loopback only, 0 connections to :8788", proof.serverConnections.every(c => loop(c.local) && loop(c.remote) && c.rport !== 8788 && c.lport !== 8788), proof.serverConnections);
    check("H2 0 off-origin and 0 :8788 browser requests; node requests origin-confined", proof.offOrigin.count === 0 && proof.offOrigin.to8788 === 0, proof.offOrigin);
    check("zero page errors", proof.pageErrors.length === 0, proof.pageErrors.slice(0, 5));
    proof.checkoutStatus = TARGET_DIR ? treeDigest(TARGET_DIR) : git(["status", "--porcelain=v1"], resolved).trim();
    check(TARGET_DIR ? "target extraction: zero modifications (tree digest == --target-digest)" : "disposable checkout: zero tracked modifications",
      TARGET_DIR ? proof.checkoutStatus.digest === TARGET_DIGEST : git(["status", "--porcelain=v1", "--untracked-files=no"], resolved).trim() === "", proof.checkoutStatus);
  } catch (e) {
    proof.exception = {operation: proof.operation, message: e.message, stderr: e.stderr ? String(e.stderr).trim() : undefined};
    log("EXCEPTION " + e.message);
  } finally {
    stage("teardown");
    const cleanup = async (key, fn) => { try { proof.teardown[key] = await fn(); } catch (e) { proof.teardown[key] = false; (proof.teardownErrors ??= {})[key] = e.message; } };
    await cleanup("browserClosed", async () => { if (!browser) return null; await browser.close(); return true; });
    await cleanup("server_stopped", async () => { if (!server) return null; if (server.child.pid !== qaPid) throw new Error("PID ownership mismatch"); await isolation.stopServer(server); await pause(300); return !pidAlive(qaPid); });
    await cleanup("qaPortClosed", () => origin ? portClosed(Number(origin.port)) : null);
    await cleanup("zeroOutboundAttempts", () => {
      if (!audit || !fs.existsSync(audit)) return null;
      const lines = fs.readFileSync(audit, "utf8").trim().split(/\r?\n/);
      proof.pythonAudit = lines;
      return lines.length === 1 && lines[0] === "active:" + qaPid;
    });
    for (const [k, v] of Object.entries(oldEnv)) { if (v === undefined) delete process.env[k]; else process.env[k] = v; }
    await cleanup("profile_removed", () => {
      if (!profile) return null;
      if (!profile.name.includes("c10s31i-" + runId)) throw new Error("profile ownership mismatch");
      return isolation.removeProfile(profile) !== false && !fs.existsSync(profile.dir);
    });
    await cleanup("guardRemoved", () => { if (!guardDir) return null; if (!path.basename(guardDir).startsWith("c10s31i-guard-")) throw new Error("guard ownership"); fs.rmSync(guardDir, {recursive: true}); return !fs.existsSync(guardDir); });
    await cleanup("checkoutRemoved", () => {
      if (TARGET_DIR) { // target mode: the extraction is kept, never removed; it must be byte-identical after the run
        proof.target = proof.target || {dir: TARGET_DIR, sha: TARGET_SHA, wantDigest: TARGET_DIGEST};
        if (!proof.target.locationOk || !proof.target.before || proof.target.before.digest !== TARGET_DIGEST) { // unvalidated or rejected: never re-read
          proof.target.afterSkipped = proof.target.rejected ? "rejected (" + proof.target.rejected + "): not re-read" : "not validated: not re-read"; return proof.target.rejected ? false : null; }
        proof.target.after = treeDigest(TARGET_DIR); return proof.target.after.digest === TARGET_DIGEST; }
      if (!checkoutRegistered) return !fs.existsSync(checkout);
      const r = path.resolve(checkout);
      if (path.dirname(r) !== OUT) throw new Error("resolved dirname mismatch");
      const blocks = git(["worktree", "list", "--porcelain"]).split(/\r?\n\r?\n/);
      const mine = blocks.find(b => b.split(/\r?\n/).some(x => x.startsWith("worktree ") && path.resolve(x.slice(9)).toLowerCase() === r.toLowerCase()));
      if (!mine || !mine.includes("HEAD " + QA_SHA) || !/^detached$/m.test(mine)) throw new Error("worktree entry not detached at QA_SHA: " + mine);
      git(["worktree", "remove", "--force", r]);
      return !fs.existsSync(r);
    });
    await cleanup("postStateTargetIdentical", () => {
      proof.after = snapshot();
      const keys = Object.keys(proof.before || {});
      proof.diffKeys = keys.filter(k => !deep(proof.before[k], proof.after[k]));
      // Strict: target worktree, its branch ref, main, sealed files (31a/31b and all prior slices), :8788 listener.
      const strict = ["roleFieldsHead", "roleFieldsStatus", "roleFieldsWorktreeEntry", "seals", "listener8788"];
      const refLines = s => new Set(s.split(/\r?\n/).filter(Boolean));
      const rb = refLines(proof.before.refs), ra = refLines(proof.after.refs);
      proof.refsChanged = {removed: [...rb].filter(x => !ra.has(x)), added: [...ra].filter(x => !rb.has(x))};
      proof.unrelatedConcurrent = {diffKeys: proof.diffKeys.filter(k => !strict.includes(k)), refsChanged: proof.refsChanged,
        note: "Any movement listed here is outside the target worktree/branch/main and was observed read-only; it is attributed to concurrent unrelated work, not to this QA."};
      const targetRefsSame = refOf(proof.after.refs, TARGET_REF) === (TARGET_DIR ? refOf(proof.before.refs, TARGET_REF) : QA_SHA) && refOf(proof.after.refs, "refs/heads/main") === MAIN;
      return keys.length > 0 && strict.every(k => !proof.diffKeys.includes(k)) && targetRefsSame;
    });
    proof.sourceAfter = (() => { try { return observeSource(); } catch (e) { return {error: String(e.message)}; } })();
    proof.concurrentAttribution = {branch: SOURCE_REF, before: proof.sourceBefore?.ref, after: proof.sourceAfter?.ref, moved: proof.sourceBefore?.ref !== proof.sourceAfter?.ref, sourceStillAncestor: proof.sourceAfter?.sourceIsAncestor, attributedTo: "independent source-line slice (Slice 32+), not this run; this run never writes the source worktree/branch"};
    proof.postStateFullyIdentical = Array.isArray(proof.diffKeys) && proof.diffKeys.length === 0;
    await cleanup("h4After", () => { const a = proof.after; if (!a) return false;
      proof.h4After = {head: a.roleFieldsHead, porcelainLines: a.roleFieldsStatus.trim() ? a.roleFieldsStatus.trim().split(/\r?\n/).length : 0, main: refOf(a.refs, "refs/heads/main"), target: refOf(a.refs, TARGET_REF),
        integrationBefore: proof.integrationRefBefore, integrationAfter: refOf(a.refs, "refs/heads/feat/ws1-integration-c10-remaining")};
      return proof.h4After.head === (TARGET_DIR ? proof.before.roleFieldsHead : QA_SHA) && proof.h4After.porcelainLines === 0 && proof.h4After.main === MAIN &&
        proof.h4After.target === (TARGET_DIR ? refOf(proof.before.refs, TARGET_REF) : QA_SHA); });
    await cleanup("listener8788After", () => { const a = proof.after?.listener8788 || [];
      if (TARGET_DIR) { if (!proof.liveGuard || !proof.after) return false; proof.liveGuard.after = {listener8788: a, pid15944Alive: pidAlive(15944)}; return deep(proof.liveGuard.after, proof.liveGuard.before); }
      return a.length >= 1 && a.every(x => x.pid === 15944 && x.address === "127.0.0.1"); });
    await cleanup("slice31abPreserved", () => { const now = Object.fromEntries(fs.readdirSync(SRC).filter(n => /^C10-slice31[ab]-/.test(n)).map(n => [n, fileSha(path.join(SRC, n))]));
      proof.slice31abAfter = now; return Object.keys(now).length >= 5 && deep(now, proof.slice31abBefore); });
    proof.h3 = {server_stopped: proof.teardown.server_stopped === true, profile_removed: proof.teardown.profile_removed === true, worktree_removed: proof.teardown.checkoutRemoved === true, qaPid};
    proof.pass = !proof.exception && proof.failures.length === 0 && Object.values(proof.teardown).every(v => v === true);
    proof.finishedUTC = new Date().toISOString();
    let n = 1; while (fs.existsSync(path.join(OUT, "integration-c10-s31-proof-attempt" + n + ".json"))) n++;
    const file = path.join(OUT, "integration-c10-s31-proof-attempt" + n + ".json");
    fs.writeFileSync(file, JSON.stringify(proof, null, 2) + "\n", {flag: "wx"});
    const summary = {pass: proof.pass, attempt: n, file, sha256: fileSha(file), checks: proof.checks.length, passed: proof.checks.filter(c => c.ok).length,
      failures: proof.failures, failDetail: proof.checks.filter(c => !c.ok).map(c => ({n: c.name, d: JSON.stringify(c.detail ?? null).slice(0, 600)})),
      exception: proof.exception, teardown: proof.teardown, teardownErrors: proof.teardownErrors, diffKeys: proof.diffKeys, unrelatedConcurrent: proof.unrelatedConcurrent, origin: proof.qaOrigin, qaPid: proof.qaPid,
      p4: proof.runs.P4 && {http: proof.runs.P4.http, code: proof.runs.P4.code, tasksDelta: proof.runs.P4.tasksDelta},
      negative: Object.fromEntries(Object.entries(proof.negative).filter(([, v]) => v && typeof v === "object").map(([k, v]) => [k, [v.http ?? v.posts, v.code ?? null, v.tasksDelta ?? null]])),
      r1: proof.r1 && {pairs: proof.r1.pairs, failed: proof.r1.failed}, r2: proof.r2 && {passed: proof.r2.passed, total: proof.r2.total}, taskCensus: proof.taskCensus};
    log("SUMMARY " + JSON.stringify(summary));
    fs.writeFileSync(path.join(OUT, "integration-c10-s31-qa-attempt" + n + ".log"), logLines.join("\n") + "\n", {flag: "wx"});
    process.exitCode = proof.pass ? 0 : 1;
  }
}
main().catch(e => { console.error(e); process.exitCode = 1; });
