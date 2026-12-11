"use strict";
// C-10 Slice 33 INTEGRATED - isolated runtime QA for PH-only ph-live-stage-talkbook-intake on 9fefa56a (cherry-pick -x of 32b7eb62 onto c7057895); adapted from sealed slice33-draft/C10-slice33c-qa-r3.cjs per the c10-s32-local adapter pattern.
// Contract: C10-slice33a-preflight.md r2 §5.1 (17 leaves, exact validator strings), §6.3 (S-a / S-b seed chains), §8 (H1-H5, S1, P1-P5, N1-N4, R1, R2)
// plus C10-slice33b-commit-receipt.md §6 item 5 (keyboard, visible error text, light/dark + narrow-window spot checks).
// Seeds: C10-slice33c-seeds-r2.json (SHA-256 verified at load; <...> placeholders filled from 202 replies at run time).
// Adapted from slice32-draft/C10-slice32c-qa-attempt3.cjs (pre-gate, snapshot, qa-isolation launcher, python outbound guard, origin confinement,
// disposable detached checkout, PID-owned teardown). Synthetic offline only; disposable store seeded only through POST /api/tasks/role.
// No product source edits, no commits/branches/refs. Ruling: "Keep 填入示例 for empty examples".
// Modes:  --dry        static self-check only (constants, pinned inputs, seeds + SHA-256, leaf list, receipt keys, N3/N4 matrix counts);
//                      launches NO server, checkout, browser or git command.
//         --run=<N>    full runtime QA, run N (refuses to overwrite C10-slice33c-proof-run<N>.json / C10-slice33c-qa-run<N>.log).
//         (no flag)    refuses to run.
const {createHash, randomUUID} = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");

const ARGS = process.argv.slice(2);
const DRY = ARGS.includes("--dry");
const RUN_ARG = ARGS.find(a => /^--run=\d+$/.test(a));
const RUN = RUN_ARG ? Number(RUN_ARG.slice(6)) : null;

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
const treeDigest = dir => { const [digest, files] = require("node:child_process").execFileSync(PY, ["-I", "-B", "-c", TREE_DIGEST_PY, dir], {encoding: "utf8", timeout: 300000}).trim().split(/\s+/); return {digest, files: Number(files)}; };
const targetInPlaceOk = dir => fs.existsSync(dir) && fs.statSync(dir).isDirectory() && !fs.existsSync(path.join(dir, ".git")) &&
  !(dir.toLowerCase() + path.sep).startsWith(path.resolve(ROOT).toLowerCase() + path.sep);
const OUT = path.resolve(__dirname);
const C10 = path.join(ROOT, "work/ws-2026-12-02/ws1-frontend-visual-ux/build/c10"); // sealed source evidence root (read-only)
const SRC = path.join(C10, "slice33-draft"); // sealed Slice 33 source packet (read-only)
const CONCURRENT = /(^|\/)(slice3[4-9]|C10-slice3[4-9])/i; // independent Slice 34+ movement under build/c10 (observed, not compared)
const INT_WT = path.join(ROOT, ".local/ws1-integration-c10-remaining"); // integration target worktree (strict)
const INTEG = path.resolve(C10, "..", "integration", "c10-s32-local");
const ROLE_WT = path.join(ROOT, ".local/ws1-c10-role-fields");
const GIT = "C:/Users/Administrator/.cache/codex-runtimes/codex-primary-runtime/dependencies/native/git/cmd/git.exe";
const PY = "C:/Users/Administrator/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe";
const NODE_MODULES = path.join(process.env.USERPROFILE || "", ".cache", "codex-runtimes", "codex-primary-runtime", "dependencies", "node", "node_modules");
const CHROME = "C:/Program Files/Google/Chrome/Application/chrome.exe";

const QA_SHA = "9fefa56ac939ee8179b09c4373cfe67928a45557"; // integrated SHA (cherry-pick -x of SOURCE_SHA)
const SOURCE_SHA = "32b7eb621ce628c214b4c74e2f412aa846c07711"; // dual-approved source (Slice 33b)
const PARENT = "c705789529f6fddc1fc3e92ed76b6ecbb86f9872"; // accepted Slice 32 integration parent
// secondary-ref slot: the source harness held the integration ref here; the integrated harness holds the source branch (must stay at SOURCE_SHA).
const INTEGRATION_PREFIX = "32b7eb62";
const INTEGRATION_REF = "refs/heads/feat/ws1-c10-role-fields";
const PARKED = ["d2019748d472359c0a43ca81201ddac3c434fe65", "4132d832cbfa7f031529a6428492c0d4392c0ce3"];
// r2 H-1: only "refs/..." lines count as parked refs; worktree "HEAD <sha>" lines in refs-before.txt are excluded.
const parkedRefsOf = refs => refs.split(/\r?\n/).filter(l => l.startsWith("refs/") && PARKED.some(p => l.endsWith(" " + p))).sort();
// r2 H-2: teardown gate. A created resource must report exactly true; an uncreated one (cleanup null) passes only with confirmed absence.
const teardownVerdict = (value, created, absent) => value === true ? "true" : (value === null && created === false && absent === true ? "not-created" : "fail");
const TARGET_REF = "refs/heads/feat/ws1-integration-c10-remaining"; // integration target ref (strict)
const SOURCE_REF = INTEGRATION_REF; // source branch (strict secondary slot)
const TOOL = "ph-live-stage-talkbook-intake";
const SITE = "PH";
const T_SAVE = "live-assortment-plan", T_INTAKE = "live-assortment-intake", T_TALK = "ph-live-seven-stage-talkbook";
const APP = "tools/dt-client-poster-mvp/web/app.js";
const RULING = "Keep 填入示例 for empty examples";
const S32_TARGET = "ph-local-listing-draft-intake:PH";
const F1B_IDS = new Set(["ad-competitor-channel-intake"]); // F1b/S12 (blob 022d4ece, integrated 17-text-field baseline): pinned to the integrated S32 proof only
const S32_INT_PROOF = path.join(C10, "../integration/c10-s32-local/integration-c10-s32-proof-attempt1.json");
const RESERVED_LIVE_PORT = 8788, LIVE_PID = 15944;

const SEEDS_FILE = path.join(SRC, "C10-slice33c-seeds-r2.json");
const SEEDS_SHA = "f00a2764a1016b56ceae708e0f969f531cbd86d9e05f88437e88bbdece7919b7";
// L42 slice 2c (target mode): sealed lane sibling inputs, copied byte-identical next to the harness after a sealed-hash check.
const LANE_S33 = path.join(ROOT, "work/ws-2026-12-02/ws1-frontend-visual-ux/build/integration/c10-s33-local");
const SIBLINGS = {"integration-c10-s33-refs-before.txt": "b8a0da1eaff72e4e4561bf6201f3cae4031c0b8379eb058cff4f52b0de41f2c5"}; // lane SHA256SUMS.txt line 9
const REFS_BEFORE = path.join(OUT, "integration-c10-s33-refs-before.txt"); // fresh integration-line baseline captured before attempt 1 (sealed in SHA256SUMS.txt)
const EMPTY_LIST = path.join(C10, "slice26-draft", "C10-slice26a-empty-pairs.txt");
const P32 = path.join(C10, "slice32-draft", "C10-slice32c-proof-attempt3.json");
const PINNED = { // path relative to build/c10 -> sha256 (lower-case); all re-hashed in --dry and in the run pre-gate
  "slice33-draft/C10-slice33a-preflight.md": "2f164a7bf99124d8d2294d505aec346ab72a26730aaf086fcd819617316090a6",
  "slice33-draft/C10-slice33b-commit-receipt.md": "33a3ff636b6cb9e7fb6297359eb6db76d6fba76c5546478e6207de1f20815786",
  "slice33-draft/C10-slice33b-commit-receipt.md.sha256": "5669e41a477c2b221c8affeecb1585ff7a911322063067866bc98caacec7a5c7",
  "slice33-draft/C10-slice33c-refs-before.txt": "1da4e145a99b1978e86fe69aca2e5149587f6d221449ec03ccb64228ce5fb59c",
  "slice33-draft/C10-slice33c-seeds-r1.json": "9fdc3862a1c9cf2b549e214938aece3059a42bd54f98dd9d182950336515b639",
  "slice33-draft/C10-slice33c-seeds-r2.json": SEEDS_SHA,
  "slice33-draft/C10-slice33c-receipt-partial-r1.md": "19595de118308754ea4151be3f0349d00673068cac54595b79a7903d67f9ae94",
  "slice33-draft/C10-slice33c-sha256-partial-r1.txt": "8a150d5199ae4708d50b8e9f44b9c74c8c329f2f4ea245f85e8f0979e19a5585",
  "slice33-draft/C10-slice33c-static-proof-partial-r1.json": "4ce56e664b088de37294999f39bfdd5c9f56f92272596ac875d1a49bc1cec885",
  "slice33-draft/C10-slice33c-receipt-attempt1.md": "5b54e65c937451cd7c5377160fd539cb9ec3b4a59f95c0e8f116f6d8dda343d7",
  "slice33-draft/C10-slice33c-sha256-attempt1.txt": "9c435ff542c1f4a5c3f2e673c9ecb2c3150b9e292aa81e8bcf7fbf257d7d250c",
  "slice32-draft/C10-slice32c-proof-attempt3.json": "b47707bad9ea6fe9c39da70513b8f4e5077346de13efa0a8eaa14ea54ad29c8a",
  "../integration/c10-s32-local/integration-c10-s32-proof-attempt1.json": "1164cd090889620596a4c1566d85803efbe76287e590f0dd89adb0c6784b9d86",
  "../integration/c10-s32-local/SHA256SUMS.txt": "f319be9882782a41319bd0c4e320e86cd77d3e89a431c6b4ec71777c33c5a516",
  "slice26-draft/C10-slice26a-empty-pairs.txt": "4952fddfb8813a241647a868f36d8eb6f33a33fafbbca227e8e7283e6aaf137b",
  "slice33-draft/C10-slice33-track-a-r1-disposition.md": "e1c89047660033de51061ec5098b657590e0b6527d7f4c8d0b5dbe31b8b89693",
  "slice33-draft/C10-slice33c-sha256.txt": "b8522618bc2a2ddb9337ced18a3b07711a0dbfe58f494eaa4a7eed069694f260",
  "slice33-draft/C10-slice33c-proof-run3.json": "77cf1f2b957be72afa7caeb17750009a1c784add79cb94c14078f31af3c50135",
  "slice33-draft/C10-slice33c-qa-r3.cjs": "fc3e99d31e621fe74231e30d73a2f19c2bce21ac176bfb1a2c7f469d390a0f0b",
};

// ---- §5.1 leaf contract (DOM order 0-16) ----
const LEAF_ORDER = ["site", "currency", "scope", "job_id", "session_id", "plan_version", "sku_id", "revision", "allocation_id", "allocation_start",
  "allocation_end", "reviewed_at", "talkbook_task_id", "talkbook_result_sha256", "talkbook_receipt_sha256", "recipient", "desk"];
const NUMS = ["plan_version", "revision"];
const TYPES = LEAF_ORDER.map(k => NUMS.includes(k) ? "number" : "string");
const EMPTY = ["job_id", "session_id", "sku_id", "allocation_id", "allocation_start", "allocation_end", "reviewed_at", "talkbook_task_id",
  "talkbook_result_sha256", "talkbook_receipt_sha256", "recipient"];
const EXAMPLE_EXPECTED = Object.fromEntries(LEAF_ORDER.map(k => [k, EMPTY.includes(k) ? "" :
  ({site: "PH", currency: "PHP", scope: "synthetic_offline", plan_version: 1, revision: 1, desk: "stage_control"})[k]]));
const IDENTIFY = ["job_id", "session_id", "sku_id", "allocation_id", "recipient"];
const SEGMENTS = ["pain", "selling", "demo", "trust", "offer", "objections", "close"];
const COD_KEYS = ["payment", "refusal", "returns", "specification", "shipping"];
const S_A_PENDING = ["upstream_assortment_pending", ...COD_KEYS.map(k => "cod_" + k), ...SEGMENTS.map(s => "copy_" + s), "fixture_offer_price"];
const RECEIPT_KEYS = ["site", "task_id", "job_id", "tool_id", "upstream", "state", "input_sha256", "result_sha256", "report_sha256", "execution_authorized"];
const UPSTREAM_KEYS = ["talkbook", "plan", "plan_intake"];
const PLACEHOLDERS = ["SAVE task_id", "INTAKE task_id", "PH_TALK task_id", "PH_TALK result_sha256", "PH_TALK receipt_sha256"];
// r3 H-5: HTTP download filenames follow server.py LOCAL_FILES (:169-174) and preflight r2 P5; on-disk task file stays cn-plan.json (N4c tamper).
const FILES = {json: {mime: "application/json; charset=utf-8", name: "result.json"}, report: {mime: "text/plain; charset=utf-8", name: "report.md"},
  receipt: {mime: "application/json; charset=utf-8", name: "run-receipt.json"}};
