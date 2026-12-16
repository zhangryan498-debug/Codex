#!/usr/bin/env node
"use strict";
// C-5 companion gate (WS1 P1, AD-C3 / F-14 / V-04): at 1366x768 (scrollY 0) the primary CTA of Home, Product and
// Video sits above the fold in preview AND customer mode, Light and Dark; computed --font-mono / tabular-nums on the
// C-5 target selectors; body on --font-sans; #profile-name hidden.
// It starts its own throwaway servers through qa-isolation.cjs (port refusal, profile, teardown) and never targets
// an existing server. qa-isolation.cjs, visual-gate.cjs, visual-gate-c4.cjs and verify-workbench.cjs are not modified.
// Usage: node tests/workbench/visual-gate-c5.cjs
// It takes no options. The receipt goes to a run-owned temp folder (os.tmpdir()/dt-visual-gate-c5-*/gate-result.json),
// printed as "RECEIPT <path>". Test-only: --qa-fault <seed|port|start>:<preview|customer> throws at that startup stage
// to prove partial-startup teardown. Arguments are validated before anything is written.
// Exit codes: 0 all PASS, 1 any FAIL, 2 refused before any write, 3 harness or teardown error.

// qa-isolation.startServer has a fixed argv. Customer mode needs one extra server flag, so spawn is wrapped
// before qa-isolation.cjs is loaded; the wrapper only appends flags while extraServerArgs is set.
const cp = require("node:child_process");
const realSpawn = cp.spawn;
let extraServerArgs = [];
cp.spawn = (cmd, args, opts) => realSpawn(cmd,
  Array.isArray(args) && args.includes("--foreground-token-plan") ? [...args, ...extraServerArgs] : args, opts);

const crypto = require("node:crypto");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const isolation = require("./qa-isolation.cjs");

const CHROME = process.env.DT_QA_CHROME || "C:/Program Files/Google/Chrome/Application/chrome.exe";
const W = 1366, H = 768;
const SCHEMES = ["light", "dark"];
// [nav data-view, view section id, exact primary CTA id]: no fallback (R1-1).
const CTAS = [["home", "home-view", "workspace-new-product"], ["poster", "poster-view", "make-poster"],
  ["video", "video-view", "workspace-video-edit"]];
const MONO = ["#role-input", "#planned-submission", "#planned-summary", ".transcript-preview", "pre"];
const TABULAR = ["#version-select", "#task-table-wrap td", "#task-table-wrap th"];
const TABULAR_OPTIONAL = [".version-picker select", ".ws-steps span", ".ws-task-row", "#result-state", ".ws-chip"];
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

function seedTask(profileDir, runTag) {
  const id = crypto.randomBytes(16).toString("hex");
  const dir = path.join(profileDir, "tasks", id);
  fs.mkdirSync(dir, {recursive: true});
  const now = new Date().toISOString();
  fs.writeFileSync(path.join(dir, "task.json"), JSON.stringify({id, kind: "transcription", title: "QA c5 task " + runTag,
    site: "CN", status: "ready", message: "", source: {kind: "local_media", file: "input.wav", language: "zh",
      sha256: "0".repeat(64), media_uploaded: false}, result: {}, created_at: now, updated_at: now,
    request_id: "qa-visual-gate-c5-" + runTag, request_hash: "0".repeat(64), local_files: {}}), {flag: "wx"});
}

