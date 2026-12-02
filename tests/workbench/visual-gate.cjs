"use strict";

// WS1 C-1 (FL-C4) visual regression gate.
// Measures V-01 (static scan), V-02 and V-03 (contrast, Light and Dark), V-04, V-06 and V-09 with the
// thresholds of the WS1 proposal's V-table. Browser checks run only on this run's own throwaway
// workbench (qa-isolation.cjs refuses 8788, reserved ports and reserved/customer profiles).
// Uses Node built-ins and the local Chrome only: no Playwright, no pngjs, no new package.
//
// Usage: node tests/workbench/visual-gate.cjs [--port N] [--profile DIR] [--only V-01,V-02,...] [--css-dir DIR]
//        [--inject-css FILE]   (test-only: forced-FAIL fixtures; never used for a real run)
// Exit codes: 0 all selected checks PASS, 1 any FAIL, 2 refused before any write, 3 harness or teardown error.

const crypto = require("node:crypto");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const zlib = require("node:zlib");
const {spawn} = require("node:child_process");
const isolation = require("./qa-isolation.cjs");

const WEB = path.join(__dirname, "..", "..", "tools", "dt-client-poster-mvp", "web");
const CHROME = process.env.DT_QA_CHROME || "C:/Program Files/Google/Chrome/Application/chrome.exe";
const VIEWPORTS = [[1366, 900], [800, 900], [390, 844]];
const SCHEMES = ["light", "dark"];
const ORDER = ["V-01", "V-02 Light", "V-02 Dark", "V-03 Light", "V-03 Dark", "V-04", "V-06", "V-09"];
const CHECK_IDS = [...new Set(ORDER.map(id => id.split(" ")[0]))];
const TH = {
  "V-01": "0 raw colour literals outside :root / dark :root / html[data-theme] (rgb(0 0 0 / 8%) allowed)",
  "V-02": ">= 4.5:1 for all visible text and placeholders; 0 unmeasured",
  "V-03": ">= 3.0:1 for control boundaries and focus rings vs adjacent surface",
  "V-04": "weights in {400,500,600,700}; font-size >= 12px; inputs >= 16px at <= 680px; .ws-intro h2 <= 24px; .topbar h1 <= 18px",
  "V-06": ">= 44px target height at 1366x900, 800x900, 390x844 (36px allowed only on desktop secondary inline toolbars with >= 8px gap)",
  "V-09": "0px document overflow at 3 viewports; 100% of saved tasks openable at 390px with 0px horizontal scroll",
};
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

// Every argument problem is collected here and refused (exit 2) before anything is written.
function splitArgs(argv) {
  const own = {only: null, cssDir: WEB, injectCss: null, errors: []};
  const rest = [];
  for (let i = 0; i < argv.length; i++) {
    const flag = argv[i];
    if (flag !== "--only" && flag !== "--css-dir" && flag !== "--inject-css") { rest.push(flag); continue; }
    const v = argv[i + 1];
    if (v === undefined || v.trim() === "" || v.startsWith("--")) { own.errors.push(flag + " needs a value"); continue; }
    i++;
    if (flag === "--only") {
      const ids = v.split(",").map(s => s.trim());
      const unknown = ids.filter(s => !CHECK_IDS.includes(s));
      if (unknown.length) own.errors.push("--only has unknown or empty ID(s) " + unknown.map(s => JSON.stringify(s)).join(", ") +
        " (known: " + CHECK_IDS.join(", ") + ")");
      else own.only = new Set(ids);
    } else if (flag === "--css-dir") own.cssDir = path.resolve(v);
    else own.injectCss = path.resolve(v);
  }
  return {own, rest};
}

// ---- V-01: static scan, no browser ----
const TOKEN_BLOCK = /^(:root|html\[data-theme[^\]]*\])$/;
const COLOUR = /#[0-9a-fA-F]{3,8}(?![0-9a-zA-Z_-])|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch)\(/g;
const CSS_FILES = ["app.css", "workspace-design.css"];

function v01(dir) {
  const offenders = [];
  for (const name of CSS_FILES) {
    const text = fs.readFileSync(path.join(dir, name), "utf8");
    const stack = [];
    let buf = "";
    let line = 1;
    let declLine = 1;
    const flush = () => {
      const colon = buf.indexOf(":");
      const inner = stack[stack.length - 1] || "";
      // A declaration is exempt only when EVERY selector of its rule is a token block (":root, .card" is not).
      if (colon > 0 && !inner.startsWith("@") && !inner.split(",").every(s => TOKEN_BLOCK.test(s.trim()))) {
        const value = buf.slice(colon + 1).replace(/rgb\(0 0 0 \/ 8%\)/g, "");
        for (const m of value.matchAll(COLOUR)) offenders.push(name + ":" + declLine + " " + m[0].replace(/\($/, "()"));
      }
      buf = "";
    };
    for (let i = 0; i < text.length; i++) {
      const c = text[i];
      if (c === "/" && text[i + 1] === "*") {
        const end = text.indexOf("*/", i + 2);
        const stop = end < 0 ? text.length : end + 2;
        line += (text.slice(i, stop).match(/\n/g) || []).length;
        i = stop - 1;
        continue;
      }
      if (c === "{") { stack.push(buf.trim()); buf = ""; continue; }
      if (c === ";" || c === "}") { flush(); if (c === "}") stack.pop(); continue; }
      if (!buf.trim() && !/\s/.test(c)) declLine = line;
      if (c === "\n") line++;
      buf += c;
    }
  }
  return offenders;
}

// ---- Node-side colour maths and PNG decoding (for native controls read from pixels) ----
function lumN(c) {
  const f = v => { v /= 255; return v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
  return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]);
}
function ratioN(a, b) { const x = lumN(a), y = lumN(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); }

