#!/usr/bin/env node
"use strict";
// C-4 companion gate (WS1 P1): V-05 / F-10 primary-CTA count in preview AND customer mode, FL-C2 dialog frame,
// footer, Escape and focus return, FA-9 pre-flight fact sheet, F-03 .button.danger separation, #profile-name hidden.
// It starts its own throwaway servers through qa-isolation.cjs (port refusal, profile, teardown) and never targets
// an existing server. qa-isolation.cjs, visual-gate.cjs and verify-workbench.cjs are not modified.
// Usage: node tests/workbench/visual-gate-c4.cjs
// It takes no options. The receipt goes to a run-owned temp folder (os.tmpdir()/dt-visual-gate-c4-*/gate-result.json),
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
const VIEWPORTS = [[1366, 900], [390, 844]];
const SCHEMES = ["light", "dark"];
const DIALOGS = ["workspace-task-ordinary-chain-confirm", "workspace-task-provider-confirm", "cloud-consent-dialog", "model-access-dialog"];
const PREFLIGHT = DIALOGS.slice(0, 3);
const DT_LABELS = ["调用账户", "模型与用途", "外发数据范围", "本机文件与计费"];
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
  fs.writeFileSync(path.join(dir, "task.json"), JSON.stringify({id, kind: "transcription", title: "QA c4 task " + runTag,
    site: "CN", status: "ready", message: "", source: {kind: "local_media", file: "input.wav", language: "zh",
      sha256: "0".repeat(64), media_uploaded: false}, result: {}, created_at: now, updated_at: now,
    request_id: "qa-visual-gate-c4-" + runTag, request_hash: "0".repeat(64), local_files: {}}), {flag: "wx"});
}

// ---------------- page-side probes (stringified, run inside the workbench page) ----------------
function pageHelpers() {
  window.__c4 = {
    vis(e) {
      if (!e || !e.getClientRects().length) return false;
      const s = getComputedStyle(e);
      return s.visibility !== "hidden" && s.display !== "none" && Number(s.opacity) !== 0 && !e.closest("[hidden],[inert]");
    },
    enabled: e => !e.disabled && e.getAttribute("aria-disabled") !== "true",
    colour(v) {
      const p = document.createElement("div");
      p.style.color = v;
      document.body.append(p);
      const c = getComputedStyle(p).color;
      p.remove();
      return c;
    },
  };
  return true;
}

async function pageViews() {
  const {vis, enabled} = window.__c4;
  const out = [];
  for (const b of [...document.querySelectorAll(".nav button[data-view]")]) {
    b.click();
    await new Promise(r => setTimeout(r, 350));
    const prim = [...document.querySelectorAll(".button.primary")].filter(e => !e.closest("dialog") && vis(e) && enabled(e));
    out.push({view: b.dataset.view, primaries: prim.length, which: prim.map(e => "#" + (e.id || "") + ":" + e.textContent.trim().slice(0, 10))});
  }
  return out;
}

function pageOpenDialog(id) {
  const {vis} = window.__c4;
  const d = document.getElementById(id);
  if (!d) return {missing: true};
  const opener = [...document.querySelectorAll("button")].find(b => vis(b) && !b.closest("dialog") && !b.disabled);
  opener.setAttribute("data-c4-opener", "");
  opener.focus();
  let via = "showDialog";
  if (id === "cloud-consent-dialog" && typeof confirmCloudAction === "function") {
    via = "confirmCloudAction";
    confirmCloudAction({revision: "qa-c4", base_url: "http://127.0.0.1:9/qa", model: "qa-model"}, "test").catch(() => {});
  } else if (typeof showDialog === "function") showDialog(d);
  else { via = "showModal"; d.showModal(); }
  return {open: d.open, via, opener: (opener.id ? "#" + opener.id : opener.textContent.trim().slice(0, 12))};
}

