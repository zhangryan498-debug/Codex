#!/usr/bin/env node
'use strict';
// M1-V decision view fixture assertions.
// Built-in modules only; no browser, no server, no network.
// Usage: node tests/workbench/verify-m1v-decision-view.cjs
// Exit 0 only when every assertion, every seeded-fault self-check and the egress self-test pass.

// ---- Egress guard: installed before anything else. Any attempt is counted and refused.
const egress = [];
function deny(name) {
  return function () {
    egress.push(name);
    throw new Error('M1-V egress blocked: ' + name);
  };
}
for (const mod of ['http', 'https', 'http2', 'net', 'tls', 'dgram']) {
  const m = require(mod);
  for (const fn of ['request', 'get', 'connect', 'createConnection', 'createSocket']) {
    if (typeof m[fn] === 'function') m[fn] = deny(mod + '.' + fn);
  }
}
const net = require('net');
net.Socket.prototype.connect = deny('net.Socket.prototype.connect');
const dns = require('dns');
for (const fn of ['lookup', 'resolve', 'resolve4', 'resolve6']) dns[fn] = deny('dns.' + fn);
if (dns.promises) for (const fn of ['lookup', 'resolve']) dns.promises[fn] = deny('dns.promises.' + fn);
globalThis.fetch = deny('fetch');
if (typeof globalThis.WebSocket !== 'undefined') globalThis.WebSocket = deny('WebSocket');

const fs = require('fs');
const path = require('path');

const DIR = __dirname;
const JSON_PATH = path.join(DIR, 'm1v-decision-view.fixture.json');
const HTML_PATH = path.join(DIR, 'm1v-decision-view.fixture.html');
const REQUIRED_STATES = ['review', 'deferred', 'blocked'];
const LIVE_CONTROL = /(publish|purchase|buy|checkout|order|pay|上架|发布|购买|下单|支付|结算)/i;
const INTERACTIVE_ROLE = /^(button|link|menuitem|menuitemcheckbox|menuitemradio|switch|tab)$/i;
const URL_ATTRS = ['src', 'href', 'action', 'srcset', 'poster', 'data', 'formaction', 'xlink:href'];
const EXTERNAL_URL = /^\s*(?:(?:[a-z][a-z0-9+.-]*:)?\/\/|https?:)/i;
const TZ_SUFFIX = /(?:Z|[+-]\d{2}:\d{2})$/;

// ---- Minimal tag scanner (fixture is authored as flat, well-formed HTML).
// Attribute values may be double-quoted, single-quoted or unquoted.
function attrs(tag) {
  const out = {};
  const re = /([a-zA-Z_:][\w:.-]*)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+)))?/g;
  const body = tag.replace(/^<\s*[\w-]+/, '').replace(/\/?>$/, '');
  let m;
  while ((m = re.exec(body))) out[m[1].toLowerCase()] = m[2] ?? m[3] ?? m[4] ?? '';
  return out;
}
function sections(html) {
  const out = [];
  const re = /<section\b[^>]*>([\s\S]*?)<\/section>/gi;
  let m;
  while ((m = re.exec(html))) out.push({ open: m[0].match(/^<section\b[^>]*>/i)[0], body: m[1] });
  return out;
}
function tags(html, name) {
  return html.match(new RegExp('<' + name + '\\b[^>]*>', 'gi')) || [];
}
function allTags(html) {
  const out = [];
  const re = /<([a-zA-Z][\w-]*)\b[^>]*>/g;
  let m;
  while ((m = re.exec(html))) out.push({ name: m[1].toLowerCase(), tag: m[0], end: re.lastIndex });
  return out;
}
function innerAfter(html, name, from) {
  const rest = html.slice(from);
  const close = rest.search(new RegExp('</' + name + '\\s*>', 'i'));
  return (close < 0 ? '' : rest.slice(0, close)).replace(/<[^>]+>/g, '').trim();
}
function inner(html, re) {
  const m = html.match(re);
  return m ? m[1].replace(/<[^>]+>/g, '').trim() : null;
}

