'use strict';
// Offline fixture only. Use the existing workbench QA runtime and port registry.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const {once} = require('node:events');
const qa = require('./qa-isolation.cjs');
const modules = process.env.DT_QA_NODE_MODULES || path.join(require('node:os').homedir(),
  '.cache', 'codex-runtimes', 'codex-primary-runtime', 'dependencies', 'node', 'node_modules');
const {chromium} = require(path.join(modules, 'playwright'));
const executablePath = process.env.DT_QA_CHROME || process.env.DT_QA_BROWSER ||
  'C:/Program Files/Google/Chrome/Application/chrome.exe';
const model = require('./m2-view.fixture.json');
const pin = require('./m1a_seller_facts_copy_matrix.json');
const states = ['ready', 'blocked', 'partial', 'expired_auth', 'throttled', 'uncertain',
  'settled_simulated', 'historical'];
const evidenceDir = path.resolve(__dirname, '../../work/2026-12-13/m2-wave1/m2-v-evidence');
const label = 'Simulated · Not Published';
const slots = ['cod_fulfilment', 'returns_policy'];
const files = new Map(['html', 'json'].map(ext => ['/m2-view.fixture.' + ext,
  {type: ext === 'html' ? 'text/html' : 'application/json',
    bytes: fs.readFileSync(path.join(__dirname, 'm2-view.fixture.' + ext))}]));
const summary = {matrix: [], rejected: [], profiles: [], requests: [], violations: []};

function checkModel() {
  assert.equal(model.synthetic, true);
  assert.equal(model.loop_product_id, pin.case_pin.loop_product_id);
  for (const key of ['site', 'currency', 'locale']) assert.equal(model[key], pin[key]);
  assert.deepEqual(model.states.map(s => s.state), states);
  assert.deepEqual(model.terms, {cod_fulfilment: null, returns_policy: null});
  for (const key of ['name', 'status', 'reason', 'action', 'detail']) {
    const values = model.states.map(s => s[key].trim());
    assert.ok(values.every(Boolean) && new Set(values).size === 8, key);
  }
  for (const row of model.states) {
    assert.doesNotMatch(row.action, /publish|log\s*in|sign\s*in|pay|retry|submit|reuse/i);
  }
  const [, , , , , uncertain, settled, history] = model.states;
  assert.equal(uncertain.action, 'Reconcile status');
  assert.match(uncertain.envelope_id, /^[a-f0-9]{32}$/);
  assert.match(model.receipt.envelope_id, /^[a-f0-9]{32}$/);
  assert.notEqual(model.receipt.envelope_id, uncertain.envelope_id);
  assert.ok(Number.isFinite(Date.parse(model.receipt.recorded_at)));
  assert.equal(settled.status, label);
  assert.equal(model.receipt.label, label);
  assert.equal(history.reason_code, 'ELIMINATE_RED_LINE');
  assert.equal(history.reuse_allowed, false);
  assert.equal(history.status, 'Historical · Reuse disabled');
}

