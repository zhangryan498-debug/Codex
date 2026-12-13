"use strict";

// Real M1-P and M2-L on disposable loopback profiles. All fault injection stays in QA.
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
            elif command == "stop":
                screen = t.case.successor(stop=True)
                t.app.record_m1_system_stop(screen, parent_decision_id=t.decision_id,
                    idempotency_key="stop", reason="Unstable supply.")
            elif command == "renewal":
                second = screen = t.case.successor()
            elif command == "defer":
                screen = second
                t.case.decide(second, choice="defer", parent=t.decision_id, key="defer")
            elif command == "expire":
                from m2_case import EXPIRES
                t.case.now = EXPIRES
            elif command == "proof":
                raw = json.loads(next(t.app.m2_journal.root.rglob("*.json")).read_bytes())
                envelope = raw["value"]["envelope"]
                actual = {row["path"]: row["proposed"] for row in envelope["payload"]["fields"]}
                proof = r.encode(r.simulation.finish_simulation(envelope, actual, completion="complete"))
                t.reopen(lambda ident: proof if ident == envelope["envelope_id"] else None)
                server.workbench = t.app
            elif command in ("fresh", "crash", "partial", "uncertain", "terminal"):
                previous = t
                t = r.RouteTest()
                try:
                    t.setUp()
                    t.ready()
                    screen = t.screening
                    # Construct immutable journal states before exposing the profile to HTTP.
                    if command != "fresh":
                        def outcome(envelope):
                            if command == "crash":
                                raise RuntimeError("reservation only")
                            rows = envelope["payload"]["fields"]
                            partial = {rows[0]["path"]: rows[0]["proposed"]}
                            return r.simulation.finish_simulation(envelope, partial,
                                completion="complete" if command == "partial" else command)
                        with patch.object(r.simulation, "simulate", side_effect=outcome):
                            if command == "crash":
                                with t.assertRaisesRegex(RuntimeError, "reservation only"):
                                    t.app.m2_journal.submit(t.request())
                            else:
                                t.app.m2_journal.submit(t.request())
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

const fs = require("node:fs");
const listing = page => page.locator(".m1p-draft + .m2-listing:visible");
const dry = route + "/dry-run";
const validation = route + "/validate";
const reconcile = route + "/reconcile";
const accepted = "SIMULATED_DRY_RUN_ACCEPTED";
const terminal = "SIMULATED_DRY_RUN_FAILED_TERMINAL";
const uncertain = "SIMULATED_SUBMIT_UNCERTAIN";

function allowed(url, method, origin) {
  const u = new URL(url);
  return u.origin === origin && (method === "GET" || (method === "POST"
    && [dry, validation, reconcile].includes(u.pathname) && !u.search));
}

function verifyPost(req) {
  const pathname = new URL(req.url()).pathname;
  const data = req.postDataJSON();
  assert.equal(req.headers()["content-type"], "application/json");
  assert.equal(req.headers()["x-dt-local"], "1");
  const fields = ["screening", "decision_id", "preview_sha256", "edits", "policy_selections"];
  if (pathname === dry) {
    fields.push("idempotency_key");
    assert.match(data.idempotency_key, /^[a-zA-Z0-9_-]{1,64}$/);
  }
  assert.deepEqual(Object.keys(data).sort(), (pathname === reconcile ? ["screening", "envelope_id"] : fields).sort());
  assert.match(data.screening, /^[0-9a-f]{32}$/);
  if (pathname === reconcile) assert.match(data.envelope_id, /^[0-9a-f]{32}$/);
  return data;
}

async function activate(control, mobile) {
  if (mobile) await control.tap();
  else {
    await control.focus();
    await control.press("Enter");
  }
}

async function openListing(page, screen, mobile = false) {
  await page.evaluate(id => openTask(id, true), screen);
  const panel = listing(page);
  const entry = panel.locator(".m2-entry");
  await entry.waitFor();
  if (await entry.getAttribute("aria-expanded") !== "true") await activate(entry, mobile);
  await panel.locator(".m2-notice").waitFor();
  return panel;
}

