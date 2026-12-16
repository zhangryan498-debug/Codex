"use strict";

const {test} = require("node:test");
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const vm = require("node:vm");
const {setImmediate: flush} = require("node:timers/promises");
const source = readFileSync(join(__dirname, "../../tools/dt-client-poster-mvp/web/m3.js"), "utf8");

const scope = {case_id: "sample", line: "TK/PH", screening: "screen"};
const token = {screening: scope.screening, decision_id: "a".repeat(32),
  decision_revision: 1, loop_product_id: "product"};
const body = {
  ...scope, ...token, workspace_id: "workspace", preview_sha256: "c".repeat(64),
  scope: "synthetic_offline", simulated_only: true, execution_authorized: false,
  commercial_signoff: false, native_language_hs08_signoff: false, status: "READY",
  history: [{status: "CURRENT", decision: token}],
  listing: {seller_identity: {}, receipt_raw_sha256: "b".repeat(64),
    receipt: {outcome: "SIMULATED_DRY_RUN_ACCEPTED", envelope: {payload: {binding: token}}}},
};

// Run the actual directory and workspace mounts. Only the DOM and transport are stand-ins.
function mountBoth() {
  const ids = {};
  const reads = [];
  function node(tag, props = {}, ...children) {
    const element = {...props, dataset: {}, isConnected: true,
      append(...items) { children.push(...items); },
      replaceChildren(...items) { children = items; },
      contains(item) { return children.includes(item); },
      hasChildNodes() { return children.length > 0; },
      querySelector() { return null; },
      after() {},
    };
    if (props.id) ids[props.id] = element;
    return element;
  }
  const window = {};
  vm.runInNewContext(source, {
    window, context: {session: {profile: "test", m3_cases: [scope]}},
    document: {currentScript: {previousElementSibling: node("div")}},
    Option: class {}, m1cNode: node, sessionStorage: {length: 0, getItem: () => null},
    fetch: path => new Promise(resolve => reads.push({path, resolve})),
  });
  window.m3Workspace.sync(node("div"), token, () => true, {current_draft: true});
  const picker = ids["m3-case"];
  picker.value = scope.case_id;
  picker.onchange();
  const panels = [ids["m3-ph-entry"], ids["m3-ph-history"]];
  const states = () => panels.map(panel => panel.dataset.state);
  assert.deepEqual(states(), ["loading", "loading"]);
  assert.deepEqual(reads.map(r => r.path), Array(2).fill("/api/m3/case?case_id=sample"));
  return {states, async finish(index, revision) {
    reads[index].resolve({ok: true, json: async () => ({...body, revision})});
    await flush();
    assert.equal(reads.length, 2);
  }};
}

for (const first of [0, 1]) {
  const name = first ? "history first" : "entry first";
  test(name + " reaches READY without re-check", async () => {
    const {states, finish} = mountBoth();
    await finish(first, 5);
    assert.equal(states()[first], "READY");
    await finish(1 - first, 5);
    assert.deepEqual(states(), ["READY", "READY"]);
  });

  test(name + " discards older sibling response", async () => {
    const {states, finish} = mountBoth();
    await finish(first, 5);
    const before = states();
    assert.equal(before[first], "READY");
    await finish(1 - first, 4);
    assert.deepEqual(states(), before);
  });
}