function decodePng(buf) {
  let p = 8, w = 0, h = 0, depth = 0, type = 0;
  const idat = [];
  while (p < buf.length) {
    const len = buf.readUInt32BE(p);
    const kind = buf.toString("ascii", p + 4, p + 8);
    const data = buf.subarray(p + 8, p + 8 + len);
    if (kind === "IHDR") {
      w = data.readUInt32BE(0); h = data.readUInt32BE(4); depth = data[8]; type = data[9];
      if (data[12] !== 0) throw new Error("interlaced PNG not supported");
    } else if (kind === "IDAT") idat.push(data);
    else if (kind === "IEND") break;
    p += 12 + len;
  }
  if (depth !== 8 || (type !== 2 && type !== 6)) throw new Error("unsupported PNG depth/type " + depth + "/" + type);
  const bpp = type === 6 ? 4 : 3;
  const raw = zlib.inflateSync(Buffer.concat(idat));
  const stride = w * bpp;
  const px = Buffer.alloc(h * stride);
  for (let y = 0; y < h; y++) {
    const filter = raw[y * (stride + 1)];
    const row = raw.subarray(y * (stride + 1) + 1, (y + 1) * (stride + 1));
    const cur = px.subarray(y * stride, (y + 1) * stride);
    const prev = y ? px.subarray((y - 1) * stride, y * stride) : null;
    for (let x = 0; x < stride; x++) {
      const a = x >= bpp ? cur[x - bpp] : 0, b = prev ? prev[x] : 0, c = prev && x >= bpp ? prev[x - bpp] : 0;
      let v = row[x];
      if (filter === 1) v += a;
      else if (filter === 2) v += b;
      else if (filter === 3) v += (a + b) >> 1;
      else if (filter === 4) {
        const q = a + b - c, pa = Math.abs(q - a), pb = Math.abs(q - b), pc = Math.abs(q - c);
        v += pa <= pb && pa <= pc ? a : pb <= pc ? b : c;
      }
      cur[x] = v & 255;
    }
  }
  return {w, h, bpp, px};
}