// ---------------- page-side probes (stringified, run inside the workbench page) ----------------
async function pageCta(view, sectionId, id) {
  const vis = e => {
    if (!e || !e.getClientRects().length) return false;
    const s = getComputedStyle(e);
    return s.visibility !== "hidden" && s.display !== "none" && Number(s.opacity) !== 0 && !e.closest("[hidden],[inert]");
  };
  // R1-1: no fallback. The CTA must be found by its exact id, inside the expected view section, with that view's
  // nav button marked current; anything else is reported as a failure by the caller.
  const nav = document.querySelector('.nav button[data-view="' + view + '"]');
  if (!nav) return {view, section: sectionId, id, error: "nav button missing"};
  nav.click();
  await new Promise(r => setTimeout(r, 600));
  const section = document.getElementById(sectionId);
  const target = document.getElementById(id), via = "id";
  const current = nav.getAttribute("aria-current");
  const checks = {navCurrent: current === "page", sectionExists: !!section,
    sectionVisible: !!section && !section.hidden && vis(section), sectionContainsTarget: !!section && !!target && section.contains(target),
    targetExists: !!target, targetVisible: vis(target)};
  const failed = Object.keys(checks).filter(k => !checks[k]);
  const scrollYBefore = window.scrollY;
  window.scrollTo(0, 0);
  for (let p = target && target.parentElement; p; p = p.parentElement) if (p.scrollTop) p.scrollTop = 0;
  await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
  const r = target ? target.getBoundingClientRect() : null;
  return {view, section: sectionId, id, via, found: target ? "#" + (target.id || "") + ":" + target.textContent.trim().slice(0, 12) : null,
    checks, failed, scrollYBefore, scrollY: window.scrollY, innerHeight, top: r ? Math.round(r.top * 10) / 10 : null,
    bottom: r ? Math.round(r.bottom * 10) / 10 : null, current};
}

function pageType(mono, tabular, optional) {
  const probe = (css, prop) => {
    const p = document.createElement("div");
    p.style.cssText = css;
    document.body.append(p);
    const v = getComputedStyle(p)[prop];
    p.remove();
    return v;
  };
  const monoRef = probe("font-family: var(--font-mono)", "fontFamily");
  const sansRef = probe("font-family: var(--font-sans)", "fontFamily");
  // Elements rendered only by JS or by saved data get a short-lived synthetic mirror in their real container.
  const synth = [];
  const add = (hostSel, html) => {
    const host = document.querySelector(hostSel) || document.body;
    const t = document.createElement("template");
    t.innerHTML = html;
    const n = t.content.firstElementChild;
    host.append(n);
    synth.push(n);
  };
  if (!document.querySelector(".transcript-preview")) add(".workflow-result", '<pre class="transcript-preview">QA 0123</pre>');
  if (!document.querySelector("#task-table-wrap td")) {
    add("#task-table-wrap", "<table><thead><tr><th>0123</th></tr></thead><tbody><tr><td>0123</td></tr></tbody></table>");
  }
  const rows = [];
  const check = (sel, kind, required) => {
    const els = [...document.querySelectorAll(sel)];
    if (!els.length) { rows.push({sel, kind, present: false, required, ok: !required}); return; }
    const vals = els.map(e => kind === "mono" ? getComputedStyle(e).fontFamily : getComputedStyle(e).fontVariantNumeric);
    const ok = vals.every(v => kind === "mono" ? v === monoRef : /\btabular-nums\b/.test(v));
    rows.push({sel, kind, present: true, required, count: els.length, sample: vals[0], ok});
  };
  mono.forEach(s => check(s, "mono", true));
  tabular.forEach(s => check(s, "tabular", true));
  optional.forEach(s => check(s, "tabular", false));
  synth.forEach(n => n.remove());
  const pn = document.getElementById("profile-name");
  return {monoRef, sansRef, monoDefined: monoRef.includes("JetBrains Mono") && /monospace/.test(monoRef),
    bodyFont: getComputedStyle(document.body).fontFamily, synthetic: synth.length, rows,
    profileNameDisplay: pn ? getComputedStyle(pn).display : "absent"};
}

