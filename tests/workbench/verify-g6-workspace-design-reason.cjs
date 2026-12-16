"use strict";
// G6 customer mode: drive the shipped showOrdinaryVisualChain() from web/workspace-design.js with the
// shared blocked-reason map from web/app.js, and check that
//   (a) every blocked status.reason renders the same copy showTokenPlan() renders,
//   (b) the note precedence documented in showOrdinaryVisualChain() holds,
//   (c) the reason strings live only once, in app.js.
// Run: node tests/workbench/verify-g6-workspace-design-reason.cjs  (from the repo root)
// DT_G6_WD_SOURCE / DT_G6_APP_SOURCE may point at another copy of either file (used to record the
// pre-fix failure against the 81b6fe77 workspace-design.js).
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const web = path.join(__dirname, "..", "..", "tools", "dt-client-poster-mvp", "web");
const appSource = fs.readFileSync(process.env.DT_G6_APP_SOURCE || path.join(web, "app.js"), "utf8");
const wdSource = fs.readFileSync(process.env.DT_G6_WD_SOURCE || path.join(web, "workspace-design.js"), "utf8");

function slice(source, startMarker, endMarker, label) {
  const start = source.indexOf(startMarker);
  const end = source.indexOf(endMarker, start);
  assert.ok(start >= 0 && end > start, label + " not found");
  return source.slice(start, end);
}

const shared = slice(appSource, "const BLOCKED_REASON_COPY", "\nfunction canOpenModelForTask(", "BLOCKED_REASON_COPY in app.js");
const tokenPlan = slice(appSource, "function showTokenPlan(task) {", "\nconst BLOCKED_REASON_COPY", "showTokenPlan in app.js");
const ordinary = slice(wdSource, "function showOrdinaryVisualChain(task) {", "\n  async function openOrdinaryVisualChain(", "showOrdinaryVisualChain in workspace-design.js");

const DRAFT = { id: "t1", site: "CN", status: "awaiting_selling_points", versions: [] };
const PICKED = { account_id: "a1", model_id: "m1", execution: "provider_ready" };

function makeContext() {
  const nodes = {};
  const sandbox = {
    el: (id) => (nodes[id] ??= { id, hidden: false, disabled: false, textContent: "" }),
    nodes,
  };
  vm.createContext(sandbox);
  vm.runInContext(shared + "\nthis.BLOCKED_REASON_COPY = BLOCKED_REASON_COPY;", sandbox);
  return sandbox;
}

// Customer mode: showOrdinaryVisualChain() with the guards set by the case.
function renderOrdinary({ state = "blocked", reason, ready = true, draft = true, picked = true } = {}) {
  const sandbox = makeContext();
  Object.assign(sandbox, {
    context: { session: { ordinary_visual_chain: true }, page: "poster" },
    v2Snapshot: { fixture: false },
    ordinaryChainStarting: false, taskOperationBusy: false,
    ordinaryChainEligible: () => true,
    ordinaryChainSelection: () => (picked ? PICKED : null),
  });
  vm.runInContext(ordinary + "\nthis.showOrdinaryVisualChain = showOrdinaryVisualChain;", sandbox);
  const task = {
    ...(draft ? DRAFT : { ...DRAFT, confirmed_copy: "已确认" }),
    token_plan_acceptance: { state, reason, flow: "new_poster", can_start: true, detail: { requested: true, ready } },
  };
  assert.equal(sandbox.showOrdinaryVisualChain(task), true, "showOrdinaryVisualChain did not handle customer mode");
  return sandbox.nodes["poster-token-plan-detail"].textContent;
}

// Non-customer path: the shipped showTokenPlan() reading the same map.
function renderTokenPlan(reason) {
  const sandbox = makeContext();
  Object.assign(sandbox, {
    context: { session: {} }, window: {},
    customerModelWorkspace: () => false, v2ModelWorkspace: () => false,
    showTaskDetail: () => {}, canOpenModelForTask: () => false, modelAccessReason: () => "",
  });
  vm.runInContext(tokenPlan + "\nthis.showTokenPlan = showTokenPlan;", sandbox);
  sandbox.showTokenPlan({ id: "t1", token_plan_acceptance: { state: "blocked", reason, flow: "new_poster", detail: {} } });
  return sandbox.nodes["poster-token-plan-detail"].textContent;
}

const map = makeContext().BLOCKED_REASON_COPY;
const codes = Object.keys(map);
let failures = 0;
function check(name, fn) {
  try { fn(); console.log("ok " + name); } catch (error) { failures += 1; console.log("FAIL " + name + ": " + error.message); }
}

// (a) Every code, with the two PR #82 codes named explicitly so a map edit cannot drop them.
for (const code of ["role_source_unreadable", "copy_executor_rejected"]) {
  check("PR #82 code present in shared map: " + code, () => assert.ok(Object.hasOwn(map, code)));
}
for (const code of codes) {
  check("customer mode renders shared copy for " + code, () => {
    const shown = renderOrdinary({ reason: code });
    assert.equal(shown, map[code], code + " rendered " + JSON.stringify(shown));
    assert.equal(shown, renderTokenPlan(code), code + " differs from showTokenPlan()");
  });
}

// (b) Precedence.
const GUARD = {
  notReady: "请先补齐商品详情页资料。",
  blockedNoDraft: "这次制作未完成。请保留此任务的回执，再用新草稿继续。",
  notPicked: "请先在模型连接选择已接通且支持工具调用的语言模型，再刷新任务执行记录。",
  blockedRetry: "上次制作未完成。请核对当前草稿和模型连接后重试。",
};
const known = "role_source_unreadable";
check("known reason beats !details?.ready", () => assert.equal(renderOrdinary({ reason: known, ready: false }), map[known]));
check("known reason beats blocked && !draft", () => assert.equal(renderOrdinary({ reason: known, draft: false }), map[known]));
check("known reason beats !picked", () => assert.equal(renderOrdinary({ reason: "copy_executor_rejected", picked: false }), map.copy_executor_rejected));
check("unknown reason keeps !details?.ready guard", () => assert.equal(renderOrdinary({ reason: "not_a_known_code", ready: false }), GUARD.notReady));
check("unknown reason keeps blocked && !draft guard", () => assert.equal(renderOrdinary({ reason: "not_a_known_code", draft: false }), GUARD.blockedNoDraft));
check("unknown reason keeps !picked guard", () => assert.equal(renderOrdinary({ reason: "not_a_known_code", picked: false }), GUARD.notPicked));
check("missing reason keeps generic blocked retry copy", () => assert.equal(renderOrdinary({}), GUARD.blockedRetry));
check("prototype key is not a reason", () => assert.equal(renderOrdinary({ reason: "constructor" }), GUARD.blockedRetry));
check("reason ignored when state is not blocked", () => {
  assert.equal(renderOrdinary({ state: "drafting", reason: known }), "所选语言模型正在处理卖点和排版。");
  assert.equal(renderOrdinary({ state: "ready_for_customer", reason: known, ready: false }), GUARD.notReady);
});

// (c) One map, no duplicated strings.
check("reason strings appear once in app.js and never in workspace-design.js", () => {
  for (const code of codes) {
    assert.equal(appSource.split(map[code]).length - 1, 1, code + " copy is not unique in app.js");
    assert.ok(!wdSource.includes(map[code]), code + " copy duplicated in workspace-design.js");
  }
});
check("workspace-design.js reads the shared helper", () => assert.match(ordinary, /blockedReasonCopy\(status\)/));

console.log(failures ? failures + " check(s) failed" : "all checks passed (" + codes.length + " codes)");
process.exit(failures ? 1 : 0);
