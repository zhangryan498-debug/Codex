"use strict";

const el = (id) => document.getElementById(id);
const sites = { CN: "抖音中国", PH: "菲律宾 TikTok Shop" };
const viewLabels = { home: "首页", poster: "商品任务", video: "视频任务", transcription: "视频转写",
  role: "岗位工具", tasks: "任务记录", models: "模型连接", settings: "设置" };
const cloudMode = "openai_compatible";
const mebibyte = 1024 * 1024;
const defaultRoleMediaBytes = 24 * mebibyte;
const roleVideoFilename = /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}\.mp4$/i;
const mainImageTool = {
  id: "main-image-set",
  label: "商品主图套组",
  description: "按五个槽位提交本机图片、来源编号和已有文案，生成主图与分层源档。",
  execution_scope: "仅支持本机离线合成任务。"
};
const longDetailTool = {
  id: "long-product-detail",
  label: "商品长商详",
  description: "按站点和模块提交已有文案、证据编号及配图，生成长页、切片和分层源档。",
  execution_scope: "本机合成测试。菲律宾文案使用英文，价格使用 PHP。",
  customer_execution_scope: "仅支持本机离线合成任务。菲律宾文案使用英文，价格使用 PHP。"
};
const mainImageSlotLabels = {
  feature: "核心卖点", advantage: "产品优势", benefit: "使用收益", proof: "证据展示", scene: "使用场景"
};
const modeLabels = { demo: "模拟演示", ollama: "Ollama", [cloudMode]: "自带云端模型" };
const states = {
  queued: "排队中", drafting: "生成文案中", rendering: "渲染中", ready: "已完成",
  revising: "生成新版中", failed: "任务失败", interrupted: "任务已中断", processing: "处理中",
  awaiting_selling_points: "待提炼", awaiting_layout_plan: "待排版计划", awaiting_layout_review: "待计划审校"
};
const activeStates = new Set(["queued", "drafting", "rendering", "revising", "processing"]);
const tokenPlanActiveStates = new Set(["starting", "drafting", "waiting_for_review", "receiving"]);
const workflows = {
  transcription: { task: null, pending: null, formRevision: 0, poll: 0, failures: 0, submission: null },
  role: { task: null, pending: null, formRevision: 0, poll: 0, failures: 0, submission: null }
};
const context = {
  session: null, jobs: [], task: null, version: null, followLatest: true, fixture: null,
  page: "home", pollId: 0, pollFailures: 0, settingsDirty: false, isEditing: false,
  submitting: false, editing: false, saving: false, testing: false, tokenPlanStarting: null,
  navigation: 0, taskOpen: null, artworkReturn: null, draftRevision: 0, productSubmission: null
};

class ServiceError extends Error {
  constructor(code, message, status) {
    super(message);
    this.code = code;
    this.status = status;
  }
}

async function request(path, data, signal) {
  const options = { cache: "no-store", credentials: "same-origin", signal };
  if (data !== undefined) {
    options.method = "POST";
    options.headers = { "Content-Type": "application/json", "X-DT-Local": "1" };
    options.body = JSON.stringify(data);
  }
  let response;
  try { response = await fetch(path, options); }
  catch { throw new ServiceError("LOCAL_UNREACHABLE", "无法连接本机工作台。请确认启动窗口仍在运行。", 0); }
  let body;
  try { body = await response.json(); }
  catch { throw new ServiceError("INVALID_RESPONSE", "本机工作台返回了无法读取的结果。", response.status); }
  if (!response.ok) {
    const err = body?.error;
    throw new ServiceError(err?.code || "REQUEST_ERROR", err?.message || "本机操作未完成。", response.status);
  }
  return body;
}

function notice(id, text = "", error = false) {
  const box = el(id);
  if (box.textContent !== text) box.textContent = text;
  box.classList.toggle("error", error);
  box.hidden = !text;
}

/* M1-C customer choice panel. Spec: work/2026-12-12/m1-wave4/m1-c-evidence/00-interaction-spec-and-gap.md.
   Talks only to the D2 routes. The client never sends a clock value; evidence pins come from the server. */
const M1C_SCREEN_TOOL = "selection-offline-screen";
const M1C_CHOICES = [["prepare", "准备"], ["defer", "暂缓"]];
const M1C_LABEL = {prepare: "准备", defer: "暂缓", null: "系统停止"};
/* Accessible-name prefixes aligned with the M1-V decision view (tests/workbench/m1v-decision-view.fixture.html). */
const M1C_NAME = {"no-decision": "待决定", review: "待审核", deferred: "已暂缓", blocked: "已阻止"};
const m1cPanels = new Map();
/* R3 P2 item 1: every explicit task open bumps the epoch; a panel re-reads D2 at most once per epoch, so reopening a
   screening (other task -> back, or the same task again) always issues a fresh GET, even when the task JSON is unchanged. */
let m1cOpenEpoch = 0;

function m1cRevalidate(screening) {
  const entry = m1cPanels.get(screening);
  if (!entry || entry.epoch === m1cOpenEpoch || !entry.panel.isConnected) return;
  entry.epoch = m1cOpenEpoch;
  entry.revalidate();
}

function m1cNode(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === "class") node.className = value;
    else if (key in node && !key.startsWith("aria") && !key.startsWith("data")) node[key] = value;
    else node.setAttribute(key, value);
  }
  node.append(...children.filter(child => child !== null && child !== undefined));
  return node;
}

function m1cText(value) {
  if (value === null || value === undefined || value === "") return "unknown";
  return typeof value === "object" ? JSON.stringify(value) : String(value);
}

function m1cDimension(key, dim) {
  if (!dim || typeof dim !== "object") return ["缺口：" + key, m1cText(dim)];
  return ["缺口：" + m1cText(dim.label ?? key), [
    m1cText(dim.review_state), "评分 " + m1cText(dim.rating), dim.reason ? dim.reason : "理由 unknown",
  ].join(" · ")];
}

function m1cCounter(item) {
  if (!item || typeof item !== "object") return ["反证", m1cText(item)];
  return ["反证：" + m1cText(item.against), [
    m1cText(item.state), item.reason ? item.reason : "理由 unknown",
    item.resolution ? "处理：" + item.resolution : "处理：unknown",
  ].join(" · ")];
}

function m1cKey() {
  if (crypto.randomUUID) return crypto.randomUUID();
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, "0")).join("");
}

/* M1-P local draft preview & revision history. Spec: work/2026-12-12/m1-wave5/m1-p-evidence/00-interaction-spec-and-gap.md
   (contract m1p-draft-route-decision-agreed.md AA4B967D as amended by m1l2-line263-amendment-agreed.md 6F871492).
   Talks only to /api/m1/draft; the decision re-read goes through the owning M1-C panel. Every response is fenced by
   {epoch, loop_product_id, screening, decision_id, decision_revision} plus a per-case revision high-water mark; a stale
   response (200 or error) is dropped silently. Seller title and dimensions come only from the server DraftEntry. */
const M1P_NAME = {loading: "读取中", idle: "待准备", preparing: "准备中", shown: "当前", historical: "historical",
  blocked: "已阻止", error: "出错"};
const M1P_BLOCKED = {
  NO_DECISION: "还没有客户决定，不能准备草稿。",
  RENEWAL_PENDING: "筛选已更新，等待新的客户决定。",
  ELIMINATE_RED_LINE: "系统停止（不是客户拒绝）：命中红线，不能准备草稿。",
  DRAFT_BLOCKED_INELIGIBLE_DECISION: "当前决定不是「准备」，不能准备草稿。",
  DRAFT_BLOCKED_MISSING_TERM_EVIDENCE: "卖家资料缺少必需的词条证据，不能准备草稿。",
};
const m1pHighWater = new Map();

function m1pDraftSection(screening, reloadDecision) {
  const ids = "m1p-" + screening.slice(0, 12);
  const section = m1cNode("section", {class: "m1p-draft", "aria-label": "本地草稿：读取中：商品 unknown",
    "data-m1p-state": "loading", "data-m1p-verified": "pending", "data-m1p-dropped": "0", hidden: true});
  const heading = m1cNode("h4", {id: ids + "-title", tabIndex: -1, textContent: "本地草稿"});
  const status = m1cNode("p", {class: "m1p-status", role: "status", "aria-live": "polite"});
  const alert = m1cNode("p", {class: "m1p-alert", role: "alert", tabIndex: -1, hidden: true});
  const prepare = m1cNode("button", {type: "button", class: "m1p-button primary m1p-prepare", textContent: "准备本地草稿",
    disabled: true, "aria-disabled": "true"});
  const reload = m1cNode("button", {type: "button", class: "m1p-button m1p-reload", textContent: "重新读取", hidden: true});
  const hint = m1cNode("p", {class: "m1p-hint"});
  const cardsTitle = m1cNode("h5", {textContent: "草稿（新的在前）"});
  const cards = m1cNode("ol", {class: "m1p-cards", "aria-labelledby": ids + "-cards"});
  cardsTitle.id = ids + "-cards";
  const revTitle = m1cNode("h5", {id: ids + "-revs", textContent: "决定版本与草稿"});
  const revisions = m1cNode("ol", {class: "m1p-revisions", "aria-labelledby": ids + "-revs"});
  section.append(heading, status, alert, m1cNode("div", {class: "m1p-actions"}, prepare, reload), hint,
    cardsTitle, cards, revTitle, revisions);

  let decision = null;   // last verified M1-C view (authoritative for the fence)
  let draftView = null;  // last verified GET /api/m1/draft view
  let epoch = 0;
  let state = "loading";
  let verified = false;
  let busy = false;
  let reconciling = false;
  let notice = "";       // failure feedback kept across the single automatic reconciliation
  let dropped = 0;

  const token = () => ({epoch, loop_product_id: decision?.loop_product_id ?? null, screening,
    decision_id: decision?.current?.decision_id ?? null, decision_revision: decision?.current?.decision_revision ?? null});
  // A detached panel (user switched screening) or a revision below the case high-water never acts on a response.
  const live = t => section.isConnected && t.epoch === epoch && decision !== null
    && t.loop_product_id === (decision.loop_product_id ?? null)
    && t.decision_id === (decision.current?.decision_id ?? null)
    && t.decision_revision === (decision.current?.decision_revision ?? null)
    && (t.decision_revision ?? 0) >= (m1pHighWater.get(t.loop_product_id) ?? 0);
  const listing = m2Listing(screening, live);
  const drop = () => { dropped += 1; section.dataset.m1pDropped = String(dropped); };
  const matches = (t, body) => body && body.screening === screening && body.loop_product_id === t.loop_product_id
    && (body.current_decision_id ?? null) === t.decision_id
    && (body.current_decision_revision ?? null) === t.decision_revision;
  // Defence in depth: never show a draft of an older decision revision as current.
  const consistent = body => {
    const rev = body.current_decision_revision ?? 0;
    if (body.current_draft && body.current_draft.decision_revision !== rev) return false;
    return !(body.drafts || []).some(d => d.draft_state === "CURRENT" && d.decision_revision !== rev);
  };
  const belowHighWater = body => (body.current_decision_revision ?? 0) < (m1pHighWater.get(body.loop_product_id) ?? 0);
  const focusIsOurs = () => {
    const active = document.activeElement;
    return !active || active === document.body || section.contains(active);
  };
  const setVerified = value => { verified = value === "true"; if (!verified) listing.invalidate(); section.dataset.m1pVerified = value; };
  // A shown alert keeps its section visible (e.g. a 500 followed by a verified blocked readback with no drafts);
  // once the alert clears, the normal conditions alone decide.
  const applyVisibility = () => {
    const drafts = draftView?.drafts?.length ?? 0;
    section.hidden = !(decision?.current?.actor_choice === "prepare" || drafts > 0 || state === "error" || busy
      || !alert.hidden);
  };
  const applyLocks = () => {
    const can = verified && !busy && state === "idle" && draftView?.can_prepare === true;
    prepare.disabled = !can;
    prepare.setAttribute("aria-disabled", String(!can));
    if (busy) section.setAttribute("aria-busy", "true");
    else section.removeAttribute("aria-busy");
  };
  const setState = next => {
    state = next;
    section.dataset.m1pState = next;
    section.setAttribute("aria-label", "本地草稿：" + M1P_NAME[next] + "：商品 " + m1cText(decision?.loop_product_id));
    applyVisibility();
    applyLocks();
  };
  const card = (entry, locked) => {
    const historical = entry.draft_state === "HISTORICAL";
    const title = m1cNode("h5", {class: "m1p-card-title", tabIndex: -1,
      textContent: "第 " + m1cText(entry.decision_revision) + " 版决定的草稿"});
    const badge = m1cNode("span", {class: "m1p-badge" + (historical ? " historical" : ""),
      textContent: (locked ? "未核实 · " : "") + (historical ? "historical · 已失效" : "当前")});
    const dims = Array.isArray(entry.dimensions_cm) && entry.dimensions_cm.length === 3 ? entry.dimensions_cm : null;
    const unit = entry.dimensions_unit || "cm";
    const dl = m1cNode("dl", {class: "m1p-dims"});
    if (dims) {
      for (const [label, value] of [["长", dims[0]], ["宽", dims[1]], ["高", dims[2]]])
        dl.append(m1cNode("dt", {textContent: label}), m1cNode("dd", {textContent: m1cText(value) + " " + unit}));
    } else dl.append(m1cNode("dt", {textContent: "尺寸"}), m1cNode("dd", {textContent: "unknown"}));
    const hashes = Object.values(entry.seller_source_sha256 || {}).map(h => String(h).slice(0, 12)).join(" / ");
    const source = m1cNode("p", {class: "m1p-source", textContent: "来源：卖家资料 " + m1cText(hashes)
      + " · 第 " + m1cText(entry.decision_revision) + " 版决定 · 草稿 " + m1cText(entry.draft_task_id)
      + " · SKU " + m1cText(entry.seller_identity?.sku_id) + " 第 " + m1cText(entry.seller_identity?.sku_revision) + " 版"});
    const item = m1cNode("li", {class: "m1p-card" + (historical ? " historical" : ""),
      "data-draft-state": m1cText(entry.draft_state), "data-revision": m1cText(entry.decision_revision),
      "data-reuse-allowed": String(entry.reuse_allowed === true && !historical && !locked)},
      title, badge, m1cNode("p", {class: "m1p-title", textContent: "标题：" + m1cText(entry.title)}), dl, source);
    if (historical) {
      const currentRev = draftView?.current_decision_revision;
      const superseded = currentRev != null && currentRev !== entry.decision_revision;
      item.append(m1cNode("p", {class: "m1p-note", textContent: "第 " + m1cText(entry.decision_revision) + " 版决定的草稿，"
        + (superseded ? "已被第 " + m1cText(currentRev) + " 版取代" : "因筛选或状态更新已失效") + "，不能复用。"}));
    }
    if (locked) item.dataset.m1pLocked = "true";
    return item;
  };
  // locked: the view is not verified; current cards are withheld and historical cards stay visibly locked.
  // Until a verified read, nothing about the affected revision is stated as a fact: no idle hint, no "none".
  const render = ({locked = false} = {}) => {
    if (locked) hint.textContent = "";
    // The cached history describes draftView's own current revision; the decision may have advanced past it
    // (another writer during recovery). Both stay unresolved until a matching draft read replaces the cache.
    const affected = new Set([draftView?.current_decision_revision, decision?.current?.decision_revision].filter(r => r != null));
    const list = (draftView?.drafts || []).filter(d => !(locked && d.draft_state !== "HISTORICAL"));
    cards.replaceChildren(...list.map(d => card(d, locked)));
    if (!list.length) cards.append(m1cNode("li", {class: "m1p-empty", textContent: locked ? "草稿状态未核实" : "还没有本地草稿。"}));
    const history = draftView?.revision_history || [];
    const draftText = r => r.has_draft && r.draft_state === "HISTORICAL" ? "historical · 已失效"
      : locked && (r.has_draft || affected.has(r.decision_revision)) ? "未核实" : r.has_draft ? "当前" : "无";
    revisions.replaceChildren(...history.map(r => m1cNode("li", {"data-revision": m1cText(r.decision_revision),
      textContent: "第 " + m1cText(r.decision_revision) + " 版 · " + (M1C_LABEL[r.actor_choice] ?? "unknown") + " · 草稿："
        + draftText(r)})));
    if (!history.length) revisions.append(m1cNode("li", {textContent: "还没有决定版本。"}));
  };
  const stateOf = body => body.current_draft ? "shown" : body.state === "READY_TO_PREPARE" ? "idle"
    : (body.drafts || []).some(d => d.draft_state === "HISTORICAL") ? "historical" : "blocked";
  const applyView = (body, {announce = false} = {}) => {
    draftView = body;
    busy = false;
    reconciling = false;
    m1pHighWater.set(body.loop_product_id, body.current_decision_revision ?? 0);
    setVerified("true");
    listing.sync(body, token());
    const next = stateOf(body);
    const reason = body.blocked_reason ? (M1P_BLOCKED[body.blocked_reason] ?? "") + "（" + body.blocked_reason + "）" : "";
    hint.textContent = next === "idle" ? "当前决定还没有本地草稿。" : next === "shown" ? "" : reason;
    reload.hidden = true;
    render();
    if (notice) {
      alert.textContent = notice + " 已重新读取最新记录，以下为核实后的状态。";
      alert.hidden = false;
      notice = "";
    } else alert.hidden = true;
    setState(next);
    status.textContent = announce && next === "shown" ? "已准备本地草稿。" : "";
    if (announce) {
      if (!prepare.disabled) prepare.focus();
      else (cards.querySelector('[data-draft-state="CURRENT"] .m1p-card-title') ?? heading).focus();
    }
  };
  // Failure while still current: lock, withhold unverified current cards, keep the alert, never claim nothing was saved.
  const lockUnverified = text => {
    busy = false;
    setVerified("false");
    render({locked: true});
    status.textContent = "";
    alert.textContent = text;
    alert.hidden = false;
    setState("error");
    if (focusIsOurs()) alert.focus();
  };
  const failed = text => {
    const full = reconciling && notice ? notice + " 重新读取最新记录也失败：" + text + " 请重新读取。" : text;
    reconciling = false;
    notice = "";
    lockUnverified(full);
    reload.hidden = false;
  };
  // Exactly one automatic, read-only reconciliation: GET /api/m1/decision (via M1-C) then GET /api/m1/draft. No POST.
  const reconcile = text => {
    if (reconciling) return failed(text);
    reconciling = true;
    notice = text;
    lockUnverified(text);
    reloadDecision();
  };
  const errorText = error => error.message + (error.status ? "（" + error.status + "）" : "");
  const readDrafts = async (t, {announce = false} = {}) => {
    let body;
    try { body = await request("/api/m1/draft?screening=" + encodeURIComponent(screening)); }
    catch (error) {
      if (!live(t)) return drop();
      if (error.status === 409 && !reconciling) return reconcile("草稿记录已变化（409）。");
      return failed("读取本地草稿失败：" + errorText(error));
    }
    if (!live(t)) return drop();
    if (belowHighWater(body)) return drop();
    if (!matches(t, body) || !consistent(body)) {
      if (!reconciling) return reconcile("草稿与当前决定版本不一致。");
      return failed("草稿与当前决定版本不一致。");
    }
    applyView(body, {announce});
  };
  prepare.addEventListener("click", async () => {
    if (prepare.disabled || busy || !verified || draftView?.can_prepare !== true) return;
    const t = token();
    if (!t.decision_id) return;
    // The button is about to be disabled; keep focus inside the section instead of dropping to <body>.
    if (document.activeElement === prepare) heading.focus();
    busy = true;
    setState("preparing");
    status.textContent = "正在准备本地草稿…";
    let result;
    try { result = await request("/api/m1/draft", {screening, decision_id: t.decision_id}); }
    catch (error) {
      if (!live(t)) return drop();
      return reconcile("准备本地草稿未完成：" + errorText(error) + " 正在重新读取最新记录核实结果。");
    }
    if (!live(t)) return drop();
    if (!result || result.screening !== screening || result.decision_id !== t.decision_id || !result.draft) {
      return reconcile("准备本地草稿的结果与当前决定不一致。");
    }
    // The POST result is never shown directly; one fenced read-only GET rebuilds the verified history.
    await readDrafts(t, {announce: true});
  });
  reload.addEventListener("click", () => {
    if (busy) return;
    notice = "";
    reconciling = false;
    heading.focus();
    alert.hidden = true;
    reload.hidden = true;
    applyVisibility();
    reloadDecision();
  });
  return {
    section,
    listing: listing.root,
    // M1-C started a decision re-read (reopen / reload / save readback): every pending M1-P request is now stale.
    invalidate() {
      epoch += 1;
      busy = false;
      setVerified(state === "error" ? "false" : "pending");
      applyLocks();
    },
    // M1-C holds a fresh verified view: read the drafts for exactly that decision.
    sync(view) {
      decision = view;
      epoch += 1;
      busy = false;
      setVerified(state === "error" ? "false" : "pending");
      applyVisibility();
      applyLocks();
      readDrafts(token());
    },
    decisionFailed(text) {
      epoch += 1;
      if (reconciling) return failed("读取客户决定失败：" + text);
      setVerified("false");
      render({locked: true});
      applyLocks();
    },
  };
}

