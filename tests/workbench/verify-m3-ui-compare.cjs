"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");
const {spawn} = require("node:child_process");
const {once} = require("node:events");
const {createInterface} = require("node:readline");
const spec = require("./fixtures/m3/view.json");
const modules = process.env.DT_QA_NODE_MODULES || path.join(os.homedir(),
  ".cache", "codex-runtimes", "codex-primary-runtime", "dependencies", "node", "node_modules");
const {chromium} = require(path.join(modules, "playwright"));
const executablePath = process.env.DT_QA_CHROME || process.env.DT_QA_BROWSER ||
  "C:/Program Files/Google/Chrome/Application/chrome.exe";
const python = process.env.DT_POSTER_PYTHON || path.join(modules, "../../python/python.exe");

const harness = String.raw`
import sys, json, tempfile, pathlib
import verify_m3_api as a
sys.path.insert(0,str(a.option.PRODUCTION))
from workflow_m3_identity import offline_flags
a.offline_flags=offline_flags
import server, workflow_m3_route, workflow_m3_content, workflow_m3_cn_listing
import verify_m3_content as f
a.Handler,a.Workbench,a.CaseConfig,a.fixtures=server.Handler,server.Workbench,workflow_m3_route.CaseConfig,f
f.cn_fixture.listing=workflow_m3_cn_listing
f.subject=workflow_m3_content
f.cn_research.ROOT=pathlib.Path("C:/tmp")
f.OWNED=a.OWNED
with tempfile.TemporaryDirectory(dir="C:/tmp",prefix="u-") as tmp:
    a.ROOT=f.ROOT=f.ph_fixture.ROOT=pathlib.Path(tmp)
    test=a.VerifyAPI()
    test.setUp()
    try:
        ph=f.Case(test,"PH")
        ph.add("content_package","v1",ph.package())
        test.start(ph.app.tasks_dir.parent,a.Clock(ph.clock),test.config(ph))
        screen=ph.base["ph"]["screening"]
        task=test.app.store[screen]
        task.update(kind="role_tool",created_at=ph.clock,updated_at=ph.clock,name="PH screening",message="",local_files={})
        ports=dict(PH=test.port)
        fixture,_=test.start_cn_choice()
        fixture.intake()
        cn=object.__new__(f.Case)
        cn.seq,cn.refs,cn.source,cn.scope=0,{},fixture.case.store,fixture.case.scope
        cn.source_decision,cn.rule="b"*32,"cn-r1"
        cn.clock,cn.expiry,cn.fact=f.cn_fixture.CUTOFF,f.cn_fixture.EXPIRY,"product_name"
        cn.add("content_package","v1",cn.package())
        ports["CN"]=test.port
        (a.ROOT/"bava-tokenplan-new-test-design-qa-empty").mkdir()
        test.start(a.ROOT/"bava-tokenplan-new-test-design-qa-empty",a.Clock(ph.clock))
        ports["empty"]=test.port
        assert len(server.CUSTOMER_PAGE_EDITS)==4
        page=(server.APP/"web"/"index.html").read_text(encoding="utf8")
        assert all(page.count(old)==1 for old,new in server.CUSTOMER_PAGE_EDITS)
        assert server.customer_page()
        print("PASS customer_page 4/4",flush=True)
        for route,(name,mime) in server.STATIC_FILES.items():
            client=a.HTTPConnection("127.0.0.1",test.port,timeout=5)
            client.request("GET",route)
            response=client.getresponse()
            body=response.read()
            assert response.status==200 and body and body==(server.APP/"web"/name).read_bytes(),route
            assert response.getheader("X-Content-Type-Options")=="nosniff", route
            assert response.getheader("Content-Type")==mime
            client.close()
        print(json.dumps(dict(ports=ports,screen=screen,assets=list(server.STATIC_FILES))),flush=True)
        for line in sys.stdin:
            if not line.strip(): break
            site,version=json.loads(line)
            case=ph if site=="PH" else cn
            if version["creative"]["package_id"]=="v1":
                evidence=case.observe("obs-1",version)

                factor = case.add("content_factor", "factor", {
                    "version_id": "v1", "version_sha256": version["sha256"], "shot_id": "first",
                    "from_ms": 0, "to_ms": 5000, "observation_id": "obs-1", "evidence_sha256": evidence,
                    "category": "hook", "signal": "retention_sample", "limitation": "synthetic_noncausal",
                })
                case.add("content_change", "change", {
                    "version_id": "v1", "version_sha256": version["sha256"], "factor_id": "factor",
                    "factor_sha256": factor, "shot_id": "first", "field_path": "selected_hook_id",
                    "before": "h-1", "after": "h-2", "rationale": "compare_planned_hook_variants",
                })
                case.add("content_package", "v2", case.package())

            else:
                case.observe("obs-missing",version,basis=None)
                case.observe("obs-2",version,points=[
                    dict(offset_ms=1000,retained=3,viewers=12),dict(offset_ms=7000,retained=2,viewers=11)])
            print("ADDED",flush=True)
    finally:
        assert test.doCleanups()
assert not any(p.exists() for p in a.OWNED)
`;

