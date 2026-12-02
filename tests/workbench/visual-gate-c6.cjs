#!/usr/bin/env node
"use strict";
// C-6 companion gate (WS1 P1, AD-C5 / F-11 / FA-3): at 1366x768, preview AND customer mode, Light and Dark:
//  1) #preview-toggle is hidden with no rendered version, and visible with both png + review; both .preview-seg >= 44px;
//  2) one REAL pointer click (CDP Input.dispatchMouseEvent mousePressed + mouseReleased at the segment centre, recorded
//     with event.isTrusted) on [data-preview-mode=review] / [data-preview-mode=png] swaps the two images and aria-pressed
//     while the #edit-form node, #element-select value and focus stay put: real CDP typing (Input.insertText) right after
//     each click must land in the still-focused field (proposal.md:344); Tab reaches the segments with :focus-visible and
//     Enter / Space switch them (real CDP key events). HTMLElement.click() is never used on a segment;
//  3) <a id="download-review"> stays in #output-tools with a same-origin /api/tasks/<id>/versions/1/review href;
//  4) #poster-view, #transcription-view and #role-view compute display:grid with the same 2-column template, gap 20px,
//     align-items start, and their .result is position:sticky top:16px (full width instead in .ws-saved-product);
//     #profile-name stays display:none.
// It seeds a throwaway poster task (v1 with original.png + review-numbered.png) into throwaway profiles started through
// qa-isolation.cjs (port refusal, profile, teardown) and never targets an existing server. qa-isolation.cjs,
// visual-gate.cjs, visual-gate-c4.cjs, visual-gate-c5.cjs and verify-workbench.cjs are not modified.
// Usage: node tests/workbench/visual-gate-c6.cjs   (no options; receipt: os.tmpdir()/dt-visual-gate-c6-*/gate-result.json)
// Test-only: --qa-fault <seed|port|start>:<preview|customer> throws at that startup stage to prove teardown.
// Exit codes: 0 all PASS, 1 any FAIL, 2 refused before any write, 3 harness or teardown error.

const cp = require("node:child_process");
const realSpawn = cp.spawn;
let extraServerArgs = [];
cp.spawn = (cmd, args, opts) => realSpawn(cmd,
  Array.isArray(args) && args.includes("--foreground-token-plan") ? [...args, ...extraServerArgs] : args, opts);

const crypto = require("node:crypto");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const zlib = require("node:zlib");
const isolation = require("./qa-isolation.cjs");

const CHROME = process.env.DT_QA_CHROME || "C:/Program Files/Google/Chrome/Application/chrome.exe";
const W = 1366, H = 768;
const SCHEMES = ["light", "dark"];
const MIN_HIT = 44;
const TYPE_REVIEW = "-r1", TYPE_PNG = "-p2"; // typed with real CDP input right after each pointer click
const STICKY_TOP = "16px";
const GRID_GAP = "20px";
// [nav data-view, exact section id]: no fallback. All three views are required in preview AND customer mode; a view that
// cannot be reached fails the gate, it is never skipped or substituted.
const VIEWS = [["poster", "poster-view"], ["transcription", "transcription-view"], ["role", "role-view"]];
// #transcription-view has no nav button: the app opens it for a task of kind "transcription" (app.js:321), so the gate
// reaches it by opening its own seeded transcription task through its exact [data-task-id] control.
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

async function connect(url) {
  const ws = new WebSocket(url);
  await new Promise((resolve, reject) => { ws.onopen = resolve; ws.onerror = () => reject(new Error("browser socket failed")); });
  let next = 0;
  const pending = new Map();
  const listeners = [];
  ws.onmessage = event => {
    const msg = JSON.parse(String(event.data));
    if (msg.id && pending.has(msg.id)) {
      const p = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) p.reject(new Error(msg.error.message)); else p.resolve(msg.result);
    } else if (msg.method) listeners.forEach(fn => fn(msg));
  };
  const send = (method, params = {}, sessionId) => new Promise((resolve, reject) => {
    const id = ++next;
    pending.set(id, {resolve, reject});
    ws.send(JSON.stringify({id, method, params, sessionId}));
  });
  return {send, on: fn => listeners.push(fn), close: () => ws.close()};
}

async function launchChrome(dir, registry) {
  const child = realSpawn(CHROME, ["--headless=new", "--remote-debugging-port=0", "--user-data-dir=" + dir, "--no-first-run",
    "--no-default-browser-check", "--disable-background-networking", "--disable-sync", "--disable-extensions",
    "--disable-component-update", "about:blank"], {stdio: "ignore", windowsHide: true});
  let spawnError = null;
  child.on("error", error => { spawnError = error; });
  try {
    const file = path.join(dir, "DevToolsActivePort");
    for (let i = 0; i < 200; i++) {
      if (spawnError) throw new Error("Chrome failed to start: " + spawnError.message);
      if (fs.existsSync(file)) {
        const [port, wsPath] = fs.readFileSync(file, "utf8").split(/\r?\n/);
        if (port && wsPath) {
          if (registry.reservedPorts.includes(Number(port))) throw new Error("Chrome took a reserved port " + port);
          return {child, url: "ws://127.0.0.1:" + port + wsPath};
        }
      }
      await sleep(100);
    }
    throw new Error("Chrome did not start within 20 s");
  } catch (error) { try { child.kill(); } catch {} throw error; }
}

