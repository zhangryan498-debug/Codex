"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");
const readline = require("node:readline");
const {spawn} = require("node:child_process");
const qa = require("./qa-isolation.cjs");
const {listing, openListing, activate, choosePolicies, validateListing, simulateListing, snapshot,
  exportSnapshot, guardSnapshot, allowed, verifyPost, accessibility} = require("./verify-m2-recovery.cjs");

const modules = process.env.DT_QA_NODE_MODULES || path.join(os.homedir(), ".cache", "codex-runtimes",
  "codex-primary-runtime", "dependencies", "node", "node_modules");
const {chromium} = require(path.join(modules, "playwright"));
const executablePath = process.env.DT_QA_CHROME || process.env.DT_QA_BROWSER ||
  "C:/Program Files/Google/Chrome/Application/chrome.exe";
const route = "/api/m2/listing";
const dry = route + "/dry-run";
const validate = route + "/validate";
const reconcile = route + "/reconcile";
const accepted = "SIMULATED_DRY_RUN_ACCEPTED";
const uncertain = "SIMULATED_SUBMIT_UNCERTAIN";
const historical = "M2_BLOCKED_HISTORICAL";
const ineligible = "M2_BLOCKED_INELIGIBLE_DECISION";
const root = process.env.DT_M2R_ROOT;
const policies = ["cod_fulfilment", "returns_policy", "warranty_policy", "delivery_sla", "category_certification"];

function parity(data, view) {
  const expected = {};
  function facts(prefix, object) {
    for (const [key, value] of Object.entries(object)) {
      expected[prefix + key] = typeof value === "string" ? value : JSON.stringify(value);
    }
  }
  const {section_readback, ...meta} = view;
  facts("", meta);
  for (const section of ["2.1", "2.2", "2.3", "2.4"]) {
    const value = section_readback[section];
    const prefix = "section_readback." + section + ".";
    if (!value) {
      facts(prefix, {missing: "资料未知 · " +
        (view.blockers.find(b => b.path === section)?.reason || view.reason || "unknown")});
      continue;
    }
    for (const [key, item] of Object.entries(value)) {
      if (["fields", "rows", "modules", "slots"].includes(key)) {
        for (const [index, row] of Object.entries(item)) facts(prefix + key + "." + index + ".", row);
      } else if (key === "cover") {
        facts(prefix + "cover.", item);
      } else {
        facts(prefix, {[key]: item});
      }
    }
  }
  for (const [index, item] of view.history.entries()) {
    const prefix = "attempt." + index + ".";
    const {receipt, ...identity} = item;
    facts(prefix, identity);
    if (!receipt) continue;
    const {envelope, fields, ...flags} = receipt;
    const {payload} = envelope;
    facts(prefix + "receipt.", {...flags, canonical_payload_sha256: envelope.payload_sha256,
      preview_sha256: payload.preview_sha256, binding_sha256: payload.source_pins.binding_sha256,
      source_fingerprint_sha256: payload.source_pins.fingerprint_sha256, section_sha256: payload.section_sha256});
    facts(prefix + "payload.", payload);
    fields.forEach((row, i) => facts(prefix + "fields." + i + ".", row));
  }
  assert.deepEqual(Object.keys(data.fields).sort(), Object.keys(expected).sort());
  for (const [key, value] of Object.entries(expected)) assert.equal(data.fields[key], value, key);
  return Object.keys(expected).length;
}

const focusIs = control => control.evaluate(el => el === document.activeElement);