// ---- In-page helpers (installed after each navigation) ----
function installHelpers() {
  const parse = s => {
    let m = /^rgba?\(([^)]+)\)$/.exec(s);
    if (m) {
      const p = m[1].split(/[\s,/]+/).filter(Boolean).map(v => v.endsWith("%") ? parseFloat(v) / 100 : Number(v));
      return [p[0], p[1], p[2], p.length > 3 ? p[3] : 1];
    }
    m = /^color\(srgb ([^)]+)\)$/.exec(s);
    if (m) {
      const p = m[1].split(/[\s/]+/).filter(Boolean).map(Number);
      return [p[0] * 255, p[1] * 255, p[2] * 255, p.length > 3 ? p[3] : 1];
    }
    return null;
  };
  const over = (top, under) => {
    const a = top[3];
    return [top[0] * a + under[0] * (1 - a), top[1] * a + under[1] * (1 - a), top[2] * a + under[2] * (1 - a), 1];
  };
  const lum = c => {
    const f = v => { v /= 255; return v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]);
  };
  const ratio = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
  const canvas = [255, 255, 255, 1];
  const bgOf = el => {
    const layers = [];
    let image = false;
    for (let n = el; n && n.nodeType === 1; n = n.parentElement) {
      const cs = getComputedStyle(n);
      if (cs.backgroundImage !== "none") image = true;
      const c = parse(cs.backgroundColor);
      if (c && c[3] > 0) layers.push(c);
      if (c && c[3] >= 1) break;
    }
    let c = canvas;
    for (let i = layers.length - 1; i >= 0; i--) c = over(layers[i], c);
    return {c, image};
  };
  const visible = el => {
    const r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) return false;
    if (el.checkVisibility && !el.checkVisibility({opacityProperty: true, visibilityProperty: true})) return false;
    // Visually-hidden helpers (skip link, label-wrapped file inputs) are not on-screen targets or boundaries;
    // the skip link is still measured as a focus ring when Tab reveals it.
    const cs = getComputedStyle(el);
    if ((r.width <= 1 && r.height <= 1) || cs.clip === "rect(0px, 0px, 0px, 0px)" || /inset\(50%\)/.test(cs.clipPath)) return false;
    return !el.closest("[aria-hidden='true']");
  };
  const sel = el => {
    let s = el.tagName.toLowerCase();
    if (el.id) s += "#" + el.id;
    else if (el.classList.length) s += "." + [...el.classList].slice(0, 2).join(".");
    const t = (el.textContent || el.placeholder || "").trim().replace(/\s+/g, " ").slice(0, 12);
    return t ? s + ' "' + t + '"' : s;
  };
  // V-06 allowance, as worded in the V-table: "36px allowed only on desktop secondary inline toolbars with >= 8px gap".
  // desktop = viewport >= 1024px wide (only 1366x900 here); secondary = button that is not .primary;
  // inline toolbar = at least one other visible button/link sibling on the same row; gap >= 8px to every row sibling.
  const toolbarSecondary = el => {
    if (innerWidth < 1024 || !el.matches("button,[role=button]") || el.matches(".primary")) return false;
    const parent = el.parentElement;
    if (!parent) return false;
    const r = el.getBoundingClientRect();
    const row = [...parent.children].filter(c => c !== el && c.matches("button,[role=button],a[href]") && visible(c))
      .map(c => c.getBoundingClientRect()).filter(s => Math.abs(s.top - r.top) < 1);
    return row.length > 0 && row.every(s => (s.left >= r.right ? s.left - r.right : r.left - s.right) >= 8);
  };
  const textLike = "input:not([type=checkbox]):not([type=radio]):not([type=hidden]):not([type=file]),textarea,select";
  const openButton = id => [...document.querySelectorAll("#task-rows button[data-task-id]")].find(b => b.dataset.taskId === id);
  window.__gate = {
    nat: [],
    measure() {
      const out = {text: [], control: [], native: [], weight: [], size: [], mobileInput: [], h2: [], h1: [], target: [],
        unparsed: 0, skipped: 0, unmeasured: []};
      this.nat = [];
      for (const el of document.querySelectorAll("body *")) {
        if (!visible(el)) continue;
        const cs = getComputedStyle(el);
        const disabled = !!el.closest("[disabled],[aria-disabled='true']");
        const ownText = [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim());
        if (ownText) {
          const w = Number(cs.fontWeight), size = parseFloat(cs.fontSize);
          if (![400, 500, 600, 700].includes(w)) out.weight.push([w, sel(el)]);
          if (size < 12) out.size.push([size, sel(el)]);
          if (!disabled) {
            const fg = parse(cs.color), b = bgOf(el);
            if (!fg) { out.unparsed++; out.unmeasured.push("unparsed " + sel(el)); }
            else if (b.image) { out.skipped++; out.unmeasured.push("background image " + sel(el)); }
            else out.text.push([ratio(over(fg, b.c), b.c), sel(el)]);
          }
        }
        if (el.matches("input,textarea") && el.placeholder && !el.value && !disabled) {
          // Placeholders that cannot be measured are counted as unmeasured, never dropped (V-02 then FAILs).
          const fg = parse(getComputedStyle(el, "::placeholder").color), b = bgOf(el);
          if (!fg) { out.unparsed++; out.unmeasured.push("unparsed " + sel(el) + "::placeholder"); }
          else if (b.image) { out.skipped++; out.unmeasured.push("background image " + sel(el) + "::placeholder"); }
          else out.text.push([ratio(over(fg, b.c), b.c), sel(el) + "::placeholder"]);
        }
        if (el.matches(textLike + ",input[type=checkbox],input[type=radio]")) {
          if (innerWidth <= 680 && el.matches(textLike) && parseFloat(cs.fontSize) < 16) {
            out.mobileInput.push([parseFloat(cs.fontSize), sel(el)]);
          }
          if (!disabled) {
            const around = bgOf(el.parentElement).c;
            let r = 1;
            const bc = parse(cs.borderTopColor);
            if (parseFloat(cs.borderTopWidth) > 0 && cs.borderTopStyle !== "none" && bc) r = ratio(over(bc, around), around);
            r = Math.max(r, ratio(bgOf(el).c, around));
            // Native radio/checkbox (appearance not "none"): the browser paints its own boundary, which computed
            // styles do not expose. These are re-measured from rendered pixels in Node (see V-03 rule).
            if (el.matches("input[type=checkbox],input[type=radio]") && cs.appearance !== "none") {
              this.nat.push(el);
              out.native.push({i: this.nat.length - 1, sel: sel(el), around: around.slice(0, 3), old: r});
            } else out.control.push([r, sel(el)]);
          }
        }
        if (el.matches("button,a[href],input:not([type=hidden]),select,textarea,[role=tab],[role=button]")) {
          let h = el.getBoundingClientRect().height;
          if (el.matches("input[type=checkbox],input[type=radio]")) {
            const label = el.closest("label") || (el.id && document.querySelector('label[for="' + CSS.escape(el.id) + '"]'));
            if (label) h = Math.max(h, label.getBoundingClientRect().height);
          }
          out.target.push([h, sel(el), toolbarSecondary(el)]);
        }
      }
      for (const el of document.querySelectorAll(".ws-intro h2")) if (visible(el)) out.h2.push([parseFloat(getComputedStyle(el).fontSize), sel(el)]);
      for (const el of document.querySelectorAll(".topbar h1")) if (visible(el)) out.h1.push([parseFloat(getComputedStyle(el).fontSize), sel(el)]);
      out.overflow = document.documentElement.scrollWidth - innerWidth;
      return out;
    },
    // V-09: one entry per visible saved-task row; null when the row has no OPEN action.
    taskIds() {
      return [...document.querySelectorAll("#task-rows tr")].filter(visible).map(row => {
        const b = row.querySelector("button[data-task-id]");
        return b ? b.dataset.taskId : null;
      });
    },
    // Geometry of a task's OPEN action at the current viewport. The page is scrolled vertically only; nothing is
    // scrolled horizontally (window scrollX is pinned at 0 and the table wrap's scrollLeft is reported as found).
    taskProbe(id) {
      const b = openButton(id);
      if (!b) return {id, found: false};
      const wrap = document.getElementById("task-table-wrap");
      let r = b.getBoundingClientRect();
      window.scrollTo(0, Math.max(0, scrollY + r.top - innerHeight / 2));
      r = b.getBoundingClientRect();
      const wr = wrap ? wrap.getBoundingClientRect() : null;
      const edge = wr ? Math.min(innerWidth, wr.right) : innerWidth;
      const start = wr ? Math.max(0, wr.left) : 0;
      const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
      const hit = document.elementFromPoint(cx, cy);
      const round = v => Math.round(v * 10) / 10;
      return {id, found: true, label: b.getAttribute("aria-label") || b.textContent.trim(), left: round(r.left), right: round(r.right),
        visible_start: round(start), edge: round(edge), viewport: innerWidth,
        enabled: !b.disabled && !b.closest("[disabled],[aria-disabled='true']") && getComputedStyle(b).pointerEvents !== "none" && visible(b),
        inside: r.left >= start - 0.5 && r.right <= edge + 0.5 && cy >= 0 && cy <= innerHeight,
        hit: !!hit && (hit === b || b.contains(hit)), cx, cy, scrollX, wrapScrollLeft: wrap ? wrap.scrollLeft : 0};
    },
    // True when the task's ID or title is shown somewhere outside the task table (the opened task view).
    taskShown(id, title) {
      for (const el of document.querySelectorAll("body *")) {
        if (!visible(el) || el.closest("#task-table-wrap")) continue;
        const own = [...el.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join(" ");
        const value = el.matches("input,textarea") ? el.value : "";
        for (const t of [own, value]) if ((id && t.includes(id)) || (title && t.includes(title))) return sel(el);
      }
      return null;
    },
    shotRect(i) {
      const el = this.nat[i];
      el.scrollIntoView({block: "center", inline: "nearest"});
      const r = el.getBoundingClientRect();
      return {x: r.left + scrollX, y: r.top + scrollY, w: r.width, h: r.height};
    },
    focus() {
      const el = document.activeElement;
      if (!el || el === document.body || el === document.documentElement) return null;
      const cs = getComputedStyle(el);
      let col = null;
      if (cs.outlineStyle !== "none" && parseFloat(cs.outlineWidth) > 0) col = parse(cs.outlineColor);
      if (!col || col[3] === 0) {
        const m = /(rgba?\([^)]*\)|color\(srgb[^)]*\))/.exec(cs.boxShadow);
        col = m ? parse(m[1]) : null;
      }
      const around = bgOf(el.parentElement || el).c;
      return {sel: sel(el), ratio: col && col[3] > 0 ? ratio(over(col, around), around) : 1};
    },
  };
  return true;
}