// Minimal solid-colour RGB PNG (no dependency): signature, IHDR, one IDAT, IEND.
const CRC = Array.from({length: 256}, (_, n) => { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; return c >>> 0; });
function crc32(buf) { let c = 0xffffffff; for (const b of buf) c = CRC[(c ^ b) & 0xff] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; }
function chunk(type, data) {
  const len = Buffer.alloc(4); len.writeUInt32BE(data.length);
  const body = Buffer.concat([Buffer.from(type, "ascii"), data]);
  const crc = Buffer.alloc(4); crc.writeUInt32BE(crc32(body));
  return Buffer.concat([len, body, crc]);
}
function solidPng(w, h, [r, g, b]) {
  const ihdr = Buffer.alloc(13); ihdr.writeUInt32BE(w, 0); ihdr.writeUInt32BE(h, 4); ihdr[8] = 8; ihdr[9] = 2;
  const row = Buffer.alloc(1 + w * 3); for (let x = 0; x < w; x++) row.set([r, g, b], 1 + x * 3);
  const raw = Buffer.concat(Array.from({length: h}, () => row));
  return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk("IHDR", ihdr), chunk("IDAT", zlib.deflateSync(raw)), chunk("IEND", Buffer.alloc(0))]);
}

function seedPosterTask(profileDir, runTag) {
  const id = crypto.randomBytes(16).toString("hex");
  const dir = path.join(profileDir, "tasks", id);
  const art = path.join(dir, "artwork", "v1");
  fs.mkdirSync(art, {recursive: true});
  fs.writeFileSync(path.join(art, "original.png"), solidPng(400, 600, [214, 222, 219]), {flag: "wx"});
  fs.writeFileSync(path.join(art, "review-numbered.png"), solidPng(400, 600, [40, 52, 48]), {flag: "wx"});
  fs.writeFileSync(path.join(art, "layered.psd"), Buffer.from("8BPS-qa-c6-placeholder"), {flag: "wx"});
  const now = new Date().toISOString();
  const files = {png: "artwork/v1/original.png", psd: "artwork/v1/layered.psd", review: "artwork/v1/review-numbered.png"};
  const elements = [{id: "DT-QAC6-T01", type: "text", text: "QA C6 title"}, {id: "DT-QAC6-T02", type: "text", text: "QA C6 line"}];
  fs.writeFileSync(path.join(dir, "task.json"), JSON.stringify({id, title: "QA c6 poster " + runTag, site: "CN", status: "ready",
    message: "", facts: {}, confirmed_copy: "", source: {kind: "synthetic_fixture"}, run: {mode: "user_copy"}, result: {},
    versions: [{version: 1, piece: "main-poster", files, selected_elements: elements, created_at: now}], revision_requests: {},
    created_at: now, updated_at: now, request_id: "qa-visual-gate-c6-" + runTag, request_hash: "0".repeat(64), local_files: {}}), {flag: "wx"});
  return id;
}

function seedTranscriptionTask(profileDir, runTag) {
  const id = crypto.randomBytes(16).toString("hex");
  const dir = path.join(profileDir, "tasks", id);
  fs.mkdirSync(dir, {recursive: true});
  const now = new Date().toISOString();
  fs.writeFileSync(path.join(dir, "task.json"), JSON.stringify({id, kind: "transcription", title: "QA c6 transcription " + runTag,
    site: "CN", status: "ready", message: "", source: {kind: "local_media", file: "input.wav", language: "zh",
      sha256: "0".repeat(64), media_uploaded: false}, result: {}, created_at: now, updated_at: now,
    request_id: "qa-visual-gate-c6-t-" + runTag, request_hash: "0".repeat(64), local_files: {}}), {flag: "wx"});
  return id;
}

// ---------------- page-side probes (stringified, run inside the workbench page) ----------------
async function pageLayout(view, sectionId, taskId) {
  const vis = e => !!e && !!e.getClientRects().length && getComputedStyle(e).display !== "none" &&
    getComputedStyle(e).visibility !== "hidden" && !e.closest("[hidden],[inert]");
  let nav = null, control = null;
  if (taskId) {
    for (const v of ["home", "tasks"]) {
      const n = document.querySelector('.nav button[data-view="' + v + '"]');
      if (n) { n.click(); await new Promise(r => setTimeout(r, 500)); }
      control = document.querySelector('[data-task-id="' + taskId + '"]');
      if (control) break;
    }
    if (!control) return {view, offered: false, error: "task control [data-task-id] not found"};
    control.click();
    await new Promise(r => setTimeout(r, 1200));
  } else {
    nav = document.querySelector('.nav button[data-view="' + view + '"]');
    if (!nav) return {view, offered: false};
    nav.click();
    await new Promise(r => setTimeout(r, 600));
  }
  const section = document.getElementById(sectionId);
  const others = [...document.querySelectorAll('section[id$="-view"]')].filter(x => x !== section && !x.hidden).map(x => x.id);
  const result = section ? [...section.querySelectorAll(".result")].find(n => n.parentElement === section) || null : null;
  const s = section ? getComputedStyle(section) : null, rs = result ? getComputedStyle(result) : null;
  const pn = document.getElementById("profile-name");
  return {view, offered: true, navCurrent: (nav ? nav.getAttribute("aria-current") === "page" : true) && others.length === 0, others, via: nav ? "nav" : "task", sectionVisible: !!section && !section.hidden && vis(section),
    saved: !!section && section.classList.contains("ws-saved-product"), display: s && s.display, columns: s && s.gridTemplateColumns,
    gap: s && s.columnGap, align: s && s.alignItems, result: !!result, resultVisible: vis(result),
    position: rs && rs.position, top: rs && rs.top, gridColumn: rs && rs.gridColumn, profileName: pn ? getComputedStyle(pn).display : "absent"};
}

