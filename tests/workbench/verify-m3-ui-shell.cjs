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
        test.start_cn_choice()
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
        sys.stdin.readline()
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

async function journey(browser, info, [line, width, height, input, colorScheme, motion], index) {
  const touch = input === "touch";
  const reduced = motion === "reduced";
  const ordinary = line === "empty";
  const ph = line === "TK/PH";
  const origin = "http://127.0.0.1:" + info.ports[ordinary ? "empty" : ph ? "PH" : "CN"];
  const page = await browser.newPage({viewport: {width, height}, hasTouch: touch, colorScheme,
    reducedMotion: reduced ? "reduce" : "no-preference", serviceWorkers: "block"});
  page.setDefaultTimeout(5000);
  const problems = [];
  page.on("response", r => {if (r.status() >= 400 && !fault) console.log("http",r.url(),r.status());});
  const calls = [];
  let fault;
  let switchProfile = false;
  let latest;
  page.on("pageerror", error => problems.push(error.message));
  await page.route("**/*", async route => {
    const req = route.request();
    try { allow(origin, req.url(), req.resourceType()); }
    catch (error) { problems.push(error.message); return route.abort(); }
    const url = new URL(req.url());
    if (switchProfile && url.pathname === "/api/session") {
      const session = await (await route.fetch()).json();
      return route.fulfill({json: {...session, profile: "different-profile"}});
    }
    if (/^\/(api\/)?m3[./]/.test(url.pathname)) calls.push(url.pathname);
    if (!url.pathname.startsWith("/api/m3/")) return route.continue();
    assert(["/api/m3/case", "/api/m3/validate"].includes(url.pathname));
    if (fault) return fault(route);
    const response = await route.fetch();
    if (response.ok() && req.method() === "GET") latest = await response.json();
    return route.fulfill({response});
  });
  const id = ph ? "#m3-ph-entry" : "#m3-cn-workspace";
  const panel = page.locator(id);
  const selector = page.locator("#m3-case");
  const wait = state => page.locator(id + '[data-state="' + state + '"]').waitFor();
  const act = async target => touch ? target.tap() : target.press("Enter");
  async function enter(expected = "READY") {
    await page.waitForFunction(() => !!context.session);
    if (ordinary) return;
    await selector.waitFor();
    if (ph) await page.evaluate(screen => openTask(screen, true), info.screen);
    else await selector.selectOption({index: 1});
    await wait(expected);
    assert.equal(await panel.count(), 1);
    if (ph && expected === "READY") {
      assert.equal(await page.locator(".m2-listing + #m3-ph-entry").count(), 1);
      assert.equal(await panel.getAttribute("data-receipt"), latest.listing.receipt_raw_sha256);
    }
  }
  try {
    await page.goto(origin);
    await enter();
    if (ordinary) {
      assert.equal(await page.locator(".m3,[id^=m3-]").count(), 0);
      assert.deepEqual(calls, []);
      assert.deepEqual(await page.evaluate(() => Object.keys(sessionStorage).filter(k => k.includes("m3"))), []);
      assert.deepEqual(problems, []);
      console.log("PASS ordinary");
      return;
    }
    assert.equal(await page.locator("section.m3:not([id])").getAttribute("aria-label"), "离线案例");
    const text = await panel.innerText();
    for (const word of [spec.scope, "simulated_only=true", "execution_authorized=false",
      "commercial_signoff=false", "native_language_hs08_signoff=false"]) assert(text.includes(word));
    assert.equal(await panel.locator('[role=status][aria-live=polite]').count(), 1);
    const refresh = panel.getByRole("button", {name: "重新检查"});
    const check = panel.getByRole("button", {name: "验证选择"});
    const fields = panel.locator("input,select");
    const first = fields.first();
    const last = fields.last();
    await geometry(panel, touch, reduced);
    if (process.env.DT_M3_CAPTURE) await panel.screenshot({path: path.join(process.env.DT_M3_CAPTURE, "ready-" + index + ".png")});
    await refresh.focus();
    assert(await refresh.evaluate(el => {
      const s = getComputedStyle(el);
      return s.outlineStyle === "solid" && parseFloat(s.outlineWidth) >= 2 && /^rgb\(/.test(s.outlineColor);
    }));
    await page.keyboard.press("Tab");
    assert(await first.evaluate(el => document.activeElement === el));
    await act(check);
    assert(await panel.locator("[role=alert]").evaluate(el => document.activeElement === el));
    assert.equal(await panel.locator('[aria-invalid=true]').count(), 2);
    await geometry(panel, touch, reduced);
    if (ph) await first.fill("v1");
    else await first.selectOption("prepare");
    await act(check);
    assert(await last.evaluate(el => document.activeElement === el &&
      document.getElementById(el.getAttribute("aria-describedby")).textContent));
    await last.fill("unpinned");
    const submitted = () => fields.evaluateAll(inputs => inputs.map(el => el.value));
    const original = await submitted();
    const response = page.waitForResponse(r => r.url() === origin + "/api/m3/validate" && r.request().method() === "POST");
    await act(check);
    const rejected = await response;
    assert.equal(rejected.status(), 422);
    const refs = (await rejected.json()).field_errors;
    assert.deepEqual(refs, ph ? ["choices"] : ["choices.reason_id"]);
    await wait("422");
    const alert = panel.locator("[role=alert]");
    const invalid = ph ? fields : last;
    const ids = await invalid.evaluateAll(inputs => inputs.map(el => el.id));
    assert.deepEqual(await panel.locator('[aria-invalid=true]').evaluateAll(inputs => inputs.map(el => el.id)), ids);
    assert(await invalid.evaluateAll(inputs => inputs.every(el => {
      const error = document.getElementById(el.getAttribute("aria-describedby"));
      return error?.id === el.id + "-error" && error.textContent.trim();
    })));
    assert.deepEqual(await alert.locator("a").evaluateAll(links => links.map(a => a.hash)), ids.map(id => "#" + id));
    assert(await (ph ? alert : last).evaluate(el => document.activeElement === el));
    assert.deepEqual(await submitted(), original);
    await geometry(panel, touch, reduced);
    console.log("PASS live 422", line, refs, "landmarks PASS");
    if (index === 0) {
      for (const field_errors of [[], ["unknown.hook_id"], null]) {
        fault = route => route.fulfill({status: 422, json: {field_errors}});
        await last.fill("unpinned");
        await wait("editing");
        await act(check);
        await wait("422");
        assert(await alert.evaluate(el => document.activeElement === el && el.textContent === "选择或证据无效"));
        assert.equal(await panel.locator("[aria-invalid],[aria-describedby]").count(), 0);
        assert.deepEqual(await submitted(), original);
        fault = null;
      }
      console.log("PASS fallback 422 3/3");
    }
    const value = ph ? "h-1" : "reviewed";
    await last.fill(value);
    if (index % 8 === 0) {
      const initial = latest;
      for (const name of ["workspace_id", "loop_product_id"]) assert.match(initial[name], /^[A-Za-z0-9_-]{1,64}$/);
      if (!ph) assert.equal(initial.decision_id, null);
      const key = await page.evaluate(view => JSON.stringify([context.session.profile, view.workspace_id,
        view.case_id, view.line, view.decision_id, view.preview_sha256]), initial);
      const stored = () => page.evaluate(name => JSON.parse(sessionStorage.getItem(name)), key);
      const saved = await stored();
      assert.deepEqual(saved, {revision: initial.revision, screening: initial.screening,
        loop_product_id: initial.loop_product_id, choices: ph ? {package_id: "v1", hook_id: value}
          : {choice: "prepare", reason_id: value}});
      await page.reload();
      await enter();
      assert.equal(await last.inputValue(), value);
      console.log("PASS exact key and reload", line, key, saved.loop_product_id);
      for (const name of ["workspace_id", "loop_product_id"]) {
        for (const bad of [undefined, null, {}, 42, "", " ", "bad/id", "swapped"]) {
          fault = route => route.fulfill({json: {...initial, [name]: bad}});
          await page.reload();
          await enter("409");
          assert.equal(await fields.count(), 0);
          assert.deepEqual(await stored(), saved);
        }
      }
      fault = null;
      await page.reload();
      await enter();
      assert.equal(await last.inputValue(), value);
      for (const name of ["workspace_id", "loop_product_id", "screening"]) {
        fault = route => route.fulfill({json: {...initial, [name]: "swapped"}});
        await act(refresh);
        await wait("409");
        assert(await check.isDisabled());
        if (name !== "screening") {
          await last.fill("must-not-save");
          assert.deepEqual(await stored(), saved);
        }
      }
      console.log("PASS invalid binding reload 16/16 and response fence", line);
      fault = null;
      await page.reload();
      await enter();
      for (const name of ["workspace_id", "loop_product_id"]) {
        for (const bad of [undefined, {}, "swapped"]) {
          fault = async route => {
            assert.equal(route.request().method(), "POST");
            const response = await route.fetch();
            assert(response.ok());
            return route.fulfill({json: {...await response.json(), [name]: bad}});
          };
          await act(check);
          await wait("409");
          assert(await check.isDisabled());
          assert.deepEqual(await stored(), saved);
          fault = null;
          await act(refresh);
          await wait("READY");
        }
      }
      console.log("PASS invalid validation binding 6/6", line);
      for (const outcome of ["success", "error", "stop"]) {
        const started = Promise.withResolvers();
        const release = Promise.withResolvers();
        const posts = calls.filter(c => c.endsWith("validate")).length;
        fault = async route => {
          assert.equal(route.request().method(), "GET");
          const response = await route.fetch();
          assert(response.ok());
          started.resolve();
          await release.promise;
          if (outcome === "error") return route.fulfill({status: 500, json: {}});
          if (outcome === "stop") return route.fulfill({json: {...await response.json(),
            status: "HISTORICAL", reuse_allowed: false}});
          return route.fulfill({response});
        };
        await act(refresh);
        await started.promise;
        await wait("loading");
        assert(await check.isDisabled());
        // Force the editor to retain the actual node even if storage throws.
        await page.evaluate(() => { Storage.prototype.setItem = () => { throw new Error("quota"); }; });
        const field = await last.elementHandle();
        await field.fill("new-edit");
        await field.evaluate(el => el.setSelectionRange(2, 6, "backward"));
        await check.evaluate(el => el.click());
        assert(await check.isDisabled());
        release.resolve();
        await wait({success: "editing", error: "500", stop: "HISTORICAL"}[outcome]);
        const feedback = await panel.getByRole("status").innerText();
        if (outcome === "stop") {
          assert.match(feedback, /只读/);
          assert.equal(await fields.count(), 0);
          assert.equal(await check.count(), 0);
          assert.match(await panel.innerText(), /不可修改的历史与回执/);
        } else {
          assert(await field.evaluate(el => el.isConnected && document.activeElement === el &&
            el.value === "new-edit" && el.selectionStart === 2 && el.selectionEnd === 6 &&
            el.selectionDirection === "backward"));
          assert.equal(await check.isDisabled(), outcome === "error");
          assert.equal(feedback, "仅修改本地选择 · 尚未验证" + (outcome === "error" ? " · 本机处理失败，请重新检查" : ""));
        }
        assert.equal(calls.filter(c => c.endsWith("validate")).length, posts);
        assert.deepEqual(await stored(), saved);
        console.log("PASS typing during GET", line, outcome, feedback, "zero POST");
        fault = null;
        await page.reload();
        await enter();
        assert.equal(await last.inputValue(), value);
      }
      for (const method of ["GET", "POST"]) {
        for (const success of [true, false]) {
          const started = Promise.withResolvers();
          const release = Promise.withResolvers();
          fault = async route => {
            assert.equal(route.request().method(), method);
            const response = success ? await route.fetch() : null;
            started.resolve();
            await release.promise;
            return success ? route.fulfill({response}) : route.fulfill({status: 422, json: {field_errors: ["choices"]}});
          };
          await act(method === "GET" ? refresh : check);
          await started.promise;
          fault = route => route.fulfill({status: 409, json: {}});
          await act(refresh);
          await wait("409");
          const done = page.waitForEvent("requestfinished", r => r.url().includes("/api/m3/"));
          release.resolve();
          await done;
          await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
          assert.equal(await panel.getAttribute("data-state"), "409");
          assert(await refresh.evaluate(el => document.activeElement === el));
          fault = null;
          await act(refresh);
          await wait("READY");
          assert.equal(await last.inputValue(), value);
        }
      }
    }
    if (index === 8) {
      for (const change of ["case", "profile", "stop"]) {
        for (const method of ["GET", "POST"]) {
          for (const success of [true, false]) {
            const started = Promise.withResolvers();
            const release = Promise.withResolvers();
            fault = async route => {
              const response = await route.fetch();
              started.resolve([route.request(), response.ok()]);
              await release.promise;
              return success ? route.fulfill({response}) : route.fulfill({status: 422, json: {field_errors: ["choices"]}});
            };
            await act(method === "GET" ? refresh : check);
            const [request, ok] = await started.promise;
            assert.equal(request.method(), method);
            assert(ok);
            if (change === "stop") {
              fault = route => route.fulfill({json: {...latest, status: "HISTORICAL", reuse_allowed: false}});
              await act(refresh);
              await wait("HISTORICAL");
            } else {
              fault = route => route.fulfill({status: 409, json: {}});
              if (change === "profile") {
                switchProfile = true;
                await act(refresh);
                await page.waitForFunction(() => context.session.profile === "different-profile");
              } else await selector.selectOption({index: 0});
              assert.equal(await panel.count(), 0);
              await selector.selectOption({index: 1});
              await wait("409");
            }
            await refresh.focus();
            const before = await panel.innerHTML();
            const done = page.waitForEvent("requestfinished", candidate => candidate === request);
            release.resolve();
            await done;
            await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
            assert.equal(await panel.innerHTML(), before);
            assert.equal(await check.count(), 0);
            assert(await refresh.evaluate(el => document.activeElement === el));
            console.log("race PASS", change, method, success ? "success" : "error");
            switchProfile = false;
            fault = null;
            await page.reload();
            await enter();
            assert.equal(await last.inputValue(), value);
          }
        }
      }
    }
    await act(check);
    await wait("validated");
    await act(panel.getByRole("button", {name: "撤销本地修改"}));
    assert.equal(await last.inputValue(), "");
    await last.fill(value);
    for (const code of [401, 429, "offline"]) {
      fault = route => code === "offline" ? route.abort() : route.fulfill({status: code, json: {}});
      await act(refresh);
      await wait(String(code));
      assert.equal(await last.inputValue(), value);
      assert(await refresh.evaluate(el => el === document.activeElement));
      await geometry(panel, touch, reduced);
    }
    for (const status of ["BLOCKED", "PARTIAL", "UNCERTAIN", "SETTLED", "TERMINAL_FAILURE", "HISTORICAL"]) {
      fault = route => route.fulfill({json: {...latest, status, reuse_allowed: false, blockers: ["review"]}});
      await act(refresh);
      await wait(status);
      assert.equal(await fields.count(), 0);
      await geometry(panel, touch, reduced);
    }
    if (ph) {
      await page.locator(".m2-listing").evaluate(root => window.m3Workspace.detach(root));
      await selector.selectOption({index: 1});
      const history = page.locator('#m3-ph-history[data-state="HISTORICAL"]');
      await history.waitFor();
      assert.equal(await panel.count(), 0);
      assert.equal(await history.locator("input,select").count(), 0);
      await geometry(history, touch, reduced);
    }
    if (index === 8) {
      const initial = latest;
      fault = null;
      await page.reload();
      await enter();
      await selector.selectOption({index: 0});
      await enter();
      assert.equal(await last.inputValue(), value);
      fault = route => route.fulfill({json: {...initial, revision: initial.revision + 1}});
      await page.reload();
      await enter();
      assert.equal(await last.inputValue(), "");
      fault = route => route.fulfill({json: initial});
      await act(refresh);
      await wait("409");
      console.log("navigation, reload, revision fence PASS");
    }
    assert.equal(calls.filter(c => c.endsWith("validate")).length, index === 8 ? 16 : index === 0 ? 13 : 2);
    assert.deepEqual(problems, []);
    console.log("PASS", index, line, width, input, colorScheme, motion);
  } catch (error) {
    console.error({line, calls, problems, state: await panel.getAttribute("data-state",{timeout:300}).catch(() => null),
      page: (await page.locator("body").innerText()).slice(-350)});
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
  const tmp = fs.mkdtempSync("C:/tmp/ui-");
  const env = {...process.env, TEMP: tmp, TMP: tmp, TMPDIR: tmp, PYTHONDONTWRITEBYTECODE: "1"};
  const child = spawn(python, ["-B", "-X", "utf8", "-c", harness], {
    cwd: __dirname, env, stdio: ["pipe", "pipe", "inherit"]});
  const exited = once(child, "close");
  let browser;
  try {
    const lines = createInterface({input: child.stdout});
    let info;
    for await (const line of lines) {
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
    await journey(browser, info, ["empty", 1366, 768, "keyboard", "light", "normal"]);
    const cells = spec.configurations.M3A;
    assert.equal(cells.length, 16);
    for (const [i, cell] of cells.entries()) await journey(browser, info, cell, i);
  } finally {
    if (child.exitCode === null && child.stdin.writable) child.stdin.end("\n");
    await browser?.close();
    const [code] = await exited;
    fs.rmSync(tmp, {recursive: true, force: true, maxRetries: 3});
    assert.equal(code, 0);
  }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
