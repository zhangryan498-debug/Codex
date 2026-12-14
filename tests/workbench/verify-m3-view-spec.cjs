'use strict';

// A1 checks the contract in memory. Later entry suites measure the real DOM.
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const {isDeepStrictEqual} = require('node:util');
const registry = require('../../tools/dt-client-poster-mvp/workbench-defaults.json');

const tuple = ['profile', 'workspace_id', 'case_id', 'line', 'decision_id', 'preview_sha256'];
const responseFields = ['connected_panel', 'request_epoch', 'screening', 'loop_product_id', 'revision_high_water_mark'];
const prohibited = [
  'provider_called', 'model_called', 'media_generated', 'generation_verified', 'ffmpeg_called',
  'gflow_called', 'asr_executed', 'source_media_copied', 'publication_authorized',
  'live_performance_verified', 'causal_roi_proven', 'registration_submitted', 'coupon_written',
  'inventory_locked', 'price_written_to_store', 'live_stream_captured', 'alert_dispatched_externally',
  'intervention_executed', 'account_mutated', 'campaign_created', 'bid_written', 'spend_executed'
];
const states = {
  ready: {status: 'READY', response: 'validate_before_explicit_confirmation'},
  blocked: {status: 'BLOCKED', response: 'show_blockers_and_only_eligible_corrections'},
  partial_evidence: {status: 'PARTIAL', uncertainty: 'data', response: 'show_unknowns_freeze_dependent_actions'},
  auth_expired_401: {http: 401, response: 'inspect_after_session_refresh'},
  throttled_429: {http: 429, response: 'show_wait_then_manual_inspection'},
  offline: {transport: 'offline', response: 'inspect_on_manual_reconnect'},
  commit_uncertain: {
    status: 'UNCERTAIN', uncertainty: 'submission', lockBusinessCommits: true,
    response: 'inspect_then_reconcile_with_trusted_proof_only'
  },
  settled: {status: 'SETTLED', response: 'show_exact_accepted_simulated_readback'},
  terminal_failure: {status: 'TERMINAL_FAILURE', response: 'preserve_failure_no_retry'},
  historical: {status: 'HISTORICAL', response: 'read_only_history', reuse_allowed: false}
};

function configurations() {
  const rows = [];
  for (const line of ['TK/PH', 'CN/Douyin']) {
    for (const viewport of [[1366, 768, 'keyboard'], [390, 844, 'touch']]) {
      for (const theme of ['light', 'dark']) {
        for (const motion of ['normal', 'reduced']) rows.push([line, ...viewport, theme, motion]);
      }
    }
  }
  return rows;
}