// Use precisely the same checks on the real DOM and each independently damaged copy.
function audit({model, slots}) {
  const failures = new Set();
  function check(test, code) { if (!test) failures.add(code); }
  function visible(node) {
    if (!node || node.closest('[aria-hidden=true], [inert], [hidden]')) return false;
    const css = getComputedStyle(node);
    const rect = node.getBoundingClientRect();
    return node.checkVisibility({opacityProperty: true, visibilityProperty: true}) &&
      rect.width > 0 && rect.height > 0 && rect.left >= 0 && rect.right <= innerWidth + 1 &&
      parseFloat(css.fontSize) > 0 && css.color !== 'rgba(0, 0, 0, 0)';
  }
  function luminance(rgb) {
    const linear = rgb.match(/\d+/g).slice(0, 3).map(Number).map(n => n / 255)
      .map(c => c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2];
  }
  for (const node of document.querySelectorAll('h1,h2,p,code,strong,time,button,label,legend')) {
    if (!visible(node)) continue;
    const text = luminance(getComputedStyle(node).color);
    let surface = node;
    while (surface && getComputedStyle(surface).backgroundColor === 'rgba(0, 0, 0, 0)') {
      surface = surface.parentElement;
    }
    const background = luminance(getComputedStyle(surface || document.body).backgroundColor);
    check((Math.max(text, background) + 0.05) / (Math.min(text, background) + 0.05) >= 4.5, 'contrast');
  }
  function reads(node, expected) {
    return visible(node) && node.innerText.trim() === expected;
  }
  check(document.documentElement.lang === model.locale &&
    reads(document.querySelector('h1'), model.title) &&
    reads(document.querySelector('#case'), [model.loop_product_id, model.site, model.currency, model.locale].join(' · ')), 'case');
  check(document.querySelectorAll('section').length === 8, 'count');
  const allowed = new Set();
  for (const row of model.states) {
    const section = document.querySelector('[data-state="' + row.state + '"]');
    if (!section) { failures.add('missing state'); continue; }
    const title = section.querySelector('h2');
    check(reads(title, row.name) && document.getElementById(section.getAttribute('aria-labelledby')) === title, 'label');
    check(reads(section.querySelector('.status'), row.status), 'text status');
    check(reads(section.querySelector('.reason'), row.reason), 'reason');
    const action = section.querySelector('button');
    check(reads(action, row.action) && !action.disabled && action.type === 'button' &&
      !action.hasAttribute('aria-label') && !action.hasAttribute('aria-labelledby') &&
      action.getBoundingClientRect().height >= 44, 'action');
    allowed.add(action);
    if (row.state === 'uncertain') {
      check(reads(section.querySelector('.record'), 'Attempt ' + row.envelope_id), 'uncertain ID');
      check(section.querySelectorAll('button,a,input,[role=button]').length === 1 &&
        reads(action, 'Reconcile status'), 'blind retry');
    }
    if (row.state === 'historical' || row.state === 'settled_simulated') {
      const receipt = section.querySelector('.record');
      const receiptLabel = row.state === 'historical' ? receipt?.querySelector('strong') : section.querySelector('.status');
      check(reads(receiptLabel, model.receipt.label) &&
        reads(receipt?.querySelector('p'), 'Receipt ' + model.receipt.envelope_id) &&
        reads(receipt?.querySelector('time'), model.receipt.recorded_at), 'receipt');
      if (row.state === 'historical') check(reads(section.querySelector('code'), row.reason_code), 'upstream reason');
    }
  }
  const fields = document.querySelectorAll('[data-state=ready] fieldset');
  check(fields.length === 2, 'separate terms');
  slots.forEach((name, index) => {
    const input = fields[index]?.querySelector('input');
    allowed.add(input);
    check(input?.type === 'checkbox' && input.name === name && input.labels.length === 1 &&
      fields[index].querySelector('legend')?.textContent === ['Cash on delivery (COD)', 'Returns policy'][index], 'separate terms');
    check(input && !input.checked && !input.defaultChecked && !input.indeterminate &&
      !input.hasAttribute('aria-checked'), 'default terms');
  });
  for (const el of document.querySelectorAll('button, input, select, textarea, a, form, iframe, summary, [onclick], [tabindex], [contenteditable], [role]:not([role=status])')) {
    check(allowed.has(el), 'unsafe control');
  }
  check(document.documentElement.scrollWidth <= document.documentElement.clientWidth, 'overflow');
  return [...failures];
}

async function seedFaults(page) {
  const faults = [
    ['missing label', 'label', () => document.querySelector('section').removeAttribute('aria-labelledby')],
    ['colour only', 'text status', () => {
      const el = document.querySelector('.status');
      el.style.background = 'red';
      el.textContent = '';
    }],
    ['missing reason', 'reason', () => document.querySelector('.reason').remove()],
    ['missing simulation label', 'receipt', () => document.querySelector('[data-state=settled_simulated] .status').remove()],
    ['hidden history', 'receipt', () => { document.querySelector('[data-state=historical] .record').hidden = true; }],
    ['wrong reason', 'upstream reason', () => { document.querySelector('code').textContent = 'HISTORICAL'; }],
    ['lost ID', 'uncertain ID', () => document.querySelector('[data-state=uncertain] .record').remove()],
    ['blind retry', 'blind retry', () => document.querySelector('[data-state=uncertain]').insertAdjacentHTML('beforeend', '<button>Retry</button>')],
    ['preselected COD', 'default terms', () => { document.querySelector('input').checked = true; }],
    ['default returns', 'default terms', () => document.querySelector('[name=returns_policy]').setAttribute('checked', '')],
    ['merged terms', 'separate terms', () => document.querySelector('fieldset').append(document.querySelector('[name=returns_policy]'))],
    ['publish', 'unsafe control', () => document.body.insertAdjacentHTML('beforeend', '<button>Publish</button>')],
    ['login', 'unsafe control', () => document.body.insertAdjacentHTML('beforeend', '<a href="#">Login</a>')],
    ['payment', 'unsafe control', () => document.body.insertAdjacentHTML('beforeend', '<div role="button">Pay</div>')],
    ['reuse', 'unsafe control', () => document.querySelector('[data-state=historical]').insertAdjacentHTML('beforeend', '<button>Reuse</button>')]
  ];
  for (const [name, expected, mutate] of faults) {
    await page.evaluate(mutate);
    const errors = await page.evaluate(audit, {model, slots});
    assert.ok(errors.includes(expected), name + ' escaped: ' + errors);
    summary.rejected.push(name);
    await page.reload();
    await page.locator('#heading-ready').waitFor();
    assert.deepEqual(await page.evaluate(audit, {model, slots}), []);
  }
}