// r3 H-3: profile ownership uses plan.registry.qaPrefix (qa-isolation.cjs), never a hard-coded "dt-qa-".
const qaProfileOk = (name, qaPrefix, runId, outside) => typeof name === "string" && typeof qaPrefix === "string" && qaPrefix.length > 0 &&
  name.startsWith(qaPrefix) && name.includes("c10s33i-" + runId) && outside === true;
// r3 H-4: effective background = first non-transparent backgroundColor among html, body, .panel (app.css paints html :82 and .panel :215, body has none).
const TRANSPARENT = c => !c || c === "transparent" || /^rgba\([^)]*,\s*0\)$/.test(c.replace(/\s+/g, " ").trim());
const effectiveBg = samples => { const hit = (samples || []).find(s => !TRANSPARENT(s.bg)); return hit ? hit.bg : null; };
const themeSwitchOk = t => !!(t && t.light && t.dark && t.light.visible === 17 && t.dark.visible === 17 && t.light.effectiveBg && t.dark.effectiveBg &&
  t.light.effectiveBg !== t.dark.effectiveBg && t.light.color && t.dark.color && t.light.color !== t.dark.color);
const M = {
  keys: "菲律宾场控话本接件字段不符。缺失内容需显式填写 null。", tuple: "仅菲律宾场控离线校对接件，须使用 PHP 合成资料。",
  ver: "货盘版本无效。", rev: "SKU 修订无效。", tid: "话本任务标识无效。",
  iso: "本机证据时点 需要包含时区的 ISO 8601 时间。", noTz: "本机证据时点 需要显式时区。", tz8: "需要明确的本站 +08:00 时间。",
  hash: "指定话本的结果或回执 SHA-256 不符。", sessVer: "话本场次或货盘版本与收件请求不符。", author: "场控测试收件人须与话本作者区分。",
  current: "场控需匹配当前同场货盘及其已留档收件。", skuRev: "话本与货盘 SKU、修订不匹配。", alloc: "话本、货盘和收件排品时段不匹配。",
  window: "校对时点须在货盘已准备且该排品未开始的范围内。", evidence: "本机工作回执无法核验。", dup: "同一提交标识已用于另一份资料，请重新发起。",
  site: "该工具暂未接入所选站点。", mediaCount: "当前工具只接收结构化输入。", media: "请重新选择本机素材。",
};
const ID_MSG = k => k + "标识无效。";
const NONEXISTENT_TID = "0".repeat(32);

const sha = b => createHash("sha256").update(b).digest("hex");
const fileSha = f => sha(fs.readFileSync(f));
const readJson = f => JSON.parse(fs.readFileSync(f, "utf8"));
function canon(v) { if (Array.isArray(v)) return v.map(canon); if (v && typeof v === "object") return Object.fromEntries(Object.keys(v).sort().map(k => [k, canon(v[k])])); return v; }
const deep = (a, b) => JSON.stringify(canon(a)) === JSON.stringify(canon(b));
const clone = v => JSON.parse(JSON.stringify(v));
const encodePy = v => JSON.stringify(canon(v), null, 2) + "\n"; // encode(): indent 2, sort_keys, trailing \n (ASCII input)

// ---- seed helpers ----
function placeholdersOf(v, out = new Set()) {
  if (typeof v === "string") { const m = v.match(/^<(.+)>$/); if (m) out.add(m[1]); }
  else if (Array.isArray(v)) v.forEach(x => placeholdersOf(x, out));
  else if (v && typeof v === "object") Object.values(v).forEach(x => placeholdersOf(x, out));
  return out;
}
function resolve(v, map) {
  if (typeof v === "string") { const m = v.match(/^<(.+)>$/); if (!m) return v; if (!(m[1] in map) || map[m[1]] == null) throw new Error("unresolved seed placeholder " + v); return map[m[1]]; }
  if (Array.isArray(v)) return v.map(x => resolve(x, map));
  if (v && typeof v === "object") return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, resolve(x, map)]));
  return v;
}
function loadSeeds() {
  const raw = fs.readFileSync(SEEDS_FILE);
  const got = sha(raw);
  if (got !== SEEDS_SHA) throw new Error("seeds SHA-256 mismatch: " + got);
  return {seeds: JSON.parse(raw.toString("utf8")), sha: got};
}

// ---- N3 / N4 matrices (built from a resolved S-b step-4 base; counts derived from group arrays, never hard-coded) ----
function buildN3(base, example) {
  const mut = p => ({...clone(base), ...p});
  const without = k => { const c = clone(base); delete c[k]; return c; };
  const groups = {
    shape: [["N3_extra_key", {...clone(base), qa_extra_key: "x"}, M.keys], ["N3_missing_key_desk", without("desk"), M.keys]],
    tuple: [["N3_currency_USD", mut({currency: "USD"}), M.tuple], ["N3_scope_changed", mut({scope: "authorized_local_review"}), M.tuple], ["N3_desk_changed", mut({desk: "host_desk"}), M.tuple]],
    identify: IDENTIFY.map(k => ["N3_" + k + "_bad_id", mut({[k]: "bad id"}), ID_MSG(k)]),
    numbers: [["0", 0], ["1000001", 1000001], ["1.5", 1.5], ["cleared", null]].flatMap(([n, v]) =>
      [["N3_plan_version_" + n, mut({plan_version: v}), M.ver], ["N3_revision_" + n, mut({revision: v}), M.rev]]),
    talkbookId: [["N3_talkbook_task_id_upper", mut({talkbook_task_id: "A".repeat(32)}), M.tid], ["N3_talkbook_task_id_31", mut({talkbook_task_id: "a".repeat(31)}), M.tid]],
    reviewedAt: [["N3_reviewed_at_empty", mut({reviewed_at: ""}), M.iso], ["N3_reviewed_at_not_a_date", mut({reviewed_at: "not-a-date"}), M.iso],
      ["N3_reviewed_at_41_chars", mut({reviewed_at: "2026-12-20T09:50:00." + "0".repeat(15) + "+08:00"}), M.iso],
      ["N3_reviewed_at_no_offset", mut({reviewed_at: "2026-12-20T09:50:00"}), M.noTz], ["N3_reviewed_at_+07", mut({reviewed_at: "2026-12-20T09:50:00+07:00"}), M.tz8]],
    unedited: [["N3_unedited_example", clone(example), ID_MSG("job_id")]],
  };
  const bad = Object.values(groups).flat().map(([key, input, msg]) => ({key, input, http: 400, code: "invalid_role_packet", msg}));
  const boundary = [["plan_version", 1], ["plan_version", 1000000], ["revision", 1], ["revision", 1000000]].map(([k, v]) =>
    ({key: "N3_boundary_" + k + "_" + v + "_accepted", input: mut({[k]: v, talkbook_task_id: NONEXISTENT_TID}), http: 409, code: "bulletin_source_unavailable", msg: null}));
  const cases = [...bad, ...boundary];
  const groupSizes = Object.fromEntries([...Object.entries(groups).map(([k, v]) => [k, v.length]), ["boundary", boundary.length]]);
  const expected = Object.values(groupSizes).reduce((a, b) => a + b, 0);
  return {cases, groupSizes, expected};
}
function buildN4(base, sAaveId) {
  const mut = p => ({...clone(base), ...p});
  const a = [{key: "N4a_missing_talkbook", input: mut({talkbook_task_id: NONEXISTENT_TID}), http: 409, code: "bulletin_source_unavailable", msg: null},
    {key: "N4a_wrong_tool_save_task", input: mut({talkbook_task_id: sAaveId}), http: 409, code: "bulletin_source_unavailable", msg: null}];
  const b = [
    ["N4b_wrong_result_sha", {talkbook_result_sha256: "f".repeat(64)}, M.hash],
    ["N4b_session_s33a", {session_id: "sess-s33a"}, M.sessVer], ["N4b_plan_version_2", {plan_version: 2}, M.sessVer],
    ["N4b_author_clash_host_b1", {recipient: "host-b1"}, M.author], ["N4b_author_clash_host_b5", {recipient: "host-b5"}, M.author],
    ["N4b_reviewed_before_intake", {reviewed_at: "2026-12-20T09:20:00+08:00"}, M.current],
    ["N4b_sku_zz", {sku_id: "sku-zz"}, M.skuRev], ["N4b_revision_2", {revision: 2}, M.skuRev],
    ["N4b_alloc_b2_with_b1_times", {allocation_id: "alloc-b2"}, M.alloc], ["N4b_alloc_end_altered", {allocation_end: "2026-12-20T10:59:00+08:00"}, M.alloc],
    ["N4b_reviewed_at_alloc_start", {reviewed_at: "2026-12-20T10:00:00+08:00"}, M.window],
  ].map(([key, p, msg]) => ({key, input: mut(p), http: 400, code: "invalid_role_packet", msg}));
  const staged = ["N4d_duplicate_changed_recipient", "N4e_replay_identical", "N4c_tamper_last"];
  return {a, b, staged, expected: a.length + b.length + staged.length};
}