// Closed schema. Ordered lists pin tuple positions, matrix coordinates and focus priorities.
const expected = {
  schema: 'm3-view-v1', scope: 'synthetic_offline', simulated_only: true,
  execution_authorized: false, commercial_signoff: false, native_language_hs08_signoff: false,
  holds: Object.fromEntries(Array.from({length: 8}, (_, i) => ['HS-0' + (i + 1), 'open'])),
  effects: Object.fromEntries(prohibited.map(key => [key, false])),
  cn_snapshot: {listing_publish_allowed: false, generation_verified: false, full_cn_five_action_ui_accepted: false},
  entry: {
    capability: 'm3_cases', ordinaryProfileChanges: 0, maxActivePerId: 1,
    customerPage: {CUSTOMER_PAGE_EDITS: 4, oldOccurrencesEach: 1, customer_page: 'success'},
    'TK/PH': {mount: '#m3-ph-entry', beside: 'M1.preview.active.m2Listing',
      bind: ['screening', 'current_decision', 'receipt_pin']},
    'CN/Douyin': {mount: '#m3-cn-workspace', optIn: true, caseSelector: true, hiddenWhenAbsent: true},
    history: {location: 'configured_case_selector', after: ['defer', 'stop'],
      readOnly: true, independentOfPhDraft: true, reuse_allowed: false}
  },
  sites: {
    'TK/PH': {platform: 'tiktok', unit: 'PHP centavos', zone: 'Asia/Manila', locale: 'en-PH',
      reviewPending: 'fil-PH', rate: 'cod_terminal_loss', settlement: ['confirmed_collected', 'pending_order_value'],
      channels: ['product_gmv_max', 'tiktok_purchase_ads', 'live_gmv_max_target_roi', 'live_gmv_max_max_delivery']},
    'CN/Douyin': {platform: 'douyin', unit: 'CNY fen', zone: 'Asia/Shanghai', locale: 'zh-CN',
      rate: 'refund_profit_erosion', settlement: ['settled_net'],
      channels: ['qianchuan_product', 'qianchuan_multiplication', 'qianchuan_live']}
  },
  operations: {
    M3A: {cnOnly: ['cn_choice', 'cn_listing'], both: ['content_v1', 'observe', 'content_v2']},
    M3B: {extends: 'M3A', both: ['price', 'alert', 'setup', 'bid', 'maintain', 'control', 'settlement', 'confirm_defer']}
  },
  states,
  beforeAction: ['source', 'simulation', 'uncertainty', 'pending_amounts', 'reason', 'consequences', 'immutable_history'],
  errors: {
    recoverable: ['preserve_input', 'preserve_focus'],
    validation: {'aria-invalid': 'true', 'aria-describedby': 'inline_error_id',
      oneInvalid: 'first_invalid', multipleInvalid: 'summary', summaryLinks: 'invalid_controls_in_logical_order'},
    exposeOnly: ['safe_code', 'safe_message', 'field_refs'], conflict409: 'inspect_current_before_revalidate',
    invalid422: 'show_safe_field_errors', unknownCommitOutcome: 'commit_uncertain', successRequires: 'exact_accepted_readback'
  },
  layout: {
    width: 'scrollWidth <= clientWidth', horizontalOverflowPx: 0, clippedElements: 0,
    minTouchCssPx: [44, 44], labelledControls: true, focusOrder: 'logical', focusOutlineVisible: true,
    parsedRgbaAlpha: 255, liveStatus: 'announced', nonColorText: true, feedback: 'immediate',
    businessWaitMs: 0, reducedMotionDuration: '0s', newMotionCapsViolations: 0
  },
  storage: {medium: 'sessionStorage', key: tuple, restoreOn: ['navigation', 'reload'],
    requireExactRevision: true, autoResubmit: false, undo: 'unsaved_local_edits_only'},
  fence: {matchStorageKey: true, require: responseFields, methods: ['GET', 'POST'],
    outcomes: ['success', 'error'], invalidateOn: ['change', 'stop'],
    staleEffects: {reviveActions: false, clearErrors: false, stealFocus: false}},
  transport: {
    host: '127.0.0.1', port: 'ephemeral', excludedPorts: [8735, 8769, 8772, 8775, 8778, 8788],
    allow: ['GET /api/m3/case', 'POST /api/m3/validate', 'POST /api/m3/event', 'POST /api/m3/reconcile'],
    faults: 'browser_interception', serverFaultSwitches: false, failBeforeTransport: ['invalid.example', '/publish'],
    allowedAttempts: {external: 0, publish: 0, media: 0, fonts: 0, cdn: 0}
  },
  workflow: {
    caseSource: 'session.m3_cases', refreshOnSuccession: true, clientSelectsWorkspace: false,
    nullDecision: 'initial_cn_choice_only', writes: {case: false, validate: false,
      event: 'one_valid_attempt', reconcile: 'proven_active_resolution_only'},
    eventRequires: ['case_id', 'decision_id', 'expected_revision', 'preview_sha256', 'operation', 'choices', 'idempotency_key'],
    inspectBeforeRetry: true, autoRetry: false, newKeyUnlocks: false, safetyStopOverridesUncertainty: true,
    on403: 'deny', on400: 'invalid_payload', on409: 'inspect_no_replay', on422: 'safe_errors_or_block',
    on500: 'internal_error_inspect_before_action', noStore: true
  },
  matrixColumns: ['line', 'width', 'height', 'input', 'theme', 'motion'],
  applyAllStatesToEachCell: true,
  configurations: {M3A: configurations(), M3B: configurations()}
};