async function exercise(page, viewport, touch, colorScheme, reducedMotion) {
  await page.emulateMedia({colorScheme, reducedMotion});
  await page.goto(summary.origin + '/m2-view.fixture.html');
  await page.locator('#heading-ready').waitFor();
  assert.deepEqual(await page.evaluate(audit, {model, slots}), []);
  const metrics = await page.evaluate(() => ({
    width: innerWidth, height: innerHeight, touch: navigator.maxTouchPoints > 0,
    dark: matchMedia('(prefers-color-scheme: dark)').matches,
    reduced: matchMedia('(prefers-reduced-motion: reduce)').matches,
    animations: document.getAnimations().length
  }));
  assert.deepEqual(metrics, {...viewport, touch, dark: colorScheme === 'dark',
    reduced: reducedMotion === 'reduce', animations: 0});

  if (process.env.DT_M2_VIEW_CAPTURE === '1' && reducedMotion === 'reduce') {
    fs.mkdirSync(evidenceDir, {recursive: true});
    await page.screenshot({path: path.join(evidenceDir, viewport.width + '-' + colorScheme + '.png'), fullPage: true});
  }

  async function activate(target, key) {
    if (touch) await target.tap();
    else {
      await page.keyboard.press('Tab');
      assert.ok(await target.evaluate(el => document.activeElement === el), 'tab order');
      await page.keyboard.press(key);
    }
    const focused = await target.evaluate(el => {
      const css = getComputedStyle(el);
      const box = el.getBoundingClientRect();
      return el === document.activeElement && parseFloat(css.outlineWidth) >= 2 &&
        css.outlineStyle !== 'none' && css.outlineColor !== 'transparent' &&
        box.top >= 0 && box.bottom <= innerHeight;
    });
    assert.ok(focused, 'visible focus on ' + target);
  }

  for (const row of model.states) {
    const region = page.getByRole('region', {name: row.name, exact: true});
    assert.equal(await region.count(), 1);
    const button = region.getByRole('button', {name: row.action, exact: true});
    const detail = region.locator('.detail');
    assert.equal(await button.getAttribute('aria-controls'), await detail.getAttribute('id'));
    assert.equal(await button.getAttribute('aria-expanded'), 'false');
    assert.ok(await detail.isHidden());
    await activate(button, 'Enter');
    assert.equal(await button.getAttribute('aria-expanded'), 'true');
    assert.ok(await detail.isVisible());
    assert.equal(await detail.locator('p').innerText(), row.detail);
    if (row.state === 'ready') {
      const choices = [];
      for (const name of ['Cash on delivery (COD)', 'Returns policy']) {
        const group = region.getByRole('group', {name, exact: true});
        const choice = group.getByRole('checkbox', {name: name.startsWith('Cash') ?
          'Include the sample COD option' : 'Include the sample returns option', exact: true});
        assert.ok(await choice.isVisible() && !await choice.isChecked());
        choices.push(choice);
      }
      for (const choice of choices) {
        await activate(choice, 'Space');
        assert.ok(await choice.isChecked());
        assert.ok(!await choices.find(other => other !== choice).isChecked());
        if (touch) await choice.tap();
        else await page.keyboard.press('Space');
        assert.ok(!await choice.isChecked());
      }
      if (!touch) {
        for (let i = 0; i < choices.length; i++) await page.keyboard.press('Shift+Tab');
      }
    }
    assert.deepEqual(await page.evaluate(audit, {model, slots}), []);
    if (touch) await button.tap();
    else await page.keyboard.press('Space');
    assert.ok(await detail.isHidden());
    assert.equal(await button.getAttribute('aria-expanded'), 'false');
  }
  summary.matrix.push({...metrics, states: states.length});
}