// ---------------------------------------------------------------- --dry ----
function dry() {
  const r = {mode: "dry", launched: {server: false, checkout: false, browser: false, git: false}, checks: [], failures: []};
  const ck = (name, ok, detail) => { r.checks.push({name, ok: !!ok, ...(detail === undefined ? {} : {detail})}); if (!ok) r.failures.push(name); console.log((ok ? "ok   " : "FAIL ") + name); };
  ck("constants: QA_SHA/PARENT 40-hex, distinct; TOOL/SITE", /^[0-9a-f]{40}$/.test(QA_SHA) && /^[0-9a-f]{40}$/.test(PARENT) && QA_SHA !== PARENT &&
    QA_SHA === "9fefa56ac939ee8179b09c4373cfe67928a45557" && PARENT === "c705789529f6fddc1fc3e92ed76b6ecbb86f9872" && SOURCE_SHA === "32b7eb621ce628c214b4c74e2f412aa846c07711" && TOOL === "ph-live-stage-talkbook-intake" && SITE === "PH");
  const pins = Object.fromEntries(Object.entries(PINNED).map(([n, want]) => { const f = path.resolve(C10, n); return [n, {want, got: fs.existsSync(f) ? fileSha(f) : null}]; }));
  ck("pinned inputs (" + Object.keys(pins).length + ") re-hash unchanged", Object.values(pins).every(v => v.want === v.got), Object.fromEntries(Object.entries(pins).filter(([, v]) => v.want !== v.got)));
  let seeds = null;
  try { const s = loadSeeds(); seeds = s.seeds; ck("seeds r2 load + SHA-256 " + s.sha.toUpperCase(), s.sha === SEEDS_SHA); } catch (e) { ck("seeds r2 load + SHA-256", false, e.message); }
  ck("leaf list 17 = 15 text + 2 number, 11 empty, 0 media", LEAF_ORDER.length === 17 && new Set(LEAF_ORDER).size === 17 && TYPES.filter(t => t === "string").length === 15 &&
    TYPES.filter(t => t === "number").length === 2 && deep(NUMS, ["plan_version", "revision"]) && EMPTY.length === 11 && EMPTY.every(k => LEAF_ORDER.includes(k) && !NUMS.includes(k)) &&
    deep(Object.keys(EXAMPLE_EXPECTED), LEAF_ORDER) && Object.values(EXAMPLE_EXPECTED).filter(v => v === "").length === 11);
  ck("receipt keys exactly 10 (unique)", RECEIPT_KEYS.length === 10 && new Set(RECEIPT_KEYS).size === 10);
  ck("S-a pending set exactly 14", S_A_PENDING.length === 14 && new Set(S_A_PENDING).size === 14);
  if (seeds) {
    const chainsOk = ["S-a", "S-b"].every(c => ["save", "intake", "talk", "int"].every(k => seeds[c]?.[k] && typeof seeds[c][k] === "object"));
    ck("seeds: S-a and S-b each carry save/intake/talk/int", chainsOk);
    for (const c of ["S-a", "S-b"]) {
      const int = seeds[c].int;
      ck(c + " step-4 keys == §5.1 DOM order, types (2 integers)", deep(Object.keys(int), LEAF_ORDER) && NUMS.every(k => Number.isInteger(int[k])) &&
        LEAF_ORDER.filter(k => !NUMS.includes(k)).every(k => typeof int[k] === "string"));
      const ph = [...placeholdersOf(seeds[c])];
      ck(c + " placeholders all resolvable from 202 replies", ph.every(p => PLACEHOLDERS.includes(p)), ph);
      const scripts = seeds[c].talk.scripts || [];
      ck(c + " talk scripts: SEGMENTS exact (" + SEGMENTS.join(",") + "), 5 cod keys", scripts.length > 0 && scripts.every(s =>
        deep(Object.keys(s.segment_seconds), SEGMENTS) && deep(Object.keys(s.copy), SEGMENTS) && deep(Object.keys(s.cod).sort(), [...COD_KEYS].sort())));
    }
    const prods = seeds["S-b"].save.products || [];
    ck("S-b SAVE: sku-b1..b5, 22 flat facts keys each", prods.length === 5 && prods.every((p, i) => p.sku_id === "sku-b" + (i + 1) && p.facts && Object.keys(p.facts).length === 22 &&
      Object.values(p.facts).every(v => v === null || typeof v !== "object" || ["stock", "warehouse", "cod"].some(k => p.facts[k] === v))), prods.map(p => p.facts && Object.keys(p.facts).length));
    ck("S-b talk owners host-b1..b5 (author-clash targets present)", deep(seeds["S-b"].talk.scripts.map(s => s.owner), ["host-b1", "host-b2", "host-b3", "host-b4", "host-b5"]));
    const fake = {"SAVE task_id": "a".repeat(32), "INTAKE task_id": "b".repeat(32), "PH_TALK task_id": "c".repeat(32), "PH_TALK result_sha256": "d".repeat(64), "PH_TALK receipt_sha256": "e".repeat(64)};
    const baseB = {...resolve(seeds["S-b"].int, fake), job_id: "qa-neg-33c"};
    const n3 = buildN3(baseB, EXAMPLE_EXPECTED);
    const n3Keys = n3.cases.map(x => x.key);
    r.n3 = {count: n3.cases.length, groupSizes: n3.groupSizes, bad400: n3.cases.filter(x => x.http === 400).length, boundary409: n3.cases.filter(x => x.http === 409).length};
    ck("N3 matrix length == sum of group sizes (" + n3.expected + "), unique keys, every case differs from base", n3.cases.length === n3.expected && new Set(n3Keys).size === n3Keys.length &&
      n3.cases.every(x => !deep(x.input, baseB)) && n3.cases.every(x => x.http === 409 || typeof x.msg === "string"), r.n3);
    const n4 = buildN4(baseB, "a".repeat(32));
    r.n4 = {count: n4.expected, a: n4.a.length, b: n4.b.length, staged: n4.staged};
    ck("N4 case count == a + b + staged (" + n4.expected + "); (b) includes host-b1 AND host-b5; tamper staged last", n4.expected === n4.a.length + n4.b.length + n4.staged.length &&
      ["host-b1", "host-b5"].every(h => n4.b.some(x => x.input.recipient === h)) && n4.staged[n4.staged.length - 1] === "N4c_tamper_last" && n4.b.every(x => !deep(x.input, baseB)), r.n4);
  }
  { const [p1, p2] = PARKED;
    const fx = ["refs/heads/main " + "1".repeat(40), "refs/heads/parked-a " + p1, "refs/heads/parked-b " + p2, "HEAD " + p1, "HEAD " + p2, "refs/remotes/origin/x " + "2".repeat(40)].join("\n");
    const got = parkedRefsOf(fx);
    ck("r2 H-1 fixture with HEAD <sha> worktree lines -> exactly 2 parked refs (refs/ only)", got.length === 2 && got.every(l => l.startsWith("refs/")), got);
    const real = parkedRefsOf(fs.readFileSync(REFS_BEFORE, "utf8"));
    ck("r2 H-1 real C10-slice33c-refs-before.txt -> exactly 2 parked refs (refs/ only)", real.length === 2 && real.every(l => l.startsWith("refs/")), real);
    const abort = ["browserClosed", "server_stopped", "qaPortClosed", "zeroOutboundAttempts", "profile_removed", "taskStoreRemoved", "guardRemoved"].map(() => teardownVerdict(null, false, true));
    ck("r2 H-2 pre-gate abort: 7 uncreated resources (null + confirmed absent) -> not-created", abort.every(g => g === "not-created"), abort);
    ck("r2 H-2 created resource: true -> true; null -> fail; false -> fail", teardownVerdict(true, true, false) === "true" && teardownVerdict(null, true, true) === "fail" && teardownVerdict(false, true, false) === "fail");
    ck("r2 H-2 uncreated but absence unconfirmed (null, absent false) -> fail; uncreated false -> fail", teardownVerdict(null, false, false) === "fail" && teardownVerdict(false, false, true) === "fail"); }
  { const pre = "bava-tokenplan-new-test-design-qa-", id = "8d92d42db5";
    ck("r3 H-3 run-2 real name passes with registry qaPrefix; dt-qa- / foreign runId / inside launcherRoot / empty prefix fail",
      qaProfileOk(pre + "c10s33i-" + id + "-CB6BWn", pre, id, true) && !qaProfileOk("dt-qa-c10s33i-" + id, pre, id, true) &&
      !qaProfileOk(pre + "c10s33i-0000000000-x", pre, id, true) && !qaProfileOk(pre + "c10s33i-" + id, pre, id, false) && !qaProfileOk(pre + "c10s33i-" + id, "", id, true));
    ck("r3 H-3 no hard-coded dt-qa- left in the H1 profile check", !/startsWith\("dt-qa-"\)/.test(fs.readFileSync(__filename, "utf8")));
    const L = {samples: [{sel: "html", bg: "rgb(245, 246, 248)"}, {sel: "body", bg: "rgba(0, 0, 0, 0)"}, {sel: ".panel", bg: "rgb(255, 255, 255)"}], color: "rgb(20, 20, 20)", visible: 17};
    const Dk = {samples: [{sel: "html", bg: "rgb(16, 18, 22)"}, {sel: "body", bg: "rgba(0, 0, 0, 0)"}, {sel: ".panel", bg: "rgb(28, 30, 36)"}], color: "rgb(235, 235, 235)", visible: 17};
    const T = (l, d) => ({light: {...l, effectiveBg: effectiveBg(l.samples)}, dark: {...d, effectiveBg: effectiveBg(d.samples)}});
    ck("r3 H-4 effectiveBg skips transparent body (rgba 0 alpha / transparent / null) -> html colour", effectiveBg(L.samples) === "rgb(245, 246, 248)" &&
      effectiveBg([{bg: "transparent"}, {bg: null}, {bg: "rgba(0,0,0,0)"}, {bg: "rgb(1, 2, 3)"}]) === "rgb(1, 2, 3)" && effectiveBg([{bg: "rgba(0, 0, 0, 0)"}]) === null);
    ck("r3 H-4 themeSwitchOk: pass only when effective bg AND text colour switch with 17/17 visible",
      themeSwitchOk(T(L, Dk)) && !themeSwitchOk(T(L, {...Dk, color: L.color})) && !themeSwitchOk(T(L, {...Dk, samples: L.samples})) &&
      !themeSwitchOk(T(L, {...Dk, visible: 16})) && !themeSwitchOk(T({...L, samples: [{bg: "rgba(0, 0, 0, 0)"}]}, {...Dk, samples: [{bg: "transparent"}]})));
    ck("r3 H-5 FILES download names == result.json / report.md / run-receipt.json (MIME unchanged); on-disk N4c target stays cn-plan.json",
      FILES.json.name === "result.json" && FILES.report.name === "report.md" && FILES.receipt.name === "run-receipt.json" &&
      FILES.json.mime === "application/json; charset=utf-8" && FILES.report.mime === "text/plain; charset=utf-8" && FILES.receipt.mime === "application/json; charset=utf-8" &&
      /path\.join\(dir, "cn-plan\.json"\)/.test(fs.readFileSync(__filename, "utf8"))); }
  r.verdict = r.failures.length === 0 ? "DRY PASS" : "DRY FAIL";
  console.log(JSON.stringify({verdict: r.verdict, checks: r.checks.length, failed: r.failures, n3: r.n3, n4: r.n4, launched: r.launched}));
  process.exit(r.failures.length ? 1 : 0);
}