function allow(origin, url, type) {
  const parsed = new URL(url);
  assert.equal(parsed.origin, origin, "external attempt");
  assert(!decodeURIComponent(parsed.pathname).includes("/publish"), "publish attempt");
  assert(!["font", "media"].includes(type), "media attempt");
}

async function geometry(panel, touch, reduced) {
  const issues = await panel.evaluate((root, {touch, reduced}) => {
    const problems = [];
    const landmarks = document.querySelectorAll(':is(.m3,[id^="m3-"]):is(section,nav,main,aside,form,[role=region])');
    if (!Array.from(landmarks).includes(root)) problems.push("missing panel landmark");
    for (const landmark of landmarks) {
      const label = landmark.getAttribute("aria-label")?.trim();
      if (!label || /\?{2}|\uFFFD/.test(label)) problems.push("invalid landmark " + landmark.outerHTML.slice(0, 100));
    }
    const doc = document.documentElement;
    if (doc.scrollWidth > doc.clientWidth) problems.push("document overflow");
    for (const el of [root, ...root.querySelectorAll("*")]) {
      if (!el.getClientRects().length) continue;
      const {left, right, width, height} = el.getBoundingClientRect();
      const style = getComputedStyle(el);
      const tag = el.className || el.id || el.tagName;
      if (left < 0 || right > doc.clientWidth || (el.clientWidth && el.scrollWidth > el.clientWidth) ||
          (style.overflowY === "hidden" && el.scrollHeight > el.clientHeight)) problems.push("clip " + tag);
      if (el.matches("button,input,select,a,summary")) {
        if (touch && Math.min(width, height) < 44) problems.push("size " + tag);
        if (!(el.labels?.length || el.textContent.trim()) || el.tabIndex > 0) problems.push("label/order " + tag);
      }
      if (reduced && [style.animationDuration, style.transitionDuration].some(v => v !== "0s"))
        problems.push("motion " + tag);
    }
    return problems;
  }, {touch, reduced});
  assert.deepEqual(issues, []);
}