const policyNames = ["cod_fulfilment", "returns_policy", "warranty_policy", "delivery_sla", "category_certification"];
async function choosePolicies(panel) {
  for (const name of policyNames) {
    await panel.locator("[name=" + name + "]").selectOption({index: 1});
  }
}

async function validateListing(panel, mobile = false) {
  await activate(panel.locator(".m2-validate"), mobile);
  await panel.locator(".m2-simulate").waitFor();
}

async function simulateListing(panel, mobile = false) {
  await activate(panel.locator(".m2-simulate"), mobile);
  await panel.locator(".m2-receipts").filter({hasText: accepted}).waitFor();
}

async function snapshot(panel) {
  return panel.evaluate(node => {
    for (const detail of node.querySelectorAll("details")) detail.open = true;
    const visible = selector => [...node.querySelectorAll(selector)].filter(el =>
      el.getClientRects().length && getComputedStyle(el).visibility === "visible");
    return {
      text: node.innerText,
      fields: Object.fromEntries(visible("[data-path]").map(el => [el.dataset.path, el.innerText])),
      labels: visible("h5, strong, summary, p").map(el => el.innerText),
      actions: visible("button, a, [role=button]").map(el => ({name: el.innerText, enabled: !el.disabled})),
      choices: visible("select").map(el => ({name: el.name, selected: el.selectedOptions[0]?.text,
        value: el.value, enabled: !el.disabled, options: [...el.options].map(o => o.text)}))
    };
  });
}

function guardSnapshot(data, stopped) {
  const {fields, text, actions, choices} = data;
  assert.ok(text.includes("Simulated · Not Published") && text.includes("未核实生成"));
  assert.equal(fields["attempt.0.outcome"], accepted);
  assert.equal(fields["attempt.0.lifecycle_state"], stopped ? "HISTORICAL" : "CURRENT");
  assert.equal(fields["attempt.0.reuse_allowed"], String(!stopped));
  assert.ok(actions.filter(a => a.enabled).every(a => a.name === "收起上架资料"));
  assert.ok(choices.every(c => !c.enabled));
  if (stopped) {
    assert.ok(text.includes("ELIMINATE_RED_LINE") && text.includes("禁止复用"));
    assert.equal(choices.length, 0);
  } else {
    assert.ok(text.includes("MANIFEST_SPEC_ONLY") && text.includes("PHP ") && text.includes("库存 0"));
    assert.equal(fields["section_readback.2.2.generation_receipt_present"], "false");
    assert.equal(Object.keys(fields).filter(key => /^section_readback\.2\.2\.modules\.\d+\.module$/.test(key)).length, 13);
    assert.ok(policyNames.every(name => choices.find(c => c.name === name)?.value));
  }
  assert.equal(JSON.parse(fields.history)[0].outcome, accepted);
  const rows = JSON.parse(fields["attempt.0.payload.fields"]);
  assert.ok(rows.length > 20);
  for (const [i, row] of rows.entries()) {
    const at = "attempt.0.fields." + i + ".";
    for (const [field, value] of Object.entries({...row, returned: row.proposed, status: "MATCH", reason: null})) {
      assert.equal(fields[at + field], typeof value === "string" ? value : JSON.stringify(value), at + field);
    }
  }
}

async function exportSnapshot(panel, dir, stopped) {
  const data = await snapshot(panel);
  guardSnapshot(data, stopped);
  for (const fault of [
    copy => { copy.text = copy.text.replaceAll("Simulated · Not Published", ""); },
    copy => { copy.fields["attempt.0.fields.0.returned"] = "wrong"; },
    copy => { copy.actions.push({name: "Publish", enabled: true}); },
    copy => { copy.fields["attempt.0.reuse_allowed"] = String(stopped); }
  ]) {
    const copy = structuredClone(data);
    fault(copy);
    assert.throws(() => guardSnapshot(copy, stopped));
  }
  const file = path.join(dir, stopped ? "pass-2" : "pass-1");
  fs.mkdirSync(dir, {recursive: true});
  fs.writeFileSync(file + ".json", JSON.stringify(data, null, 2) + "\n");
  fs.writeFileSync(file + ".txt", data.text + "\n");
  check(true, file + " rendered receipt, action, field and seeded fault checks");
  return data.fields["attempt.0.receipt.receipt_sha256"];
}