// Only the two exact local GETs can continue. Exercise the refusal branch with
// a fake route so the external canary never enters DNS or the network stack.
function guard(rejected) {
  return async route => {
    const req = route.request();
    if (req.method() !== 'GET' || ![...files.keys()].some(p => req.url() === summary.origin + p)) {
      rejected.push(req.url());
      return route.abort('blockedbyclient');
    }
    return route.continue();
  };
}

async function runBrowser(plan, touch) {
  const profile = qa.createProfile(plan, 'm2-v');
  const viewport = touch ? {width: 390, height: 844} : {width: 1366, height: 768};
  let context;
  try {
    context = await chromium.launchPersistentContext(profile.dir, {
      executablePath, headless: true, viewport, hasTouch: touch, isMobile: touch,
      serviceWorkers: 'block', args: ['--disable-background-networking', '--disable-sync',
        '--disable-component-update', '--no-proxy-server', '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1']
    });
    await context.route('**/*', guard(summary.violations));
    await context.routeWebSocket('**/*', socket => {
      summary.violations.push(socket.url());
      return socket.close();
    });
    const page = context.pages()[0] || await context.newPage();
    page.setDefaultTimeout(5000);
    page.on('pageerror', error => summary.violations.push(error.message));
    page.on('console', msg => {
      if (['error', 'warning'].includes(msg.type())) summary.violations.push(msg.text());
    });
    summary.browser = context.browser().version();
    for (const theme of ['light', 'dark']) {
      for (const motion of ['no-preference', 'reduce']) await exercise(page, viewport, touch, theme, motion);
    }
    if (!touch) {
      await seedFaults(page);
      // A disallowed same-origin path proves interception is installed in the browser.
      // If interception is absent the HTTP server also records a violation.
      const probe = await context.newPage();
      const url = summary.origin + '/guard-probe';
      await assert.rejects(probe.goto(url), /ERR_BLOCKED_BY_CLIENT/);
      assert.deepEqual(summary.violations, [url]);
      summary.loopbackProbe = summary.violations.pop();
      await probe.close();
    }
  } finally {
    await context?.close();
    assert.ok(qa.removeProfile(profile));
    summary.profiles.push({name: profile.name, removed: true});
  }
}

async function main() {
  assert.equal(process.argv.length, 2);
  const plan = qa.refuseUnsafe([]);
  checkModel();
  const port = await qa.freePort(plan.registry);
  qa.checkPort(port, plan.registry);
  summary.origin = 'http://127.0.0.1:' + port;
  const canary = 'https://egress.invalid/m2';
  const blocked = [];
  await guard(blocked)({
    request: () => ({url: () => canary, method: () => 'GET'}),
    continue: () => assert.fail('egress allowed'),
    abort: reason => { summary.egressSelfTest = reason; }
  });
  assert.deepEqual(blocked, [canary]);
  assert.equal(summary.egressSelfTest, 'blockedbyclient');

  const server = http.createServer((req, res) => {
    const file = files.get(req.url);
    if (!file || req.method !== 'GET' || req.headers.host !== '127.0.0.1:' + port) {
      summary.violations.push('unexpected local request');
      return res.writeHead(403).end();
    }
    summary.requests.push(req.url);
    res.writeHead(200, {'Content-Type': file.type + '; charset=utf-8', 'Cache-Control': 'no-store',
      'X-Content-Type-Options': 'nosniff'});
    res.end(file.bytes);
  });
  server.listen(port, '127.0.0.1');
  await once(server, 'listening');
  try {
    await runBrowser(plan, false);
    await runBrowser(plan, true);
  } finally {
    server.close();
  }
  assert.deepEqual(summary.violations, []);
  assert.equal(summary.matrix.length, 8);
  assert.deepEqual(summary.requests, Array.from({length: 8 + summary.rejected.length}, () => [...files.keys()]).flat());
  summary.externalRequests = summary.violations.length;
  console.log(JSON.stringify(summary, null, 2));
}
main().catch(error => {
  console.error(error, summary.violations);
  process.exitCode = 1;
});
