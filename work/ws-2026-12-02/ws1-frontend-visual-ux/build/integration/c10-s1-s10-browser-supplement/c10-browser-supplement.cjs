// C-10 browser supplement on a disposable detached checkout: 4 deferred role submissions (UI, payload
// parity, nullable-int blank boundary) in preview mode + long-product-detail customer_execution_scope in
// real offline customer mode (loopback customer-stand-in). Synthetic data only; never 8788; every
// non-origin request aborted and counted. Usage: node c10-browser-supplement.cjs <worktree> <out.json>
"use strict";
const fs = require("node:fs");
const net = require("node:net");
const path = require("node:path");
const crypto = require("node:crypto");
const {spawn} = require("node:child_process");
const {isDeepStrictEqual} = require("node:util");
const [worktree, outPath] = process.argv.slice(2);
const wb = path.join(worktree, "tests", "workbench");
const isolation = require(path.join(wb, "qa-isolation.cjs"));
const standIn = require(path.join(wb, "customer-stand-in.cjs"));
const runtimeNode = process.env.DT_QA_NODE_MODULES || path.join(process.env.USERPROFILE || "",
  ".cache", "codex-runtimes", "codex-primary-runtime", "dependencies", "node", "node_modules");
const chrome = process.env.DT_QA_CHROME || "C:/Program Files/Google/Chrome/Application/chrome.exe";
const PREVIEW = "本机合成测试。菲律宾文案使用英文，价格使用 PHP。";
const CUSTOMER = "仅支持本机离线合成任务。菲律宾文案使用英文，价格使用 PHP。";
const PAIRS = [["ad-decision", "CN"], ["ad-decision", "PH"], ["justone-search-projection", "CN"], ["fastmoss-stock-reconciliation", "PH"]];
const proof = {scope: "isolated_local_qa", slice: "C-10 S1-S10 browser supplement", pass: false,
  submissions: {}, customerScope: {}, blocked: {preview: 0, customer: 0}, blockedSamples: [],
  routeRule: "context.route('**/*'): origin !== server origin -> abort (counted); else continue", pageErrors: [], runs: {}};
const example = (t, s) => t.input_examples?.[s] ?? t.input_example;
const portClosed = (port) => new Promise((r) => { const s = net.connect({host: "127.0.0.1", port});
  s.on("connect", () => { s.destroy(); r(false); }); s.on("error", () => r(true)); });
