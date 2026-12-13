"use strict";

// Real M1-P and M2-L on a disposable loopback workbench. No HTTP setup or simulation control.
const assert = require("node:assert/strict");
const path = require("node:path");
const os = require("node:os");
const {spawn} = require("node:child_process");
const readline = require("node:readline");
const qa = require("./qa-isolation.cjs");
const modules = process.env.DT_QA_NODE_MODULES || path.join(os.homedir(),
  ".cache", "codex-runtimes", "codex-primary-runtime", "dependencies", "node", "node_modules");
const {chromium} = require(path.join(modules, "playwright"));
const executablePath = process.env.DT_QA_CHROME || process.env.DT_QA_BROWSER ||
  "C:/Program Files/Google/Chrome/Application/chrome.exe";
const plan = qa.refuseUnsafe(process.argv.slice(2));
const python = qa.requireServerInputs();
const root = path.resolve(__dirname, "../..");
const route = "/api/m2/listing";
const errors = [];
let checks = 0;
function check(value, label) {
  assert.ok(value, label);
  console.log("PASS", ++checks, label);
}

const harness = String.raw`
import json, sys, threading
from http.server import ThreadingHTTPServer
from unittest.mock import patch
import verify_m1_seller_mapping as vm
import verify_m2_route as r
sys.addaudithook(vm.guard)
port = int(sys.argv[1])
assert port != 8788
def cleanup(case):
    if not case.doCleanups():
        raise RuntimeError("fixture cleanup failed")

t = r.RouteTest()
try:
    t.setUp()
    t.ready()
    with patch("socket.getfqdn", return_value="127.0.0.1"):
        server = ThreadingHTTPServer(("127.0.0.1", port), vm.Handler)
    server.workbench = t.app
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    def report(screen):
        # M2Case writes the real screening after Workbench startup. Supply the
        # queue metadata normally loaded by the task list on startup.
        task = json.loads((t.app.tasks_dir / screen / "task.json").read_bytes())
        t.app.store[screen] = dict(task, kind="role_tool", created_at=r.FIRST, updated_at=r.FIRST,
                                   name="PH screening", message="", local_files={})
        print(json.dumps(dict(screen=screen, profile=t.case.profile.name, attempts=vm.EGRESS_ATTEMPTS)), flush=True)
    report(t.screening)
    for command in sys.stdin:
        command = command.strip()
        if command == "end":
            break
        if command:
            screen = t.screening
            if command == "preview":
                t.policy_row = r.policy.PoliciesTest()
                t.policy_row.case = t.case
                sources = t.store.active(screen)["sources"]
                t.policy_row.seller_pin = sources["seller"]
                t.policy_row.floor_pin = sources["floor"]
                t.policy_row.intake(r.policy.seal({**r.policy.STORAGE, "version": "v2"}), revision=2)
            elif command == "decision":
                t.case.now = r.simulation.stamp(r.FIRST).replace(second=2).isoformat()
                record = t.case.decide(screen, parent=t.decision_id, key="later")
                t.case.save_draft(screen, record)
                t.decision_id = record["decision_id"]
                t.ready()
            elif command == "stop":
                # Prior history comes from the trusted Python fixture, never a browser submission.
                with t.app.gate:
                    t.app.m2_journal.submit(t.request())
                screen = t.case.successor(stop=True)
                t.app.record_m1_system_stop(screen, parent_decision_id=t.decision_id,
                    idempotency_key="stop", reason="Unstable supply.")
            elif command in ("profile", "blocked", "unknown"):
                previous = t
                t = r.RouteTest()
                try:
                    t.setUp()
                    if command == "blocked":
                        t.configure(category=None)
                    elif command == "unknown":
                        t.intake(t.configure())  # Valid visual and SKU evidence, no policy source.
                    else:
                        t.ready()
                    screen = t.screening
                    server.workbench = t.app
                finally:
                    cleanup(previous)
            else:
                raise AssertionError(command)
        report(screen)
finally:
    try:
        if "server" in globals():
            if worker.is_alive():
                server.shutdown()
            server.server_close()
    finally:
        cleanup(t)
assert not vm.EGRESS_ATTEMPTS
`;

