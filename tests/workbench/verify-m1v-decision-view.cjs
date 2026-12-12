#!/usr/bin/env node
'use strict';
// M1-V decision view fixture assertions.
// Built-in modules only; no browser, no server, no network.
// Usage: node tests/workbench/verify-m1v-decision-view.cjs
// Exit 0 only when every assertion and every seeded-fault self-check passes.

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
const dns = require('dns');
for (const fn of ['lookup', 'resolve', 'resolve4', 'resolve6']) dns[fn] = deny('dns.' + fn);
if (dns.promises) for (const fn of ['lookup', 'resolve']) dns.promises[fn] = deny('dns.promises.' + fn);
globalThis.fetch = deny('fetch');

const fs = require('fs');
const path = require('path');

const DIR = __dirname;
const JSON_PATH = path.join(DIR, 'm1v-decision-view.fixture.json');
const HTML_PATH = path.join(DIR, 'm1v-decision-view.fixture.html');
const REQUIRED_STATES = ['review', 'deferred', 'blocked'];
const LIVE_CONTROL = /(publish|purchase|buy|checkout|order|pay|上架|发布|购买|下单|支付|结算)/i;

// ---- Minimal tag scanner (fixture is authored as flat, well-formed HTML).
function attrs(tag) {
  const out = {};
  const re = /([a-zA-Z_:][\w:.-]*)(?:\s*=\s*"([^"]*)")?/g;
  const body = tag.replace(/^<\s*[\w-]+/, '').replace(/\/?>$/, '');
  let m;
  while ((m = re.exec(body))) out[m[1].toLowerCase()] = m[2] === undefined ? '' : m[2];
  return out;
}
function sections(html) {
  const out = [];
  const re = /<section\b[^>]*>([\s\S]*?)<\/section>/g;
  let m;
  while ((m = re.exec(html))) out.push({ open: m[0].match(/^<section\b[^>]*>/)[0], body: m[1] });
  return out;
}
function tags(html, name) {
  return html.match(new RegExp('<' + name + '\\b[^>]*>', 'gi')) || [];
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

  const byState = new Map(model.states.map((s) => [s.state, s]));
  for (const s of REQUIRED_STATES) f(byState.has(s), 'missing state in JSON: ' + s);

  const secs = sections(html);
  const names = new Set();
  for (const want of REQUIRED_STATES) {
    const sec = secs.find((x) => attrs(x.open)['data-state'] === want);
    f(!!sec, 'missing state section in view: ' + want);
    if (!sec) continue;
    const m = byState.get(want) || {};
    const a = attrs(sec.open);

    // Distinct, non-empty accessible name matching the model.
    const name = (a['aria-label'] || '').trim();
    f(name.length > 0, want + ': accessible name empty');
    f(name === m.accessible_name, want + ': accessible name differs from model');
    f(!names.has(name), want + ': accessible name not distinct');
    names.add(name);

    // Evidence time: machine-readable, equal to model, not in the future, age consistent.
    const times = tags(sec.body, 'time');
    f(times.length === 1, want + ': expected exactly one <time>');
    const ta = times[0] ? attrs(times[0]) : {};
    const t = Date.parse(ta.datetime);
    f(Number.isFinite(t), want + ': evidence time not machine-readable');
    f(ta.datetime === m.evidence_time, want + ': evidence time differs from model');
    f(t <= asOf, want + ': evidence time is after as_of');
    const ageH = Math.round((asOf - t) / 3600000);
    f(String(ageH) === ta['data-evidence-age-hours'], want + ': displayed age attr ' + ta['data-evidence-age-hours'] + ' != computed ' + ageH);
    f(ageH === m.evidence_age_hours, want + ': model age != computed');
    const timeText = inner(sec.body, /<time\b[^>]*>([\s\S]*?)<\/time>/);
    f(!!timeText && timeText.includes(ageH + ' 小时前'), want + ': visible age text missing');

    // Evidence source.
    const src = inner(sec.body, /data-field="evidence_source"[^>]*>([\s\S]*?)<\/span>/);
    f(!!src && src === m.evidence_source, want + ': evidence source missing or differs');

    // Reason: visible text and code match model.
    const reasonTag = (sec.body.match(/<span\b[^>]*data-field="reason"[^>]*>/) || [])[0];
    const reason = inner(sec.body, /data-field="reason"[^>]*>([\s\S]*?)<\/span>/);
    f(!!reason && reason === m.reason, want + ': reason missing or differs');
    f(!!reasonTag && attrs(reasonTag)['data-reason-code'] === m.reason_code, want + ': reason code differs');

    // Unknown returns/after-sales: shown as unknown, zero default selection.
    const fsTag = (sec.body.match(/<fieldset\b[^>]*data-field="returns_after_sales"[^>]*>/) || [])[0];
    f(!!fsTag, want + ': returns/after-sales group missing');
    if (m.returns_after_sales === 'unknown') {
      f(!!fsTag && attrs(fsTag)['data-value'] === 'unknown', want + ': returns/after-sales not marked unknown');
      const legend = inner(sec.body, /<legend\b[^>]*>([\s\S]*?)<\/legend>/);
      f(!!legend && legend.includes('未知'), want + ': unknown not visible in legend');
    }
    const inputs = tags(sec.body, 'input').map(attrs);
    f(inputs.length === model.returns_after_sales_options.length, want + ': option count differs');
    const selected = inputs.filter((i) => 'checked' in i || 'selected' in i || i['aria-checked'] === 'true');
    f(selected.length === 0, want + ': ' + selected.length + ' default selection(s), expected 0');
    for (const opt of tags(sec.body, 'option')) f(!('selected' in attrs(opt)), want + ': <option selected> present');
  }

  // Zero live publish/purchase controls anywhere in the view.
  const ctl = [];
  for (const n of ['button', 'a', 'form', 'input', 'select', 'textarea']) {
    for (const t of tags(html, n)) {
      const a = attrs(t);
      const hay = [a.value, a['aria-label'], a.name, a.href, a.action, a.id, a.title, a.type].filter(Boolean).join(' ');
      if (n === 'button' || n === 'a' || n === 'form' || (n === 'input' && /^(submit|button|image)$/i.test(a.type || ''))) ctl.push(n);
      if (LIVE_CONTROL.test(hay)) ctl.push(n + ':' + hay);
    }
  }
  const btnText = (html.match(/<(button|a)\b[^>]*>([\s\S]*?)<\/\1>/gi) || []).filter((x) => LIVE_CONTROL.test(x.replace(/<[^>]+>/g, '')));
  f(ctl.length === 0 && btnText.length === 0, 'live publish/purchase/action controls present: ' + JSON.stringify(ctl.concat(btnText)));

  // Zero external references (the view can trigger no outbound request).
  const ext = html.match(/\b(?:src|href|action|srcset|poster|data)\s*=\s*"(?:https?:)?\/\/[^"]*"|url\(\s*['"]?(?:https?:)?\/\//gi) || [];
  f(ext.length === 0, 'external references present: ' + JSON.stringify(ext));
  f(!/<(script|link|iframe|img|object|embed)\b/i.test(html), 'resource-loading element present');

  return fails;
}

// ---- Run.
let failed = 0;
function report(label, ok, detail) {
  console.log((ok ? 'PASS ' : 'FAIL ') + label + (detail ? ' :: ' + detail : ''));
  if (!ok) failed++;
}

const model = JSON.parse(fs.readFileSync(JSON_PATH, 'utf8'));
const html = fs.readFileSync(HTML_PATH, 'utf8');
const base = check(model, html);
report('fixture assertions (' + REQUIRED_STATES.join('/') + ')', base.length === 0, base.join('; '));

// Seeded faults: each mutation must make check() fail.
const clone = (o) => JSON.parse(JSON.stringify(o));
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
  ['model/view reason mismatch', (() => { const m = clone(model); m.states[2].reason = 'x'; return m; })(), html],
];
for (const [label, m, h] of seeds) {
  const r = check(m, h);
  report('seeded fault rejected: ' + label, r.length > 0, r.length ? '' : 'fault not detected');
}

report('external calls', egress.length === 0, egress.length ? egress.join(',') : '');
console.log('M1-V external_calls=' + egress.length + ' failures=' + failed);
process.exit(failed === 0 ? 0 : 1);