function leaves(v, p = "", out = {}) {
  if (v && typeof v === "object" && !Array.isArray(v)) { for (const k of Object.keys(v)) leaves(v[k], p ? p + "." + k : k, out); }
  else if (Array.isArray(v)) v.forEach((x, i) => leaves(x, p + "[" + i + "]", out)); else out[p] = v;
  return out;
}
function findInput(body, ex) {
  if (!body || typeof body !== "object") return undefined;
  for (const k of ["input", "payload", "data"]) if (body[k] && typeof body[k] === "object") return body[k];
  return body;
}
async function openRole(page, origin) {
  await page.goto(origin.href, {waitUntil: "domcontentloaded"});
  const view = await page.evaluate(() => document.getElementById("role-form")?.closest('[id$="-view"]')?.id?.replace(/-view$/, ""));
  if (view) await page.locator('button[data-view="' + view + '"]').first().click().catch(() => {});
  await page.locator("#role-form").waitFor({state: "visible", timeout: 15000});
}
async function newCtx(browser, origin, bucket) {
  const ctx = await browser.newContext({serviceWorkers: "block", viewport: {width: 1320, height: 900}});
  await ctx.route("**/*", (route) => { const u = route.request().url();
    if (new URL(u).origin !== origin.origin) { proof.blocked[bucket]++; if (proof.blockedSamples.length < 10) proof.blockedSamples.push(u.slice(0, 120)); return route.abort(); }
    return route.continue(); });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => proof.pageErrors.push(bucket + ": " + String(e.message).slice(0, 200)));
  return {ctx, page};
}
async function submitOnce(page, label) {
  const respP = page.waitForResponse((r) => r.request().method() === "POST" && new URL(r.url()).pathname.startsWith("/api/tasks/"), {timeout: 15000}).catch(() => null);
  await page.locator("#role-submit").click();
  const resp = await respP;
  if (!resp) {
    const invalid = await page.evaluate(() => [...document.querySelectorAll("#role-form :invalid")].map((e) => e.getAttribute("data-role-path") || e.id).slice(0, 10));
    const status = await page.evaluate(() => document.getElementById("role-form-status")?.textContent?.trim() || null);
    return {label, sent: false, clientInvalid: invalid, formStatus: status};
  }
  let body = null; try { body = resp.request().postDataJSON(); } catch { body = resp.request().postData(); }
  const text = await resp.text().catch(() => "");
  let reply = null; try { reply = JSON.parse(text); } catch { reply = text.slice(0, 600); }
  return {label, sent: true, endpoint: new URL(resp.url()).pathname, http: resp.status(), requestBody: body, reply};
}
async function startStandIn() {
  const child = spawn(process.execPath, [path.join(wb, "customer-stand-in.cjs"), "0", "success"], {stdio: ["ignore", "pipe", "pipe"], windowsHide: true});
  const ready = new Promise((resolve, reject) => { let t = ""; const tm = setTimeout(() => reject(new Error("stand-in timeout")), 15000);
    child.stdout.on("data", (c) => { t += c; const m = new RegExp("^" + standIn.tag + " (\\d+)\\s*$", "m").exec(t);
      if (m) { clearTimeout(tm); resolve("http://127.0.0.1:" + m[1]); } });
    child.once("exit", (c) => reject(new Error("stand-in exited " + c))); });
  return {child, ready};
}
async function stopServer(s) { if (!s) return; try { s.child.kill(); } catch {} await Promise.race([s.exited, new Promise((r) => setTimeout(r, 5000))]); }
(async () => {
  let browser = null; const servers = [], profiles = [], ports = []; let stand = null;
  try {
    const {chromium} = require(path.join(runtimeNode, "playwright"));
    browser = await chromium.launch({executablePath: chrome, headless: true, args: ["--disable-background-networking", "--disable-sync", "--no-first-run"]});
    proof.chromeBrowserPid = browser.process?.()?.pid ?? null;
    // ---- preview mode: 4 deferred submissions
    {
      const plan = isolation.refuseUnsafe([]);
      const python = isolation.requireServerInputs();
      const profile = isolation.createProfile(plan, "c10bs-" + crypto.randomBytes(4).toString("hex")); profiles.push(profile);
      const server = isolation.startServer({python, profile: profile.dir, port: 0, registry: plan.registry}); servers.push(server);
      const origin = await server.ready; const port = Number(origin.port); ports.push(port);
      if (plan.registry.reservedPorts.includes(port) || port === 8788) throw new Error("reserved port");
      const session = await isolation.getJson(origin, "/api/session");
      if (session.profile !== profile.name || !session.profile.startsWith(plan.registry.qaPrefix)) throw new Error("not this run's QA profile");
      proof.runs.preview = {port, profile: profile.name, customerFlag: session.customer_model_workspace ?? null};
      const {ctx, page} = await newCtx(browser, origin, "preview");
      await openRole(page, origin);
      for (const [toolId, site] of PAIRS) {
        const key = toolId + ":" + site; const rec = proof.submissions[key] = {};
        try {
          const tool = session.role_tools.find((t) => t.id === toolId); const ex = example(tool, site);
          await page.locator("#role-site").selectOption(site);
          await page.locator("#role-tool").selectOption(toolId);
          await page.waitForTimeout(150);
          rec.ui = await page.evaluate(() => { const f = [...document.querySelectorAll("#role-fields [data-role-path]")];
            return {fields: f.length, numberFields: f.filter((e) => e.type === "number").map((e) => e.getAttribute("data-role-path")),
              unlabeled: f.filter((e) => !(e.labels && e.labels.length) && !e.getAttribute("aria-label")).length,
              exampleBtn: document.getElementById("role-example")?.hidden === false ? document.getElementById("role-example").textContent : null}; });
          // A) populated: generated fields from the example, submit unchanged
          const a = rec.populated = await submitOnce(page, "populated");
          if (a.sent) { const sent = findInput(a.requestBody, ex);
            const L = leaves(ex), S = leaves(sent);
            a.deepEqual = isDeepStrictEqual(sent, ex); a.leafCount = Object.keys(L).length;
            a.mismatches = Object.keys(L).filter((p) => !isDeepStrictEqual(L[p], S[p])).slice(0, 10);
            a.intLeaves = Object.entries(L).filter(([, v]) => Number.isInteger(v)).map(([p, v]) => ({path: p, expected: v, submitted: S[p], typeOk: Number.isInteger(S[p])})); }
          // B) nullable-int boundary: blank the first generated integer field, submit, record payload/validation
          await page.locator("#role-tool").selectOption(toolId); await page.waitForTimeout(100);
          const numPath = rec.ui.numberFields[0];
          if (numPath) {
            const sel = '#role-fields [data-role-path="' + numPath.replace(/[\\"]/g, "\\$&") + '"]';
            await page.locator(sel).fill("");
            const meta = await page.evaluate((s) => { const e = document.querySelector(s); return {required: e.required, nullableAttr: e.getAttribute("data-role-nullable"), validity: e.validity.valid}; }, sel);
            const b = rec.blankInt = {path: numPath, ...meta, ...(await submitOnce(page, "blank-int"))};
            if (b.sent) { const S = leaves(findInput(b.requestBody, ex)); b.submittedValue = numPath in S ? S[numPath] : "<omitted>";
              b.nullOrOmitted = b.submittedValue === null || b.submittedValue === "<omitted>"; }
            b.boundaryOk = b.sent ? b.nullOrOmitted : (b.clientInvalid?.length > 0 || Boolean(b.formStatus));
          } else rec.blankInt = {path: null, note: "no generated number field"};
          rec.pass = a.sent && a.deepEqual === true && a.mismatches.length === 0 && typeof a.http === "number" &&
            (rec.blankInt.path === null || rec.blankInt.boundaryOk === true);
        } catch (e) { rec.error = String(e && e.message || e).slice(0, 400); rec.pass = false; }
      }
      await ctx.close();
    }
    // ---- real offline customer mode: long-product-detail scope
    {
      stand = await startStandIn(); const so = await stand.ready; proof.runs.standIn = {origin: so, source: "tests/workbench/customer-stand-in.cjs"};
      const plan = isolation.refuseUnsafe([], undefined, {profileKind: "customer"});
      const python = isolation.requireServerInputs();
      const profile = isolation.createProfile(plan, "c10bsc-" + crypto.randomBytes(4).toString("hex")); profiles.push(profile);
      const server = isolation.startServer({python, profile: profile.dir, port: 0, registry: plan.registry, customer: {catalogFixture: so}}); servers.push(server);
      const origin = await server.ready; const port = Number(origin.port); ports.push(port);
      if (plan.registry.reservedPorts.includes(port) || port === 8788) throw new Error("reserved port");
      const session = await isolation.getJson(origin, "/api/session");
      proof.runs.customer = {port, profile: profile.name, profileHasCustomerPrefix: profile.name.startsWith(plan.registry.qaCustomerPrefix || "\u0000")};
      const {ctx, page} = await newCtx(browser, origin, "customer");
      await openRole(page, origin);
      const tool = session.role_tools.find((t) => t.id === "long-product-detail");
      proof.customerScope.sessionField = tool?.customer_execution_scope ?? null;
      for (const site of ["CN", "PH"]) {
        await page.locator("#role-site").selectOption(site);
        await page.locator("#role-tool").selectOption("long-product-detail"); await page.waitForTimeout(150);
        const r = proof.customerScope[site] = await page.evaluate(() => { const e = document.getElementById("role-scope");
          return {text: e?.textContent ?? null, hidden: e ? e.hidden : null, visible: e ? e.offsetParent !== null : false,
            customerWorkspace: typeof customerModelWorkspace === "function" ? Boolean(customerModelWorkspace()) : null}; });
        r.expected = CUSTOMER; r.pass = r.customerWorkspace === true && r.text === CUSTOMER && r.hidden === false && r.text !== PREVIEW;
      }
      proof.customerScope.pass = proof.customerScope.CN.pass && proof.customerScope.PH.pass;
      await ctx.close();
    }
    proof.pass = PAIRS.every(([t, s]) => proof.submissions[t + ":" + s].pass) && proof.customerScope.pass && proof.pageErrors.length === 0;
  } catch (e) { proof.error = String(e && e.stack || e).slice(0, 900); proof.pass = false; }
  finally {
    try { if (browser) await browser.close(); } catch {}
    const t = proof.teardown = {};
    for (const s of servers) await stopServer(s);
    t.servers_stopped = servers.length;
    try { if (stand) { stand.child.kill(); t.stand_in_killed = true; } } catch (e) { t.stand_in_killed = String(e); }
    t.profiles_absent = profiles.map((p) => { try { if (fs.existsSync(p.dir)) fs.rmSync(p.dir, {recursive: true, force: true}); } catch {} return !fs.existsSync(p.dir); });
    t.ports_closed = await Promise.all(ports.map(portClosed));
    if (!(t.profiles_absent.every(Boolean) && t.ports_closed.every(Boolean))) proof.pass = false;
    fs.writeFileSync(outPath, JSON.stringify(proof, null, 1), "utf8");
    console.log(JSON.stringify({pass: proof.pass, error: proof.error, blocked: proof.blocked, teardown: t,
      subs: Object.fromEntries(Object.entries(proof.submissions).map(([k, v]) => [k, {pass: v.pass, http: v.populated?.http, deepEqual: v.populated?.deepEqual, blank: v.blankInt && {path: v.blankInt.path, sent: v.blankInt.sent, val: v.blankInt.submittedValue, http: v.blankInt.http, ok: v.blankInt.boundaryOk}, err: v.error}])),
      customer: {CN: proof.customerScope.CN, PH: proof.customerScope.PH}}, null, 1));
    process.exit(proof.pass ? 0 : 1);
  }
})();
