#!/usr/bin/env node
"use strict";
// C-7 companion gate (WS1 P2, AD-C6 / F-15 / FA-5, proposal a.5 / a.6 §1 / a.8): preview AND customer mode, Light and Dark
// (html[data-theme] + prefers-color-scheme), at 1366x768 (plus 881 / 880 / 680 px for the tile-icon mobile rule):
//  V-10 SVG icon sprite: <svg class="icon-sprite"> display:none 0x0 with the 8 symbols (viewBox 0 0 24 24, currentColor,
//       round caps/joins), 0 xlink / external refs, 0 icon network requests; all 13 icon containers hold one
//       <svg aria-hidden="true" focusable="false"><use href="#icon-..."/></svg> that resolves and renders (13/13 checked visible: 12 on Home + the poster-view .preview-icon); nav 16px / 1.75,
//       tile 44x44 radius 7px on --bg-surface with glyph contrast >= 3:1 and inner svg 28px / 1.6 (hidden <= 880px, pre-existing workspace-design.css rule),
//       preview svg 1.6; 0 legacy ::before/::after border/skew icons.
//  V-07 motion budget: 6 tokens + 3 legacy aliases, 0 layout-geometry transitions, 0 transition:all, animated properties
//       only {opacity, transform, color, background-color, border-color}; textarea transition none; the two one-shot
//       entrance keyframes run <= 200ms.
//  V-08 reduced motion, checked twice and independently: real CDP Emulation.setEmulatedMedia(prefers-reduced-motion:
//       reduce) and the html[data-motion="reduced"] hook: duration tokens 0ms, --motion-out still an easing, controls /
//       dialog[open] / section reveal / .notice transition+animation 0s, scroll-behavior auto, :active transform none
//       (forced with CDP CSS.forcePseudoState), :focus-visible outline, aria-busy cursor:progress and notice colours intact.
// Servers run on throwaway profiles through qa-isolation.cjs (port refusal, profile, teardown); 8788 is never targeted.
// qa-isolation.cjs, visual-gate*.cjs (C-1..C-6), verify-workbench.cjs and the web files are not modified.
// Usage: node tests/workbench/visual-gate-c7.cjs   (no options; receipt: os.tmpdir()/dt-visual-gate-c7-*/gate-result.json)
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
const isolation = require("./qa-isolation.cjs");

const CHROME = process.env.DT_QA_CHROME || "C:/Program Files/Google/Chrome/Application/chrome.exe";
const W = 1366, H = 768;
const SCHEMES = ["light", "dark"];
const SYMBOLS = ["icon-home", "icon-image", "icon-video", "icon-time", "icon-tools", "icon-link", "icon-setup", "icon-folder"];
const ICON_CONTAINERS = 13;
const TOKENS = {"--motion-press": [70, 90, 80], "--motion-fast": [115, 130, 120], "--motion-state": [140, 160, 150], "--motion-overlay": [0, 200, 180]};
const ALIASES = {"--motion-feedback": "--motion-fast", "--motion-enter": "--motion-state"};
const ALLOWED = ["opacity", "transform", "color", "background-color", "border-color"];
const GEOMETRY = ["width", "height", "top", "left", "right", "bottom", "margin", "padding", "inset"];
const ENTRANCE = ["workspace-feedback-in", "workspace-dialog-in"];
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

// ---------------- page-side probes (stringified, run inside the workbench page) ----------------
async function pageHome() {
  const nav = document.querySelector('.nav button[data-view="home"]');
  if (nav) { nav.click(); await new Promise(r => setTimeout(r, 600)); }
  return {home: !!nav};
}

// The 13th container (.preview-icon in #preview-empty) is hidden on Home: open the poster view, measure it, return Home.
async function pagePosterIcon() {
  const vis = e => !!e && !!e.getClientRects().length && getComputedStyle(e).display !== "none" &&
    getComputedStyle(e).visibility !== "hidden" && !e.closest("[hidden]:not(svg)");
  const nav = document.querySelector('.nav button[data-view="poster"]');
  if (!nav) return {nav: false};
  nav.click(); await new Promise(r => setTimeout(r, 600));
  const c = document.querySelector("#preview-empty .preview-icon");
  const svg = c && c.querySelector("svg"), use = svg && svg.querySelector("use");
  const out = {nav: true, view: !!document.querySelector("#poster-view:not([hidden])"), emptyVisible: vis(document.getElementById("preview-empty")),
    visible: vis(c), href: use ? use.getAttribute("href") : null};
  if (svg) { const r = svg.getBoundingClientRect(); out.svg = {w: Math.round(r.width * 100) / 100, h: Math.round(r.height * 100) / 100, stroke: Math.round(parseFloat(getComputedStyle(svg).strokeWidth) * 100) / 100}; }
  try { const bb = use.getBBox(); out.bbox = {w: Math.round(bb.width * 10) / 10, h: Math.round(bb.height * 10) / 10}; } catch { out.bbox = null; }
  const home = document.querySelector('.nav button[data-view="home"]');
  if (home) { home.click(); await new Promise(r => setTimeout(r, 600)); }
  out.backHome = !document.querySelector("#poster-view:not([hidden])");
  return out;
}