function fail(code) {
  throw Object.assign(new Error(code), {code});
}

function validate(actual, rule = expected, field = 'M3') {
  if (typeof rule !== 'object' || Array.isArray(rule)) {
    if (!isDeepStrictEqual(actual, rule)) fail(field);
    return 1;
  }
  if (!actual || typeof actual !== 'object' || Array.isArray(actual)) fail(field);
  let checks = 1;
  for (const [key, value] of Object.entries(rule)) {
    const code = field + '.' + key;
    if (!Object.hasOwn(actual, key)) fail(code);
    checks += validate(actual[key], value, code);
  }
  for (const key of Object.keys(actual)) {
    if (!Object.hasOwn(rule, key)) fail(field + '.extra');
  }
  return checks;
}

const raw = fs.readFileSync(path.join(__dirname, 'fixtures/m3/view.json'), 'utf8');
let spec;
try {
  spec = JSON.parse(raw);
} catch {
  fail('M3.invalid_json');
}
const checks = validate(spec);
// Require unambiguous JSON even when a duplicate key would parse to the expected last value.
const compact = raw.replace(/"(?:[^"\\]|\\.)*"|\s+/g, token => token.startsWith('"') ? token : '');
if (compact !== JSON.stringify(spec)) fail('M3.noncanonical_or_duplicate');
assert.deepEqual(spec.transport.excludedPorts, registry.reserved_ports);

// Model the decision at interception time. No sockets or requests are created.
function guard(method, target, origin) {
  const url = new URL(target, origin);
  if (url.origin !== origin || url.username || url.password) fail('M3.external');
  if (!spec.transport.allow.includes(method + ' ' + url.pathname)) fail('M3.forbidden_path');
}

const origin = 'http://' + spec.transport.host + ':51111';
for (const route of spec.transport.allow) guard(...route.split(' '), origin);
const [external, publish] = spec.transport.failBeforeTransport;
assert.throws(() => guard('GET', 'https://' + external, origin), {code: 'M3.external'});
assert.throws(() => guard('POST', publish, origin), {code: 'M3.forbidden_path'});

// A restore requires equality. A response can advance the revision, never lower it.
function sameScope(a, b) {
  return spec.storage.key.every(key => a[key] === b[key]);
}

function canRestore(saved, now) {
  return sameScope(saved, now) && saved.revision === now.revision;
}

function accepts(reply, now) {
  return sameScope(reply, now) && spec.fence.require.every(key => {
    if (key === 'connected_panel') return now.connected_panel;
    if (key === 'revision_high_water_mark') return reply.revision >= now.revision_high_water_mark;
    return reply[key] === now[key];
  });
}

let staleRejected = 0;
let restoresRejected = 0;
for (const line of Object.keys(spec.sites)) {
  const start = {profile: 'qa', workspace_id: 'w', case_id: 'a'.repeat(32), line,
    decision_id: 'b'.repeat(32), preview_sha256: 'c'.repeat(64), revision: 2,
    connected_panel: true, request_epoch: 1, screening: 'S1', loop_product_id: 'P1', revision_high_water_mark: 2};
  assert.ok(canRestore(start, {...start}));
  for (const key of [...tuple, 'revision']) {
    assert.ok(!canRestore(start, {...start, [key]: key === 'revision' ? 3 : 'different'}), key);
    restoresRejected++;
  }
  assert.ok(accepts(start, start));
  assert.ok(accepts({...start, revision: 3}, start));
  const changes = {connected_panel: false, request_epoch: 2, screening: 'S2',
    loop_product_id: 'P2', revision_high_water_mark: 3};
  for (const key of tuple) changes[key] = 'different';
  for (const method of spec.fence.methods) {
    for (const outcome of spec.fence.outcomes) {
      for (const [field, value] of Object.entries(changes)) {
        assert.ok(!accepts({...start, method, outcome}, {...start, [field]: value}), [method, outcome, field].join('/'));
        staleRejected++;
      }
    }
  }
}

const rejected = [];
function fault(field, mutate, label = field) {
  const copy = structuredClone(spec);
  mutate(copy);
  const code = 'M3.' + field;
  assert.throws(() => validate(copy), {code}, label);
  rejected.push({label, code});
}