async function runBrowser(origin, command, mobile) {
  const profile = fs.mkdtempSync(path.join(root, "browser-"));
  let browser;
  const errors = [];
  try {
    browser = await chromium.launchPersistentContext(profile, {
      executablePath, headless: true, serviceWorkers: "block", reducedMotion: "reduce",
      viewport: mobile ? {width: 390, height: 844} : {width: 1366, height: 768},
      hasTouch: mobile, isMobile: mobile,
      args: ["--disable-background-networking", "--disable-component-update", "--disable-sync",
        "--no-first-run", "--no-proxy-server", "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"],
    });
    const permit = (url, method) => allowed(url, method, origin) ||
      (method === "POST" && ["/api/m1/decision", "/api/m1/draft"].some(p => url === origin + p));
    assert.ok(!permit("https://invalid.example/", "GET") && !permit(origin + route + "/publish", "POST"));
    await browser.route("**/*", interception => {
      const req = interception.request();
      if (permit(req.url(), req.method())) return interception.continue();
      errors.push(req.method() + " " + req.url());
      return interception.abort();
    });
    const page = await browser.newPage();
    page.setDefaultTimeout(12000);
    page.on("pageerror", error => errors.push(error.message));
    const posts = [];
    page.on("request", request => {
      if (request.method() === "POST" && request.url().startsWith(origin + route + "/")) {
        try { posts.push({url: new URL(request.url()).pathname, body: verifyPost(request)}); }
        catch (error) { errors.push(error.message); }
      }
    });
    const panel = listing(page);
    const notice = panel.locator(".m2-notice");
    const summary = panel.locator(".m2-summary");
    const history = panel.locator(".m2-receipts");
    const values = () => panel.locator("select").evaluateAll(nodes => nodes.map(n => n.value));
    const getPath = screen => route + "?screening=" + screen;
    async function open(info) {
      await page.goto(origin);
      await page.waitForFunction(name => context.session?.profile === name, info.profile);
      await openListing(page, info.screen, mobile);
    }
    async function api(pathname, body, readOnly = true) {
      return command("api", {path: pathname, body, method: body ? "POST" : "GET", read_only: readOnly});
    }
    async function get(screen, key) {
      const [status, data] = await api(getPath(screen) + (key ? "&idempotency_key=" + key : ""));
      assert.equal(status, 200, JSON.stringify(data));
      return data;
    }
    async function denied(pathname, body, status, code) {
      const [actual, response] = await api(pathname, body);
      assert.equal(actual, status, JSON.stringify(response));
      assert.deepEqual(Object.keys(response), ["error"]);
      assert.deepEqual(Object.keys(response.error).sort(), ["code", "message"]);
      assert.equal(response.error.code, code);
      assert.ok(response.error.message && !response.error.message.includes(root));
    }
    async function compare(screen, stopped, dir) {
      const data = await snapshot(panel);
      const view = await get(screen);
      guardSnapshot(data, stopped);
      const count = parity(data, view);
      assert.throws(() => parity({...data, fields: {...data.fields, history: "[]"}}, view));
      if (dir) await exportSnapshot(panel, dir, stopped);
      console.log("PASS", stopped ? "historical" : "active", "API/DOM field parity", count);
      return view;
    }
    async function prepare(info) {
      await page.goto(origin);
      await page.waitForFunction(name => context.session?.profile === name, info.profile);
      await page.evaluate(id => openTask(id, true), info.screen);
      await page.locator(".m1c-panel input[value=prepare]").check();
      await page.locator(".m1c-panel textarea").fill("Reviewed the synthetic PH desk pouch.");
      await activate(page.locator(".m1c-panel .m1c-button.primary"), mobile);
      await page.locator('.m1c-panel[data-m1c-state="saved"]').waitFor();
      await activate(page.locator('.m1p-draft[data-m1p-state="idle"][data-m1p-verified="true"] .m1p-prepare:enabled'), mobile);
      await page.locator('.m1p-card[data-draft-state="CURRENT"][data-reuse-allowed="true"]').waitFor();
      return command("prepare-sources");
    }
    async function stage() {
      const initial = await command("fresh");
      const info = await prepare(initial);
      await openListing(page, info.screen, mobile);
      const view = await get(info.screen);
      assert.ok(view.eligible && view.can_reuse);
      assert.deepEqual(Object.keys(view.section_readback).sort(), ["2.1", "2.2", "2.3", "2.4"]);
      assert.equal(view.section_readback["2.1"].status, "VALID");
      assert.equal(view.section_readback["2.2"].manifest_status, "MANIFEST_SPEC_ONLY");
      assert.equal(view.section_readback["2.3"].status, "VALID");
      assert.ok(view.section_readback["2.3"].rows.length >= 2);
      assert.ok(view.section_readback["2.3"].rows.some(row => row.stock === 0));
      assert.deepEqual(Object.keys(view.section_readback["2.4"].slots).sort(), [...policies].sort());
      assert.ok((await values()).every(value => value === ""));
      assert.equal(await panel.locator(".m2-simulate").count(), 0);
      await choosePolicies(panel);
      await validateListing(panel, mobile);
      await accessibility(page, panel, mobile);
      await simulateListing(panel, mobile);
      assert.equal(posts.filter(post => post.url === dry).length, 1);
      assert.equal(await panel.locator(".m2-simulate").count(), 0);
      return {info, sent: posts.find(post => post.url === dry).body};
    }

    const {info, sent} = await stage();
    if (mobile) {
      await open(info);
      await compare(info.screen, false);
      console.log("PASS 390x844 touch, one accepted simulation");
      assert.deepEqual(errors, []);
      return;
    }
    const [first] = (await get(info.screen, sent.idempotency_key)).history;
    assert.equal(first.outcome, accepted);
    assert.equal(first.receipt.mode, "offline");
    assert.equal(first.receipt.simulated_only, true);
    assert.equal(first.receipt.receipt_kind, "SIMULATED_OFFLINE_DRY_RUN_RECEIPT");
    for (const flag of ["listing_publish_allowed", "execution_authorized", "provider_called", "model_called",
      "native_review_verified", "platform_policy_verified"]) assert.equal(first.receipt[flag], false, flag);
    for (const map of ["provider_api_mapping", "provider_dom_mapping"]) assert.equal(first.receipt[map], null, map);
    assert.deepEqual(Object.values(first.receipt.envelope.payload.section_sha256).length, 4);
    const baseline = await command("ledger");
    assert.equal(Object.keys(baseline.journal).length, 2);
    const restarted = await command("restart");
    await open(restarted);
    const recovery = {screening: info.screen, envelope_id: first.envelope_id};
    for (const [pathname, body] of [[reconcile, recovery], [dry, sent]]) {
      const [code, replay] = await api(pathname, body);
      assert.equal(code, 200);
      assert.equal(replay.created, false);
      assert.deepEqual(replay.receipt, first.receipt);
    }
    assert.deepEqual(await command("ledger"), baseline);
    const snapshots = path.join(root, "snapshots");
    await compare(info.screen, false, snapshots);
    console.log("PASS restart, byte-identical receipt and zero writes for reconcile and settled replay");
    const next = await command("red-line");
    const old = {...sent, screening: next.screen};
    await denied(dry, old, 422, ineligible);
    await denied(reconcile, {...recovery, screening: next.screen}, 422, ineligible);
    const stop = await command("stop");
    await open(await command("restart"));
    const stoppedView = await compare(next.screen, true, snapshots);
    assert.equal(stoppedView.reason, "ELIMINATE_RED_LINE");
    assert.equal(stoppedView.can_reuse, false);
    assert.equal(stoppedView.eligible, false);
    assert.equal(stoppedView.drafts.length, 1);
    assert.equal(stoppedView.drafts[0].draft_state, "HISTORICAL");
    assert.equal(stoppedView.drafts[0].reuse_allowed, false);
    assert.deepEqual(stoppedView.history, [{...first, lifecycle_state: "HISTORICAL", reuse_allowed: false, created: false}]);
    for (const key of [sent.idempotency_key, "never-admitted"]) {
      const payload = {...old, idempotency_key: key};
      await denied(dry, payload, 409, historical);
      await denied(dry, {...payload, decision_id: stop.decision_id}, 422, ineligible);
      await denied(dry, {...sent, idempotency_key: key}, 409, "m1_conflict");
    }
    await denied(reconcile, {...recovery, screening: next.screen}, 409, historical);
    await denied(getPath(info.screen), undefined, 409, "m1_conflict");
    const after = await command("ledger");
    assert.deepEqual(after, {...baseline, decisions: [baseline.decisions[0], stop]});
    assert.equal(stop.decision_revision, 2);
    assert.equal(stop.actor_choice, null);
    assert.equal(stop.system_block, "ELIMINATE_RED_LINE");
    assert.equal(stop.parent_decision_id, sent.decision_id);
    assert.deepEqual(stop.hit_gates, ["unstable_supply"]);
    assert.deepEqual(stop.system_evidence_refs, ["SYN-supply-review-2"]);
    console.log("PASS immutable post-stop ledger", JSON.stringify({draft: after.draft, journal: after.journal,
      linked_decisions: 2, historical_drafts: 1, historical_simulations: 1, reusable_drafts: 0,
      reusable_simulations: 0, new_attempts: 0}));

    // Same synthetic SKU, distinct profile. The prior envelope cannot be reconciled here.
    const separate = await command("fresh", {prepared: true});
    assert.notEqual(separate.profile, info.profile);
    assert.deepEqual(separate.seller, info.seller);
    await open(separate);
    await denied(getPath(next.screen), undefined, 409, "m1_conflict");
    await denied(reconcile, recovery, 422, "m2_invalid_evidence");
    assert.deepEqual((await get(separate.screen)).history, []);
    console.log("PASS cross-profile denial for identical SKU");

    // Hold genuine validation GET/POST data through a later scope change. A late
    // reply must not replace a current error, enable simulation, or take focus.
    for (const [endpoint, lateError] of [[route, false], [validate, false], [validate, true], [dry, false], [dry, true]]) {
      const active = await command("fresh", {prepared: true});
      await open(active);
      await choosePolicies(panel);
      if (endpoint === route) await activate(panel.locator(".m2-entry"), mobile);
      if (endpoint === dry) await validateListing(panel, mobile);
      const address = origin + (endpoint === route ? getPath(active.screen) : endpoint);
      const action = endpoint === route ? ".m2-entry" : endpoint === dry ? ".m2-simulate" : ".m2-validate";
      const held = Promise.withResolvers();
      const release = Promise.withResolvers();
      const delivered = Promise.withResolvers();
      await page.route(address, async interception => {
        try {
          const response = await interception.fetch();
          assert.equal(response.status(), 200);
          held.resolve();
          await release.promise;
          if (lateError) await interception.fulfill({status: 429, json: {error: {code: "late_error"}}});
          else await interception.fulfill({response});
          delivered.resolve();
        } catch (error) {
          held.reject(error);
          delivered.reject(error);
        }
      }, {times: 1});
      delivered.promise.catch(() => {});
      let deadline;
      try {
        await activate(panel.locator(action), mobile);
        await Promise.race([held.promise, new Promise((_, reject) => {
          deadline = setTimeout(() => reject(new Error("Delayed response was not held")), 12000);
        })]);
        const advanced = await command("red-line");
        await command("stop");
        await openListing(page, advanced.screen);
        await notice.filter({hasText: "ELIMINATE_RED_LINE"}).waitFor();
        await notice.focus();
      } finally {
        clearTimeout(deadline);
        release.resolve();
      }
      await delivered.promise;
      await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
      assert.ok(await focusIs(notice));
      assert.match(await notice.innerText(), /ELIMINATE_RED_LINE/);
      assert.equal(await panel.locator("select:enabled, .m2-simulate, .m2-result").count(), 0);
      assert.equal(await command("journal-count"), endpoint === dry ? 2 : 0);
    }
    console.log("PASS delayed local GET and POST success/error fenced by newer stopped scope");

    const crash = await command("fresh", {prepared: true});
    await open(crash);
    await choosePolicies(panel);
    await validateListing(panel);
    await command("crash");
    await page.route(origin + dry, async interception => {
      const response = await interception.fetch();
      assert.equal(response.status(), 500);
      await interception.abort("internetdisconnected");
    }, {times: 1});
    await activate(panel.locator(".m2-simulate"), mobile);
    await history.filter({hasText: uncertain}).waitFor();
    const crashed = posts.filter(p => p.url === dry).at(-1).body;
    const unresolved = (await get(crash.screen, crashed.idempotency_key)).lookup;
    assert.equal(unresolved.outcome, uncertain);
    assert.match(unresolved.envelope_id, /^[a-f0-9]{32}$/);
    const heldId = panel.locator('[data-path="attempt.0.envelope_id"]');
    assert.equal(await heldId.innerText(), unresolved.envelope_id);
    assert.equal(await command("journal-count"), 1);
    await open(await command("restart"));
    assert.equal(await heldId.innerText(), unresolved.envelope_id);
    const poll = {screening: crash.screen, envelope_id: unresolved.envelope_id};
    assert.equal((await api(reconcile, poll))[1].outcome, uncertain);
    for (const key of [crashed.idempotency_key, "while-uncertain"]) {
      await denied(dry, {...crashed, idempotency_key: key}, 409, "M2_UNCERTAIN_RECONCILIATION_REQUIRED");
    }
    assert.equal(await panel.locator(".m2-stage button:enabled").count(), 1);
    assert.equal(await command("journal-count"), 1);
    await command("proof");
    assert.equal((await get(crash.screen)).history[0].outcome, uncertain);
    await activate(panel.locator(".m2-reconcile"), mobile);
    await history.filter({hasText: accepted}).waitFor();
    assert.deepEqual(posts.at(-1), {url: reconcile, body: poll});
    assert.equal((await get(crash.screen)).history[0].envelope_id, unresolved.envelope_id);
    assert.equal(await command("journal-count"), 2);
    console.log("PASS crash/lost response, reserved ID retained, same/fresh keys locked, explicit proven reconciliation");

    for (const scenario of ["renewal", "later defer", "initial defer"]) {
      const initial = scenario === "initial defer";
      const own = await command("fresh", {prepared: !initial});
      const screen = initial ? own : await command("renewal");
      const deferred = scenario === "renewal" ? null : await command("defer");
      const reason = deferred ? "INELIGIBLE_DECISION" : "RENEWAL_PENDING";
      if (initial) {
        await page.goto(origin);
        await page.waitForFunction(name => context.session?.profile === name, screen.profile);
        await page.evaluate(id => openTask(id, true), screen.screen);
        await page.locator('.m1c-panel[data-m1c-state="deferred"]').waitFor();
        assert.equal(await panel.count(), 0);
      } else {
        await open(screen);
        await notice.filter({hasText: reason}).waitFor();
      }
      assert.equal((await get(screen.screen)).reason, reason);
      assert.equal(await panel.locator(".m2-simulate, .m2-validate, select").count(), 0);
      const input = {...sent, screening: screen.screen,
        decision_id: deferred?.decision_id || (await command("ledger")).decisions[0].decision_id};
      await denied(dry, input, deferred ? 422 : 409, deferred ? ineligible : historical);
      assert.equal(await command("journal-count"), 0);
      console.log("PASS", scenario, "zero envelopes");
    }

    await fieldEdges(page, panel, origin, command, open, get, values);
    assert.deepEqual(errors, []);
    console.log("PASS browser external requests=0 and page errors=0");
  } finally {
    try { await browser?.close(); }
    finally { assert.ok(qa.removeProfile({dir: profile, owned: true})); }
  }
}

