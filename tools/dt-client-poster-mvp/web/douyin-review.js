"use strict";
// 视频任务 → 复盘近期抖音作品 (Douyin own-post review), Phase 1 offline workbench slice.
// Read-only. No publish/write controls. Only synthetic fixture transport is bound in Phase 1;
// bound to the authoritative fixture HTTP contract: tools/dt-client-poster-mvp/Douyin-own-post-fixture-contract.md.
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api.core;
  else api.boot(root);
})(typeof window !== "undefined" ? window : globalThis, function () {
  const PINNED_CLI_VERSIONS = new Set(["fixture-1.0.0"]);
  const SOURCES = {cli: "douyin-open-cli", manual: "creator-center-manual"};
  const TASK_KIND = "douyin_own_post_review";
  const FIELD_LABELS = {play_count: "播放", like_count: "点赞", comment_count: "评论", share_count: "分享",
    completion_rate: "完播率", retention_3s: "3 秒留存"};
  const ERROR_TEXT = {
    wrong_account: "账号不一致：当前会话不是已授权账号，已停止读取。请重新扫码或改用创作者中心手动记录。",
    revoked_access: "授权已被撤销，已停止读取。可重新扫码授权，或改用创作者中心手动记录。",
    timeout: "读取超时，未取到新数据。上次核验的快照仍保留；可稍后再按「读取近期作品」重试，或改用手动记录。",
    rate_limit: "平台要求稍后再试。等待结束后可再次读取；上次核验的快照仍保留。",
    malformed_output: "读取结果格式无法识别，已丢弃本次结果。上次核验的快照仍保留；请改用手动记录并告知后端负责人。",
    version_drift: "读取工具版本未经核验，已停止读取。上次核验的快照仍保留；请改用手动记录，待版本重新验收。",
    auth_required: "需要扫码授权后才能读取。",
    auth_expired: "授权已过期，需要重新扫码。",
    binding_mismatch: "任务、版本或快照摘要不一致，已停止显示和交接。草稿备注仍保留。",
    no_evidence: "还没有可交接的内容：请先读取近期作品，或加入至少一条手动记录。",
    ineligible: "当前配置不能打开抖音作品复盘任务。"
  };

  // ---------- pure core (unit-tested in Node) ----------
  function isUnavailable(v) { return v && typeof v === "object" && v.status === "unavailable"; }
  function field(raw, source) {
    if (isUnavailable(raw)) return {status: "unavailable", source: raw.source || source, reason: String(raw.reason || "未说明原因")};
    if (typeof raw === "number" && Number.isFinite(raw)) {
      if (raw < 0) return {status: "unavailable", source, reason: "数值无效（负数）"};
      return {status: "verified", source, value: raw};
    }
    return {status: "unavailable", source, reason: raw === undefined || raw === null ? "来源未提供该字段" : "字段值无法识别"};
  }
  function ratio(num, den, source) {
    const n = field(num, source), d = field(den, source);
    if (n.status !== "verified") return {...n, unit: "ratio"};
    if (d.status !== "verified") return {...d, unit: "ratio"};
    if (d.value === 0) return {status: "na", source, unit: "ratio", label: "undefined / N/A", reason: "分母为 0"};
    return {status: "verified", source, unit: "ratio", value: n.value / d.value};
  }
  function fieldText(f) {
    if (f.status === "unavailable") return "不可用（来源 " + f.source + "：" + f.reason + "）";
    if (f.status === "na") return "N/A（undefined，" + f.reason + "）";
    if (f.unit === "ratio") return "实测 " + (f.value * 100).toFixed(1) + "%";
    return "实测 " + String(f.value);
  }
  function canonical(value) {
    if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
    if (value && typeof value === "object") return "{" + Object.keys(value).sort().map(k => JSON.stringify(k) + ":" + canonical(value[k])).join(",") + "}";
    return JSON.stringify(value);
  }
  async function sha256(text) {
    const bytes = new TextEncoder().encode(text);
    const hash = await globalThis.crypto.subtle.digest("SHA-256", bytes);
    return Array.from(new Uint8Array(hash), b => b.toString(16).padStart(2, "0")).join("");
  }
  class ReviewError extends Error { constructor(code, extra) { super(ERROR_TEXT[code] || code); this.code = code; Object.assign(this, extra); } }

  // Parses a transport result. stdout is the only parse input; stderr is diagnostics only.
  function parseRead(result, binding) {
    const notice = typeof result.stderr === "string" && /update|更新/i.test(result.stderr) ? result.stderr.trim() : "";
    let body;
    try { body = JSON.parse(result.stdout); } catch { throw new ReviewError("malformed_output"); }
    if (!body || typeof body !== "object" || !Array.isArray(body.posts) || typeof body.captured_at !== "string" ||
        !body.window || typeof body.window.start !== "string" || typeof body.window.end !== "string") throw new ReviewError("malformed_output");
    if (!PINNED_CLI_VERSIONS.has(body.cli_version)) throw new ReviewError("version_drift", {cli_version: String(body.cli_version)});
    if (body.opaque_account_ref !== binding.opaque_account_ref) throw new ReviewError("wrong_account", {seen: String(body.opaque_account_ref)});
    const seen = new Set(); const duplicates = new Set();
    const posts = [];
    for (const p of body.posts) {
      if (!p || typeof p.post_id !== "string" || !p.post_id) throw new ReviewError("malformed_output");
      if (seen.has(p.post_id)) { duplicates.add(p.post_id); continue; }
      seen.add(p.post_id);
      const m = p.metrics || {};
      posts.push({post_id: p.post_id, published_at: typeof p.published_at === "string" ? p.published_at : null,
        caption: typeof p.caption === "string" ? p.caption : "",
        fields: {play_count: field(m.play_count, SOURCES.cli), like_count: field(m.like_count, SOURCES.cli),
          comment_count: field(m.comment_count, SOURCES.cli), share_count: field(m.share_count, SOURCES.cli),
          completion_rate: ratio(m.completions, m.starts, SOURCES.cli), retention_3s: ratio(m.views_3s, m.starts, SOURCES.cli)}});
    }
    const snapshot = {opaque_account_ref: body.opaque_account_ref, cli_version: body.cli_version, captured_at: body.captured_at,
      window: {start: body.window.start, end: body.window.end}, posts, duplicate_post_ids: [...duplicates]};
    return {snapshot, notice};
  }
  function availability(snapshot) {
    const out = {};
    for (const key of Object.keys(FIELD_LABELS)) {
      const c = {verified: 0, zero: 0, unavailable: 0, na: 0};
      for (const p of snapshot.posts) {
        const f = p.fields[key];
        if (f.status === "verified") { c.verified++; if (f.value === 0) c.zero++; } else c[f.status]++;
      }
      out[key] = c;
    }
    return out;
  }
  async function seal(binding, snapshot) {
    const snapshot_sha256 = await sha256(canonical(snapshot));
    return {profile: binding.profile, opaque_account_ref: binding.opaque_account_ref, task_id: binding.task_id,
      revision: binding.revision, snapshot_sha256, snapshot};
  }
  async function verify(binding, record) {
    if (!record || typeof record !== "object" || !record.snapshot) return false;
    for (const k of ["profile", "opaque_account_ref", "task_id", "revision"]) if (record[k] !== binding[k]) return false;
    if (record.snapshot.opaque_account_ref !== binding.opaque_account_ref) return false;
    return typeof record.snapshot_sha256 === "string" && record.snapshot_sha256 === await sha256(canonical(record.snapshot));
  }
  // Task-history reopen check: the saved task must be this kind, carry the same task id, and its
  // custody record must verify against the session binding (tuple + recomputed digest).
  async function verifyTask(binding, task) {
    if (!task || task.kind !== TASK_KIND || task.id !== binding.task_id) return false;
    const rec = task.douyin_review;
    return Boolean(rec && rec.task_id === task.id && await verify(binding, rec));
  }
  async function handoff(binding, record, manualRows, notes) {
    const base = {kind: "douyin-own-post-review.director-handoff", target_role: "douyin-video-director", site: "CN/Douyin",
      profile: binding.profile, task_id: binding.task_id, revision: binding.revision, opaque_account_ref: binding.opaque_account_ref,
      manual_rows: manualRows.map(r => ({...r})), draft_notes: notes};
    if (!record) {
      // Manual-only fallback: no CLI snapshot exists, so nothing is digest-bound.
      if (!manualRows.length) throw new ReviewError("no_evidence");
      return {...base, source: SOURCES.manual, cli_snapshot_bound: false, snapshot_sha256: null, cli_version: null,
        captured_at: null, observation_window: null, field_availability: null, posts: []};
    }
    // A present record that fails verification never falls back to manual-only.
    if (!await verify(binding, record)) throw new ReviewError("binding_mismatch");
    const s = record.snapshot;
    return {...base, source: SOURCES.cli, cli_snapshot_bound: true, profile: record.profile, task_id: record.task_id,
      revision: record.revision, snapshot_sha256: record.snapshot_sha256, opaque_account_ref: record.opaque_account_ref,
      cli_version: s.cli_version, captured_at: s.captured_at, observation_window: s.window, field_availability: availability(s),
      posts: s.posts.map(p => ({post_id: p.post_id, published_at: p.published_at, caption: p.caption,
        fields: Object.fromEntries(Object.entries(p.fields).map(([k, f]) => [k, {...f, label: fieldText(f)}]))}))};
  }
  function manualRow(postId, plays, likes) {
    const one = (text) => {
      const t = String(text).trim();
      if (t === "") return {status: "unavailable", source: SOURCES.manual, reason: "手动未填写"};
      const n = Number(t);
      if (!Number.isFinite(n)) return {status: "unavailable", source: SOURCES.manual, reason: "手动值无法识别"};
      if (n < 0) return {status: "unavailable", source: SOURCES.manual, reason: "数值无效（负数）"};
      return {status: "verified", source: SOURCES.manual, value: n};
    };
    return {post_id: String(postId).trim(), source: SOURCES.manual, fields: {play_count: one(plays), like_count: one(likes)}};
  }
  function singleFlight(fn) {
    const inflight = new Map();
    return function (key) {
      if (inflight.has(key)) return inflight.get(key);
      const p = Promise.resolve().then(() => fn(key)).finally(() => inflight.delete(key));
      inflight.set(key, p);
      return p;
    };
  }
  function eligible(session) {
    const gate = session && session.douyin_own_post_review;
    return Boolean(gate && gate.eligible === true && ["fixture", "pilot"].includes(gate.mode) &&
      typeof session.profile === "string" && /^(fixture|pilot)-/.test(session.profile) &&
      typeof gate.opaque_account_ref === "string" && gate.task && typeof gate.task.task_id === "string" &&
      Number.isInteger(gate.task.revision));
  }

  // ---------- synthetic fixture transport (Phase 1 only) ----------
  function fixtureTransport() {
    const state = {scenario: "success", calls: {read: 0, begin: 0, complete: 0}, qrSerial: 0, authorized: true};
    const posts = [
      {post_id: "fx-post-001", published_at: "2026-11-28T10:00:00+08:00", caption: "合成作品 A", metrics: {play_count: 1200, like_count: 0, comment_count: 3, share_count: 1, starts: 1000, completions: 210, views_3s: 640}},
      {post_id: "fx-post-002", published_at: "2026-11-30T19:30:00+08:00", caption: "合成作品 B", metrics: {play_count: 0, like_count: 0, comment_count: 0, share_count: 0, starts: 0, completions: 0, views_3s: 0}}
    ];
    const out = (acct, list, extra) => JSON.stringify({opaque_account_ref: acct, cli_version: "fixture-1.0.0",
      captured_at: "2026-12-04T12:00:00Z", window: {start: "2026-11-27", end: "2026-12-03"}, posts: list, ...extra});
    const wait = ms => new Promise(r => setTimeout(r, ms));
    return {
      kind: "fixture", state,
      set(name) { state.scenario = name; state.authorized = !["auth_required", "qr_expired", "qr_ok"].includes(name); },
      async read(binding) {
        state.calls.read++;
        await wait(40);
        const acct = binding.opaque_account_ref;
        switch (state.scenario) {
          case "auth_required": case "qr_expired": case "qr_ok":
            if (!state.authorized) return {ok: false, code: "auth_required"};
            return {ok: true, stdout: out(acct, posts), stderr: ""};
          case "empty": return {ok: true, stdout: out(acct, []), stderr: ""};
          case "partial": return {ok: true, stdout: out(acct, [{post_id: "fx-post-010", caption: "部分字段", metrics: {play_count: 0,
            like_count: {status: "unavailable", reason: "版本默认权限未返回该字段"}, share_count: -3, starts: 0, completions: 0}}]), stderr: ""};
          case "duplicates": return {ok: true, stdout: out(acct, [posts[0], posts[0], posts[0], posts[1]]), stderr: ""};
          case "wrong_account": return {ok: true, stdout: out("acct_fx_other", posts), stderr: ""};
          case "revoked_access": return {ok: false, code: "revoked_access"};
          case "timeout": return {ok: false, code: "timeout"};
          case "rate_limit": return {ok: false, code: "rate_limit", retry_after_seconds: 1};
          case "malformed_output": return {ok: true, stdout: "{\"posts\": [oops", stderr: ""};
          case "update_notice": return {ok: true, stdout: out(acct, posts), stderr: "A new version is available. Please update manually."};
          case "version_drift": return {ok: true, stdout: out(acct, posts, {cli_version: "9.9.9-unpinned"}), stderr: "update available"};
          default: return {ok: true, stdout: out(acct, posts), stderr: ""};
        }
      },
      async authBegin() {
        state.calls.begin++;
        state.qrSerial++;
        const svg = "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 21 21'><rect width='21' height='21' fill='white'/>" +
          "<path d='M1 1h7v7H1zM13 1h7v7h-7zM1 13h7v7H1zM10 10h2v2h-2z' fill='black'/><text x='10' y='19' font-size='2'>SIM" + state.qrSerial + "</text></svg>";
        return {ok: true, qr_token: "sim-" + state.qrSerial, qr_image_data_url: "data:image/svg+xml," + encodeURIComponent(svg),
          expires_in_seconds: 60, retry_after_seconds: 0.2, simulated: true};
      },
      async authComplete() {
        state.calls.complete++;
        if (state.scenario === "qr_expired") return {ok: false, code: "qr_expired"};
        if (state.scenario === "qr_ok") { state.authorized = true; return {ok: true}; }
        return {ok: true, status: "pending", retry_after_seconds: 0.2};
      },
      async authCancel() { return {ok: true}; }
    };
  }

  // ---------- authoritative backend contract (Douyin-own-post-fixture-contract.md @ 31023350) ----------
  const TOOL_ID = "douyin-own-post-review";
  const HEX64 = /^[0-9a-f]{64}$/, HEX32 = /^[0-9a-f]{32}$/;
  const AUTH_FIELDS = {views: "播放", likes: "点赞", comments: "评论", shares: "分享"};
  const AUTH_ERRORS = {
    authorization_required: "需要扫码授权后才能读取。",
    authorization_revoked: "授权已被撤销，已停止读取。可重新扫码授权，或改用创作者中心手动记录。",
    account_mismatch: "账号不一致：当前会话不是已授权账号，已停止读取。请重新扫码或改用创作者中心手动记录。",
    account_busy: "同一账号的另一个复盘任务正在读取，请稍后再试。上次核验的快照仍保留。",
    rate_limited: ERROR_TEXT.rate_limit, fixture_timeout: ERROR_TEXT.timeout,
    malformed_output: ERROR_TEXT.malformed_output, version_drift: ERROR_TEXT.version_drift,
    unexpected_diagnostic: "读取工具返回了无法识别的诊断信息，已丢弃本次结果。上次核验的快照仍保留；请改用手动记录。",
    evidence_mismatch: ERROR_TEXT.binding_mismatch, binding_mismatch: ERROR_TEXT.binding_mismatch,
    draft_conflict: "草稿已在别处更新，本页未保存的备注仍保留。再次保存将以本页内容为准。",
    qr_expired: "二维码已过期并已作废。请按「重新扫码」获取新的一次性二维码，或改用手动记录。",
    qr_unavailable: "二维码已失效。请按「重新扫码」获取新的一次性二维码，或改用手动记录。",
    qr_active: "已有进行中的扫码，请先完成或取消。", already_authorized: "已授权，无需再次扫码。",
    network: "无法连接本机工作台服务。上次核验的快照与未保存备注仍保留；服务恢复后可重试。"
  };
  function ownPostGate(session) {
    const g = session && session.douyin_own_post;
    return Boolean(g && typeof g === "object" && g.enabled === true && g.mode === "fixture" && g.tool_id === TOOL_ID &&
      g.site === "CN" && typeof g.account_ref === "string" && g.account_ref.length > 0 &&
      typeof g.profile_ref === "string" && HEX64.test(g.profile_ref));
  }
  function isOwnPostTask(task) {
    return Boolean(task && task.kind === "role_tool" && task.source && task.source.tool_id === TOOL_ID && HEX32.test(String(task.id)));
  }
  function requestId() {
    const b = new Uint8Array(16); globalThis.crypto.getRandomValues(b);
    return Array.from(b, x => x.toString(16).padStart(2, "0")).join("");
  }
  function pinOf(receipt) {
    const b = receipt && receipt.binding;
    if (!b || !HEX64.test(String(receipt.snapshot_sha256))) return null;
    return {profile_ref: b.profile_ref, account_ref: b.account_ref, revision: b.revision, snapshot_sha256: receipt.snapshot_sha256};
  }
  // Verifies an /evidence (or /handoff) body against the requested pin and task, and recomputes the
  // compact sorted-key UTF-8 JSON digest of the snapshot before anything is rendered or handed off.
  async function verifyEvidence(pin, taskId, body) {
    if (!pin || !body || typeof body !== "object" || !body.snapshot || !body.receipt) return false;
    const r = body.receipt, s = body.snapshot;
    for (const b of [r.binding, s.binding]) {
      if (!b || b.task_id !== taskId || b.profile_ref !== pin.profile_ref || b.account_ref !== pin.account_ref || b.revision !== pin.revision) return false;
    }
    if (r.snapshot_sha256 !== pin.snapshot_sha256) return false;
    return await sha256(canonical(s)) === pin.snapshot_sha256;
  }
  function authField(raw) {
    if (!raw || typeof raw !== "object") return {status: "unavailable", source: SOURCES.cli, reason: "来源未提供该字段"};
    if (raw.status === "verified" && Number.isInteger(raw.value) && raw.value >= 0) return {status: "verified", source: raw.source, source_path: raw.source_path, value: raw.value};
    return {status: "unavailable", source: raw.source || SOURCES.cli, source_path: raw.source_path,
      reason: raw.reason === "not_provided" || raw.reason == null ? "来源未提供该字段" : String(raw.reason)};
  }
  function authAvailability(snapshot) {
    const out = {};
    for (const key of Object.keys(AUTH_FIELDS)) {
      const c = {verified: 0, zero: 0, unavailable: 0};
      for (const p of snapshot.posts || []) { const f = authField(p.fields && p.fields[key]); c[f.status]++; if (f.status === "verified" && f.value === 0) c.zero++; }
      out[key] = c;
    }
    return out;
  }
  function manualOnlyPacket(taskId, gate, manualRows, notes) {
    if (!manualRows.length) throw new ReviewError("no_evidence");
    return {kind: "douyin-own-post-review.director-handoff", target_role: "douyin-video-director", state: "local-manual-only",
      task_id: taskId, profile_ref: gate.profile_ref, account_ref: gate.account_ref, source: SOURCES.manual,
      cli_snapshot_bound: false, snapshot_sha256: null, receipt: null, manual_rows: manualRows.map(r => ({...r})), draft_notes: notes};
  }

  // Per-task session state for the review panel (memory only; never written to storage, URLs or logs).
  // save() parks a task's local state under its own id; load() returns a detached copy, or fresh defaults
  // (notes: null = take the server draft, no manual rows) for a task this page has not shown yet.
  function freshTaskState() {
    return {notes: null, dirty: false, ackDraft: {revision: 0, notes: ""}, manual: [], record: null, stale: false,
      summary: null, rateUntil: 0, inputs: {id: "", plays: "", likes: ""}};
  }
  function copyTaskState(s) {
    return {...s, ackDraft: {...s.ackDraft}, manual: s.manual.map(r => JSON.parse(JSON.stringify(r))), inputs: {...s.inputs}};
  }
  // A draft acknowledgement only ever moves a task's acknowledged revision forward; a late reply for an older save is ignored.
  function draftAckApplies(current, d) { return Boolean(d) && typeof d.revision === "number" && (!current || d.revision >= current.revision); }
  function taskStateStore() {
    const m = new Map();
    return {
      save(id, s) { if (typeof id === "string" && id) m.set(id, copyTaskState({...freshTaskState(), ...s})); },
      load(id) { return m.has(id) ? copyTaskState(m.get(id)) : freshTaskState(); },
      has(id) { return m.has(id); },
      patch(id, fn) { if (m.has(id)) fn(m.get(id)); },
      size() { return m.size; }
    };
  }

  const core = {freshTaskState, taskStateStore, draftAckApplies, PINNED_CLI_VERSIONS, SOURCES, TASK_KIND, field, ratio, fieldText, canonical, sha256, parseRead, availability, seal,
    verify, verifyTask, handoff, manualRow, singleFlight, eligible, fixtureTransport, ReviewError, ERROR_TEXT,
    TOOL_ID, AUTH_FIELDS, AUTH_ERRORS, ownPostGate, isOwnPostTask, requestId, pinOf, verifyEvidence, authField, authAvailability, manualOnlyPacket};

  // ---------- DOM controller (bound to the real fixture HTTP backend) ----------
  function boot(win) {
    const doc = win.document;
    const pub = {mounted: false, open() { return false; }, async reopen() { return {mounted: false, ok: false, code: "ineligible"}; }};
    win.DTDouyinReview = pub;
    let started = false;
    function start() {
      if (started) return;
      const session = typeof win.context === "object" ? win.context.session : (typeof context === "object" ? context.session : null); // eslint-disable-line no-undef
      if (!session) return;
      started = true;
      if (!ownPostGate(session)) return; // default/disabled profile: nothing is inserted, so nothing is reachable.
      mount(session.douyin_own_post);
    }
    doc.addEventListener("dt-session", () => setTimeout(start, 0));
    win.addEventListener("load", () => setTimeout(start, 0));

    class HttpError extends Error {
      constructor(status, body) {
        const e = body && body.error || {};
        super(e.message || "HTTP " + status);
        this.status = status; this.code = e.code || (status ? "http_" + status : "network");
        this.retry_after_seconds = e.retry_after_seconds; this.manual_fallback = body && body.manual_fallback;
      }
    }
    async function call(method, path, body, headers) {
      let res;
      try {
        res = await win.fetch(path, {method, cache: "no-store", credentials: "same-origin",
          headers: {...(method === "POST" ? {"Content-Type": "application/json", "X-DT-Local": "1"} : {}), ...(headers || {})},
          body: method === "POST" ? JSON.stringify(body || {}) : undefined});
      } catch { throw new HttpError(0, null); }
      let data = null;
      try { data = await res.json(); } catch { data = null; }
      if (!res.ok) throw new HttpError(res.status, data);
      return {status: res.status, data};
    }

    function mount(gate) {
      const chooser = doc.querySelector("#video-view fieldset.ws-chooser");
      if (!chooser) return;
      const label = doc.createElement("label");
      label.innerHTML = '<input type="radio" name="workspace-video-mode" id="workspace-video-douyin-review"> 复盘近期抖音作品';
      chooser.appendChild(label);
      const radio = label.querySelector("input");
      const host = doc.createElement("section");
      host.className = "panel ws-stack dy-review"; host.id = "workspace-video-douyin"; host.hidden = true;
      host.setAttribute("aria-labelledby", "dy-title");
      host.innerHTML = `
        <h3 id="dy-title">复盘近期抖音作品</h3>
        <p class="dy-readonly">只读复盘，不会发布或修改任何作品。<span data-dy="mode"> 当前为离线合成数据（fixture）。</span></p>
        <dl class="dy-meta">
          <div><dt>授权账号</dt><dd data-dy="account"></dd></div>
          <div><dt>授权状态</dt><dd data-dy="auth">—</dd></div>
          <div><dt>采集时间</dt><dd data-dy="captured">尚未读取</dd></div>
          <div><dt>观察窗口</dt><dd data-dy="window">—</dd></div>
          <div><dt>读取工具版本</dt><dd data-dy="version">—</dd></div>
          <div><dt>快照摘要 SHA-256</dt><dd data-dy="digest" class="dy-mono">—</dd></div>
        </dl>
        <p data-dy="snapshot-state" class="dy-badge" hidden></p>
        <div class="ws-actions"><button type="button" class="button primary" data-dy="refresh">读取近期作品</button>
          <button type="button" class="button outline" data-dy="handoff" disabled>交给编导</button></div>
        <p role="status" aria-live="polite" data-dy="status"></p>
        <p role="alert" data-dy="alert" class="dy-alert" hidden></p>
        <section class="dy-qr" data-dy="qr" hidden aria-labelledby="dy-qr-title">
          <h4 id="dy-qr-title">扫码授权（模拟）</h4>
          <p>仅在授权缺失、过期或账号不一致时出现。本阶段为离线模拟二维码，不连接抖音。</p>
          <div data-dy="qr-slot"></div>
          <p data-dy="qr-expiry"></p>
          <label class="dy-field dy-check" data-dy="qr-confirm-wrap" hidden><input type="checkbox" data-dy="qr-owner">账号所有者已在抖音中核对账号与权限并确认</label>
          <div class="ws-actions"><button type="button" class="button primary" data-dy="qr-begin">生成扫码</button>
            <button type="button" class="button primary" data-dy="qr-complete" hidden>确认已扫码</button>
            <button type="button" class="button outline" data-dy="qr-cancel" hidden>取消扫码</button></div>
        </section>
        <section aria-labelledby="dy-avail-title"><h4 id="dy-avail-title">字段可用情况</h4><div data-dy="availability"><p>尚无快照。</p></div></section>
        <section aria-labelledby="dy-posts-title"><h4 id="dy-posts-title">近期作品</h4><div data-dy="posts"><p>尚无快照。</p></div></section>
        <section aria-labelledby="dy-notes-title"><h4 id="dy-notes-title">复盘草稿备注</h4>
          <label class="dy-field">备注<textarea data-dy="notes" rows="3"></textarea></label>
          <p data-dy="draft-state">尚未保存。</p>
          <div class="ws-actions"><button type="button" class="button outline" data-dy="draft-save">保存草稿</button></div></section>
        <section aria-labelledby="dy-manual-title" data-dy="manual"><h4 id="dy-manual-title">改用创作者中心手动记录</h4>
          <p>读取失败或账号无法核验时，可自行打开创作者中心查看后在此记录；记录来源标为 creator-center-manual，不会标为读取工具数据。</p>
          <p><a data-dy="m-open" target="_blank" rel="noopener noreferrer"></a></p>
          <div class="dy-manual-grid"><label class="dy-field">作品 ID<input data-dy="m-id" autocomplete="off"></label>
            <label class="dy-field">播放<input data-dy="m-plays" inputmode="numeric" autocomplete="off"></label>
            <label class="dy-field">点赞<input data-dy="m-likes" inputmode="numeric" autocomplete="off"></label></div>
          <div class="ws-actions"><button type="button" class="button outline" data-dy="m-add">加入手动记录</button></div>
          <ul data-dy="m-list"></ul>
          <div class="ws-actions"><button type="button" class="button outline dy-manual-handoff" data-dy="handoff-manual" disabled
            aria-describedby="dy-manual-handoff-note">仅用手动记录交给编导</button></div>
          <p id="dy-manual-handoff-note" class="dy-note">只打包手动记录与草稿备注，不含读取快照、摘要或回执。</p></section>
        <section aria-labelledby="dy-handoff-title" data-dy="handoff-wrap" hidden><h4 id="dy-handoff-title">编导交接包</h4>
          <pre data-dy="handoff-out" tabindex="0"></pre></section>`;
      doc.getElementById("video-view").appendChild(host);
      const $ = n => host.querySelector('[data-dy="' + n + '"]');
      const others = ["workspace-video-local", "workspace-video-cloud"].map(id => doc.getElementById(id));
      const fallback = {source: SOURCES.manual, label: "抖音创作者中心", url: "https://creator.douyin.com/", automatic: false};
      // Session-only state. Nothing here is written to storage, URLs or logs; the QR token never leaves `qr`.
      // `taskId` and the variables below hold the ACTIVE task's state. Other tasks' local state (unsaved notes, manual rows,
      // verified record) is parked in `tasks` under their own id. `nav` bumps whenever the active task changes, so a
      // response that belongs to an earlier task can never write into the task now on screen.
      let taskId = null, createRid = null, summary = null;
      let record = null, stale = false, manual = [], rateTimer = null, rateUntil = 0, ackDraft = {revision: 0, notes: ""}, dirty = false;
      let nav = 0, reopenSeq = 0;
      const tasks = taskStateStore(), flights = new Map(); // flights: per-task refresh single-flight
      class Superseded extends Error { constructor() { super("superseded"); this.code = "superseded"; } }
      let qr = null; // {token, objectUrl, timer}
      $("account").textContent = gate.account_ref;

      function setFallback(fb) {
        if (fb && fb.source === SOURCES.manual && fb.automatic === false && /^https:\/\/creator\.douyin\.com\//.test(fb.url)) Object.assign(fallback, fb);
        const a = $("m-open"); a.href = fallback.url; a.textContent = "自行打开" + fallback.label + "（新窗口，不会自动读取）";
      }
      setFallback(null);
      function showAlert(text) { const a = $("alert"); a.textContent = text || ""; a.hidden = !text; }
      function status(text) { $("status").textContent = text; }
      function errText(e) { return AUTH_ERRORS[e.code] || e.message || ERROR_TEXT.malformed_output; }
      function render() {
        const s = record && record.snapshot;
        const authorized = summary && summary.authorization === "authorized";
        $("auth").textContent = !summary ? "—" : authorized ? "已授权（模拟）" : "需要扫码授权";
        $("captured").textContent = s ? s.captured_at : "尚未读取";
        $("window").textContent = s ? s.window.start + " 至 " + s.window.end : "—";
        $("version").textContent = s ? s.cli_version : "—";
        $("digest").textContent = record ? record.pin.snapshot_sha256 : "—";
        const badge = $("snapshot-state");
        badge.hidden = !record;
        badge.textContent = stale ? "上次核验快照（只读，已过期，采集于 " + (s ? s.captured_at : "") + "）" : "已按摘要核验的快照（第 " + (record ? record.pin.revision : "") + " 版）";
        $("refresh").disabled = Boolean(rateTimer);
        const live = flights.get(taskId); // only a flight started in the current visit of this task marks it busy
        if (live && live.seq === nav) $("refresh").setAttribute("aria-busy", "true"); else $("refresh").removeAttribute("aria-busy");
        $("handoff").disabled = !record && !manual.length;
        $("handoff-manual").disabled = manual.length === 0;
        if (!s) { $("availability").innerHTML = "<p>尚无快照。</p>"; $("posts").innerHTML = "<p>尚无快照。</p>"; return; }
        const av = authAvailability(s);
        $("availability").innerHTML = "<ul>" + Object.entries(AUTH_FIELDS).map(([k, name]) => {
          const c = av[k];
          return "<li><strong>" + name + "</strong>：已核验 " + c.verified + "（其中实测 0：" + c.zero + "）· 不可用 " + c.unavailable + "</li>";
        }).join("") + "</ul>";
        $("posts").innerHTML = s.posts.length ? "<ul class=\"dy-posts\">" + s.posts.map(p => "<li><p><strong>" + esc(p.post_id) + "</strong> " +
          esc(p.published_at || "") + "</p><ul>" + Object.entries(AUTH_FIELDS).map(([k, name]) => {
            const f = authField(p.fields && p.fields[k]);
            return "<li data-field=\"" + k + "\" data-field-status=\"" + f.status + "\">" + name + "：" + esc(fieldText(f)) +
              (f.source_path ? " <span class=\"dy-mono\">" + esc(f.source_path) + "</span>" : "") + "</li>";
          }).join("") + "</ul></li>").join("") + "</ul>"
          : "<p data-dy=\"empty\">观察窗口内 0 条作品。这是有效的空结果；如创作者中心有作品，请用下方手动记录。</p>";
      }
      function esc(t) { return String(t).replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;"})[c]); }
      function renderManual() {
        $("m-list").innerHTML = manual.map(r => "<li>" + esc(r.post_id) + " · 播放：" + esc(fieldText(r.fields.play_count)) +
          " · 点赞：" + esc(fieldText(r.fields.like_count)) + " · 来源 " + r.source + "</li>").join("");
        $("handoff").disabled = !record && !manual.length;
        $("handoff-manual").disabled = manual.length === 0;
      }
      function renderDraft() {
        $("draft-state").textContent = dirty ? "有未保存的修改（仅保留在本页）。" : "已保存第 " + ackDraft.revision + " 版。";
      }
      function purgeQr() {
        if (qr) { clearTimeout(qr.timer); if (qr.objectUrl) win.URL.revokeObjectURL(qr.objectUrl); }
        qr = null;
        const slot = $("qr-slot");
        for (const img of slot.querySelectorAll("img")) { img.removeAttribute("src"); img.remove(); }
        slot.textContent = ""; $("qr-expiry").textContent = "";
        $("qr-cancel").hidden = true; $("qr-complete").hidden = true; $("qr-confirm-wrap").hidden = true; $("qr-owner").checked = false;
      }
      function needAuth(text) {
        $("qr").hidden = false; purgeQr();
        $("qr-begin").textContent = summary && summary.qr_state ? "重新扫码" : "生成扫码";
        showAlert(text); render();
      }
      async function loadSummary(id = taskId, seq = nav) {
        const {data} = await call("GET", "/api/tasks/" + id + "/own-post");
        if (id !== taskId || seq !== nav) throw new Superseded(); // a late answer for another task never lands here
        return applySummary(data);
      }
      function applySummary(data) {
        summary = data; setFallback(data.manual_fallback);
        if (draftAckApplies(ackDraft, data.draft)) { // an older summary never lowers the save base or replaces newer acked notes
          ackDraft = {revision: data.draft.revision, notes: data.draft.notes};
          if (!dirty) $("notes").value = data.draft.notes; // unsaved (dirty) local notes are always preserved
        }
        renderDraft();
        if (data.authorization !== "authorized") { $("qr").hidden = false; $("qr-begin").textContent = data.qr_state ? "重新扫码" : "生成扫码"; }
        else if (!qr) $("qr").hidden = true;
        return data;
      }
      // Fetches evidence for a receipt pin, verifies binding + recomputed digest, and only then renders.
      // Fetches evidence for a pin and verifies binding + recomputed digest; touches no view state.
      async function fetchEvidence(id, receipt) {
        const pin = pinOf(receipt);
        if (!pin || pin.profile_ref !== gate.profile_ref || pin.account_ref !== gate.account_ref) throw Object.assign(new Error("pin"), {code: "evidence_mismatch"});
        const {data} = await call("POST", "/api/tasks/" + id + "/own-post/evidence", pin);
        if (!await verifyEvidence(pin, id, data)) throw Object.assign(new Error("digest"), {code: "evidence_mismatch"});
        return {pin, snapshot: data.snapshot, receipt: data.receipt};
      }
      async function loadEvidence(receipt, {quiet, seq = nav} = {}) {
        const id = taskId;
        const rec = await fetchEvidence(id, receipt);
        if (id !== taskId || seq !== nav) throw new Superseded();
        record = rec; stale = Boolean(summary && summary.stale);
        render(); $("handoff-wrap").hidden = true;
        if (!quiet) status("已读取并核验 " + rec.snapshot.posts.length + " 条作品（摘要 " + rec.pin.snapshot_sha256.slice(0, 12) + "…）。");
        return record;
      }
      // Rate-limit countdown for the active task. The deadline is parked with the task on a switch and resumed on return;
      // a tick that fires after a switch stops itself instead of touching the other task's button or status.
      function startRate(until) {
        clearInterval(rateTimer); rateTimer = null; rateUntil = until;
        const left = () => Math.max(0, Math.ceil((rateUntil - Date.now()) / 1000));
        if (left() <= 0) { rateUntil = 0; return; }
        const id = taskId;
        status("请等待 " + left() + " 秒后再读取。");
        const timer = setInterval(() => {
          if (id !== taskId || timer !== rateTimer) { clearInterval(timer); return; }
          if (left() <= 0) { clearInterval(timer); rateTimer = null; rateUntil = 0; status("可以再次读取。"); render(); }
          else status("请等待 " + left() + " 秒后再读取。");
        }, 1000);
        rateTimer = timer;
      }
      function failRead(e) {
        if (record) stale = true;
        if (e.manual_fallback) setFallback(e.manual_fallback);
        status("");
        if (["authorization_required", "authorization_revoked", "account_mismatch"].includes(e.code)) {
          if (summary) summary.authorization = "required";
          needAuth(errText(e) + (e.code === "account_mismatch" ? "（已绑定 " + gate.account_ref + "）" : "")); return;
        }
        if (e.code === "rate_limited") startRate(Date.now() + Math.max(1, Math.ceil(Number(e.retry_after_seconds) || 1)) * 1000);
        showAlert(errText(e)); render();
      }
      let creating = null;
      function ensureTask() { // concurrent callers share one create; a failed create can be retried
        if (taskId) return Promise.resolve(taskId);
        if (!creating) creating = createTask().finally(() => { creating = null; });
        return creating;
      }
      async function createTask() {
        createRid = createRid || requestId(); // reused across retries of the same create
        const seq = nav;
        const {data} = await call("POST", "/api/tasks/role", {tool_id: TOOL_ID, site: "CN", request_id: createRid, input: {account_ref: gate.account_ref}});
        if (!isOwnPostTask(data.task)) throw Object.assign(new Error("task"), {code: "malformed_output"});
        if (seq !== nav) { createRid = null; throw new Superseded(); } // a reopen chose another task meanwhile
        taskId = data.task.id; createRid = null;
        return taskId;
      }
      async function waitOperation(opId, id, seq) {
        for (let i = 0; i < 120; i++) {
          await new Promise(r => setTimeout(r, 500));
          const s = await loadSummary(id, seq);
          const op = s.operation;
          if (op && op.operation_id === opId && op.state === "completed") return op.receipt || s.latest_receipt;
          if (op && op.operation_id === opId && op.state === "failed") throw Object.assign(new Error(op.error_code), {code: op.error_code});
        }
        throw Object.assign(new Error("timeout"), {code: "fixture_timeout"});
      }
      function refresh() {
        const key = taskId || "pending";
        const active = flights.get(key);
        if (active && active.seq === nav) return active; // same-visit overlapping clicks collapse; a superseded flight never captures a new click
        if (rateTimer) return Promise.resolve(null);
        const rid = requestId(), seq = nav; // a deliberate new click is a new request, bound to the task on screen
        $("refresh").setAttribute("aria-busy", "true"); status("正在读取近期作品…"); showAlert("");
        const flight = (async () => {
          let id = taskId;
          try {
            id = await ensureTask(); // recovers from a transient create failure at open time
            if (seq !== nav) throw new Superseded();
            if (key !== id) flights.set(id, flight);
            if (!summary) await loadSummary(id, seq);
            const {status: code, data} = await call("POST", "/api/tasks/" + id + "/own-post/refresh", {request_id: rid});
            if (seq !== nav) throw new Superseded();
            const receipt = code === 202 ? await waitOperation(data.operation_id, id, seq) : data.receipt;
            if (seq !== nav) throw new Superseded();
            stale = false; summary && (summary.stale = false);
            return await loadEvidence(receipt, {seq});
          } catch (e) { if (e.code !== "superseded" && seq === nav) failRead(e); return null; }
          finally {
            for (const k of [key, id]) if (flights.get(k) === flight) flights.delete(k);
            const cur = flights.get(taskId); // clear unless a live flight of the task on screen still owns the busy state
            if (!cur || cur.seq !== nav) $("refresh").removeAttribute("aria-busy");
          }
        })();
        flight.seq = seq; flights.set(key, flight);
        return flight;
      }
      async function qrBegin() {
        purgeQr(); showAlert("");
        const id = taskId, seq = nav;
        const drop = token => call("POST", "/api/tasks/" + id + "/own-post/qr-cancel", {}, {"X-DT-Own-Post-Session": token}).catch(() => null);
        try {
          const {data} = await call("POST", "/api/tasks/" + id + "/own-post/qr-begin", {});
          if (seq !== nav) { if (data && data.qr_session) await drop(data.qr_session); return; } // task switched: invalidate, show nothing
          if (typeof data.qr_image_path !== "string" || !data.qr_image_path.startsWith("/api/tasks/")) { // same-origin API path only
            await drop(data.qr_session); // invalid anyway
            throw Object.assign(new Error("qr path"), {code: "qr_unavailable"});
          }
          qr = {token: data.qr_session, objectUrl: null, timer: null, retry: data.retry_after_seconds};
          const res = await win.fetch(data.qr_image_path, {cache: "no-store", credentials: "same-origin", headers: {"X-DT-Own-Post-Session": qr.token}});
          if (!res.ok) { let b = null; try { b = await res.json(); } catch { b = null; } throw new HttpError(res.status, b); }
          const blob = await res.blob();
          if (!qr || seq !== nav) return;
          qr.objectUrl = win.URL.createObjectURL(blob);
          const img = doc.createElement("img");
          img.src = qr.objectUrl; img.width = 168; img.height = 168;
          img.alt = "模拟授权二维码（离线测试用，不可扫码）。请账号所有者在抖音中核对账号与权限后确认。";
          $("qr-slot").appendChild(img);
          $("qr-expiry").textContent = "此二维码约 " + data.expires_in_seconds + " 秒后过期，仅可使用一次。";
          $("qr-cancel").hidden = false; $("qr-complete").hidden = false; $("qr-confirm-wrap").hidden = false;
          $("qr-begin").textContent = "重新扫码";
          status("请账号所有者扫码并在下方确认后，按「确认已扫码」。");
          $("qr-owner").focus();
        } catch (e) { if (seq !== nav) return; purgeQr(); showAlert(errText(e)); }
      }
      async function qrComplete() {
        if (!qr) return;
        clearTimeout(qr.timer); qr.timer = null; // never two completion timers
        const token = qr.token, id = taskId, seq = nav;
        try {
          const {status: code, data} = await call("POST", "/api/tasks/" + id + "/own-post/qr-complete",
            {owner_confirmed: $("qr-owner").checked === true}, {"X-DT-Own-Post-Session": token});
          if (seq !== nav || !qr || qr.token !== token) return;
          if (code === 202 && data.state === "pending") {
            status("仍在等待扫码确认，约 " + data.retry_after_seconds + " 秒后再查询。");
            if ($("qr-owner").checked) qr.timer = setTimeout(qrComplete, Math.max(0, Number(data.retry_after_seconds) || 1) * 1000);
            return;
          }
          purgeQr(); $("qr").hidden = true; showAlert("");
          $("refresh").focus(); // hiding the QR panel must not strand focus on <body> while the summary reloads
          await loadSummary(id, seq); render();
          status("授权已确认（模拟），可以读取近期作品。"); $("refresh").focus();
        } catch (e) {
          if (seq !== nav || e.code === "superseded") return;
          purgeQr(); $("qr-begin").textContent = "重新扫码";
          showAlert(errText(e)); status(""); $("qr-begin").focus();
        }
      }
      async function qrCancel(opts) {
        const token = qr && qr.token, id = taskId;
        purgeQr();
        if (!(opts && opts.silent === true)) { // restore focus before the request so it never strands on <body>
          status("已取消扫码，模拟二维码已清除。可稍后重新扫码，或改用手动记录。");
          $("qr-begin").focus();
        }
        if (token) { try { await call("POST", "/api/tasks/" + id + "/own-post/qr-cancel", {}, {"X-DT-Own-Post-Session": token}); } catch { /* token already invalid */ } }
      }
      async function saveDraft() {
        const notes = $("notes").value;
        if (new TextEncoder().encode(notes).length > 4096) { showAlert("备注超过 4096 字节，未保存；内容仍保留在本页。"); return null; }
        const id = taskId, base = ackDraft.revision;
        try {
          const {data} = await call("POST", "/api/tasks/" + id + "/own-post/draft", {revision: base, notes});
          const d = data.draft || data;
          if (id !== taskId) { // saved for the task on screen at click time: record the ack against that task only
            tasks.patch(id, s => { if (!draftAckApplies(s.ackDraft, d)) return; s.ackDraft = {revision: d.revision, notes: d.notes}; s.dirty = s.notes !== d.notes; });
            return d;
          }
          if (!draftAckApplies(ackDraft, d)) return d; // an older save's late ack never downgrades a newer acknowledged revision
          ackDraft = {revision: d.revision, notes: d.notes}; dirty = $("notes").value !== d.notes; renderDraft(); showAlert("");
          status("草稿已保存（第 " + d.revision + " 版）。");
          return d;
        } catch (e) {
          if (id !== taskId) return null; // the outgoing task keeps its parked unsaved notes
          if (ackDraft.revision > base) return null; // a newer save already landed; this older request's failure is moot
          if (e.code === "draft_conflict") { try { await loadSummary(id); } catch { /* keep local */ } }
          if (id !== taskId) return null;
          dirty = true; renderDraft(); showAlert(errText(e)); return null;
        }
      }
      async function doHandoff() {
        // Everything packed is captured from the task on screen at click time; a reply that lands after a task switch emits nothing.
        const id = taskId, seq = nav, rec = record, rows = manual.map(r => ({...r})), notes = $("notes").value;
        try {
          let packet;
          if (rec) {
            const {data} = await call("POST", "/api/tasks/" + id + "/own-post/handoff", rec.pin);
            if (seq !== nav) return null;
            if (!data || data.role !== "douyin-video-director" || data.state !== "prepared" ||
                !await verifyEvidence(rec.pin, id, {snapshot: rec.snapshot, receipt: data.receipt})) throw Object.assign(new Error("h"), {code: "evidence_mismatch"});
            if (seq !== nav) return null;
            packet = {kind: "douyin-own-post-review.director-handoff", target_role: data.role, state: data.state, task_id: id,
              source: SOURCES.cli, cli_snapshot_bound: true, pin: rec.pin, receipt: data.receipt,
              manual_fallback: data.manual_fallback, manual_rows: rows, draft_notes: notes};
          } else packet = manualOnlyPacket(id, gate, rows, notes);
          return emitPacket(packet);
        } catch (e) {
          if (seq !== nav) return null;
          // Fail closed: never downgrade a CLI-bound handoff to manual-only. A prior verified snapshot whose
          // pin/digest no longer validates becomes stale/read-only; draft notes stay untouched in the textarea.
          if (record && (e.code === "evidence_mismatch" || e.code === "binding_mismatch")) { stale = true; render(); }
          $("handoff-wrap").hidden = true; showAlert(errText(e) + (record ? " 如需继续，可改用下方「仅用手动记录交给编导」。" : "")); return null;
        }
      }
      function emitPacket(packet) {
        $("handoff-out").textContent = JSON.stringify(packet, null, 2);
        $("handoff-wrap").hidden = false; showAlert("");
        status(packet.cli_snapshot_bound ? "交接包已准备（未派发、未发布），摘要与版本已核验。" : "已生成仅含手动记录的本地交接包（未绑定读取快照）。");
        doc.dispatchEvent(new CustomEvent("dt-douyin-handoff", {detail: packet}));
        return packet;
      }
      // Deliberate operator action: a manual-only packet from creator-center-manual rows and draft notes, even while
      // a prior verified snapshot stays visible as stale/read-only. Carries no pin, receipt or CLI-bound data.
      function doManualHandoff() {
        try { return emitPacket(manualOnlyPacket(taskId, gate, manual, $("notes").value)); }
        catch (e) { $("handoff-wrap").hidden = true; showAlert(errText(e)); return null; }
      }
      async function open() { // same-task view/radio switch: never touches notes, dirty flag or manual rows
        select();
        const seq = nav;
        try {
          const id = await ensureTask();
          if (seq !== nav) return false;
          const s = await loadSummary(id, seq);
          if (!record && s.latest_receipt) {
            try { await loadEvidence(s.latest_receipt, {quiet: true, seq}); }
            catch (e) { if (seq !== nav || e.code === "superseded") return false; showAlert(errText(e)); }
          }
          render();
          return true;
        } catch (e) { if (seq !== nav || e.code === "superseded") return false; showAlert(errText(e)); render(); return false; }
      }
      function select() {
        radio.checked = true; host.hidden = false;
        for (const o of others) if (o) o.hidden = true;
      }
      function leave() { if (qr) qrCancel({silent: true}); } // leaving the view invalidates the QR token and object URL
      const videoView = doc.getElementById("video-view");
      if (typeof win.MutationObserver === "function") { // any page switch or mode switch that hides the panel
        const watch = () => { if (host.hidden || (videoView && videoView.hidden)) leave(); };
        for (const node of [videoView, host]) if (node) new win.MutationObserver(watch).observe(node, {attributes: true, attributeFilter: ["hidden"]});
      }
      radio.addEventListener("change", () => { if (radio.checked) open(); });
      for (const r of doc.querySelectorAll('#video-view input[name="workspace-video-mode"]')) {
        if (r !== radio) r.addEventListener("change", () => { if (r.checked) leave(); });
      }
      // Task-history reopen (继续上次的任务 / openTask). Fails closed: on any pin, binding or digest mismatch
      // the incoming snapshot is not rendered; prior verified state and unsaved notes stay on screen.
      function park() { // parks the active task's local state under its own id (memory only)
        tasks.save(taskId, {notes: $("notes").value, dirty, ackDraft, manual, record, stale, summary, rateUntil,
          inputs: {id: $("m-id").value, plays: $("m-plays").value, likes: $("m-likes").value}});
      }
      function unpark(id) { // makes `id` the active task with its parked state, or fresh defaults for a task not shown yet
        const s = tasks.load(id);
        clearInterval(rateTimer); rateTimer = null;
        nav++; taskId = id;
        ({dirty, ackDraft, manual, record, stale, summary} = s);
        $("notes").value = s.notes === null ? "" : s.notes;
        $("m-id").value = s.inputs.id; $("m-plays").value = s.inputs.plays; $("m-likes").value = s.inputs.likes;
        if (s.rateUntil > Date.now()) startRate(s.rateUntil); else rateUntil = 0;
        renderManual(); renderDraft(); showAlert(""); status("");
        $("handoff-wrap").hidden = true; $("handoff-out").textContent = "";
      }
      async function reopen(task) {
        select();
        if (!isOwnPostTask(task) || task.source.profile_ref !== gate.profile_ref || task.source.account_ref !== gate.account_ref) {
          showAlert(ERROR_TEXT.binding_mismatch); $("handoff-wrap").hidden = true;
          return {mounted: true, ok: false, code: "binding_mismatch"};
        }
        const my = ++reopenSeq, seq = nav;
        try { // fetch + verify into locals; commit view state only after verification passes
          const {data: s} = await call("GET", "/api/tasks/" + task.id + "/own-post");
          const rec = s.latest_receipt ? await fetchEvidence(task.id, s.latest_receipt) : null;
          if (my !== reopenSeq || seq !== nav) return {mounted: true, ok: false, code: "superseded"}; // a newer navigation won
          const switching = Boolean(taskId) && task.id !== taskId; // decided after the awaits: a task created meanwhile is parked too
          if (switching) { if (qr) qrCancel({silent: true}); park(); unpark(task.id); } // A's local state parked, B's restored
          else if (taskId !== task.id) { nav++; taskId = task.id; }
          record = rec; applySummary(s); // applySummary never overwrites unsaved (dirty) notes
          stale = Boolean(s.stale); render(); showAlert(""); $("handoff-wrap").hidden = true;
          status("已重新打开任务（第 " + (rec ? rec.pin.revision : 0) + " 版），摘要核验通过。");
          return {mounted: true, ok: true};
        } catch (e) {
          if (my !== reopenSeq || seq !== nav) return {mounted: true, ok: false, code: "superseded"};
          const switching = Boolean(taskId) && task.id !== taskId;
          if (switching) { if (record) stale = true; } // prior task's taskId/record/summary/draft/notes/manual rows stay intact
          else if (taskId === task.id && record) stale = true; // same task: keep last verified snapshot, read-only
          else { nav++; taskId = task.id; record = null; } // no prior state (e.g. fresh page after restart)
          render(); $("handoff-wrap").hidden = true; showAlert(errText(e));
          return {mounted: true, ok: false, code: e.code || "binding_mismatch"};
        }
      }
      $("refresh").addEventListener("click", () => { refresh(); });
      $("handoff").addEventListener("click", doHandoff);
      $("handoff-manual").addEventListener("click", doManualHandoff);
      $("qr-begin").addEventListener("click", qrBegin);
      $("qr-complete").addEventListener("click", qrComplete);
      $("qr-cancel").addEventListener("click", qrCancel);
      $("draft-save").addEventListener("click", saveDraft);
      $("notes").addEventListener("input", () => { dirty = $("notes").value !== ackDraft.notes; renderDraft(); });
      $("m-add").addEventListener("click", () => {
        if (!$("m-id").value.trim()) { status("请先填写作品 ID。"); $("m-id").focus(); return; }
        manual.push(manualRow($("m-id").value, $("m-plays").value, $("m-likes").value));
        for (const n of ["m-id", "m-plays", "m-likes"]) $(n).value = "";
        renderManual(); status("已加入手动记录（来源 creator-center-manual）。"); $("m-id").focus();
      });
      win.addEventListener("pagehide", () => { if (qr && qr.objectUrl) win.URL.revokeObjectURL(qr.objectUrl); });
      render(); renderDraft();
      Object.assign(pub, {
        mounted: true, gate, refresh, reopen, open, handoff: doHandoff, handoffManual: doManualHandoff, saveDraft, stale: () => stale,
        record: () => record, taskId: () => taskId, qrActive: () => Boolean(qr), objectUrl: () => qr && qr.objectUrl
      });
    }
    return pub;
  }
  return {core, boot};
});