function pageToggleIdle() {
  const t = document.getElementById("preview-toggle");
  return {exists: !!t, hidden: !!t && t.hidden, display: t ? getComputedStyle(t).display : null};
}

async function pageOpenTask(taskId) {
  let button = null;
  for (const view of ["home", "poster"]) {
    const nav = document.querySelector('.nav button[data-view="' + view + '"]');
    if (nav) { nav.click(); await new Promise(r => setTimeout(r, 500)); }
    button = document.querySelector('[data-task-id="' + taskId + '"]');
    if (button) break;
  }
  if (!button) return {opened: false, error: "task control [data-task-id] not found"};
  button.click();
  for (let i = 0; i < 60; i++) {
    const img = document.getElementById("poster-preview");
    if (img && img.getAttribute("src")) break;
    await new Promise(r => setTimeout(r, 100));
  }
  await new Promise(r => setTimeout(r, 400));
  const nav = document.querySelector('.nav button[data-view="poster"]');
  const section = document.getElementById("poster-view");
  return {opened: true, navCurrent: !!nav && nav.getAttribute("aria-current") === "page", sectionVisible: !!section && !section.hidden,
    previewSrc: (document.getElementById("poster-preview") || {}).getAttribute?.("src") || null};
}

// Page side of the switch check. Node drives both switches with real CDP pointer events at each segment's centre and
// real CDP typing / keys; HTMLElement.click() is never used on a segment because it skips the pointer focus transfer.
async function pageToggleSetup(minHit) {
  const $ = id => document.getElementById(id);
  const vis = e => !!e && !e.hidden && !!e.getClientRects().length && getComputedStyle(e).display !== "none" && !e.closest("[hidden]");
  const frames = () => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(r, 150))));
  const toggle = $("preview-toggle"), png = $("poster-preview"), review = $("poster-review-preview");
  const segPng = toggle && toggle.querySelector('button.preview-seg[data-preview-mode="png"]');
  const segReview = toggle && toggle.querySelector('button.preview-seg[data-preview-mode="review"]');
  const link = () => { const a = $("download-review"); if (!a) return {present: false};
    const u = new URL(a.getAttribute("href") || "", location.href);
    return {present: true, inOutputTools: !!a.closest("#output-tools"), text: a.textContent.trim(), sameOrigin: u.origin === location.origin,
      path: u.pathname, ok: u.origin === location.origin && /^\/api\/tasks\/[0-9a-f]{32}\/versions\/1\/review$/.test(u.pathname)}; };
  const out = {toggleVisible: vis(toggle), primaryInToggle: toggle ? toggle.querySelectorAll(".button,.primary").length : -1,
    hits: [segPng, segReview].map(b => b ? Math.round(b.getBoundingClientRect().height * 10) / 10 : null), linkBefore: link(), minHit};
  if (!segPng || !segReview || !png || !review) return {...out, error: "toggle buttons or preview images missing"};
  const editToggle = $("edit-toggle");
  if (!editToggle || editToggle.disabled) return {...out, error: "edit-toggle unavailable"};
  editToggle.click();
  await frames();
  const form = $("edit-form"), select = $("element-select");
  if (!form || form.hidden || !select) return {...out, error: "edit-form did not open"};
  if (select.options.length > 1) { select.value = select.options[select.options.length - 1].value; select.dispatchEvent(new Event("change", {bubbles: true})); }
  const field = [...form.querySelectorAll("textarea, input[type=text], input:not([type])")].find(vis);
  if (!field) return {...out, error: "no editable text field in #edit-form"};
  field.value = "QA-C6 state " + Math.random().toString(16).slice(2, 8);
  field.dispatchEvent(new Event("input", {bubbles: true}));
  field.focus();
  field.setSelectionRange(field.value.length, field.value.length);
  form.__qaC6 = true;
  toggle.scrollIntoView({block: "nearest"});
  window.__qaC6 = {form, select, field, clicks: [], focusLog: []};
  const desc = n => n && n.tagName ? n.tagName.toLowerCase() + (n.id ? "#" + n.id : "") + (n.dataset && n.dataset.previewMode ? "[" + n.dataset.previewMode + "]" : "") : String(n);
  document.addEventListener("focusin", e => window.__qaC6.focusLog.push(desc(e.target)), true);
  // Records every click the toggle handles with isTrusted, so a scripted click can never stand in for a real one.
  toggle.addEventListener("click", e => { const b = e.target.closest("[data-preview-mode]");
    window.__qaC6.clicks.push({mode: b ? b.dataset.previewMode : null, trusted: e.isTrusted}); }, true);
  await frames();
  return out;
}

