"use strict";

// Checkpoint A shell. Validation is read-only. A separate confirmation flow owns events.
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
    const sources = [scope, token, body, body.listing?.seller_identity,
      body.listing?.receipt?.envelope?.payload?.binding, current, previous];
    const result = {};
    for (const name of ["workspace_id", "loop_product_id"]) {
      const values = sources.filter(source => source && Object.hasOwn(source, name)).map(source => source[name]);
      if (values.some(value => typeof value !== "string" || !value.trim() || value !== values[0])) throw {status: 409};
      if (values.length) result[name] = values[0];
    }
    return result;
  }

  async function read(path, payload) {
    const options = {cache: "no-store"};
    if (payload) Object.assign(options, {method: "POST", body: JSON.stringify(payload),
      headers: {"X-DT-Local": "1", "Content-Type": "application/json"}});
    const response = await fetch(path, options);
    const body = await response.json().catch(() => null);
    if (!response.ok) throw {status: response.status, fields: body?.field_errors};
    if (!body) throw {status: 500};
    return body;
  }

  function verified(body, scope, token) {
    if (!same(body, scope) || !Object.hasOwn(states, body.status) ||
        body.scope !== "synthetic_offline" || body.simulated_only !== true ||
        ["execution_authorized", "commercial_signoff", "native_language_hs08_signoff"].some(k => body[k] !== false) ||
        !Number.isSafeInteger(body.revision) || body.revision < 0 || !digest(body.preview_sha256)) return false;
    if (token && body.status === "READY") {
      const binding = body.listing?.receipt?.envelope?.payload?.binding;
      const decision = body.history?.find(row => row.status === "CURRENT")?.decision;
      return token.decision_id === body.decision_id && binding?.decision_id === token.decision_id &&
        decision?.decision_id === token.decision_id && decision.loop_product_id === token.loop_product_id &&
        binding.decision_revision === token.decision_revision && digest(body.listing.receipt_raw_sha256);
    }
    return true;
  }

  function facts(view) {
    const result = n("div", {},
      n("p", {}, "来源 · 离线合成样本 synthetic_offline · simulated_only=true。仅模拟，不发布、不花费。"),
      n("p", {}, "execution_authorized=false · commercial_signoff=false · native_language_hs08_signoff=false"),
      n("p", {}, "筛选 " + view.screening + " · 决定 " + (view.decision_id ?? "未选择") + " · 版本 " + view.revision),
      n("p", {}, "待确认金额 " + (view.pending_amounts == null ? "未知" : JSON.stringify(view.pending_amounts))),
      n("p", {}, "原因 " + (view.blockers?.join("、") || view.reason || view.block || "无已知阻碍")),
      n("p", {}, "影响 " + (view.consequences || "检查和验证均不写入业务记录。")));
    if (view.listing) result.append(n("p", {}, "上架回执 SHA-256 · " + view.listing.receipt_raw_sha256));
    result.append(detail("来源与证据", view.source_refs),
      detail("不可修改的历史与回执", {decisions: view.history, attempts: view.attempts, listings: view.listing_history}));
    if (["SETTLED", "TERMINAL_FAILURE"].includes(view.status)) {
      result.append(n("pre", {}, JSON.stringify(view.receipt ?? view.attempts ?? [], null, 2)));
    }
    return result;
  }

  function editor(view, key, product, id, validate, cancel) {
    const first = view.line === cn && view.decision_id === null;
    const names = first ? {choice: "当前选择", reason_id: "理由编号"} : {package_id: "内容包编号", hook_id: "开场编号"};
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
      if (saved?.revision === view.revision && saved.screening === view.screening && saved.loop_product_id === product) {
        for (const {input} of controls) input.value = saved.choices[input.name] || "";
      }
    } catch { /* storage may be disabled */ }
    fields.oninput = () => {
      cancel();
      highlight([]);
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
        operation: first ? "cn_choice" : "content_v1", choices}, highlight);
    };
    return n("div", {}, summary, fields, n("div", {class: "m3-fields"}, undo, check));
  }

  function mount(root, scope, current, token) {
    scope = {...scope};
    const profile = context.session.profile;
    const status = n("p", {role: "status", "aria-live": "polite"});
    const inspect = button("重新检查");
    const content = n("div");
    const form = n("div");
    root.replaceChildren(status, content, inspect, form);
    const identity = JSON.stringify([profile, scope.case_id, scope.line, scope.screening]);
    let epoch = 0;
    let view;
    let locked = true;
    const matches = item => same(scope, item) && ["workspace_id", "loop_product_id", "decision_id", "preview_sha256"]
      .every(name => item[name] === scope[name]);
    const live = stamp => root.isConnected && stamp === epoch && current() &&
      context.session.profile === profile && context.session.m3_cases?.some(matches);
    function report(state, message) {
      root.dataset.state = state;
      status.textContent = message;
    }
    function fail(error, highlight) {
      const code = error.status;
      locked = !(code === 422 && highlight);
      report(String(code || "offline"), failures[code] || "本机连接不可用，请恢复连接后手动检查");
      if (!locked) highlight(Array.isArray(error.fields) ? error.fields : [], failures[422]);
      form.querySelector("button:last-child")?.setAttribute("aria-disabled", String(locked));
    }
    async function validate(payload, highlight) {
      if (locked || !live(epoch) || stopped.has(identity) || marks.get(identity) !== view.revision) return;
      const stamp = ++epoch;
      report("checking", "正在验证…");
      try {
        const result = await read("/api/m3/validate", payload);
        if (!live(stamp) || stopped.has(identity) || marks.get(identity) !== view.revision) return;
        binding(scope, token, result, bindings.get(identity));
        if (!verified(result, scope) || (result.profile != null && result.profile !== profile) ||
            result.revision !== view.revision || result.status !== "READY" ||
            result.preview_sha256 !== view.preview_sha256 || result.decision_id !== view.decision_id ||
            result.request?.operation !== payload.operation ||
            Object.keys(payload.choices).some(k => result.request.choices[k] !== payload.choices[k])) throw {status: 409};
        report("validated", "验证通过 · 尚未提交，未执行任何操作");
      } catch (error) {
        if (live(stamp) && !stopped.has(identity) && marks.get(identity) === view.revision) fail(error, highlight);
      }
    }
    async function refresh(manual) {
      const stamp = ++epoch;
      const revision = marks.get(identity);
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
        const next = await read("/api/m3/case?case_id=" + encodeURIComponent(scope.case_id));
        if (!fresh()) return;
        if (!verified(next, scope, token) || next.revision < (marks.get(identity) ?? 0) ||
            (next.profile != null && next.profile !== profile) ||
            ["decision_id", "preview_sha256"].some(name => Object.hasOwn(scope, name) && scope[name] !== next[name]) ||
            (stopped.has(identity) && next.status !== "HISTORICAL")) throw {status: 409};
        const bound = binding(scope, token, next, bindings.get(identity));
        const pin = next.listing?.receipt_raw_sha256;
        if (token && pin) {
          const ref = JSON.stringify([identity, next.decision_id, next.preview_sha256]);
          if (pins.has(ref) && pins.get(ref) !== pin) throw {status: 409};
          pins.set(ref, pin);
          root.dataset.receipt = pin;
        }
        bindings.set(identity, bound);
        marks.set(identity, next.revision);
        view = next;
        const historyOnly = !token && scope.line === ph;
        locked = historyOnly || view.status !== "READY" || !!view.blockers?.length;
        report(view.status, view.status + " · " + (historyOnly ? "只读历史 · " : "") + states[view.status]);
        content.replaceChildren(facts(view));
        form.replaceChildren();
        if (view.status === "HISTORICAL") {
          stopped.add(identity);
          const option = Array.from(selector.options).find(item => item.value === scope.case_id);
          if (option) option.textContent = scope.line + " · 只读历史";
          if (historyOnly && active?.scope.case_id === scope.case_id) active.panel.remove();
        }
        if (!locked) {
          const workspace = bound.workspace_id ?? {case_handle: scope.case_id};
          const key = JSON.stringify([profile, workspace, scope.case_id, scope.line, view.decision_id, view.preview_sha256]);
          form.append(editor(view, key, bound.loop_product_id ?? null, root.id, validate, () => {
            if (!locked) { epoch++; report("editing", "仅修改本地选择 · 尚未验证"); }
          }));
        }
      } catch (error) {
        if (fresh()) fail(error);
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
