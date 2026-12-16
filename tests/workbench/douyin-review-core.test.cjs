"use strict";
// Unit/fixture layer for web/douyin-review.js core. Offline; no network, no CLI execution.
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const core = require(path.join(__dirname, "..", "..", "tools", "dt-client-poster-mvp", "web", "douyin-review.js"));

const binding = {profile: "fixture-douyin", opaque_account_ref: "acct_fx_1", task_id: "task-fx-1", revision: 3};
const session = (over = {}) => ({profile: "fixture-douyin", douyin_own_post_review: {eligible: true, mode: "fixture",
  opaque_account_ref: "acct_fx_1", task: {task_id: "task-fx-1", revision: 3}}, ...over});
async function readWith(name) {
  const t = core.fixtureTransport(); t.set(name);
  if (["auth_required", "qr_expired", "qr_ok"].includes(name)) t.state.authorized = true;
  return core.parseRead(await t.read(binding), binding);
}

test("profile gate: only eligible fixture/pilot profiles", () => {
  assert.equal(core.eligible(session()), true);
  assert.equal(core.eligible(session({profile: "default"})), false);
  assert.equal(core.eligible(session({profile: "customer"})), false);
  assert.equal(core.eligible({profile: "fixture-x"}), false);
  assert.equal(core.eligible(session({douyin_own_post_review: {eligible: false, mode: "fixture", opaque_account_ref: "a", task: {task_id: "t", revision: 1}}})), false);
  assert.equal(core.eligible(session({douyin_own_post_review: {eligible: true, mode: "live", opaque_account_ref: "a", task: {task_id: "t", revision: 1}}})), false);
  assert.equal(core.eligible(null), false);
});

test("unavailable, measured 0 and zero-denominator stay distinct", () => {
  const u = core.field(undefined, "douyin-open-cli");
  const z = core.field(0, "douyin-open-cli");
  const na = core.ratio(0, 0, "douyin-open-cli");
  assert.equal(u.status, "unavailable"); assert.match(core.fieldText(u), /不可用（来源 douyin-open-cli：/);
  assert.deepEqual([z.status, z.value], ["verified", 0]); assert.equal(core.fieldText(z), "实测 0");
  assert.equal(na.status, "na"); assert.equal(core.fieldText(na), "N/A（undefined，分母为 0）");
  assert.equal(core.ratio({status: "unavailable", reason: "r"}, 10, "s").status, "unavailable");
  assert.equal(core.ratio(1, 4, "s").value, 0.25);
});

test("ratio formatting: 0% and 100% render as percentages", () => {
  assert.equal(core.fieldText(core.ratio(0, 1000, "s")), "实测 0.0%");
  assert.equal(core.fieldText(core.ratio(1000, 1000, "s")), "实测 100.0%");
  assert.equal(core.fieldText(core.ratio(210, 1000, "s")), "实测 21.0%");
  assert.equal(core.ratio(0, 1000, "s").unit, "ratio");
  assert.equal(core.fieldText(core.field(1, "s")), "实测 1");
});

test("negative counts, ratios and manual values are unavailable (invalid)", () => {
  const neg = core.field(-3, "douyin-open-cli");
  assert.equal(neg.status, "unavailable"); assert.equal(neg.reason, "数值无效（负数）");
  assert.equal(core.ratio(-1, 10, "s").status, "unavailable");
  assert.equal(core.ratio(1, -10, "s").status, "unavailable");
  const row = core.manualRow("m-9", "-5", "-0.5");
  assert.equal(row.fields.play_count.status, "unavailable"); assert.equal(row.fields.like_count.reason, "数值无效（负数）");
  assert.equal(core.manualRow("m-9", "0", "x").fields.play_count.value, 0);
  assert.equal(core.manualRow("m-9", "0", "x").fields.like_count.reason, "手动值无法识别");
});