// ---- Minimal Chrome remote-protocol client over Node's built-in WebSocket ----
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

// The Chrome child is killed on every failure path (spawn error, reserved port, start timeout) before the throw.
async function launchChrome(dir, registry) {
  const child = spawn(CHROME, ["--headless=new", "--remote-debugging-port=0", "--user-data-dir=" + dir, "--no-first-run",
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
  } catch (error) {
    try { child.kill(); } catch {}
    throw error;
  }
}

function judge(list, min, unit = ":1") {
  const bad = list.filter(([v]) => v + 1e-9 < min).sort((a, b) => a[0] - b[0]);
  const low = list.reduce((a, [v]) => Math.min(a, v), Infinity);
  const examples = [...new Map(bad.map(([v, s]) => [s, v])).entries()].slice(0, 3).map(([s, v]) => v.toFixed(2) + unit + " " + s);
  return {pass: list.length > 0 && bad.length === 0, bad,
    measured: list.length ? "min " + low.toFixed(2) + unit + ", " + bad.length + "/" + list.length + " below" +
      (examples.length ? "; e.g. " + examples.join(" | ") : "") : "0 samples (unmeasured)"};
}

// One synthetic saved task, written into this run's throwaway profile before its server starts (the server
// loads tasks/<id>/task.json at start-up). It is removed with the profile at teardown.
function seedTask(profileDir, runTag) {
  const id = crypto.randomBytes(16).toString("hex");
  const dir = path.join(profileDir, "tasks", id);
  fs.mkdirSync(dir, {recursive: true});
  const now = new Date().toISOString();
  const title = "QA synthetic task " + runTag;
  const task = {id, kind: "transcription", title, site: "CN", status: "ready", message: "",
    source: {kind: "local_media", file: "input.wav", language: "zh", sha256: "0".repeat(64), media_uploaded: false},
    result: {}, created_at: now, updated_at: now, request_id: "qa-visual-gate-" + runTag, request_hash: "0".repeat(64),
    local_files: {}};
  fs.writeFileSync(path.join(dir, "task.json"), JSON.stringify(task), {flag: "wx"});
  return {id, dir, title};
}

(async () => {
  const {own, rest} = splitArgs(process.argv.slice(2));
  const want = id => !own.only || own.only.has(id.split(" ")[0]);
  // ---- Every refusal happens before any write (no receipt folder, no profile, no browser). ----
  const refuse = (codeName, message) => { console.error("REFUSED " + codeName + ": " + message); process.exit(2); };
  if (own.errors.length) refuse("bad_args", own.errors.join("; "));
  if (want("V-01")) for (const name of CSS_FILES) {
    if (!fs.existsSync(path.join(own.cssDir, name))) refuse("css_dir", "missing " + path.join(own.cssDir, name));
  }
  let injectCss = null;
  if (own.injectCss) {
    try { injectCss = fs.readFileSync(own.injectCss, "utf8"); } catch { refuse("inject_css", "cannot read " + own.injectCss); }
  }
  const browser = ORDER.slice(1).some(want);
  let plan = null;
  if (browser) {
    try {
      plan = isolation.refuseUnsafe(rest);
      plan.python = isolation.requireServerInputs();
    } catch (error) {
      if (!(error instanceof isolation.IsolationRefused)) throw error;
      refuse(error.code, error.message);
    }
  }
  // ---- Nothing above this line writes. ----
  const results = new Map();
  const runTag = crypto.randomBytes(5).toString("hex");
  const out = fs.mkdtempSync(path.join(os.tmpdir(), "dt-visual-gate-"));
  const receipt = {gate: "ws1-c1-visual-regression-gate", started: new Date().toISOString(), argv: process.argv.slice(2),
    inject_css: own.injectCss};
  if (injectCss !== null) console.log("FIXTURE inject-css=" + own.injectCss + " (test-only forced-FAIL run, not a real gate run)");
  let code = 0;
  let server = null, profile = null, chrome = null, chromeDir = null, cdp = null, seed = null;

  if (want("V-01")) {
    const off = v01(own.cssDir);
    receipt.v01 = off;
    results.set("V-01", {pass: off.length === 0, measured: off.length + (off.length ? " (" + off.slice(0, 4).join(", ") +
      (off.length > 4 ? ", ..." : "") + ")" : "")});
  }

  if (browser) {
    try {
      profile = isolation.createProfile(plan, runTag);
      seed = seedTask(profile.dir, runTag);
      server = isolation.startServer({python: plan.python, profile: profile.dir, port: plan.options.port, registry: plan.registry});
      const origin = await server.ready;
      const session = await isolation.getJson(origin, "/api/session");
      if (session.profile !== profile.name || !session.profile.startsWith(plan.registry.qaPrefix)) {
        throw new Error("The QA server is not on this run's throwaway profile");
      }
      receipt.isolation = {port: Number(origin.port), profile: profile.dir, reserved_ports: plan.registry.reservedPorts};
      console.log("ISOLATION port=" + origin.port + " profile=" + profile.dir);
      const listed = ((await isolation.getJson(origin, "/api/tasks")).tasks || []).map(t => t.id);
      receipt.seed = {id: seed.id, title: seed.title, path: seed.dir, listed_by_server: listed.includes(seed.id), tasks_listed: listed.length};
      console.log("SEED task=" + seed.id + " listed_by_server=" + receipt.seed.listed_by_server + " tasks_listed=" + listed.length);

      chromeDir = fs.mkdtempSync(path.join(os.tmpdir(), "dt-visual-gate-chrome-"));
      chrome = await launchChrome(chromeDir, plan.registry);
      cdp = await connect(chrome.url);
      const {targetId} = await cdp.send("Target.createTarget", {url: "about:blank"});
      const {sessionId: sid} = await cdp.send("Target.attachToTarget", {targetId, flatten: true});
      let blocked = 0;
      cdp.on(msg => {
        if (msg.method !== "Fetch.requestPaused" || msg.sessionId !== sid) return;
        const url = msg.params.request.url;
        const local = url.startsWith("data:") || url.startsWith("blob:") || new URL(url).origin === origin.origin;
        if (local) cdp.send("Fetch.continueRequest", {requestId: msg.params.requestId}, sid).catch(() => {});
        else { blocked++; cdp.send("Fetch.failRequest", {requestId: msg.params.requestId, errorReason: "BlockedByClient"}, sid).catch(() => {}); }
      });
      await cdp.send("Fetch.enable", {patterns: [{urlPattern: "*"}]}, sid);
      const ev = async expression => {
        const r = await cdp.send("Runtime.evaluate", {expression, returnByValue: true, awaitPromise: true}, sid);
        if (r.exceptionDetails) throw new Error("page: " + ((r.exceptionDetails.exception || {}).description || r.exceptionDetails.text));
        return r.result.value;
      };
      const ready = async () => {
        for (let i = 0; i < 150; i++) {
          try { if (await ev("document.readyState === 'complete' && !!document.querySelector('.nav button[data-view]')")) break; } catch {}
          await sleep(100);
        }
        await sleep(700);
        await ev("(" + installHelpers.toString() + ")()");
        // Test-only fixture CSS, added after each navigation and before anything is measured. A constructed
        // stylesheet is used because the workbench's content policy blocks inline <style>; if the sheet does not
        // apply (0 rules adopted) the run stops as a harness error instead of measuring an un-injected page.
        if (injectCss !== null) {
          const rules = await ev("(() => { const s = new CSSStyleSheet(); s.replaceSync(" + JSON.stringify(injectCss) +
            "); document.adoptedStyleSheets = [...document.adoptedStyleSheets, s]; " +
            "return document.adoptedStyleSheets.includes(s) ? s.cssRules.length : 0; })()");
          if (!(rules > 0)) throw new Error("--inject-css did not apply (0 rules adopted)");
          receipt.inject_rules = rules;
          await sleep(150);
        }
      };
      const tab = async () => {
        for (const type of ["keyDown", "keyUp"]) {
          await cdp.send("Input.dispatchKeyEvent", {type, key: "Tab", code: "Tab", windowsVirtualKeyCode: 9}, sid);
        }
      };
      const showView = async view => {
        await ev("document.querySelector('.nav button[data-view=\"" + view + "\"]').click(), true");
        await sleep(300);
      };
      // V-03 rule for a native radio/checkbox: the highest WCAG contrast of any rendered pixel inside the
      // control's own box against the composited background of its parent (same "around" as other controls).
      const pixelRatio = async n => {
        const r = await ev("window.__gate.shotRect(" + n.i + ")");
        const shot = await cdp.send("Page.captureScreenshot", {format: "png", fromSurface: true,
          clip: {x: r.x, y: r.y, width: Math.max(1, r.w), height: Math.max(1, r.h), scale: 1}}, sid);
        const img = decodePng(Buffer.from(shot.data, "base64"));
        let best = 1;
        for (let k = 0; k < img.px.length; k += img.bpp) {
          best = Math.max(best, ratioN([img.px[k], img.px[k + 1], img.px[k + 2]], n.around));
        }
        return best;
      };
      // V-09: a saved task is reachable only if its OPEN action is enabled, inside the visible table edge with no
      // horizontal scroll, receives a real pointer click at its centre, and the click shows that task outside the
      // table (its ID or title) where it was not shown before. Anything ambiguous counts as NOT reachable.
      const probeTasks = async views => {
        const list = [];
        if (!views.includes("tasks")) return list;
        await showView("tasks");
        const ids = await ev("window.__gate.taskIds()");
        for (const id of ids) {
          if (!id) { list.push({id: null, found: false, reachable: false, reason: "row has no open action"}); continue; }
          const title = seed && id === seed.id ? seed.title : null;
          const p = await ev("window.__gate.taskProbe(" + JSON.stringify(id) + ")");
          const clickable = p.found && p.enabled && p.inside && p.hit && p.scrollX === 0 && p.wrapScrollLeft === 0;
          const entry = {...p, clickable, shown_before: null, shown_after: null, opened: false};
          if (clickable) {
            entry.shown_before = await ev("window.__gate.taskShown(" + JSON.stringify(id) + "," + JSON.stringify(title) + ")");
            for (const type of ["mousePressed", "mouseReleased"]) {
              await cdp.send("Input.dispatchMouseEvent", {type, x: p.cx, y: p.cy, button: "left", clickCount: 1}, sid);
            }
            await sleep(900);
            entry.shown_after = await ev("window.__gate.taskShown(" + JSON.stringify(id) + "," + JSON.stringify(title) + ")");
            entry.opened = !entry.shown_before && !!entry.shown_after;
            await showView("tasks");
          }
          entry.reachable = clickable && entry.opened;
          list.push(entry);
        }
        await ev("(window.scrollTo(0, 0), true)");
        return list;
      };

      const blank = () => ({text: [], control: [], native: [], unparsed: 0, skipped: 0, unmeasured: []});
      const agg = {light: blank(), dark: blank(),
        geo: {weight: [], size: [], mobileInput: [], h2: [], h1: [], target: [], overflow: []}, tasks: []};
      for (const scheme of SCHEMES) {
        await cdp.send("Emulation.setEmulatedMedia", {features: [{name: "prefers-color-scheme", value: scheme},
          {name: "prefers-reduced-motion", value: "reduce"}]}, sid);
        for (const [w, h] of VIEWPORTS) {
          await cdp.send("Emulation.setDeviceMetricsOverride", {width: w, height: h, deviceScaleFactor: 1, mobile: w <= 480}, sid);
          await cdp.send("Page.navigate", {url: origin.href}, sid);
          await ready();
          const views = await ev("[...document.querySelectorAll('.nav button[data-view]')].map(b => b.dataset.view)");
          for (const view of views) {
            await showView(view);
            const m = await ev("window.__gate.measure()");
            const at = view + "@" + w + ": ";
            const tagged = list => list.map(([v, s, ...more]) => [v, at + s, ...more]);
            agg[scheme].text.push(...tagged(m.text));
            agg[scheme].control.push(...tagged(m.control));
            for (const n of m.native) {
              const now = await pixelRatio(n);
              agg[scheme].control.push([now, at + "native " + n.sel]);
              agg[scheme].native.push({sel: at + n.sel, old: n.old, now});
            }
            if (m.native.length) await ev("(window.scrollTo(0, 0), true)");
            agg[scheme].unparsed += m.unparsed;
            agg[scheme].skipped += m.skipped;
            agg[scheme].unmeasured.push(...m.unmeasured.map(s => at + s));
            for (const k of ["weight", "size", "mobileInput", "h2", "h1"]) agg.geo[k].push(...tagged(m[k]));
            if (scheme === "light") {
              agg.geo.target.push(...tagged(m.target));
              agg.geo.overflow.push([m.overflow, at + "document"]);
            }
            if (w === 1366) {
              await ev("(document.activeElement && document.activeElement.blur(), true)");
              const seen = new Set();
              for (let i = 0; i < 25; i++) {
                await tab();
                const f = await ev("window.__gate.focus()");
                if (!f) continue;
                if (seen.has(f.sel)) break;
                seen.add(f.sel);
                agg[scheme].control.push([f.ratio, at + "focus ring " + f.sel]);
              }
            }
          }
          // Opening a task changes page state, so it runs after every view at this viewport was measured.
          if (scheme === "light" && w === 390 && want("V-09")) agg.tasks = await probeTasks(views);
        }
      }
      receipt.blockedExternal = blocked;
      receipt.nativeControls = {};
      receipt.v02Unmeasured = {};
      for (const scheme of SCHEMES) {
        const label = scheme === "light" ? "Light" : "Dark";
        const a = agg[scheme];
        const t = judge(a.text, 4.5), c = judge(a.control, 3.0);
        const unmeasured = a.unparsed + a.skipped;
        if (unmeasured > 0) t.pass = false;
        t.measured += "; " + unmeasured + " unmeasured (unparsed colour " + a.unparsed + ", on background image " + a.skipped + ")" +
          (unmeasured ? "; e.g. " + a.unmeasured.slice(0, 2).join(" | ") : "");
        receipt.v02Unmeasured[label] = {unparsed: a.unparsed, backgroundImage: a.skipped, items: a.unmeasured.slice(0, 80)};
        const nat = a.native;
        const oldBad = nat.filter(n => n.old + 1e-9 < 3).length, nowBad = nat.filter(n => n.now + 1e-9 < 3).length;
        const minNow = nat.reduce((acc, n) => Math.min(acc, n.now), Infinity);
        c.measured += " | native radio/checkbox read from pixels: " + nat.length + " (computed-style rule failed " + oldBad +
          ", pixel rule fails " + nowBad + (nat.length ? ", min " + minNow.toFixed(2) + ":1" : "") + ")";
        receipt.nativeControls[label] = {count: nat.length, oldRuleBelow3: oldBad, pixelRuleBelow3: nowBad, items: nat};
        results.set("V-02 " + label, t);
        results.set("V-03 " + label, c);
      }
      const g = agg.geo;
      const maxOf = list => list.reduce((a, [v]) => Math.max(a, v), 0);
      const v04bad = g.weight.length + g.size.length + g.mobileInput.length + g.h2.filter(([v]) => v > 24).length +
        g.h1.filter(([v]) => v > 18).length;
      const ex = list => list.length ? " e.g. " + list[0][1] + "=" + list[0][0] : "";
      results.set("V-04", {pass: v04bad === 0 && g.h2.length > 0 && g.h1.length > 0, measured: v04bad + " violations (weights " +
        g.weight.length + ex(g.weight) + "; <12px " + g.size.length + "; mobile inputs <16px " + g.mobileInput.length +
        ex(g.mobileInput) + "; .ws-intro h2 max " + maxOf(g.h2) + "px; .topbar h1 max " + maxOf(g.h1) + "px)"});
      const strict = judge(g.target, 44, "px");
      const allowed = t => t[2] === true && t[0] + 1e-9 >= 36;
      const badWith = strict.bad.filter(t => !allowed(t));
      const withEx = [...new Map(badWith.map(([v, s]) => [s, v])).entries()].slice(0, 3).map(([s, v]) => v.toFixed(2) + "px " + s);
      results.set("V-06", {pass: g.target.length > 0 && badWith.length === 0, bad: badWith,
        measured: "with 36px toolbar allowance " + badWith.length + "/" + g.target.length + " below; without allowance " +
          strict.bad.length + "/" + g.target.length + " below; allowance applied to " + (strict.bad.length - badWith.length) +
          " targets" + (withEx.length ? "; e.g. " + withEx.join(" | ") : "")});
      receipt.v06 = {targets: g.target.length, belowWithout: strict.bad.length, belowWith: badWith.length,
        allowanceApplied: strict.bad.filter(allowed).map(([v, s]) => [v, s])};
      const overflow = maxOf(g.overflow);
      const tasks = agg.tasks;
      const reachable = tasks.filter(t => t.reachable).length;
      const taskOk = tasks.length > 0 && reachable === tasks.length;
      const s0 = tasks.find(t => seed && t.id === seed.id) || tasks[0];
      const geom = s0 ? " (" + (s0.id === (seed && seed.id) ? "seed" : "row") + " open action left " + s0.left + "px right " + s0.right +
        "px, visible edge " + s0.edge + "px, enabled " + s0.enabled + ", hit " + s0.hit + ", opened " + s0.opened + ")" : "";
      results.set("V-09", {pass: overflow <= 0 && taskOk, measured: "max overflow " + overflow + "px (" +
        g.overflow.filter(([v]) => v > 0).map(([v, s]) => s + " " + v + "px").slice(0, 3).join(", ") + "); tasks at 390px " +
        (tasks.length ? reachable + "/" + tasks.length + " reachable via open action" + geom : "unmeasured: 0 saved tasks listed")});
      receipt.v09 = {tasks_at_390: tasks, reachable, rows: tasks.length};
      receipt.detail = {geo: {weight: g.weight.slice(0, 50), size: g.size.slice(0, 50), mobileInput: g.mobileInput.slice(0, 50),
        h2: g.h2, h1: g.h1, overflow: g.overflow}, below: Object.fromEntries([...results].filter(([, r]) => r.bad)
        .map(([k, r]) => [k, r.bad.slice(0, 80)]))};
    } catch (error) {
      console.error("ERROR " + (error && error.stack || error));
      code = 3;
    } finally {
      if (cdp) { try { await cdp.send("Browser.close"); } catch {} cdp.close(); }
      if (chrome) { await sleep(500); try { chrome.child.kill(); } catch {} }
      let rmError = null;
      if (chromeDir) {
        try { fs.rmSync(chromeDir, {recursive: true, force: true, maxRetries: 10, retryDelay: 300}); } catch (error) { rmError = error.message; }
      }
      const stopped = await isolation.stopServer(server);
      let removed = false;
      try { removed = isolation.removeProfile(profile); } catch {}
      receipt.teardown = {server_stopped: stopped, profile_removed: removed, chrome_dir_removed: !chromeDir || !fs.existsSync(chromeDir),
        seed_removed: !seed || !fs.existsSync(seed.dir), chrome_dir_error: rmError};
      console.log("TEARDOWN server_stopped=" + stopped + " profile_removed=" + removed + " chrome_dir_removed=" +
        receipt.teardown.chrome_dir_removed + " seed_removed=" + receipt.teardown.seed_removed + (rmError ? " chrome_dir_error=" + rmError : ""));
      const dirty = (profile && (!stopped || !removed || !receipt.teardown.seed_removed)) || !receipt.teardown.chrome_dir_removed;
      if (dirty && code === 0) code = 3;
    }
  }

  for (const id of ORDER) {
    if (!want(id)) continue;
    const r = results.get(id);
    const th = TH[id.split(" ")[0]];
    if (!r) { console.log("FAIL " + id + " | threshold: " + th + " | measured: not measured (harness error)"); code = code || 1; continue; }
    console.log((r.pass ? "PASS " : "FAIL ") + id + " | threshold: " + th + " | measured: " + r.measured);
    if (!r.pass && code === 0) code = 1;
  }
  receipt.results = Object.fromEntries([...results].map(([k, r]) => [k, {pass: r.pass, measured: r.measured}]));
  receipt.exit = code;
  fs.writeFileSync(path.join(out, "gate-result.json"), JSON.stringify(receipt, null, 2));
  console.log("RECEIPT " + path.join(out, "gate-result.json"));
  console.log("EXIT " + code);
  process.exit(code);
})().catch(error => { console.error("ERROR " + (error && error.stack || error)); process.exit(3); });