function m1ChoicePanel(screening) {
  if (m1cPanels.has(screening)) return m1cPanels.get(screening).panel;
  const ids = "m1c-" + screening.slice(0, 12);
  const panel = m1cNode("section", {class: "m1c-panel", "aria-label": "客户决定：正在读取", "data-m1c-state": "loading"});
  const title = m1cNode("h3", {id: ids + "-title", tabIndex: -1, textContent: "客户决定：准备或暂缓"});
  const status = m1cNode("p", {class: "m1c-status", role: "status", "aria-live": "polite"});
  const alert = m1cNode("p", {class: "m1c-alert", role: "alert", tabIndex: -1, hidden: true});
  const evidence = m1cNode("dl", {class: "m1c-evidence"});
  const current = m1cNode("p", {class: "m1c-current"});
  const form = m1cNode("form", {class: "m1c-form", noValidate: true});
  const legend = m1cNode("legend", {textContent: "选择决定"});
  const group = m1cNode("fieldset", {class: "m1c-choices"}, legend);
  const radios = M1C_CHOICES.map(([value, label]) => {
    const input = m1cNode("input", {type: "radio", name: ids + "-choice", value, id: ids + "-" + value});
    group.append(m1cNode("label", {class: "m1c-choice", htmlFor: input.id}, input, m1cNode("span", {textContent: label})));
    return input;
  });
  const reasonLabel = m1cNode("label", {htmlFor: ids + "-reason", textContent: "理由"});
  const reason = m1cNode("textarea", {id: ids + "-reason", rows: 3, maxLength: 2000});
  const save = m1cNode("button", {type: "submit", class: "m1c-button primary", textContent: "保存"});
  const undo = m1cNode("button", {type: "button", class: "m1c-button", textContent: "撤销修改", hidden: true});
  const retry = m1cNode("button", {type: "button", class: "m1c-button", textContent: "重新读取", hidden: true});
  const actions = m1cNode("div", {class: "m1c-actions"}, save, undo);
  form.append(group, reasonLabel, reason, actions);
  const historyTitle = m1cNode("h4", {textContent: "决定记录"});
  const history = m1cNode("ol", {class: "m1c-history"});
  panel.append(title, status, alert, retry, evidence, current, form, historyTitle, history);
  // M1-P: draft preview below 决定记录; its reconciliation re-reads the decision through this panel's load().
  const draftPreview = m1pDraftSection(screening, () => load());
  panel.append(draftPreview.section, draftPreview.listing);

  let view = null;
  let saving = false;
  let loadSeq = 0;
  // verified: the shown view came from the latest completed GET. Any re-read in flight or failed leaves it false,
  // and an unverified view is never actionable.
  let verified = false;
  let savePhase = null;
  // R4 P2 item 1: reopens are tracked per save phase. reopenDuringPost is satisfied once by a successful POST's
  // readback, or by one fresh GET after a failed POST; reopenPending (during readback) always earns one more GET.
  let reopenDuringPost = false;
  let reopenPending = false;
  const draftKey = () => view ? "m1c-draft:" + view.loop_product_id : null;
  const committed = () => ({choice: view?.current?.actor_choice ?? "", reason: view?.current?.reason ?? ""});
  const formValue = () => ({choice: radios.find(r => r.checked)?.value ?? "", reason: reason.value});
  const setForm = value => {
    for (const r of radios) r.checked = r.value === value.choice;
    reason.value = value.reason;
  };
  const readDraft = () => {
    const key = draftKey();
    if (!key) return null;
    try { return JSON.parse(sessionStorage.getItem(key) || "null"); } catch { return null; }
  };
  const writeDraft = () => {
    if (!view) return;
    const value = formValue();
    const base = committed();
    const dirty = value.choice !== base.choice || value.reason !== base.reason;
    if (dirty) {
      const old = readDraft();
      const keep = old && old.parent === view.parent_decision_id && old.choice === value.choice
        && old.reason === value.reason;
      sessionStorage.setItem(draftKey(), JSON.stringify({...value, parent: view.parent_decision_id,
        key: keep ? old.key : m1cKey()}));
    } else sessionStorage.removeItem(draftKey());
    undo.hidden = !dirty;
    save.disabled = saving || !dirty || !value.choice || !view.allowed_choices.includes(value.choice);
  };
  const setState = (state, text = "") => {
    panel.dataset.m1cState = state;
    status.textContent = text;
  };
  const fail = (text, state = "failed", {focus = true} = {}) => {
    panel.dataset.m1cState = state;
    status.textContent = "";
    alert.textContent = text;
    alert.hidden = false;
    if (focus) alert.focus();
  };
  const renderHistory = () => {
    history.replaceChildren(...view.history.map(record => m1cNode("li", {
      tabIndex: -1, "data-revision": record.decision_revision,
      textContent: "第 " + record.decision_revision + " 版 · " + (M1C_LABEL[record.actor_choice] ?? "unknown")
        + " · " + m1cText(record.recorded_at) + (record.reason ? " · " + record.reason : ""),
    })));
    if (!view.history.length) history.append(m1cNode("li", {textContent: "还没有保存的决定。"}));
  };
  // Item 5: one place decides which controls are live; saving locks everything except visible values.
  const applyLocks = () => {
    const blocked = !view || !view.can_save || !verified;
    group.disabled = saving || blocked;
    reason.disabled = saving || blocked;
    undo.disabled = saving || blocked;
    if (!view) undo.hidden = true;
    retry.disabled = saving;
    if (saving || blocked) save.disabled = true;
  };
  const setSaving = on => {
    saving = on;
    if (on) save.setAttribute("aria-busy", "true");
    else save.removeAttribute("aria-busy");
    applyLocks();
  };
  // Item 4: distinct, M1-V-aligned accessible name per loaded state, carrying loop_product_id.
  const setName = state => {
    panel.setAttribute("aria-label", (M1C_NAME[state] ?? "客户决定") + "：商品 " + m1cText(view?.loop_product_id));
  };
  // Item 6: deterministic focus target inside the panel after a reload.
  const focusInside = () => {
    const live = radios.filter(r => !r.disabled && !group.disabled);
    (live.find(r => r.checked) ?? live[0] ?? title).focus();
  };
  const currentText = () => {
    if (!view.can_save) return "系统停止（不是客户拒绝）：" + m1cText(view.blocked_reason);
    return view.current
      ? "当前决定：" + (M1C_LABEL[view.current.actor_choice] ?? "unknown") + "（第 " + view.current.decision_revision + " 版）"
      : "尚未决定，请自行选择。";
  };
  // A failed re-read keeps the last view on screen only as a visibly unverified, locked record.
  const markUnverified = () => {
    panel.dataset.m1cVerified = "false";
    panel.setAttribute("aria-label", "未核实：商品 " + m1cText(view.loop_product_id));
    current.textContent = "未核实（读取最新记录失败，此记录可能已过期，不能据此操作）：" + currentText();
    undo.hidden = true;
    applyLocks();
  };
  const renderView = () => {
    const times = view.evidence_times || {};
    const reasonInfo = view.screening_reason || {};
    const rows = [
      ["调研时间", times.research?.evaluated_at], ["筛选观察时间", times.screening?.observed_at],
      ["证据截止", view.cutoff], ["来源", view.mapping_source_ref], ["筛选结论", reasonInfo.match_state],
      ["建议动作", view.proposed_action],
    ];
    // Item 3: object fields, counterevidence and hit gates; never String(object).
    for (const [key, value] of Object.entries(reasonInfo.missing_dimensions || {})) rows.push(m1cDimension(key, value));
    for (const item of reasonInfo.counterevidence || []) rows.push(m1cCounter(item));
    for (const gate of reasonInfo.pending_gates || []) rows.push(["待核门槛", gate]);
    for (const gate of view.hit_gates || []) rows.push(["命中门槛", gate]);
    // Item 4: returns/after-sales stays unknown in every loaded state; no choice is preselected for it.
    rows.push(["退货与售后", "unknown（未提供，不预选）"]);
    evidence.replaceChildren(...rows.flatMap(([k, v]) => [m1cNode("dt", {textContent: k}), m1cNode("dd", {textContent: m1cText(v)})]));
    renderHistory();
    const blocked = !view.can_save;
    const choice = view.current?.actor_choice;
    applyLocks();
    current.textContent = currentText();
    if (blocked) {
      form.hidden = false;
      save.disabled = true;
      undo.hidden = true;
      setName("blocked");
      setState("blocked", "");
      return;
    }
    legend.textContent = view.current ? "更改决定" : "选择决定";
    for (const r of radios) r.disabled = !view.allowed_choices.includes(r.value);
    const draft = readDraft();
    setForm(draft ? {choice: draft.choice, reason: draft.reason} : committed());
    writeDraft();
    const state = view.current ? (choice === "defer" ? "deferred" : "review") : "no-decision";
    setName(state);
    setState(state, "");
  };
  // Item 5: monotonic loadSeq; a superseded response or error never overwrites newer state.
  // notice: failure feedback that must survive this read (a failed save whose reopen is being honoured).
  const load = async ({focus = false, notice = ""} = {}) => {
    const seq = ++loadSeq;
    // Locking disables the focused control; remember only M1-C focus so a re-read does not drop it to <body>.
    const held = !focus && panel.contains(document.activeElement)
      && !draftPreview.section.contains(document.activeElement)
      && !draftPreview.listing.contains(document.activeElement) ? document.activeElement : null;
    if (focus) title.focus();
    // Lock while re-reading; values stay in the (disabled) controls and the stored draft.
    verified = false;
    panel.dataset.m1cVerified = "pending";
    applyLocks();
    setState("loading", "正在读取已保存的决定…");
    retry.hidden = true;
    draftPreview.invalidate();
    try {
      const next = await request("/api/m1/decision?screening=" + encodeURIComponent(screening));
      if (seq !== loadSeq) return null;
      view = next;
      verified = true;
      panel.dataset.m1cVerified = "true";
      alert.hidden = true;
      renderView();
      draftPreview.sync(view);
      if (notice) {
        alert.textContent = notice + " 已重新读取最新记录，请核对后再保存。";
        alert.hidden = false;
      }
      if (focus) focusInside();
      else if (held && (document.activeElement === document.body || !document.activeElement)) {
        // A radio inside a disabled <fieldset> or a hidden button keeps .disabled === false; check what really took focus.
        if (held.isConnected && !held.hidden && !held.matches(":disabled")) held.focus();
        if (document.activeElement !== held) focusInside();
      }
      return true;
    } catch (error) {
      if (seq !== loadSeq) return null;
      retry.hidden = false;
      if (view) markUnverified();
      const readText = error.message + (error.status ? "（" + error.status + "）" : "");
      // M1-P spec §6: a failure that started in the draft section keeps focus on the draft alert.
      const draftOwnsFocus = draftPreview.section.contains(document.activeElement);
      draftPreview.decisionFailed(readText);
      fail(notice ? notice + " 重新读取最新记录也失败：" + readText + " 请重新读取。" : readText, "load-failed",
        {focus: !draftOwnsFocus});
      return false;
    }
  };
  // Explicit reopen. A save owns the panel until it settles (no competing GET): a reopen during the POST is
  // satisfied once by a successful readback, or by one fresh GET after a failed POST; during the readback, one more
  // GET runs after the save settles. Local drafts live in sessionStorage.
  const revalidate = () => {
    if (saving) {
      if (savePhase === "readback") reopenPending = true;
      else reopenDuringPost = true;
      return;
    }
    load();
  };
  form.addEventListener("input", () => {
    if (saving) return;
    alert.hidden = true;
    writeDraft();
  });
  undo.addEventListener("click", () => {
    // Undo only reverts reversible local edits on a live, editable view.
    if (saving || !view || !view.can_save || group.disabled) return;
    setForm(committed());
    writeDraft();
    status.textContent = "已撤销未保存的修改。";
    radios.find(r => r.checked && !r.disabled)?.focus() ?? reason.focus();
  });
  retry.addEventListener("click", () => {
    if (saving) return;
    load({focus: true});
  });
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (saving || save.disabled) return;
    writeDraft();
    const draft = readDraft();
    if (!draft) return;
    // Controls are about to be disabled; park focus on the panel heading so it never drops to <body>.
    if (form.contains(document.activeElement)) title.focus();
    setSaving(true);
    setState("saving", "正在保存…");
    const payload = {screening, parent_decision_id: view.parent_decision_id, idempotency_key: draft.key,
                     actor_choice: draft.choice, reason: draft.reason};
    let result;
    savePhase = "post";
    try {
      result = await request("/api/m1/decision", payload);
    } catch (error) {
      savePhase = null;
      const reopened = reopenDuringPost;
      reopenDuringPost = false;
      // A reopen during this POST means the shown view may be obsolete: lock it before the controls are released.
      if (reopened) verified = false;
      setSaving(false);
      const text = error.status === 409
        ? "保存未完成：记录已变化或工作区未就绪（409）。你的修改已保留，请重新读取后再保存。"
        : error.status === 422
          ? "保存未完成：证据或选择无效（422）。" + error.message
          : "保存未完成：" + error.message;
      writeDraft();
      if (reopened) {
        // Keep the draft and the failure feedback; one fresh D2 GET after the POST settled honours the reopen.
        load({notice: text});
        return;
      }
      if (error.status === 409) retry.hidden = false;
      fail(text, "failed-" + (error.status || "network"));
      return;
    }
    reopenDuringPost = false;
    // Item 2: the readback decides the final state; "saved" only after a good read that still allows saving.
    const revision = result.decision.decision_revision;
    sessionStorage.removeItem(draftKey());
    // Revision N is committed; it is no longer a local, undoable edit.
    undo.hidden = true;
    savePhase = "readback";
    const refreshed = await load();
    savePhase = null;
    setSaving(false);
    if (reopenPending) {
      // A reopen arrived while the readback was in flight; read once more so the reopen sees a GET it started.
      reopenPending = false;
      load();
      return;
    }
    if (!refreshed) {
      if (refreshed === false) {
        // The view is stale (pre-save parent); keep edits locked until a successful 重新读取.
        group.disabled = true;
        reason.disabled = true;
        save.disabled = true;
        undo.hidden = true;
        undo.disabled = true;
        alert.textContent = "第 " + revision + " 版已保存，但读取最新记录失败：" + alert.textContent + " 请重新读取。";
      }
      return;
    }
    if (!view.can_save) return;
    writeDraft();
    setState("saved", "已保存第 " + revision + " 版。");
    const row = history.querySelector('[data-revision="' + revision + '"]');
    if (row) row.focus();
    else focusInside();
  });
  // Created during this open's epoch: the initial load() below is that open's fresh GET.
  m1cPanels.set(screening, {panel, revalidate, epoch: m1cOpenEpoch});
  // Lock the form while view === null (initial loading / initial load-failed).
  applyLocks();
  load();
  return panel;
}

function usageNotice(mode, runtime) {
  if (mode !== cloudMode) return "";
  if (runtime?.usage_status === "partial") return "服务商返回的用量不完整，费用以服务商账单为准。";
  if (runtime?.usage_status === "unknown") return "服务商未提供可用的用量信息，费用以服务商账单为准。";
  return "";
}

function customerModelWorkspace() {
  return context.session?.model_workspace_customer === true;
}

function v2ModelWorkspace() {
  return context.session?.model_workspace_v2 === true;
}

function redesignedModelWorkspace() {
  return v2ModelWorkspace() || customerModelWorkspace() || context.session?.model_workspace_preview === true;
}

function updateModeBadge() {
  const badge = el("mode-badge");
  const local = { transcription: "本机转写", role: "本机岗位工具" }[context.page];
  const label = v2ModelWorkspace()
    ? (context.session.model_workspace_catalog_fixture ? "本机协议替身" : "本机工作区")
    : customerModelWorkspace()
    ? (context.session.model_workspace_protocol_fixture ? "本机协议替身" : "本人点验")
    : context.session?.model_workspace_preview ? "隔离预览" : local || modeLabels[context.session?.settings?.mode];
  badge.hidden = !label;
  badge.textContent = label || "";
}

function markTaskOpenControl(active, control) {
  active.control = control;
  active.text = control.textContent;
  active.label = control.getAttribute("aria-label");
  control.textContent = "取消打开";
  control.setAttribute("aria-label", "取消打开");
  control.setAttribute("aria-pressed", "true");
}

function replaceTaskOpenRows(list, rows) {
  const focused = list.contains(document.activeElement) ? document.activeElement.dataset.taskId : null;
  const active = context.taskOpen?.list === list ? context.taskOpen : null;
  list.replaceChildren(...rows);
  if (!active && !focused) return;
  for (const button of list.querySelectorAll("[data-task-id]")) {
    if (button.dataset.taskId === active?.id) markTaskOpenControl(active, button);
    if (button.dataset.taskId === focused) button.focus({preventScroll:true});
  }
}

function cancelTaskOpen(announce = false) {
  const active = context.taskOpen;
  if (!active) return;
  context.taskOpen = null;
  active.controller.abort();
  if (active.control?.isConnected) {
    active.control.textContent = active.text;
    if (active.label === null) active.control.removeAttribute("aria-label");
    else active.control.setAttribute("aria-label", active.label);
    active.control.removeAttribute("aria-pressed");
  }
  notice("workspace-open-status", announce ? "已取消打开。可以继续当前工作。" : "");
}

function setPage(view, moveFocus = false) {
  if (!Object.hasOwn(viewLabels, view)) return;
  cancelTaskOpen();
  context.navigation += 1;
  notice("workspace-open-status");
  clearWorkflowProgress(context.page);
  context.page = view;
  if (view === "role" && workflows.role.pending) updateRoleControls();
  for (const name of Object.keys(viewLabels)) el(name + "-view").hidden = name !== view;
  for (const item of document.querySelectorAll("button[data-view]")) {
    if (item.dataset.view === view) item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
  }
  el("page-title").textContent = viewLabels[view];
  updateModeBadge();
  el("top-settings").hidden = view === "models";
  if (view === "tasks") refreshTasks();
  if (moveFocus) {
    window.scrollTo(0, 0);
    el("workspace").focus({ preventScroll: true });
  }
  document.dispatchEvent(new CustomEvent("dt-view", {detail: view}));
}

function settingsMode() {
  const mode = el("model-mode").value;
  const cloud = mode === cloudMode;
  el("model-fields").hidden = mode === "demo";
  el("model-base").required = mode !== "demo";
  el("model-name").required = mode !== "demo";
  el("model-base").placeholder = cloud ? "https://你的供应商地址/v1" : "http://127.0.0.1:11434";
  el("model-name").placeholder = cloud ? "服务商提供的模型标识" : "输入服务中已安装的模型";
  el("mode-note").textContent = cloud
    ? "要求 HTTPS、Chat Completions 和 JSON 对象响应。各服务商与模型的兼容性不同。"
    : mode === "ollama"
      ? "Ollama 将写稿所需文字发送到所选模型服务，商品图片留在本机。"
      : "模拟演示不发出模型请求。";
  const saved = context.session?.settings;
  const sameTarget = mode === saved?.mode && el("model-base").value.trim() === saved?.base_url;
  el("forget-control").hidden = !sameTarget || !saved?.has_key || mode === "demo";
  el("key-note").textContent = sameTarget && saved?.has_key
    ? "密钥已受保护地保存在本机。留空以保留当前密钥。"
    : "服务无需鉴权时可留空。更换模式或服务地址会清除已输入的密钥。";
}

function settingsTargetChanged() {
  el("model-key").value = "";
  el("forget-key").checked = false;
  settingsMode();
}

function setSettings(settings) {
  context.session.settings = settings;
  context.settingsDirty = false;
  el("model-mode").value = Object.hasOwn(modeLabels, settings.mode) ? settings.mode : "demo";
  el("model-base").value = settings.base_url || "";
  el("model-name").value = settings.model || "";
  el("model-key").value = "";
  el("forget-key").checked = false;
  settingsMode();
  updateModeBadge();
}

function showDialog(dialog) {
  const opener = document.activeElement instanceof HTMLElement && document.activeElement !== document.body
    ? document.activeElement : null;
  dialog.showModal();
  dialog.addEventListener("close", () => {
    const active = document.activeElement;
    if (opener?.isConnected && !dialog.contains(opener) &&
        (!active || active === document.body || dialog.contains(active))) {
      opener.focus({preventScroll: true});
    }
  }, {once: true});
}

function confirmCloudAction(settings, action) {
  if (typeof settings.revision !== "string" || !settings.revision) {
    throw new ServiceError("missing_settings_revision", "无法核对已保存的云端配置，请刷新工作台后再试。", 0);
  }
  const dialog = el("cloud-consent-dialog");
  const testing = action === "test";
  const posterCopy = action === "poster-copy";
  const fixture = posterCopy && settings.posterCopyScope === "customer_cloud_http_mock";
  el("cloud-consent-title").textContent = testing ? "确认测试云端连接" : "确认使用云端模型生成海报";
  el("cloud-consent-account").textContent = (fixture ? "本机模拟接口 " : "云端接口 ") + settings.base_url;
  el("cloud-consent-target").textContent = settings.model + " · " +
    (testing ? "云端连接测试" : fixture ? "海报文案模拟测试" : "生成海报文案");
  el("cloud-consent-detail").textContent = testing
    ? "仅发送 1 条固定的简短验证提示。"
    : fixture
      ? "仅发往本机模拟接口：商品名称、至多两条已填商品事实、站点、简短卖点指令及文案 JSON 格式要求。"
      : "发送商品名称、至多两条已填商品事实、站点、简短卖点指令及文案 JSON 格式要求。";
  el("cloud-consent-cost").textContent = testing
    ? "商品信息、图片和文件留在本机；发出 1 次请求，模型服务商可能依账户套餐收费。"
    : fixture
      ? "原图、项目文件及海报留在本机；此隔离实例只向本机模拟接口发送请求，无实际云端调用或费用。"
      : "原图、项目文件及海报留在本机；发出 1 次请求，模型服务商可能依账户套餐收费。";
  el("cloud-consent-confirm").textContent = testing ? "确认并测试" : "确认并生成";
  dialog.returnValue = "";
  return new Promise((resolve, reject) => {
    if (dialog.open) {
      reject(new ServiceError("confirmation_in_progress", "请先完成当前确认。", 0));
      return;
    }
    showDialog(dialog);
    dialog.addEventListener("close", () => resolve(dialog.returnValue === "confirm"), { once: true });
  });
}