async function pageToggleState(step) {
  const $ = id => document.getElementById(id);
  const vis = e => !!e && !e.hidden && !!e.getClientRects().length && getComputedStyle(e).display !== "none" && !e.closest("[hidden]");
  const frames = () => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(r, 150))));
  const loaded = async img => { for (let i = 0; i < 40 && !(img.complete && img.naturalWidth); i++) await new Promise(r => setTimeout(r, 50)); return img.naturalWidth; };
  const q = window.__qaC6;
  if (!q) return {error: "toggle setup missing"};
  await frames();
  const toggle = $("preview-toggle"), png = $("poster-preview"), review = $("poster-review-preview");
  const segPng = toggle.querySelector('button.preview-seg[data-preview-mode="png"]');
  const segReview = toggle.querySelector('button.preview-seg[data-preview-mode="review"]');
  const center = b => { const r = b.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2;
    const hit = document.elementFromPoint(x, y); return {x, y, hit: !!hit && hit.closest("[data-preview-mode]") === b}; };
  const a = document.activeElement;
  const out = {step, state: {formSame: $("edit-form") === q.form && q.form.__qaC6 === true, formVisible: !q.form.hidden,
      selectValue: q.select.value, fieldValue: q.field.value, active: a === q.field,
      activeDesc: a ? a.tagName.toLowerCase() + (a.id ? "#" + a.id : "") + (a.dataset && a.dataset.previewMode ? "[" + a.dataset.previewMode + "]" : "") : null},
    view: {pngVisible: vis(png), reviewVisible: vis(review), pngPressed: segPng.getAttribute("aria-pressed"),
      reviewPressed: segReview.getAttribute("aria-pressed"), reviewSrc: review.getAttribute("src") && new URL(review.getAttribute("src"), location.href).pathname},
    points: {png: center(segPng), review: center(segReview)}, clicks: q.clicks.slice(), focusLog: q.focusLog.slice(),
    activeMode: a && a.dataset ? a.dataset.previewMode || null : null, focusVisible: !!a && a !== document.body && a.matches(":focus-visible")};
  if (step === "afterReview") {
    out.reviewNatural = await loaded(review); out.reviewComplete = review.complete;
    out.reviewFetch = await fetch(review.getAttribute("src")).then(r => r.status + " " + r.headers.get("content-type") + " " + r.headers.get("content-length")).catch(e => "error " + e.message);
  }
  if (step === "afterPng") out.pngNatural = await loaded(png);
  return out;
}

// Aim before a pointer click: scroll the toggle into view (as a user would; scrolling never moves focus) and return the
// segment centres, hit-tested, plus the element that owns focus at that moment.
async function pageAim() {
  const toggle = document.getElementById("preview-toggle");
  toggle.scrollIntoView({block: "nearest"});
  await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(r, 150))));
  const pt = b => { const r = b.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2;
    const hit = document.elementFromPoint(x, y); return {x, y, hit: !!hit && hit.closest("[data-preview-mode]") === b}; };
  const a = document.activeElement;
  return {png: pt(toggle.querySelector('[data-preview-mode="png"]')), review: pt(toggle.querySelector('[data-preview-mode="review"]')),
    activeIsField: !!window.__qaC6 && a === window.__qaC6.field};
}

// Keyboard check start point: focus the png segment, then real CDP Tab must reach the review segment.
function pageKeyboardPrep() {
  const seg = document.querySelector('#preview-toggle button.preview-seg[data-preview-mode="png"]');
  if (seg) seg.focus();
  return {active: !!seg && document.activeElement === seg};
}

function pageToggleFinish() {
  const $ = id => document.getElementById(id);
  const a = $("download-review");
  let linkAfter = {present: false};
  if (a) { const u = new URL(a.getAttribute("href") || "", location.href);
    linkAfter = {present: true, inOutputTools: !!a.closest("#output-tools"), text: a.textContent.trim(), sameOrigin: u.origin === location.origin,
      path: u.pathname, ok: u.origin === location.origin && /^\/api\/tasks\/[0-9a-f]{32}\/versions\/1\/review$/.test(u.pathname)}; }
  const hitsAfter = [...document.querySelectorAll("#preview-toggle button.preview-seg")].map(b => Math.round(b.getBoundingClientRect().height * 10) / 10);
  $("edit-cancel") && $("edit-cancel").click();
  return {linkAfter, hitsAfter};
}

const FAULT_STAGES = ["seed", "port", "start"];
const FAULT_MODES = ["preview", "customer"];
function parseGateArgs(argv) {
  const rest = [];
  let fault = null;
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] !== "--qa-fault") { rest.push(argv[i]); continue; }
    const parts = typeof argv[i + 1] === "string" ? argv[i + 1].split(":") : [];
    if (fault || parts.length !== 2 || !FAULT_STAGES.includes(parts[0]) || !FAULT_MODES.includes(parts[1])) {
      throw new isolation.IsolationRefused("bad_args", "--qa-fault needs exactly one value <seed|port|start>:<preview|customer>.");
    }
    fault = {stage: parts[0], mode: parts[1]};
    i++;
  }
  return {rest, fault};
}