const output = process.env.DT_M3_CAPTURE;
function exportFile(name, data) {
  if (typeof data === "string") {
    const head = require("node:child_process").execFileSync("git", ["rev-parse", "HEAD"],
      {cwd: __dirname, encoding: "utf8"}).trim();
    data = "commit_head=" + head + "\n" + data;
  }
  if (output) fs.writeFileSync(path.join(output, name),
    typeof data === "string" ? data : JSON.stringify(data, null, 2) + "\n", {flag: "wx"});
}
// Replay this run's actual responses in isolation. Never send the delayed writes twice.
async function staleReplies(browser, origin, api) {
  const page = await browser.newPage({serviceWorkers: "block"});
  page.setDefaultTimeout(7000);
  const panel = page.locator("#m3-cn-workspace");
  const selector = page.locator("#m3-case");
  const wait = state => page.locator('#m3-cn-workspace[data-state="' + state + '"]').waitFor();
  const press = name => panel.getByRole("button", {name, exact: true}).press("Enter");
  const ready = api[0].reply;
  const validation = api.find(row => row.path.endsWith("/validate"));
  const applied = api.find(row => row.path.endsWith("/event")).reply;
  const reconciled = api.find(row => row.path.endsWith("/reconcile")).reply;
  const evidence = api.find(row => row.reply.lookup?.attempt_id === reconciled.attempt_id).reply;
  const uncertain = {...evidence, status: "UNCERTAIN", reuse_allowed: false,
    blockers: ["M3_UNCERTAIN_RECONCILIATION_REQUIRED"],
    attempts: [{...evidence.lookup, status: "UNCERTAIN", receipt: null}]};
  const historical = {...evidence, status: "HISTORICAL", reuse_allowed: false};
  const replies = {case: ready, validate: validation.reply, event: applied, reconcile: reconciled};
  const issues = [];
  let delayed, current, switchProfile, calls = 0;
  let denial;
  const writes = [], lookups = [];
  page.on("pageerror", error => issues.push(error.message));
  await page.route("**/*", async route => {
    const request = route.request();
    try {
      allow(origin, request.url(), request.resourceType());
      const {pathname} = new URL(request.url());
      if (switchProfile && pathname === "/api/session") {
        const session = await (await route.fetch()).json();
        return route.fulfill({json: {...session, profile: "other-profile"}});
      }
      if (!pathname.startsWith("/api/m3/")) return route.continue();
      calls++;
      const key = pathname.split("/").at(-1);
      assert.equal(request.method(), key === "case" ? "GET" : "POST");
      if (delayed?.key === key) {
        const gate = delayed;
        delayed = null;
        gate.started.resolve(request);
        await gate.release.promise;
        return gate.ok ? route.fulfill({json: replies[key]})
          : route.fulfill({status: 422, json: {field_errors: ["choices"]}});
      }
      if (key === "case") lookups.push(new URL(request.url()).searchParams.get("idempotency_key"));
      if (key === "event" || key === "reconcile") {
        writes.push(request.postDataJSON());
        if (key === "reconcile") {
          current = {...evidence, lookup: null};
          return route.fulfill({json: reconciled});
        }
        if (denial === "abort") return route.abort();
        if (denial === "invalid") return route.fulfill({json: {...applied, attempt_id: null}});
        return route.fulfill({status: denial.status, json: {error: {code: denial.code}}});
      }
      if (key === "validate") return route.fulfill({json: validation.reply});
      assert.equal(key, "case");
      if (current === "offline") return route.abort();
      if (typeof current === "number") return route.fulfill({status: current, json: {}});
      return route.fulfill({json: current});
    } catch (error) {
      issues.push(error.message);
      await route.abort();
    }
  });
  async function enter(reply, state) {
    switchProfile = false;
    current = reply;
    await page.goto(origin);
    await selector.waitFor();
    await page.evaluate(() => sessionStorage.clear());
    await selector.selectOption({index: 1});
    await wait(state);
  }
  const capture = () => panel.evaluate(root => ({
    html: root.outerHTML, storage: {...sessionStorage},
    fields: Array.from(root.querySelectorAll("input,select"), el => [el.value, el.disabled]),
    focus: document.activeElement.outerHTML, selection: document.activeElement.selectionStart,
  }));
  try {
    const fence = () => page.evaluate(() => JSON.parse(sessionStorage.getItem(
      Object.keys(sessionStorage).find(key => key.startsWith("m3-pending:")))));
    async function send(response, state) {
      denial = response;
      writes.length = 0;
      await enter(ready, "READY");
      await panel.locator("select").selectOption(validation.body.choices.choice);
      await panel.locator("input").fill(validation.body.choices.reason_id);
      await press("验证选择");
      await wait("validated");
      await press("确认模拟提交");
      await wait(state);
      assert.equal(writes.length, 1);
      assert.equal(await panel.locator(".m3-confirm,input:enabled,select:enabled").count(), 0);
    }
    async function reopen(state) {
      await page.reload();
      await selector.selectOption({index: 1});
      await wait(state);
    }
    for (const [status, code] of [[409, "M3_STALE_PREVIEW"], [422, "M3_INVALID_EVIDENCE"]]) {
      for (const reload of [false, true]) {
        await send({status, code}, String(status));
        assert.equal(await fence(), null);
        if (reload) await reopen("READY");
        await press("重新检查");
        await wait("READY");
        assert.equal(lookups.at(-1), null);
        assert.equal(await panel.locator("select:enabled").count(), 1);
        assert.equal(writes.length, 1);
        console.log("PASS denial", status, code, {reload});
      }
    }
    for (const fault of ["abort", "invalid", {status: 500}, {status: 401}, {status: 429}]) {
      await send(fault, "UNCERTAIN");
      const key = writes[0].idempotency_key;
      assert(key);
      await reopen("UNCERTAIN");
      await press("重新检查");
      await wait("UNCERTAIN");
      assert.deepEqual(lookups.slice(-2), [key, key]);
      assert.equal((await fence()).key, key);
      assert.equal(await panel.locator("input,select,.m3-confirm").count(), 0);
      assert.equal(writes.length, 1);
      console.log("PASS fenced", fault);
    }
    await send({status: 409, code: "M3_UNCERTAIN_RECONCILIATION_REQUIRED"}, "UNCERTAIN");
    assert.deepEqual(await fence(), {check: true});
    assert.equal(writes[0].operation, "cn_choice");
    assert(reconciled.receipt.data.observation);
    current = {...uncertain, lookup: null};
    await press("重新检查");
    await press("核对本次回执");
    await wait("READY");
    assert.equal(writes.length, 2);
    assert.deepEqual(writes[1], {case_id: ready.case_id, attempt_id: reconciled.attempt_id});
    assert.deepEqual(lookups.slice(-2), [null, null]);
    assert.equal(await fence(), null);
    assert((await panel.innerText()).includes("SETTLED · 模拟回读 " + reconciled.attempt_id));
    console.log("PASS cross-operation reconciliation without lookup");

    assert.equal(Object.keys(spec.states).length, 10);
    for (const [name, state] of Object.entries(spec.states)) {
      const value = state.status || String(state.http || state.transport);
      const response = state.http || state.transport || (value === "UNCERTAIN" ? uncertain :
        {...ready, status: value, reuse_allowed: false, blockers: value === "READY" ? [] : [name]});
      await enter(response, value);
      assert.equal(await panel.locator("input").count(), value === "READY" ? 1 : 0);
      assert.equal(await panel.locator(".m3-confirm").count(), 0);
      assert((await panel.getByRole("status").innerText()).length > 0);
      console.log("PASS state", name);
    }
    for (const key of Object.keys(replies)) {
      for (const change of ["case", "profile", "stop", "edit"]) {
        for (const ok of [true, false]) {
          const reconcile = key === "reconcile";
          await enter(reconcile ? uncertain : ready, reconcile ? "UNCERTAIN" : "READY");
          if (key === "validate" || key === "event") {
            await panel.locator("select").selectOption(validation.body.choices.choice);
            await panel.locator("input").fill(validation.body.choices.reason_id);
          }
          if (key === "event") {
            await press("验证选择");
            await wait("validated");
          }
          const gate = {key, ok, started: Promise.withResolvers(), release: Promise.withResolvers()};
          delayed = gate;
          await press({case: "重新检查", validate: "验证选择", event: "确认模拟提交", reconcile: "核对本次回执"}[key]);
          const req = await gate.started.promise;
          if (change === "stop") {
            current = historical;
            await press("重新检查");
            await wait("HISTORICAL");
          } else if (change === "edit" && (key === "validate" || key === "case")) {
            await panel.locator("input").fill("live-edit");
            if (key === "case") {
              current = 409;
              await press("重新检查");
              await wait("409");
            } else await wait("editing");
          } else {
            // Writes lock the old editor. Type only in a newly scoped editor.
            if (change === "case") await selector.selectOption({index: 0});
            else {
              switchProfile = true;
              await press("重新检查");
              await page.waitForFunction(() => context.session.profile === "other-profile");
            }
            assert.equal(await panel.count(), 0);
            current = change === "edit" ? ready : 409;
            await selector.selectOption({index: 1});
            await wait(change === "edit" ? "READY" : "409");
            if (change === "edit") await panel.locator("input").fill("live-edit");
          }
          const target = change === "edit" ? panel.locator("input") : panel.getByRole("button", {name: "重新检查"});
          await target.focus();
          if (change === "edit") assert.equal(await target.inputValue(), "live-edit");
          const before = await capture();
          const count = calls;
          const done = page.waitForEvent("requestfinished", request => request === req);
          gate.release.resolve();
          await done;
          await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
          assert.equal(calls, count);
          assert.deepEqual(await capture(), before);
          assert(await target.evaluate(el => document.activeElement === el));
          assert.equal(await panel.locator(".m3-confirm").count(), 0);
          console.log("PASS race", key, change, ok ? "success" : "error");
        }
      }
    }
    assert.deepEqual(issues, []);
  } finally { await page.close(); }
}