function updateSettingsControls() {
  const locked = !context.session || context.saving || context.testing;
  el("save-settings").disabled = locked;
  el("test-connection").disabled = locked;
}

function selectedFixture() {
  return context.session?.fixtures?.[context.fixture];
}

function showSource() {
  const file = el("product-file").files[0];
  el("source-note").textContent = selectedFixture() ?
    ("正在使用" + sites[context.fixture] + "授权模拟素材。此任务在本机演示，不发出模型请求。") :
    file ? ("选中的本机文件：" + file.name) : "选择一张本机 PNG 或 JPG，最大 4 MiB。";
}

function loadFixture(site) {
  const data = context.session?.fixtures?.[site];
  if (!data) return;
  context.fixture = site;
  el("site").value = site;
  el("product-title").value = data.title || "";
  const facts = data.facts;
  el("product-facts").value = Array.isArray(facts) ? facts.join("\n") : facts || data.subtitle || "";
  el("product-file").value = "";
  el("poster-combined-detail").checked = false;
  updateCombinedForm();
  showSource();
  notice("poster-status");
}

function fileData(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const encoded = String(reader.result || "");
      const comma = encoded.indexOf(",");
      if (comma < 0) reject(new Error("无法读取选中的图片。"));
      else resolve(encoded.slice(comma + 1));
    };
    reader.onerror = () => reject(new Error("无法读取选中的图片。"));
    reader.readAsDataURL(file);
  });
}

function requestId() {
  return crypto.randomUUID ? crypto.randomUUID() : Array.from(crypto.getRandomValues(new Uint8Array(16)),
    (b) => b.toString(16).padStart(2, "0")).join("");
}

function timestamp(value) {
  const date = new Date(value);
  if (!value || Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat("zh-CN", { dateStyle: "short", timeStyle: "short" }).format(date);
}

function storeTask(task) {
  if (!task?.id) return;
  const known = context.jobs.findIndex((item) => item.id === task.id);
  if (known < 0) context.jobs.push(task);
  else context.jobs[known] = task;
  context.jobs.sort((a, b) => String(b.updated_at || b.created_at || "").localeCompare(String(a.updated_at || a.created_at || "")));
}

function pageForTask(task) {
  if (task?.kind === "transcription") return "transcription";
  if (task?.kind === "role_tool" && task?.source?.tool_id === "douyin-own-post-review") return "video";
  if (task?.kind === "role_tool") return "role";
  return "poster";
}

function taskStatus(task) {
  if (task.source?.tool_id === "competitor-two-shop-compare-readiness" &&
      task.status === "ready" && task.result?.state === "PENDING_COMPARABLE_EVIDENCE") {
    return "待补比较证据";
  }
  if (pageForTask(task) !== "poster" && task.status === "drafting") return states.processing;
  return states[task.status] || "状态未知";
}

let taskListSignature = "";
function renderTaskList() {
  const signature = JSON.stringify(context.jobs.map(t => [t.id, t.title, t.site, pageForTask(t), taskStatus(t), t.updated_at || t.created_at]));
  if (signature === taskListSignature) return;
  taskListSignature = signature;
  const items = [];
  for (const task of context.jobs) {
    const row = document.createElement("tr");
    const fields = [task.title || "未命名任务", viewLabels[pageForTask(task)],
      sites[task.site] || task.site || "—", taskStatus(task), timestamp(task.updated_at || task.created_at)];
    for (const text of fields) {
      const cell = document.createElement("td");
      cell.textContent = text;
      row.append(cell);
    }
    if (task.source?.tool_id === longDetailTool.id) {
      const number = document.createElement("small");
      number.className = "muted";
      number.textContent = task.id;
      number.title = "任务编号";
      row.firstElementChild.append(document.createElement("br"), number);
    }
    const cell = document.createElement("td");
    const open = document.createElement("button");
    open.className = "button neutral";
    open.type = "button";
    open.textContent = "查看";
    open.setAttribute("aria-label", "查看" + fields[0]);
    open.dataset.taskId = task.id;
    open.addEventListener("click", () => openTask(task.id, true, {control: open}));
    cell.append(open);
    row.append(cell);
    items.push(row);
  }
  replaceTaskOpenRows(el("task-rows"), items);
  el("task-list-empty").hidden = items.length > 0;
  el("task-table-wrap").hidden = !items.length;
}

async function refreshTasks() {
  try {
    const body = await request("/api/tasks");
    context.jobs = [];
    if (Array.isArray(body.tasks)) body.tasks.forEach(storeTask);
    renderTaskList();
    notice("task-list-status");
    document.dispatchEvent(new Event("dt-tasks"));
    return true;
  } catch (error) {
    notice("task-list-status", error.message, true);
    return false;
  }
}

function orderedVersions(task) {
  return Array.isArray(task?.versions) ? task.versions.filter((v) => Number.isInteger(v.version) && v.version > 0)
    .sort((a, b) => a.version - b.version) : [];
}

function currentVersion() {
  return orderedVersions(context.task).find((version) => version.version === context.version);
}

function latestVersion() { return orderedVersions(context.task).at(-1)?.version || null; }

function setOptions(select, values, selected) {
  const list = Array.from(select.options, (item) => [item.value, item.textContent]);
  if (JSON.stringify(list) !== JSON.stringify(values)) {
    select.replaceChildren(...values.map(([value, text]) => new Option(text, value)));
  }
  if (selected !== undefined && selected !== null) select.value = String(selected);
}

function renderLiveListening(panel, result) {
  if (!result) return;
  const list = document.createElement("ul");
  list.className = "transcript-preview";
  if (Array.isArray(result.rows)) {
    for (const row of result.rows) {
      const item = document.createElement("li");
      item.textContent = `${row.window} #${row.line} · 原机稿：${row.machine} · 人工更正：${row.human_correction ?? "未标注"}`;
      list.append(item);
    }
  } else if (Array.isArray(result.decisions)) {
    const scope = document.createElement("p");
    scope.textContent = "合成案例。仅检查结构化判断逻辑。";
    panel.append(scope);
    const roles = {host: "主播", viewer: "评论", unknown: "待核说话人"};
    const contexts = {affirmed: "直接陈述", quoted: "引用", negated: "否定", unknown: "待核语境"};
    const prices = {actual_mismatch_in_fixture: "同商品同条件价不一致", matches_fixture: "同商品同条件价一致",
      awaiting_same_product_price_evidence: "待核同商品同条件同时间窗价格",
      not_direct_host_claim: "非主播直接报价格", awaiting_attribution_or_context: "待核发言人或语境"};
    for (const row of result.decisions) {
      const item = document.createElement("li");
      const action = row.action === "silent" ? "静默对应提醒" : "保留提醒";
      const price = prices[row.price_status];
      item.textContent = [row.id, row.utterance, roles[row.speaker], contexts[row.context], action, price]
        .filter(Boolean).join(" · ");
      list.append(item);
    }
  }
  if (list.childElementCount) panel.append(list);
}

function localFile(value, download = false) {
  if (typeof value !== "string" || !value.startsWith("/api/tasks/")) return null;
  try {
    const url = new URL(value, location.href);
    if (url.origin !== location.origin || !url.pathname.startsWith("/api/tasks/")) return null;
    if (download) url.searchParams.set("download", "1");
    return url.pathname + url.search;
  } catch { return null; }
}

function resultLink(id, path, download) {
  const link = el(id);
  const url = localFile(path, download);
  link.hidden = !url;
  if (url) link.setAttribute("href", url);
  else link.removeAttribute("href");
}

function selectedRoleTool() {
  return availableRoleTools().find((tool) => tool.id === el("role-tool").value);
}

function roleExample(tool) {
  return tool?.input_examples?.[el("role-site").value] ?? tool?.input_example;
}

// C-10 role fields: begin
const roleFieldTools = new Set(["price-review", "ad-decision", "campaign-handoff", "justone-search-projection", "fastmoss-stock-reconciliation", "campaign-state-replay", "campaign-ledger-replay", "visual-poster-version-delivery", "lead-local-named-dispatch", "shop-visual-receive", "campaign-visual-receive", "live-visual-receive", "cn-shop-image-review", "ph-shop-image-review", "ad-competitor-channel-intake", "live-brand-evidence", "live-recorded-evidence", "live-referral-director-intake", "live-referral-lead-intake", "live-listening-review-receive", "cn-shop-poster-version-receive", "ph-shop-poster-archive-takeout", "cn-ads-director-version-intake", "cn-live-director-version-intake", "cn-campaign-director-version-intake", "director-subtitle-preflight", "director-media-visual-intake", "visual-video-cover", "lead-quarter-resource-review", "warehouse-listing-stock-record", "shop-listing-stock-intake", "onsite-shoot-checklist-intake", "director-shoot-evidence-intake", "creative-offline-custody-dispatch", "ad-creative-offline-custody-intake", "live-window-replay", "selection-shop-intake", "lead-local-queue-run", "ad-period-review", "ph-director-eight-section-intake", "cn-director-teardown-method-intake", "ph-local-listing-draft-intake", "ph-live-stage-talkbook-intake"]);
// Leaves whose example value is null but whose server contract is `int | None` ("*" matches any array index).
const roleFieldNullableInts = {
  "fastmoss-stock-reconciliation": [
    ["snapshot", "sku_variants", "*", "stock_units"],
    ["warehouse_readback", "receipt", "reported_units"],
    ["warehouse_readback", "receipt", "reserved_units"],
  ],
  "lead-quarter-resource-review": [["budget", "expected_receivables_minor"]],
};
let roleFieldsKey = "";

function roleFieldNullableInt(tool, path) {
  return (roleFieldNullableInts[tool?.id] || []).some((pattern) => pattern.length === path.length &&
    pattern.every((key, i) => key === "*" ? typeof path[i] === "number" : key === path[i]));
}
let roleFieldsSkeleton = null;
// Only the director-subtitle-preflight `srt` leaf renders multiline; every other string leaf stays input[type=text].
function roleFieldMultiline(tool, path, type) {
  return tool?.id === "director-subtitle-preflight" && type === "string" && path.length === 1 && path[0] === "srt";
}

function roleFieldLeaves(value, path = [], leaves = []) {
  if (value && typeof value === "object") {
    for (const key of Object.keys(value)) roleFieldLeaves(value[key], [...path, Array.isArray(value) ? Number(key) : key], leaves);
  } else if (path.length) {
    leaves.push({path, value});
  }
  return leaves;
}

function roleFieldType(value) {
  return value === null ? "null" : typeof value;
}

function roleFieldSchemaType(schema, path) {
  let value = schema;
  for (const key of path) {
    if (!value || typeof value !== "object" || !Object.prototype.hasOwnProperty.call(value, key)) return undefined;
    value = value[key];
  }
  return value && typeof value === "object" ? undefined : roleFieldType(value);
}

function roleFieldText(value) {
  return value === null ? "" : String(value);
}

function roleFieldRead(control) {
  const text = control.value;
  switch (control.dataset.roleType) {
    case "boolean": return text === "true";
    case "number": {
      const num = Number(text);
      return text.trim() === "" || !Number.isFinite(num) ? null : num;
    }
    case "null": return text === "" ? null : text;
    default: return text;
  }
}

function roleFieldsInput(skeleton, form) {
  const value = structuredClone(skeleton);
  for (const control of form.querySelectorAll("[data-role-path]")) {
    const path = JSON.parse(control.dataset.rolePath);
    let target = value;
    for (const key of path.slice(0, -1)) target = target[key];
    target[path[path.length - 1]] = roleFieldRead(control);
  }
  return value;
}
// C-10 role fields: end

function renderRoleFieldControls(box, tool = selectedRoleTool()) {
  let value = null;
  try { value = JSON.parse(el("role-input").value); } catch { value = null; }
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    // Unrenderable raw draft: drop generated controls and their skeleton so no stale field can overwrite the raw text.
    // Clear the skeleton first: detaching a focused dirty control fires its pending change synchronously.
    roleFieldsSkeleton = null;
    box.replaceChildren();
    const details = el("role-raw-json");
    if (details) details.open = true;
    return false;
  }
  // Keep the skeleton unset while old controls detach (their pending change must not read into the new tool's shape).
  roleFieldsSkeleton = null;
  const schema = roleExample(tool);
  box.replaceChildren(...roleFieldLeaves(value).map(({path, value: sample}, index) => {
    const wrap = document.createElement("div");
    wrap.className = "field";
    const label = document.createElement("label");
    label.htmlFor = `role-field-${index}`;
    label.textContent = path.join(" › ");
    const schemaType = roleFieldSchemaType(schema, path);
    const type = roleFieldNullableInt(tool, path) && (schemaType === "null" || schemaType === "number" || sample === null || typeof sample === "number")
      ? "number" : schemaType ?? roleFieldType(sample);
    let control;
    if (type === "boolean") {
      control = document.createElement("select");
      control.add(new Option("是", "true"));
      control.add(new Option("否", "false"));
    } else if (roleFieldMultiline(tool, path, type)) {
      // Multiline SRT leaf: Enter inserts a newline; the value binds back as one string.
      control = document.createElement("textarea");
      control.rows = 8;
      control.spellcheck = false;
    } else {
      control = document.createElement("input");
      control.type = type === "number" ? "number" : "text";
      if (type === "number") control.step = "any";
      if (type === "null" || schemaType === "null") control.placeholder = "未提供（留空）";
    }
    control.id = label.htmlFor;
    control.value = roleFieldText(sample);
    control.dataset.rolePath = JSON.stringify(path);
    control.dataset.roleType = type;
    control.disabled = el("role-input").disabled;
    wrap.append(label, control);
    return wrap;
  }));
  roleFieldsSkeleton = value;
  return true;
}

function syncRoleRawFromFields() {
  const box = el("role-fields");
  if (!box || !roleFieldsSkeleton || roleFieldsKey !== roleDraftKey) return;
  roleFieldsSkeleton = roleFieldsInput(roleFieldsSkeleton, box);
  const input = el("role-input");
  input.value = JSON.stringify(roleFieldsSkeleton, null, 2);
  input.removeAttribute("aria-invalid");
  roleExampleUndo = null;
  el("role-example").textContent = "填入示例";
}

function updateRoleFields(tool, busy) {
  const field = el("role-input-field");
  const input = el("role-input");
  const generated = Boolean(tool && roleFieldTools.has(tool.id) && roleExample(tool) && !field.hidden);
  let details = el("role-raw-json");
  let box = el("role-fields");
  const rawNodes = [input.labels[0], input, el("role-input-help"), el("role-example")];
  if (generated && !details) {
    box = document.createElement("div");
    box.id = "role-fields";
    box.addEventListener("input", syncRoleRawFromFields);
    box.addEventListener("change", syncRoleRawFromFields);
    details = document.createElement("details");
    details.id = "role-raw-json";
    const summary = document.createElement("summary");
    summary.textContent = "直接编辑 JSON（可选）";
    rawNodes[0].before(box, details);
    details.append(summary, ...rawNodes);
  } else if (!generated && details) {
    // Clear state before detaching so a blur-change from a dirty generated control cannot clobber the raw input.
    roleFieldsKey = "";
    roleFieldsSkeleton = null;
    details.replaceWith(...rawNodes);
    box?.remove();
  }
  input.required = !generated;
  if (!generated) return;
  if (roleFieldsKey !== roleDraftKey) {
    if (!input.value.trim()) {
      const example = roleExample(tool);
      input.value = typeof example === "string" ? example : JSON.stringify(example, null, 2);
    }
    details.open = !renderRoleFieldControls(box, tool);
    roleFieldsKey = roleDraftKey;
  }
  for (const control of box.querySelectorAll("[data-role-path]")) control.disabled = busy;
}

function flagRoleInput() {
  const details = el("role-raw-json");
  if (details) details.open = true;
  el("role-input").setAttribute("aria-invalid", "true");
  el("role-input").focus();
}

function availableRoleTools() {
  const tools = context.session?.role_tools;
  if (!Array.isArray(tools)) return [];
  const site = el("role-site").value;
  const available = tools.filter((tool) => typeof tool?.id === "string" && typeof tool.label === "string" &&
    Array.isArray(tool.sites) && tool.sites.includes(site));
  const mainImages = context.session.main_images;
  if (mainImages?.sites?.includes(site) && Array.isArray(mainImages.slots) &&
      mainImages.slots.every((slot) => Object.hasOwn(mainImageSlotLabels, slot))) {
    available.push(mainImageTool);
  }
  if (context.session.long_detail?.sites?.[site]?.length) available.push(longDetailTool);
  return available;
}

function updateMainImageControls(active, busy) {
  const input = el("main-image-input");
  input.hidden = !active;
  input.disabled = !active || busy;
  if (!active) return;

  const site = el("role-site").value;
  const settings = context.session.main_images;
  el("main-image-market").hidden = site !== "PH";
  el("main-image-file-help").textContent =
    "每个槽位需要一张 PNG 或 JPEG，每张最多 " + settings.max_file_bytes / mebibyte + " MiB。文案留空时保存为待提炼。";
  const cards = el("main-image-cards");
  if (cards.dataset.site === site) return;
  el("main-image-product").value = "";
  el("main-image-extra-edge").value = "";
  el("main-image-extra-ref").value = "";
  cards.dataset.site = site;
  cards.replaceChildren(...settings.slots.map((slot) => {
    const card = document.createElement("fieldset");
    card.className = "field";
    const legend = document.createElement("legend");
    legend.textContent = mainImageSlotLabels[slot];
    card.append(legend);
    for (const [key, label] of [["title", "标题"], ["subtitle", "副标题"],
                               ["source_ref", "素材来源编号"], ["image", "本机图片"]]) {
      const field = key === "title" || key === "subtitle" ? document.createElement("textarea")
        : document.createElement("input");
      field.required = key === "source_ref" || key === "image";
      field.id = "main-image-" + slot + "-" + key;
      if (field.tagName === "TEXTAREA") {
        field.rows = 2;
        const limit = context.session.copy_limits?.[key]?.max_characters;
        if (Number.isSafeInteger(limit) && limit > 0) field.maxLength = limit;
      } else if (key === "image") {
        field.type = "file";
        field.accept = "image/png,image/jpeg,.png,.jpg,.jpeg";
        field.setAttribute("aria-describedby", "main-image-file-help");
      } else {
        field.maxLength = 64;
        field.pattern = el("main-image-product").pattern;
        field.setAttribute("aria-describedby", "main-image-id-help");
      }
      const caption = document.createElement("label");
      caption.htmlFor = field.id;
      caption.textContent = label;
      card.append(caption, field);
    }
    return card;
  }));
}

function detailField(parent, id, label, kind = "text", required = true) {
  const caption = document.createElement("label");
  caption.htmlFor = id;
  caption.textContent = label;
  const field = document.createElement(kind === "copy" ? "textarea" : "input");
  field.id = id;
  field.required = required;
  if (kind === "copy") {
    field.rows = 2;
  } else if (kind === "ref") {
    field.maxLength = 64;
    field.pattern = el("main-image-product").pattern;
  } else if (kind === "file") {
    field.type = "file";
    field.accept = "image/png,image/jpeg,.png,.jpg,.jpeg";
  } else if (kind === "decimal") {
    field.inputMode = "decimal";
    field.pattern = "[0-9]{1,7}(\\.[0-9]{1,2})?";
  }
  parent.append(caption, field);
  return field;
}

function detailGroup(label) {
  const fields = document.createElement("fieldset");
  fields.className = "field";
  const legend = document.createElement("legend");
  legend.textContent = label;
  fields.append(legend);
  return fields;
}

function detailStatus(parent, id, options) {
  const label = document.createElement("label");
  label.htmlFor = id;
  label.textContent = "资料状态";
  const control = document.createElement("select");
  control.id = id;
  setOptions(control, options, options[0][0]);
  parent.append(label, control);
  return control;
}

const detailFactLabels = {
  price: [["amount", "合成价格（PHP）"]],
  dimensions: [["width", "宽（cm）"], ["depth", "深（cm）"], ["height", "高（cm）"]]
};

function makeDetailModule(module, index, allowSizeNA) {
  const base = "detail-" + module.id + "-";
  const fields = detailGroup(String(index + 1).padStart(2, "0") + " " + module.label);
  const supported = !module.image_required;
  const statusOptions = supported ? [["unknown", "待核"], ["provided", "有资料"]] : [["provided", "有资料（必填）"]];
  if (allowSizeNA) statusOptions.push(["not_applicable", "不适用（需来源）"]);
  const state = detailStatus(fields, base + "status", statusOptions);
  const provided = document.createElement("fieldset");
  const notApplicable = document.createElement("fieldset");
  if (allowSizeNA) detailField(notApplicable, base + "na_ref", "不适用依据编号", "ref");
  if (module.fact) {
    for (const [key, label] of detailFactLabels[module.fact]) {
      detailField(provided, base + key, label, "decimal");
    }
  } else {
    detailField(provided, base + "title", "标题", "copy", false);
    detailField(provided, base + "body", "正文", "copy", false);
  }
  detailField(provided, base + "fact_ref", "事实来源编号", "ref");
  if (module.fact !== "price") {
    detailField(provided, base + "image", "本机图片" + (module.image_required ? "" : "（选填）"), "file", module.image_required);
    detailField(provided, base + "image_ref", "图片来源编号" + (module.image_required ? "" : "（与图片同时填写）"), "ref", module.image_required);
  }
  fields.append(provided);
  if (allowSizeNA) fields.append(notApplicable);
  const update = () => {
    provided.hidden = provided.disabled = state.value !== "provided";
    notApplicable.hidden = notApplicable.disabled = state.value !== "not_applicable";
  };
  state.addEventListener("change", update);
  update();
  return fields;
}