function pageIcons(allowed) {
  const vis = e => !!e && !!e.getClientRects().length && getComputedStyle(e).display !== "none" &&
    getComputedStyle(e).visibility !== "hidden" && !e.closest("[hidden]:not(svg)");
  const px = v => Math.round(parseFloat(v) * 100) / 100;
  const rgb = s => (s.match(/[\d.]+/g) || []).slice(0, 3).map(Number);
  const lum = c => { const [r, g, b] = c.map(v => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return Math.round((x + 0.05) / (y + 0.05) * 100) / 100; };
  const sprite = document.querySelector("svg.icon-sprite");
  const out = {sprite: null, symbols: [], containers: [], legacyPseudo: [], legacyRules: [], xlink: 0, externalUse: 0};
  if (sprite) {
    const r = sprite.getBoundingClientRect();
    out.sprite = {display: getComputedStyle(sprite).display, w: r.width, h: r.height};
    for (const id of SYMBOLS_LIST) {
      const s = document.getElementById(id);
      out.symbols.push({id, ok: !!s && s.tagName.toLowerCase() === "symbol" && sprite.contains(s) && s.getAttribute("viewBox") === "0 0 24 24" &&
        s.getAttribute("stroke") === "currentColor" && s.getAttribute("stroke-linecap") === "round" && s.getAttribute("stroke-linejoin") === "round"});
    }
  }
  for (const u of document.querySelectorAll("use")) {
    if (u.hasAttributeNS("http://www.w3.org/1999/xlink", "href") || u.hasAttribute("xlink:href")) out.xlink++;
    if (!(u.getAttribute("href") || "").startsWith("#")) out.externalUse++;
  }
  const surfaceProbe = document.createElement("span");
  surfaceProbe.style.background = "var(--bg-surface)";
  document.body.appendChild(surfaceProbe);
  const surface = getComputedStyle(surfaceProbe).backgroundColor;
  surfaceProbe.remove();
  for (const c of document.querySelectorAll(".nav-icon, .ws-tile-icon, .preview-icon")) {
    const svgs = [...c.children].filter(n => n.tagName.toLowerCase() === "svg");
    const svg = svgs[0], use = svg && svg.querySelector("use");
    const href = use ? use.getAttribute("href") || "" : "";
    const target = href.startsWith("#") ? document.getElementById(href.slice(1)) : null;
    const kind = c.classList.contains("ws-tile-icon") ? "tile" : c.classList.contains("preview-icon") ? "preview" : "nav";
    const visible = vis(c);
    const row = {kind, cls: c.className, visible, svgCount: svgs.length, ariaHidden: svg && svg.getAttribute("aria-hidden"),
      focusable: svg && svg.getAttribute("focusable"), href, resolves: !!target && target.tagName.toLowerCase() === "symbol" && !!sprite && sprite.contains(target)};
    if (svg) {
      const cs = getComputedStyle(svg), r = svg.getBoundingClientRect();
      row.svg = {w: Math.round(r.width * 100) / 100, h: Math.round(r.height * 100) / 100, cssW: cs.width, stroke: px(cs.strokeWidth)};
      try { const bb = use.getBBox(); row.bbox = {w: Math.round(bb.width * 10) / 10, h: Math.round(bb.height * 10) / 10}; } catch { row.bbox = null; }
    }
    if (kind === "tile") {
      const cs = getComputedStyle(c), r = c.getBoundingClientRect();
      row.tile = {w: r.width, h: r.height, radius: cs.borderTopLeftRadius, bg: cs.backgroundColor, surface, color: cs.color,
        contrast: ratio(rgb(cs.color), rgb(cs.backgroundColor))};
    }
    for (const pseudo of ["::before", "::after"]) {
      const ps = getComputedStyle(c, pseudo);
      const content = ps.content;
      const border = ["Top", "Right", "Bottom", "Left"].some(s => parseFloat(ps["border" + s + "Width"]) > 0 && ps["border" + s + "Style"] !== "none");
      if (content && content !== "none" && content !== "normal" && (border || ps.transform !== "none")) out.legacyPseudo.push(c.className + pseudo);
    }
    out.containers.push(row);
  }
  const walk = rules => { for (const r of rules) {
    if (r.cssRules && !(r instanceof CSSKeyframesRule)) walk(r.cssRules);
    if (r instanceof CSSStyleRule && /-icon\b[^,]*::?(before|after)/.test(r.selectorText)) {
      const s = r.style;
      if (s.border || s.borderTop || s.borderRight || s.borderBottom || s.borderLeft || s.borderWidth || s.transform) out.legacyRules.push(r.selectorText);
    }
  } };
  for (const sh of document.styleSheets) { try { walk(sh.cssRules); } catch { out.legacyRules.push("unreadable sheet " + sh.href); } }
  out.theme = document.documentElement.getAttribute("data-theme");
  return out;
}

function pageTiles() {
  return [...document.querySelectorAll(".ws-tile-icon")].map(c => {
    const svg = c.querySelector("svg"), r = svg ? svg.getBoundingClientRect() : {width: 0, height: 0};
    return {display: getComputedStyle(c).display, svgW: r.width, svgH: r.height};
  });
}

// Splits a transition shorthand into the property per comma segment; an omitted property means "all".
function transitionProps(text) {
  const EASE = ["ease", "ease-in", "ease-out", "ease-in-out", "linear", "step-start", "step-end", "allow-discrete", "normal", "initial", "inherit", "unset"];
  const segs = [], tokens = [];
  let depth = 0, cur = "", seg = [];
  const flush = () => { if (cur.trim()) seg.push(cur.trim()); cur = ""; };
  for (const ch of String(text)) {
    if (ch === "(") depth++;
    if (ch === ")") depth--;
    if (depth === 0 && ch === ",") { flush(); segs.push(seg); seg = []; continue; }
    if (depth === 0 && /\s/.test(ch)) { flush(); continue; }
    cur += ch;
  }
  flush(); if (seg.length) segs.push(seg);
  for (const s of segs) {
    const prop = s.find(t => !t.includes("(") && !/^-?[\d.]+m?s$/.test(t) && !EASE.includes(t));
    tokens.push(prop || "all");
  }
  return tokens;
}

async function pageMotion(allowed, geometry, entrance) {
  const root = getComputedStyle(document.documentElement);
  const tok = n => root.getPropertyValue(n).trim();
  const out = {tokens: {}, ruleTransitions: [], badRules: [], keyframes: {}, badKeyframes: [], computedBad: [], textarea: [], entrance: {}, longAnimations: []};
  for (const n of ["--motion-press", "--motion-fast", "--motion-state", "--motion-overlay", "--ease-out", "--ease-spring-subtle", "--motion-feedback", "--motion-enter", "--motion-out"]) out.tokens[n] = tok(n);
  const walk = rules => { for (const r of rules) {
    if (r instanceof CSSKeyframesRule) {
      const props = new Set();
      for (const k of r.cssRules) for (let i = 0; i < k.style.length; i++) props.add(k.style[i]);
      out.keyframes[r.name] = [...props];
      if ([...props].some(p => !allowed.includes(p))) out.badKeyframes.push(r.name + ":" + [...props].join("|"));
      continue;
    }
    if (r.cssRules) walk(r.cssRules);
    if (!(r instanceof CSSStyleRule)) continue;
    const longhand = r.style.transitionProperty, short = r.style.getPropertyValue("transition");
    if (!longhand && !short) continue;
    const props = longhand ? longhand.split(",").map(s => s.trim()) : transitionPropsFn(short);
    out.ruleTransitions.push({sel: r.selectorText, props});
    const bad = props.filter(p => p !== "none" && (p === "all" || !allowed.includes(p) || geometry.some(g => p === g || p.startsWith(g + "-"))));
    if (bad.length) out.badRules.push(r.selectorText + " -> " + bad.join("|"));
  } };
  for (const sh of document.styleSheets) { try { walk(sh.cssRules); } catch { out.badRules.push("unreadable sheet " + sh.href); } }
  for (const el of document.querySelectorAll("*")) {
    const cs = getComputedStyle(el);
    const props = cs.transitionProperty.split(",").map(s => s.trim()), durs = cs.transitionDuration.split(",").map(s => parseFloat(s));
    props.forEach((p, i) => { if (durs[i % durs.length] > 0 && p !== "none" && (p === "all" || !allowed.includes(p))) out.computedBad.push((el.id || el.tagName.toLowerCase() + "." + el.className) + ":" + p); });
    if (cs.animationName !== "none") {
      const names = cs.animationName.split(","), ad = cs.animationDuration.split(",").map(s => parseFloat(s) * 1000), it = cs.animationIterationCount.split(",");
      names.forEach((n, i) => { if (it[i % it.length].trim() !== "infinite" && ad[i % ad.length] > 200) out.longAnimations.push(n.trim() + "=" + ad[i % ad.length] + "ms"); });
    }
  }
  out.textarea = [...document.querySelectorAll("textarea")].map(t => ({id: t.id, prop: getComputedStyle(t).transitionProperty, dur: getComputedStyle(t).transitionDuration}));
  out.entrance = await entranceProbe();
  return out;
}

// Opens a throwaway non-modal <dialog> and a status / alert .notice (live DOM only) and reads their computed motion.
async function entranceProbe() {
  const read = el => { const cs = getComputedStyle(el); return {name: cs.animationName, dur: cs.animationDuration, tdur: cs.transitionDuration, color: cs.color, bg: cs.backgroundColor, border: cs.borderTopColor}; };
  const d = document.createElement("dialog"); d.id = "qa-c7-dialog"; d.textContent = "qa";
  document.body.appendChild(d); d.show();
  const dialog = read(d); d.close(); d.remove();
  const notices = {};
  for (const role of ["status", "alert"]) {
    const n = document.createElement("div"); n.className = "notice"; n.setAttribute("role", role); n.textContent = "qa " + role;
    (document.querySelector(".content > section:not([hidden])") || document.body).appendChild(n);
    notices[role] = read(n); n.remove();
  }
  const reveal = document.querySelector(".content > section:not([hidden]) > :is(.ws-intro,.ws-product-header)");
  return {dialog, notices, reveal: reveal ? read(reveal) : null};
}

async function pageReduced() {
  const root = getComputedStyle(document.documentElement);
  const tokens = {};
  for (const n of ["--motion-press", "--motion-fast", "--motion-state", "--motion-overlay", "--motion-feedback", "--motion-enter", "--motion-out"]) tokens[n] = root.getPropertyValue(n).trim();
  const zero = s => s.split(",").every(v => parseFloat(v) === 0);
  // Base controls plus every element that any stylesheet rule gives a non-none transition, so no transitioned element is missed.
  const sels = new Set([".button", ".nav button", ".text-button", ".preview-seg", "input", "select", "textarea"]);
  const walk = rules => { for (const r of rules) {
    if (r instanceof CSSKeyframesRule) continue;
    if (r.cssRules) walk(r.cssRules);
    if (r instanceof CSSStyleRule) { const t = (r.style.transitionProperty || r.style.getPropertyValue("transition")).trim(); if (t && !/^none\b/.test(t)) sels.add(r.selectorText); }
  } };
  for (const sh of document.styleSheets) { try { walk(sh.cssRules); } catch {} }
  const controls = [...new Set([...sels].flatMap(s => { try { return [...document.querySelectorAll(s)]; } catch { return []; } }))];
  const offenders = controls.filter(el => { const cs = getComputedStyle(el); return !zero(cs.transitionDuration) || !zero(cs.animationDuration); })
    .map(el => (el.id || el.tagName.toLowerCase()) + " t=" + getComputedStyle(el).transitionDuration + " a=" + getComputedStyle(el).animationDuration);
  const nav = document.querySelector(".nav button");
  nav.setAttribute("aria-busy", "true");
  const busy = getComputedStyle(nav).cursor;
  nav.removeAttribute("aria-busy");
  return {tokens, controls: controls.length, offenders, scroll: root.scrollBehavior, busy, entrance: await entranceProbe(),
    motionAttr: document.documentElement.getAttribute("data-motion"), reduceMedia: matchMedia("(prefers-reduced-motion: reduce)").matches};
}

const FAULT_STAGES = ["seed", "port", "start"];
const FAULT_MODES = ["preview", "customer"];
function parseGateArgs(argv) {
  const rest = [];
  let fault = null;
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === "--qa-fault") {
      const parts = typeof argv[i + 1] === "string" ? argv[i + 1].split(":") : [];
      if (fault || parts.length !== 2 || !FAULT_STAGES.includes(parts[0]) || !FAULT_MODES.includes(parts[1])) {
        throw new isolation.IsolationRefused("bad_args", "--qa-fault needs exactly one value <seed|port|start>:<preview|customer>.");
      }
      fault = {stage: parts[0], mode: parts[1]};
      i++;
    } else rest.push(argv[i]);
  }
  return {rest, fault};
}