// ---- Assertions. Returns a list of failure strings (empty = pass).
function check(model, html) {
  const fails = [];
  const f = (c, msg) => { if (!c) fails.push(msg); };

  f(model.synthetic === true, 'fixture must be marked synthetic');
  const asOf = Date.parse(model.as_of);
  f(Number.isFinite(asOf), 'as_of must be a valid timestamp');
  f(typeof model.as_of === 'string' && TZ_SUFFIX.test(model.as_of), 'as_of must carry an explicit timezone (Z or ±hh:mm)');

  f(Array.isArray(model.states), 'states must be an array');
  const states = Array.isArray(model.states) ? model.states : [];
  f(states.length === REQUIRED_STATES.length, 'states must have exactly ' + REQUIRED_STATES.length + ' entries, got ' + states.length);
  const byState = new Map(states.map((s) => [s && s.state, s]));
  f(byState.size === REQUIRED_STATES.length, 'states must be distinct: ' + byState.size + ' unique of ' + states.length);
  for (const s of REQUIRED_STATES) f(byState.has(s), 'missing state in JSON: ' + s);
  const options = Array.isArray(model.returns_after_sales_options) ? model.returns_after_sales_options : [];
  f(options.length > 0, 'returns_after_sales_options must be a non-empty array');

  const secs = sections(html);
  f(tags(html, 'section').length === REQUIRED_STATES.length, 'expected exactly ' + REQUIRED_STATES.length + ' <section> elements, got ' + tags(html, 'section').length);
  f(secs.length === REQUIRED_STATES.length, 'expected exactly ' + REQUIRED_STATES.length + ' closed sections, got ' + secs.length);
  for (const sec of secs) {
    const st = attrs(sec.open)['data-state'];
    f(REQUIRED_STATES.includes(st), 'unexpected section data-state: ' + st);
  }

  const names = new Set();
  const radioNames = new Set();
  for (const want of REQUIRED_STATES) {
    const matches = secs.filter((x) => attrs(x.open)['data-state'] === want);
    f(matches.length === 1, want + ': expected exactly one section, got ' + matches.length);
    const sec = matches[0];
    f(!!sec, 'missing state section in view: ' + want);
    if (!sec) continue;
    const m = byState.get(want) || {};
    const a = attrs(sec.open);

    // Section must stay exposed and named by its own aria-label.
    f(!('hidden' in a), want + ': section is hidden');
    f(String(a['aria-hidden'] || '').toLowerCase() !== 'true', want + ': section is aria-hidden');
    f(!/^(none|presentation)$/i.test((a.role || '').trim()), want + ': section role removes semantics');
    f(!('aria-labelledby' in a), want + ': aria-labelledby overrides aria-label');

    // Distinct, non-empty accessible name matching the model.
    const name = (a['aria-label'] || '').trim();
    f(name.length > 0, want + ': accessible name empty');
    f(name === m.accessible_name, want + ': accessible name differs from model');
    f(!names.has(name), want + ': accessible name not distinct');
    names.add(name);

    // Evidence time: machine-readable, timezone explicit, equal to model, not in the future, age consistent.
    const times = tags(sec.body, 'time');
    f(times.length === 1, want + ': expected exactly one <time>');
    const ta = times[0] ? attrs(times[0]) : {};
    const t = Date.parse(ta.datetime);
    f(Number.isFinite(t), want + ': evidence time not machine-readable');
    f(typeof ta.datetime === 'string' && TZ_SUFFIX.test(ta.datetime), want + ': evidence time lacks explicit timezone');
    f(ta.datetime === m.evidence_time, want + ': evidence time differs from model');
    f(t <= asOf, want + ': evidence time is after as_of');
    const ageH = Math.round((asOf - t) / 3600000);
    f(String(ageH) === ta['data-evidence-age-hours'], want + ': displayed age attr ' + ta['data-evidence-age-hours'] + ' != computed ' + ageH);
    f(ageH === m.evidence_age_hours, want + ': model age != computed');
    const timeText = inner(sec.body, /<time\b[^>]*>([\s\S]*?)<\/time>/i);
    f(!!timeText && timeText.includes(ageH + ' 小时前'), want + ': visible age text missing');
    const shownTime = typeof m.evidence_time === 'string' ? m.evidence_time.slice(0, 16).replace('T', ' ') : null;
    f(!!shownTime && !!timeText && timeText.includes(shownTime), want + ': visible evidence time text missing');

    // Evidence source.
    const src = inner(sec.body, /data-field=["']?evidence_source["']?[^>]*>([\s\S]*?)<\/span>/i);
    f(!!src && src === m.evidence_source, want + ': evidence source missing or differs');

    // Reason: visible text and code match model.
    f(typeof m.reason_code === 'string' && m.reason_code.trim().length > 0, want + ': reason_code must be a non-empty string');
    const reasonTag = (sec.body.match(/<span\b[^>]*data-field=["']?reason["'\s>][^>]*>?/i) || [])[0];
    const reason = inner(sec.body, /data-field=["']?reason["']?[^>]*>([\s\S]*?)<\/span>/i);
    f(!!reason && reason === m.reason, want + ': reason missing or differs');
    f(!!reasonTag && attrs(reasonTag)['data-reason-code'] === m.reason_code, want + ': reason code differs');

    // Unknown returns/after-sales: strictly unknown in model and view, options exact, zero default selection.
    f(m.returns_after_sales === 'unknown', want + ': model returns_after_sales must be "unknown", got ' + JSON.stringify(m.returns_after_sales));
    const fsets = [];
    const fre = /<fieldset\b[^>]*>([\s\S]*?)<\/fieldset>/gi;
    let fm;
    while ((fm = fre.exec(sec.body))) {
      const open = fm[0].match(/^<fieldset\b[^>]*>/i)[0];
      if (attrs(open)['data-field'] === 'returns_after_sales') fsets.push({ a: attrs(open), body: fm[1] });
    }
    f(fsets.length === 1, want + ': expected exactly one returns/after-sales group, got ' + fsets.length);
    const fsb = fsets[0] || { a: {}, body: '' };
    f(fsb.a['data-value'] === 'unknown', want + ': returns/after-sales not marked unknown');
    const legend = inner(fsb.body, /<legend\b[^>]*>([\s\S]*?)<\/legend>/i);
    f(!!legend && legend.includes('未知'), want + ': unknown not visible in legend');
    const fsInputs = tags(fsb.body, 'input').map(attrs);
    f(fsInputs.length === options.length, want + ': fieldset option count ' + fsInputs.length + ' != ' + options.length);
    f(fsInputs.every((i) => String(i.type || '').toLowerCase() === 'radio'), want + ': fieldset inputs must all be type=radio');
    f(JSON.stringify(fsInputs.map((i) => i.value).sort()) === JSON.stringify(options.slice().sort()), want + ': fieldset option values differ from model');
    const fsNames = new Set(fsInputs.map((i) => (i.name || '').trim()));
    const rn = [...fsNames][0] || '';
    f(fsNames.size === 1 && rn.length > 0, want + ': radios must share one non-empty name');
    f(!radioNames.has(rn), want + ': radio name not distinct across sections');
    radioNames.add(rn);

    const inputs = tags(sec.body, 'input').map(attrs);
    f(inputs.length === options.length, want + ': option count differs');
    const selected = inputs.filter((i) => 'checked' in i || 'selected' in i || /^(true|mixed)$/i.test(i['aria-checked'] || ''));
    f(selected.length === 0, want + ': ' + selected.length + ' default selection(s), expected 0');
    for (const opt of tags(sec.body, 'option')) f(!('selected' in attrs(opt)), want + ': <option selected> present');
  }

  // Zero default selection anywhere; no <select>.
  const defaults = [];
  for (const { name, tag } of allTags(html)) {
    const a = attrs(tag);
    if ('checked' in a || 'selected' in a || /^(true|mixed)$/i.test(a['aria-checked'] || '') || /^true$/i.test(a['aria-selected'] || '')) defaults.push(name);
  }
  f(defaults.length === 0, 'default selection present: ' + JSON.stringify(defaults));
  f(tags(html, 'select').length === 0, '<select> present');

  // Zero live publish/purchase controls anywhere in the view.
  const ctl = [];
  for (const n of ['button', 'a', 'form', 'input', 'select', 'textarea']) {
    for (const t of tags(html, n)) {
      const a = attrs(t);
      const hay = [a.value, a['aria-label'], a.name, a.href, a.action, a.id, a.title, a.type].filter(Boolean).join(' ');
      if (n === 'button' || n === 'a' || n === 'form' || (n === 'input' && /^(submit|button|image|reset)$/i.test(a.type || ''))) ctl.push(n);
      if (LIVE_CONTROL.test(hay)) ctl.push(n + ':' + hay);
    }
  }
  for (const { name, tag, end } of allTags(html)) {
    const a = attrs(tag);
    const roles = (a.role || '').trim().split(/\s+/).filter((r) => INTERACTIVE_ROLE.test(r));
    const handlers = Object.keys(a).filter((k) => /^on/.test(k));
    if (roles.length) ctl.push(name + '[role=' + roles.join(' ') + ']');
    if (handlers.length) ctl.push(name + '[' + handlers.join(',') + ']');
    if (roles.length || handlers.length) {
      const hay = Object.values(a).join(' ') + ' ' + innerAfter(html, name, end);
      if (LIVE_CONTROL.test(hay)) ctl.push(name + ':' + hay.trim());
    }
  }
  const btnText = (html.match(/<(button|a)\b[^>]*>([\s\S]*?)<\/\1>/gi) || []).filter((x) => LIVE_CONTROL.test(x.replace(/<[^>]+>/g, '')));
  f(ctl.length === 0 && btnText.length === 0, 'live publish/purchase/action controls present: ' + JSON.stringify(ctl.concat(btnText)));

  // Zero external references (the view can trigger no outbound request).
  const ext = html.match(/\b(?:src|href|action|srcset|poster|data|formaction|xlink:href)\s*=\s*(?:"(?:https?:)?\/\/[^"]*"|'(?:https?:)?\/\/[^']*'|(?:https?:)?\/\/[^\s>]*)|url\(\s*['"]?\s*(?:[a-z][\w+.-]*:)?\/\//gi) || [];
  for (const { name, tag } of allTags(html)) {
    const a = attrs(tag);
    for (const k of URL_ATTRS) {
      if (!(k in a)) continue;
      const vals = k === 'srcset' ? a[k].split(',').map((c) => c.trim().split(/\s+/)[0]) : [a[k]];
      for (const v of vals) if (EXTERNAL_URL.test(v)) ext.push(name + '[' + k + ']=' + v);
    }
    if (name === 'meta' && String(a['http-equiv'] || '').toLowerCase() === 'refresh') ext.push('meta[http-equiv=refresh]');
  }
  f(ext.length === 0, 'external references present: ' + JSON.stringify(ext));
  f(!/<(script|link|iframe|img|object|embed|video|audio|source|track|base|svg|style)\b/i.test(html), 'resource-loading element present');

  return fails;
}

// ---- Run.
let failed = 0;
function report(label, ok, detail) {
  console.log((ok ? 'PASS ' : 'FAIL ') + label + (detail ? ' :: ' + detail : ''));
  if (!ok) failed++;
}
function safeCheck(m, h) {
  try { return check(m, h); } catch (e) { return ['check threw: ' + e.message]; }
}

const model = JSON.parse(fs.readFileSync(JSON_PATH, 'utf8'));
const html = fs.readFileSync(HTML_PATH, 'utf8');
const base = safeCheck(model, html);
report('fixture assertions (' + REQUIRED_STATES.join('/') + ')', base.length === 0, base.join('; '));

// Seeded faults: each mutation must make check() fail.
const clone = (o) => JSON.parse(JSON.stringify(o));
const withModel = (fn) => { const m = clone(model); fn(m); return m; };
const reviewOpen = '<section data-state="review" aria-label="待审核：合成商品 SYN-M1V-001">';
const seeds = [
  ['duplicate accessible name', model, html.replace('aria-label="已暂缓：合成商品 SYN-M1V-002"', 'aria-label="待审核：合成商品 SYN-M1V-001"')],
  ['missing blocked state', model, html.replace('data-state="blocked"', 'data-state="other"')],
  ['evidence time removed', model, html.replace(/<time datetime="2026-12-10T08:00:00Z"[^>]*>[^<]*<\/time>/, '')],
  ['stale age label', model, html.replace('data-evidence-age-hours="12"', 'data-evidence-age-hours="2"')],
  ['reason removed', model, html.replace('你已选择暂缓：等待供应商补充起订量', '')],
  ['default selection on unknown', model, html.replace('name="ras-002" value="unknown">', 'name="ras-002" value="unknown" checked>')],
  ['publish button', model, html.replace('</main>', '<button type="button">发布上架</button></main>')],
  ['purchase link', model, html.replace('</main>', '<a href="#buy">buy now</a></main>')],
  ['external image', model, html.replace('</main>', '<img src="https://example.invalid/x.png" alt=""></main>')],
  ['model/view reason mismatch', withModel((m) => { m.states[2].reason = 'x'; }), html],
  // Round 2 (Role 2 remediation items 1-4).
  ['single-quoted submit input', model, html.replace('</main>', "<input type='submit' value='publish'></main>")],
  ['single-quoted aria-checked on ras-002', model, html.replace('name="ras-002" value="unknown">', "name=\"ras-002\" value=\"unknown\" aria-checked='true'>")],
  ['model returns_after_sales=false', withModel((m) => { m.states[0].returns_after_sales = false; }), html],
  ['select inside a section', model, html.replace(/<\/fieldset>(\s*)<\/section>/, '</fieldset>$1<select><option value="supported">支持</option></select>$1</section>')],
  ['div role=button publish', model, html.replace('</main>', '<div role="button">发布上架</div></main>')],
  ['video poster single-quoted URL', model, html.replace('</main>', "<video poster='https://example.invalid/p.png'></video></main>")],
  ['duplicate review section', model, html.replace('</main>', '<section data-state="review"></section></main>')],
  ['aria-labelledby on review section', model, html.replace(reviewOpen, reviewOpen.replace('>', ' aria-labelledby="m1v-title">'))],
  ['aria-hidden on review section', model, html.replace(reviewOpen, reviewOpen.replace('>', ' aria-hidden="true">'))],
];
for (const [label, m, h] of seeds) {
  if (h === html && m === model) { report('seeded fault rejected: ' + label, false, 'mutation did not apply'); continue; }
  const r = safeCheck(m, h);
  report('seeded fault rejected: ' + label, r.length > 0, r.length ? '' : 'fault not detected');
}

// External calls made by the fixture and seeded-fault checks (must be zero).
const externalCalls = egress.length;
report('external calls', externalCalls === 0, externalCalls ? egress.join(',') : '');

// Egress self-test: deliberate attempts must each be blocked and recorded.
const probes = [
  ['fetch', () => globalThis.fetch('https://example.invalid/')],
  ['https.get', () => require('https').get('https://example.invalid/')],
  ['net.Socket.prototype.connect', () => new net.Socket().connect(443, 'example.invalid')],
];
for (const [label, fn] of probes) {
  const before = egress.length;
  let blocked = false;
  try { fn(); } catch (e) { blocked = /M1-V egress blocked/.test(e.message); }
  report('egress self-test blocked: ' + label, blocked && egress.length === before + 1, 'recorded=' + egress.slice(before).join(','));
}

console.log('M1-V external_calls=' + externalCalls + ' failures=' + failed);
process.exit(failed === 0 ? 0 : 1);