const completed = new Set();
async function journey(browser, info, [line, width, height, input, colorScheme, motion], index, intake) {
  const touch = input === "touch";
  const reduced = motion === "reduced";
  const ph = line === "TK/PH";
  const site = ph ? "PH" : "CN";
  const origin = "http://127.0.0.1:" + info.ports[site];
  const page = await browser.newPage({viewport: {width, height}, hasTouch: touch, colorScheme,
    reducedMotion: reduced ? "reduce" : "no-preference", serviceWorkers: "block"});
  page.setDefaultTimeout(12000);
  const problems = [], api = [];
  let uncertain = false;
  const id = ph ? "#m3-ph-entry" : "#m3-cn-workspace";
  const panel = page.locator(id);
  const wait = state => page.locator(id + '[data-state="' + state + '"]').waitFor();
  const act = target => touch ? target.tap() : target.press("Enter");
  const button = name => panel.getByRole("button", {name, exact: true});
  page.on("pageerror", error => problems.push(error.message));
  await page.route("**/*", async route => {
    const req = route.request();
    try {
      allow(origin, req.url(), req.resourceType());
      const url = new URL(req.url());
      if (!url.pathname.startsWith("/api/m3/")) return route.continue();
      const response = await route.fetch();
      const reply = await response.json();
      const body = req.postDataJSON();
      api.push({path: url.pathname + url.search, body, reply});
      if (!response.ok()) problems.push([response.status(), reply.error]);
      if (url.pathname.endsWith("/event") && reply.receipt?.data.package)
        await intake(site, reply.receipt.data.package);
      if (uncertain && url.pathname.endsWith("/event")) {
        // The server has an actual applied receipt. Hide it until manual reconciliation.
        return route.abort();
      }
      if (uncertain && url.pathname.endsWith("/case")) {
        const item = {...reply.lookup, receipt: null, status: "UNCERTAIN", reuse_allowed: false};
        const blockers = ["M3_UNCERTAIN_RECONCILIATION_REQUIRED"];
        return route.fulfill({json: {...reply, status: "UNCERTAIN", blockers, reuse_allowed: false,
          attempts: [...reply.attempts.slice(0, -1), item], lookup: item}});
      }
      await route.fulfill({response});
    } catch (error) { problems.push(error.message); await route.abort(); }
  });
  const steps = [];
  async function record(stage) {
    await geometry(panel, touch, reduced);
    const visible = await panel.innerText();
    assert.doesNotMatch(visible, /undefined|\?{3}|\uFFFD/);
    steps.push({stage, visible, responses: api.length});
  }
  async function confirm(operation, choices) {
    for (const [key, value] of Object.entries(choices)) {
      const field = panel.locator('[name="' + key + '"]');
      if (key === "choice") await field.selectOption(value);
      else await field.fill(value);
    }
    const start = api.length;
    await act(button("验证选择"));
    await wait("validated");
    assert.equal(api.length, start + 1);
    const validation = api.at(-1);
    assert.equal(validation.path, "/api/m3/validate");
    assert.equal(validation.body.operation, operation);
    assert.deepEqual(validation.body.choices, choices);
    assert.equal(validation.reply.created, false);
    if (!operation.startsWith("cn_")) {
      assert.equal(validation.reply.draft_only, false);
      assert.match(validation.reply.data.anchor.listing_sha256, /^[a-f0-9]{64}$/);
    }
    await record(operation + "-preview");
    uncertain = operation === "observe" && choices.version_id === "v1";
    await act(button("确认模拟提交"));
    if (uncertain) {
      await wait("UNCERTAIN");
      await act(button("重新检查"));
      await button("核对本次回执").waitFor();
      assert.equal(await button("确认模拟提交").count(), 0);
      uncertain = false;
      await act(button("核对本次回执"));
      await wait("READY");
      const reconcile = api.find(row => row.path.endsWith("/reconcile"));
      assert.deepEqual(reconcile.body, {case_id: validation.body.case_id, attempt_id: api[start + 1].reply.attempt_id});
      assert.equal(api.slice(start).filter(row => row.path.endsWith("/event")).length, 1);
    }
    await wait("READY");
    const event = api[start + 1];
    assert.equal(event.path, "/api/m3/event");
    assert.deepEqual(event.body, {...validation.reply.request, idempotency_key: event.body.idempotency_key});
    assert.equal(event.reply.receipt.outcome, "APPLIED");
    assert.deepEqual(api.at(-1).reply.lookup.receipt, event.reply.receipt);
    await record(operation);
  }
  try {
    await page.goto(origin);
    await page.locator("#m3-case").waitFor();
    if (ph) await page.evaluate(screen => openTask(screen, true), info.screen);
    else await page.locator("#m3-case").selectOption({index: 1});
    await wait("READY");
    await record("entry");
    const refresh = button("重新检查");
    await refresh.focus();
    assert(await refresh.evaluate(el => /^rgb\(/.test(getComputedStyle(el).outlineColor) &&
      getComputedStyle(el).outlineStyle === "solid" && el === document.activeElement));
    assert.equal(await panel.locator('[role=status][aria-live=polite]').count(), 1);
    if (!completed.has(site)) {
      if (ph) {
        assert.equal(await page.locator(".m2-listing + #m3-ph-entry").count(), 1);
        assert.match(steps[0].visible, /SIMULATED_DRY_RUN_ACCEPTED/);
      } else {
        const entry = api[0].reply;
        for (const kind of ["cn_rubric", "cn_market", "cn_quote", "cn_mapping", "cn_rating", "cn_gate"]) {
          const refs = entry.source_refs.filter(row => row[0] === kind);
          assert(refs.length);
          for (const ref of refs) for (const value of ref) assert(steps[0].visible.includes(value));
        }
        assert(steps[0].visible.includes("案例修订 " + entry.revision));
        await confirm("cn_choice", {choice: "prepare", reason_id: "reviewed"});
        assert.match(steps.at(-1).visible, /选择 · prepare/);
        await act(button("预览内容草稿"));
        await panel.locator("[name=package_id]").fill("v1");
        await panel.locator("[name=hook_id]").fill("h-1");
        const start = api.length;
        await act(button("验证选择"));
        await wait("validated");
        assert.equal(api.length, start + 1);
        assert.equal(api.at(-1).reply.draft_only, true);
        assert.equal(api.at(-1).reply.data.anchor.listing_sha256, null);
        assert.equal(await panel.locator(".m3-confirm").count(), 0);
        await record("draft-only");
        assert.match(steps.at(-1).visible, /仅草稿预览/);
        await act(button("返回上架快照"));
        await confirm("cn_listing", {snapshot_id: "snapshot-1"});
        for (let i = 1; i <= 5; i++) assert(steps.at(-1).visible.includes("2." + i));
      }
      await confirm("content_v1", {package_id: "v1", hook_id: "h-1"});
      await confirm("observe", {version_id: "v1", observation_id: "obs-1"});
      await confirm("content_v2", {package_id: "v2", hook_id: "h-2", factor_id: "factor", change_id: "change"});
      await panel.locator("[name=version_id]").fill("v2");
      await panel.locator("[name=observation_id]").fill("obs-missing");
      await act(button("验证选择"));
      await wait("PARTIAL");
      const partial = api.at(-1);
      assert.equal(partial.path, "/api/m3/validate");
      assert.equal(partial.reply.status, "PARTIAL");
      assert.equal(partial.reply.data.observation.basis, null);
      assert.equal(partial.reply.data.comparison.status, "HELD");
      assert.equal(await panel.locator(".m3-confirm").count(), 0);
      await record("partial");
      const text = steps.at(-1).visible;
      assert.match(text, /证据不完整 · 暂不可提交/);
      assert.match(text, /口径未知/);
      assert.match(text, /暂停对比 · M3_CONTENT_NONCOMPARABLE_SAMPLE/);
      assert.doesNotMatch(text, /仅草稿预览/);
      console.log("PASS missing basis PARTIAL", site);
      await confirm("observe", {version_id: "v2", observation_id: "obs-2"});
      const accepted = api.filter(row => row.path.endsWith("/event")).map(row => row.reply.receipt.data);
      const packages = accepted.filter(row => row.package).map(row => row.package);
      const observations = accepted.filter(row => row.observation);
      const [v1, v2] = packages;
      const {package_id, selected_hook_id, ...invariants} = v1.creative;
      assert.deepEqual(v2.creative, {...invariants, package_id: "v2", selected_hook_id: "h-2"});
      assert.equal(v2.citation.factor.version_sha256, v1.sha256);
      assert.equal(v2.citation.factor.evidence_sha256, observations[0].evidence_sha256);
      for (const [i, pkg] of packages.entries()) {
        assert.equal(observations[i].observation.version_sha256, pkg.sha256);
        assert.equal(Object.keys(pkg.creative.hooks).length, 3);
        let end = 0;
        for (const shot of pkg.creative.storyboard) {
          assert.equal(shot.from_ms, end);
          end = shot.to_ms;
          assert(pkg.creative.seller_facts[shot.fact_ref]);
        }
        assert.equal(end, pkg.creative.duration_ms);
      }
      const pins = require("node:child_process").execFileSync;
      const git = ref => pins("git", ["rev-parse", ref], {cwd: __dirname, encoding: "utf8"}).trim();
      const snapshot = {commit_head: git("HEAD"), tree: git("HEAD^{tree}"), line, ...spec.sites[line],
        scope: spec.scope, simulated_only: true, execution_authorized: false, commercial_signoff: false,
        native_language_hs08_signoff: false, holds: spec.holds, ...spec.effects, ...spec.cn_snapshot,
        paths: {chrome: "chrome", seller: ph ? "seller.receipt.fields" : "seller.sections",
          script: "packages[*].creative", outcome: "observations[*].observation.note"},
        chrome: {locale: "zh-CN", status: await panel.locator("[role=status]").innerText()},
        seller: ph ? api[0].reply.listing : accepted.find(row => row.sections), packages, observations,
        source_refs: api.at(-1).reply.source_refs, api, steps};
      if (!ph) await staleReplies(browser, origin, api);
      exportFile(site + ".json", snapshot);
      exportFile(site + ".txt", steps.map(row => row.visible).join("\n\n") + "\n");
      completed.add(site);
    }
    for (const value of ["V1 8/10", "V2 3/12", "selected_hook_id", "synthetic_noncausal",
      "planned_fixture", "synthetic_material=true"]) assert((await panel.innerText()).includes(value), value);
    if (output) await panel.screenshot({path: path.join(output, "compare-" + index + ".png")});
    if (index === 0 || index === 8) {
      // Replay the start of a decision with the completed sequence retained as history.
      const initial = api.find(row => row.path.startsWith("/api/m3/case?") && row.reply.decision_id).reply;
      const prior = require("node:crypto").randomBytes(16).toString("hex");
      const attempts = api.at(-1).reply.attempts.map(a => ({...a, decision_id: prior, status: "HISTORICAL",
        receipt: {...a.receipt, data: {...a.receipt.data, decision_id: prior}}}));
      assert(attempts.some(a => a.receipt.data.package));
      if (!ph) assert(attempts.some(a => a.receipt.data.sections));
      await page.route(origin + "/api/m3/case?*", route => route.fulfill({json: {...initial,
        attempts: [...attempts, ...initial.attempts], lookup: null}}));
      await page.reload();
      await page.locator("#m3-case").waitFor();
      if (ph) await page.evaluate(screen => openTask(screen, true), info.screen);
      else await page.locator("#m3-case").selectOption({index: 1});
      await wait("READY");
      assert.equal(await panel.locator(ph ? "[name=package_id]" : "[name=snapshot_id]").count(), 1);
      assert.equal(await panel.locator("[name=factor_id]").count(), 0);
      assert.match(await panel.innerText(), /V2 3\/12/);
      assert.doesNotMatch(await panel.innerText(), /两版观察已完成/);
      console.log("PASS prior history", site, ph ? "content_v1" : "cn_listing");
    }
    if (!ph && index === 15) {
      await act(button("重新选择或暂缓"));
      await panel.locator("select").selectOption("defer");
      await panel.locator("input").fill("reviewed");
      await act(button("验证选择"));
      await wait("validated");
      await act(button("确认模拟提交"));
      await wait("HISTORICAL");
      assert.equal(await panel.locator("input,select,.m3-confirm").count(), 0);
      assert.equal(api.at(-1).reply.reuse_allowed, false);
      await record("defer");
      exportFile("CN-history.txt", steps.at(-1).visible + "\n");
    }
    assert.deepEqual(problems, []);
    console.log("PASS", index, line, width, input, colorScheme, motion);
  } catch (error) {
    console.error(problems, api.map(a => [a.path, a.reply.status, a.reply.revision]),
      (await panel.innerText({timeout: 500}).catch(() => "")).slice(-550));
    throw error;
  } finally { await page.close(); }
}

async function main() {
  const app = path.resolve(__dirname, "../../tools/dt-client-poster-mvp");
  const decoder = new TextDecoder("utf-8", {fatal: true});
  for (const file of [__filename, "server.py", "web/index.html", "web/app.js", "web/m3.js", "web/m3.css"]) {
    const bytes = fs.readFileSync(path.resolve(app, file));
    assert.doesNotMatch(decoder.decode(bytes), /\?{3}|\uFFFD/, file);
  }
  console.log("PASS UTF-8 6/6, zero placeholders or replacement characters");
  const tmp = fs.mkdtempSync("C:/tmp/a11-");
  const env = {...process.env, TEMP: tmp, TMP: tmp, TMPDIR: tmp, PYTHONDONTWRITEBYTECODE: "1"};
  const child = spawn(python, ["-B", "-X", "utf8", "-c", harness], {
    cwd: __dirname, env, stdio: ["pipe", "pipe", "inherit"]});
  const exited = once(child, "close");
  let browser;
  try {
    const lines = createInterface({input: child.stdout});
    let info;
    const iterator = lines[Symbol.asyncIterator]();
    async function intake(site, pkg) {
      child.stdin.write(JSON.stringify([site, pkg]) + "\n");
      assert.equal((await iterator.next()).value, "ADDED");
    }
    while (true) {
      const {value: line, done} = await iterator.next();
      if (done) break;
      console.log(line);
      if (line.startsWith("{")) { info = JSON.parse(line); break; }
    }
    assert(info);
    for (const port of Object.values(info.ports)) assert(!spec.transport.excludedPorts.includes(port));
    const base = "http://127.0.0.1:" + info.ports.empty;
    assert.throws(() => allow(base, "https://invalid.example/"), /external attempt/);
    assert.throws(() => allow(base, base + "/publish"), /publish attempt/);
    Object.assign(process.env, {TEMP: tmp, TMP: tmp, TMPDIR: tmp});
    browser = await chromium.launch({executablePath, headless: true, args: ["--disable-background-networking"]});
    console.log("Chrome", browser.version());
    const negative = await browser.newPage();
    const caught = [];
    await negative.route("**/*", route => {
      try { allow(base, route.request().url(), route.request().resourceType()); }
      catch (error) { caught.push(error.message.split("\n")[0]); }
      return route.abort();
    });
    for (const url of ["https://invalid.example/", base + "/publish"]) await negative.goto(url).catch(() => {});
    assert.deepEqual(caught, ["external attempt", "publish attempt"]);
    console.log("intercepted", caught);
    await negative.close();

    const cells = spec.configurations.M3A;
    assert.equal(cells.length, 16);
    for (const [i, cell] of cells.entries()) await journey(browser, info, cell, i, intake);
    console.log("PASS real journeys external=0 publish=0 media=0 fonts=0 CDN=0");
  } finally {
    if (child.exitCode === null && child.stdin.writable) child.stdin.end("\n");
    await browser?.close();
    const [code] = await exited;
    fs.rmSync(tmp, {recursive: true, force: true, maxRetries: 3});
    assert.equal(code, 0);
  }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