function allowed(url, method, origin) {
  const u = new URL(url);
  return u.origin === origin && (method === "GET" || (method === "POST" && u.pathname === route + "/validate" && !u.search));
}

function parity(view, actual) {
  const expected = {};
  const put = (prefix, object) => {
    for (const [k, v] of Object.entries(object)) expected[prefix + k] = typeof v === "string" ? v : JSON.stringify(v);
  };
  const {section_readback, ...meta} = view;
  put("", meta);
  for (const [key, section] of Object.entries(section_readback)) {
    const prefix = "section_readback." + key + ".";
    for (const [k, v] of Object.entries(section)) {
      if (["fields", "rows", "modules", "slots"].includes(k)) {
        for (const [index, item] of Object.entries(v)) put(prefix + k + "." + index + ".", item);
      } else if (k === "cover") put(prefix + "cover.", v);
      else put(prefix, {[k]: v});
    }
  }
  for (const [path, value] of Object.entries(expected)) assert.equal(actual[path], value, path);
  return Object.keys(expected).length;
}

async function exercise(page, origin, command, mobile) {
  const panel = page.locator(".m1p-draft + .m2-listing");
  const entry = panel.locator(".m2-entry");
  const choices = panel.locator("select");
  const title = panel.locator("[name=title_choice_id]");
  const cod = panel.locator("[name=cod_fulfilment]");
  const validate = panel.locator(".m2-validate");
  const summary = panel.locator(".m2-summary");
  async function capture(name, locator) {
    if (process.env.DT_M2F_EVIDENCE_DIR) {
      const file = name + (mobile ? "-390" : "-1366") + ".png";
      await locator.screenshot({path: path.join(process.env.DT_M2F_EVIDENCE_DIR, file)});
    }
  }
  const state = () => choices.evaluateAll(nodes => nodes.map(n => n.value));
  const clean = values => values.length > 0 && values.every(v => v === "");
  const linked = () => panel.evaluate(root => {
    const invalid = [...root.querySelectorAll("[aria-invalid=true]")];
    const messages = [...root.querySelectorAll(".m2-error")];
    const ids = invalid.flatMap(node => (node.getAttribute("aria-describedby") || "").split(/\s+/));
    return invalid.length > 0 && ids.length === messages.length && new Set(ids).size === messages.length
      && ids.every(id => {
        const error = document.getElementById(id);
        return messages.includes(error) && error.closest("label") === null && error.textContent.trim()
          && error.getClientRects().length && getComputedStyle(error).visibility === "visible";
      })
      && [...root.querySelectorAll("select")].every(select => {
        const label = select.previousElementSibling;
        return select.id && label?.matches("label") && label.htmlFor === select.id && label.control === select
          && select.labels.length === 1 && label.textContent.trim()
          && messages.every(error => !label.textContent.includes(error.textContent));
      });
  });
  const success = panel.getByText("本地核对通过，未提交、未发布。");
  async function failure(values, reason) {
    await summary.filter({hasText: reason}).waitFor();
    assert.deepEqual(await state(), values);
    check(await summary.evaluate(n => document.activeElement === n) && await validate.isEnabled()
      && !await success.count() && !await panel.locator(".m2-result").count(),
      reason + " retains edits, focuses summary and allows retry without success feedback");
  }
  async function open(info, restore = false) {
    if (restore) await page.reload();
    else await page.goto(origin);
    await page.waitForFunction(profile => context.session?.profile === profile, info.profile);
    await page.evaluate(screen => openTask(screen, true), info.screen);
    await entry.waitFor({timeout: 5000}).catch(async e=>{console.log((await page.locator("body").innerText()).slice(-700),await page.locator(".m1p-draft").count()); throw e;});
    if (!restore && await entry.getAttribute("aria-expanded") !== "true") {
      if (mobile) await entry.tap();
      else { await entry.focus(); await page.keyboard.press("Enter"); }
    }
    await panel.locator('[data-path="history"]').waitFor({timeout:10000}).catch(async e=>{console.log(await panel.innerText());throw e;});
    const view = await page.evaluate(async url=> (await fetch(url,{headers:{"X-DT-Local":"1"}})).json(),origin+route+"?screening="+info.screen);
    const actual = await panel.locator("[data-path]").evaluateAll(nodes =>
      Object.fromEntries(nodes.map(n => [n.dataset.path, n.textContent])));
    const count = parity(view, actual);
    check(count > 10, info.profile + " GET parity " + count + " paths");
    assert.throws(() => parity(view, {...actual, history: "wrong"}));
    check(true, "seeded readback mismatch detected");
    const buttons = await panel.locator("button, [role=button]").evaluateAll(nodes =>
      nodes.map(n => [...n.classList].find(c => c.startsWith("m2-"))));
    assert.deepEqual(buttons, view.can_reuse && view.eligible ? ["m2-entry", "m2-validate", "m2-undo"] : ["m2-entry"]);
    check(true, "only listing entry and permitted local actions");
    return view;
  }
  async function submit(expected = 422) {
    const posted = page.waitForResponse(r => r.url() === origin + route + "/validate");
    posted.catch(() => {});
    if (mobile) await validate.tap();
    else { await validate.focus(); await page.keyboard.press("Enter"); }
    const response = await posted;
    const request = response.request();
    const payload = request.postDataJSON();
    assert.deepEqual(Object.keys(payload).sort(), ["decision_id", "edits", "policy_selections", "preview_sha256", "screening"]);
    check(request.headers()["content-type"] === "application/json" && request.headers()["x-dt-local"] === "1",
      "exact five-key JSON request and local headers");
    const result = await response.json();
    assert.equal(response.status(), expected, JSON.stringify(result));
    if (expected === 200) {
      await success.waitFor();
    } else if (expected === 409) {
      assert.equal(result.error.code, "STALE_PREVIEW");
    } else {
      await summary.waitFor();
      check(response.status() === 422 && await linked() && await summary.evaluate(n => n === document.activeElement),
        "422 inline errors linked and summary focused");
    }
    return {payload, result};
  }
  let info = await command();
  const first = await open(info);
  const sections = first.section_readback;
  check(clean(await state()) && sections["2.2"].slots.length === 5 && sections["2.2"].modules.length === 13
    && sections["2.2"].generation_receipt_present === false && sections["2.3"].rows[1].stock === 0,
    "no preselection, 5 designs, 13 modules, generation unverified, zero stock");
  const rows = sections["2.3"].rows;
  const price = panel.locator('[name="' + rows[0].row_ref + '"]');
  for (const scheme of ["light", "dark"]) {
    await page.emulateMedia({colorScheme: scheme, reducedMotion: "reduce"});
    await title.focus();
    await page.keyboard.press("Tab");
    const metrics = await panel.evaluate(root => {
      const el = document.activeElement;
      const style = getComputedStyle(el);
      const canvas = document.createElement("canvas").getContext("2d");
      canvas.fillStyle = style.outlineColor;
      canvas.fillRect(0, 0, 1, 1);
      return {focused: root.contains(el) && style.outlineStyle !== "none" && parseFloat(style.outlineWidth) > 0,
        alpha: canvas.getImageData(0, 0, 1, 1).data[3], motion: style.transitionDuration, width: document.documentElement.clientWidth,
        overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
        targets: Array.from(root.querySelectorAll("button, select, summary")).filter(n => n.getClientRects().length)
          .every(n => n.offsetHeight >= 44 && n.offsetWidth >= 44)};
    });
    check(metrics.focused && metrics.alpha > 0 && metrics.motion === "0s" && metrics.targets && metrics.overflow <= 0
      && metrics.width === (mobile ? 390 : 1366), scheme + " " + JSON.stringify(metrics));
  }
  await cod.selectOption({index: 1});
  await title.selectOption({index: 1});
  await price.selectOption({index: 1});
  const edited = await state();
  const invalid = await submit();
  check(invalid.payload.edits.title_choice_id === "short" && invalid.payload.edits.price_edits[rows[0].row_ref] === 20000
    && invalid.payload.policy_selections.cod_fulfilment.id && !invalid.payload.policy_selections.returns_policy,
    "bounded edits and distinct COD and returns");
  assert.deepEqual(await state(), edited);
  const bad = panel.locator("[aria-invalid=true]").first();
  const link = await bad.getAttribute("aria-describedby");
  await bad.evaluate(n => n.removeAttribute("aria-describedby"));
  check(!await linked(), "seeded missing error link detected");
  await bad.evaluate((n, id) => n.setAttribute("aria-describedby", id), link);
  await cod.focus();
  await page.evaluate(() => { const view = context.page; setPage("home", true); setPage(view, true); });
  check(await cod.evaluate(n => document.activeElement === n), "navigation restores focus");
  await open(info, true);
  assert.deepEqual(await state(), edited);
  check(await cod.evaluate(n => document.activeElement === n), "reload restores same-scope choices, prices, title and focus");
  const undo = panel.locator(".m2-undo");
  if (mobile) await undo.tap(); else await undo.click();
  check(clean(await state()) && await undo.isDisabled(), "Undo restores original title, price and empty policies");
  const missing = await submit();
  check(missing.result.field_errors.length === 5, "all five policy errors");
  for (const [name, slot] of Object.entries(sections["2.4"].slots)) {
    const input = panel.locator("[name=" + name + "]");
    assert.equal(await input.locator("option").count(), 1 + slot.choices.filter(c => c.status === "ELIGIBLE").length + Number(!!slot.inapplicability));
    await input.selectOption({index: 1});
  }
  const valid = await submit(200);
  check(valid.result.status === "VALID" && valid.payload.policy_selections.category_certification.inapplicability_ref.id,
    "explicit verified exemption and valid field outcomes");
  await price.selectOption({index: 1});
  const mismatch = await submit();
  assert.deepEqual(mismatch.payload.edits, {price_edits: {[rows[0].row_ref]: 20000}});
  check(mismatch.result.field_errors.some(e => e.path === "2.3.rows" && e.reason === "VISUAL_PRICE_MISMATCH")
    && await price.evaluate(n => n.getAttribute("aria-invalid") === "true"
      && document.getElementById(n.getAttribute("aria-describedby")).textContent === "VISUAL_PRICE_MISMATCH"),
    "price-only mismatch linked to price select with default title");
  await capture("price-error", price.locator(".."));
  await title.selectOption({index: 1});
  const pending = await state();
  await cod.focus();
  await page.evaluate(screen => {
    const {panel, revalidate} = m1cPanels.get(screen);
    window.choiceFocus = [];
    panel.addEventListener("focusin", event => {
      if (!event.target.closest(".m2-listing")) window.choiceFocus.push(event.target.tagName);
    });
    revalidate();
  }, info.screen);
  await cod.waitFor();
  assert.deepEqual(await state(), pending);
  check(await cod.evaluate(n => n === document.activeElement && window.choiceFocus.length === 0),
    "M1-C revalidation restores scoped M2-F focus without moving it to M1-C");
  await page.route(origin + route + "/validate", interception => interception.abort("failed"), {times: 1});
  await validate.click();
  await failure(pending, "核对失败，修改已保留");
  if (mobile) return;
  let prior = first;
  for (const change of ["preview", "decision", "profile", "blocked", "unknown", "stop"]) {
    if (change !== "stop" && change !== "unknown") {
      await cod.selectOption({index: 1});
      await cod.focus();
      check(!clean(await state()), "seeded cross-scope carryover detectable");
    }
    if (change === "stop") await command("profile");
    const next = await command(change);
    if (change === "preview") {
      const stale = await submit(409);
      assert.equal(stale.payload.preview_sha256, first.preview_sha256);
      await failure(pending, "STALE_PREVIEW");
      await capture("stale", summary);
    }
    const view = await open(next);
    if (change === "stop") {
      check(view.reason === "ELIMINATE_RED_LINE" && view.history.length === 1 && !view.drafts[0].reuse_allowed
        && !await choices.count() && !await validate.count(), "stopped history visible and read-only");
    } else {
      check(clean(await state()) && await cod.evaluateAll(nodes => nodes.every(n => n !== document.activeElement)),
        change + " isolates edits and focus");
      if (change === "preview") assert.ok(prior.current_decision_id === view.current_decision_id && prior.preview_sha256 !== view.preview_sha256);
      if (change === "decision") assert.notEqual(prior.current_decision_id, view.current_decision_id);
      if (change === "profile") assert.notEqual(info.profile, next.profile);
      if (change === "unknown") {
        const cards = panel.locator(".m2-card").filter({hasText: "未知 · 无可选条款"});
        assert.equal(await cards.count(), 5);
        assert.equal(view.section_readback["2.1"].status, "VALID");
        assert.equal(view.section_readback["2.2"].manifest_status, "MANIFEST_SPEC_ONLY");
        assert.equal(view.section_readback["2.3"].status, "VALID");
        assert.equal(await cards.locator("select").count(), 0);
        const {result} = await submit();
        assert.deepEqual(result.field_errors.map(e => e.path).sort(),
          Object.keys(sections["2.4"].slots).map(slot => "2.4." + slot).sort());
        await capture("unknown", cards.first());
        for (const {path, reason} of result.field_errors) {
          assert.equal(reason, "UNKNOWN_TERMS");
          const card = cards.filter({has: page.locator('[data-path="section_readback.2.4.slots.' + path.slice(4) + '.status"]')});
          check(await card.getByText("未知 · 无可选条款").isVisible() && await card.evaluate(n =>
            n.tabIndex === -1 && n.getAttribute("aria-invalid") === "true"
            && n.querySelector(".m2-error")?.id === n.getAttribute("aria-describedby")), path + " blocked card linked");
        }
      }
      if (change === "blocked") {
        check(view.blockers.some(b => b.reason === "VISUAL_FIELDS_BLOCKED"), "blocked fields prevent visual readback");
        await submit();
      }
    }
    prior = view;
    info = next;
  }
}