async function accessibility(page, panel, mobile) {
  for (const scheme of ["light", "dark"]) {
    await page.emulateMedia({colorScheme: scheme, reducedMotion: "reduce"});
    await panel.locator(".m2-undo").focus();
    await page.keyboard.press("Tab");
    const result = await panel.evaluate(root => {
      const el = document.activeElement;
      const css = getComputedStyle(el);
      const canvas = document.createElement("canvas").getContext("2d");
      canvas.fillStyle = css.outlineColor;
      canvas.fillRect(0, 0, 1, 1);
      return {width: innerWidth, height: innerHeight, dark: matchMedia("(prefers-color-scheme: dark)").matches,
        focus: el.matches(".m2-simulate") && css.outlineStyle !== "none" && parseFloat(css.outlineWidth) > 0,
        alpha: canvas.getImageData(0, 0, 1, 1).data[3], motion: css.transitionDuration,
        targets: [...root.querySelectorAll("button, select, summary")].filter(e => e.getClientRects().length)
          .every(e => e.offsetWidth >= 44 && e.offsetHeight >= 44),
        overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth};
    });
    check(result.dark === (scheme === "dark") && result.focus && result.alpha > 0 && result.motion === "0s"
      && result.targets && result.overflow <= 0 && result.width === (mobile ? 390 : 1366)
      && result.height === (mobile ? 844 : 768), scheme + " " + JSON.stringify(result));
  }
}
// A local denial must not reach the journal. Other delays hold a real response.
async function delayed(page, url, trigger, advance, fault = false) {
  let intercepted = false;
  const held = Promise.withResolvers();
  const release = Promise.withResolvers();
  const delivered = Promise.withResolvers();
  await page.route(url, async interception => {
    try {
      intercepted = true;
      const response = fault === "local-429" ? null : await interception.fetch();
      if (response) assert.equal(response.status(), 200);
      held.resolve();
      await release.promise;
      if (fault) await interception.fulfill({status: 429, json: {error: {code: "late_error"}}});
      else await interception.fulfill({response});
      delivered.resolve();
    } catch (e) { held.reject(e); delivered.reject(e); }
  }, {times: 1});
  try {
    await trigger();
    const timer = setTimeout(() => held.reject(new Error("no intercepted response for " + url)), 15000);
    try { await held.promise; } finally { clearTimeout(timer); }
    await advance();
  } finally {
    release.resolve();
    if (intercepted) await delivered.promise;
  }
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
}