function pageMeasureDialog(id, preflight, labels) {
  const {vis, enabled, colour} = window.__c4;
  const d = document.getElementById(id);
  const s = getComputedStyle(d);
  const r = d.getBoundingClientRect();
  const expectW = Math.min(520, innerWidth - 32);
  const frame = {width: parseFloat(s.width), expectW, radius: s.borderTopLeftRadius, padding: s.paddingTop + " " + s.paddingRight,
    border: s.borderTopWidth + " " + s.borderTopStyle, borderColour: s.borderTopColor, subtle: colour("var(--border-subtle)"),
    bg: s.backgroundColor, surface: colour("var(--surface)"), overflowX: Math.max(0, Math.round(r.right - innerWidth), Math.round(-r.left))};
  frame.ok = Math.abs(frame.width - expectW) <= 1 && frame.radius === "12px" && frame.padding === "24px 24px" &&
    frame.border === "1px solid" && frame.borderColour === frame.subtle && frame.bg === frame.surface && frame.overflowX === 0;
  const fa = d.querySelector(":scope .dialog-actions");
  const btns = fa ? [...fa.querySelectorAll("button")].filter(vis) : [];
  const first = btns[0], last = btns[btns.length - 1];
  const fs = fa ? getComputedStyle(fa) : {};
  const footer = {present: !!fa, buttons: btns.length, justify: fs.justifyContent, gap: fs.columnGap,
    leftOutlineAutofocus: !!first && first.classList.contains("outline") && first.hasAttribute("autofocus"),
    rightPrimary: !!last && last !== first && last.classList.contains("primary"),
    leftBeforeRight: !!first && !!last && first.getBoundingClientRect().left < last.getBoundingClientRect().left,
    heights: btns.map(b => Math.round(b.getBoundingClientRect().height)),
    focusedInDialog: d.contains(document.activeElement), focusedIsLeft: document.activeElement === first};
  footer.ok = footer.present && /(^|-)end$/.test(footer.justify) && footer.gap === "8px" && footer.leftOutlineAutofocus &&
    footer.rightPrimary && footer.leftBeforeRight && footer.heights.every(h => h >= 44) && footer.focusedIsLeft;
  const primaries = [...d.querySelectorAll(".button.primary")].filter(e => vis(e) && enabled(e)).length;
  const described = (d.getAttribute("aria-describedby") || "").split(/\s+/).filter(Boolean);
  const res = {frame, footer, primaries, describedResolve: described.every(x => document.getElementById(x))};
  if (preflight) {
    const dl = d.querySelector("dl.dialog-facts");
    const dts = dl ? [...dl.children].filter(x => x.tagName === "DT").map(x => x.textContent.trim()) : [];
    const dds = dl ? [...dl.children].filter(x => x.tagName === "DD") : [];
    res.facts = {rows: dts.length, dts, labelsExact: JSON.stringify(dts) === JSON.stringify(labels),
      ddIds: dds.map(x => x.id), describedMatches: JSON.stringify(described) === JSON.stringify(dds.map(x => x.id)),
      bgInset: dl ? getComputedStyle(dl).backgroundColor === colour("var(--bg-inset)") : false,
      populated: dds.map(x => x.textContent.trim().length > 0)};
    res.facts.ok = res.facts.rows === 4 && res.facts.labelsExact && res.facts.describedMatches && res.facts.bgInset &&
      res.describedResolve;
  }
  return res;
}

function pageAfterEscape(id) {
  const d = document.getElementById(id);
  const opener = document.querySelector("[data-c4-opener]");
  const back = document.activeElement === opener;
  opener?.removeAttribute("data-c4-opener");
  if (d.open) d.close();
  return {closedByEscape: !d.open, focusReturned: back, active: document.activeElement?.id || document.activeElement?.tagName};
}

function pageDanger() {
  const {vis} = window.__c4;
  const sels = ["#workspace-clear-product", "[data-model-remove]", "#mc-customer-disconnect", '[data-v2-action="close"]', '[data-v2-action="remove"]'];
  const rows = [];
  for (const sel of sels) for (const e of document.querySelectorAll(sel)) {
    const s = getComputedStyle(e);
    const p = getComputedStyle(e.parentElement);
    const sib = [...e.parentElement.children].filter(x => x !== e && x.matches("button, .button"));
    let nearest = null;
    if (vis(e)) for (const x of sib.filter(vis)) {
      const a = e.getBoundingClientRect(), b = x.getBoundingClientRect();
      const dx = Math.max(b.left - a.right, a.left - b.right, 0), dy = Math.max(b.top - a.bottom, a.top - b.bottom, 0);
      const g = Math.max(dx, dy);
      nearest = nearest === null ? g : Math.min(nearest, g);
    }
    const gap = Math.min(parseFloat(p.columnGap) || 0, parseFloat(p.rowGap) || 0);
    rows.push({sel, rendered: vis(e), danger: e.classList.contains("danger"), margin: s.margin,
      contextGap: sib.length ? gap : null, nearest, height: vis(e) ? Math.round(e.getBoundingClientRect().height) : null});
  }
  // Synthetic mirrors for account-card action bars that need saved accounts to render.
  const mirrors = [];
  for (const cls of ["ws-actions", "model-access-actions"]) {
    const wrap = document.createElement("div");
    wrap.className = cls;
    wrap.innerHTML = '<button type="button" class="button primary">QA</button><button type="button" class="button danger">QA</button>';
    document.querySelector("main, body").append(wrap);
    const [pb, db] = wrap.children;
    const a = pb.getBoundingClientRect(), b = db.getBoundingClientRect();
    mirrors.push({cls, gap: Math.round(Math.max(b.left - a.right, b.top - a.bottom)), margin: getComputedStyle(db).margin,
      height: Math.round(b.height)});
    wrap.remove();
  }
  const pn = document.getElementById("profile-name");
  return {rows, mirrors, profileNameDisplay: pn ? getComputedStyle(pn).display : "absent"};
}