// ---------------------------------------------------------------- run ----
async function run() {
  const {execFileSync} = require("node:child_process");
  const net = require("node:net");
  const os = require("node:os");
  const runId = randomUUID().replace(/-/g, "").slice(0, 10);
  const checkout = path.join(OUT, "checkout-s33i-" + runId);
  const PROOF_FILE = path.join(OUT, "integration-c10-s33-proof-attempt" + RUN + ".json");
  const LOG_FILE = path.join(OUT, "integration-c10-s33-qa-attempt" + RUN + ".log");
  const pause = ms => new Promise(r => setTimeout(r, ms));
  const git = (args, cwd = ROOT) => execFileSync(GIT, ["-c", "core.longpaths=true", ...args], {cwd, encoding: "utf8", stdio: ["ignore", "pipe", "pipe"], timeout: 120000, maxBuffer: 64 << 20});
  const logLines = [];
  const log = s => { const l = new Date().toISOString() + " " + s; logLines.push(l); console.log(l); };
  const proof = {slice: "C-10 Slice 33 INTEGRATED isolated runtime QA (ph-live-stage-talkbook-intake, PH) on 9fefa56", harness: path.basename(__filename), run: RUN, attempt: RUN, runId, QA_SHA, PARENT, SOURCE_SHA, integrationRef: TARGET_REF, sourceRef: SOURCE_REF, ruling: RULING, checkout,
    startedUTC: new Date().toISOString(), checks: [], failures: [], stages: [], requests: {node: [], browser: 0},
    offOrigin: {browserBlocked: [], count: 0, to8788: 0}, ui: {}, runs: {}, seeds: {}, negative: {}, teardown: {},
    tally: "Accepted source tally (Slice 33 Track A R1 closed): 71 / 165 / 64. Formally accepted integrated coverage stays 70 covered / 165 under Ryan's ruling (Keep \u586b\u5165\u793a\u4f8b for empty examples) / 65 remaining until separate Track A integration Round 1 of 9fefa56 closes; projected integrated tally on 9fefa56: 71 / 165 / 64."};
  const check = (name, ok, detail) => { proof.checks.push({name, ok: !!ok, ...(detail === undefined ? {} : {detail})}); if (!ok) { proof.failures.push(name); log("FAIL " + name); } else log("ok   " + name); return !!ok; };
  const stage = s => { proof.stages.push(s); proof.operation = s; log("stage " + s); };
  const leaves = (v, p = [], out = []) => { if (v && typeof v === "object") { for (const k of Object.keys(v)) leaves(v[k], [...p, k], out); } else out.push(p); return out; };
  const example = (tool, site) => tool.input_examples?.[site] ?? tool.input_example;
  const isRootEmpty = v => Boolean(v) && typeof v === "object" && !Array.isArray(v) && Object.keys(v).length === 0;
  const ps = cmd => execFileSync("powershell.exe", ["-NoProfile", "-Command", cmd], {encoding: "utf8", timeout: 20000}).trim();
  const listener8788 = () => { const t = ps("$r=Get-NetTCPConnection -State Listen -LocalPort 8788 -ErrorAction " + (TARGET_DIR ? "SilentlyContinue" : "Stop") + "; @($r | Sort-Object LocalAddress,OwningProcess | ForEach-Object { $p=Get-Process -Id $_.OwningProcess -ErrorAction Stop; [pscustomobject]@{address=$_.LocalAddress;port=$_.LocalPort;pid=$_.OwningProcess;process=$p.ProcessName;startUTC=$p.StartTime.ToUniversalTime().ToString('o')} }) | ConvertTo-Json -Compress"); return TARGET_DIR && !t ? [] : [].concat(JSON.parse(t)); };
  const connectionsOf = pid => { const t = ps("@(Get-NetTCPConnection -OwningProcess " + Number(pid) + " -ErrorAction SilentlyContinue | ForEach-Object { [pscustomobject]@{local=$_.LocalAddress;lport=$_.LocalPort;remote=$_.RemoteAddress;rport=$_.RemotePort;state=[string]$_.State} }) | ConvertTo-Json -Compress"); return t ? [].concat(JSON.parse(t)) : []; };
  const pidAlive = pid => { try { execFileSync("powershell.exe", ["-NoProfile", "-Command", "Get-Process -Id " + Number(pid) + " -ErrorAction Stop | Out-Null"], {stdio: "ignore", timeout: 20000}); return true; } catch { return false; } };
  const OWN_OUTPUT = /33c-(qa-run\d+\.log|proof-run\d+\.json|receipt-run\d+\.md|sha256-run\d+\.txt)$/i;
  function sealedFiles() {
    const found = {};
    const w = (dir, depth) => { for (const e of fs.readdirSync(dir, {withFileTypes: true})) { const full = path.join(dir, e.name);
      if (e.isDirectory()) { if (depth < 4 && !/^checkout-/.test(e.name) && e.name !== "node_modules") w(full, depth + 1); }
      else if (!OWN_OUTPUT.test(e.name) && !CONCURRENT.test(path.relative(C10, full).replace(/\\/g, "/"))) found[path.relative(C10, full).replace(/\\/g, "/")] = fileSha(full); } };
    w(C10, 0); return found;
  }
  const refOf = (refs, name) => (refs.split(/\r?\n/).find(l => l.startsWith(name + " ")) || "").split(" ")[1] || null;
  const parkedRefs = parkedRefsOf; // r2 H-1
  const snapshot = () => ({
    refs: git(["for-each-ref", "--format=%(refname) %(objectname)"]),
    worktrees: git(["worktree", "list", "--porcelain"]),
    mainCheckoutHead: git(["rev-parse", "HEAD"]).trim(),
    mainStatus: git(["status", "--porcelain=v1"]).split(/\r?\n/).filter(l => l && !l.includes("build/c10/slice33-draft/") && !l.includes("build/integration/c10-s33-local/") && !CONCURRENT.test(l.replace(/^.. "?/, "").replace(/^work\/ws-2026-12-02\/ws1-frontend-visual-ux\/build\/c10\//, ""))).join("\n"),
    roleFieldsHead: git(["rev-parse", "HEAD"], INT_WT).trim(), // integration worktree (key name kept for strict-list parity)
    roleFieldsStatus: git(["status", "--porcelain"], INT_WT),
    roleFieldsWorktreeEntry: git(["worktree", "list", "--porcelain"]).split(/\r?\n\r?\n/).find(b => /ws1-integration-c10-remaining\r?\n/.test(b + "\n")) || null,
    sourceWorktreeHead: git(["rev-parse", "HEAD"], ROLE_WT).trim(), // source worktree (observed only; not in strict list)
    seals: sealedFiles(),
    listener8788: listener8788(),
  });
  let origin;
  async function request(route, packet) {
    const url = new URL(route, origin);
    if (url.origin !== origin.origin || url.hostname !== "127.0.0.1" || url.port === String(RESERVED_LIVE_PORT)) throw new Error("origin confinement violated: " + url.href);
    const opts = {redirect: "error", signal: AbortSignal.timeout(15000)};
    if (packet) Object.assign(opts, {method: "POST", headers: {"Content-Type": "application/json", "X-DT-Local": "1"}, body: JSON.stringify(packet)});
    const res = await fetch(url, opts);
    const bytes = Buffer.from(await res.arrayBuffer());
    proof.requests.node.push({method: opts.method || "GET", path: url.pathname, status: res.status});
    return {status: res.status, bytes, headers: Object.fromEntries(res.headers)};
  }
  const parse = b => { try { return JSON.parse(b); } catch { return null; } };
  const portClosed = port => new Promise(resolve => { const s = net.connect({host: "127.0.0.1", port}); s.setTimeout(2000);
    s.once("connect", () => { s.destroy(); resolve(false); }); s.once("timeout", () => { s.destroy(); resolve(false); }); s.once("error", e => resolve(e.code === "ECONNREFUSED")); });
  const errCode = reply => reply && (typeof reply.error === "string" ? reply.error : reply.error?.code ?? reply.code ?? null);
  const errText = reply => JSON.stringify(reply ?? null);
  const setOf = text => JSON.parse("[" + text.match(/const roleFieldTools = new Set\(\[(.*?)\]\);/s)[1] + "]");
  const listTasks = async () => JSON.parse((await request("/api/tasks")).bytes).tasks;
  const taskCount = async () => (await listTasks()).length;
  const walkCount = dir => { let n = 0; if (!fs.existsSync(dir)) return 0; for (const e of fs.readdirSync(dir, {withFileTypes: true})) n += e.isDirectory() ? 1 + walkCount(path.join(dir, e.name)) : 1; return n; };
  const findDir = (root, name, depth = 0) => { if (!fs.existsSync(root) || depth > 5) return null;
    for (const e of fs.readdirSync(root, {withFileTypes: true})) { if (!e.isDirectory()) continue; const full = path.join(root, e.name); if (e.name === name) return full; const r = findDir(full, name, depth + 1); if (r) return r; }
    return null; };
  async function waitTask(id) { let t = null;
    for (let i = 0; i < 80; i++) { const b = parse((await request("/api/tasks/" + encodeURIComponent(id))).bytes); t = b?.task ?? b; if (["ready", "failed", "blocked", "interrupted"].includes(t?.status)) break; await pause(300); }
    return t; }
  async function downloads(id, names) {
    const out = {};
    for (const [kind, want] of Object.entries(FILES)) {
      const r = await request("/api/tasks/" + id + "/files/" + kind);
      const disp = r.headers["content-disposition"] || null;
      out[kind] = {http: r.status, mime: r.headers["content-type"], disposition: disp, sha: sha(r.bytes), bytes: r.bytes,
        ok: r.status === 200 && r.headers["content-type"] === want.mime && (!names || (disp || "").includes(want.name))};
    }
    return out;
  }
  const slim = d => d && Object.fromEntries(Object.entries(d).map(([k, v]) => [k, {http: v.http, mime: v.mime, disposition: v.disposition, sha: v.sha, ok: v.ok}]));
  const pinOf = (id, d) => d && {task_id: id, result_sha256: d.json.sha, receipt_sha256: d.receipt.sha};
  // Result-shape tolerance (assumption, recorded in proof): row-level fields may sit at the top level or in the selected row.
  const field = (res, k) => { if (!res || typeof res !== "object") return undefined; if (k in res) return res[k];
    const q = [res]; while (q.length) { const v = q.shift(); if (v && typeof v === "object") { if (!Array.isArray(v) && k in v) return v[k]; q.push(...Object.values(v)); } } return undefined; };
  const codes = xs => Array.isArray(xs) ? xs.map(x => typeof x === "string" ? x : x?.code ?? x?.reason ?? JSON.stringify(x)).sort() : xs;
  const codEntries = x => x == null ? [] : Array.isArray(x) ? x : Object.values(x);
  const stageNames = x => x == null ? x : Array.isArray(x) ? x.map(s => typeof s === "string" ? s : s?.stage ?? s?.segment ?? s?.id) : Object.keys(x);

  let isolation, plan, profile, server, browser, checkoutRegistered = false, audit, guardDir, resolved, qaPid, tasksDir;
  const oldEnv = Object.fromEntries(["PYTHONPATH", "PYTHONNOUSERSITE", "PYTHONDONTWRITEBYTECODE", "DT_REPLAY_AUDIT", "DT_POSTER_PYTHON"].map(k => [k, process.env[k]]));
  try {
    stage("pre-gate");
    if (fs.existsSync(PROOF_FILE) || fs.existsSync(LOG_FILE)) throw new Error("run " + RUN + " artifacts already exist; refusing to overwrite");
    proof.pinnedInputs = Object.fromEntries(Object.entries(PINNED).map(([n, want]) => { const f = path.resolve(C10, n); return [n, {want, got: fs.existsSync(f) ? fileSha(f) : null}]; }));
    for (const [n, v] of Object.entries(proof.pinnedInputs)) check("pinned input " + n, v.want === v.got, v);
    const {seeds, sha: seedSha} = loadSeeds();
    proof.seedsFile = {file: path.basename(SEEDS_FILE), sha256: seedSha};
    check("H5 seeds = C10-slice33c-seeds-r2.json, SHA-256 F00A2764...19B7", seedSha === SEEDS_SHA);
    if (TARGET_DIR) for (const [n, want] of Object.entries(SIBLINGS)) { const src = path.join(LANE_S33, n), dst = path.join(OUT, n);
      const srcOk = check("[target] sealed lane sibling " + n + " SHA-256 == " + want.slice(0, 8).toUpperCase(), fs.existsSync(src) && fileSha(src) === want, {src});
      if (srcOk && !fs.existsSync(dst)) fs.copyFileSync(src, dst, fs.constants.COPYFILE_EXCL);
      check("[target] sibling copy " + n + " SHA-256 == sealed before use", fs.existsSync(dst) && fileSha(dst) === want, {dst}); }
    const baseline = fs.readFileSync(REFS_BEFORE, "utf8");
    proof.refsBaseline = {head: (baseline.match(/^HEAD ([0-9a-f]{40})/m) || [])[1] || null, main: refOf(baseline, "refs/heads/main"), target: refOf(baseline, TARGET_REF),
      integration: refOf(baseline, INTEGRATION_REF), parked: parkedRefs(baseline)};
    check("H4 refs-before baseline: target (integration ref) == QA_SHA 9fefa56, source ref 32b7eb62", proof.refsBaseline.target === QA_SHA && (proof.refsBaseline.integration || "").startsWith(INTEGRATION_PREFIX), proof.refsBaseline);

    stage("S1 scope proof");
    const parents = git(["rev-list", "--parents", "-n", "1", QA_SHA]).trim().split(/\s+/);
    const numstat = git(["diff", "--numstat", PARENT, QA_SHA]).trim();
    const u0 = git(["diff", "-U0", PARENT, QA_SHA]).split(/\r?\n/);
    const minus = u0.filter(l => l.startsWith("-") && !l.startsWith("---")), plus = u0.filter(l => l.startsWith("+") && !l.startsWith("+++"));
    const before = setOf(git(["show", PARENT + ":" + APP])), after = setOf(git(["show", QA_SHA + ":" + APP]));
    const added = after.filter(x => !before.includes(x)), removed = before.filter(x => !after.includes(x));
    proof.s1 = {parents, numstat, minus, plus, sizeBefore: before.length, sizeAfter: after.length, added, removed, appendedLast: after[after.length - 1] === TOOL, orderPreserved: deep(after.slice(0, before.length), before)};
    check("H4 QA_SHA sole parent c705789", parents.length === 2 && parents[0] === QA_SHA && parents[1] === PARENT, parents);
    check("S1 diff: web/app.js only, 1 insertion / 1 deletion", numstat === "1\t1\t" + APP && minus.length === 1 && plus.length === 1, numstat);
    check("S1 ID-only append: roleFieldTools 42 -> 43, added [" + TOOL + "] last, removed [], order preserved", before.length === 42 && after.length === 43 && deep(added, [TOOL]) && removed.length === 0 &&
      proof.s1.appendedLast && proof.s1.orderPreserved && plus[0].slice(1).replace(/,\s*"ph-live-stage-talkbook-intake"/, "") === minus[0].slice(1), {added, removed});

    stage("pre-state snapshot");
    proof.before = snapshot();
    check(TARGET_DIR ? "H4 [target] --target-sha is a commit object; integration worktree HEAD observed only (before == after, strict)" : "H4 integration worktree HEAD == 9fefa56 (before)",
      TARGET_DIR ? git(["cat-file", "-t", TARGET_SHA]).trim() === "commit" : proof.before.roleFieldsHead === QA_SHA);
    check("H4 integration worktree porcelain 0 lines (before)", proof.before.roleFieldsStatus.trim() === "");
    { const bm = refOf(proof.before.refs, "refs/heads/main"), bt = refOf(proof.before.refs, TARGET_REF), bi = refOf(proof.before.refs, INTEGRATION_REF), bp = parkedRefs(proof.before.refs);
      check("H4 main == refs-before baseline", bm !== null && bm === proof.refsBaseline.main, {expected: proof.refsBaseline.main, actual: bm});
      check("H4 target == QA_SHA == refs-before baseline", bt === QA_SHA && bt === proof.refsBaseline.target, {expected: QA_SHA, actual: bt});
      check("H4 source ref feat/ws1-c10-role-fields == refs-before baseline", bi !== null && bi === proof.refsBaseline.integration, {expected: proof.refsBaseline.integration, actual: bi});
      check("H4 parked (2 refs/) == refs-before baseline", bp.length === PARKED.length && deep(bp, proof.refsBaseline.parked), {expected: proof.refsBaseline.parked, actual: bp}); }
    proof.parkedBefore = parkedRefs(proof.before.refs);
    const l = proof.before.listener8788;
    if (TARGET_DIR) proof.liveGuard = {before: {listener8788: l, pid15944Alive: pidAlive(LIVE_PID)}};
    check(TARGET_DIR ? "H2 [target] :8788 listener + PID 15944 state recorded (before, observe-only)" : "H2 :8788 LISTEN 127.0.0.1 PID 15944 (before, socket table only)",
      TARGET_DIR ? true : l.length >= 1 && l.every(x => x.pid === LIVE_PID && x.address === "127.0.0.1"), TARGET_DIR ? proof.liveGuard.before : l);
    check("no checkout-33c before run", !fs.readdirSync(OUT).some(n => /^checkout-s33i-/.test(n)));
    if (proof.failures.length) throw new Error("pre-gate failed: " + proof.failures.join("; "));

    stage("H1 disposable detached checkout");
    resolved = TARGET_DIR || path.resolve(checkout);
    // Role 1 P2 (PR #79): validate the extraction location before hashing it; a failed location or digest aborts here,
    // before qa-isolation.cjs is required, before any profile or server; teardown never re-reads a rejected location.
    const gateAbort = why => { proof.target.rejected = why;
      proof.targetGate = {rejected: why, qaIsolationLoaded: Object.keys(require.cache).some(k => /qa-isolation\.cjs$/i.test(k)), isolation: !!isolation, profile: !!profile, server: !!server};
      return new Error("target " + why + " rejected: abort before qa-isolation, profile and server"); };
    if (TARGET_DIR) proof.target = {dir: TARGET_DIR, sha: TARGET_SHA, wantDigest: TARGET_DIGEST, locationOk: targetInPlaceOk(TARGET_DIR)};
    check(TARGET_DIR ? "target extraction dir exists outside repo, no .git" : "checkout parent == c10-s33-local",
      TARGET_DIR ? proof.target.locationOk : path.dirname(resolved) === OUT && !fs.existsSync(resolved));
    if (TARGET_DIR && !proof.target.locationOk) throw gateAbort("location");
    if (TARGET_DIR) proof.target.before = treeDigest(TARGET_DIR);
    if (!TARGET_DIR) { git(["worktree", "add", "--detach", resolved, QA_SHA]); checkoutRegistered = true;
    proof.checkoutHead = git(["rev-parse", "HEAD"], resolved).trim(); }
    check(TARGET_DIR ? "H1 target tree digest == --target-digest (before)" : "H1 checkout detached at exact QA_SHA",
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
    check("H1 every reserved port refused (incl. 8788) port_reserved", plan.registry.reservedPorts.includes(RESERVED_LIVE_PORT) && Object.values(proof.reservedPortRefusals).every(r => r.code === "port_reserved" && r.isolationRefused));
    const python = isolation.requireServerInputs();
    profile = isolation.createProfile(plan, "c10s33i-" + runId);
    proof.profile = {dir: profile.dir, name: profile.name, qaPrefix: plan.registry.qaPrefix, outsideLauncherRoot: !path.resolve(profile.dir).toLowerCase().startsWith(path.resolve(plan.registry.launcherRoot).toLowerCase())};
    check("H1 fresh profile with registry qaPrefix (" + plan.registry.qaPrefix + "), run-owned name, outside launcherRoot", qaProfileOk(profile.name, plan.registry.qaPrefix, runId, proof.profile.outsideLauncherRoot), proof.profile);
    tasksDir = path.join(profile.dir, "tasks");
    proof.storeBefore = {exists: fs.existsSync(tasksDir), entries: walkCount(tasksDir)};
    check("H1 disposable task store empty before start", proof.storeBefore.entries === 0, proof.storeBefore);

    stage("H1 audit guard + server");
    guardDir = fs.mkdtempSync(path.join(os.tmpdir(), "c10s33i-guard-"));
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
    check("H1 free loopback port != 8788 and not reserved", origin.hostname === "127.0.0.1" && port !== RESERVED_LIVE_PORT && !plan.registry.reservedPorts.includes(port), origin.origin);
    const pi = server.child.spawnargs.indexOf("--project");
    proof.selfProject = pi >= 0 ? server.child.spawnargs[pi + 1] : null;
    check("server --project == disposable checkout at QA_SHA", proof.selfProject && path.resolve(proof.selfProject).toLowerCase() === resolved.toLowerCase(), proof.selfProject);
    check("H1 python outbound guard active in run-owned server", fs.readFileSync(audit, "utf8").trim().split(/\r?\n/)[0] === "active:" + qaPid);

    const session = JSON.parse((await request("/api/session")).bytes);
    check("session profile is the disposable QA profile", session.profile === profile.name);
    check("H1 isolated task store empty at start (0 tasks)", (await taskCount()) === 0);
    const catalog = Object.fromEntries(session.role_tools.map(t => [t.id, t]));
    const tool = catalog[TOOL];
    check("P1 tool registered PH-only, max_media_files 0, single input_example", tool && JSON.stringify(tool.sites) === '["PH"]' && tool.max_media_files === 0 && !tool.input_examples, tool && {sites: tool.sites, media: tool.max_media_files});
    const ex = example(tool, SITE);
    check("P1 example == §5.1 (17 leaves in DOM order, 15 string + 2 integer, 11 empty)", deep(Object.keys(ex), LEAF_ORDER) && deep(ex, EXAMPLE_EXPECTED) && NUMS.every(k => Number.isInteger(ex[k])), ex);
    check("seed tools registered on PH", [T_SAVE, T_INTAKE, T_TALK].every(t => (catalog[t]?.sites || Object.keys(catalog[t]?.input_examples || {})).includes(SITE)));

    stage("coverage");
    const roleFieldTools = setOf(fs.readFileSync(path.join(resolved, APP), "utf8"));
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
      toolAbsentFromList: !listedPairs.some(x => x.startsWith(TOOL + ":"))};
    check("runtime coverage 71 covered / 165 empty / 64 remaining (projection), tool gated, 43 opt-ins", cv.toolGated && cv.roleFieldTools === 43 && cv.coveredPairs === 71 && cv.rootEmptyPairs === 165 && cv.remainingPairs === 64, cv);
    check("R2 list sealed digest, 165 entries, matches catalog, tool absent, overlap []", cv.emptyListSha === PINNED["slice26-draft/C10-slice26a-empty-pairs.txt"] && listedPairs.length === 165 && cv.emptyListMatchesCatalog && cv.toolAbsentFromList && overlap.length === 0, cv);

    // ---- H5 seeds: steps 1-3 of each chain via same-origin POST /api/tasks/role ----
    stage("H5 seed chains");
    async function submitNode(packet) { const body = packet.request_id ? packet : {request_id: "qa33c-" + randomUUID(), ...packet}; const r = await request("/api/tasks/role", body); return {status: r.status, reply: parse(r.bytes), request_id: body.request_id}; }
    async function seedStep(chain, step, toolId, input) {
      const r = await submitNode({tool_id: toolId, site: SITE, input});
      const id = r.reply?.task?.id; const t = id ? await waitTask(id) : null; const d = id ? await downloads(id, null) : null; const result = d ? parse(d.json.bytes) : null;
      proof.seeds[chain + " " + step] = {tool: toolId, http: r.status, request_id: r.request_id, reply: r.reply, id, status: t?.status, state: result?.state, downloads: slim(d), inputSha: sha(JSON.stringify(input))};
      return {id, http: r.status, task: t, d, result};
    }
    async function seedChain(name) {
      const S = seeds[name], map = {}, o = {};
      o.save = await seedStep(name, "1 SAVE", T_SAVE, resolve(S.save, map)); map["SAVE task_id"] = o.save.id;
      o.intake = await seedStep(name, "2 INTAKE", T_INTAKE, resolve(S.intake, map)); map["INTAKE task_id"] = o.intake.id;
      o.talk = await seedStep(name, "3 PH_TALK", T_TALK, resolve(S.talk, map));
      Object.assign(map, {"PH_TALK task_id": o.talk.id, "PH_TALK result_sha256": o.talk.d?.json.sha, "PH_TALK receipt_sha256": o.talk.d?.receipt.sha});
      o.int = resolve(S.int, map); o.map = map; return o;
    }
    const okDl = s => s.d && Object.values(s.d).every(x => x.ok);
    const A = await seedChain("S-a");
    check("H5 S-a SAVE 202 -> ready, state PENDING, upstream {}", A.save.http === 202 && A.save.task?.status === "ready" && A.save.result?.state === "PENDING" && deep(A.save.result?.upstream, {}) && okDl(A.save), proof.seeds["S-a 1 SAVE"]);
    check("H5 S-a INTAKE 202 -> ready, state PENDING, received_for_rehearsal false", A.intake.http === 202 && A.intake.task?.status === "ready" && A.intake.result?.state === "PENDING" && A.intake.result?.received_for_rehearsal === false && okDl(A.intake), proof.seeds["S-a 2 INTAKE"]);
    check("H5 S-a PH_TALK 202 -> ready, state PENDING_EVIDENCE", A.talk.http === 202 && A.talk.task?.status === "ready" && A.talk.result?.state === "PENDING_EVIDENCE" && okDl(A.talk), proof.seeds["S-a 3 PH_TALK"]);
    const B = await seedChain("S-b");
    check("H5 S-b SAVE 202 -> ready, state READY_OFFLINE", B.save.http === 202 && B.save.task?.status === "ready" && B.save.result?.state === "READY_OFFLINE" && okDl(B.save), proof.seeds["S-b 1 SAVE"]);
    check("H5 S-b INTAKE 202 -> ready, READY_OFFLINE, received_for_rehearsal true", B.intake.http === 202 && B.intake.task?.status === "ready" && B.intake.result?.state === "READY_OFFLINE" && B.intake.result?.received_for_rehearsal === true && okDl(B.intake), proof.seeds["S-b 2 INTAKE"]);
    check("H5 S-b PH_TALK 202 -> ready, PENDING_EVIDENCE, draft_stage READY_FOR_LOCAL_REVIEW", B.talk.http === 202 && B.talk.task?.status === "ready" && B.talk.result?.state === "PENDING_EVIDENCE" && field(B.talk.result, "draft_stage") === "READY_FOR_LOCAL_REVIEW" && okDl(B.talk), proof.seeds["S-b 3 PH_TALK"]);
    const draftA = A.int, draftB = B.int;
    proof.seeds.resolvedStep4 = {"S-a": draftA, "S-b": draftB};

    stage("browser");
    const {chromium} = require(path.join(NODE_MODULES, "playwright"));
    browser = await chromium.launch({executablePath: CHROME, headless: true, chromiumSandbox: true,
      args: ["--disable-background-networking", "--disable-sync", "--no-first-run", "--disable-component-update", "--disable-domain-reliability"]});
    const ctx = await browser.newContext({serviceWorkers: "block", viewport: {width: 1320, height: 900}});
    const submissions = [];
    await ctx.route("**/*", async route => {
      const req = route.request(); const url = new URL(req.url());
      proof.requests.browser++;
      if (url.origin !== origin.origin) { proof.offOrigin.count++; proof.offOrigin.browserBlocked.push(url.href); if (url.port === String(RESERVED_LIVE_PORT)) proof.offOrigin.to8788++; return route.abort(); }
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
    const uiState = () => page.evaluate(() => { const box = document.getElementById("role-fields"); const controls = box ? [...box.querySelectorAll("[data-role-path]")] : []; const mf = document.getElementById("role-media-field"); const eb = document.getElementById("role-example");
      return {detailsOpen: document.getElementById("role-raw-json")?.open, fields: controls.length, unlabeled: controls.filter(x => !x.labels?.length).length,
        paths: controls.map(x => JSON.parse(x.dataset.rolePath)), types: controls.map(x => x.dataset.roleType ?? null), labels: controls.map(x => x.labels?.[0]?.textContent.trim() ?? null), values: controls.map(x => x.value),
        ids: controls.map(x => x.id), text: controls.filter(x => x.tagName === "INPUT" && x.type === "text").length, number: controls.filter(x => x.tagName === "INPUT" && x.type === "number").length,
        numberPaths: controls.filter(x => x.tagName === "INPUT" && x.type === "number").map(x => JSON.parse(x.dataset.rolePath).join(".")), numberSteps: controls.filter(x => x.type === "number").map(x => x.getAttribute("step")),
        select: box ? box.querySelectorAll("select").length : 0, textarea: box ? box.querySelectorAll("textarea").length : 0, visible: controls.filter(x => x.offsetParent).length,
        labelFor: box ? box.querySelectorAll("label[for]").length : 0, labelForUnresolved: box ? [...box.querySelectorAll("label[for]")].filter(x => !document.getElementById(x.htmlFor)).length : 0,
        mediaHidden: mf ? (mf.hidden || !mf.offsetParent) : true, exampleVisible: Boolean(eb?.offsetParent), exampleText: eb?.textContent.trim() ?? null}; });
    const focusId = () => page.evaluate(() => { const a = document.activeElement; if (!a || a === document.body) return "body";
      if (a.dataset?.rolePath) return JSON.parse(a.dataset.rolePath).join("."); if (a.tagName === "SUMMARY") return "summary"; return a.id ? "#" + a.id : a.tagName.toLowerCase(); });
    const errorVisible = msg => page.evaluate(m => [...document.querySelectorAll("body *")].some(e => e.offsetParent !== null && e.childElementCount === 0 && (e.textContent || "").includes(m)), msg);
    async function post(trigger) {
      const before = submissions.length;
      const responseP = page.waitForResponse(r => new URL(r.url()).pathname === "/api/tasks/role" && r.request().method() === "POST", {timeout: 20000});
      responseP.catch(() => {});
      if (trigger) await trigger(); else await page.locator("#role-submit").click({timeout: 8000});
      const response = await responseP; let reply = null; try { reply = await response.json(); } catch {}
      await idle();
      return {status: response.status(), reply, wire: submissions.slice(before)};
    }
    const freshForm = async () => { await gotoTool(SITE, TOOL); await setRaw(JSON.stringify(ex)); await setDetails(false); await page.waitForTimeout(150); };
    const fillFields = async obj => { for (const [k, v] of Object.entries(obj)) await fld(k).fill(v === null ? "" : String(v)); await page.waitForTimeout(150); };
    const valuesOf = obj => LEAF_ORDER.map(k => String(obj[k]));

    // ---- P1 ----
    stage("P1");
    await showRoleView(); await pick("CN"); const cnOpts = await toolOptions(); await pick("PH"); const phOpts = await toolOptions();
    proof.ui.availability = {onCN: cnOpts.includes(TOOL), onPH: phOpts.includes(TOOL)};
    check("P1 PH-only availability: selectable on PH, absent on CN", !proof.ui.availability.onCN && proof.ui.availability.onPH, proof.ui.availability);
    await freshForm();
    { const ui = proof.ui.P1 = await uiState();
      check("P1 17 controls = 15 input[type=text] + 2 input[type=number] (plan_version, revision; step=any; value 1), 0 select, 0 textarea, 11 empty", ui.fields === 17 && ui.text === 15 && ui.number === 2 && ui.select === 0 && ui.textarea === 0 &&
        deep(ui.numberPaths, NUMS) && ui.numberSteps.every(s => s === "any") && ui.values[5] === "1" && ui.values[7] === "1" && ui.values.filter(v => v === "").length === 11, ui);
      check("P1 every label[for] resolves, label text == key, DOM order == §5.1, ids role-field-0..16, data-role-type string x15 / number x2", ui.unlabeled === 0 && ui.labelFor === 17 && ui.labelForUnresolved === 0 &&
        deep(ui.labels, LEAF_ORDER) && deep(ui.paths.map(p => p.join(".")), LEAF_ORDER) && deep(ui.types, TYPES) && deep(ui.ids, LEAF_ORDER.map((_, i) => "role-field-" + i)), ui);
      check("P1 media UI hidden (0 media), #role-raw-json collapsed, example button visible", ui.mediaHidden === true && ui.detailsOpen === false && ui.exampleVisible, {mediaHidden: ui.mediaHidden, detailsOpen: ui.detailsOpen, exampleVisible: ui.exampleVisible}); }

    // ---- P2 + 33b §6 item 5 ----
    stage("P2");
    { await freshForm(); await ctl(0).focus(); const seq = [await focusId()];
      for (let i = 1; i < 17; i++) { await page.keyboard.press("Tab"); seq.push(await focusId()); }
      await page.keyboard.press("Tab"); const afterLast = await focusId();
      await page.keyboard.press("Tab"); const afterSummary = await focusId();
      const K = proof.ui.P2 = {seq, afterLast, afterSummary};
      check("P2 Tab walks role-field-0..16 in §5.1 order -> #role-raw-json summary -> #role-submit", deep(seq, LEAF_ORDER) && afterLast === "summary" && afterSummary === "#role-submit", K);
      const num = fld("revision"); await num.focus(); await page.keyboard.press("Control+A"); await page.keyboard.type("7"); await page.waitForTimeout(150);
      K.numberKeyboard = {value: await num.inputValue(), raw: (await rawJson())?.revision};
      check("P2 number input editable via keyboard; raw JSON stays integer (7)", K.numberKeyboard.value === "7" && K.numberKeyboard.raw === 7, K.numberKeyboard);
      const msg = ID_MSG("job_id");
      await freshForm(); const t0 = await taskCount();
      const enter = await post(async () => { await fld("job_id").focus(); await page.keyboard.press("Enter"); }); const enterVis = await errorVisible(msg);
      await freshForm();
      const enterNum = await post(async () => { await fld("plan_version").focus(); await page.keyboard.press("Enter"); }); const enterNumVis = await errorVisible(msg);
      await freshForm();
      const space = await post(async () => { await page.locator("#role-submit").focus(); await page.keyboard.press("Space"); }); const spaceVis = await errorVisible(msg);
      const sum = (r, vis) => ({http: r.status, posts: r.wire.length, code: errCode(r.reply), visibleError: vis});
      K.enter = sum(enter, enterVis); K.enterNum = sum(enterNum, enterNumVis); K.space = sum(space, spaceVis); K.tasksDelta = (await taskCount()) - t0;
      check("P2 Enter in text, Enter in number, Space on submit each POST once; unedited example -> 400 invalid_role_packet job_id标识无效。 visible on page, 0 tasks",
        [enter, enterNum, space].every(r => r.wire.length === 1 && r.status === 400 && errCode(r.reply) === "invalid_role_packet" && errText(r.reply).includes(msg)) && enterVis && enterNumVis && spaceVis && K.tasksDelta === 0, K);
      K.theme = {};
      for (const scheme of ["light", "dark"]) { await page.emulateMedia({colorScheme: scheme}); await page.waitForTimeout(200);
        const raw = await page.evaluate(() => { const els = [["html", document.documentElement], ["body", document.body], [".panel", document.querySelector(".panel")]];
          return {samples: els.map(([sel, el]) => ({sel, bg: el ? getComputedStyle(el).backgroundColor : null})), color: getComputedStyle(document.body).color,
            visible: [...document.querySelectorAll("#role-fields [data-role-path]")].filter(x => x.offsetParent).length}; });
        K.theme[scheme] = {...raw, effectiveBg: effectiveBg(raw.samples)}; }
      check("P2 light/dark spot check: 17 controls visible in both, effective background (html/body/.panel) AND text colour switch", themeSwitchOk(K.theme), K.theme);
      await page.emulateMedia({colorScheme: null});
      await page.setViewportSize({width: 390, height: 844}); await page.waitForTimeout(250);
      K.narrow = await page.evaluate(() => ({visible: [...document.querySelectorAll("#role-fields [data-role-path]")].filter(x => x.offsetParent).length,
        scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth, submitVisible: Boolean(document.getElementById("role-submit")?.offsetParent)}));
      await page.setViewportSize({width: 1320, height: 900}); await page.waitForTimeout(150);
      check("P2 narrow window (390px): 17 controls + submit visible, no horizontal overflow", K.narrow.visible === 17 && K.narrow.submitVisible && K.narrow.scrollWidth <= K.narrow.innerWidth + 1, K.narrow); }

    // ---- P3 ----
    stage("P3");
    let taskA = null, taskB = null, dA = null, dB = null, resA = null, resB = null, wireA = {}, wireB = {};
    { await freshForm(); const D = proof.runs.P3 = {};
      D.exampleInsideRawDetails = await page.evaluate(() => { const b = document.getElementById("role-example"); return Boolean(b?.closest("#role-raw-json")) && b.hidden === false; });
      await fillFields(draftA);
      await setDetails(true); await page.waitForTimeout(100); D.clickableWhenOpen = await page.locator("#role-example").isVisible();
      D.beforeFill = await uiState();
      await page.locator("#role-example").click(); await page.waitForTimeout(150); const filled = await uiState(); D.filledRaw = await rawJson();
      await page.locator("#role-example").click(); await page.waitForTimeout(150); const undone = await uiState(); D.undoneRaw = await rawJson();
      check("P3 #role-example inside #role-raw-json, clickable once panel opened (opened BEFORE click)", D.exampleInsideRawDetails && D.clickableWhenOpen, {inside: D.exampleInsideRawDetails, clickable: D.clickableWhenOpen});
      check("P3 填入示例 sets all 17 values to example (label 撤回示例); 撤回示例 restores all 17 draft values (label 填入示例)",
        D.beforeFill.exampleText === "填入示例" && deep(filled.values, valuesOf(ex)) && deep(D.filledRaw, ex) && filled.exampleText === "撤回示例" &&
        deep(undone.values, valuesOf(draftA)) && deep(D.undoneRaw, draftA) && undone.exampleText === "填入示例", {filled: filled.values, undone: undone.values, labels: [D.beforeFill.exampleText, filled.exampleText, undone.exampleText]});
      await page.locator("#role-example").click(); await page.waitForTimeout(150); D.afterSecondFill = (await uiState()).exampleText;
      await fld("recipient").fill("desk-a"); await page.waitForTimeout(150); D.afterEdit = (await uiState()).exampleText;
      check("P3 editing a field resets 撤回示例 -> 填入示例", D.afterSecondFill === "撤回示例" && D.afterEdit === "填入示例", D);
      await fillFields(draftA); await setDetails(false);
      const other = (await toolOptions()).find(o => o && o !== TOOL);
      D.switchedTo = other; await pick(null, other); await page.waitForTimeout(200); await pick(null, TOOL); await ctl(0).waitFor({state: "visible", timeout: 10000}); await page.waitForTimeout(150);
      const back = await uiState(); D.rawAfterSwitch = await rawJson();
      check("P3 PH draft retained across tool switch-away/back (17 values + raw JSON)", other && deep(D.rawAfterSwitch, draftA) && deep(back.values, valuesOf(draftA)), {other, values: back.values});
      const raw = await rawJson();
      check("P3 raw JSON == S-a step 4; plan_version/revision JSON integers", deep(raw, draftA) && Number.isInteger(raw.plan_version) && Number.isInteger(raw.revision), raw);

      // ---- P4 S-a (controls) ----
      stage("P4 S-a step 4 via controls");
      const t0 = await taskCount(); const r = await post(); wireA = r.wire[0] || {};
      taskA = r.reply?.task?.id ? await waitTask(r.reply.task.id) : null;
      dA = taskA ? await downloads(taskA.id, true) : null; resA = dA ? parse(dA.json.bytes) : null;
      const R = proof.runs.P4a = {http: r.status, posts: r.wire.length, wire: wireA, id: taskA?.id, status: taskA?.status, result: resA, downloads: slim(dA), tasksDelta: (await taskCount()) - t0};
      check("P3 parity: controls -> raw -> POST wire input deep-equal; tool/site PH; ints on wire; no media", r.wire.length === 1 && deep(wireA.input, raw) && wireA.tool_id === TOOL && wireA.site === SITE &&
        Number.isInteger(wireA.input?.plan_version) && Number.isInteger(wireA.input?.revision) && (!wireA.media || wireA.media.length === 0), {input: wireA.input, media: wireA.media});
      const cods = codEntries(field(resA, "cod_objections"));
      check("P4 S-a -> 202 -> ready HOLD_FOR_EVIDENCE, stages_for_internal_review null, exact 14 pending, blocked [], 5 cod_objections PENDING/null, +1 task",
        r.status === 202 && taskA?.status === "ready" && resA?.state === "HOLD_FOR_EVIDENCE" && field(resA, "stages_for_internal_review") === null &&
        deep(codes(field(resA, "pending")), [...S_A_PENDING].sort()) && deep(field(resA, "blocked"), []) && cods.length === 5 &&
        cods.every(e => (e?.state ?? e?.status) === "PENDING" && (e?.value ?? null) === null) && R.tasksDelta === 1,
        {http: r.status, state: resA?.state, pending: codes(field(resA, "pending")), blocked: field(resA, "blocked"), cod: cods});
      check("P4 S-a chain: 3 upstream tasks ready with §6.3 states", [A.save, A.intake, A.talk].every(s => s.task?.status === "ready"));
      const dir = taskA && findDir(tasksDir, taskA.id); const ri = dir && path.join(dir, "role-input.json");
      R.roleInputOnDisk = ri && fs.existsSync(ri) ? readJson(ri) : null;
      check("P3 on-disk role-input.json (S-a) deep-equals wire input, ints preserved", R.roleInputOnDisk && deep(R.roleInputOnDisk, wireA.input) && Number.isInteger(R.roleInputOnDisk.plan_version) && Number.isInteger(R.roleInputOnDisk.revision), {dir});

      // ---- P4 S-b (controls) ----
      stage("P4 S-b step 4 via controls");
      await freshForm(); await fillFields(draftB);
      const t1 = await taskCount(); const rb = await post(); wireB = rb.wire[0] || {};
      taskB = rb.reply?.task?.id ? await waitTask(rb.reply.task.id) : null;
      dB = taskB ? await downloads(taskB.id, true) : null; resB = dB ? parse(dB.json.bytes) : null;
      const RB = proof.runs.P4b = {http: rb.status, wire: wireB, id: taskB?.id, status: taskB?.status, result: resB, downloads: slim(dB), tasksDelta: (await taskCount()) - t1};
      const codsB = codEntries(field(resB, "cod_objections"));
      check("P4 S-b -> 202 -> ready READY_FOR_INTERNAL_REVIEW, blocked [], pending [], 5 cod_objections SOURCED_FIXTURE, 7 stages pain..close, +1 task",
        rb.status === 202 && deep(wireB.input, draftB) && taskB?.status === "ready" && resB?.state === "READY_FOR_INTERNAL_REVIEW" && deep(field(resB, "blocked"), []) && deep(field(resB, "pending"), []) &&
        codsB.length === 5 && codsB.every(e => (e?.state ?? e?.status) === "SOURCED_FIXTURE") && deep(stageNames(field(resB, "stages_for_internal_review")), SEGMENTS) && RB.tasksDelta === 1,
        {http: rb.status, state: resB?.state, stages: stageNames(field(resB, "stages_for_internal_review")), cod: codsB});
      check("P4 S-b chain: 3 upstream tasks ready with §6.3 states", [B.save, B.intake, B.talk].every(s => s.task?.status === "ready"));
      const dirB = taskB && findDir(tasksDir, taskB.id); const riB = dirB && path.join(dirB, "role-input.json");
      RB.roleInputOnDisk = riB && fs.existsSync(riB) ? readJson(riB) : null;
      const ids = [A.save.id, A.intake.id, A.talk.id, taskA?.id, B.save.id, B.intake.id, B.talk.id, taskB?.id];
      check("P4 8 distinct task ids (4 S-a + 4 S-b)", ids.every(Boolean) && new Set(ids).size === 8, ids); }

    // ---- P5 (both chains) ----
    stage("P5");
    for (const [key, d, res, chain, wire, task] of [["S-a", dA, resA, A, wireA, taskA], ["S-b", dB, resB, B, wireB, taskB]]) {
      const rc = d ? parse(d.receipt.bytes) : null;
      const pins = {talkbook: pinOf(chain.talk.id, chain.talk.d), plan: pinOf(chain.save.id, chain.save.d), plan_intake: pinOf(chain.intake.id, chain.intake.d)};
      const dir = task && findDir(tasksDir, task.id); const ri = dir && path.join(dir, "role-input.json"); const onDisk = ri && fs.existsSync(ri) ? readJson(ri) : null;
      const P = proof.runs["P5_" + key] = {receipt: rc, receiptKeys: rc && Object.keys(rc).sort(), expectedPins: pins, inputSha: wire.input && sha(encodePy(wire.input))};
      check("P5 " + key + " result.json / report.md / run-receipt.json -> 200, exact MIME + filename", d && Object.values(d).every(x => x.ok), slim(d));
      check("P5 " + key + " receipt exactly 10 keys, execution_authorized false, identity/state match", rc && deep(P.receiptKeys, [...RECEIPT_KEYS].sort()) && rc.execution_authorized === false &&
        rc.tool_id === TOOL && rc.site === SITE && rc.task_id === task?.id && rc.job_id === wire.input?.job_id && rc.state === res?.state, P.receiptKeys);
      check("P5 " + key + " digest ties: result_sha256 = sha(json), report_sha256 = sha(report), input_sha256 = sha(encode(input)) = result.input_sha256",
        rc && rc.result_sha256 === d.json.sha && rc.report_sha256 === d.report.sha && rc.input_sha256 === P.inputSha && res?.input_sha256 === P.inputSha,
        {result: [rc?.result_sha256, d?.json.sha], report: [rc?.report_sha256, d?.report.sha], input: [rc?.input_sha256, P.inputSha]});
      check("P5 " + key + " receipt.upstream == result.upstream == {talkbook, plan, plan_intake} pins tied to upstream downloads",
        rc && deep(Object.keys(rc.upstream || {}).sort(), [...UPSTREAM_KEYS].sort()) && deep(rc.upstream, res?.upstream) && deep(rc.upstream, pins), {upstream: rc?.upstream, pins});
      check("P5 " + key + " talkbook pin == submitted talkbook_task_id / result / receipt hashes", wire.input && pins.talkbook.task_id === wire.input.talkbook_task_id &&
        pins.talkbook.result_sha256 === wire.input.talkbook_result_sha256 && pins.talkbook.receipt_sha256 === wire.input.talkbook_receipt_sha256);
      check("P5 " + key + " on-disk role-input.json parity (deep-equal wire, sha(encode) == input_sha256)", onDisk && deep(onDisk, wire.input) && sha(encodePy(onDisk)) === rc?.input_sha256, {dir});
    }

    // ---- N1 ----
    stage("N1");
    { await freshForm();
      for (const [k, bad] of [["malformed", '{"site":'], ["array", "[]"], ["null", "null"]]) {
        const s0 = submissions.length; const t0 = await taskCount();
        await setRaw(bad); await page.waitForTimeout(150);
        await page.evaluate(() => document.getElementById("role-form").requestSubmit()); await page.waitForTimeout(600);
        const s = await uiState(); const t1 = await taskCount();
        await setRaw(JSON.stringify(ex)); await page.waitForTimeout(150); const rec = await uiState();
        const r = proof.negative["N1_" + k] = {posts: submissions.length - s0, tasksDelta: t1 - t0, fields: s.fields, detailsOpen: s.detailsOpen, recoveredFields: rec.fields};
        check("N1 " + k + ": controls cleared, raw panel open, 0 POSTs, 0 tasks; raw JSON recovery restores 17 controls", r.posts === 0 && r.tasksDelta === 0 && r.fields === 0 && r.detailsOpen === true && r.recoveredFields === 17, r);
      }
      await setDetails(false); }

    // ---- N2 / N3 / N4 (node, origin-confined, request_id on every POST) ----
    async function neg(key, packet, wantHttp, wantCode, wantMsg) {
      stage(key);
      try {
        const t0 = await taskCount(); const r = await submitNode(packet); const t1 = await taskCount();
        const N = proof.negative[key] = {http: r.status, code: errCode(r.reply), reply: r.reply, tasksDelta: t1 - t0, input: packet.input};
        check(key + " -> " + wantHttp + " " + wantCode + (wantMsg ? " (" + wantMsg + ")" : "") + ", 0 tasks", N.http === wantHttp && N.code === wantCode && N.tasksDelta === 0 && (!wantMsg || errText(r.reply).includes(wantMsg)), {http: N.http, code: N.code, reply: N.reply, tasksDelta: N.tasksDelta});
      } catch (e) { check(key + " completed without exception", false, String(e.message).slice(0, 300)); }
    }
    const Pk = input => ({tool_id: TOOL, site: SITE, input});
    const base = {...clone(draftB), job_id: "qa-neg-33c"};
    await neg("N2_site_CN", {tool_id: TOOL, site: "CN", input: {...base, site: "CN"}}, 400, "wrong_tool_site", M.site);
    await neg("N2_site_US", {tool_id: TOOL, site: "US", input: {...base, site: "US"}}, 400, "wrong_tool_site", M.site);
    await neg("N2_media_obj", {...Pk(base), media: [{}]}, 400, "invalid_media_count", M.mediaCount);
    await neg("N2_media_str", {...Pk(base), media: "x"}, 400, "invalid_media", M.media);
    const n3 = buildN3(base, ex);
    proof.negative.N3_matrix = {count: n3.cases.length, expected: n3.expected, groupSizes: n3.groupSizes};
    check("N3 matrix self-check: length == sum of group sizes (" + n3.expected + ")", n3.cases.length === n3.expected, proof.negative.N3_matrix);
    for (const c of n3.cases) await neg(c.key, Pk(c.input), c.http, c.code, c.msg);
    const n4 = buildN4(base, B.save.id);
    proof.negative.N4_matrix = {expected: n4.expected, a: n4.a.length, b: n4.b.length, staged: n4.staged};
    for (const c of [...n4.a, ...n4.b]) await neg(c.key, Pk(c.input), c.http, c.code, c.msg);
    await neg("N4d_duplicate_changed_recipient", Pk({...clone(draftB), recipient: "desk-c"}), 409, "duplicate_conflict", M.dup);
    stage("N4e replay");
    { const t0 = await taskCount(); const r = await submitNode(clone(wireB)); const t1 = await taskCount();
      const N = proof.negative.N4e_replay_identical = {http: r.status, id: r.reply?.task?.id, wantId: taskB?.id, tasksDelta: t1 - t0};
      check("N4e byte-identical S-b step 4 -> 202, same task id, 0 new tasks", N.http === 202 && N.id && N.id === N.wantId && N.tasksDelta === 0, N); }

    // ---- R1: 70 prior accepted pairs vs sealed Slice 32c attempt-3 proof (S32 target from its P1) ----
    stage("R1");
    const p32 = readJson(P32), p32i = readJson(S32_INT_PROOF);
    const prior = covered.filter(p => p.id !== TOOL);
    const reg = proof.r1 = {pairs: prior.length, baseline: path.relative(C10, P32).replace(/\\/g, "/"), baselineSha: fileSha(P32),
      integrationProofSha: proof.pinnedInputs["../integration/c10-s32-local/integration-c10-s32-proof-attempt1.json"]?.got, manifestSha: proof.pinnedInputs["../integration/c10-s32-local/SHA256SUMS.txt"]?.got,
      mode: "render-only exact control counts/types (fields/text/number/select/textarea)", failed: [], results: {}};
    for (const p of prior) {
      const key = p.id + ":" + p.site; const exp = example(catalog[p.id], p.site);
      try {
        await showRoleView(); await pick(p.site, p.id); await ctl(0).waitFor({state: "visible", timeout: 10000}); await setRaw(JSON.stringify(exp)); await setDetails(false); await page.waitForTimeout(80); const ui = await uiState();
        const pick32 = j => key === S32_TARGET ? j.ui?.P1 : j.r1?.results?.[key]?.got;
        const b = pick32(p32), bi = pick32(p32i), f1b = F1B_IDS.has(p.id);
        const got = {fields: ui.fields, text: ui.text, number: ui.number, select: ui.select, textarea: ui.textarea};
        const bs = b && {fields: b.fields, text: b.text, number: b.number, select: b.select ?? 0, textarea: b.textarea ?? 0};
        const bsi = bi && {fields: bi.fields, text: bi.text, number: bi.number, select: bi.select ?? 0, textarea: bi.textarea ?? 0};
        const uiOk = ui.unlabeled === 0 && ui.labelForUnresolved === 0 && ui.fields === leaves(exp).length;
        reg.results[key] = {pass: Boolean(bsi) && deep(got, bsi) && (f1b || (Boolean(bs) && deep(got, bs))) && uiOk, got, baseline: f1b ? null : bs, intBaseline: bsi, pin: f1b ? "S32_INT only (F1b/S12 integrated 17-text-field baseline)" : "P32 + S32_INT", uiOk, s32Smoke: key === S32_TARGET};
      } catch (e) { reg.results[key] = {pass: false, error: String(e.message).slice(0, 200)}; }
      if (!reg.results[key].pass) reg.failed.push(key);
    }
    check("R1 70/70 prior accepted pairs (incl. S32 PH listing-draft smoke): exact control signatures == sealed c10-s32-local integrated proof 1164CD09...86 (all 70) AND sealed 32c proof B47707BA...8A (non-F1b/S12) [dual-pin]; integration proof 1164CD09...86 + manifest F319BE98...16 hash-verified",
      reg.pairs === 70 && reg.failed.length === 0 && reg.results[S32_TARGET]?.pass === true && reg.baselineSha === PINNED["slice32-draft/C10-slice32c-proof-attempt3.json"] &&
      reg.integrationProofSha === PINNED["../integration/c10-s32-local/integration-c10-s32-proof-attempt1.json"] && reg.manifestSha === PINNED["../integration/c10-s32-local/SHA256SUMS.txt"], {pairs: reg.pairs, failed: reg.failed.slice(0, 10)});

    check("R1 F1b/S12 ad-competitor-channel-intake CN+PH == integrated 17-text-field baseline (S32_INT pin)", ["CN", "PH"].every(s => { const r = reg.results["ad-competitor-channel-intake:" + s]; return r?.pass === true && r.intBaseline?.text === 17 && String(r.pin).startsWith("S32_INT only"); }), ["CN", "PH"].map(s => reg.results["ad-competitor-channel-intake:" + s]));
    // ---- R2: 165/165 ruling sweep ----
    stage("R2");
    const btn = () => page.evaluate(() => { const b = document.getElementById("role-example"); return {visible: Boolean(b.offsetParent), text: b.textContent.trim()}; });
    const er = proof.r2 = {ruling: RULING, source: path.relative(C10, EMPTY_LIST).replace(/\\/g, "/"), shaBefore: fileSha(EMPTY_LIST), total: listedPairs.length, passed: 0, failures: []};
    for (const pair of listedPairs) {
      try {
        await showRoleView(); const [tId, tSite] = pair.split(":"); await pick(tSite, tId);
        const sent = JSON.stringify({sweep_draft: "c10s33i", pair}); await setRaw(sent); await setDetails(true);
        const f0 = (await uiState()).fields; const b0 = await btn();
        await page.locator("#role-example").click(); const fill = await rawJson(); const b1 = await btn(); const f1 = (await uiState()).fields;
        await page.locator("#role-example").click(); const back = await rawText(); const b2 = await btn();
        const ok = f0 === 0 && f1 === 0 && b0.visible && b0.text === "填入示例" && deep(fill, {}) && b1.text === "撤回示例" && back === sent && b2.text === "填入示例";
        if (ok) er.passed++; else er.failures.push({pair, f0, f1, b0, fill, b1, back, b2});
      } catch (e) { er.failures.push({pair, error: String(e.message).slice(0, 200)}); }
    }
    er.shaAfter = fileSha(EMPTY_LIST);
    check("R2 165/165 填入示例 inserts {} -> 撤回示例 -> undo restores, 0 controls, list 4952FDDF...7B before/after", er.total === 165 && er.passed === 165 && er.shaBefore === PINNED["slice26-draft/C10-slice26a-empty-pairs.txt"] && er.shaAfter === er.shaBefore, {passed: er.passed, failures: er.failures.slice(0, 5)});

    // ---- N4(c) tamper LAST ----
    stage("N4c tamper (last)");
    { const dir = findDir(tasksDir, A.talk.id); const f = dir && path.join(dir, "cn-plan.json");
      const T = proof.negative.N4c_tamper_last = {file: f, exists: Boolean(f && fs.existsSync(f))};
      if (T.exists) {
        const orig = fs.readFileSync(f); T.shaBefore = sha(orig);
        try { const alt = Buffer.from(orig); alt[alt.length - 1] = alt[alt.length - 1] === 0x0a ? 0x20 : 0x0a; fs.writeFileSync(f, alt);
          const t0 = await taskCount(); const r = await submitNode(Pk({...clone(draftA), job_id: "s33a-int-tamper"})); const t1 = await taskCount();
          Object.assign(T, {http: r.status, code: errCode(r.reply), reply: r.reply, tasksDelta: t1 - t0});
        } finally { fs.writeFileSync(f, orig); T.shaRestored = fileSha(f); }
      }
      check("N4c 1-byte tamper of S-a PH_TALK cn-plan.json -> S-a step 4 new job_id -> 409 role_packet_evidence_mismatch (本机工作回执无法核验。), 0 tasks; byte restored",
        T.exists && T.http === 409 && T.code === "role_packet_evidence_mismatch" && errText(T.reply).includes(M.evidence) && T.tasksDelta === 0 && T.shaRestored === T.shaBefore,
        {http: T.http, code: T.code, tasksDelta: T.tasksDelta, restored: T.shaRestored === T.shaBefore}); }
    check("N4 executed case count == matrix expectation (" + n4.expected + ")", ["N4d_duplicate_changed_recipient", "N4e_replay_identical", "N4c_tamper_last"].every(k => proof.negative[k]) &&
      [...n4.a, ...n4.b].every(c => proof.negative[c.key]), proof.negative.N4_matrix);

    stage("task census");
    const finalTasks = (await listTasks()).map(t => t.id).sort();
    proof.taskCensus = {final: finalTasks, expected: [A.save.id, A.intake.id, A.talk.id, taskA?.id, B.save.id, B.intake.id, B.talk.id, taskB?.id].sort()};
    check("task census: exactly 8 tasks (4 S-a + 4 S-b), none from any negative", finalTasks.length === 8 && deep(finalTasks, proof.taskCensus.expected), proof.taskCensus);

    stage("H2 network");
    proof.serverConnections = connectionsOf(qaPid);
    const loop = a => a === "127.0.0.1" || a === "0.0.0.0" || a === "::" || a === "::1";
    check("H2 QA server PID: loopback only, 0 connections to :8788", proof.serverConnections.every(c => loop(c.local) && loop(c.remote) && c.rport !== RESERVED_LIVE_PORT && c.lport !== RESERVED_LIVE_PORT), proof.serverConnections);
    check("H2 0 off-origin and 0 :8788 browser requests; node requests origin-confined", proof.offOrigin.count === 0 && proof.offOrigin.to8788 === 0, proof.offOrigin);
    check("zero page errors", proof.pageErrors.length === 0, proof.pageErrors.slice(0, 5));
    proof.checkoutStatus = TARGET_DIR ? treeDigest(TARGET_DIR) : git(["status", "--porcelain=v1"], resolved).trim();
    check(TARGET_DIR ? "target extraction: zero modifications (tree digest == --target-digest)" : "disposable checkout: zero tracked modifications",
      TARGET_DIR ? proof.checkoutStatus.digest === TARGET_DIGEST : git(["status", "--porcelain=v1", "--untracked-files=no"], resolved).trim() === "", proof.checkoutStatus);
  } catch (e) {
    proof.exception = {operation: proof.operation, message: e.message, stack: String(e.stack || "").split("\n").slice(0, 4).join(" | "), stderr: e.stderr ? String(e.stderr).trim() : undefined};
    log("EXCEPTION " + e.message);
  } finally {
    stage("teardown");
    const cleanup = async (key, fn) => { try { proof.teardown[key] = await fn(); } catch (e) { proof.teardown[key] = false; (proof.teardownErrors ??= {})[key] = e.message; } };
    await cleanup("browserClosed", async () => { if (!browser) return null; await browser.close(); return true; });
    await cleanup("server_stopped", async () => { if (!server) return null; if (server.child.pid !== qaPid) throw new Error("PID ownership mismatch"); await isolation.stopServer(server); await pause(300); return !pidAlive(qaPid); });
    await cleanup("qaPortClosed", () => origin ? portClosed(Number(origin.port)) : null);
    await cleanup("zeroOutboundAttempts", () => { if (!audit || !fs.existsSync(audit)) return null;
      const lines = fs.readFileSync(audit, "utf8").trim().split(/\r?\n/); proof.pythonAudit = lines; return lines.length === 1 && lines[0] === "active:" + qaPid; });
    for (const [k, v] of Object.entries(oldEnv)) { if (v === undefined) delete process.env[k]; else process.env[k] = v; }
    await cleanup("profile_removed", () => { if (!profile) return null; if (!profile.name.includes("c10s33i-" + runId)) throw new Error("profile ownership mismatch");
      return isolation.removeProfile(profile) !== false && !fs.existsSync(profile.dir); });
    await cleanup("taskStoreRemoved", () => tasksDir ? !fs.existsSync(tasksDir) : null);
    await cleanup("guardRemoved", () => { if (!guardDir) return null; if (!path.basename(guardDir).startsWith("c10s33i-guard-")) throw new Error("guard ownership"); fs.rmSync(guardDir, {recursive: true}); return !fs.existsSync(guardDir); });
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
      git(["worktree", "remove", "--force", r]); git(["worktree", "prune"]);
      return !fs.existsSync(r);
    });
    await cleanup("zeroResidue", () => {
      const leftovers = {checkouts: fs.readdirSync(OUT).filter(n => /^checkout-s33i-/.test(n)), profile: profile ? fs.existsSync(profile.dir) : false, store: tasksDir ? fs.existsSync(tasksDir) : false,
        worktreeEntry: git(["worktree", "list", "--porcelain"]).includes("checkout-s33i-"), guard: guardDir ? fs.existsSync(guardDir) : false, qaPidAlive: qaPid ? pidAlive(qaPid) : false};
      proof.leftovers = leftovers;
      return leftovers.checkouts.length === 0 && !leftovers.profile && !leftovers.store && !leftovers.worktreeEntry && !leftovers.guard && !leftovers.qaPidAlive;
    });
    await cleanup("postStateTargetIdentical", () => {
      proof.after = snapshot();
      const keys = Object.keys(proof.before || {});
      proof.diffKeys = keys.filter(k => !deep(proof.before[k], proof.after[k]));
      const strict = ["roleFieldsHead", "roleFieldsStatus", "roleFieldsWorktreeEntry", "seals", "listener8788"];
      const refLines = s => new Set(s.split(/\r?\n/).filter(Boolean));
      const rb = refLines(proof.before.refs), ra = refLines(proof.after.refs);
      proof.refsChanged = {removed: [...rb].filter(x => !ra.has(x)), added: [...ra].filter(x => !rb.has(x))};
      proof.parkedAfter = parkedRefs(proof.after.refs);
      proof.unrelatedConcurrent = {diffKeys: proof.diffKeys.filter(k => !strict.includes(k)), refsChanged: proof.refsChanged,
        note: "Movement listed here is outside the target worktree/branch/main/integration/parked heads, observed read-only, attributed to concurrent unrelated work."};
      return keys.length > 0 && strict.every(k => !proof.diffKeys.includes(k)) && refOf(proof.after.refs, TARGET_REF) === QA_SHA && refOf(proof.after.refs, "refs/heads/main") === proof.refsBaseline?.main &&
        refOf(proof.after.refs, INTEGRATION_REF) === proof.refsBaseline?.integration && deep(proof.parkedBefore, proof.parkedAfter) &&
        (TARGET_DIR ? (proof.liveGuard ? (proof.liveGuard.after = {listener8788: proof.after.listener8788, pid15944Alive: pidAlive(LIVE_PID)}, deep(proof.liveGuard.after, proof.liveGuard.before)) : false)
          : proof.after.listener8788.every(x => x.pid === LIVE_PID));
    });
    proof.postStateFullyIdentical = Array.isArray(proof.diffKeys) && proof.diffKeys.length === 0;
    // r2 H-2: absence confirmed from proof.leftovers / live handles; created resources stay strictly === true.
    const lo = proof.leftovers || {};
    const auditFile = Boolean(audit && fs.existsSync(audit));
    const created = {browserClosed: !!browser, server_stopped: !!server, qaPortClosed: !!origin, zeroOutboundAttempts: !!server || auditFile, profile_removed: !!profile, taskStoreRemoved: !!tasksDir,
      guardRemoved: !!guardDir, checkoutRemoved: true, zeroResidue: true, postStateTargetIdentical: true};
    const absent = {browserClosed: !browser, server_stopped: !server && lo.qaPidAlive === false, qaPortClosed: !origin, zeroOutboundAttempts: !server && !auditFile, profile_removed: lo.profile === false,
      taskStoreRemoved: lo.store === false, guardRemoved: lo.guard === false, checkoutRemoved: false, zeroResidue: false, postStateTargetIdentical: false};
    proof.teardownGate = {};
    for (const k of ["browserClosed", "server_stopped", "qaPortClosed", "zeroOutboundAttempts", "profile_removed", "taskStoreRemoved", "guardRemoved", "checkoutRemoved", "zeroResidue", "postStateTargetIdentical"]) {
      const g = teardownVerdict(proof.teardown[k], created[k], absent[k]); proof.teardownGate[k] = g;
      check("H3/H4 teardown " + k + (g === "not-created" ? " (not-created)" : ""), g !== "fail", {value: proof.teardown[k], created: created[k], absent: absent[k], gate: g});
    }
    proof.finishedUTC = new Date().toISOString();
    proof.verdict = proof.failures.length === 0 && !proof.exception ? "PASS" : "FAIL";
    proof.summary = {checks: proof.checks.length, passed: proof.checks.filter(c => c.ok).length, failed: proof.failures.length, exception: Boolean(proof.exception)};
    log("verdict " + proof.verdict + " " + JSON.stringify(proof.summary));
    fs.writeFileSync(PROOF_FILE, JSON.stringify(proof, null, 2) + "\n", {flag: "wx"});
    fs.writeFileSync(LOG_FILE, logLines.join("\n") + "\n", {flag: "wx"});
  }
  return proof.verdict;
}

if (DRY) dry();
else if (RUN === null) { console.error("refusing: pass --dry for the static self-check, or --run=<N> for the runtime QA"); process.exit(3); }
else run().then(v => process.exit(v === "PASS" ? 0 : 1), e => { console.error(e); process.exit(2); });