function updateLongDetailControls(active, busy) {
  const form = el("long-detail-input");
  form.hidden = !active;
  form.disabled = !active || busy;
  if (!active) return;
  const site = el("role-site").value;
  if (form.dataset.site === site) return;
  const config = context.session.long_detail;
  form.dataset.site = site;
  const content = el("long-detail-fields");
  content.replaceChildren();
  detailField(content, "detail-product", "合成商品编号", "ref");
  const hint = document.createElement("small");
  hint.textContent = "请上传本机 PNG 或 JPEG，每张最多 " + config.max_file_bytes / mebibyte +
    " MiB。可选模块没有资料时保留待核。文案留空时保存为待提炼。";
  content.append(hint);
  if (site === "PH") {
    const description = detailGroup("独立英文商品描述（选填）");
    detailField(description, "detail-description", "英文描述（至少 30 词）", "copy", false);
    detailField(description, "detail-description-ref", "描述来源编号", "ref", false);
    content.append(description);
  }
  content.append(...config.sites[site].map((module, index) => makeDetailModule(module, index,
    site === "PH" && module.id === "size_choice")));
}

function readLongDetail(data, files) {
  const config = context.session.long_detail;
  const ph = data.site === "PH";
  const reading = id => el(id).value.trim();
  data.scope = "synthetic_offline";
  data.product_id = reading("detail-product");
  if (ph) {
    Object.assign(data, {locale: "en-PH", currency: "PHP"});
    const text = el("detail-description").value;
    const source_ref = reading("detail-description-ref");
    if (Boolean(text.trim()) !== Boolean(source_ref)) throw new Error("英文描述和描述来源编号须同时填写。");
    if (text.trim()) data.product_description = {text, source_ref};
  }
  data.modules = config.sites[data.site].map((module) => {
    const prefix = "detail-" + module.id + "-";
    const status = reading(prefix + "status");
    const row = {module: module.id};
    if (module.fact) {
      const values = status === "unknown" ? {} : Object.fromEntries(
        detailFactLabels[module.fact].map(([key]) => [key, reading(prefix + key)]));
      data[module.fact] = status === "unknown" ? {status} : {status, ...values, source_ref: reading(prefix + "fact_ref")};
      if (module.fact === "dimensions" && status === "provided") data.dimensions.unit = "cm";
    } else {
      row.status = status;
      if (status === "not_applicable") row.fact_ref = reading(prefix + "na_ref");
      if (status === "provided") {
        row.title = el(prefix + "title").value;
        row.body = el(prefix + "body").value;
        row.fact_ref = reading(prefix + "fact_ref");
      }
    }
    if (status === "provided" && module.fact !== "price") {
      const file = el(prefix + "image").files[0];
      const ref = reading(prefix + "image_ref");
      if (Boolean(file) !== Boolean(ref)) throw new Error(module.label + "的图片与图片来源编号须同时填写。");
      if (file) {
        if (!file.size || file.size > config.max_file_bytes || !/\.(png|jpe?g)$/i.test(file.name)) {
          throw new Error(module.label + "需要符合大小要求的 PNG 或 JPEG。");
        }
        row.image_ref = ref;
        files.push(file);
      }
    }
    return row;
  });
}


function roleMediaLimits(tool) {
  if (!Number.isSafeInteger(tool?.max_media_files) || tool.max_media_files < 1) return null;
  const total = tool.max_media_bytes;
  return {
    count: tool.max_media_files,
    bytes: Number.isSafeInteger(total) && total > 0 ? total : defaultRoleMediaBytes,
    required: tool.media_required !== false
  };
}

const roleDrafts = new Map();
let roleDraftKey = "";
let roleExampleUndo = null;

function setInputFiles(input, files) {
  if (!files.length) {
    input.value = "";
    return true;
  }
  try {
    const transfer = new DataTransfer();
    for (const file of files) transfer.items.add(file);
    input.files = transfer.files;
    return input.files.length === files.length;
  } catch {
    input.value = "";
    return false;
  }
}

function restoreRoleDraft(key) {
  if (roleDraftKey === key) return;
  reviseWorkflowForm("role");
  const input = el("role-input");
  const media = el("role-media");
  if (roleDraftKey) roleDrafts.set(roleDraftKey, {text:input.value, files:[...media.files], undo:roleExampleUndo});
  const draft = roleDrafts.get(key);
  input.value = draft?.text || "";
  roleExampleUndo = draft?.undo || null;
  roleDraftKey = key;
  input.removeAttribute("aria-invalid");
  notice("role-form-status", setInputFiles(media, draft?.files || []) ? "" : "任务文字已恢复，请重新选择该工具的素材。");
}

function updateRoleControls() {
  const tools = availableRoleTools();
  const select = el("role-tool");
  setOptions(select, tools.map((tool) => [tool.id, tool.label]), select.value || tools[0]?.id);
  if (!select.value && tools.length) select.value = tools[0].id;
  const tool = selectedRoleTool();
  restoreRoleDraft(tool ? el("role-site").value + "/" + tool.id : "");
  const busy = ownsWorkflowSubmission("role");
  select.disabled = !tool || busy;
  el("role-site").disabled = busy;
  const isMainImage = tool?.id === mainImageTool.id;
  const isLongDetail = tool?.id === longDetailTool.id;
  el("role-input-field").hidden = !tool || isMainImage || isLongDetail;
  el("role-input").disabled = el("role-input-field").hidden || busy;
  updateRoleFields(tool, busy);
  updateMainImageControls(isMainImage, busy);
  updateLongDetailControls(isLongDetail, busy);
  el("role-description").textContent = tool?.description ||
    (tool ? "" : context.session ? "此站点暂未开放岗位工具。" : "正在读取可用工具。");
  const scope = el("role-scope");
  const scopeText = customerModelWorkspace() && typeof tool?.customer_execution_scope === "string"
    ? tool.customer_execution_scope : tool?.execution_scope;
  scope.textContent = typeof scopeText === "string" ? scopeText : "";
  scope.hidden = !scope.textContent;
  el("role-example").hidden = !roleExample(tool);
  el("role-example").disabled = busy;
  el("role-example").textContent = roleExampleUndo ? "撤回示例" : "填入示例";
  el("role-submit").disabled = !tool || Boolean(workflows.role.pending);
  const media = el("role-media");
  const mediaLimits = roleMediaLimits(tool);
  el("role-media-field").hidden = !mediaLimits;
  media.disabled = !mediaLimits || busy;
  media.setAttribute("aria-required", String(Boolean(mediaLimits?.required)));
  el("role-media-limit").textContent = mediaLimits ?
    `${mediaLimits.required ? "请选择" : "可选择"}最多 ${mediaLimits.count} 个 MP4，合计不超过 ${mediaLimits.bytes / mebibyte} MiB。文件名以英文字母或数字开头，仅用英文字母、数字、下划线或连字符。` : "";
}

function updateTranscriptionControls() {
  const config = context.session?.transcription;
  const enabled = Number.isSafeInteger(config?.max_upload_bytes) && config.max_upload_bytes > 0 &&
    Object.keys(config.languages || {}).length > 0;
  const language = el("transcription-language");
  setOptions(language, enabled ? Object.entries(config.languages) : [], language.value || undefined);
  language.disabled = !enabled;
  el("transcription-media").disabled = !enabled;
  el("transcription-submit").disabled = !enabled || Boolean(workflows.transcription.pending);
  el("transcription-limit").textContent = enabled
    ? "支持 WAV、MP4、MOV 和 M4A，最大 " + config.max_upload_bytes / (1024 * 1024) + " MiB，音轨最长 5 分钟。仅在本机处理。"
    : context.session ? "本机转写入口暂不可用。" : "正在读取本机配置。";
}

function renderWorkflowTask(page, task) {
  const panel = el(page + "-result");
  if (!task) {
    const empty = document.createElement("p");
    empty.className = "muted";
    empty.textContent = page === "transcription" ? "选择本地素材后开始转写。" : "提交任务材料后可在这里查看结果。";
    panel.replaceChildren(empty);
    return;
  }
  const summary = document.createElement("div");
  summary.className = "task-summary";
  summary.setAttribute("aria-live", "polite");
  const title = document.createElement("strong");
  title.textContent = task.title || viewLabels[page];
  const status = document.createElement("span");
  status.className = "workflow-state";
  status.textContent = [sites[task.site] || task.site, taskStatus(task)].filter(Boolean).join(" · ");
  summary.append(title, status);
  if (["warehouse-listing-stock-record", "shop-listing-stock-intake"].includes(task.source?.tool_id)
      && task.status === "ready") {
    const stock = task.result;
    const notice = document.createElement("p");
    notice.textContent = stock.stock_reason + "。可售净量：" + (stock.available_units ?? "未知") + "。";
    const receipt = document.createElement("p");
    receipt.textContent = "仓位 " + stock.warehouse_id + " · SKU " + stock.sku_id + " · 第 " + stock.revision + " 版";
    const provenance = document.createElement("p");
    provenance.textContent = stock.upstream.warehouse
      ? "仓库任务 " + stock.upstream.warehouse.task_id + "。"
        + (stock.listing_draft ? "本机上架草稿已就绪。" : "已拦截本机上架草稿。")
      : "仓库任务 " + task.id + "，可交给商城收件。";
    summary.append(notice, receipt, provenance);
  }


  if (task.source?.tool_id === "ad-competitor-channel-intake" && task.status === "ready") {
    const result = task.result;
    const header = document.createElement("p");
    header.textContent = result.decision + " 素材商业使用权待核，因果未核验。";
    const list = document.createElement("ul");
    const labels = {product_card: "商品卡", shoppable_video: "挂链短视频", live: "直播"};
    for (const [name, channel] of Object.entries(result.channels)) {
      const line = document.createElement("li");
      const rate = channel.ratios.click_through;
      const value = rate ? rate.numerator + "/" + rate.denominator :
        channel.issues.clicks ? "未知（点击与曝光口径需核对）" : "未知（无可用分母）";
      line.textContent = labels[name] + "点击率 " + value + "。来源 " +
        (channel.source_refs.join("、") || "缺") + "。";
      list.append(line);
    }
    summary.append(header, list);
  }


  if (task.source?.tool_id === "ph-ad-certification-evidence-intake" && task.status === "ready") {
    const result = task.result;
    const status = document.createElement("p");
    status.textContent = result.summary + " 真实认证、试投和上架仍待授权。";
    const scope = document.createElement("p");
    scope.textContent = "PH · " + result.category + " · " + result.holder_id + " · " +
      result.sku_id + " v" + result.sku_revision;
    const provenance = document.createElement("p");
    provenance.textContent = "选品任务 " + result.upstream.certification.task_id;
    summary.append(status, scope, provenance);
  }
  if (task.source?.tool_id === "ph-live-controller-risk-intake" && task.status === "ready") {
    const result = task.result;
    const status = document.createElement("p");
    status.textContent = result.summary + " 真实价格、语义和签收均待核。";
    const source = document.createElement("p");
    source.textContent = "菲律宾直播任务 " + result.upstream.recording.task_id + " · " +
      result.source_identity.start_seconds + "–" + result.source_identity.end_seconds + " 秒";
    const cues = document.createElement("p");
    cues.textContent = "原保留提示 " + result.original_cue_summary
      .filter(cue => cue.action === "keep").map(cue => cue.id).join("、") + "。";
    summary.append(status, source, cues);
  }
  if (task.source?.tool_id === M1C_SCREEN_TOOL && task.site === "PH" && task.status === "ready") {
    summary.append(m1ChoicePanel(task.id));
  }
  if (task.source?.tool_id === longDetailTool.id) {
    const number = document.createElement("p");
    number.className = "muted";
    number.textContent = "任务编号 " + task.id;
    summary.append(number);
  }
  if (task.message) {
    const message = document.createElement("p");
    message.textContent = task.message;
    summary.append(message);
  }
  panel.replaceChildren(summary);
  const labels = {
    json: "下载 JSON", text: "下载文本", srt: "下载 SRT 字幕", video: "下载 MP4",
    report: "下载报告", receipt: "下载回执", timeline: "下载时间线", input: "下载输入记录", contact: "下载抽帧总览"
  };
  const download = document.createElement("div");
  download.className = "workflow-actions";
  const artworkFiles = {
    "cn-director-version-delivery": [["director_bundle", "下载多版本交付包", "director-versions.zip"]],
    "cn-shop-poster-version-receive": [["bundle", "下载海报源档包", "poster-source.zip"]],
    "ph-shop-poster-archive-takeout": [["bundle", "下载海报源档包", "poster-source.zip"]],
    "main-image-set": [["preview", "下载主图总览", "main-images-preview.png"], ["bundle", "下载主图源档包", "main-images.zip"]],
    "long-product-detail": [["preview", "下载商详预览", "long-detail-preview.png"], ["detail_bundle", "下载长商详源档包", "long-detail.zip"]],
  }[task.source?.tool_id];
  if (artworkFiles || ["director-media-visual-intake", "visual-video-cover", "visual-surface-render",
       "shop-visual-receive", "campaign-visual-receive", "live-visual-receive", "ph-competitor-reviewed-evidence", "visual-poster-version-delivery"].includes(task.source?.tool_id)) {
    const bundleName = {"visual-video-cover":"video-cover-source.zip",
      "director-media-visual-intake":"director-media-bundle.zip", "visual-poster-version-delivery":"poster-source.zip"}[task.source.tool_id] ?? "visual-surface.zip";
    const files = artworkFiles ?? (task.source.tool_id === "ph-competitor-reviewed-evidence"
      ? [["evidence_bundle", "下载图文与词云证据", "ph-reviewed-evidence.zip"]]
      :
      task.source.tool_id === "visual-poster-version-delivery"
      ? [["bundle", "下载海报源档包", bundleName]]
      : [["preview", "下载 PNG 封面", "video-cover.png"], ["bundle", "下载本机交付包", bundleName]]);
    const combinedFiles = task.source.tool_id === "cn-shop-poster-version-receive" ? [
      ["mall_main_bundle", "下载同版主图文件", "main-images.zip"],
      ["mall_detail_bundle", "下载同版商详文件", "product-detail.zip"],
      ["mall_combined_receipt", "下载组合收件回执", "combined-receipt.json"],
    ] : [];
    for (const [kind, label, filename] of [...files, ...combinedFiles]) {
      const path = localFile(task.artifacts?.[kind], true);
      if (!path || !path.startsWith("/api/tasks/" + task.id + "/files/")) continue;
      const link = document.createElement("a");
      link.className = "button outline";
      link.href = path;
      link.textContent = label;
      link.addEventListener("click", async event => {
        event.preventDefault();
        if (link.getAttribute("aria-disabled") === "true") return;
        link.setAttribute("aria-disabled", "true");
        const statusId = page === "role" ? "role-download-status" : page + "-form-status";
        const report = (message, error) => {
          if (context.page === page && workflows[page].task?.id === task.id) notice(statusId, message, error);
        };
        report("正在检查并准备本机文件…");
        try {
          const response = await fetch(localFile(task.artifacts[kind]), {cache: "no-store"});
          if (response.status !== 200) throw new Error("Local artifact unavailable");
          const content = await response.blob();
          if (!content.size) throw new Error("Empty local artifact");
          const objectUrl = URL.createObjectURL(content);
          const save = document.createElement("a");
          save.href = objectUrl;
          save.download = filename;
          document.body.append(save);
          save.click();
          save.remove();
          setTimeout(() => URL.revokeObjectURL(objectUrl), 5000);
          report("文件已交给浏览器下载。");
        } catch {
          report("未能取到此文件。可从当前任务重新下载。", true);
        } finally {
          link.removeAttribute("aria-disabled");
        }
      });
      download.append(link);
    }
  }
  if (["cn-shop-image-review", "ph-shop-image-review"].includes(task.source?.tool_id)) {
    const preview = localFile(task.artifacts?.preview, false);
    if (preview === "/api/tasks/" + task.id + "/files/preview") {
      const link = document.createElement("a");
      link.className = "button outline";
      link.href = preview;
      link.target = "_blank";
      link.rel = "noopener";
      link.textContent = "查看已绑定原图";
      download.append(link);
    }
  }
  for (const [name, label] of Object.entries(labels)) {
    const path = localFile(task.artifacts?.[name], true);
    if (!path || !path.startsWith("/api/tasks/" + encodeURIComponent(task.id) + "/files/")) continue;
    const link = document.createElement("a");
    link.className = "button outline";
    link.href = path;
    link.textContent = label;
    download.append(link);
  }
  if (download.childElementCount) panel.append(download);
  if (["teardown-listening-review-import", "live-listening-review-receive",
       "live-risk-context-rehearsal"].includes(task.source?.tool_id)) {
    renderLiveListening(panel, task.result);
  }
  const archiveKinds = [["mall_front_original", "商城收件原图"], ["mall_detail_original", "商城收件整页"]];
  if (archiveKinds.every(([kind]) => task.artifacts?.[kind] === "/api/tasks/" + task.id + "/files/" + kind)) {
    const receipt = localFile(task.artifacts.mall_visual_receipt, true);
    const product = task.result.visual_delivery.listing;
    const archive = document.createElement("details");
    archive.className = "mall-visual-archive";
    const title = document.createElement("summary");
    title.textContent = "查看商城已收同版原图";
    archive.append(title);
    const limits = document.createElement("p");
    limits.textContent = "SKU " + product.sku_id + " · v" + product.version + " · 合成归档。实物事实、资格和发布授权仍待核。";
    archive.append(limits);
    if (receipt) {
      const link = document.createElement("a");
      link.href = receipt;
      link.textContent = "下载原图与版式回执";
      archive.append(link);
    }
    for (const [kind, label] of archiveKinds) {
      const figure = document.createElement("figure");
      figure.style.margin = "1rem 0";
      const image = document.createElement("img");
      image.alt = label;
      image.className = "mall-visual-image";
      image.style.display = "block";
      image.style.maxWidth = "100%";
      image.style.height = "auto";
      const caption = document.createElement("figcaption");
      caption.textContent = label + " · 原图底部";
      figure.append(image, caption);
      archive.append(figure);
      archive.addEventListener("toggle", () => {
        if (archive.open && !image.hasAttribute("src")) image.src = task.artifacts[kind];
      });
    }
    panel.append(archive);
  }
  if (page === "transcription" && Array.isArray(task.result?.segments)) {
    const previewText = task.result.segments.filter((segment) => typeof segment?.text === "string")
      .map((segment) => segment.text.trim()).filter(Boolean).join("\n");
    if (previewText) {
      const preview = document.createElement("pre");
      preview.className = "transcript-preview";
      preview.setAttribute("aria-label", "转写文本预览");
      preview.textContent = previewText.length > 20000
        ? previewText.slice(0, 20000) + "\n…请下载完整文本。" : previewText;
      panel.append(preview);
    }
  }
  if (task.result !== null && typeof task.result === "object") {
    const details = document.createElement("details");
    const heading = document.createElement("summary");
    heading.textContent = "查看结果详情";
    const contents = document.createElement("pre");
    const formatted = JSON.stringify(task.result, null, 2);
    contents.textContent = formatted.length > 20000 ? formatted.slice(0, 20000) + "\n…请下载完整结果。" : formatted;
    details.append(heading, contents);
    panel.append(details);
  }
}

function showWorkflowTask(page, task) {
  const state = workflows[page];
  const changed = JSON.stringify(state.task) !== JSON.stringify(task);
  clearTimeout(state.poll);
  state.task = task;
  state.failures = 0;
  storeTask(task);
  if (context.page === "tasks") renderTaskList();
  if (changed) renderWorkflowTask(page, task);
  pollWorkflow(page, task.id);
}

function pollWorkflow(page, id) {
  const state = workflows[page];
  if (state.task?.id !== id || !activeStates.has(state.task.status)) return;
  state.poll = setTimeout(async () => {
    try {
      const body = await request("/api/tasks/" + encodeURIComponent(id));
      if (state.task?.id !== id) return;
      if (body.task?.id !== id || pageForTask(body.task) !== page) throw new Error("未能读取当前任务。");
      showWorkflowTask(page, body.task);
    } catch (error) {
      if (state.task?.id !== id) return;
      if (++state.failures <= 3) pollWorkflow(page, id);
      else notice(page + "-form-status", error.message + " 可在任务记录中重新查看状态。", true);
    }
  }, 800);
}

function readMedia(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => typeof reader.result === "string" && reader.result.startsWith("data:")
      ? resolve(reader.result) : reject(new Error("无法读取该媒体文件。"));
    reader.onerror = () => reject(new Error("无法读取该媒体文件。"));
    reader.readAsDataURL(file);
  });
}

function ownsWorkflowSubmission(page) {
  const state = workflows[page];
  const pending = state.pending;
  return Boolean(pending && context.page === page && context.navigation === pending.navigation &&
    state.task?.id === pending.taskId && state.formRevision === pending.formRevision);
}

function clearWorkflowProgress(page) {
  const pending = workflows[page]?.pending;
  if (pending?.progress && el(page + "-form-status").textContent === pending.progress) notice(page + "-form-status");
}

function reviseWorkflowForm(page) {
  workflows[page].formRevision += 1;
  clearWorkflowProgress(page);
}