async function fieldEdges(page, panel, origin, command, open, get, values) {
  const info = await command("fresh", {prepared: true});
  await open(info);
  await choosePolicies(panel);
  const url = origin + route + "?screening=" + info.screen;
  const view = await get(info.screen);
  const entry = panel.locator(".m2-entry");
  const summary = panel.locator(".m2-summary");
  const validateButton = panel.locator(".m2-validate");
  const cod = panel.locator("[name=cod_fulfilment]");
  const choices = await values();
        await entry.focus();
  async function switchView(change) {
    await activate(entry, false);
    await page.route(url, async interception => {
      const response = await interception.fetch();
      assert.equal(response.status(), 200);
      const original = await response.json();
      await interception.fulfill({response, json: change(original)});
    }, {times: 1});
    await openListing(page, info.screen);
  }
  const otherWorkspace = view.workspace_id + "-replay";
  await activate(entry, false);
  // Re-focus the edited control before programmatic pane replacement so the
  // browser has a stored focus target for the original workspace.
  await openListing(page, info.screen);
  await cod.focus();
  await page.route(url, async interception => {
    const response = await interception.fetch();
    assert.equal(response.status(), 200);
    const original = await response.json();
    assert.equal(original.workspace_id, view.workspace_id);
    await interception.fulfill({response, json: {...original, workspace_id: otherWorkspace,
      binding: {...original.binding, workspace_id: otherWorkspace}}});
  }, {times: 1});
  await page.evaluate(screen => m1cPanels.get(screen).revalidate(), info.screen);
  await panel.locator('[data-path="workspace_id"]').filter({hasText: otherWorkspace}).waitFor({state: "attached"});
  assert.equal(await page.evaluate(() => context.session.profile), info.profile);
  assert.equal(await panel.locator('[data-path="preview_sha256"]').textContent(), view.preview_sha256);
  assert.ok((await values()).every(value => value === ""));
  assert.equal(await focusIs(cod), false);
  await open(info);
  assert.deepEqual(await values(), choices);
  console.log("PASS M2-F workspace-only response switch isolates edits and focus");

  await switchView(original => {
    for (const row of original.section_readback["2.3"].rows) row.price_choices_cents = [row.price_cents];
    return original;
  });
  const section = panel.locator("section").filter({has: page.locator('[data-path="section_readback.2.3.status"]')});
  assert.equal(await section.locator("select").count(), 0);
  const row = view.section_readback["2.3"].rows[0];
  const alternative = row.price_choices_cents.find(price => price !== row.price_cents);
  assert.ok(alternative);
  await page.route(origin + validate, async interception => {
    // Present the actual server rejection of an alternate price to a readback
    // that has no editable price controls. This isolates the fallback target.
    const body = interception.request().postDataJSON();
    const response = await interception.fetch({postData: {...body,
      edits: {price_edits: {[row.row_ref]: alternative}}}});
    assert.equal(response.status(), 422);
    assert.deepEqual((await response.json()).field_errors,
      [{path: "2.3.rows", reason: "VISUAL_PRICE_MISMATCH"}]);
    await interception.fulfill({response});
  }, {times: 1});
  await choosePolicies(panel);
  await activate(validateButton, false);
  await summary.filter({hasText: "2.3.rows · VISUAL_PRICE_MISMATCH"}).waitFor();
  const inline = section.locator(".m2-error");
  assert.ok(await inline.isVisible());
  assert.equal(await section.getAttribute("aria-invalid"), "true");
  assert.equal(await section.getAttribute("aria-describedby"), await inline.getAttribute("id"));
  assert.ok(await focusIs(summary));
  assert.equal(await panel.locator(".m2-simulate, .m2-result").count(), 0);
  console.log("PASS M2-F non-editable 2.3 error visible and aria-linked to section");

  await open(info);
  await choosePolicies(panel);
  const edited = await values();
  for (const echo of ["screening", "decision_id", "preview_sha256"]) {
    await page.route(origin + validate, async interception => {
      const response = await interception.fetch();
      assert.equal(response.status(), 200);
      const result = await response.json();
      assert.equal(result.status, "VALID");
      await entry.focus();
      await interception.fulfill({response, json: {...result, [echo]: 17}});
    }, {times: 1});
    await activate(validateButton, false);
    await summary.filter({hasText: "核对未通过"}).waitFor();
    assert.ok(await validateButton.isEnabled());
    assert.deepEqual(await values(), edited);
    assert.equal(await panel.locator(".m2-result, .m2-simulate").count(), 0);
    assert.equal(await panel.getByText("本地核对通过，未提交、未发布。").count(), 0);
    assert.ok(await focusIs(entry));
  }
  console.log("PASS M2-F malformed validation echoes rejected with scoped error focus");
}