function judgeToggle(t, tag, fails) {
  if (t.error) { fails.push("TOGGLE " + tag + " " + t.error + " " + JSON.stringify(t)); return; }
  if (!t.toggleVisible) fails.push("TOGGLE " + tag + " #preview-toggle not visible with png+review");
  if (t.primaryInToggle !== 0) fails.push("TOGGLE " + tag + " .button/.primary inside toggle (V-05)");
  [...t.hits, ...t.hitsAfter].forEach((h, i) => { if (!(h >= t.minHit)) fails.push("HIT " + tag + " segment " + i + " height " + h + " < " + t.minHit); });
  const v = (step, png, review) => {
    const s = t[step].view;
    if (s.pngVisible !== png || s.reviewVisible !== review || s.pngPressed !== String(png) || s.reviewPressed !== String(review)) {
      fails.push("SWITCH " + tag + " " + step + " " + JSON.stringify(s));
    }
  };
  v("before", true, false); v("afterReview", false, true); v("afterPng", true, false);
  // Both images must be served (HTTP 200) and decoded at the seeded 400px width, not just referenced.
  if (!/\/versions\/1\/review$/.test(t.afterReview.view.reviewSrc || "") || t.afterReview.reviewNatural !== 400) fails.push("REVIEW-IMG " + tag + " " + JSON.stringify(t.afterReview));
  if (t.afterPng.pngNatural !== 400) fails.push("PNG-IMG " + tag + " " + JSON.stringify(t.afterPng));
  // Real typing after each real pointer click must land in the still-focused #edit-form field.
  const typedReview = t.before.state.fieldValue + TYPE_REVIEW, typedPng = typedReview + TYPE_PNG;
  if (!t.before.state.active) fails.push("STATE " + tag + " before: edit field not focused " + JSON.stringify(t.before.state));
  for (const [step, expected] of [["afterReview", typedReview], ["afterPng", typedPng]]) {
    const a = t.before.state, b = t[step].state;
    if (!b.formSame || !b.formVisible || b.selectValue !== a.selectValue || b.fieldValue !== expected || !b.active) {
      fails.push("STATE " + tag + " " + step + " " + JSON.stringify({before: a, after: b, expectedFieldValue: expected}));
    }
  }
  if (!t.aimReview.review.hit || !t.aimPng.png.hit || !t.aimReview.activeIsField || !t.aimPng.activeIsField) {
    fails.push("POINTER " + tag + " aim (segment centre hit-test / field focused before click) " + JSON.stringify({review: t.aimReview, png: t.aimPng}));
  }
  // proposal.md:344: focus never leaves #edit-form during a pointer switch - read right after each click, and no
  // focusin at all may fire between the first pointer press and the last typed character (a bounce-back still fails).
  const pointerFocus = t.afterPng.focusLog.slice(t.before.focusLog.length);
  if (t.activeAfterReviewClick !== "field" || t.activeAfterPngClick !== "field" || pointerFocus.length) {
    fails.push("FOCUS " + tag + " " + JSON.stringify({afterReviewClick: t.activeAfterReviewClick, afterPngClick: t.activeAfterPngClick, focusinDuringPointer: pointerFocus}));
  }
  const want = JSON.stringify([{mode: "review", trusted: true}, {mode: "png", trusted: true}]);
  if (JSON.stringify(t.afterPng.clicks) !== want) fails.push("TRUSTED " + tag + " pointer clicks " + JSON.stringify(t.afterPng.clicks));
  const kb = [["kbTab", s => t.kbPrep.active && s.activeMode === "review" && s.focusVisible],
    ["kbEnter", s => s.activeMode === "review" && s.view.reviewVisible && !s.view.pngVisible && s.view.reviewPressed === "true" && s.view.pngPressed === "false"],
    ["kbShiftTab", s => s.activeMode === "png" && s.focusVisible],
    ["kbSpace", s => s.activeMode === "png" && s.view.pngVisible && !s.view.reviewVisible && s.view.pngPressed === "true" && s.view.reviewPressed === "false"]];
  for (const [step, ok] of kb) {
    if (!t[step] || !ok(t[step])) fails.push("KEYBOARD " + tag + " " + step + " " + JSON.stringify(t[step] ? {activeMode: t[step].activeMode, focusVisible: t[step].focusVisible, view: t[step].view, prep: t.kbPrep} : null));
  }
  const kbClicks = ((t.kbSpace && t.kbSpace.clicks) || []).slice(t.afterPng.clicks.length);
  if (JSON.stringify(kbClicks) !== want) fails.push("KEYBOARD " + tag + " Enter/Space activations " + JSON.stringify(kbClicks));
  for (const [k, l] of [["before", t.linkBefore], ["after", t.linkAfter]]) {
    if (!l.present || !l.inOutputTools || !l.ok || l.text !== "编号图") fails.push("DOWNLOAD-REVIEW " + tag + " " + k + " " + JSON.stringify(l));
  }
}