async function submitWorkflow(event, page) {
  event.preventDefault();
  const state = workflows[page];
  if (state.pending || !context.session || context.page !== page) return;
  const status = page + "-form-status";
  const site = el(page + "-site").value;
  const data = { site };
  let files = [];
  const tool = page === "role" ? selectedRoleTool() : null;
  const isMainImage = tool?.id === mainImageTool.id;
  const isLongDetail = tool?.id === longDetailTool.id;
  let endpoint = "/api/tasks/" + page;
  if (isMainImage) {
    endpoint = "/api/tasks/main-images";
    const config = context.session.main_images;
    data.scope = "synthetic_offline";
    data.product_id = el("main-image-product").value;
    const extraEdge = el("main-image-extra-edge");
    const extraRef = el("main-image-extra-ref");
    if (extraEdge.value || extraRef.value) {
      if (!extraEdge.value || !extraRef.value) {
        notice(status, "附加方图需要同时填写边长与规格来源编号。", true);
        return;
      }
      data.additional_output = {edge: extraEdge.valueAsNumber, spec_ref: extraRef.value};
    }
    data.cards = config.slots.map((slot) => {
      const prefix = "main-image-" + slot + "-";
      files.push(el(prefix + "image").files[0]);
      return { slot, title: el(prefix + "title").value, subtitle: el(prefix + "subtitle").value,
        source_ref: el(prefix + "source_ref").value };
    });
    if (files.some((file) => !file?.size || file.size > config.max_file_bytes || !/\.(png|jpe?g)$/i.test(file.name))) {
      notice(status, "请为每个槽位选择符合大小要求的 PNG 或 JPEG。", true);
      return;
    }
    if (site === "PH") {
      Object.assign(data, {locale: "en-PH", currency: "PHP", price: {status: "unknown"}, dimensions: {status: "unknown"}});
    }
  } else if (isLongDetail) {
    endpoint = "/api/tasks/long-detail";
    try { readLongDetail(data, files); }
    catch (error) { notice(status, error.message, true); return; }
  } else if (page === "transcription") {
    const configuration = context.session.transcription;
    if (!configuration) return;
    data.language = el("transcription-language").value;
    const file = el("transcription-media").files[0];
    if (!file || !file.size || file.size > configuration.max_upload_bytes || !/\.(wav|mp4|mov|m4a)$/i.test(file.name)) {
      notice(status, "请选择符合格式和大小要求的非空媒体文件。", true);
      return;
    }
    files = [file];
  } else {
    if (!tool) return;
    data.tool_id = tool.id;
    try { data.input = JSON.parse(el("role-input").value); }
    catch {
      notice(status, "任务材料有 JSON 格式错误，请检查引号、逗号和括号。", true);
      flagRoleInput();
      return;
    }
    if (!data.input || typeof data.input !== "object" || Array.isArray(data.input)) {
      notice(status, "任务材料须为 JSON 对象，例如 { \"商品\": \"示例\" }。", true);
      flagRoleInput();
      return;
    }
    const mediaLimits = roleMediaLimits(tool);
    if (mediaLimits) {
      files = Array.from(el("role-media").files);
      if (mediaLimits.required && files.length === 0) {
        notice(status, "请先选择本地 MP4 素材。", true);
        return;
      }
      if (files.length > mediaLimits.count || files.reduce((size, file) => size + file.size, 0) > mediaLimits.bytes) {
        notice(status, `最多选择 ${mediaLimits.count} 个 MP4，合计不超过 ${mediaLimits.bytes / mebibyte} MiB。`, true);
        return;
      }
      const names = new Set(files.map((file) => file.name.toLowerCase()));
      if (names.size !== files.length || files.some((file) => !file.size || !roleVideoFilename.test(file.name))) {
        notice(status, "请选择非空且文件名互不重复的 MP4。文件名须符合素材要求。", true);
        return;
      }
    }
  }
  const signature = JSON.stringify(data);
  const retryFailedTask = state.task?.id && state.task.id === state.submission?.taskId &&
    ["failed", "interrupted"].includes(state.task.status);
  const previousFiles = state.submission?.files;
  const sameFiles = previousFiles?.length === files.length && files.every((file, index) => file === previousFiles[index]);
  if (retryFailedTask || state.submission?.signature !== signature || !sameFiles) {
    state.submission = { signature, files, id: requestId() };
  }
  const submission = state.submission;
  data.request_id = submission.id;
  const pending = {navigation: context.navigation, taskId: state.task?.id, formRevision: state.formRevision};
  state.pending = pending;
  const progress = (message) => {
    if (!ownsWorkflowSubmission(page)) return;
    pending.progress = message;
    notice(status, message);
  };
  const update = page === "transcription" ? updateTranscriptionControls : updateRoleControls;
  update();
  try {
    if (files.length) {
      const media = [];
      for (const [index, file] of files.entries()) {
        progress(`正在读取本机素材（${index + 1}/${files.length}）。`);
        media.push({ name: file.name, data: await readMedia(file) });
      }
      if (isMainImage) {
        data.cards.forEach((card, index) => { card.image = media[index]; });
      } else if (isLongDetail) {
        data.modules.filter((module) => module.image_ref).forEach((module, index) => { module.image = media[index]; });
      } else {
        data.media = page === "transcription" ? media[0] : media;
      }
    }
    progress("正在提交任务。");
    const {task} = await request(endpoint, data);
    if (!task?.id || pageForTask(task) !== page) throw new Error("未收到有效任务回执，请查看任务记录。");
    submission.taskId = task.id;
    if (ownsWorkflowSubmission(page)) {
      notice(status);
      showWorkflowTask(page, task);
    } else {
      storeTask(task);
      if (context.page === "tasks") renderTaskList();
      document.dispatchEvent(new Event("dt-tasks"));
    }
  } catch (error) {
    if (ownsWorkflowSubmission(page)) notice(status, error.message, true);
  } finally {
    state.pending = null;
    update();
  }
}

function editClose() {
  context.isEditing = false;
  el("edit-form").hidden = true;
  el("edit-toggle").setAttribute("aria-expanded", "false");
}

function editAvailable() {
  return Boolean(currentVersion()?.selected_elements?.length && context.version === latestVersion() &&
    !activeStates.has(context.task?.status));
}

function showCustomerAgent(task) {
  const panel = el("poster-agent-panel");
  panel.hidden = customerModelWorkspace() || !context.session?.poster_agent_fixture || !task?.copy_intake || task.site !== "CN";
  if (panel.hidden) return;
  const states = { starting: "正在启动本机客户会话", drafting: "等待模拟模型选择工具",
    waiting_for_review: "卖点已回给会话，请在本机完成排版审校", receiving: "同一会话正在调用商城收件",
    completed: "本机模拟工具回合已完成", blocked: "本机模拟未通过" };
  el("poster-agent-start").hidden = Boolean(task.agent_session) || task.status !== "awaiting_selling_points";
  el("poster-agent-status").textContent = task.agent_session
    ? states[task.agent_session.state] || ""
    : "隔离测试。使用模拟模型和本机卖点、商城收件工具。";
}
async function startCustomerAgent() {
  const task = context.task;
  const button = el("poster-agent-start");
  if (!task || button.hidden || button.disabled) return;
  button.disabled = true;
  try {
    const endpoint = "/api/tasks/" + encodeURIComponent(task.id);
    const response = await request(endpoint + "/agent-session", {});
    if (context.task?.id !== task.id) return;
    adoptTask(response.task);
    const then = Date.now() + 170000;
    async function refresh() {
      if (context.task?.id !== task.id || Date.now() > then) return;
      try {
        const {task: latest} = await request(endpoint);
        if (context.task?.id !== task.id) return;
        if (latest.status !== context.task.status ||
            latest.agent_session?.state !== context.task.agent_session?.state) adoptTask(latest);
        if (!["completed", "blocked"].includes(latest.agent_session?.state)) setTimeout(refresh, 600);
      } catch {
        setTimeout(refresh, 850);
      }
    }
    setTimeout(refresh, 300);
  } catch(error) {
    el("poster-agent-status").textContent = error.message;
  } finally {
    button.disabled = false;
  }
}

const detailQuestions = {
  fit: {
    question: "谁能用？能用在哪儿？",
    example: "适合 6 岁以上，或适用于某个型号。如有限制，请写清楚。",
  },
  quality: {
    question: "用什么做的？哪里有特点？",
    example: "外壳是 ABS，边角有软胶。只写自己确认的内容。",
  },
  spec: {
    question: "多大？一盒有几个？",
    example: "长 20 厘米，一盒 2 个。按这件商品实际的单位和数量填写。",
  },
  use: {
    question: "怎么用？",
    example: "打开后扣在支架上。",
  },
};

function detailErrorText(error) {
  const byMessage = {
    detail_fact_too_long: "有一项写得太长，请改成一句短话，保留关键的数字、单位或限制，再保存。",
    detail_fact_rejected: "有一项文字无法保存。请只写一句你确认的信息，去掉换行，再保存。",
    detail_no_prior_evidence: "这一项还没有保存过照片，请选择商品原图或另选一张照片。",
    detail_asset_missing: "有一张已选的照片没找到，请重新选择那张照片再保存。",
    detail_asset_changed: "有一张已选的照片已变化，请重新选择那张照片再保存。",
    detail_asset_path_changed: "有一张已选的照片没有读到，请重新选择再保存。",
    detail_asset_binding_invalid: "有一张已选照片无法核对，请重新选择再保存。",
    detail_image_input_shape: "补充照片没读到。请选择不超过 4 MiB 的 PNG 或 JPG 照片。",
    detail_input_shape: "商品详情页的表单没有读全。请在同一任务重新打开「补充商品信息」再保存。",
    detail_wrong_task: "这个任务没有可补充的商品详情页。请从任务记录打开原任务。",
    "商详证据转换为本机 PNG 后合计须不超过 16 MiB。请缩小尺寸再传。":
      "这几张照片处理后合计超过 16 MiB。请缩小补充照片的尺寸再保存。",
  };
  if (Object.hasOwn(byMessage, error.message)) return byMessage[error.message];
  const byCode = {
    invalid_image: "有一张图没读到。请检查商品原图和补充照片，使用不超过 4 MiB 的 PNG 或 JPG。",
    invalid_payload: "这次没能保存。请检查每张照片不超过 4 MiB，或缩小补充照片后再试。",
    detail_edition_not_available: "此时不能修改。请在任务记录打开这份任务，等正在进行的操作结束后再试。",
    invalid_detail_evidence: "商品信息没能保存。请检查回答和照片，再试一次。",
    visual_material_missing: "制作商品详情页前，还需要补充页面列出的文字或照片。",
    wrong_detail_payload: "没有读到完整的商品信息表单，请重新打开再保存。",
    visual_evidence_scope: "要一起做详情页，请选择抖音中国，上传商品原图，填商品编号，并留空已确认的海报文案。",
    foreground_origin_required: "请在本机工作台打开原任务后再试。",
  };
  return Object.hasOwn(byCode, error.code) ? byCode[error.code] : (error.message || "这次没能保存，请再试一次。");
}

function detailTaskMessage(message = "") {
  const visible = {
    "已保存本机任务。请补齐下方标出的事实和图片。": "任务已保存。制作商品详情页前，请补充下方列出的文字或照片。",
    "商详资料已在本机保存。": "商品信息已保存。",
  };
  return Object.hasOwn(visible, message) ? visible[message] : message;
}

function detailFields(container, fields = {}) {
  for (const [key, item] of Object.entries(detailQuestions)) {
    const saved = fields[key];
    const prefix = container.id + "-" + key;
    const field = document.createElement("fieldset");
    field.innerHTML = `
      <legend>${item.question}</legend>
      <label for="${prefix}-fact">你的回答</label>
      <small id="${prefix}-example">示例（只供参考） ${item.example}</small>
      <textarea id="${prefix}-fact" rows="2" maxlength="160" aria-describedby="${prefix}-example"></textarea>
      <label for="${prefix}-source">哪张照片能说明这一项？</label>
      <select id="${prefix}-source">
        <option value="">晚点选照片</option>
        <option value="original">用这件商品的原图</option>
        <option value="evidence">另选一张照片</option>
      </select>
      <label for="${prefix}-image" hidden>选择新照片（PNG 或 JPG，不超过 4 MiB）</label>
      <input id="${prefix}-image" type="file" accept="image/png,image/jpeg,.png,.jpg,.jpeg" hidden>`;
    const select = field.querySelector("select");
    if (saved?.image_kind) {
      const label = saved.image_kind === "original" ? "保留已选的商品原图" : "保留已经选好的照片";
      select.prepend(new Option(label, "keep", true, true));
    }
    field.querySelector("textarea").value = typeof saved?.fact === "string" ? saved.fact : "";
    const image = field.querySelector('input[type="file"]');
    select.addEventListener("change", () => {
      const visible = select.value === "evidence";
      image.hidden = !visible;
      image.previousElementSibling.hidden = !visible;
    });
    container.append(field);
  }
}

function detailMissingText(missing) {
  const grouped = new Map();
  for (const {field, reason} of missing) {
    const question = detailQuestions[field]?.question;
    if (!question || !["fact", "image"].includes(reason)) continue;
    if (!grouped.has(question)) grouped.set(question, []);
    grouped.get(question).push(reason === "fact" ? "回答" : "照片");
  }
  return [...grouped].map(([question, needs]) => "「" + question + "」还缺" + needs.join("和")).join("。");
}

function collectDetailEvidence(container, hasOriginal) {
  const detail = {};
  const missing = [];
  for (const [key, item] of Object.entries(detailQuestions)) {
    const prefix = container.id + "-" + key;
    const fact = el(prefix + "-fact").value.trim();
    const source = el(prefix + "-source").value;
    const file = source === "evidence" && el(prefix + "-image").files[0];
    const image = source === "keep" || (source === "original" && hasOriginal) ? source : file || null;
    if (file && (!file.size || file.size > 4 * 1024 * 1024 || !/\.(png|jpe?g)$/i.test(file.name))) {
      throw new Error("「" + item.question + "」的照片须为不超过 4 MiB 的 PNG 或 JPG。请重新选择。");
    }
    if (!fact) missing.push({field:key, reason:"fact"});
    if (!image) missing.push({field:key, reason:"image"});
    detail[key] = {fact, image};
  }
  return {detail, missing};
}

async function encodeDetailEvidence(detail) {
  for (const [key, entry] of Object.entries(detail)) {
    if (entry.image && typeof entry.image === "object") {
      try {
        entry.image = {name: entry.image.name, data: await fileData(entry.image)};
      } catch {
        throw new Error("「" + detailQuestions[key].question + "」的照片没读到。请重新选择。");
      }
    }
  }
  return detail;
}

function updateCombinedForm() {
  const checkbox = el("poster-combined-detail");
  checkbox.disabled = el("site").value !== "CN";
  if (checkbox.disabled) checkbox.checked = false;
  const checked = checkbox.checked;
  const container = el("poster-combined-fields");
  const message = el("poster-combined-missing");
  container.hidden = !checked;
  el("poster-combined-note").hidden = !checked;
  message.hidden = !checked;
  el("make-poster").textContent = checked ? "保存任务" : "生成海报";
  if (!checked) return;
  try {
    const {missing} = collectDetailEvidence(container, Boolean(el("product-file").files[0]));
    const fields = detailMissingText(missing);
    message.textContent = fields ? "可以先保存，做商品详情页之前再补。 " + fields + "。" :
      "已填完四项。请确认照片能说明对应的回答。";
  } catch (error) {
    message.textContent = error.message;
  }
}

function showTaskDetail(task) {
  const status = task?.token_plan_acceptance;
  const detail = status?.detail;
  const panel = el("poster-task-detail-edit");
  const message = el("poster-task-detail-summary");
  const requested = detail?.requested === true;
  const editable = requested && task.status === "awaiting_selling_points" &&
    (!task.agent_session || task.agent_session.state === "blocked") &&
    ["waiting_for_detail_evidence", "ready_for_customer", "blocked"].includes(status.state);
  panel.hidden = !editable;
  message.hidden = !editable;
  if (!editable) panel.open = false;
  if (!requested) return;
  const missing = detailMissingText(detail.missing || []);
  message.textContent = detail.ready === true ? "商品信息齐了，可以开始制作主图、海报和商品详情页。" :
    (missing ? "任务已保存。做商品详情页之前还需要补齐。 " + missing + "。" : "做商品详情页之前，请补充商品信息。");
  const fields = el("poster-task-detail-fields");
  const binding = task.id + ":" + JSON.stringify(detail.fields);
  if (editable && fields.dataset.binding !== binding) {
    if (fields.dataset.binding?.split(":")[0] !== task.id) panel.open = false;
    fields.replaceChildren();
    detailFields(fields, detail.fields);
    fields.dataset.binding = binding;
    notice("poster-task-detail-error");
  }
  el("poster-task-detail-save").disabled = Boolean(context.detailSaving || context.tokenPlanStarting);
}

async function saveTaskDetail(event) {
  event.preventDefault();
  const task = context.task;
  const panel = el("poster-task-detail-edit");
  if (!task || panel.hidden || context.detailSaving || context.tokenPlanStarting) return;
  context.detailSaving = task.id;
  const button = el("poster-task-detail-save");
  const status = "poster-task-detail-error";
  button.disabled = true;
  showTokenPlan(task);
  try {
    const {detail} = collectDetailEvidence(el("poster-task-detail-fields"), true);
    const body = await request("/api/tasks/" + encodeURIComponent(task.id) + "/detail-evidence",
      {detail: await encodeDetailEvidence(detail)});
    if (context.task?.id !== task.id) return;
    if (body.task?.id !== task.id) throw new Error("未能读取当前任务。");
    adoptTask(body.task);
    notice(status, "商品信息已保存。");
  } catch (error) {
    if (context.task?.id === task.id) notice(status, detailErrorText(error), true);
  } finally {
    context.detailSaving = null;
    showTokenPlan(context.task);
  }
}

function showTokenPlan(task) {
  const status = task?.token_plan_acceptance;
  const isPreview = context.session?.model_workspace_preview === true;
  const isCustomer = customerModelWorkspace();
  const isWorkspace = isPreview || isCustomer;
  if (isCustomer) el("poster-token-plan-start").textContent = "用此模型开始";
  el("poster-customer-consent-note").hidden = !isCustomer || !task;
  if (isPreview) el("poster-token-plan-start").textContent = "用所选模型开始本机预检";
  el("poster-token-plan-status").hidden = !task;
  showTaskDetail(task);
  if (window.DTWorkspace?.showOrdinaryVisualChain(task)) return;
  if (!status) {
    el("poster-token-plan-new-scope").hidden = true;
    el("poster-token-plan-old-notice").hidden = true;
    el("poster-token-plan-new-notice").hidden = true;
    el("poster-token-plan-receipt").hidden = true;
    el("poster-token-plan-launch").hidden = v2ModelWorkspace() || !task;
    el("poster-token-plan-start").disabled = Boolean(context.tokenPlanStarting || context.detailSaving);
    el("poster-token-plan-detail").textContent = task ? modelAccessReason(task) : "";
    return;
  }
  const isNewPoster = status.flow === "new_poster";
  const combined = isNewPoster && status.detail?.requested === true;
  el("poster-token-plan-new-scope").textContent = combined
    ? "用你确认的文字和已选照片，在本机制作海报、主图和商品详情页。完成后可到商城领取同版文件。"
    : "海报采用本机上传原图和本地排版，提供 720×880 PNG 及可编辑 PSD。";
  el("poster-token-plan-old-notice").hidden = isNewPoster;
  el("poster-token-plan-new-notice").hidden = !isNewPoster;
  el("poster-token-plan-new-scope").hidden = !isNewPoster;
  const evidence = {
    simulation: "当前已有本机模拟证据。",
    fixed_backend: "当前已有固定文案流程证据。",
    confirmed_copy: "当前已有人工确认的原稿。",
    local_task: "当前已有本机任务证据。",
  };
  const descriptions = {
    ready_for_customer: "可由本人发起已审稿件的模型工具回合核对。",
    starting: "正在等待本机确认。",
    drafting: "正在核对所选模型的工具调用及卖点 Skill 回传。",
    receiving: "正在核对商城 Agent 的同版收件及结果回传。",
    completed: "已审稿件的模型工具回合和商城同版收件已完成。此回执对应既有稿件的核对。",
    blocked: "本次点验未完成，请查看当前任务状态。",
    disabled: "打开连接入口可检查当前任务的开始条件。",
  };
  if (isNewPoster) {
    descriptions.ready_for_customer = "请本人确认发起新商品海报会话。";
    descriptions.drafting = "待模型选择卖点 Skill 和排版 Skill，并接收工具回传。";
    descriptions.waiting_for_review = "模型排版计划已保存。请核对原图、卖点和图层计划，再确认渲染。";
    descriptions.receiving = "正在本机渲染或等待商城 Agent 回传同版收件。";
    descriptions.completed = "本次会话及商城同版收件已完成。请检查新商品 PNG、PSD 和商城收件凭证。";
  }
  if (combined) {
    descriptions.ready_for_customer = "商品信息已齐，你可以开始制作海报、主图和商品详情页。";
    descriptions.waiting_for_detail_evidence = "";
    descriptions.drafting = "模型正在整理卖点，准备海报、主图和商品详情页。";
    descriptions.waiting_for_review = "排版计划已保存。请核对商品照片、详情页信息和文案，再确认出图。";
    descriptions.receiving = "正在把主图、海报和商品详情页交给商城。";
    descriptions.completed = "已完成。可从商城领取同版海报、主图和商品详情页。";
  }
  if (v2ModelWorkspace() && ["disabled", "ready_for_customer"].includes(status.state) && (!combined || status.detail.ready)) {
    descriptions[status.state] = "真实商品会话尚未启用。可在模型连接查看各用途的配置和验证状态。";
  }
  const hint = status.state === "disabled" || !Object.hasOwn(descriptions, status.state)
    ? evidence[status.evidence] || "" : "";
  let detail = descriptions[status.state] ?? descriptions.disabled;
  if (status.state === "completed" && ["local_model_simulation", "http_simulation"].includes(status.proof_scope)) {
    detail = "本机模型替身通过工具回合与同版取件。真人点验尚无结果。";
  } else if (status.state === "completed" && status.proof_scope === "foreground_provider_response") {
    detail += " 本次选定的语言模型已返回工具结果。请人工核对成品和同版收件。";
  } else if (blockedReasonCopy(status)) {
    detail = blockedReasonCopy(status);
  }
  el("poster-token-plan-detail").textContent = combined && status.state === "ready_for_customer" && !status.detail.ready ? "" : hint + detail;
  el("poster-token-plan-launch").hidden = v2ModelWorkspace() || isWorkspace && ["completed", "starting", "drafting", "waiting_for_review", "receiving"].includes(status.state);
  el("poster-token-plan-new-notice").hidden = isWorkspace || !isNewPoster || !canOpenModelForTask(status);
  el("poster-token-plan-old-notice").hidden = isWorkspace || isNewPoster || !canOpenModelForTask(status);
  el("poster-token-plan-start").disabled = Boolean(context.tokenPlanStarting || context.detailSaving);
  el("poster-token-plan-receipt").hidden = status.state !== "completed" ||
    !/^[0-9a-f]{32}$/.test(status.mall_task_id || "");
}

