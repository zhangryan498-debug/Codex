"use strict";

// Checkpoint A. Only a reviewed, server-computed request can be confirmed.
(() => {
  const n = m1cNode;
  const directory = document.currentScript.previousElementSibling;
  const ph = "TK/PH";
  const cn = "CN/Douyin";
  const states = {
    READY: "可核对 · 请先验证选择，尚未提交",
    BLOCKED: "已阻止 · 请核对原因",
    PARTIAL: "证据不完整 · 数据不确定，相关操作已冻结",
    UNCERTAIN: "提交结果不确定 · 禁止重提，请先检查并凭可信回执核对",
    SETTLED: "模拟结果 · 仅以已接受的回执为准",
    TERMINAL_FAILURE: "操作已终止 · 保留失败记录，不重试",
    HISTORICAL: "历史记录 · 只读，禁止复用",
  };
  const failures = {
    400: "请求格式无效", 401: "会话已过期，请刷新会话后检查", 403: "访问被拒绝",
    409: "版本冲突，请重新检查当前案例", 422: "选择或证据无效",
    429: "请求过多，请稍后手动检查", 500: "本机处理失败，请重新检查",
  };
  const marks = new Map();
  const stopped = new Set();
  const button = label => n("button", {type: "button"}, label);
  const detail = (title, data) => n("details", {}, n("summary", {}, title),
    n("pre", {}, JSON.stringify(data ?? null, null, 2)));
  const same = (a, b) => ["case_id", "screening", "line"].every(k => a[k] === b[k]);
  const digest = value => /^[a-f0-9]{64}$/.test(value);
  const pins = new Map();
  const bindings = new Map();
  let active;

  function binding(scope, token, body, previous) {
    const current = body.history?.find(row => row.status === "CURRENT")?.decision;
    const sources = [scope, token, body.listing?.seller_identity,
      body.listing?.receipt?.envelope?.payload?.binding, current, previous];
    const result = {};
    for (const name of ["workspace_id", "loop_product_id"]) {
      const value = body[name];
      if (!Object.hasOwn(body, name) || typeof value !== "string" || !/^[A-Za-z0-9_-]{1,64}$/.test(value) ||
          sources.some(source => source && Object.hasOwn(source, name) && source[name] !== value)) {
        throw {status: 409};
      }
      result[name] = value;
    }
    return result;
  }

  // A case handle is immutable across reloads. Existing drafts can veto a
  // conflicting response, but never supply either missing reference.
  function conflictsWithDraft(profile, scope, bound) {
    try {
      for (const key of Object.keys(sessionStorage)) {
        if (!key.startsWith("[")) continue;
        let parts;
        try { parts = JSON.parse(key); } catch { continue; }
        if (parts.length !== 6 || parts[0] !== profile || parts[2] !== scope.case_id ||
            parts[3] !== scope.line || typeof parts[1] !== "string") continue;
        if (parts[1] !== bound.workspace_id) return true;
        let draft;
        try { draft = JSON.parse(sessionStorage.getItem(key)); } catch { continue; }
        if (draft?.screening === scope.screening && draft.loop_product_id !== bound.loop_product_id) return true;
      }
    } catch { /* storage may be disabled */ }
    return false;
  }

  async function read(path, payload) {
    const options = {cache: "no-store"};
    if (payload) Object.assign(options, {method: "POST", body: JSON.stringify(payload),
      headers: {"X-DT-Local": "1", "Content-Type": "application/json"}});
    const response = await fetch(path, options);
    const body = await response.json().catch(() => null);
    if (!response.ok) throw {http: true, status: response.status, fields: body?.field_errors, code: body?.error?.code};
    if (!body) throw {status: 500};
    return body;
  }

  function verified(body, scope, token) {
    if (!same(body, scope) || !Object.hasOwn(states, body.status) ||
        body.scope !== "synthetic_offline" || body.simulated_only !== true ||
        ["execution_authorized", "commercial_signoff", "native_language_hs08_signoff"].some(k => body[k] !== false) ||
        !Number.isSafeInteger(body.revision) || body.revision < 0 || !digest(body.preview_sha256)) return false;
    if (body.status === "READY" && !(scope.line === cn && body.decision_id === null) &&
        !(typeof body.decision_id === "string" && /^[a-f0-9]{32}$/.test(body.decision_id))) return false;
    if (token && body.status === "READY") {
      if (body.listing?.receipt?.outcome !== "SIMULATED_DRY_RUN_ACCEPTED") return false;
      const binding = body.listing?.receipt?.envelope?.payload?.binding;
      const decision = body.history?.find(row => row.status === "CURRENT")?.decision;
      return token.decision_id === body.decision_id && binding?.decision_id === token.decision_id &&
        decision?.decision_id === token.decision_id && decision.loop_product_id === token.loop_product_id &&
        binding.decision_revision === token.decision_revision && digest(body.listing.receipt_raw_sha256);
    }
    return true;
  }

  const paragraph = text => n("p", {}, text);
  const heading = text => n("h3", {}, text);
  function screening(view) {
    const box = n("div", {}, heading("抖音 · 筛选依据"),
      paragraph(view.screening + " · " + view.status + " · 案例修订 " + view.revision));
    const labels = {cn_rubric: "评判标准", cn_market: "市场", cn_quote: "报价",
      cn_mapping: "商品映射", cn_rating: "评分", cn_gate: "红线"};
    for (const [kind, label] of Object.entries(labels)) {
      const refs = (view.source_refs || []).filter(row => row[0] === kind);
      if (!refs.length) continue;
      box.append(n("h4", {}, label + " · " + kind));
      for (const [, id, hash] of refs) box.append(paragraph(id + " · SHA-256 " + hash));
    }
    if (!view.source_refs?.length) box.append(paragraph("暂无来源记录"));
    return box;
  }

  function snapshot(data) {
    const box = n("div", {}, heading("上架快照 · " + data.snapshot_id),
      paragraph("full_cn_five_action_ui_accepted=false · listing_publish_allowed=false · generation_verified=false"));
    ["商家资料", "详情与视觉规格", "SKU、价格与库存", "适用条款", "模拟回读"].forEach((label, index) => {
      const section = "2." + (index + 1);
      box.append(n("h4", {}, section + " " + label),
        n("pre", {lang: "zh-CN"}, JSON.stringify(data.sections[section], null, 2)));
    });
    return box;
  }

  function version(pkg) {
    const c = pkg.creative;
    const box = n("article", {}, heading(c.package_id + " · " + c.basis),
      paragraph("SHA-256 " + pkg.sha256), paragraph("synthetic_material=" + c.synthetic_material + " · " + c.duration_ms + " ms"));
    for (const [id, hook] of Object.entries(c.hooks)) {
      box.append(n("p", {}, n("strong", {}, (id === c.selected_hook_id ? "已选 " : "") + id + " "),
        n("span", {lang: c.locale}, hook.text), " · " + hook.fact_ref));
    }
    for (const shot of c.storyboard) {
      box.append(n("h4", {}, shot.shot_id + " · [" + shot.from_ms + ", " + shot.to_ms + ") ms"),
        n("p", {lang: c.locale}, shot.visual_direction), paragraph("口播 · " + shot.spoken_line),
        paragraph("字幕 · " + shot.caption), paragraph(shot.fact_ref + " · " + c.seller_facts[shot.fact_ref]));
    }
    box.append(detail("脚本与商家事实", {script: c.script, facts: c.seller_facts}));
    if (pkg.citation) {
      const {factor: f, change: d, factor_id, change_id} = pkg.citation;
      box.append(heading("开场变更 · " + change_id),
        paragraph(d.field_path + " · " + d.before + " → " + d.after + " · " + d.rationale),
        paragraph("其他创意字段与商家事实保持不变"),
        paragraph(factor_id + " · " + f.category + " · " + f.version_id + " · " + f.version_sha256),
        paragraph(f.shot_id + " · [" + f.from_ms + ", " + f.to_ms + ") ms · " + f.observation_id),
        paragraph(f.note + " · " + f.signal + " · " + f.limitation), paragraph("证据 " + f.evidence_sha256),
        detail("引用与变更记录", pkg.citation));
    }
    return box;
  }

  function observation(data) {
    const o = data.observation;
    const box = n("div", {}, heading(o.version_id + " · " + data.observation_id),
      paragraph(o.version_sha256), paragraph(o.sample_id + " · " + (o.basis ?? "口径未知")),
      paragraph(o.points.map(p => p.offset_ms + " ms · " + p.retained + "/" + p.viewers).join(" ｜ ")));
    const comp = data.comparison;
    if (comp?.status === "COMPARED" && o.basis) {
      box.append(heading("同口径独立样本 · 留存人数 / 观看人数"));
      for (const p of comp.points) box.append(paragraph(p.offset_ms + " ms · V1 " +
        p.v1_retained + "/" + p.v1_viewers + " · V2 " + p.v2_retained + "/" + p.v2_viewers));
    } else box.append(paragraph("暂停对比 · " + (comp?.reason || "等待同口径证据")));
    return box;
  }
  function projections(rows) {
    const box = n("div", {class: "m3-compare"});
    for (const row of rows) {
      if (row?.actor_choice) box.append(heading("选择 · " + row.actor_choice),
        paragraph("理由 " + row.reason_id + " · " + row.decision_id));
      if (row?.sections) box.append(snapshot(row));
    }
    const versions = n("div", {class: "m3-versions"});
    for (const row of rows) if (row?.package) versions.append(version(row.package));
    if (versions.childElementCount) box.append(heading("3 ↔ 7 · 内容复核"),
      paragraph("仅为合成策划与独立观察，不能推断因果或实绩。"), versions);
    for (const row of rows) if (row?.observation) box.append(observation(row));
    return box;
  }
  const records = view => (view.attempts || []).map(a => a.receipt?.data).filter(Boolean);

  function facts(view) {
    const result = n("div", {},
      n("p", {}, "来源 · 离线合成样本 synthetic_offline · simulated_only=true。仅模拟，不发布、不花费。"),
      n("p", {}, "execution_authorized=false · commercial_signoff=false · native_language_hs08_signoff=false"),
      n("p", {}, "筛选 " + view.screening + " · 决定 " + (view.decision_id ?? "未选择") + " · 版本 " + view.revision),
      n("p", {}, "待确认金额 " + (view.pending_amounts == null ? "未知" : JSON.stringify(view.pending_amounts))),
      n("p", {}, "原因 " + (view.blockers?.join("、") || view.reason || view.block || "无已知阻碍")),
      n("p", {}, "影响 " + (view.consequences || "检查和验证均不写入业务记录。")));
    result.append(paragraph("reuse_allowed=" + view.reuse_allowed));
    if (view.line === cn) result.append(screening(view));
    if (view.listing) {
      const item = view.listing;
      const seller = item.seller_identity;
      result.append(heading(item.receipt.outcome), paragraph(seller.seller_shop + " · " + seller.product_id +
        " · " + seller.sku_id + " · 修订 " + seller.sku_revision),
        paragraph(item.price_cents + " " + item.currency + " centavos · 库存 " + item.stock),
        paragraph("上架回执 SHA-256 · " + item.receipt_raw_sha256), detail("商家与回读字段", item.receipt.fields));
    }
    result.append(projections(records(view)));
    result.append(detail("来源与证据", view.source_refs),
      detail("不可修改的历史与回执", {decisions: view.history, attempts: view.attempts, listings: view.listing_history}));
    if (["SETTLED", "TERMINAL_FAILURE"].includes(view.status)) {
      result.append(n("pre", {}, JSON.stringify(view.receipt ?? view.attempts ?? [], null, 2)));
    }
    return result;
  }

  const operations = {
    cn_choice: {choice: "当前选择", reason_id: "理由编号"},
    cn_listing: {snapshot_id: "上架快照编号"},
    content_v1: {package_id: "内容包编号", hook_id: "开场编号"},
    observe: {version_id: "版本编号", observation_id: "观察编号"},
    content_v2: {package_id: "内容包编号", hook_id: "开场编号", factor_id: "因素编号", change_id: "变更编号"},
  };
  function currentRecords(view) {
    return (view.attempts || []).filter(a => a.decision_id === view.decision_id &&
      a.status !== "HISTORICAL" && a.receipt?.outcome === "APPLIED").map(a => a.receipt.data).filter(Boolean);
  }
  // Once V1 is applied the listing attempt becomes historical. The current
  // package carries the accepted listing digest forward for later steps.
  function hasListing(view, rows, pin) {
    return rows.some(row => (row.sections && row.decision_id === view.decision_id) ||
      (row.package && row.anchor?.decision_id === view.decision_id && digest(row.anchor.listing_sha256) &&
        (!pin || row.anchor.listing_sha256 === pin)));
  }
  function nextStep(view) {
    if (!view.decision_id) return "cn_choice";
    const rows = currentRecords(view);
    if (view.line === cn && !hasListing(view, rows)) return "cn_listing";
    const count = rows.filter(r => r.package || r.observation).length;
    return ["content_v1", "observe", "content_v2", "observe"][count];
  }

  function editor(view, key, product, id, validate, onEdit, operation) {
    const names = operations[operation];
    const fields = n("div", {class: "m3-fields"});
    const summary = n("div", {role: "alert", tabIndex: -1});
    const undo = button("撤销本地修改");
    const check = button("验证选择");
    const controls = Object.entries(names).map(([name, label]) => {
      const input = name === "choice" ? n("select", {}, new Option("请选择", ""), new Option("准备", "prepare"),
        new Option("暂缓", "defer")) : n("input", {type: "text", maxLength: 64, autocomplete: "off"});
      input.name = name;
      input.id = id + "-" + name;
      const error = n("span", {class: "m3-error", id: input.id + "-error"});
      fields.append(n("div", {}, n("label", {htmlFor: input.id}, label), input, error));
      return {input, error};
    });
    const values = () => Object.fromEntries(controls.map(({input}) => [input.name, input.value]));
    function highlight(invalid, fallback = "") {
      summary.replaceChildren();
      const bad = controls.filter(({input}) => invalid.includes("choices") ||
        invalid.includes("choices." + input.name) || invalid.includes(input.name));
      for (const field of controls) {
        const {input, error} = field;
        error.textContent = "";
        input.removeAttribute("aria-invalid");
        input.removeAttribute("aria-describedby");
        if (!bad.includes(field)) continue;
        error.textContent = "请核对" + names[input.name];
        input.setAttribute("aria-invalid", "true");
        input.setAttribute("aria-describedby", error.id);
        if (bad.length > 1 || fallback) {
          const link = n("a", {href: "#" + input.id}, error.textContent);
          link.onclick = e => { e.preventDefault(); input.focus(); };
          summary.append(link);
        }
      }
      if (bad.length) (bad.length === 1 ? bad[0].input : summary).focus();
      else if (fallback) {
        summary.textContent = fallback;
        summary.focus();
      }
    }
    try {
      const saved = JSON.parse(sessionStorage.getItem(key));
      if (saved?.revision === view.revision && saved.screening === view.screening &&
          saved.loop_product_id === product && saved.choices &&
          Object.keys(saved.choices).length === controls.length &&
          controls.every(({input}) => Object.hasOwn(saved.choices, input.name) &&
            typeof saved.choices[input.name] === "string")) {
        for (const {input} of controls) input.value = saved.choices[input.name] || "";
      }
    } catch { /* storage may be disabled */ }
    fields.oninput = () => {
      const canSave = onEdit();
      highlight([]);
      if (!canSave) return;
      try { sessionStorage.setItem(key, JSON.stringify({revision: view.revision, screening: view.screening,
        loop_product_id: product, choices: values()})); } catch {}
    };
    undo.onclick = () => {
      for (const {input} of controls) input.value = "";
      fields.oninput();
      try { sessionStorage.removeItem(key); } catch {}
    };
    check.onclick = () => {
      if (check.getAttribute("aria-disabled") === "true") return;
      const choices = values();
      const bad = Object.keys(choices).filter(k => !/^[A-Za-z0-9_-]{1,64}$/.test(choices[k]));
      highlight(bad);
      if (!bad.length) validate({case_id: view.case_id, decision_id: view.decision_id,
        expected_revision: view.revision, preview_sha256: view.preview_sha256,
        operation, choices}, highlight);
    };
    const hint = operation === "cn_choice" ? "选择准备或暂缓，填写已核对的理由编号。暂缓后仅保留历史。"
      : operation === "cn_listing" ? "先验证快照并核对五项回读，再确认模拟上架。"
      : "仅已接受的上架记录可提交。草稿只能预览，不能用于投放。";
    return n("div", {}, heading(operation), paragraph(hint), summary, fields, n("div", {class: "m3-fields"}, undo, check));
  }

  const outstanding = new Map();
  const attemptId = value => typeof value === "string" && /^[a-f0-9]{32}$/.test(value);
  function mount(root, scope, current, token) {
    scope = {...scope};
    const profile = context.session.profile;
    const status = n("p", {role: "status", "aria-live": "polite"});
    const inspect = button("重新检查");
    const content = n("div");
    const form = n("div");
    const review = n("div");
    root.replaceChildren(status, content, inspect, form, review);
    const identity = JSON.stringify([profile, scope.case_id, scope.line, scope.screening]);
    const lockKey = "m3-pending:" + identity;
    function pending() {
      try { return outstanding.get(identity) || JSON.parse(sessionStorage.getItem(lockKey)); }
      catch { return outstanding.get(identity); }
    }
    function remember(entry) {
      if (entry) outstanding.set(identity, entry);
      else outstanding.delete(identity);
      try {
        if (entry) sessionStorage.setItem(lockKey, JSON.stringify(entry));
        else sessionStorage.removeItem(lockKey);
      } catch { /* use the in-memory fence */ }
    }
    let epoch = 0;
    let view;
    let locked = true;
    let canSave = false;
    let edits = 0;
    const editing = "仅修改本地选择 · 尚未验证";
    function onEdit() {
      edits++;
      if (!locked) review.replaceChildren();
      if (!locked) {
        epoch++;
        report("editing", editing);
      }
      return canSave && live(epoch) && !stopped.has(identity);
    }
    const matches = item => same(scope, item) && ["workspace_id", "loop_product_id", "decision_id", "preview_sha256"]
      .every(name => item[name] === scope[name]);
    const live = stamp => root.isConnected && root.contains(status) && stamp === epoch && current() &&
      context.session.profile === profile && context.session.m3_cases?.some(matches);
    function report(state, message) {
      root.dataset.state = state;
      status.textContent = message;
    }
    function fail(error, highlight, edited = false) {
      if (error.code === "M3_UNCERTAIN_RECONCILIATION_REQUIRED") {
        locked = true;
        remember(pending() || {check: true});
        report("UNCERTAIN", states.UNCERTAIN);
        form.querySelector("button:last-child")?.setAttribute("aria-disabled", "true");
        return;
      }
      if (error.status === 409) canSave = false;
      const code = error.status;
      locked = !(code === 422 && highlight);
      const message = failures[code] || "本机连接不可用，请恢复连接后手动检查";
      report(String(code || "offline"), edited ? editing + " · " + message : message);
      if (!locked) highlight(Array.isArray(error.fields) ? error.fields : [], failures[422]);
      form.querySelector("button:last-child")?.setAttribute("aria-disabled", String(locked));
    }
    function compatible(reply) {
      binding(scope, token, reply, bindings.get(identity));
      return verified(reply, scope) && (reply.profile == null || reply.profile === profile);
    }
    // A lost write reply is never permission to send a different key.
    async function submit(request, attempt) {
      if (!live(epoch) || stopped.has(identity) || marks.get(identity) !== view.revision ||
          (!attempt && (locked || pending()))) return;
      const stamp = ++epoch;
      const valid = () => live(stamp) && !stopped.has(identity) && marks.get(identity) === view.revision;
      const previous = pending();
      const sameAttempt = previous?.attempt === attempt || view.lookup?.attempt_id === attempt;
      const entry = attempt
        ? (sameAttempt && previous?.key ? {attempt, key: previous.key} : {attempt})
        : {key: crypto.randomUUID(), operation: request.operation};
      remember(entry);
      locked = true;
      review.replaceChildren();
      form.querySelectorAll("button,input,select").forEach(el => { el.disabled = true; });
      report("sending", attempt ? "正在核对回执…" : "正在记录模拟选择…");
      try {
        const result = attempt ? await read("/api/m3/reconcile", {case_id: scope.case_id, attempt_id: attempt})
          : await read("/api/m3/event", {...request, idempotency_key: entry.key});
        if (!valid()) return;
        const choice = attempt ? result.receipt?.data?.actor_choice : entry.operation === "cn_choice";
        const decision = choice ? result.receipt?.data?.decision_id : view.decision_id;
        if (!compatible(result) || !attemptId(result.attempt_id) || (attempt && result.attempt_id !== attempt) ||
            result.revision < view.revision || !attemptId(decision) || result.decision_id !== decision ||
            result.receipt?.attempt_id !== result.attempt_id || !["APPLIED", "FAILED"].includes(result.receipt.outcome))
          throw {status: 409};
        remember({...entry, attempt: result.attempt_id, revision: result.revision, decision});
        await refresh(true);
      } catch (error) {
        if (!valid()) return;
        if (!attempt && error.http && [400, 403, 409, 422].includes(error.status)) {
          remember(error.status === 409 && error.code === "M3_UNCERTAIN_RECONCILIATION_REQUIRED"
            ? {check: true} : null);
          return fail(error);
        }
        report("UNCERTAIN", states.UNCERTAIN + " · " + (failures[error.status] || "未收到可核对回执"));
      }
    }
    async function validate(payload, highlight) {
      if (locked || pending() || !live(epoch) || stopped.has(identity) || marks.get(identity) !== view.revision) return;
      review.replaceChildren();
      const stamp = ++epoch;
      report("checking", "正在验证…");
      try {
        const result = await read("/api/m3/validate", payload);
        if (!live(stamp) || stopped.has(identity) || marks.get(identity) !== view.revision) return;
        binding(scope, token, result, bindings.get(identity));
        if (!verified(result, scope) || (result.profile != null && result.profile !== profile) ||
            result.revision !== view.revision || !["READY", "PARTIAL"].includes(result.status) ||
            result.preview_sha256 !== view.preview_sha256 || result.decision_id !== view.decision_id ||
            result.request?.operation !== payload.operation || result.request.case_id !== scope.case_id ||
            result.request.decision_id !== view.decision_id || !digest(result.request.preview_sha256) ||
            !Number.isSafeInteger(result.request.expected_revision) || result.created !== false || (result.status === "READY" && result.blockers?.length) ||
            Object.keys(result.request.choices).length !== Object.keys(payload.choices).length ||
            Object.keys(payload.choices).some(k => result.request.choices[k] !== payload.choices[k])) throw {status: 409};
        const setup = payload.operation === "cn_choice" || payload.operation === "cn_listing";
        const draft = !setup &&
          (view.draft_only || result.draft_only !== false ||
            !digest(result.data?.anchor?.listing_sha256) ||
            (scope.line === ph ? result.data.anchor.listing_sha256 !== view.listing?.receipt_raw_sha256
              : !hasListing(view, currentRecords(view), result.data.anchor.listing_sha256)));
        review.append(heading(result.status === "PARTIAL" ? "证据不完整 · 暂不可提交" :
          draft ? "仅草稿预览 · 不可提交" : "模拟提交前核对"),
          paragraph(Object.values(payload.choices).join(" · ")), projections([result.snapshot || result.data]),
          detail("本次来源", result.source_refs));
        if (result.status === "PARTIAL") {
          report("PARTIAL", states.PARTIAL);
          return;
        }
        // CN setup creates the reusable listing, so its own previews precede reuse.
        if (!draft && result.status === "READY" && (setup || result.reuse_allowed === true)) {
          const commit = button("确认模拟提交");
          commit.className = "m3-confirm";
          commit.onclick = () => { if (live(stamp)) submit(result.request); };
          review.append(commit);
        }
        report("validated", "验证通过 · 尚未提交，未执行任何操作");
      } catch (error) {
        if (live(stamp) && !stopped.has(identity) && marks.get(identity) === view.revision) fail(error, highlight);
      }
    }
    async function refresh(manual) {
      const stamp = ++epoch;
      const startEdits = edits;
      review.replaceChildren();
      const fence = pending();
      let revision = marks.get(identity);
      const wasStopped = stopped.has(identity);
      const fresh = () => live(stamp) && marks.get(identity) === revision && stopped.has(identity) === wasStopped;
      locked = true;
      form.querySelector("button:last-child")?.setAttribute("aria-disabled", "true");
      report("loading", "正在检查案例…");
      try {
        if (manual) {
          const session = await read("/api/session");
          if (!fresh()) return;
          if (session.profile !== profile || !session.m3_cases?.some(matches)) {
            form.replaceChildren();
            content.replaceChildren();
            update(session);
            return;
          }
        }
        const next = await read("/api/m3/case?case_id=" + encodeURIComponent(scope.case_id) +
          (fence?.key ? "&idempotency_key=" + encodeURIComponent(fence.key) : ""));
        // Entry and history can start before either PH panel records the first revision.
        if (!manual && scope.line === ph && revision === undefined && next.revision === marks.get(identity)) {
          revision = next.revision;
        }
        if (!fresh()) return;
        if (!verified(next, scope, token) || next.revision < (marks.get(identity) ?? 0) ||
            (next.profile != null && next.profile !== profile) ||
            ["decision_id", "preview_sha256"].some(name => Object.hasOwn(scope, name) && scope[name] !== next[name]) ||
            (stopped.has(identity) && next.status !== "HISTORICAL")) throw {status: 409};
        if (view && next.revision === view.revision && next.decision_id !== view.decision_id) throw {status: 409};
        if (fence?.revision && next.revision < fence.revision) throw {status: 409};
        const previous = bindings.get(identity);
        const bound = binding(scope, token, next, previous);
        if (!previous && conflictsWithDraft(profile, scope, bound)) throw {status: 409};
        const pin = next.listing?.receipt_raw_sha256;
        if (token && pin) {
          const ref = JSON.stringify([identity, next.decision_id, next.preview_sha256]);
          if (pins.has(ref) && pins.get(ref) !== pin) throw {status: 409};
          pins.set(ref, pin);
          root.dataset.receipt = pin;
        }
        bindings.set(identity, bound);
        marks.set(identity, next.revision);
        const keepEditor = form.hasChildNodes() && !form.querySelector(":disabled") && view.revision === next.revision &&
          view.decision_id === next.decision_id && view.preview_sha256 === next.preview_sha256;
        view = next;
        const historyOnly = !token && scope.line === ph;
        locked = historyOnly || view.status !== "READY" || !!view.blockers?.length;
        report(view.status, view.status + " · " + (historyOnly ? "只读历史 · " : "") + states[view.status]);
        content.replaceChildren(facts(view));
        const waiting = view.attempts?.filter(a => a.status === "UNCERTAIN") || [];
        const resolved = (fence?.key && view.lookup) ||
          (fence?.attempt ? view.attempts?.find(a => a.attempt_id === fence.attempt) : null);
        const readback = fence && resolved && compatible(resolved) && resolved.revision === view.revision &&
          resolved.decision_id === view.decision_id && (!fence.attempt || fence.attempt === resolved.attempt_id) &&
          (!fence.decision || fence.decision === view.decision_id) && attemptId(resolved.attempt_id) &&
          resolved.receipt?.attempt_id === resolved.attempt_id;
        if (view.status === "HISTORICAL") {
          canSave = false;
        } else if (view.status === "UNCERTAIN" || (fence && !readback && view.status === "READY")) {
          locked = true;
          canSave = false;
          form.replaceChildren();
          const item = waiting[0];
          if (!historyOnly && view.status === "UNCERTAIN" && waiting.length === 1 &&
              view.blockers?.every(code => code === "M3_UNCERTAIN_RECONCILIATION_REQUIRED") &&
              compatible(item) && item.revision === view.revision && item.decision_id === view.decision_id &&
              attemptId(item.attempt_id) && (!fence?.attempt || fence.attempt === item.attempt_id)) {
            const reconcile = button("核对本次回执");
            reconcile.onclick = () => { if (live(stamp)) submit(null, item.attempt_id); };
            review.append(paragraph("待核对 " + item.attempt_id), reconcile);
          }
          report("UNCERTAIN", states.UNCERTAIN + " · " + (view.blockers || []).join("、"));
          return;
        } else if (readback) {
          if (resolved.receipt.outcome === "FAILED") {
            report("TERMINAL_FAILURE", states.TERMINAL_FAILURE);
            form.replaceChildren();
            return;
          }
          if (!["SETTLED", "PARTIAL"].includes(resolved.status) || resolved.receipt.outcome !== "APPLIED")
            throw {status: 409};
          remember(null);
          content.append(paragraph("SETTLED · 模拟回读 " + resolved.attempt_id));
        }
        canSave = !locked;
        if (!locked && keepEditor && !fence) {
          form.querySelector("button:last-child")?.setAttribute("aria-disabled", "false");
          if (edits !== startEdits) report("editing", editing);
          return;
        }
        form.replaceChildren();
        if (view.status === "HISTORICAL") {
          stopped.add(identity);
          const option = Array.from(selector.options).find(item => item.value === scope.case_id);
          if (option) option.textContent = scope.line + " · 只读历史";
          if (historyOnly && active?.scope.case_id === scope.case_id) active.panel.remove();
        }
        if (!locked) {
          const key = JSON.stringify([profile, bound.workspace_id, scope.case_id, scope.line,
            view.decision_id, view.preview_sha256]);
          const step = nextStep(view);
          function show(operation) {
            if (form.hasChildNodes()) onEdit();
            form.replaceChildren(operation ? editor(view, key, bound.loop_product_id, root.id, validate, onEdit, operation)
              : paragraph("两版观察已完成 · 仅供离线复核"));
            if (view.line === cn && view.decision_id) {
              if (step === "cn_listing" && operation !== "cn_choice") {
                const preview = button(operation === step ? "预览内容草稿" : "返回上架快照");
                preview.onclick = () => {
                  if (!locked && live(epoch)) show(operation === step ? "content_v1" : step);
                };
                form.append(preview);
              }
              const change = button(operation === "cn_choice" ? "返回内容核对" : "重新选择或暂缓");
              change.onclick = () => {
                if (!locked && live(epoch)) show(operation === "cn_choice" ? step : "cn_choice");
              };
              form.append(change);
            }
          }
          show(step);
          report("READY", step ? states.READY : "两版观察已完成");
        }
      } catch (error) {
        if (fresh()) fail(error, undefined, edits !== startEdits);
      }
    }
    inspect.onclick = () => refresh(true);
    refresh(false);
  }

  const selector = n("select", {id: "m3-case"});
  const area = n("div");
  directory.append(n("h2", {}, "离线案例"), n("label", {htmlFor: selector.id}, "查看案例或历史"), selector, area);
  function choose() {
    area.replaceChildren();
    const item = context.session.m3_cases?.find(c => c.case_id === selector.value);
    if (!item) return;
    const root = n("section", {id: item.line === cn ? "m3-cn-workspace" : "m3-ph-history", "aria-label": item.line});
    area.append(root);
    mount(root, item, () => selector.value === item.case_id);
  }
  function update(session) {
    active?.panel.remove();
    active = null;
    context.session = session;
    const cases = session.m3_cases || [];
    directory.hidden = !cases.length;
    selector.replaceChildren(new Option("选择离线案例", ""), ...cases.map((item, i) =>
      new Option(item.line + " · " + (i + 1) + (item.line === ph ? " · 只读历史" : ""), item.case_id)));
    choose();
  }
  selector.onchange = choose;
  update(context.session);
  window.m3Workspace = {
    detach(root) {
      if (active?.root === root) { active.panel.remove(); active = null; }
    },
    sync(root, token, live, draft) {
      this.detach(root);
      const scope = context.session.m3_cases?.find(c => c.line === ph && c.screening === token.screening);
      if (!scope || root.hidden || !draft.current_draft || !live(token)) return;
      active?.panel.remove();
      const panel = n("section", {class: "m3", id: "m3-ph-entry", "aria-label": "TK/PH 离线核对"});
      root.after(panel);
      active = {root, panel, scope};
      mount(panel, scope, () => live(token) && active?.panel === panel, token);
    },
  };
})();