test("success parse, availability counts and partial fields", async () => {
  const ok = await readWith("success");
  assert.equal(ok.snapshot.posts.length, 2);
  const av = core.availability(ok.snapshot);
  assert.deepEqual(av.like_count, {verified: 2, zero: 2, unavailable: 0, na: 0});
  assert.deepEqual(av.completion_rate, {verified: 1, zero: 0, unavailable: 0, na: 1});
  const part = await readWith("partial");
  const f = part.snapshot.posts[0].fields;
  assert.equal(f.like_count.status, "unavailable"); assert.equal(f.like_count.reason, "版本默认权限未返回该字段");
  assert.equal(f.comment_count.status, "unavailable");
  assert.equal(f.share_count.reason, "数值无效（负数）");
  assert.equal(f.play_count.value, 0); assert.equal(f.completion_rate.status, "na");
});

test("empty account is a valid empty snapshot", async () => {
  assert.equal((await readWith("empty")).snapshot.posts.length, 0);
});

test("duplicate post IDs (3x) collapse and are reported once", async () => {
  const d = await readWith("duplicates");
  assert.deepEqual(d.snapshot.posts.map(p => p.post_id), ["fx-post-001", "fx-post-002"]);
  assert.deepEqual(d.snapshot.duplicate_post_ids, ["fx-post-001"]);
});

test("fail-closed codes: wrong account, malformed stdout, version drift", async () => {
  await assert.rejects(readWith("wrong_account"), e => e.code === "wrong_account" && e.seen === "acct_fx_other");
  await assert.rejects(readWith("malformed_output"), e => e.code === "malformed_output");
  await assert.rejects(readWith("version_drift"), e => e.code === "version_drift");
  assert.throws(() => core.parseRead({stdout: "{\"posts\":[]}", stderr: ""}, binding), e => e.code === "malformed_output");
});

test("stderr update notice is isolated from stdout parsing", async () => {
  const r = await readWith("update_notice");
  assert.equal(r.snapshot.posts.length, 2); assert.match(r.notice, /new version/);
});

test("seal/verify binds (profile, account, task, revision, digest)", async () => {
  const {snapshot} = await readWith("success");
  const rec = await core.seal(binding, snapshot);
  assert.match(rec.snapshot_sha256, /^[0-9a-f]{64}$/);
  assert.equal(await core.verify(binding, rec), true);
  assert.equal(await core.verify({...binding, revision: 4}, rec), false);
  assert.equal(await core.verify({...binding, profile: "fixture-other"}, rec), false);
  const tampered = JSON.parse(JSON.stringify(rec)); tampered.snapshot.posts[0].caption = "x";
  assert.equal(await core.verify(binding, tampered), false);
  const again = await core.seal(binding, JSON.parse(JSON.stringify(snapshot)));
  assert.equal(again.snapshot_sha256, rec.snapshot_sha256);
});

test("verifyTask: task-history reopen tuple + digest check fails closed", async () => {
  const {snapshot} = await readWith("success");
  const rec = await core.seal(binding, snapshot);
  const task = {id: "task-fx-1", kind: core.TASK_KIND, douyin_review: rec};
  assert.equal(await core.verifyTask(binding, task), true);
  assert.equal(await core.verifyTask(binding, {...task, kind: "role_tool"}), false);
  assert.equal(await core.verifyTask(binding, {...task, id: "task-fx-2"}), false);
  assert.equal(await core.verifyTask(binding, {...task, douyin_review: {...rec, snapshot_sha256: "0".repeat(64)}}), false);
  assert.equal(await core.verifyTask(binding, {...task, douyin_review: {...rec, opaque_account_ref: "acct_fx_other"}}), false);
  assert.equal(await core.verifyTask(binding, {...task, douyin_review: null}), false);
});

test("handoff carries custody fields and labels; fails closed on mismatch", async () => {
  const {snapshot} = await readWith("partial");
  const rec = await core.seal(binding, snapshot);
  const manual = [core.manualRow("m-1", "0", "")];
  const pkt = await core.handoff(binding, rec, manual, "备注");
  for (const k of ["task_id", "revision", "snapshot_sha256", "opaque_account_ref", "captured_at", "observation_window", "field_availability"]) assert.ok(k in pkt, k);
  assert.equal(pkt.cli_snapshot_bound, true); assert.equal(pkt.source, "douyin-open-cli");
  assert.equal(pkt.snapshot_sha256, rec.snapshot_sha256);
  assert.equal(pkt.posts[0].fields.like_count.source, "douyin-open-cli");
  assert.match(pkt.posts[0].fields.like_count.label, /不可用/);
  assert.equal(pkt.manual_rows[0].fields.play_count.value, 0);
  assert.equal(pkt.manual_rows[0].fields.like_count.status, "unavailable");
  assert.equal(pkt.manual_rows[0].source, "creator-center-manual");
  await assert.rejects(core.handoff({...binding, task_id: "other"}, rec, [], ""), e => e.code === "binding_mismatch");
});