// The single blocked-reason copy map. showTokenPlan() above and showOrdinaryVisualChain() in
// workspace-design.js (customer mode) both read it through blockedReasonCopy(); do not copy these
// strings anywhere else (tests/workbench/verify-g6-workspace-design-reason.cjs checks this).
const BLOCKED_REASON_COPY = Object.freeze({
  foreground_session_closed: "本人关闭确认窗或等待确认超时。",
  desktop_required: "此 Windows 桌面无法显示本机确认窗。",
  provider_auth_rejected: "模型服务未通过本次凭据校验。",
  provider_limit: "本次会话触及所选服务的额度或限流。",
  provider_response_rejected: "所选模型接口未返回可用结果。",
  tool_binding_or_copy_mismatch: "模型选择的内容与已审稿件或任务版本不一致。",
  model_did_not_call_tool: "模型未调用本轮要求的受限工具。",
  local_tool_rejected: "本机工具拒绝执行或无法核验收件。",
  role_source_unreadable: "本机岗位资料无法读取，文案未生成。请重新解压安装包后用原任务重试。",
  copy_executor_rejected: "文案回执未通过校验，未进入排版。可确认当前配置后用原任务重试。",
  interrupted: "工作台已关闭，会话已终止。",
});

// Copy for a blocked task's own reason code, or "" when the task is not blocked or the code is
// unknown, so each caller keeps its own fallback text.
function blockedReasonCopy(status) {
  return status?.state === "blocked" && Object.hasOwn(BLOCKED_REASON_COPY, status.reason || "")
    ? BLOCKED_REASON_COPY[status.reason] : "";
}

function canOpenModelForTask(status) {
  return status?.can_start === true && (!status.detail?.requested || status.detail.ready === true)
    && ["ready_for_customer", "blocked"].includes(status.state);
}

function modelAccessReason(task) {
  if (!task) return "你可以先看可用的模型。要开始制作，先上传商品原图，填商品名、商品编号和你确认的短句后保存。做新海报时，把已确认文案留空。只做海报，新建时不用勾选商品详情页。";
  const status = task.token_plan_acceptance;
  if (status?.detail?.requested && !status.detail.ready) {
    const missing = detailMissingText(status.detail.missing || []);
    return (missing ? "你已选做商品详情页。开始制作前，" + missing + "。" : "你已选做商品详情页。开始制作前，请补充商品信息。")
      + "可以晚点填，已上传的图片不用重传。";
  }
  if (tokenPlanActiveStates.has(status?.state)) {
    return "当前已有本机会话。若刚才已打开连接窗，请在 Windows 切换到「连接模型」窗口。";
  }
  if (status?.state === "completed") return "该任务已有收件。可查看同版收件。新一轮请从商品表单保存新任务。";
  if (task.site !== "CN") return "本入口的商品交互目前支持中国抖音。可在商品表单选择中国抖音，再提交新任务。";
  if (task.source?.simulated || task.source?.kind !== "local_upload") return "请在商品表单选择本机商品原图，再保存新任务。";
  if (!task.source?.sku) return "此任务没有商品编号。请在商品表单填写编号并保存，再从结果区发起。";
  if (task.versions?.length || task.confirmed_copy) return "此任务已有成品或已确认文案。要发起新稿，请在商品表单留空已确认文案并保存新任务。";
  if (!status) return "此任务尚未符合交互要求。请在商品表单核对有效商品编号、原图和可核的短事实。";
  return "暂时未能开始。如果另一任务的会话仍在运行，请完成或关闭该会话后，重新点击接入我的模型。";
}

function showModelAccess(task) {
  const modal = el("model-access-dialog");
  if (!modal) return;
  const supplement = task?.token_plan_acceptance?.detail?.requested &&
    !task.token_plan_acceptance.detail.ready && !el("poster-task-detail-edit").hidden;
  el("model-access-reason").textContent = modelAccessReason(task);
  const next = el("model-access-next");
  next.textContent = supplement ? "补充商品信息" : "回到工作台";
  next.onclick = () => {
    modal.close();
    if (supplement) {
      const edit = el("poster-task-detail-edit");
      edit.open = true;
      edit.scrollIntoView({block: "nearest"});
      const first = task.token_plan_acceptance.detail.missing?.[0];
      const input = first && el("poster-task-detail-fields-" + first.field + (first.reason === "image" ? "-source" : "-fact"));
      (input || edit.querySelector("textarea")).focus();
    } else if (!task) {
      el("product-title").focus();
    }
  };
  if (!modal.open) showDialog(modal);
}

async function startTokenPlan(event) {
  const task = context.task;
  if (!event.isTrusted || context.tokenPlanStarting || context.detailSaving) return;
  if (context.session?.ordinary_visual_chain === true) {
    window.DTWorkspace?.openOrdinaryVisualChain(task);
    return;
  }
  if (redesignedModelWorkspace() && window.DTWorkspace && !window.DTWorkspace.canStart(task)) return;
  if (!task) {
    showModelAccess(null);
    return;
  }
  const endpoint = "/api/tasks/" + encodeURIComponent(task.id);
  context.tokenPlanStarting = task.id;
  showTokenPlan(task);
  notice("poster-token-plan-error");
  try {
    const {task: latest} = await request(endpoint);
    if (context.task?.id !== task.id || latest?.id !== task.id) return;
    adoptTask(latest);
    if (!canOpenModelForTask(latest.token_plan_acceptance)) {
      if (redesignedModelWorkspace()) {
        notice("poster-token-plan-error", modelAccessReason(latest), true);
        const edit = el("poster-task-detail-edit");
        if (!edit.hidden) edit.open = true;
      } else showModelAccess(latest);
      return;
    }
    const body = await request(endpoint + "/token-plan-foreground", {start: true});
    if (customerModelWorkspace()) window.DTWorkspace.reloadCustomer();
    if (context.task?.id !== task.id) return;
    if (body.task?.id !== task.id) throw new Error("未能读取当前点验任务。");
    adoptTask(body.task);
    context.pollFailures = 0;
    pollTask(task.id);
  } catch (error) {
    if (context.task?.id !== task.id) return;
    try {
      const {task: latest} = await request(endpoint);
      if (context.task?.id !== task.id) return;
      if (latest?.id === task.id) {
        adoptTask(latest);
        context.pollFailures = 0;
        pollTask(task.id);
      }
    } catch {}
    if (context.task?.id === task.id) {
      if (error.code === "visual_material_missing") showModelAccess(context.task);
      notice("poster-token-plan-error", detailErrorText(error), true);
    }
  } finally {
    context.tokenPlanStarting = null;
    showTokenPlan(context.task);
  }
}

function openTokenPlanReceipt() {
  const status = context.task?.token_plan_acceptance;
  if (status?.state === "completed" && /^[0-9a-f]{32}$/.test(status.mall_task_id || "")) {
    openTask(status.mall_task_id, true, {control: el("poster-token-plan-receipt"),
      returnTo: {id: context.task.id, version: context.version}});
  }
}

function showPosterCopy(task) {
  showTokenPlan(task);
  showCustomerAgent(task);
  const panel = el("poster-copy-panel");
  panel.hidden = customerModelWorkspace() || task?.token_plan_acceptance?.flow === "new_poster" ||
    !task?.copy_intake || !["awaiting_selling_points", "drafting"].includes(task.status);
  const available = context.session?.poster_copy_capability;
  el("poster-copy-run").disabled = panel.hidden || task.status !== "awaiting_selling_points" || !available || Boolean(task.agent_session);
  if (!panel.hidden) {
    if (task.copy_intake.state === "rejected") notice("poster-copy-status", task.message, true);
    else if (!available) notice("poster-copy-status", "可在模型设置保存客户云端模型，再确认提炼。");
    else notice("poster-copy-status", available === "customer_cloud_http_mock" ? "兼容接口模拟 · 无云调用" : "");
  }
}

async function startPosterCopy() {
  const current = context.task;
  const button = el("poster-copy-run");
  if (!current || button.disabled || current.token_plan_acceptance?.flow === "new_poster") return;
  button.disabled = true;
  try {
    const settings = context.session.settings;
    const payload = {};
    if (settings.mode === cloudMode) {
      const confirmed = await confirmCloudAction({...settings, posterCopyScope: context.session.poster_copy_capability},
                                                 "poster-copy");
      if (!confirmed || context.task?.id !== current.id) return;
      payload.cloud_consent = settings.revision;
    }
    const response = await request("/api/tasks/" + encodeURIComponent(current.id) + "/execute-copy", payload);
    if (context.task?.id !== current.id) return;
    notice("poster-copy-status");
    adoptTask(response.task);
    pollTask(current.id);
  } catch(error) {
    if (context.task?.id !== current.id) return;
    showPosterCopy(current);
    notice("poster-copy-status", error.message || "提炼没有开始。", true);
  } finally {
    if (context.task?.id === current.id && context.task.status === "awaiting_selling_points") {
      button.disabled = !context.session?.poster_copy_capability;
    }
  }
}

function showPlannedControls(task) {
  const panel = el("planned-panel");
  const isNewPoster = task?.token_plan_acceptance?.flow === "new_poster";
  const active = isNewPoster
    ? task.status === "awaiting_layout_review" && task.token_plan_acceptance.state === "waiting_for_review"
    : ["awaiting_layout_plan", "awaiting_layout_review"].includes(task?.status)
      && (!task.agent_session || task.agent_session.state === "waiting_for_review");
  panel.hidden = !active;
  el("poster-view").classList.toggle("ws-reviewing", active && task.status === "awaiting_layout_review");
  el("planned-manual-input").hidden = isNewPoster;
  el("planned-customer-review").hidden = !isNewPoster;
  if (!active) return;
  const key = task.id + ":" + (task.plan_gate?.plan_sha256 || "");
  if (panel.dataset.binding !== key) {
    panel.dataset.binding = key;
    for (const field of ["copy", "asset", "layout"]) el("planned-check-" + field).checked = false;
  }
  el("planned-approval").hidden = task.status !== "awaiting_layout_review";
  const plan = task.plan_gate?.review_summary;
  const copy = task.confirmed_copy;
  el("planned-readable").textContent = plan || copy ? [
    task.source?.sku ? "商品 " + task.source.sku : task.title,
    copy?.title ? "标题 " + copy.title : plan?.selected_selling_point,
    copy?.subtitle ? "副标题 " + copy.subtitle : null,
  ].filter(Boolean).join(" · ") : "";
  el("planned-technical").hidden = !plan;
  const json = JSON.stringify(plan || {}, null, 2);
  if (el("planned-summary").textContent !== json) el("planned-summary").textContent = json;
}

async function plannedAction(review) {
  const current = context.task;
  const isNewPoster = current?.token_plan_acceptance?.flow === "new_poster";
  const button = el(review ? "planned-render" : "planned-save");
  if (el("planned-panel").hidden || button.disabled || (!review && isNewPoster)) return;
  let body;
  try {
    if (review) {
      body = {binding:current.plan_binding, plan_sha256: current.plan_gate.plan_sha256,
        copy_checked:el("planned-check-copy").checked,
        asset_checked:el("planned-check-asset").checked, plan_checked:el("planned-check-layout").checked};
    } else {
      body = {...JSON.parse(el("planned-submission").value), binding: current.plan_binding};
    }
    el("planned-save").disabled = true;
    el("planned-render").disabled = true;
    const result = await request("/api/tasks/" + encodeURIComponent(current.id) +
      (review ? "/layout-review" : "/layout-plan"), body);
    if (context.task?.id !== current.id) return;
    notice("planned-status");
    adoptTask(result.task);
    pollTask(current.id);
  } catch(error) {
    if (context.task?.id === current.id) notice("planned-status", error.message || "排版计划或审校未提交。", true);
  } finally {
    el("planned-save").disabled = false;
    el("planned-render").disabled = false;
  }
}

