"use strict";
// G6 surfacing: run the shipped showTokenPlan() from web/app.js with a blocked status per code and
// check each code renders its own string, not the generic blocked text.
// Run: node tests/workbench/verify-g6-code-surfacing.cjs  (from the repo root)
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const source = fs.readFileSync(path.join(__dirname, "..", "..", "tools", "dt-client-poster-mvp", "web", "app.js"), "utf8");
const start = source.indexOf("function showTokenPlan(task) {");
const end = source.indexOf("\nfunction canOpenModelForTask(", start);
assert.ok(start >= 0 && end > start, "showTokenPlan not found in app.js");

function render(reason) {
  const nodes = {};
  const el = (id) => (nodes[id] ??= { id, hidden: false, disabled: false, textContent: "" });
  const sandbox = {
    el, context: { session: {} }, window: {},
    customerModelWorkspace: () => false, v2ModelWorkspace: () => false,
    showTaskDetail: () => {}, canOpenModelForTask: () => false, modelAccessReason: () => "",
  };
  vm.createContext(sandbox);
  vm.runInContext(source.slice(start, end) + "\nthis.showTokenPlan = showTokenPlan;", sandbox);
  sandbox.showTokenPlan({ id: "t1", token_plan_acceptance: { state: "blocked", reason, flow: "new_poster", detail: {} } });
  return nodes["poster-token-plan-detail"].textContent;
}

const generic = render("not_a_known_code");
assert.equal(generic, "本次点验未完成，请查看当前任务状态。", "generic blocked text changed");
const expected = {
  role_source_unreadable: "本机岗位资料无法读取，文案未生成。请重新解压安装包后用原任务重试。",
  copy_executor_rejected: "文案回执未通过校验，未进入排版。可确认当前配置后用原任务重试。",
};
const seen = new Set();
for (const [code, text] of Object.entries(expected)) {
  const shown = render(code);
  assert.equal(shown, text, code + " rendered " + JSON.stringify(shown));
  assert.notEqual(shown, generic, code + " fell back to generic text");
  assert.ok(!seen.has(shown), code + " shares a string with another code");
  seen.add(shown);
  console.log("ok " + code + " -> " + shown);
}
assert.notEqual(render("local_tool_rejected"), generic, "existing local_tool_rejected copy regressed");
console.log("ok generic fallback -> " + generic);