test("manual-only handoff without a snapshot; a failing record never falls back", async () => {
  const manual = [core.manualRow("cc-1", "12", "3")];
  const pkt = await core.handoff(binding, null, manual, "n");
  assert.equal(pkt.source, "creator-center-manual"); assert.equal(pkt.cli_snapshot_bound, false);
  assert.equal(pkt.snapshot_sha256, null); assert.equal(pkt.task_id, "task-fx-1"); assert.equal(pkt.revision, 3);
  assert.equal(pkt.opaque_account_ref, "acct_fx_1"); assert.equal(pkt.manual_rows.length, 1); assert.equal(pkt.draft_notes, "n");
  await assert.rejects(core.handoff(binding, null, [], ""), e => e.code === "no_evidence");
  const {snapshot} = await readWith("success");
  const bad = await core.seal(binding, snapshot); bad.snapshot.posts[0].caption = "tampered";
  await assert.rejects(core.handoff(binding, bad, manual, ""), e => e.code === "binding_mismatch");
});

test("manualOnlyPacket: unbound creator-center-manual packet, no pin/receipt/CLI keys, keeps rows + notes", () => {
  const gate = {profile_ref: "prof_1", account_ref: "acct_fx_1"};
  const rows = [core.manualRow("cc-1", "0", ""), core.manualRow("cc-2", "12", "3")];
  const pkt = core.manualOnlyPacket("task-fx-1", gate, rows, "备注：未保存");
  assert.equal(pkt.cli_snapshot_bound, false); assert.equal(pkt.source, "creator-center-manual");
  assert.equal(pkt.snapshot_sha256, null); assert.equal(pkt.receipt, null); assert.equal("pin" in pkt, false);
  for (const k of ["posts", "cli_version", "captured_at", "observation_window", "field_availability"]) assert.equal(k in pkt, false, k);
  assert.equal(pkt.draft_notes, "备注：未保存"); assert.deepEqual(pkt.manual_rows, rows); assert.notEqual(pkt.manual_rows[0], rows[0]);
  assert.equal(pkt.manual_rows[0].fields.play_count.value, 0); assert.equal(pkt.manual_rows[0].fields.like_count.status, "unavailable");
  assert.throws(() => core.manualOnlyPacket("task-fx-1", gate, [], "n"), e => e.code === "no_evidence");
});

test("same-task recovery: an invalid record never auto-downgrades handoff to manual-only", async () => {
  const t = core.fixtureTransport(); const rec = await core.seal(binding, core.parseRead(await t.read(binding), binding));
  const manual = [core.manualRow("cc-1", "5", "")];
  const tampered = {...rec, snapshot: {...rec.snapshot, captured_at: "1" + rec.snapshot.captured_at}};
  await assert.rejects(core.handoff(binding, tampered, manual, "n"), e => e.code !== "no_evidence");
  const explicit = core.manualOnlyPacket(binding.task_id, {profile_ref: "p", account_ref: "a"}, manual, "n");
  assert.equal(explicit.cli_snapshot_bound, false); assert.equal(explicit.receipt, null);
});

test("single-flight collapses concurrent refreshes per account", async () => {
  let calls = 0;
  const run = core.singleFlight(async () => { calls++; await new Promise(r => setTimeout(r, 20)); return calls; });
  const ps = [run("acct"), run("acct"), run("acct")];
  assert.ok(ps[0] === ps[1] && ps[1] === ps[2]);
  await Promise.all(ps); assert.equal(calls, 1);
  await run("acct"); assert.equal(calls, 2);
});