async function main() {
  assert.ok(root && path.resolve(root) === path.resolve(os.tmpdir()) && root.length <= 81);
  const child = spawn(process.env.DT_M2R_PYTHON, ["-B", "-X", "utf8",
    path.join(__dirname, "verify_m2_replay.py"), "--serve"], {
    stdio: ["pipe", "pipe", "inherit"], windowsHide: true,
  });
  child.stdin.on("error", () => {});
  const done = new Promise((resolve, reject) => {
    child.once("error", reject);
    child.once("close", resolve);
  });
  done.catch(() => {});
  const lines = readline.createInterface({input: child.stdout})[Symbol.asyncIterator]();
  async function read() {
    const {value} = await lines.next();
    assert.ok(value, "Fixture server exited without a reply");
    return JSON.parse(value);
  }
  async function command(name, data) {
    child.stdin.write(JSON.stringify({name, ...data}) + "\n");
    return read();
  }
  let timer;
  try {
    const {port} = await read();
    qa.checkPort(port, qa.loadRegistry());
    const origin = "http://127.0.0.1:" + port;
    console.log("Fixture server", origin, "Chrome", executablePath);
    await runBrowser(origin, command, false);
    await runBrowser(origin, command, true);
    child.stdin.end(JSON.stringify({name: "end"}) + "\n");
    assert.deepEqual(await read(), {external_requests: 0, outside_writes: 0});
  } finally {
    child.stdin.end();
    try {
      assert.equal(await Promise.race([done, new Promise((_, reject) => {
        timer = setTimeout(() => {
          child.kill();
          reject(new Error("Fixture server shutdown timed out"));
        }, 8000);
      })]), 0);
    } finally {
      clearTimeout(timer);
    }
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