function judgeLayout(rows, mode, tag, fails) {
  const offered = rows.filter(r => r.offered);
  for (const r of rows) {
    if (!r.offered) { fails.push("LAYOUT " + tag + " " + r.view + " missing (" + (r.error || "not offered") + ")"); continue; }
    const bad = [];
    if (!r.navCurrent) bad.push("navCurrent");
    if (!r.sectionVisible) bad.push("sectionVisible");
    if (r.display !== "grid") bad.push("display=" + r.display);
    if (r.gap !== GRID_GAP) bad.push("gap=" + r.gap);
    if (r.align !== "start") bad.push("align=" + r.align);
    if (!r.result || !r.resultVisible) bad.push("result missing/hidden");
    if (r.saved) { if (r.gridColumn !== "1 / -1") bad.push("saved gridColumn=" + r.gridColumn); }
    else if (r.position !== "sticky" || r.top !== STICKY_TOP) bad.push("position=" + r.position + " top=" + r.top);
    if (r.profileName !== "none" && r.profileName !== "absent") bad.push("profile-name=" + r.profileName);
    if (bad.length) fails.push("LAYOUT " + tag + " " + r.view + " " + bad.join(",") + " " + JSON.stringify(r));
  }
  const cols = [...new Set(offered.filter(r => !r.saved).map(r => r.columns))];
  if (cols.length > 1) fails.push("LAYOUT " + tag + " column widths differ " + JSON.stringify(cols));
  if (cols.length === 1 && cols[0].trim().split(/\s+/).length !== 2) fails.push("LAYOUT " + tag + " not 2 columns: " + cols[0]);
}