async function run(mobile) {
  let profile, browser, child, done;
  try {
    profile = qa.createProfile(plan, "m2-f");
    const port = await qa.freePort(plan.registry);
    qa.checkPort(port, plan.registry);
    const origin = "http://127.0.0.1:" + port;
    child = spawn(python, ["-B", "-X", "utf8", "-c", harness, String(port)], {
      cwd: root, windowsHide: true, stdio: ["pipe", "pipe", "inherit"], env: {...process.env, PYTHONDONTWRITEBYTECODE: "1",
        PYTHONPATH: [__dirname, path.join(root, "tools/dt-client-poster-mvp")].join(path.delimiter)}});
    child.on("error", error => errors.push(error.message));
    done = new Promise(resolve => child.once("close", resolve));
    child.stdin.on("error", error => errors.push(error.code));
    const lines = readline.createInterface({input: child.stdout})[Symbol.asyncIterator]();
    async function command(name) {
      if (name) console.log("Fixture",name);
      if (name) child.stdin.write(name + "\n");
      const {value} = await lines.next();
      assert.ok(value, "fixture did not respond");
      const info = JSON.parse(value);
      assert.deepEqual(info.attempts, []);
      return info;
    }
    check(!allowed("https://invalid.example/", "GET", origin) && !allowed(origin + route + "/dry-run", "POST", origin),
      "guard rejects seeded foreign URL and simulation");
    browser = await chromium.launchPersistentContext(profile.dir, {executablePath, headless: true, serviceWorkers: "block",
      viewport: mobile ? {width: 390, height: 844} : {width: 1366, height: 768}, hasTouch: mobile, isMobile: mobile});
    await browser.route("**/*", request => {
      const r = request.request();
      if (allowed(r.url(), r.method(), origin)) return request.continue();
      errors.push(r.method() + " " + r.url());
      return request.abort();
    });
    const page = await browser.newPage();
    page.setDefaultTimeout(12000);
    page.on("response",r=>{if(r.status()>=500) console.log(r.status(),r.url());});
    page.on("pageerror", e => errors.push(e.message));
    await exercise(page, origin, command, mobile);
    assert.deepEqual(errors, []);
  } finally {
    try {
      await browser?.close();
    } finally {
      try {
        if (child) {
          if (child.exitCode === null) child.stdin.end("end\n");
          let timer;
          try {
            const timeout = new Promise((_, reject) => {
              timer = setTimeout(() => {
                child.kill();
                reject(new Error("fixture shutdown timed out"));
              }, 5000);
            });
            assert.equal(await Promise.race([done, timeout]), 0);
          } finally {
            clearTimeout(timer);
          }
        }
      } finally {
        if (profile) check(qa.removeProfile(profile), "removed disposable browser profile");
      }
    }
  }
}
(async () => {
  await run(false);
  await run(true);
  check(!errors.length, "zero external requests or unexpected operations");
})().catch(error => { console.error(error, errors); process.exitCode = 1; });