const ms = v => /^-?[\d.]+ms$/.test(v) ? parseFloat(v) : /^-?[\d.]+s$/.test(v) ? parseFloat(v) * 1000 : NaN;

function judgeIcons(d, tag, net, fails) {
  const f = m => fails.push("V-10 " + tag + " " + m);
  if (!d.sprite || d.sprite.display !== "none" || d.sprite.w !== 0 || d.sprite.h !== 0) f("sprite not display:none 0x0 " + JSON.stringify(d.sprite));
  const badSym = d.symbols.filter(s => !s.ok).map(s => s.id);
  if (d.symbols.length !== SYMBOLS.length || badSym.length) f("symbols invalid " + JSON.stringify(badSym));
  if (d.xlink || d.externalUse) f("xlink=" + d.xlink + " externalUse=" + d.externalUse);
  if (net.iconRequests.length || net.blocked) f("network icon=" + JSON.stringify(net.iconRequests) + " blockedExternal=" + net.blocked);
  if (d.containers.length !== ICON_CONTAINERS) f("icon containers " + d.containers.length + " != " + ICON_CONTAINERS);
  for (const c of d.containers) {
    const bad = [];
    if (c.svgCount !== 1 || c.ariaHidden !== "true" || c.focusable !== "false" || !/^#icon-/.test(c.href) || !c.resolves) bad.push("markup");
    if (c.visible && (!c.svg || !(c.svg.w > 0 && c.svg.h > 0) || !c.bbox || !(c.bbox.w > 0 && c.bbox.h > 0))) bad.push("not rendered");
    if (c.kind === "nav" && c.svg && (c.svg.cssW !== "16px" || c.svg.stroke !== 1.75)) bad.push("nav svg " + c.svg.cssW + "/" + c.svg.stroke);
    if (c.kind === "preview" && c.svg && c.svg.stroke !== 1.6) bad.push("preview stroke " + c.svg.stroke);
    if (c.kind === "tile") {
      const t = c.tile;
      if (!c.visible) bad.push("tile hidden at " + W + "px");
      else if (t.w !== 44 || t.h !== 44 || t.radius !== "7px" || t.bg !== t.surface || !(t.contrast >= 3) || c.svg.w !== 28 || c.svg.h !== 28 || c.svg.stroke !== 1.6) bad.push("tile " + JSON.stringify({t, svg: c.svg}));
    }
    if (bad.length) f(c.cls + " " + bad.join(",") + " " + JSON.stringify(c));
  }
  const navVisible = d.containers.filter(c => c.kind === "nav" && c.visible).length;
  if (navVisible < 7) f("only " + navVisible + " nav icons visible at " + W + "px");
  if (d.legacyPseudo.length || d.legacyRules.length) f("legacy pseudo icons " + JSON.stringify([...d.legacyPseudo, ...d.legacyRules]));
}

// Returns how many of the 13 containers were checked visible (Home visible + the poster-view .preview-icon).
function judgePoster(p, icons, tag, fails) {
  const f = m => fails.push("V-10 " + tag + " " + m);
  if (!p.nav || !p.view || !p.emptyVisible || !p.visible || !p.svg || !(p.svg.w > 0 && p.svg.h > 0) || !p.bbox || !(p.bbox.w > 0 && p.bbox.h > 0) ||
    p.svg.stroke !== 1.6 || !/^#icon-/.test(p.href || "") || !p.backHome) f("poster-view .preview-icon " + JSON.stringify(p));
  const home = icons.containers.filter(c => c.visible).length;
  const previewOnHome = icons.containers.some(c => c.kind === "preview" && c.visible);
  const checked = home + (!previewOnHome && p.visible ? 1 : 0);
  if (checked !== ICON_CONTAINERS) f("icon containers checked visible " + checked + " != " + ICON_CONTAINERS);
  return checked;
}

function judgeMotion(m, tag, fails) {
  const f = x => fails.push("V-07 " + tag + " " + x);
  for (const [n, [lo, hi, want]] of Object.entries(TOKENS)) if (!(ms(m.tokens[n]) >= lo && ms(m.tokens[n]) <= hi) || ms(m.tokens[n]) !== want) f(n + "=" + m.tokens[n]);
  for (const n of ["--ease-out", "--ease-spring-subtle"]) if (!/^cubic-bezier\(/.test(m.tokens[n])) f(n + "=" + m.tokens[n]);
  for (const [a, b] of Object.entries(ALIASES)) if (m.tokens[a] !== m.tokens[b]) f(a + "=" + m.tokens[a] + " != " + b);
  if (m.tokens["--motion-out"] !== m.tokens["--ease-out"]) f("--motion-out=" + m.tokens["--motion-out"] + " != --ease-out");
  if (m.badRules.length) f("rule transitions " + JSON.stringify(m.badRules));
  if (m.badKeyframes.length) f("keyframes " + JSON.stringify(m.badKeyframes));
  if (m.computedBad.length) f("computed transitions " + JSON.stringify(m.computedBad.slice(0, 8)));
  if (m.longAnimations.length) f("one-shot animations > 200ms " + JSON.stringify(m.longAnimations));
  if (!m.textarea.length || m.textarea.some(t => t.prop !== "none" || t.dur !== "0s")) f("textarea " + JSON.stringify(m.textarea));
  for (const k of ENTRANCE) if (!m.keyframes[k]) f("keyframes " + k + " missing");
  const e = m.entrance;
  const chk = (label, x, name) => { if (!x || x.name !== name || !(ms(x.dur) > 0 && ms(x.dur) <= 200)) f(label + " " + JSON.stringify(x)); };
  chk("dialog[open]", e.dialog, "workspace-dialog-in");
  chk("notice[status]", e.notices.status, "workspace-feedback-in");
  chk("notice[alert]", e.notices.alert, "workspace-feedback-in");
  chk("section reveal", e.reveal, "workspace-feedback-in");
}

function judgeReduced(r, base, tag, fails) {
  const f = x => fails.push("V-08 " + tag + " " + x);
  for (const n of ["--motion-press", "--motion-fast", "--motion-state", "--motion-overlay", "--motion-feedback", "--motion-enter"]) if (r.tokens[n] !== "0ms") f(n + "=" + r.tokens[n]);
  if (/ms$/.test(r.tokens["--motion-out"]) || !/^cubic-bezier\(|^ease/.test(r.tokens["--motion-out"])) f("--motion-out not an easing: " + r.tokens["--motion-out"]);
  if (!r.controls || r.offenders.length) f("controls not 0s " + JSON.stringify(r.offenders.slice(0, 8)));
  const e = r.entrance;
  for (const [label, x] of [["dialog[open]", e.dialog], ["notice[status]", e.notices.status], ["notice[alert]", e.notices.alert], ["section reveal", e.reveal]]) {
    if (!x || ms(x.dur) !== 0 || ms(x.tdur) !== 0) f(label + " " + JSON.stringify(x));
  }
  if (r.scroll !== "auto") f("scroll-behavior=" + r.scroll);
  if (r.active !== "none") f(":active transform=" + r.active);
  if (r.busy !== "progress") f("aria-busy cursor=" + r.busy);
  if (!r.focus || r.focus.style === "none" || !(parseFloat(r.focus.width) > 0) || JSON.stringify(r.focus) !== JSON.stringify(base.focus)) f(":focus-visible outline " + JSON.stringify(r.focus) + " base " + JSON.stringify(base.focus));
  for (const role of ["status", "alert"]) {
    const a = r.entrance.notices[role], b = base.entrance.notices[role];
    if (!a || !b || a.color !== b.color || a.bg !== b.bg || a.border !== b.border) f("notice[" + role + "] colours changed " + JSON.stringify({a, b}));
  }
}

function judgeBaseline(b, tag, fails) {
  const f = x => fails.push("V-08 " + tag + " baseline " + x);
  if (b.active !== "matrix(1, 0, 0, 1, 0, 1)") f(":active transform (forced) = " + b.active);
  if (b.busy !== "progress") f("aria-busy cursor=" + b.busy);
  if (!b.focus || b.focus.style !== "solid" || b.focus.width !== "3px") f(":focus-visible " + JSON.stringify(b.focus));
  if (b.tokens["--motion-press"] !== "80ms") f("--motion-press=" + b.tokens["--motion-press"]);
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
  const out = fs.mkdtempSync(path.join(os.tmpdir(), "dt-visual-gate-c7-"));
  const injectFault = (stage, mode) => {
    if (fault && fault.stage === stage && fault.mode === mode) throw new Error("QA_FAULT injected at " + stage + " (" + mode + ")");
  };

  const runTag = crypto.randomBytes(5).toString("hex");
  const receipt = {gate: "ws1-c7-companion-gate", viewport: [W, H], started: new Date().toISOString(), modes: {}, teardown: {}};
  const fails = [];
  const pageErrors = [];
  let code = 0, chrome = null, chromeDir = null, cdp = null;
  const servers = [];
  try {
    chromeDir = fs.mkdtempSync(path.join(os.tmpdir(), "dt-visual-gate-c7-chrome-"));
    chrome = await launchChrome(chromeDir, plan.registry);
    cdp = await connect(chrome.url);
    const {targetId} = await cdp.send("Target.createTarget", {url: "about:blank"});
    const {sessionId: sid} = await cdp.send("Target.attachToTarget", {targetId, flatten: true});
    let origin = null;
    const net = {blocked: 0, urls: []};
    cdp.on(msg => {
      if (msg.sessionId !== sid) return;
      if (msg.method === "Runtime.exceptionThrown") pageErrors.push((msg.params.exceptionDetails.exception || {}).description || msg.params.exceptionDetails.text);
      if (msg.method !== "Fetch.requestPaused") return;
      const url = msg.params.request.url;
      const local = url.startsWith("data:") || url.startsWith("blob:") || (origin && new URL(url).origin === origin.origin);
      net.urls.push(url);
      if (local) cdp.send("Fetch.continueRequest", {requestId: msg.params.requestId}, sid).catch(() => {});
      else { net.blocked++; cdp.send("Fetch.failRequest", {requestId: msg.params.requestId, errorReason: "BlockedByClient"}, sid).catch(() => {}); }
    });
    await cdp.send("Fetch.enable", {patterns: [{urlPattern: "*"}]}, sid);
    await cdp.send("Runtime.enable", {}, sid);
    await cdp.send("DOM.enable", {}, sid);
    await cdp.send("CSS.enable", {}, sid);
    const ev = async expression => {
      const r = await cdp.send("Runtime.evaluate", {expression, returnByValue: true, awaitPromise: true}, sid);
      if (r.exceptionDetails) throw new Error("page: " + ((r.exceptionDetails.exception || {}).description || r.exceptionDetails.text));
      return r.result.value;
    };
    const PRELUDE = "const SYMBOLS_LIST=" + JSON.stringify(SYMBOLS) + ";const transitionPropsFn=" + transitionProps.toString() + ";" + entranceProbe.toString() + ";";
    const call = (fn, ...args) => ev("(()=>{" + PRELUDE + "return (" + fn.toString() + ")(" + args.map(a => JSON.stringify(a)).join(",") + ");})()");
    // Forces a pseudo-class on the first .nav button with CDP CSS.forcePseudoState and reads the computed values back.
    const forced = async (classes, read) => {
      const {root} = await cdp.send("DOM.getDocument", {depth: 0}, sid);
      const {nodeId} = await cdp.send("DOM.querySelector", {nodeId: root.nodeId, selector: ".nav button"}, sid);
      if (!nodeId) return null;
      await cdp.send("CSS.forcePseudoState", {nodeId, forcedPseudoClasses: classes}, sid);
      await sleep(300);
      const v = await ev(read);
      await cdp.send("CSS.forcePseudoState", {nodeId, forcedPseudoClasses: []}, sid);
      return v;
    };
    const reducedPass = async () => {
      const r = await call(pageReduced);
      r.active = await forced(["active"], "getComputedStyle(document.querySelector('.nav button')).transform");
      r.focus = await forced(["focus", "focus-visible"], "(()=>{const c=getComputedStyle(document.querySelector('.nav button'));return {style:c.outlineStyle,width:c.outlineWidth,color:c.outlineColor};})()");
      return r;
    };
    const media = async (scheme, reduce) => cdp.send("Emulation.setEmulatedMedia", {features: [{name: "prefers-color-scheme", value: scheme},
      {name: "prefers-reduced-motion", value: reduce ? "reduce" : "no-preference"}]}, sid);
    const ready = async () => {
      for (let i = 0; i < 150; i++) {
        try { if (await ev("document.readyState === 'complete' && !!document.querySelector('.nav button[data-view]')")) break; } catch {}
        await sleep(100);
      }
      await sleep(700);
    };

    for (const mode of ["preview", "customer"]) {
      const profile = mode === "preview" ? isolation.createProfile(plan, runTag)
        : {dir: fs.mkdtempSync(path.join(os.tmpdir(), "bava-tokenplan-new-test-customer-qa-c7-" + runTag + "-")), owned: true};
      profile.name = path.basename(profile.dir);
      // Registered before seeding, so a throw in seeding, port allocation or start-up still removes it in teardown.
      const entry = {mode, server: null, profile};
      servers.push(entry);
      console.log("PROFILE_CREATED mode=" + mode + " dir=" + profile.dir);
      fs.mkdirSync(path.join(profile.dir, "tasks"), {recursive: true});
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
        const tag = mode + " " + scheme;
        await media(scheme, false);
        await cdp.send("Emulation.setDeviceMetricsOverride", {width: W, height: H, deviceScaleFactor: 1, mobile: false}, sid);
        net.urls = []; net.blocked = 0;
        await cdp.send("Page.navigate", {url: origin.href}, sid);
        await ready();
        await ev("document.documentElement.setAttribute('data-theme'," + JSON.stringify(scheme) + "); document.documentElement.removeAttribute('data-motion');");
        await call(pageHome);
        await sleep(400);
        const combo = {scheme};
        combo.icons = await call(pageIcons);
        if (combo.icons.theme !== scheme) fails.push("THEME " + tag + " data-theme=" + combo.icons.theme);
        const iconRequests = net.urls.filter(u => /\.svg(\?|#|$)|icon/i.test(u) && !/\/favicon\.ico$/.test(new URL(u).pathname));
        combo.net = {requests: net.urls.length, blocked: net.blocked, iconRequests};
        judgeIcons(combo.icons, tag, {iconRequests, blocked: net.blocked}, fails);
        combo.poster = await call(pagePosterIcon);
        combo.iconsCheckedVisible = judgePoster(combo.poster, combo.icons, tag, fails);
        await sleep(400);
        combo.motion = await call(pageMotion, ALLOWED, GEOMETRY, ENTRANCE);
        judgeMotion(combo.motion, tag, fails);
        combo.baseline = await reducedPass();
        judgeBaseline(combo.baseline, tag, fails);
        await media(scheme, true);
        await sleep(400);
        combo.media = await reducedPass();
        if (!combo.media.reduceMedia || combo.media.motionAttr !== null) fails.push("V-08 " + tag + " media pass not isolated " + JSON.stringify([combo.media.reduceMedia, combo.media.motionAttr]));
        judgeReduced(combo.media, combo.baseline, tag + " CDP-media", fails);
        await media(scheme, false);
        await ev("document.documentElement.setAttribute('data-motion','reduced')");
        await sleep(400);
        combo.hook = await reducedPass();
        if (combo.hook.reduceMedia || combo.hook.motionAttr !== "reduced") fails.push("V-08 " + tag + " hook pass not isolated " + JSON.stringify([combo.hook.reduceMedia, combo.hook.motionAttr]));
        judgeReduced(combo.hook, combo.baseline, tag + " data-motion-hook", fails);
        await ev("document.documentElement.removeAttribute('data-motion')");
        combo.tiles = {};
        // The pre-existing mobile rule is @media (max-width:880px) { .ws-tile-icon { display:none } } (base 4ac82c3
        // workspace-design.css:107, unchanged by C-7): visible with a 28px glyph at 881px, hidden at 880px and 680px.
        for (const w of [881, 880, 680]) {
          await cdp.send("Emulation.setDeviceMetricsOverride", {width: w, height: 900, deviceScaleFactor: 1, mobile: false}, sid);
          await sleep(400);
          combo.tiles[w] = await call(pageTiles);
        }
        await cdp.send("Emulation.setDeviceMetricsOverride", {width: W, height: H, deviceScaleFactor: 1, mobile: false}, sid);
        if (!combo.tiles[881].length || combo.tiles[881].some(t => t.display === "none" || t.svgW !== 28 || t.svgH !== 28)) fails.push("V-10 " + tag + " tile at 881px " + JSON.stringify(combo.tiles[881]));
        for (const w of [880, 680]) if (!combo.tiles[w].length || combo.tiles[w].some(t => t.display !== "none")) fails.push("V-10 " + tag + " tile at " + w + "px " + JSON.stringify(combo.tiles[w]));
        m.combos.push(combo);
        const tiles = combo.icons.containers.filter(c => c.kind === "tile");
        console.log("COMBO " + tag + " | sprite " + JSON.stringify(combo.icons.sprite) + " symbols " + combo.icons.symbols.filter(s => s.ok).length +
          " | containers " + combo.icons.containers.length + " visible " + combo.icons.containers.filter(c => c.visible).length + " resolved " + combo.icons.containers.filter(c => c.resolves).length + " checked-visible " + combo.iconsCheckedVisible + "/" + ICON_CONTAINERS +
          " | tile contrast " + tiles.map(t => t.tile.contrast).join("/") + " | icon requests " + iconRequests.length + " blocked " + net.blocked +
          " | tokens " + ["--motion-press", "--motion-fast", "--motion-state", "--motion-overlay"].map(n => combo.motion.tokens[n]).join("/") +
          " | rule transitions " + combo.motion.ruleTransitions.length + " " + JSON.stringify(combo.motion.ruleTransitions.map(r => r.sel.replace(/\s+/g, " ").slice(0, 48) + "=" + r.props.join("/"))) + " controls " + combo.hook.controls + " bad " + combo.motion.badRules.length + " | entrance dialog " + combo.motion.entrance.dialog.dur + " notice " + combo.motion.entrance.notices.status.dur +
          " | baseline :active " + combo.baseline.active + " | media press=" + combo.media.tokens["--motion-press"] + " active=" + combo.media.active + " offenders=" + combo.media.offenders.length +
          " | hook press=" + combo.hook.tokens["--motion-press"] + " active=" + combo.hook.active + " offenders=" + combo.hook.offenders.length + " out=" + combo.hook.tokens["--motion-out"] +
          " | tiles " + [881, 880, 680].map(w => w + "=" + combo.tiles[w].map(t => t.display).join(",")).join(" "));
      }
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