// ---------------- main ----------------
(async () => {
  const refuse = (c, m) => { console.error("REFUSED " + c + ": " + m); process.exit(2); };
  const argv = process.argv.slice(2);
  let plan, fault = null;
  try {
    const args = parseGateArgs(argv);
    fault = args.fault;
    plan = isolation.refuseUnsafe(args.rest);
    if (args.rest.length) {
      throw new isolation.IsolationRefused("bad_args", "This gate takes no options (only the test-only --qa-fault); got: " + args.rest.join(" "));
    }
    plan.python = isolation.requireServerInputs();
  } catch (error) {
    if (!(error instanceof isolation.IsolationRefused)) throw error;
    const argIssue = error.code === "bad_args" || (argv.length > 0 && !["runtime_missing", "registry_invalid"].includes(error.code));
    refuse(argIssue ? "bad_args" : error.code, (argIssue && error.code !== "bad_args" ? error.code + ": " : "") + error.message);
  }
  if (!fs.existsSync(CHROME)) refuse("chrome_missing", CHROME);
  const out = fs.mkdtempSync(path.join(os.tmpdir(), "dt-visual-gate-c6-"));
  const injectFault = (stage, mode) => {
    if (fault && fault.stage === stage && fault.mode === mode) throw new Error("QA_FAULT injected at " + stage + " (" + mode + ")");
  };

  const runTag = crypto.randomBytes(5).toString("hex");
  const receipt = {gate: "ws1-c6-companion-gate", viewport: [W, H], started: new Date().toISOString(), modes: {}, teardown: {}};
  const fails = [];
  const pageErrors = [];
  let code = 0, chrome = null, chromeDir = null, cdp = null;
  const servers = [];
  try {
    chromeDir = fs.mkdtempSync(path.join(os.tmpdir(), "dt-visual-gate-c6-chrome-"));
    chrome = await launchChrome(chromeDir, plan.registry);
    cdp = await connect(chrome.url);
    const {targetId} = await cdp.send("Target.createTarget", {url: "about:blank"});
    const {sessionId: sid} = await cdp.send("Target.attachToTarget", {targetId, flatten: true});
    let origin = null, blocked = 0;
    cdp.on(msg => {
      if (msg.sessionId !== sid) return;
      if (msg.method === "Runtime.exceptionThrown") pageErrors.push((msg.params.exceptionDetails.exception || {}).description || msg.params.exceptionDetails.text);
      if (msg.method !== "Fetch.requestPaused") return;
      const url = msg.params.request.url;
      const local = url.startsWith("data:") || url.startsWith("blob:") || (origin && new URL(url).origin === origin.origin);
      if (local) cdp.send("Fetch.continueRequest", {requestId: msg.params.requestId}, sid).catch(() => {});
      else { blocked++; cdp.send("Fetch.failRequest", {requestId: msg.params.requestId, errorReason: "BlockedByClient"}, sid).catch(() => {}); }
    });
    await cdp.send("Fetch.enable", {patterns: [{urlPattern: "*"}]}, sid);
    await cdp.send("Runtime.enable", {}, sid);
    const ev = async expression => {
      const r = await cdp.send("Runtime.evaluate", {expression, returnByValue: true, awaitPromise: true}, sid);
      if (r.exceptionDetails) throw new Error("page: " + ((r.exceptionDetails.exception || {}).description || r.exceptionDetails.text));
      return r.result.value;
    };
    const call = (fn, ...args) => ev("(" + fn.toString() + ")(" + args.map(a => JSON.stringify(a)).join(",") + ")");
    // C6 R2: real browser input. Pointer clicks at a segment's centre and real typing / keys, never HTMLElement.click().
    const mouseClick = async p => {
      await cdp.send("Input.dispatchMouseEvent", {type: "mouseMoved", x: p.x, y: p.y}, sid);
      await cdp.send("Input.dispatchMouseEvent", {type: "mousePressed", x: p.x, y: p.y, button: "left", buttons: 1, clickCount: 1}, sid);
      await cdp.send("Input.dispatchMouseEvent", {type: "mouseReleased", x: p.x, y: p.y, button: "left", buttons: 0, clickCount: 1}, sid);
    };
    const KEYS = {Tab: {key: "Tab", code: "Tab", windowsVirtualKeyCode: 9}, Enter: {key: "Enter", code: "Enter", windowsVirtualKeyCode: 13, text: "\r"},
      Space: {key: " ", code: "Space", windowsVirtualKeyCode: 32, text: " "}};
    const press = async (name, modifiers = 0) => {
      const k = KEYS[name];
      await cdp.send("Input.dispatchKeyEvent", {type: k.text ? "keyDown" : "rawKeyDown", modifiers, ...k}, sid);
      await cdp.send("Input.dispatchKeyEvent", {type: "keyUp", modifiers, key: k.key, code: k.code, windowsVirtualKeyCode: k.windowsVirtualKeyCode}, sid);
    };
    const ACTIVE_NOW = "(() => { const a = document.activeElement; return a === window.__qaC6.field ? 'field' : a ? a.tagName.toLowerCase() + (a.id ? '#' + a.id : '') + (a.dataset && a.dataset.previewMode ? '[' + a.dataset.previewMode + ']' : '') : 'none'; })()";
    const runToggle = async () => {
      const t = await call(pageToggleSetup, MIN_HIT);
      if (t.error) return t;
      const step = async (key, name) => { t[key] = await call(pageToggleState, name); if (t[key].error && !t.error) t.error = key + ": " + t[key].error; };
      await step("before", "before");
      if (t.error) return t;
      t.aimReview = await call(pageAim);
      await mouseClick(t.aimReview.review);
      t.activeAfterReviewClick = await ev(ACTIVE_NOW); // read before any typing or frame wait
      await cdp.send("Input.insertText", {text: TYPE_REVIEW}, sid);
      await step("afterReview", "afterReview");
      t.aimPng = await call(pageAim);
      await mouseClick(t.aimPng.png);
      t.activeAfterPngClick = await ev(ACTIVE_NOW);
      await cdp.send("Input.insertText", {text: TYPE_PNG}, sid);
      await step("afterPng", "afterPng");
      t.kbPrep = await call(pageKeyboardPrep);
      await press("Tab"); await step("kbTab", "keyboard");
      await press("Enter"); await step("kbEnter", "keyboard");
      await press("Tab", 8); await step("kbShiftTab", "keyboard");
      await press("Space"); await step("kbSpace", "keyboard");
      Object.assign(t, await call(pageToggleFinish));
      return t;
    };
    const ready = async () => {
      for (let i = 0; i < 150; i++) {
        try { if (await ev("document.readyState === 'complete' && !!document.querySelector('.nav button[data-view]')")) break; } catch {}
        await sleep(100);
      }
      await sleep(700);
    };

    for (const mode of ["preview", "customer"]) {
      const profile = mode === "preview" ? isolation.createProfile(plan, runTag)
        : {dir: fs.mkdtempSync(path.join(os.tmpdir(), "bava-tokenplan-new-test-customer-qa-c6-" + runTag + "-")), owned: true};
      profile.name = path.basename(profile.dir);
      // Registered before seeding, so a throw in seeding, port allocation or start-up still removes it in teardown.
      const entry = {mode, server: null, profile};
      servers.push(entry);
      console.log("PROFILE_CREATED mode=" + mode + " dir=" + profile.dir);
      const taskId = seedPosterTask(profile.dir, runTag);
      const transcriptionId = seedTranscriptionTask(profile.dir, runTag);
      injectFault("seed", mode);
      injectFault("port", mode);
      const port = await isolation.freePort(plan.registry);
      try {
        extraServerArgs = mode === "customer" ? ["--customer-model-workspace"] : [];
        injectFault("start", mode);
        entry.server = isolation.startServer({python: plan.python, profile: profile.dir, port, registry: plan.registry});
      } finally {
        extraServerArgs = [];
      }
      origin = await entry.server.ready;
      const session = await isolation.getJson(origin, "/api/session");
      const flag = mode === "preview" ? session.model_workspace_preview : session.model_workspace_customer;
      if (session.profile !== profile.name || flag !== true) throw new Error(mode + " server is not on its throwaway profile / mode");
      console.log("ISOLATION mode=" + mode + " port=" + origin.port + " profile=" + profile.dir + " task=" + taskId);
      const m = receipt.modes[mode] = {port: Number(origin.port), task: taskId, combos: []};

      for (const scheme of SCHEMES) {
        await cdp.send("Emulation.setEmulatedMedia", {features: [{name: "prefers-color-scheme", value: scheme},
          {name: "prefers-reduced-motion", value: "reduce"}]}, sid);
        await cdp.send("Emulation.setDeviceMetricsOverride", {width: W, height: H, deviceScaleFactor: 1, mobile: false}, sid);
        await cdp.send("Page.navigate", {url: origin.href}, sid);
        await ready();
        const tag = mode + " " + scheme + " " + W + "x" + H;
        const combo = {scheme};
        combo.layout = [];
        for (const [view, sectionId] of VIEWS) combo.layout.push(await call(pageLayout, view, sectionId, view === "transcription" ? transcriptionId : null));
        judgeLayout(combo.layout, mode, tag, fails);
        combo.idle = await call(pageToggleIdle);
        if (!combo.idle.exists || !combo.idle.hidden || combo.idle.display !== "none") fails.push("IDLE " + tag + " toggle must be hidden without a version " + JSON.stringify(combo.idle));
        combo.open = await call(pageOpenTask, taskId);
        if (!combo.open.opened || !combo.open.navCurrent || !combo.open.sectionVisible || !/\/versions\/1\/png$/.test(combo.open.previewSrc || "")) {
          fails.push("OPEN " + tag + " " + JSON.stringify(combo.open));
        } else {
          combo.toggle = await runToggle();
          judgeToggle(combo.toggle, tag, fails);
          combo.layoutWithTask = await call(pageLayout, "poster", "poster-view");
          judgeLayout([combo.layoutWithTask], mode, tag + " with-task", fails);
        }
        m.combos.push(combo);
        const t = combo.toggle || {};
        console.log("COMBO " + tag + " | layout " + combo.layout.map(r => r.view + (r.offered ? "=" + r.display + "/" + r.position + "/" + r.top + " cols=" + r.columns : "=not offered")).join("; ") +
          " | idle toggle " + combo.idle.display + " | open " + !!combo.open.opened + " | hits " + JSON.stringify(t.hits || null) +
          " | review " + JSON.stringify(t.afterReview ? t.afterReview.view : null) + " | state kept " + (t.afterPng ? t.afterPng.state.formSame && t.afterPng.state.active : null) +
          " | typed " + (t.afterPng ? JSON.stringify(t.afterPng.state.fieldValue.slice(-6)) + " active=" + t.afterPng.state.activeDesc : null) +
          " | focus now " + t.activeAfterReviewClick + "/" + t.activeAfterPngClick + " log " + (t.afterPng ? t.afterPng.focusLog.slice(t.before.focusLog.length).join(">") || "none" : null) + " | trusted " + (t.afterPng ? t.afterPng.clicks.map(c => c.mode + ":" + c.trusted).join(",") : null) +
          " | kb " + (t.kbSpace ? [t.kbTab.activeMode, t.kbEnter.view.reviewPressed, t.kbShiftTab.activeMode, t.kbSpace.view.pngPressed].join("/") : null) +
          " | download-review " + (t.linkAfter ? t.linkAfter.path : null) + " | with-task " + (combo.layoutWithTask ? combo.layoutWithTask.position + (combo.layoutWithTask.saved ? " saved" : "") : null));
      }
      receipt.modes[mode].blocked_external = blocked;
    }
  } catch (error) {
    console.error("HARNESS " + (error && error.stack || error));
    code = 3;
  } finally {
    if (cdp) {
      try { await Promise.race([cdp.send("Browser.close").catch(() => {}), sleep(3000)]); } catch {}
      try { cdp.close(); } catch {}
    }
    try { if (chrome && chrome.child.exitCode === null) chrome.child.kill(); } catch {}
    await sleep(800);
    let rmError = null;
    if (chromeDir) { try { fs.rmSync(chromeDir, {recursive: true, force: true, maxRetries: 10, retryDelay: 300}); } catch (e) { rmError = e.message; } }
    for (const s of servers) {
      let stopped = false, removed = false;
      try { stopped = s.server ? await isolation.stopServer(s.server) : true; } catch {}
      try { removed = isolation.removeProfile(s.profile) && !fs.existsSync(s.profile.dir); } catch {}
      receipt.teardown[s.mode] = {server_started: s.server !== null, server_stopped: stopped, profile_removed: removed};
      if ((!stopped || !removed) && code === 0) code = 3;
    }
    receipt.teardown.chrome_dir_removed = !chromeDir || !fs.existsSync(chromeDir);
    receipt.teardown.extra_server_args_reset = extraServerArgs.length === 0;
    if ((!receipt.teardown.chrome_dir_removed || !receipt.teardown.extra_server_args_reset) && code === 0) code = 3;
    console.log("TEARDOWN " + JSON.stringify(receipt.teardown) + (rmError ? " chrome_dir_error=" + rmError : ""));
  }
  if (pageErrors.length) fails.push("pageErrors " + pageErrors.length + ": " + pageErrors.slice(0, 3).join(" | "));
  receipt.fault = fault;
  receipt.fails = fails;
  receipt.page_errors = pageErrors;
  receipt.finished = new Date().toISOString();
  const receiptFile = path.join(out, "gate-result.json");
  fs.writeFileSync(receiptFile, JSON.stringify(receipt, null, 1), {flag: "wx"});
  console.log("RECEIPT " + receiptFile);
  for (const f of fails) console.log("FAIL " + f);
  if (code === 0 && fails.length) code = 1;
  console.log("RESULT " + (code === 0 ? "PASS" : code === 1 ? "FAIL (" + fails.length + ")" : "HARNESS ERROR") + " exit=" + code);
  process.exit(code);
})();