async function exercise(page, origin, command, mobile, dir) {
  const posts = [];
  const lookups = [];
  page.on("request", req => {
    if (req.method() === "POST") {
      try { posts.push({url: new URL(req.url()).pathname, body: verifyPost(req)}); }
      catch (e) { errors.push(e.message); }
    }
    const key = new URL(req.url()).searchParams.get("idempotency_key");
    if (key) lookups.push(key);
  });
  const submissions = () => posts.filter(p => p.url === dry);
  const pendingKey = () => panel.evaluate(node => {
    const field = name => node.querySelector('[data-path="' + name + '"]').textContent;
    return JSON.stringify(["m2-attempt", context.session.profile, field("workspace_id"), field("loop_product_id"),
      field("screening"), field("current_decision_id"), field("preview_sha256")]);
  });
  const pending = key => page.evaluate(k => JSON.parse(sessionStorage.getItem(k)), key);
  const panel = listing(page);
  const validate = panel.locator(".m2-validate");
  const simulate = panel.locator(".m2-simulate");
  const summary = panel.locator(".m2-summary");
  const notice = panel.locator(".m2-notice");
  const history = panel.locator(".m2-receipts");
  const choices = panel.locator("select");
  const values = () => choices.evaluateAll(nodes => nodes.map(n => n.value));
  const focused = locator => locator.evaluate(n => n === document.activeElement);
  const waitText = (node, hasText) => node.filter({hasText}).waitFor();
  async function open(info, ready = false) {
    await page.goto(origin);
    await page.waitForFunction(profile => context.session?.profile === profile, info.profile);
    await openListing(page, info.screen, mobile);
    if (ready) {
      await choosePolicies(panel);
      await validateListing(panel, mobile);
    }
  }
  const info = await command();
  await open(info, true);
  check(await simulate.count() === 1, "one action after current validation");
  await accessibility(page, panel, mobile);
  for (const name of ["title_choice_id", "cod_fulfilment", "price"]) {
    const input = name === "price" ? choices.nth(1) : panel.locator("[name=" + name + "]");
    const original = await input.inputValue();
    await input.selectOption({index: original ? 0 : 1});
    check(!await simulate.count(), name + " invalidates immediately");
    await input.selectOption(original);
    assert.equal(await simulate.count(), 0);
    await validateListing(panel, mobile);
  }
  const before = await values();
  if (mobile) {
    await simulateListing(panel, true);
    check(submissions().length === 1 && !await simulate.count(), "touch submits once");
    return;
  }

  for (const code of [401, 429, 0]) {
    await page.route(origin + validation, r => code ? r.fulfill({status: code, json: {error: {code: "denied"}}})
      : r.abort("internetdisconnected"), {times: 1});
    await validate.click();
    await waitText(summary, code ? String(code) : "核对失败");
    assert.deepEqual(await values(), before);
    check(await focused(summary) && !await simulate.count() && !await panel.locator(".m2-result").count(),
      "validation " + (code || "loss") + " preserves inputs and error focus");
  }
  for (const fault of [false, true]) {
    await delayed(page, origin + validation, () => validate.click(), async () => {
      await panel.locator("[name=cod_fulfilment]").selectOption({index: 0});
      await validate.click();
      await waitText(summary, "422");
    }, fault);
    check(await focused(summary) && (await summary.innerText()).includes("422") && !await simulate.count(),
      "late validation " + (fault ? "error" : "success") + " cannot replace current 422");
    await choosePolicies(panel);
  }
  await validateListing(panel);
  await delayed(page, origin + dry, () => simulate.evaluate(button => { button.click(); button.click(); }),
    async () => assert.equal(await simulate.count(), 0));
  await waitText(history, accepted);
  check(submissions().length === 1 && !await simulate.count(), "in-flight and settled double-submit lock");
  const raw = panel.locator('[data-path="history"]');
  const live = JSON.parse(await raw.textContent());
  check(live[0]?.outcome === accepted && await raw.getAttribute("aria-label") === "历史原始记录"
    && await raw.evaluate(n => n.tabIndex === 0), "live raw history is current and keyboard accessible");
  await page.evaluate(() => sessionStorage.clear());
  await open(info);
  await waitText(history, accepted);
  assert.equal(live[0].created, true);
  assert.deepEqual(JSON.parse(await raw.textContent()), [{...live[0], created: false}]);
  assert.deepEqual(await values(), before);
  check(await validate.isDisabled(), "cold reload restores locked receipt choices without session storage");
  const rejected = await panel.evaluate(node => {
    const record = JSON.parse(node.querySelector('[data-path="history"]').textContent)[0];
    const {binding, preview_sha256} = record.receipt.envelope.payload;
    const view = {binding, preview_sha256};
    const matches = item => m2AttemptMatches(item, view, record.idempotency_key, record.envelope_id);
    const faults = [
      item => { item.receipt.envelope.payload.preview_sha256 = "0".repeat(64); },
      item => { item.receipt.fields[0].returned = "wrong"; },
      item => { item.receipt.provider_called = true; },
      item => { item.receipt.fields.pop(); },
      item => { item.envelope_id = "wrong"; },
      ...["screening", "loop_product_id", "decision_id", "decision_revision"].map(key =>
        item => { item.receipt.envelope.payload.binding[key] = "wrong"; })
    ];
    return matches(record) && faults.every(mutate => {
      const item = structuredClone(record);
      mutate(item);
      return !matches(item);
    });
  });
  check(rejected, "receipt guard rejects nine seeded scope, readback and authorization faults");
  const digest = await exportSnapshot(panel, dir, false);
  const stopped = await command("stop");
  await open(stopped);
  assert.equal(await exportSnapshot(panel, dir, true), digest);
  check(!!digest && submissions().length === 1, "same receipt after stop, no duplicate");

  for (const code of [401, 429, 409, 422, 0, 503, "lost-result"]) {
    const active = await command("fresh");
    await open(active, true);
    if (code === 409) await command("preview");
    else if (code === 422) await command("expire");
    else await page.route(origin + dry, async r => {
      if (code === "lost-result") {
        const result = await r.fetch();
        assert.equal(result.status(), 200);
      }
      if (!code || code === "lost-result") return r.abort("internetdisconnected");
      return r.fulfill({status: code, json: {error: {code: "denied"}}});
    }, {times: 1});
    const count = submissions().length;
    const key = await pendingKey();
    const priorLookups = lookups.length;
    await simulate.click();
    if (code === "lost-result") await waitText(history, accepted);
    else await waitText(notice, code && code < 500 ? String(code) : "未查到");
    assert.deepEqual(await values(), before);
    assert.equal(submissions().length, count + 1);
    if (!code || code === "lost-result") assert.equal(lookups.at(-1), submissions().at(-1).body.idempotency_key);
    check(!await simulate.count() && await focused(notice) && !await panel.locator(".m2-result").count()
      && (code === "lost-result" || !(await history.innerText()).includes(accepted)),
      "submission " + (code || "offline") + " remains locked with scoped feedback");
    if (!code || code === 503) {
      assert.equal(await pending(key), submissions().at(-1).body.idempotency_key);
      await open(active);
      await waitText(notice, "未查到");
      check(!await simulate.count() && await validate.isDisabled() && submissions().length === count + 1,
        (code || "offline") + " stays locked across reload");
      await command("preview");
      await open(active);
      check(await pendingKey() !== key && await validate.isEnabled() && !await pending(await pendingKey())
        && submissions().length === count + 1, "P2 does not inherit unresolved P1");
    } else if (code !== "lost-result") {
      assert.match(await notice.innerText(), /本次未提交/);
      if (code === 409) assert.match(await notice.innerText(), /STALE_PREVIEW/);
      check(await pending(key) === null && await validate.isDisabled() && lookups.length === priorLookups
        && !await panel.locator(".m2-lookup").count(), code + " clears pending without blind retry");
      if (code === 422) continue;
      await open(active);
      check(await validate.isEnabled() && submissions().length === count + 1, code + " same-profile reload unlocks");
      if (code === 409) {
        assert.notEqual(await pendingKey(), key);
        await choosePolicies(panel);
        await validateListing(panel);
        await simulateListing(panel);
        check(JSON.parse(await raw.textContent())[0]?.outcome === accepted && submissions().length === count + 2,
          "refreshed P2 validates and simulates once with immediate raw history");
      }
    } else {
      await command("preview");
      await open(active);
      await waitText(history, "HISTORICAL · 禁止复用");
      check((await history.innerText()).includes(accepted) && await validate.isDisabled()
        && !await panel.locator("select:enabled").count() && !await simulate.count()
        && submissions().length === count + 1 && (await notice.innerText()).includes("禁止重复提交"),
        "historical acceptance locks edits and duplicate submission after preview refresh");
    }
  }

  for (const kind of ["crash", "uncertain", "partial", "terminal"]) {
    const active = await command(kind);
    await open(active);
    if (kind === "uncertain") {
      const key = await pendingKey();
      const priorLookups = lookups.length;
      await page.evaluate(k => sessionStorage.setItem(k, JSON.stringify("stale-key")), key);
      await open(active);
      check(await panel.locator(".m2-reconcile").isVisible() && await pending(key) === null
        && lookups.length === priorLookups, "server uncertainty overrides stale pending key on reload");
    }
    const count = submissions().length;
    if (kind === "crash" || kind === "uncertain") {
      await waitText(history, uncertain);
      const id = await panel.locator('[data-path="attempt.0.envelope_id"]').innerText();
      const recover = panel.locator(".m2-reconcile");
      assert.equal(await panel.locator(".m2-stage button:enabled").count(), 1);
      await recover.click();
      await recover.waitFor();
      assert.deepEqual(posts.at(-1), {url: reconcile, body: {screening: info.screen, envelope_id: id}});
      check(await validate.isDisabled() && !await simulate.count() && submissions().length === count,
        kind + " retains envelope, reconcile only, no extra submission");
      if (kind === "crash") {
        await command("proof");
        await recover.click();
        await waitText(history, accepted);
        check(!await recover.count() && submissions().length === count, "proven resolution without resubmission");
      }
    } else {
      await waitText(history, terminal);
      assert.match(await history.innerText(), /MISSING/);
      await panel.locator(".m2-new-intent").click();
      assert.equal(await simulate.count(), 0);
      await choosePolicies(panel);
      await validateListing(panel);
      await simulateListing(panel);
      check(submissions().length === count + 1 && submissions().at(-1).body.idempotency_key !== "wave7_dry-run",
        kind + " requires explicit intent, revalidation and fresh key");
    }
  }
  await open(await command("renewal"));
  await waitText(notice, "RENEWAL_PENDING");
  assert.equal(await choices.count(), 0);
  await open(await command("defer"));
  await waitText(notice, "INELIGIBLE_DECISION");
  check(!await choices.count() && (await history.innerText()).includes("HISTORICAL"), "renewal and defer read-only history");

  for (const loss of ["lost-result", "offline", 503]) {
    const active = await command("terminal");
    await open(active);
    const scope = await pendingKey();
    const [prior] = JSON.parse(await raw.textContent());
    assert.equal(prior.outcome, terminal);
    await panel.locator(".m2-new-intent").click();
    assert.equal(await simulate.count(), 0);
    await choosePolicies(panel);
    await validateListing(panel);
    const count = posts.length;
    const start = lookups.length;
    await page.route(origin + dry, async request => {
      if (loss === 503) return request.fulfill({status: 503, json: {error: {code: "unavailable"}}});
      if (loss === "lost-result") assert.equal((await request.fetch()).status(), 200);
      await request.abort("internetdisconnected");
    }, {times: 1});
    await simulate.click();
    await waitText(notice, loss === "lost-result" ? "模拟已完成" : "未查到");
    const key = submissions().at(-1).body.idempotency_key;
    assert.notEqual(key, prior.idempotency_key);
    assert.deepEqual(lookups.slice(start), [key]);
    if (loss === "lost-result") {
      const [latest, previous, ...extra] = JSON.parse(await raw.textContent());
      assert.deepEqual(previous, prior);
      assert.equal(extra.length, 0);
      assert.notEqual(latest.envelope_id, prior.envelope_id);
      assert.equal(latest.idempotency_key, key);
      const text = await history.innerText();
      check(latest.outcome === accepted && text.includes(accepted) && text.indexOf(accepted) < text.indexOf(terminal)
        && await pending(scope) === null && posts.length === count + 1 && !await simulate.count(),
        "terminal A then committed B with lost reply recovers B above A by key once without reload");
    } else {
      assert.equal(await pending(scope), key);
      await open(active);
      await waitText(notice, "未查到");
      assert.equal(await pendingKey(), scope);
      assert.deepEqual(lookups.slice(start), [key, key]);
      assert.deepEqual(JSON.parse(await raw.textContent()), [prior]);
      check(await pending(scope) === key && await panel.locator(".m2-lookup").isEnabled()
        && await panel.locator(".m2-stage button:enabled").count() === 1 && await validate.isDisabled()
        && !await panel.locator(".m2-new-intent, .m2-simulate, select:enabled").count() && posts.length === count + 1,
        "terminal A then uncommitted B " + loss + " retains B and allows lookup only on same preview reload");
    }
  }

  for (const replacement of [null, "replacement-key"]) {
    const active = await command("fresh");
    await open(active, true);
    const scope = await pendingKey();
    const entry = panel.locator(".m2-entry");
    const count = posts.length;
    const start = lookups.length;
    await delayed(page, origin + dry, () => simulate.click(), async () => {
      assert.equal(await pending(scope), submissions().at(-1).body.idempotency_key);
      await entry.click();
      assert.equal(await entry.getAttribute("aria-expanded"), "false");
      if (replacement) await page.evaluate(([k, value]) => sessionStorage.setItem(k, JSON.stringify(value)),
        [scope, replacement]);
    }, "local-429");
    assert.equal(await pending(scope), replacement);
    assert.ok(await focused(entry) && !await notice.count());
    const response = page.waitForResponse(origin + route + "?screening=" + active.screen);
    await entry.click();
    assert.deepEqual((await (await response).json()).history, []);
    await waitText(notice, replacement ? "未查到" : "请先核对");
    assert.equal(await pendingKey(), scope);
    assert.equal(await pending(scope), replacement);
    assert.deepEqual(lookups.slice(start), replacement ? [replacement] : []);
    check(await validate.isEnabled() === !replacement && !await simulate.count() && posts.length === count + 1
      && !(await notice.innerText()).includes("429"), "local 429 after collapse leaves no history or stale feedback, "
      + (replacement ? "preserves replacement key" : "unlocks same-scope validation without retry"));
  }

  for (const endpoint of [route, dry]) {
    for (const fault of [false, true]) {
      const first = await command("fresh");
      await open(first, true);
      const entry = panel.locator(".m2-entry");
      if (endpoint === route) await entry.click();
      const url = origin + endpoint + (endpoint === route ? "?screening=" + first.screen : "");
      await delayed(page, url, () => (endpoint === route ? entry : simulate).click(), async () => {
        const next = await command("stop");
        await openListing(page, next.screen);
        await waitText(notice, "ELIMINATE_RED_LINE");
        await notice.focus();
      }, fault);
      check(await focused(notice) && (await notice.innerText()).includes("ELIMINATE_RED_LINE")
        && !await choices.count() && !await simulate.count(), endpoint + " late " + (fault ? "error" : "success")
        + " cannot restore Pass 1 or steal focus");
    }
  }
}