// Whitelists only the test-only --qa-fault flag; everything else goes on to qa-isolation's read-only checks.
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
  // Every refusal has passed: from here on the run owns what it writes, starting with its receipt folder.
  const out = fs.mkdtempSync(path.join(os.tmpdir(), "dt-visual-gate-c5-"));
  const injectFault = (stage, mode) => {
    if (fault && fault.stage === stage && fault.mode === mode) throw new Error("QA_FAULT injected at " + stage + " (" + mode + ")");
  };

  const runTag = crypto.randomBytes(5).toString("hex");
  const receipt = {gate: "ws1-c5-companion-gate", viewport: [W, H], started: new Date().toISOString(), modes: {}, teardown: {}};
  const fails = [];
  const pageErrors = [];
  let code = 0, chrome = null, chromeDir = null, cdp = null;
  const servers = [];
  try {
    chromeDir = fs.mkdtempSync(path.join(os.tmpdir(), "dt-visual-gate-c5-chrome-"));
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
    const ready = async () => {
      for (let i = 0; i < 150; i++) {
        try { if (await ev("document.readyState === 'complete' && !!document.querySelector('.nav button[data-view]')")) break; } catch {}
        await sleep(100);
      }
      await sleep(700);
    };

    for (const mode of ["preview", "customer"]) {
      const profile = mode === "preview" ? isolation.createProfile(plan, runTag)
        : {dir: fs.mkdtempSync(path.join(os.tmpdir(), "bava-tokenplan-new-test-customer-qa-c5-" + runTag + "-")), owned: true};
      profile.name = path.basename(profile.dir);
      // Registered at once, so a throw in seeding, port allocation or start-up still removes it in teardown.
      const entry = {mode, server: null, profile};
      servers.push(entry);
      console.log("PROFILE_CREATED mode=" + mode + " dir=" + profile.dir);
      seedTask(profile.dir, runTag);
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
      console.log("ISOLATION mode=" + mode + " port=" + origin.port + " profile=" + profile.dir);
      const m = receipt.modes[mode] = {port: Number(origin.port), combos: []};

      for (const scheme of SCHEMES) {
        await cdp.send("Emulation.setEmulatedMedia", {features: [{name: "prefers-color-scheme", value: scheme},
          {name: "prefers-reduced-motion", value: "reduce"}]}, sid);
        await cdp.send("Emulation.setDeviceMetricsOverride", {width: W, height: H, deviceScaleFactor: 1, mobile: false}, sid);
        await cdp.send("Page.navigate", {url: origin.href}, sid);
        await ready();
        const tag = mode + " " + scheme + " " + W + "x" + H;
        const combo = {scheme, ctas: [], type: null};
        for (const [view, sectionId, id] of CTAS) {
          const c = await call(pageCta, view, sectionId, id);
          combo.ctas.push(c);
          if (c.error) fails.push("CTA " + tag + " " + view + " " + c.error + " " + JSON.stringify(c));
          else if (c.failed.length) fails.push("CTA " + tag + " " + view + " failed " + c.failed.join(",") + " " + JSON.stringify(c));
          else if (c.scrollY !== 0 || c.innerHeight !== H || !(c.top >= 0 && c.bottom <= H)) {
            fails.push("CTA " + tag + " " + view + " below the fold " + JSON.stringify(c));
          }
        }
        combo.type = await call(pageType, MONO, TABULAR, TABULAR_OPTIONAL);
        const t = combo.type;
        if (!t.monoDefined) fails.push("MONO " + tag + " --font-mono resolves to " + t.monoRef);
        if (t.bodyFont !== t.sansRef) fails.push("SANS " + tag + " body font " + t.bodyFont);
        for (const r of t.rows) if (!r.ok) fails.push((r.kind === "mono" ? "MONO " : "TABULAR ") + tag + " " + JSON.stringify(r));
        if (t.profileNameDisplay !== "none" && t.profileNameDisplay !== "absent") fails.push("profile-name visible " + tag);
        m.combos.push(combo);
        console.log("COMBO " + tag + " | " + combo.ctas.map(c => c.view + " " + c.found + " via=" + c.via + " top=" + c.top +
          " bottom=" + c.bottom + " scrollY=" + c.scrollY).join("; ") + " | type " + t.rows.map(r => r.sel + "=" +
          (r.present ? (r.ok ? "ok" : "BAD:" + r.sample) : "absent")).join(" ") + " | synthetic " + t.synthetic +
          " | #profile-name " + t.profileNameDisplay);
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