async function pageSource() {
  const html = await (await fetch("/")).text();
  const doc = new DOMParser().parseFromString(html, "text/html");
  const md = doc.getElementById("model-access-dialog");
  const prov = doc.getElementById("model-access-provider");
  const next = doc.getElementById("model-access-next");
  const js = await (await fetch("/workspace-design.js")).text().catch(() => "");
  const fill = ["workspace-task-ordinary-chain-account", "workspace-task-ordinary-chain-target", "workspace-task-ordinary-chain-scope",
    "workspace-task-ordinary-chain-cost", "workspace-task-provider-confirm-account", "workspace-task-provider-confirm-model",
    "workspace-task-provider-confirm-details", "workspace-task-provider-confirm-charges"]
    .map(id => ({id, filled: js.includes('el("' + id + '").textContent =')}));
  return {providerTag: prov?.tagName, providerText: prov?.textContent.trim(), selects: md ? md.querySelectorAll("select").length : -1,
    nextText: next?.textContent.trim(), dangerInJs: (js.match(/"button danger"/g) || []).length, fill};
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
  const out = fs.mkdtempSync(path.join(os.tmpdir(), "dt-visual-gate-c4-"));
  const injectFault = (stage, mode) => {
    if (fault && fault.stage === stage && fault.mode === mode) throw new Error("QA_FAULT injected at " + stage + " (" + mode + ")");
  };

  const runTag = crypto.randomBytes(5).toString("hex");
  const receipt = {gate: "ws1-c4-companion-gate", started: new Date().toISOString(), modes: {}, teardown: {}};
  const fails = [];
  const pageErrors = [];
  let code = 0, chrome = null, chromeDir = null, cdp = null;
  const servers = [];
  try {
    chromeDir = fs.mkdtempSync(path.join(os.tmpdir(), "dt-visual-gate-c4-chrome-"));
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
      await call(pageHelpers);
    };
    const key = async type => cdp.send("Input.dispatchKeyEvent", {type, key: "Escape", code: "Escape",
      windowsVirtualKeyCode: 27, nativeVirtualKeyCode: 27}, sid);

    for (const mode of ["preview", "customer"]) {
      const profile = mode === "preview" ? isolation.createProfile(plan, runTag)
        : {dir: fs.mkdtempSync(path.join(os.tmpdir(), "bava-tokenplan-new-test-customer-qa-c4-" + runTag + "-")), owned: true};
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
      const server = entry.server;
      origin = await server.ready;
      const session = await isolation.getJson(origin, "/api/session");
      const flag = mode === "preview" ? session.model_workspace_preview : session.model_workspace_customer;
      if (session.profile !== profile.name || flag !== true) throw new Error(mode + " server is not on its throwaway profile / mode");
      console.log("ISOLATION mode=" + mode + " port=" + origin.port + " profile=" + profile.dir);
      const m = receipt.modes[mode] = {port: Number(origin.port), combos: []};

      for (const scheme of SCHEMES) for (const [w, h] of VIEWPORTS) {
        await cdp.send("Emulation.setEmulatedMedia", {features: [{name: "prefers-color-scheme", value: scheme},
          {name: "prefers-reduced-motion", value: "reduce"}]}, sid);
        await cdp.send("Emulation.setDeviceMetricsOverride", {width: w, height: h, deviceScaleFactor: 1, mobile: w <= 480}, sid);
        await cdp.send("Page.navigate", {url: origin.href}, sid);
        await ready();
        const tag = mode + " " + scheme + " " + w;
        const combo = {scheme, w, views: await call(pageViews), dialogs: {}, danger: await call(pageDanger)};
        for (const v of combo.views) if (v.primaries > 1) fails.push("V-05 " + tag + " view " + v.view + " primaries=" + v.primaries + " " + v.which.join(","));
        for (const id of DIALOGS) {
          const open = await call(pageOpenDialog, id);
          if (!open.open) { fails.push("FL-C2 " + tag + " #" + id + " did not open"); continue; }
          await sleep(150);
          const meas = await call(pageMeasureDialog, id, PREFLIGHT.includes(id), DT_LABELS);
          await key("keyDown"); await key("keyUp"); await sleep(250);
          const after = await call(pageAfterEscape, id);
          combo.dialogs[id] = {open, meas, after};
          if (meas.primaries > 1) fails.push("V-05 " + tag + " #" + id + " primaries=" + meas.primaries);
          if (!meas.frame.ok) fails.push("FL-C2 frame " + tag + " #" + id + " " + JSON.stringify(meas.frame));
          if (!meas.footer.ok) fails.push("FL-C2 footer " + tag + " #" + id + " " + JSON.stringify(meas.footer));
          if (scheme === "dark" && /^rgb\(255, 255, 255\)$/.test(meas.frame.bg)) fails.push("FL-C2 white dialog in dark " + tag + " #" + id);
          if (!after.closedByEscape) fails.push("FL-C2 Escape did not close " + tag + " #" + id);
          if (!after.focusReturned) fails.push("FL-C2 focus not returned " + tag + " #" + id + " active=" + after.active + " via=" + open.via);
          if (meas.facts && !meas.facts.ok) fails.push("FA-9 " + tag + " #" + id + " " + JSON.stringify(meas.facts));
          if (id === "cloud-consent-dialog" && open.via === "confirmCloudAction" && !meas.facts.populated.every(Boolean)) fails.push("FA-9 cloud dd empty " + tag);
          if (!meas.describedResolve) fails.push("FA-9 aria-describedby unresolved " + tag + " #" + id);
        }
        for (const r of combo.danger.rows) {
          if (!r.danger) fails.push("F-03 " + tag + " " + r.sel + " not .danger");
          if (r.margin !== "0px") fails.push("F-03 " + tag + " " + r.sel + " margin " + r.margin);
          if (r.contextGap !== null && r.contextGap < 12) fails.push("F-03 " + tag + " " + r.sel + " context gap " + r.contextGap);
          if (r.nearest !== null && r.nearest < 12) fails.push("F-03 " + tag + " " + r.sel + " nearest " + r.nearest);
          if (r.rendered && r.height < 44) fails.push("F-03 " + tag + " " + r.sel + " height " + r.height);
        }
        for (const x of combo.danger.mirrors) if (x.gap < 12 || x.margin !== "0px" || x.height < 44) fails.push("F-03 mirror " + tag + " " + JSON.stringify(x));
        if (combo.danger.profileNameDisplay !== "none" && combo.danger.profileNameDisplay !== "absent") fails.push("profile-name visible " + tag);
        m.combos.push(combo);
        const vc = combo.views.map(v => v.view + "=" + v.primaries).join(" ");
        const dc = Object.entries(combo.dialogs).map(([k, v]) => k.replace(/^workspace-task-/, "") + "=" + v.meas.primaries +
          (v.after.focusReturned ? "/focus" : "/NOFOCUS") + "/" + v.open.via).join(" ");
        console.log("COMBO " + tag + " views[" + combo.views.length + "] " + vc + " | dialogs " + dc +
          " | danger " + combo.danger.rows.map(r => r.sel + (r.rendered ? "" : "(hidden)") + " m=" + r.margin + " g=" + r.contextGap + " n=" + r.nearest).join("; ") +
          " | mirrors " + combo.danger.mirrors.map(x => x.cls + " gap=" + x.gap + " h=" + x.height).join(" ") + " | #profile-name " + combo.danger.profileNameDisplay);
      }
      m.source = await call(pageSource);
      const src = m.source;
      console.log("SOURCE " + mode + " " + JSON.stringify(src));
      if (src.providerTag !== "STRONG" || src.providerText !== "阿里云百炼 · Token Plan" || src.selects !== 0) fails.push("FL-C2 model-access provider " + mode);
      if (src.nextText !== "回到工作台") fails.push("FL-C2 #model-access-next default text " + mode);
      if (src.dangerInJs < 3) fails.push("F-03 workspace-design.js danger class count " + src.dangerInJs);
      for (const f of src.fill) if (!f.filled) fails.push("FA-9 no JS fill for #" + f.id);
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