async function run(mobile, dir) {
  const plan = qa.refuseUnsafe(process.argv.slice(2));
  const python = qa.requireServerInputs();
  let profile, browser, child, done;
  try {
    profile = qa.createProfile(plan, "m2-c");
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
    check(!allowed("https://invalid.example/", "GET", origin) && !allowed(origin + route + "/publish", "POST", origin),
      "guard rejects seeded foreign URL and live action");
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
    await exercise(page, origin, command, mobile, dir);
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
module.exports = {listing, openListing, activate, choosePolicies, validateListing, simulateListing, snapshot,
  exportSnapshot, guardSnapshot, allowed, verifyPost, accessibility};

if (require.main === module) (async () => {
  qa.refuseUnsafe(process.argv.slice(2));
  const output = process.env.DT_M2C_SNAPSHOTS;
  const dir = output || fs.mkdtempSync(path.join(os.tmpdir(), "m2-c-snapshots-"));
  try {
    await run(false, dir);
    await run(true, dir);
  } finally {
    if (!output) {
      fs.rmSync(dir, {recursive: true, force: true});
      check(!fs.existsSync(dir), "removed temporary snapshot directory");
    }
  }
  check(!errors.length, "zero external requests or unexpected operations");
  console.log(JSON.stringify({checks, externalRequests: errors.length, helpers: Object.keys(module.exports)}));
})().catch(error => { console.error(error, errors); process.exitCode = 1; });