// Exercise each required property independently, including nested fields.
function omissions(node, keys = []) {
  for (const [key, value] of Object.entries(node)) {
    const trail = [...keys, key];
    fault(trail.join('.'), copy => {
      const parent = keys.reduce((obj, part) => obj[part], copy);
      delete parent[key];
    }, 'omit ' + trail.join('.'));
    if (typeof value === 'object' && !Array.isArray(value)) omissions(value, trail);
  }
}
omissions(spec);

for (const checkpoint of Object.keys(spec.configurations)) {
  const field = 'configurations.' + checkpoint;
  for (const [i, row] of spec.configurations[checkpoint].entries()) {
    fault(field, v => v.configurations[checkpoint].splice(i, 1), checkpoint + ' missing ' + row.join('/'));
  }
  fault(field, v => { v.configurations[checkpoint][1] = v.configurations[checkpoint][0]; }, checkpoint + ' duplicate');
}
for (const field of ['storage.key', 'fence.require', 'transport.failBeforeTransport']) {
  const [section, key] = field.split('.');
  spec[section][key].forEach((item, i) => {
    fault(field, v => v[section][key].splice(i, 1), field + ' missing ' + item);
  });
}
for (const key of ['simulated_only', 'execution_authorized', 'commercial_signoff', 'native_language_hs08_signoff']) {
  fault(key, v => { v[key] = !v[key]; });
}
for (const section of ['effects', 'cn_snapshot', 'holds']) {
  for (const key of Object.keys(spec[section])) {
    fault(section + '.' + key, v => { v[section][key] = section === 'holds' ? 'closed' : true; });
  }
}
for (const [field, value] of [
  ['states.partial_evidence.status', 'UNCERTAIN'], ['states.commit_uncertain.uncertainty', 'data'],
  ['layout.minTouchCssPx', [43, 44]], ['layout.minTouchCssPx', [44, 43]],
  ['layout.parsedRgbaAlpha', 254], ['layout.reducedMotionDuration', '0.1s'],
  ['layout.newMotionCapsViolations', 1], ['layout.horizontalOverflowPx', 1],
  ['errors.validation.aria-invalid', 'false'], ['errors.validation.aria-describedby', 'unlinked'],
  ['workflow.newKeyUnlocks', true], ['workflow.autoRetry', true], ['workflow.safetyStopOverridesUncertainty', false],
  ['storage.autoResubmit', true], ['storage.requireExactRevision', false], ['storage.undo', 'committed'],
  ['fence.staleEffects.reviveActions', true], ['fence.staleEffects.clearErrors', true],
  ['fence.staleEffects.stealFocus', true], ['entry.ordinaryProfileChanges', 1],
  ['entry.CN/Douyin.optIn', false], ['entry.history.readOnly', false], ['entry.maxActivePerId', 2],
  ['transport.host', '0.0.0.0'], ['transport.port', 8788], ['transport.allow', ['POST https://invalid.example/publish']]
]) {
  fault(field, v => {
    const keys = field.split('.');
    const last = keys.pop();
    keys.reduce((obj, key) => obj[key], v)[last] = value;
  }, field + '=' + JSON.stringify(value));
}
fault('extra', v => { v.liveUrl = 'https://invalid.example'; }, 'unexpected live URL');

console.log(JSON.stringify({
  scope: spec.scope, simulated_only: spec.simulated_only, execution_authorized: spec.execution_authorized,
  commercial_signoff: spec.commercial_signoff, native_language_hs08_signoff: spec.native_language_hs08_signoff,
  holds: spec.holds, cn_snapshot: spec.cn_snapshot, effects: spec.effects,
  mode: 'offline_contract', browser_invoked: false, checks, states: Object.keys(states).length,
  configurations: Object.fromEntries(Object.entries(spec.configurations).map(([id, rows]) => [id, rows.length])),
  staleRejected, restoresRejected, blockedBeforeTransport: [external, publish],
  externalRequests: 0, faultCount: rejected.length, rejected
}, null, 2));