// ---- per-task session state (task switch A -> B -> A) ----
const {test: dyStateTest} = require("node:test");
const dyAssert = require("node:assert/strict");
const dyCore = require("../../tools/dt-client-poster-mvp/web/douyin-review.js");
dyStateTest("taskStateStore: an unseen task gets fresh defaults (server draft wins, no manual rows)", () => {
  const st = dyCore.taskStateStore();
  dyAssert.deepEqual(st.load("b".repeat(32)), dyCore.freshTaskState());
  dyAssert.equal(st.load("b".repeat(32)).notes, null); dyAssert.deepEqual(st.load("x").manual, []); dyAssert.equal(st.load("x").dirty, false);
});
dyStateTest("taskStateStore: A's parked state never leaks into B and is restored intact", () => {
  const st = dyCore.taskStateStore(); const A = "a".repeat(32), B = "b".repeat(32);
  const row = dyCore.manualRow("cc-A", "3", ""); const rec = {pin: {snapshot_sha256: "f".repeat(64)}};
  st.save(A, {notes: "A unsaved", dirty: true, ackDraft: {revision: 2, notes: "A saved"}, manual: [row], record: rec, stale: false,
    summary: {x: 1}, rateUntil: 0, inputs: {id: "half", plays: "", likes: ""}});
  const b = st.load(B); dyAssert.equal(b.notes, null); dyAssert.equal(b.dirty, false); dyAssert.deepEqual(b.manual, []); dyAssert.equal(b.record, null);
  const a = st.load(A);
  dyAssert.equal(a.notes, "A unsaved"); dyAssert.equal(a.dirty, true); dyAssert.deepEqual(a.manual, [row]);
  dyAssert.equal(a.record, rec); dyAssert.deepEqual(a.ackDraft, {revision: 2, notes: "A saved"}); dyAssert.equal(a.inputs.id, "half");
});
dyStateTest("taskStateStore: loads are detached copies; patch touches only a parked task; empty ids ignored", () => {
  const st = dyCore.taskStateStore(); const A = "a".repeat(32);
  st.save(A, {notes: "n", dirty: true, ackDraft: {revision: 1, notes: ""}, manual: [dyCore.manualRow("r1", "1", "1")]});
  const a = st.load(A); a.manual.push(dyCore.manualRow("r2", "", "")); a.ackDraft.revision = 99; a.manual[0].fields.play_count.value = 7;
  const again = st.load(A);
  dyAssert.equal(again.manual.length, 1); dyAssert.equal(again.ackDraft.revision, 1); dyAssert.equal(again.manual[0].fields.play_count.value, 1);
  st.patch(A, s => { s.ackDraft = {revision: 2, notes: "n"}; s.dirty = s.notes !== "n"; });
  dyAssert.deepEqual(st.load(A).ackDraft, {revision: 2, notes: "n"}); dyAssert.equal(st.load(A).dirty, false);
  st.patch("missing", () => { throw new Error("must not run"); }); dyAssert.equal(st.has("missing"), false);
  st.save(null, {notes: "x"}); st.save("", {notes: "x"}); dyAssert.equal(st.size(), 1);
});
dyStateTest("draftAckApplies: acks only move forward; a late lower-revision reply is rejected", () => {
  const f = dyCore.draftAckApplies;
  dyAssert.equal(f({revision: 2, notes: "b"}, {revision: 1, notes: "a"}), false);
  dyAssert.equal(f({revision: 2, notes: "b"}, {revision: 2, notes: "b"}), true);
  dyAssert.equal(f({revision: 2, notes: "b"}, {revision: 3, notes: "c"}), true);
  dyAssert.equal(f(null, {revision: 1, notes: "a"}), true);
  dyAssert.equal(f({revision: 1, notes: ""}, null), false); dyAssert.equal(f({revision: 1, notes: ""}, {notes: "x"}), false);
});
dyStateTest("draftAckApplies + taskStateStore: a stale ack patched into a parked task keeps the newer revision and clean state", () => {
  const st = dyCore.taskStateStore(); const A = "a".repeat(32);
  st.save(A, {notes: "n2", dirty: false, ackDraft: {revision: 3, notes: "n2"}});
  const late = {revision: 2, notes: "n1"};
  st.patch(A, s => { if (!dyCore.draftAckApplies(s.ackDraft, late)) return; s.ackDraft = late; s.dirty = s.notes !== late.notes; });
  dyAssert.deepEqual(st.load(A).ackDraft, {revision: 3, notes: "n2"}); dyAssert.equal(st.load(A).dirty, false);
});