function renderResult() {
  const task = context.task;
  const version = currentVersion();
  const versions = orderedVersions(task);
  showPosterCopy(task);
  showPlannedControls(task);
  const mode = task?.run?.simulated === true ? "demo" : task?.run?.mode || task?.run?.provider;
  el("task-summary").hidden = !task;
  if (task) {
    el("result-name").textContent = task.title || "海报任务";
    const kind = task.run?.workflow?.execution_kind;
    const tag = task.token_plan_acceptance?.flow === "new_poster" ? "新商品海报 · 本机排版"
      : kind === "customer_interactive_agent_mock" ? "本机客户交互模拟 · 无真实供应商调用"
      : kind === "customer_cloud_http_mock" ? "本机兼容接口模拟 · 未调用云端"
      : kind === "customer_cloud_skill_projection" ? "客户云模型文案 · 本机卖点规则与排版"
      : kind === "isolated_copy_test" ? "模拟接线 · 未实际调用 Skill"
      : (mode === "reviewed_local_plan" ? (kind === "local_skill_executor" ? "本机 Skill 回执 · 任务排版计划"
        : "已确认文案直用 · 任务排版计划")
      : (mode === "user_copy" ? "已确认文案直用 · 模板预览" : (Object.hasOwn(modeLabels, mode) ? modeLabels[mode] : "")));
    const source = task.source?.kind === "fixture" || task.source?.fixture || task.source?.kind === "synthetic_fixture"
      ? "模拟素材" : "";
    el("result-state").textContent = [sites[task.site], states[task.status] || "等待状态", tag, source].filter(Boolean).join(" · ");
    el("result-message").textContent = detailTaskMessage(task.message);
    el("result-message").hidden = !task.message;
  }
  const img = el("poster-preview");
  const preview = localFile(version?.files?.png);
  const usage = task?.status === "ready" && preview ? usageNotice(mode, task.run?.runtime) : "";
  el("result-usage").textContent = usage;
  el("result-usage").hidden = !usage;
  if (preview && img.getAttribute("src") !== preview) img.setAttribute("src", preview);
  if (!preview) img.removeAttribute("src");
  img.alt = preview ? (task.title || "商品海报") + " v" + version.version : "";
  // C6-1 (F-11, FA-3): inline 成品预览 | 编号对照 toggle. Shown only when this version has both png and review;
  // otherwise reset to png. Switching only swaps the two images, so #edit-form / #element-select keep focus and state.
  // #download-review in #output-tools stays as the keyboard / new-tab path.
  const reviewImg = el("poster-review-preview");
  const review = localFile(version?.files?.review);
  const toggle = el("preview-toggle");
  const both = Boolean(preview && review);
  if (!both) context.previewMode = "png";
  toggle.hidden = !both;
  if (review && reviewImg.getAttribute("src") !== review) reviewImg.setAttribute("src", review);
  if (!review) reviewImg.removeAttribute("src");
  reviewImg.alt = review ? (task?.title || "商品海报") + " v" + version.version + " 编号对照" : "";
  const applyPreviewMode = () => {
    const mode = both && context.previewMode === "review" ? "review" : "png";
    img.hidden = !preview || mode !== "png";
    reviewImg.hidden = mode !== "review";
    toggle.querySelectorAll("[data-preview-mode]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.previewMode === mode)));
  };
  // C6 R2: a pointer press on a segment must not pull focus out of an open #edit-form (switch in 1 click without losing
  // its focus); the click still fires. Keyboard Tab / Enter / Space on .preview-seg are untouched (no mousedown there).
  toggle.onmousedown = (event) => {
    if (event.button !== 0 || !event.target.closest("[data-preview-mode]")) return;
    const editForm = el("edit-form");
    if (editForm && !editForm.hidden && editForm.contains(document.activeElement)) event.preventDefault();
  };
  toggle.onclick = (event) => {
    const button = event.target.closest("[data-preview-mode]");
    if (!button) return;
    context.previewMode = button.dataset.previewMode;
    applyPreviewMode();
  };
  applyPreviewMode();
  el("preview-empty").hidden = Boolean(preview);
  el("preview-empty-text").textContent = task && activeStates.has(task.status) ? "正在生成海报" :
    task && ["failed", "interrupted"].includes(task.status) ? "本次任务没有可预览的成品" : "提交商品信息后在这里查看海报";
  el("local-result-status").hidden = !version;
  el("output-tools").hidden = !version;
  if (!version) {
    editClose();
    return;
  }
  setOptions(el("version-select"), versions.map((v) => [String(v.version), "v" + v.version]), version.version);
  resultLink("download-png", version.files?.png, true);
  resultLink("download-psd", version.files?.psd, true);
  resultLink("download-review", version.files?.review, false);
  const editable = editAvailable();
  el("edit-toggle").disabled = !editable;
  el("edit-toggle").textContent = version.version === latestVersion() ?
    (version.editable_objects ? "修改单层" : "修改文字") : "旧版本只读";
  if (!editable) editClose();
}

function adoptTask(task, reset = false) {
  if (!task?.id) return;
  const changed = context.task?.id !== task.id;
  if (!reset && !changed && JSON.stringify(context.task) === JSON.stringify(task)) return;
  if (reset || changed) {
    context.followLatest = true;
    el("planned-submission").value = "";
    notice("planned-status");
    notice("poster-token-plan-error");
    editClose();
    notice("revision-status");
  }
  context.task = task;
  if (context.followLatest || !currentVersion()) context.version = latestVersion();
  storeTask(task);
  renderResult();
  if (context.page === "tasks") renderTaskList();
  document.dispatchEvent(new Event("dt-task"));
}

function stopPolling() {
  clearTimeout(context.pollId);
  context.pollId = 0;
}

function pollTask(id) {
  stopPolling();
  if (context.task?.id !== id || !(activeStates.has(context.task.status) ||
      tokenPlanActiveStates.has(context.task.token_plan_acceptance?.state))) return;
  context.pollId = setTimeout(async () => {
    if (context.task?.id !== id) return;
    try {
      const body = await request("/api/tasks/" + encodeURIComponent(id));
      if (context.task?.id !== id) return;
      adoptTask(body.task);
      context.pollFailures = 0;
      pollTask(id);
    } catch (error) {
      if (context.task?.id !== id) return;
      context.pollFailures += 1;
      if (context.pollFailures <= 3) pollTask(id);
      else notice("poster-status", error.message + " 可以通过任务记录重新打开。", true);
    }
  }, 800);
}

async function openTask(id, navigate, {control, version, returnTo} = {}) {
  if (navigate && context.taskOpen?.id === id) {
    cancelTaskOpen(true);
    return;
  }
  let active;
  if (navigate) {
    cancelTaskOpen();
    active = {id, list: control?.closest("#task-rows, #workspace-recent"), controller: new AbortController()};
    context.taskOpen = active;
    context.navigation += 1;
    clearWorkflowProgress(context.page);
    if (control) markTaskOpenControl(active, control);
    notice("workspace-open-status", "正在打开本机任务…");
  }
  const navigation = context.navigation;
  try {
    const body = await request("/api/tasks/" + encodeURIComponent(id), undefined, active?.controller.signal);
    if (navigation !== context.navigation || active && active !== context.taskOpen) return;
    if (body.task?.id !== id) throw new Error("未找到此任务。");
    const page = pageForTask(body.task);
    if (page === "video") {
      // Own-post review reopen (role_tool douyin-own-post-review): the review module loads /own-post, verifies the
      // evidence pin (profile_ref, account_ref, revision, snapshot_sha256) plus recomputed digest, and fails closed.
      if (!navigate) return;
      const reopened = await window.DTDouyinReview?.reopen?.(body.task);
      if (navigation !== context.navigation || active && active !== context.taskOpen) return;
      if (!reopened?.mounted) throw new Error("当前配置不能打开抖音作品复盘任务。");
    } else if (page === "poster") {
      if (!navigate && context.task) return;
      if (version != null && !orderedVersions(body.task).some(entry => entry.version === version)) {
        throw new Error("原任务的这一版暂时无法读取。请保留当前收件，稍后重试。");
      }
      adoptTask(body.task, true);
      if (version != null) {
        context.version = version;
        context.followLatest = false;
        renderResult();
      }
      notice("poster-status");
      context.pollFailures = 0;
      pollTask(id);
    } else {
      if (!navigate && workflows[page].task) return;
      if (navigate && page === "role") context.artworkReturn = returnTo ? {...returnTo, mall: id} : null;
      if (navigate) m1cOpenEpoch += 1;
      showWorkflowTask(page, body.task);
      // Explicit open: re-read D2 even when the task JSON is unchanged and no re-render happened.
      if (navigate) m1cRevalidate(body.task.id);
      if (page === "role") {
        el("workspace-return-artwork").hidden = context.artworkReturn?.mall !== id;
        notice("role-download-status");
      }
    }
    if (navigate) {
      cancelTaskOpen();
      setPage(page, true);
    }
  } catch (error) {
    if (navigation !== context.navigation || active && active !== context.taskOpen) return;
    if (active) cancelTaskOpen();
    notice(navigate ? "workspace-open-status" : "poster-status", error.message, true);
  }
}

function updatePosterControl() {
  el("make-poster").disabled = !context.session || context.submitting;
}

async function makePoster(event) {
  event.preventDefault();
  if (context.submitting || !context.session) return;
  if (redesignedModelWorkspace() && window.DTWorkspace && !window.DTWorkspace.canSave()) return;
  const site = el("site").value;
  const title = el("product-title").value.trim();
  const facts = el("product-facts").value.trim();
  if (!title || !facts) {
    notice("poster-status", "请填写商品名称和已核实的商品事实。", true);
    return;
  }
  const file = el("product-file").files[0];
  const fixture = selectedFixture() ? context.fixture : null;
  if (!file && !fixture) {
    notice("poster-status", "请先上传本机商品图片。当前工作台的海报入口没有实际生图能力。", true);
    return;
  }
  if (file && (file.size > 4 * 1024 * 1024 || !/\.(png|jpe?g)$/i.test(file.name))) {
    notice("poster-status", "请选择不大于 4 MB 的 PNG 或 JPG 图片。", true);
    return;
  }
  const confirmedTitle = el("confirmed-poster-title").value;
  const confirmedSubtitle = el("confirmed-poster-subtitle").value;
  const hasCopy = Boolean(confirmedTitle || confirmedSubtitle);
  const productRef = el("poster-product-ref").value.trim();
  const combined = el("poster-combined-detail").checked;
  if (combined && (site !== "CN" || !file || fixture || !productRef || hasCopy)) {
    notice("poster-status", "一起做商品详情页时，请上传本机商品原图、填商品编号，并留空已确认的海报标题和副标题。", true);
    return;
  }
  if (fixture && productRef) {
    notice("poster-status","排版计划使用本机原图。请选择图片或清空商品编号后再运行演示。",true);
    return;
  }
  if (hasCopy && (fixture || !confirmedTitle.trim() || !confirmedSubtitle.trim())) {
    notice("poster-status", "要直接使用文案，请上传商品图并同时填写标题和副标题。", true);
    return;
  }
  context.submitting = true;
  const navigation = context.navigation;
  const revision = context.draftRevision;
  if (context.productSubmission?.revision !== revision) context.productSubmission = {revision, id: requestId()};
  updatePosterControl();
  try {
    const data = { site, title, facts, request_id: context.productSubmission.id };
    const detail = combined ? collectDetailEvidence(el("poster-combined-fields"), true).detail : null;
    notice("poster-status", "正在提交任务…");
    if (fixture) data.fixture = fixture;
    else data.image = { name: file.name, data: await fileData(file) };
    if (hasCopy) data.confirmed_copy = { title: confirmedTitle, subtitle: confirmedSubtitle };
    if (productRef) data.product_ref = productRef;
    if (detail) data.detail = await encodeDetailEvidence(detail);
    const body = await request(fixture ? "/api/tasks" : "/api/tasks/poster", data);
    if (!body.task?.id) throw new Error("工作台没有返回可读取的任务。");
    const clearDraft = context.draftRevision === revision;
    const showSaved = clearDraft && navigation === context.navigation && context.page === "poster";
    if (showSaved) {
      adoptTask(body.task, true);
      notice("poster-status");
      context.pollFailures = 0;
      pollTask(body.task.id);
    } else {
      storeTask(body.task);
      if (context.page === "tasks") renderTaskList();
      document.dispatchEvent(new Event("dt-tasks"));
      notice("workspace-open-status", "商品已保存，可以在任务记录里继续。");
    }
    if (redesignedModelWorkspace()) {
      document.dispatchEvent(new CustomEvent("dt-saved-product", {detail: {clearDraft, showSaved}}));
    }
  } catch (error) {
    notice("poster-status", combined ? detailErrorText(error) : (error.message || "提交失败。"), true);
  } finally {
    context.submitting = false;
    updatePosterControl();
  }
}

function editCopyLimit() {
  const layerId = el("element-select").value.split("/").at(-1);
  const field = layerId === "T01" ? "title" : layerId === "T02" ? "subtitle" : null;
  return field ? context.session?.copy_limits?.[field] : null;
}

function editTextFromSelection() {
  const id = el("element-select").value;
  const layer = currentVersion()?.selected_elements?.find((item) => item.id === id);
  const planned = currentVersion()?.editable_objects?.find((item) => item.id === id);
  el("element-value-label").textContent = planned?.field === "x" ? "新横向位置（像素）" :
    (planned?.field === "fill" ? "新填色（#RRGGBB）" : "新文字");
  el("planned-edit-review-label").hidden = !planned;
  el("planned-edit-reviewed").checked = false;
  el("element-text").value = planned ? String(planned.value) : (layer?.text ?? "");
  const limit = editCopyLimit();
  el("element-text-help").textContent = limit
    ? "最多 " + limit.max_lines + " 行，每行最多 " + limit.max_line_characters + " 个字符。宽字会占用更多空间。"
    : "";
}

async function makeRevision(event) {
  event.preventDefault();
  if (context.editing || !editAvailable()) return;
  const id = context.task.id;
  const base = context.version;
  const text = el("element-text").value.trim();
  if (!text) {
    notice("revision-status", "请输入要写入所选元素的文字。", true);
    return;
  }
  const limit = editCopyLimit();
  const lines = text.split("\n");
  if (limit && (lines.length > limit.max_lines ||
    lines.some((line) => [...line].length > limit.max_line_characters))) {
    notice("revision-status", "文字超过版式的行数或每行字数限制。", true);
    return;
  }
  context.editing = true;
  el("edit-submit").disabled = true;
  notice("revision-status", "正在提交修改…");
  try {
    const element = el("element-select").value;
    const version = currentVersion();
    const planned = version.editable_objects?.find((item) => item.id === element);
    const changes = { base_version: base, element_ref: element, request_id: requestId() };
    if (planned) Object.assign(changes, {task_id:id,site:context.task.site,product_ref:context.task.source.sku,
      layout_sha256:version.plan_release.layout_sha256, value:planned.field === "x" ? Number(text) : text,
      reviewed:el("planned-edit-reviewed").checked});
    else changes.text = text;
    const body = await request("/api/tasks/" + encodeURIComponent(id) + (planned ? "/layout-edit" : "/revise"), changes);
    if (context.task?.id === id) {
      context.followLatest = true;
      adoptTask(body.task);
      editClose();
      notice("revision-status");
      context.pollFailures = 0;
      pollTask(id);
    }
  } catch (error) {
    if (context.task?.id === id && (error.status === 409 || /stale/i.test(error.code || ""))) {
      try {
        const latest = await request("/api/tasks/" + encodeURIComponent(id));
        if (context.task?.id === id) adoptTask(latest.task);
      } catch {}
    }
    if (context.task?.id === id) notice("revision-status", error.message || "修改未完成。", true);
  } finally {
    context.editing = false;
    el("edit-submit").disabled = false;
  }
}

async function saveSettings(event) {
  event.preventDefault();
  if (context.saving || context.testing || !context.session) return;
  const mode = el("model-mode").value;
  const external = mode !== "demo";
  const data = { mode, base_url: external ? el("model-base").value.trim() : "",
    model: external ? el("model-name").value.trim() : "" };
  const password = el("model-key");
  if (mode === cloudMode && !/^https:\/\//i.test(data.base_url)) {
    notice("settings-status", "云端服务地址必须以 https:// 开头。", true);
    return;
  }
  if (external && password.value) data.key = password.value;
  if (external && el("forget-key").checked) data.forget_key = true;
  if (data.key && data.forget_key) {
    notice("settings-status", "请输入新密钥或清除已保存的密钥，两者请选择其一。", true);
    return;
  }
  context.saving = true;
  updateSettingsControls();
  const before = el("settings-form").querySelectorAll("input,select");
  before.forEach((control) => { control.disabled = true; });
  notice("settings-status", "正在保存模型配置…");
  try {
    await request("/api/settings", data);
    context.session = await request("/api/session");
    setSettings(context.session.settings);
    showPosterCopy(context.task);
    notice("settings-status", "设置已保存到本机。");
  } catch (error) {
    notice("settings-status", error.message || "未保存设置。", true);
  } finally {
    before.forEach((control) => { control.disabled = false; });
    password.value = "";
    context.saving = false;
    updateSettingsControls();
  }
}

async function testSettings() {
  if (context.saving || context.testing || !context.session) return;
  if (context.settingsDirty) {
    notice("settings-status", "请先保存修改，再测试已保存的连接。", true);
    return;
  }
  context.testing = true;
  updateSettingsControls();
  try {
    const settings = context.session.settings;
    const payload = {};
    if (settings.mode === cloudMode) {
      notice("settings-status");
      if (!await confirmCloudAction(settings, "test")) return;
      payload.cloud_consent = settings.revision;
    }
    notice("settings-status", "正在测试…");
    const data = (await request("/api/model/test", payload)).connection;
    if (data?.simulated) notice("settings-status", "模拟演示可用。未发出模型请求。");
    else if (data?.ok) {
      const success = modeLabels[settings.mode] + "调用成功" + (data.model ? " · " + data.model : "") + "。";
      notice("settings-status", success + usageNotice(settings.mode, data.runtime));
    }
    else notice("settings-status", "连接测试未通过。", true);
  } catch (error) {
    notice("settings-status", error.message || "连接测试未完成。", true);
  } finally {
    context.testing = false;
    updateSettingsControls();
  }
}

async function initialize() {
  try {
    const body = await request("/api/session");
    context.session = body;
    const template = el("case-workspace");
    if (template && body.m3_cases?.length) {
      await new Promise(resolve => {
        const fragment = document.importNode(template.content, true);
        const script = fragment.querySelector("script");
        const section = fragment.querySelector("section");
        script.onload = resolve;
        script.onerror = () => {
          section.remove();
          resolve();
        };
        template.replaceWith(fragment);
      });
    } else template?.remove();
    document.dispatchEvent(new Event("dt-session"));
    updateModeBadge();
    el("profile-name").textContent = typeof body.profile === "string" ? body.profile : "";
    setSettings(body.settings);
    for (const button of document.querySelectorAll("button[data-fixture]")) {
      button.disabled = !body.fixtures?.[button.dataset.fixture];
    }
    notice("session-status");
    updateTranscriptionControls();
    updateRoleControls();
    if (await refreshTasks() && context.jobs.length) {
      const cancelledBeforeModel = task => task.agent_session?.state === "blocked"
        && task.agent_session.reason === "foreground_session_closed" && task.agent_session.model_turns === 0;
      const latestByPage = new Map();
      for (const task of context.jobs) {
        const page = pageForTask(task);
        if (page === "poster" && redesignedModelWorkspace()) continue;
        const current = latestByPage.get(page);
        if (!current || (page === "poster" && cancelledBeforeModel(current) && !cancelledBeforeModel(task))) {
          latestByPage.set(page, task);
        }
      }
      await Promise.all([...latestByPage.values()].map(task => openTask(task.id, false)));
    }
  } catch (error) {
    notice("session-status", error.message || "未能加载本机工作区。", true);
  } finally {
    updateSettingsControls();
    updatePosterControl();
  }
}

for (const item of document.querySelectorAll("button[data-view]")) item.addEventListener("click", () => setPage(item.dataset.view, true));
document.querySelector(".brand").addEventListener("click", event => {
  if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  setPage("home", true);
});
el("workspace-return-artwork").addEventListener("click", event => {
  const source = context.artworkReturn;
  if (source?.mall === workflows.role.task?.id) openTask(source.id, true, {control: event.currentTarget, version: source.version});
});
el("top-settings").addEventListener("click", () => {
  if ((v2ModelWorkspace() || customerModelWorkspace()) && window.DTWorkspace) {
    window.DTWorkspace.openModels(["poster", "video"].includes(context.page) ? context.page : null);
  } else setPage("models", true);
});
el("refresh-tasks").addEventListener("click", refreshTasks);
for (const button of document.querySelectorAll("button[data-fixture]")) {
  button.addEventListener("click", () => loadFixture(button.dataset.fixture));
}
el("product-file").addEventListener("change", () => {
  if (el("product-file").files.length) context.fixture = null;
  showSource();
});
el("site").addEventListener("change", () => {
  if (context.fixture && el("site").value !== context.fixture) context.fixture = null;
  showSource();
});
detailFields(el("poster-combined-fields"));
el("poster-combined-detail").addEventListener("change", updateCombinedForm);
el("poster-combined-fields").addEventListener("input", updateCombinedForm);
el("poster-combined-fields").addEventListener("change", updateCombinedForm);
el("product-file").addEventListener("change", updateCombinedForm);
el("site").addEventListener("change", updateCombinedForm);
updateCombinedForm();
el("poster-task-detail-form").addEventListener("submit", saveTaskDetail);
el("poster-form").addEventListener("submit", makePoster);
for (const page of Object.keys(workflows)) {
  renderWorkflowTask(page, null);
  const form = el(page + "-form");
  form.addEventListener("submit", (event) => submitWorkflow(event, page));
  for (const name of ["input", "change"]) form.addEventListener(name, () => reviseWorkflowForm(page));
}
el("role-site").addEventListener("change", updateRoleControls);
el("role-tool").addEventListener("change", updateRoleControls);
el("role-example").addEventListener("click", () => {
  const example = roleExample(selectedRoleTool());
  if (!example) return;
  reviseWorkflowForm("role");
  const input = el("role-input");
  if (roleExampleUndo) {
    input.value = roleExampleUndo.text;
    roleExampleUndo = null;
    notice("role-form-status", "已恢复原来的任务材料。");
  } else {
    roleExampleUndo = {text: input.value};
    input.value = typeof example === "string" ? example : JSON.stringify(example, null, 2);
    notice("role-form-status", "示例已填入。可以撤回示例，恢复原来的材料。");
  }
  input.removeAttribute("aria-invalid");
  el("role-example").textContent = roleExampleUndo ? "撤回示例" : "填入示例";
});
el("role-input").addEventListener("input", () => {
  roleExampleUndo = null;
  el("role-example").textContent = "填入示例";
  if (el("role-input").getAttribute("aria-invalid") === "true") notice("role-form-status");
  el("role-input").removeAttribute("aria-invalid");
});
el("role-input").addEventListener("input", () => {
  const box = el("role-fields");
  if (box) renderRoleFieldControls(box);
});
el("role-example").addEventListener("click", () => {
  const box = el("role-fields");
  if (box) renderRoleFieldControls(box);
});
el("settings-form").addEventListener("submit", saveSettings);
el("settings-form").addEventListener("input", () => { context.settingsDirty = true; });
el("model-mode").addEventListener("change", settingsTargetChanged);
el("model-base").addEventListener("input", settingsTargetChanged);
el("test-connection").addEventListener("click", testSettings);
el("version-select").addEventListener("change", () => {
  context.version = Number(el("version-select").value);
  context.followLatest = context.version === latestVersion();
  notice("revision-status");
  editClose();
  renderResult();
});
el("edit-toggle").addEventListener("click", () => {
  if (!editAvailable()) return;
  if (context.isEditing) { editClose(); return; }
  const version = currentVersion();
  const options = (version.editable_objects || version.selected_elements).map((item) => [item.id, item.id]);
  setOptions(el("element-select"), options, options[0]?.[0]);
  editTextFromSelection();
  context.isEditing = true;
  el("edit-form").hidden = false;
  el("edit-toggle").setAttribute("aria-expanded", "true");
  el("element-select").focus();
  notice("revision-status");
});
el("edit-cancel").addEventListener("click", () => { editClose(); el("edit-toggle").focus(); });
el("element-select").addEventListener("change", editTextFromSelection);
el("edit-form").addEventListener("submit", makeRevision);
el("poster-copy-run").addEventListener("click", startPosterCopy);
el("poster-agent-start").addEventListener("click", startCustomerAgent);
el("poster-form-model-access")?.addEventListener("click", (event) => {
  if (event.isTrusted) {
    if (redesignedModelWorkspace() && window.DTWorkspace) window.DTWorkspace.openModels("poster");
    else showModelAccess(null);
  }
});
el("poster-token-plan-start").addEventListener("click", startTokenPlan);
el("poster-token-plan-receipt").addEventListener("click", openTokenPlanReceipt);
el("planned-save").addEventListener("click", () => plannedAction(false));
el("planned-render").addEventListener("click", () => plannedAction(true));
initialize();


function m2Failure(status, code) {
  const reason = {401: "授权已过期", 429: "请求受限", 409: "资料已变更", 422: "资料未通过核对"};
  return [reason[status] || "请求未通过", status, code].filter(Boolean).join(" · ");
}

function m2AttemptMatches(item, view, key, expectedId) {
  if (!item || item.idempotency_key !== key || !/^[a-f0-9]{32}$/.test(item.envelope_id)
      || (expectedId && item.envelope_id !== expectedId) || item.lifecycle_state !== "CURRENT"
      || item.reuse_allowed !== true) return false;
  const receipt = item.receipt;
  if (receipt === null) return item.outcome === "SIMULATED_SUBMIT_UNCERTAIN";
  const envelope = receipt?.envelope;
  const payload = envelope?.payload;
  const offline = row => row?.mode === "offline" && row.simulated_only === true
    && row.receipt_kind === "SIMULATED_OFFLINE_DRY_RUN_RECEIPT"
    && ["listing_publish_allowed", "execution_authorized", "provider_called", "model_called",
      "native_review_verified", "platform_policy_verified"].every(k => row[k] === false)
    && row.provider_api_mapping === null && row.provider_dom_mapping === null;
  if (!offline(receipt) || !offline(envelope) || envelope.envelope_id !== item.envelope_id
      || receipt.outcome !== item.outcome || payload?.idempotency_key !== key
      || payload.preview_sha256 !== view.preview_sha256
      || !["workspace_id", "screening", "loop_product_id", "decision_id", "decision_revision"]
        .every(k => payload.binding?.[k] === view.binding[k])
      || !Array.isArray(receipt.fields) || !receipt.fields.length || receipt.fields.length !== payload.fields?.length) return false;
  if (item.outcome === "SIMULATED_SUBMIT_UNCERTAIN") return receipt.completion === "uncertain";
  if (item.outcome === "SIMULATED_DRY_RUN_FAILED_TERMINAL") return receipt.completion === "terminal"
    || (receipt.completion === "complete" && receipt.fields.some(row => ["MISSING", "MISMATCH"].includes(row.status)));
  return item.outcome === "SIMULATED_DRY_RUN_ACCEPTED" && receipt.completion === "complete"
    && receipt.fields.every((row, i) => row.status === "MATCH" && row.reason === null && "returned" in row
      && ["path", "source", "unit", "proposed"].every(k => JSON.stringify(row[k]) === JSON.stringify(payload.fields[i][k]))
      && JSON.stringify(row.proposed) === JSON.stringify(row.returned));
}

// M2-F. The M1 preview owns the lifetime of this panel. All references are
// reconstructed from the latest GET. Storage holds only bounded selections.
function m2Listing(screening, live) {
  const n = m1cNode;
  const button = (label, name) => n("button", {type: "button", class: "m1p-button m2-" + name, textContent: label});
  const entry = button("核对上架资料", "entry");
  const id = "m2-" + screening;
  const body = n("div", {id, hidden: true});
  const root = n("section", {class: "m2-listing", hidden: true, "aria-label": "本地上架核对"}, entry, body);
  entry.setAttribute("aria-controls", id);
  let epoch = 0;
  let draft;
  let token;
  let profile;
  let resume;
  let listeners;
  const index = () => JSON.stringify(["m2", profile, screening, draft.current_decision_id]);
  function read(key) {
    try { return JSON.parse(sessionStorage.getItem(key)); } catch { return null; }
  }
  function collapse() {
    epoch++;
    listeners?.abort();
    listeners = new AbortController();
    resume = null;
    body.replaceChildren();
    body.hidden = true;
    entry.setAttribute("aria-expanded", "false");
    entry.textContent = "核对上架资料";
  }
  entry.onclick = () => {
    if (body.hidden) open(true);
    else {
      try { sessionStorage.removeItem(index()); } catch {}
      collapse();
    }
  };
  document.addEventListener("dt-view", () => {
    if (root.getClientRects().length && document.activeElement === el("workspace")) resume?.();
  });

  async function open(explicit) {
    const turn = ++epoch;
    const fence = token;
    const scope = profile;
    const current = () => epoch === turn && token === fence && live(fence) && context.session?.profile === scope;
    const status = n("p", {role: "status", tabIndex: -1}, "正在读取本地资料…");
    body.hidden = false;
    body.replaceChildren(status);
    entry.textContent = "收起上架资料";
    entry.setAttribute("aria-expanded", "true");
    try {
      const response = await fetch("/api/m2/listing?screening=" + encodeURIComponent(screening),
        {cache: "no-store", mode: "same-origin", redirect: "error", headers: {"X-DT-Local": "1"}});
      const view = await response.json();
      if (!current()) return;
      if (!response.ok || view.error || view.screening !== screening || view.loop_product_id !== draft.loop_product_id
          || view.current_decision_id !== draft.current_decision_id || !view.workspace_id
          || (view.current_decision_id && !view.revision_history?.some(row =>
            row.decision_id === fence.decision_id && row.decision_revision === fence.decision_revision))
          || !view.section_readback || !Array.isArray(view.history)) {
        status.textContent = "无法核实资料，请重新打开任务。" + (view.error?.code || "");
        return;
      }
      const key = JSON.stringify(["m2", profile, view.workspace_id, screening, view.current_decision_id, view.preview_sha256]);
      if (!explicit && read(index()) !== key) sessionStorage.removeItem(index());
      render(view, key, current, status);
    } catch {
      if (current()) status.textContent = "本地资料读取失败，请收起后重试。";
    }
  }

  function render(view, key, current, status) {
    const sections = view.section_readback;
    const editable = view.eligible === true && view.can_reuse === true && view.binding?.decision_id === token.decision_id
      && view.binding.screening === screening && view.binding.loop_product_id === token.loop_product_id
      && view.binding.decision_revision === token.decision_revision && view.binding.workspace_id === view.workspace_id
      && /^[a-f0-9]{64}$/i.test(view.preview_sha256) && Boolean(profile);
    const saved = editable ? read(key) : null;
    const controls = [];
    const targets = new Map();
    const descriptions = new Map();
    const summary = n("div", {class: "m2-summary", tabIndex: -1, role: "alert", hidden: true, "data-focus": "summary"});
    const undo = button("撤销本地修改", "undo");
    const validate = button("核对修改", "validate");
    validate.dataset.focus = "validate";
    undo.dataset.focus = "undo";
    let revision = 0;
    let focus = saved?.focus;
    function persist() {
      if (!current() || !editable) return;
      const values = Object.fromEntries(controls.map(c => [c.name, c.select.value]));
      try {
        sessionStorage.setItem(key, JSON.stringify({values, focus}));
        sessionStorage.setItem(index(), JSON.stringify(key));
      } catch { status.textContent = "当前修改仅保留在此页，无法在刷新后恢复。"; }
    }
    function resetFeedback() {
      if (locked) return;
      revision++;
      validated = null;
      actions.replaceChildren();
      message.textContent = "请先核对当前修改。";
      validate.disabled = false;
      summary.hidden = true;
      summary.replaceChildren();
      for (const [target, original] of descriptions) {
        target.removeAttribute("aria-invalid");
        if (original) target.setAttribute("aria-describedby", original);
        else target.removeAttribute("aria-describedby");
      }
      descriptions.clear();
      body.querySelectorAll(".m2-error, .m2-result").forEach(node => node.remove());
      undo.disabled = controls.every(c => !c.select.value);
      status.textContent = undo.disabled ? "当前为本地原值。" : "修改仅保存在本机当前窗口，尚未核对。";
    }
    function choice(parent, path, name, label, baseline, options) {
      if (!editable || !options.length) return;
      const select = n("select", {id: id + "-field-" + name, name, "data-focus": name},
        n("option", {value: ""}, baseline));
      const values = new Map();
      for (const [value, text] of options) {
        const code = JSON.stringify(value);
        values.set(code, value);
        select.append(n("option", {value: code}, text));
      }
      if (values.has(saved?.values?.[name])) select.value = saved.values[name];
      controls.push({name, select, path, values});
      select.onchange = () => { resetFeedback(); persist(); };
      parent.append(n("label", {htmlFor: select.id}, label), select);
    }
    // Keep exact units, nulls and source metadata alongside the readable summaries.
    function facts(parent, object, prefix) {
      const list = n("dl");
      for (const [field, value] of Object.entries(object)) {
        list.append(n("dt", {}, field), n("dd", {"data-path": prefix + field},
          typeof value === "string" ? value : JSON.stringify(value)));
      }
      if (list.childElementCount) parent.append(list);
    }
    function details(parent, label, data, prefix) {
      const box = n("details", {}, n("summary", {"data-focus": prefix}, label));
      facts(box, data, prefix);
      parent.append(box);
    }
    function card(parent, title) {
      const box = n("div", {class: "m2-card"}, n("strong", {}, title));
      parent.append(box);
      return box;
    }

    status.textContent = editable ? "仅核对本地资料。撤销只恢复本地原值，不改变历史记录。" : "只读 · 禁止复用 · " + (view.reason || "状态未核实");
    body.append(summary);
    for (const blocker of view.blockers) body.append(n("p", {class: "m2-block"}, blocker.path + " · " + blocker.reason));
    const labels = {"2.1": "商品信息", "2.2": "图片与详情规格", "2.3": "规格、价格与库存", "2.4": "服务条款"};
    for (const [section, label] of Object.entries(labels)) {
      const box = n("section", {}, n("h5", {}, section + " · " + label));
      body.append(box);
      box.tabIndex = -1;
      targets.set(section, box);
      if (section === "2.1") targets.set("edits", box);
      if (section === "2.3") targets.set("2.3.rows", box);
      if (section === "2.4") targets.set("policy_selections", box);
      const data = sections[section];
      const prefix = "section_readback." + section + ".";
      if (!data) {
        box.append(n("p", {"data-path": prefix + "missing"}, "资料未知 · " +
          (view.blockers.find(b => b.path === section)?.reason || view.reason || "unknown")));
        continue;
      }
      if (section === "2.1") {
        const {fields, ...meta} = data;
        fields.forEach((row, i) => {
          const item = card(box, row.path + " · " + row.status);
          item.tabIndex = -1;
          targets.set("2.1." + row.path, item);
          facts(item, row, prefix + "fields." + i + ".");
          if (row.path === "title") choice(item, "2.1.title", "title_choice_id", "卖家标题", "沿用原标题",
            Object.entries(data.title_choices || {}));
        });
        details(box, "字段来源与卖家选项", meta, prefix);
      } else if (section === "2.2") {
        const {cover, slots, modules, ...meta} = data;
        box.append(n("p", {}, data.manifest_status + " · 仅规格，未核实生成、授权或上传。"));
        for (const [group, rows] of [["cover", [cover]], ["slots", slots], ["modules", modules]]) {
          rows.forEach((row, i) => {
            const title = row.slot || row.module || "P01 封面";
            details(box, title + " · " + row.asset_mode, row, prefix + group + "." + (group === "cover" ? "" : i + "."));
          });
        }
        details(box, "生成、权利与交付记录", meta, prefix);
      } else if (section === "2.3") {
        const {rows, ...meta} = data;
        const php = cents => "PHP " + (cents / 100).toFixed(2);
        facts(box, meta, prefix);
        rows.forEach((row, i) => {
          const item = card(box, row.seller_identity.sku_id + " · " + row.status + " · 库存 " + row.stock);
          item.append(n("p", {}, php(row.price_cents) + " · 底价 " + (row.floor_inclusive ? "≥ " : "> ") + php(row.floor_cents)));
          choice(item, "2.3.rows", row.row_ref, row.seller_identity.sku_id + " 价格", "沿用 " + php(row.price_cents),
            row.price_choices_cents.filter(price => price !== row.price_cents).map(price => [price, php(price)]));
          details(item, "规格与价格依据", row, prefix + "rows." + i + ".");
        });
      } else {
        const {slots, ...meta} = data;
        const names = {cod_fulfilment: "货到付款", returns_policy: "退货", warranty_policy: "保修",
          delivery_sla: "配送时效", category_certification: "类目认证"};
        for (const [slot, label] of Object.entries(names)) {
          const row = slots[slot];
          const item = card(box, label + " · " + (row?.status || "未知"));
          item.tabIndex = -1;
          targets.set("2.4." + slot, item);
          const options = (row?.choices || []).filter(c => c.status === "ELIGIBLE")
            .map(({id, version, terms}) => [{id, version}, id + " · " + JSON.stringify(terms)]);
          if (row?.inapplicability) {
            const {id, version, reason} = row.inapplicability;
            options.push([{inapplicability_ref: {id, version}}, "有依据不适用 · " + reason]);
          }
          if (!options.length) item.append(n("p", {}, "未知 · 无可选条款"));
          choice(item, "2.4." + slot, slot, label, "请选择", options);
          if (row) facts(item, row, prefix + "slots." + slot + ".");
        }
        details(box, "条款来源与适用范围", meta, prefix);
      }
    }
    const {section_readback, history, revision_history, drafts, ...scope} = view;
    body.append(n("h5", {}, "历史记录 · 只读，不可复用"));
    facts(body, {revision_history, drafts, history}, "");
    const rawHistory = body.querySelector('[data-path="history"]');
    details(body, "当前范围与来源", scope, "");
    const stage = n("section", {class: "m2-stage", "aria-label": "离线模拟"});
    const message = n("p", {role: "status", tabIndex: -1, class: "m2-notice"});
    const actions = n("div", {class: "m1p-actions"});
    const receipts = n("div", {class: "m2-receipts"});
    stage.append(n("h5", {}, "2.5 · 离线模拟"), n("p", {},
      "offline · simulated_only · 未发布 · 未核实生成、平台政策或原生审核。撤销仅恢复本地修改，不能撤销模拟。"),
      message, actions, receipts);
    body.append(stage);

    const accepted = "SIMULATED_DRY_RUN_ACCEPTED";
    const uncertain = "SIMULATED_SUBMIT_UNCERTAIN";
    const terminal = "SIMULATED_DRY_RUN_FAILED_TERMINAL";
    const pendingKey = JSON.stringify(["m2-attempt", profile, view.workspace_id, view.loop_product_id,
      screening, token.decision_id, view.preview_sha256]);
    const pending = read(pendingKey);
    let locked = false;
    let validated;
    let busy = false;
    let attempt;
    const records = [...history];

    function displayHistory() {
      if (records.length) {
        rawHistory.textContent = JSON.stringify(records);
        rawHistory.tabIndex = 0;
        rawHistory.setAttribute("aria-label", "历史原始记录");
      }
      receipts.replaceChildren();
      records.forEach((item, i) => {
        const {receipt, ...identity} = item;
        const prefix = "attempt." + i + ".";
        const historical = !editable || !item.reuse_allowed || item.lifecycle_state !== "CURRENT";
        const block = card(receipts, "Simulated · Not Published");
        block.append(n("p", {}, historical ? "HISTORICAL · 禁止复用 · " + (view.reason || "HISTORICAL") : item.outcome));
        facts(block, identity, prefix);
        if (!receipt) {
          block.append(n("p", {}, "尚无回执，不能据此判定失败。"));
          return;
        }
        const {envelope, fields, ...flags} = receipt;
        const {payload} = envelope;
        facts(block, {...flags, canonical_payload_sha256: envelope.payload_sha256,
          preview_sha256: payload.preview_sha256, binding_sha256: payload.source_pins.binding_sha256,
          source_fingerprint_sha256: payload.source_pins.fingerprint_sha256, section_sha256: payload.section_sha256},
        prefix + "receipt.");
        details(block, "提交内容与来源", payload, prefix + "payload.");
        fields.forEach((row, j) => details(block, row.path + " · " + row.status, row, prefix + "fields." + j + "."));
      });
    }
    displayHistory();
    if (!editable) {
      message.textContent = "仅可查看历史 · " + (view.reason || "HISTORICAL");
      return;
    }

    function lock(value) {
      locked = value;
      for (const {select} of controls) select.disabled = value;
      validate.disabled = value;
      undo.disabled = value || controls.every(c => !c.select.value);
      validated = null;
      actions.replaceChildren();
      body.querySelector(".m2-result")?.remove();
      status.textContent = "";
    }
    function action(label, name, handler) {
      const control = button(label, name);
      control.dataset.focus = name;
      control.onclick = () => {
        if (current() && !busy && actions.contains(control)) handler();
      };
      actions.replaceChildren(control);
    }
    function announce(text) {
      message.textContent = text;
      if (document.activeElement === document.body && root.getClientRects().length) message.focus();
    }
    function settle(item) {
      attempt = item;
      lock(true);
      if (item.outcome === uncertain) {
        announce("结果未确定 · " + item.envelope_id + " · 仅可核对状态。");
        action("核对模拟状态", "reconcile", () => send(true));
      } else if (item.outcome === terminal) {
        announce("模拟已终止，未发布。如需再次模拟，请重新核对。");
        action("开始新的模拟意向", "new-intent", () => {
          attempt = undefined;
          lock(false);
          resetFeedback();
          validate.focus();
        });
      } else {
        announce("模拟已完成，未发布。仅可查看回执。");
      }
    }
    function unresolved(key, reason) {
      lock(true);
      announce(reason + " · 未确认提交结果，请查询本地记录，勿重复提交。");
      action("查询本地记录", "lookup", () => lookup(key));
    }
    function admit(item, key, expectedId) {
      if (!m2AttemptMatches(item, view, key, expectedId)) return false;
      const position = records.findIndex(row => row.envelope_id === item.envelope_id);
      if (position < 0) records.unshift(item);
      else records[position] = item;
      displayHistory();
      sessionStorage.removeItem(pendingKey);
      settle(item);
      return true;
    }
    async function lookup(key) {
      const expectedId = attempt?.idempotency_key === key ? attempt.envelope_id : undefined;
      busy = true;
      actions.replaceChildren();
      message.textContent = "正在按本次提交标识查询历史…";
      try {
        const response = await fetch("/api/m2/listing?" + new URLSearchParams({screening, idempotency_key: key}),
          {cache: "no-store", mode: "same-origin", redirect: "error", headers: {"X-DT-Local": "1"}});
        const result = await response.json();
        if (!current()) return;
        if (response.ok && !result.error && result.can_reuse && result.eligible
            && result.screening === screening && result.workspace_id === view.workspace_id
            && result.loop_product_id === view.loop_product_id && result.current_decision_id === token.decision_id
            && result.binding?.decision_revision === token.decision_revision && result.preview_sha256 === view.preview_sha256
            && admit(result.lookup, key, expectedId)) return;
      } catch { /* A lost lookup proves nothing about the reservation. */ }
      finally { busy = false; }
      if (current()) unresolved(key, "未查到可核实的回执");
    }
    async function send(reconcile) {
      if (!reconcile && (locked || !validated || JSON.stringify(validated) !== JSON.stringify(selection()))) return;
      const pendingAttempt = read(pendingKey);
      if (!reconcile && pendingAttempt) {
        lock(true);
        await lookup(pendingAttempt);
        return;
      }
      const key = reconcile ? attempt.idempotency_key : crypto.randomUUID();
      const payload = reconcile ? {screening, envelope_id: attempt.envelope_id} : {...validated, idempotency_key: key};
      if (!reconcile) {
        try { sessionStorage.setItem(pendingKey, JSON.stringify(key)); }
        catch { announce("无法保留查询标识，本次未提交。"); return; }
      }
      busy = true;
      lock(true);
      announce(reconcile ? "正在核对状态…" : "正在提交离线模拟…");
      try {
        const response = await fetch("/api/m2/listing/" + (reconcile ? "reconcile" : "dry-run"),
          {method: "POST", mode: "same-origin", redirect: "error",
            headers: {"Content-Type": "application/json", "X-DT-Local": "1"}, body: JSON.stringify(payload)});
        const result = await response.json().catch(() => null);
        const denied = response.status >= 400 && response.status < 500;
        // A denial settles its own stored key even when the panel has closed.
        if (denied && !reconcile && read(pendingKey) === key) sessionStorage.removeItem(pendingKey);
        if (!current()) return;
        if (response.ok && result && !result.error && admit(result, key, payload.envelope_id)) return;
        if (denied) {
          const reason = m2Failure(response.status, result?.error?.code);
          if (reconcile) {
            settle(attempt);
            announce(reason + " · 状态仍未确定，仅可核对状态。");
          } else {
            lock(true);
            announce(reason + " · 本次未提交，请刷新或重新打开任务后再核对。");
          }
          return;
        }
      } catch { /* A transport failure can occur after the reservation. */ }
      finally { busy = false; }
      if (current()) await lookup(key);
    }

    function showError(message, errors = []) {
      summary.hidden = false;
      summary.textContent = message;
      const list = Array.isArray(errors) ? errors : [];
      for (const {path, reason} of list) {
        const matches = controls.filter(c => c.path === path || path === "edits" && !c.path.startsWith("2.4")
          || ["policy_selections", "2.4"].includes(path) && c.path.startsWith("2.4")).map(c => c.select);
        const fallback = targets.get(path) || targets.get(path?.split(".").slice(0, 2).join("."));
        if (!matches.length && fallback) matches.push(fallback);
        summary.append(n("p", {}, path + " · " + reason));
        for (const target of matches) {
          const error = n("p", {id: id + "-error-" + body.querySelectorAll(".m2-error").length, class: "m2-error"}, reason);
          if (target.matches("select")) target.after(error);
          else target.append(error);
          const described = target.getAttribute("aria-describedby");
          if (!descriptions.has(target)) descriptions.set(target, described);
          target.setAttribute("aria-invalid", "true");
          target.setAttribute("aria-describedby", described ? described + " " + error.id : error.id);
        }
      }
      if (body.contains(document.activeElement) || document.activeElement === document.body) summary.focus();
    }
    undo.onclick = () => {
      for (const c of controls) c.select.value = "";
      resetFeedback();
      status.textContent = "已撤销本地修改。历史记录未改变。";
      validate.focus();
      persist();
    };
    function selection() {
      const edits = {};
      const policy_selections = {};
      for (const {name, path, values, select} of controls) {
        if (!values.has(select.value)) continue;
        const value = values.get(select.value);
        if (path === "2.3.rows") (edits.price_edits ??= {})[name] = value;
        else if (path === "2.1.title") edits.title_choice_id = value;
        else policy_selections[name] = value;
      }
      return {screening, decision_id: token.decision_id, preview_sha256: view.preview_sha256, edits, policy_selections};
    }
    validate.onclick = async () => {
      if (!current() || locked || busy || validate.disabled) return;
      resetFeedback();
      const request = revision;
      const payload = selection();
      validate.disabled = true;
      status.textContent = "正在核对…";
      const active = () => current() && revision === request;
      try {
        const response = await fetch("/api/m2/listing/validate", {method: "POST", mode: "same-origin", redirect: "error",
          headers: {"Content-Type": "application/json", "X-DT-Local": "1"}, body: JSON.stringify(payload)});
        const result = await response.json();
        if (!active()) return;
        status.textContent = "";
        if (!response.ok || result.error || result.status !== "VALID" || result.field_errors?.length
            || !Array.isArray(result.fields) || !result.fields.length || result.fields.some(row => row.status !== "VALID")
            || !["screening", "decision_id", "preview_sha256"].every(k => result[k] === payload[k])) {
          showError("核对未通过 · " + m2Failure(response.status, result.error?.code), result.field_errors);
          return;
        }
        status.textContent = "本地核对通过，未提交、未发布。";
        validated = payload;
        message.textContent = "核对通过，允许一次离线模拟。";
        action("提交离线模拟", "simulate", () => send(false));
        const results = n("div", {class: "m2-result"});
        details(results, "核对结果", result, "validation.");
        body.append(results);
        if (document.activeElement === document.body) status.focus();
      } catch {
        if (active()) { status.textContent = ""; showError("核对失败，修改已保留，请重试。"); }
      } finally {
        if (active()) validate.disabled = false;
      }
    };
    undo.disabled = controls.every(c => !c.select.value);
    stage.before(n("div", {class: "m1p-actions"}, validate, undo));
    const latest = records.find(row => row.lifecycle_state === "CURRENT");
    const verified = latest && m2AttemptMatches(latest, view, latest.idempotency_key);
    const pendingAfterTerminal = verified && latest.outcome === terminal && pending && latest.idempotency_key !== pending;
    if (verified && !pendingAfterTerminal) {
      if (pending) sessionStorage.removeItem(pendingKey);
      const payload = latest.receipt?.envelope?.payload;
      if (!saved && payload) {
        for (const {name, path, select, values} of controls) {
          const value = path === "2.3.rows" ? payload.edits?.price_edits?.[name]
            : path === "2.1.title" ? payload.edits?.title_choice_id : payload.policy_selections?.[name];
          const code = JSON.stringify(value);
          if (values.has(code)) select.value = code;
        }
      }
    }
    if (records.some(row => row.outcome === accepted)) {
      lock(true);
      message.textContent = "已有成功模拟回执，未发布。禁止重复提交。";
    } else if (records.some(row => row.outcome === uncertain && !row.reuse_allowed)) {
      lock(true);
      message.textContent = "历史模拟结果未确定，禁止再次提交。";
    } else if (pendingAfterTerminal || (!latest && pending)) {
      lock(true);
      lookup(pending);
    } else if (verified) {
      settle(latest);
    } else if (latest) {
      unresolved(latest.idempotency_key, "回执未核实");
    } else message.textContent = "请先核对当前修改。";
    body.addEventListener("focusin", event => {
      if (event.target.dataset.focus && event.target !== summary) {
        focus = event.target.dataset.focus;
        persist();
      }
    }, {signal: listeners.signal});
    resume = () => {
      const target = Array.from(body.querySelectorAll("[data-focus]")).find(node => node.dataset.focus === focus);
      if (current() && target && root.getClientRects().length) target.focus();
    };
    persist();
    if ([entry, document.body, el("workspace")].includes(document.activeElement)) resume();
  }
  return {
    root,
    invalidate() {
      collapse();
      root.hidden = true;
      window.m3Workspace?.detach(root);
    },
    sync(value, fence) {
      collapse();
      draft = value;
      token = fence;
      profile = context.session?.profile;
      root.hidden = !draft.drafts?.length;
      window.m3Workspace?.sync(root, fence, live, draft);
      if (!root.hidden && profile && read(index())) open(false);
    },
  };
}
