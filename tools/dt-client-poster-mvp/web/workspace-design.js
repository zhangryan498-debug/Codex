
"use strict";

(() => {
  const capabilityNames = {language: "语言", vision: "视觉理解", image: "图片生成", video: "视频生成"};
  const sources = {official: "官方参考", interface: "接口返回 · 本机替身", manual: "手动填入 · 未验证"};
  const purposes = ["language", "image", "video"];
  const demoScenarios = new Set(["demo-local-ok", "demo-local-empty", "demo-local-denied", "demo-local-failed"]);
  let snapshot = null;
  let returnView = null;
  let pending = false;
  let reconnect = null;
  let draftedProduct = false;
  let sourcePreview = null;

  const customerStates = {
    not_connected: "尚未在本机选定模型。",
    pending: "请切换到刚打开的 Windows 本机连接窗口。",
    ready: "已在本机选定语言模型。当前账号权限未验证，可回原草稿。",
    cancelled: "本机窗口已取消。商品草稿已保留，可重新打开。",
    consumed: "本次凭据已交给已启动的任务。下一次使用请重新连接。",
    expired: "本机连接已到期。请重新打开连接窗口。",
    failed: "本机连接未完成。请确认 Windows 桌面可用后重试。"
  };
  let customerSnapshot = null;
  let customerBusy = false;
  let customerRefresh = null;
  let customerTimer = null;

  function renderCustomerSelection() {
    const providers = customerSnapshot?.providers || [];
    const hasPlan = customerSnapshot?.plan === "token-personal";
    const provider = el("mc-customer-provider");
    const plan = el("mc-customer-plan");
    const state = customerSnapshot?.connection?.state;
    const waiting = state === "pending";
    const selectedProvider = provider.value;
    const selectedPlan = plan.value;
    provider.replaceChildren(new Option("请选择供应商", ""));
    for (const entry of providers) provider.add(new Option(entry.label, entry.id));
    provider.value = providers.some((entry) => entry.id === selectedProvider) ? selectedProvider : "";
    plan.replaceChildren(new Option("请选择账户或套餐", ""));
    if (hasPlan && provider.value) plan.add(new Option("个人 Token Plan", "token-personal"));
    plan.value = selectedPlan || "";
    provider.disabled = providers.length === 0 || customerBusy || waiting;
    plan.disabled = !provider.value || customerBusy || waiting;
    el("mc-customer-connect").disabled = !provider.value || !plan.value || customerBusy || waiting || state === "ready";
    el("mc-customer-disconnect").hidden = state !== "ready";
    el("mc-customer-disconnect").disabled = customerBusy;
    const catalog = provider.value ? (customerSnapshot?.candidates || []).filter((entry) => entry.provider === provider.value) : [];
    el("mc-customer-candidates").replaceChildren(...(catalog.length ? catalog.map((entry) =>
      node("li", (entry.name || entry.id) + (entry.name && entry.name !== entry.id ? "（" + entry.id + "）" : "") +
        (entry.tools === "official_reference" ? " · 工具调用见官方说明" : " · 工具调用待验证")))
      : [node("li", provider.value ? "目前没有可显示的官方参考条目。" : "请选择供应商查看对应条目。")]));
  }

  function renderCustomer(data) {
    if (data?.customer !== true || !Object.hasOwn(customerStates, data.connection?.state)) {
      throw new Error("无法核对本机连接状态。请刷新本机状态后重试。");
    }
    customerSnapshot = data;
    if (data.protocol_fixture && customerModelWorkspace()) el("mode-badge").textContent = "本机协议替身";
    const {state, model_id: model} = data.connection;
    el("mc-customer-status").dataset.state = state;
    notice("mc-customer-status", customerStates[state], state === "failed");
    el("mc-customer-model").textContent = state === "ready" && model
      ? model + " · 本机已选，账号权限未验证" : "尚未选定语言模型";
    renderCustomerSelection();
    updateNeeds();
    if (state === "pending") customerTimer = setTimeout(reloadCustomer, 700);
  }

  function reloadCustomer() {
    if (!customerModelWorkspace() || customerBusy) return;
    if (customerRefresh) return customerRefresh;
    clearTimeout(customerTimer);
    customerRefresh = request("/api/model-workspace").then(renderCustomer).catch(() => {
      customerSnapshot = null;
      el("mc-customer-status").dataset.state = "unavailable";
      notice("mc-customer-status", "无法读取本机连接状态。请点「刷新本机状态」重试。", true);
      renderCustomerSelection();
      updateNeeds();
    }).finally(() => { customerRefresh = null; });
    return customerRefresh;
  }

  async function changeCustomer(action, payload) {
    if (customerBusy) return;
    customerBusy = true;
    clearTimeout(customerTimer);
    renderCustomerSelection();
    let failed = false;
    try {
      if (customerRefresh) await customerRefresh;
      await request("/api/model-workspace/" + action, payload);
    } catch {
      failed = true;
    } finally {
      customerBusy = false;
      renderCustomerSelection();
    }
    await reloadCustomer();
    if (failed && customerSnapshot?.connection?.state !== "pending") {
      notice("mc-customer-status", "未能完成操作。请确认 Windows 本机窗口状态后重试。", true);
    }
  }

  function updateCustomerNeeds() {
    const connection = customerSnapshot?.connection;
    const ready = connection?.state === "ready" && connection?.model_id;
    el("workspace-model-shortcut").textContent = ready ? "已在本机选定语言模型" : "还未在本机选定语言模型";
    el("workspace-language-need").textContent = ready ? connection.model_id + " · 账号权限未验证" : "连接支持工具调用的语言模型后再开始任务";
    const newImage = el("workspace-image-new").checked;
    el("workspace-image-gate").hidden = !newImage;
    el("workspace-image-summary").textContent = newImage ? "新图生成暂不可用" : "可使用现有商品图";
    el("workspace-image-need").textContent = "当前本人模式暂未接入图片生成。可以换用现有商品图，也可以稍后再做。";
    const newVideo = el("workspace-video-new").checked;
    const douyinReview = Boolean(el("workspace-video-douyin-review")?.checked);
    el("workspace-video-local").hidden = newVideo || douyinReview;
    el("workspace-video-cloud").hidden = !newVideo || douyinReview;
    if (el("workspace-video-douyin")) el("workspace-video-douyin").hidden = !douyinReview;
    el("workspace-video-need").textContent = "当前本人模式暂未接入视频生成。可用现有视频继续剪辑。";
  }

  el("mc-customer-provider").addEventListener("change", () => {
    el("mc-customer-plan").value = "";
    renderCustomerSelection();
  });
  el("mc-customer-plan").addEventListener("change", renderCustomerSelection);
  el("mc-customer-form").addEventListener("submit", (event) => {
    event.preventDefault();
    if (!event.isTrusted || !customerModelWorkspace() || el("mc-customer-connect").disabled) return;
    changeCustomer("native-connect", {provider: el("mc-customer-provider").value, plan: el("mc-customer-plan").value});
  });
  el("mc-customer-disconnect").addEventListener("click", (event) => {
    if (event.isTrusted && customerModelWorkspace()) changeCustomer("native-disconnect", {});
  });
  el("mc-customer-refresh").addEventListener("click", reloadCustomer);


  function node(tag, content, className) {
    const out = document.createElement(tag);
    if (content) out.textContent = content;
    if (className) out.className = className;
    return out;
  }

  function control(content, run, className = "button outline") {
    const out = node("button", content, className);
    out.type = "button";
    out.addEventListener("click", run);
    return out;
  }

  function accountConfiguration(account) {
    const provider = snapshot?.providers.find((item) => item.id === account?.provider);
    return {provider, plan: provider?.plans.find((item) => item.id === account?.plan)};
  }

  function activePlan() {
    return accountConfiguration({provider: el("mc-provider").value, plan: el("mc-plan").value}).plan;
  }

  function currentModel(purpose) {
    const saved = snapshot?.assignments[purpose];
    const account = snapshot?.accounts.find((item) => item.id === saved?.account_id);
    const model = account?.models.find((item) => item.id === saved?.model_id);
    return model ? {account, model} : null;
  }

  function providerChange(keepPlan = null) {
    const provider = snapshot?.providers.find((entry) => entry.id === el("mc-provider").value);
    const plans = provider?.plans || [];
    el("mc-plan").replaceChildren(...plans.map((plan) => new Option(plan.label, plan.id)));
    if (plans.some((plan) => plan.id === keepPlan)) el("mc-plan").value = keepPlan;
    planChange();
  }

  function planChange() {
    const plan = activePlan();
    if (!plan) return;
    el("mc-workspace-field").hidden = !plan.needs_workspace;
    el("mc-workspace").required = plan.needs_workspace;
    el("mc-key").value = "";
    let text = "";
    if (plan.source === "official") {
      text = "使用官方套餐目录，当前账号权限未验证。此处无已核实的按 Key 查目录接口。";
    } else if (plan.needs_workspace) {
      text = "北京工作空间的官方接口可返回目录和能力。授权清单需另查，本预览用替身且没有验证真实调用。";
    } else {
      text = "官方接口可返回目录。目录权限、推理权限和费用需分别核实。能力标注还需参考官方模型文档。";
    }
    el("mc-plan-hint").textContent = text + " " + plan.billing + "。本机替身无费用。";
  }

  function assignments() {
    for (const purpose of purposes) {
      const select = el("mc-assign-" + purpose);
      const original = currentModel(purpose);
      const values = [new Option("暂不配置", "")];
      for (const account of snapshot.accounts) {
        for (const model of account.models) {
          if (!model.capabilities.includes(purpose)) continue;
          const entry = new Option(account.label + " · " + model.name, account.id + ":" + model.id);
          if (purpose === "language" && !model.runnable) {
            entry.disabled = true;
            entry.textContent += "（工具调用待验证）";
          }
          values.push(entry);
        }
      }
      select.replaceChildren(...values);
      if (original) select.value = original.account.id + ":" + original.model.id;
      select.disabled = false;
    }
    const language = currentModel("language");
    el("mc-language-note").textContent = language?.model.runnable
      ? "已选本机替身，可在预览中测试工具调用。真实账号未验。"
      : "请选可做本机工具调用预检的语言模型。";
    el("mc-image-note").textContent = currentModel("image") ? "已保存配置。预览没有真实生图适配。" : "生成新图时才用。";
    el("mc-video-note").textContent = currentModel("video") ? "已保存配置。预览没有真实视频生成适配。" : "生成新镜头时才用。";
  }

  function useAccountAgain(account) {
    el("mc-provider").value = account.provider;
    providerChange(account.plan);
    el("mc-workspace").value = account.workspace;
    el("mc-label").value = account.label;
    reconnect = account;
    el("mc-key").focus();
    notice("mc-connect-status", "已填入此账户信息。点击连接会刷新预览目录。");
  }

  function modelDetails(model) {
    const row = node("tr");
    const capabilities = model.capabilities.map((key) => capabilityNames[key]);
    const capability = capabilities.length > 1 ? "多能力 · " + capabilities.join("、") : capabilities[0] || "未知";
    const tool = model.tools === "catalog" ? "有参考支持" : "待验证";
    for (const value of [model.name, capability, sources[model.source], tool]) row.append(node("td", value));
    return row;
  }

  function accountRow(account) {
    const {provider, plan} = accountConfiguration(account);
    const row = node("article", "", "ws-account");
    const heading = node("div", "", "ws-intro-row");
    const info = node("div");
    info.append(node("h4", account.label), node("p", provider.label + " · " + plan.label + " · " + sources[account.source], "muted"));
    const actions = node("div", "", "ws-actions");
    if (account.source === "interface") actions.append(control("重新连接", () => useAccountAgain(account)));
    const remove = control("删除账户", () => {
      if (window.confirm("删除本机账户配置并清除相应用途？")) {
        change("remove", {account_id: account.id}, "mc-connect-status", "账户配置已删除。");
      }
    }, "button danger");
    remove.dataset.modelRemove = account.id;
    actions.append(remove);
    heading.append(info, actions);
    row.append(heading);
    if (account.status === "mock_empty") {
      row.append(node("p", "接口返回空目录。请检查工作空间或目录权限，也可手动记录一个模型编号。", "ws-help"));
    }
    if (account.models.length) {
      const list = node("details", "", "ws-model-list");
      list.append(node("summary", "查看 " + account.models.length + " 个目录条目"));
      const wrap = node("div", "", "table-wrap");
      const table = node("table");
      const header = node("tr");
      for (const label of ["模型", "能力", "来源", "工具调用"]) {
        const th = node("th", label);
        th.scope = "col";
        header.append(th);
      }
      const head = node("thead");
      head.append(header);
      const body = node("tbody");
      body.append(...account.models.map(modelDetails));
      table.append(head, body);
      wrap.append(table);
      list.append(wrap);
      row.append(list);
    }
    const form = node("form", "", "ws-manual");
    form.dataset.account = account.id;
    const field = node("input");
    field.name = "model_id";
    field.type = "text";
    field.required = true;
    field.maxLength = 128;
    field.placeholder = "手动填写模型编号";
    field.setAttribute("aria-label", account.label + " 的手动模型编号");
    const submit = node("button", "添加未验证模型", "button outline");
    submit.type = "submit";
    submit.dataset.modelManual = "";
    form.append(field, submit);
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      change("manual", {account_id: account.id, model_id: field.value.trim()},
        "mc-connect-status", "已记录手动模型。真实能力和调用权限待验证。");
    });
    row.append(form);
    return row;
  }

  function updateSnapshot(data) {
    snapshot = data;
    if (!el("mc-provider").options.length) {
      el("mc-provider").replaceChildren(...snapshot.providers.map((entry) => new Option(entry.label, entry.id)));
      providerChange();
    }
    el("mc-provider").disabled = false;
    el("mc-plan").disabled = false;
    el("mc-account-empty").hidden = snapshot.accounts.length > 0;
    el("mc-accounts").replaceChildren(...snapshot.accounts.map(accountRow));
    assignments();
    updateNeeds();
  }

  async function reloadModels() {
    try {
      updateSnapshot(await request("/api/model-workspace"));
      el("mc-connect").disabled = false;
    } catch (error) {
      notice("mc-connect-status", error.message || "无法读取账户。请确认本机工作台正在运行，再刷新页面。", true);
      updateNeeds();
    }
  }

  const fixes = {
    catalog_denied: "请核对套餐或工作空间的目录读取权限，再点连接。也可以记录模型编号供核查。",
    catalog_failed: "请核对连接参数后重试，已保存的账户仍可查看。",
    catalog_unsupported: "请选择正常替身以查看官方参考目录。",
    invalid_workspace: "请输入北京工作空间编号，例如 llm-demo123。",
    demo_credential_only: "请清空这栏，使用下方的测试替身选项。"
  };

  async function change(action, data, status, message) {
    if (pending) return;
    pending = true;
    el("mc-connect").disabled = true;
    try {
      updateSnapshot(await request("/api/model-workspace/" + action, data));
      notice(status, message);
    } catch (error) {
      notice(status, [error.message, fixes[error.code]].filter(Boolean).join(" "), true);
      if (snapshot && action === "assign") assignments();
    } finally {
      pending = false;
      el("mc-connect").disabled = !snapshot;
    }
  }

  let modelReturnFocus = null;
  function openModels(from) {
    returnView = from || null;
    modelReturnFocus = returnView ? document.activeElement : null;
    el("mc-return").hidden = !returnView;
    el("mc-return").textContent = from === "video" ? "返回视频任务" : "返回原任务";
    setPage("models", true);
  }

  let recentSignature = "";
  function renderRecent() {
    const tasks = context.jobs.slice(0, 4);
    const signature = JSON.stringify(tasks.map(task => [task.id, task.title, pageForTask(task), taskStatus(task)]));
    if (signature === recentSignature) return;
    recentSignature = signature;
    const list = el("workspace-recent");
    el("workspace-empty").hidden = tasks.length > 0;
    list.hidden = tasks.length === 0;
    const rows = tasks.map(task => {
      const item = node("article", "", "ws-task-row");
      const title = node("div");
      title.append(node("strong", task.title || "未命名任务"), node("small", viewLabels[pageForTask(task)], "muted"));
      const state = node("span", taskStatus(task), "ws-chip");
      const open = control(task.status === "ready" ? "查看结果" : "继续处理", event => {
        openTask(task.id, true, {control:event.currentTarget});
      });
      open.dataset.taskId = task.id;
      item.append(title, state, open);
      return item;
    });
    replaceTaskOpenRows(list, rows);
  }

  function renderProductState() {
    const task = context.task;
    const completed = task?.token_plan_acceptance?.state === "completed";
    const taskStatusForStep = ["awaiting_layout_review", "rendering", "ready"].includes(task?.status);
    const step = completed ? 4 : taskStatusForStep ? 3 : 2;
    el("poster-form").hidden = Boolean(task);
    el("poster-view").classList.toggle("ws-saved-product", Boolean(task));
    for (const item of document.querySelectorAll("[data-ws-step]")) {
      const number = Number(item.dataset.wsStep);
      item.classList.toggle("past", number < step);
      if (number === step) item.setAttribute("aria-current", "step");
      else item.removeAttribute("aria-current");
    }
    el("workspace-reset-product").hidden = !task;
    updateDraftActions();
    if (task) {
      el("workspace-product-subtitle").textContent = task.title + " · " + taskStatus(task);
    } else {
      el("workspace-product-subtitle").textContent = "保存商品照片和已确认的信息后，再开始制作。";
    }
  }

  const productDraftKey = "dt-workbench.product-draft.v1";
  let clearedProduct = null;

  function draftFields() {
    const regular = ["site", "product-title", "product-facts", "poster-product-ref", "product-file",
      "confirmed-poster-title", "confirmed-poster-subtitle", "poster-combined-detail",
      "workspace-image-existing", "workspace-image-new"].map(el);
    return regular.concat([...el("poster-combined-fields").querySelectorAll("input[id],select[id],textarea[id]")]);
  }

  function captureProduct() {
    return draftFields().map(field => [field.id, field.type === "file" ? [...field.files]
      : ["checkbox","radio"].includes(field.type) ? field.checked : field.value]);
  }

  function writeProductDraft() {
    try {
      if (!draftedProduct) sessionStorage.removeItem(productDraftKey);
      else {
        const input = captureProduct();
        sessionStorage.setItem(productDraftKey, JSON.stringify({
          fields: input.filter(([,value]) => !Array.isArray(value)),
          missingFiles: input.some(([,value]) => Array.isArray(value) && value.length > 0)
        }));
      }
    } catch {}
  }

  function applyProduct(input) {
    const saved = new Map(input);
    let filesRestored = true;
    for (const field of draftFields()) {
      const value = saved.get(field.id);
      if (field.type === "file" && Array.isArray(value)) {
        filesRestored = setInputFiles(field, value) && filesRestored;
      } else if (["checkbox","radio"].includes(field.type) && typeof value === "boolean") field.checked = value;
      else if (field.type !== "file" && typeof value === "string") field.value = value;
    }
    showSource();
    updateCombinedForm();
    updateLocalPreview();
    return filesRestored;
  }

  function restoreProductDraft() {
    try {
      const raw = sessionStorage.getItem(productDraftKey);
      const saved = raw ? JSON.parse(raw) : null;
      if (!Array.isArray(saved?.fields)) return;
      applyProduct(saved.fields);
      draftedProduct = true;
      notice("workspace-draft-status", saved.missingFiles
        ? "已恢复草稿文字。刷新前未保存的图片请重新选择。"
        : "已恢复本页未保存的草稿。");
    } catch {}
  }

  function resetProductForm() {
    el("poster-form").reset();
    context.fixture = null;
    context.draftRevision += 1;
    draftedProduct = false;
    showSource();
    updateCombinedForm();
    updateLocalPreview();
    writeProductDraft();
  }

  function updateDraftActions() {
    el("workspace-new-product").textContent = draftedProduct ? "继续商品草稿" : "新建商品任务";
    el("workspace-reset-product").textContent = draftedProduct ? "继续未保存草稿" : "新建商品任务";
    el("workspace-clear-product").hidden = !draftedProduct;
    el("workspace-undo-product").hidden = !clearedProduct;
  }

  function newProduct() {
    if (context.submitting) {
      setPage("poster", true);
      notice("poster-status", "正在保存这份商品资料…");
      return;
    }
    stopPolling();
    context.task = null;
    context.version = null;
    if (!draftedProduct && !clearedProduct) resetProductForm();
    renderResult();
    notice("poster-status");
    setPage("poster", true);
    renderProductState();
    updateNeeds();
    el("product-title").focus();
  }

  function updateLocalPreview() {
    const image = el("workspace-source-preview");
    if (sourcePreview) URL.revokeObjectURL(sourcePreview);
    sourcePreview = null;
    const file = el("product-file").files[0];
    if (file && /\.(png|jpe?g)$/i.test(file.name) && file.size <= 4 * 1024 * 1024) {
      sourcePreview = URL.createObjectURL(file);
      image.src = sourcePreview;
      image.hidden = false;
    } else {
      image.removeAttribute("src");
      image.hidden = true;
    }
  }


  const v2Catalogs = {
    not_requested: "尚未获取可用模型。",
    loading: "正在获取此账户的模型目录。",
    listed: "接口已返回目录。目录条目和模型实际调用权限分别确认。",
    empty: "接口返回空名单。检查工作空间或账户，也可手动记录模型编号。",
    denied: "供应商拒绝读取目录。请核对账号、Key 和工作空间权限后重试。",
    unsupported: "此连接方式没有可用的账号目录查询。可查看官方参考或手动记录。",
    failed: "目录获取失败。核对连接参数后可重试。"
  };
  const v2Credentials = {
    ready: "已在本机输入 Key。点击「获取可用模型」才会向供应商查询目录。",
    not_connected: "本机暂无有效 Key。",
    pending: "请在 Windows 本机窗口输入 Key 或取消。",
    cancelled: "已取消本机输入，草稿与已保存的用途仍可查看。",
    failed: "本机输入未完成。请确认 Windows 桌面可用后重试。"
  };
  const v2ConnectionIssues = {
    token_plan_direct_disabled: "此连接方式暂不支持该套餐地址，请核对服务地址和连接方式。",
    catalog_protocol_mismatch: "地址与所选协议不匹配。请按供应商文档核对协议和基础地址。",
    invalid_catalog_endpoint: "无法使用该地址。请填写所选协议的 HTTPS 基础地址，地址里不要包含 /models、参数或凭据。",
    native_window_unavailable: "本机输入窗未能启动。请确认正在运行工作台的 Windows 桌面会话可用，然后重新打开输入窗。",
    native_window_active: "已有一个 Windows 输入窗在等待操作。请先完成或关闭该窗口。",
    desktop_required: "当前 Windows 会话无法显示输入窗。请回到运行工作台的 Windows 桌面，再打开输入窗。",
    connection_expired: "上一次本机连接已过期。请重新打开输入窗，输入 Key 后再点「获取可用模型」。",
    credential_prompt_expired: "本机输入窗等待超时。请重新打开输入窗；账户设置和任务草稿仍可继续使用。",
    worker_closed: "本机连接已关闭。请重新打开输入窗，输入 Key 后再获取模型。",
    native_key_required: "当前没有可用的本机 Key。请重新打开输入窗，输入 Key 后再获取模型。",
    model_workspace_origin: "请回到本机工作台的「模型连接」页面发起操作。",
    credential_launch_timeout: "本机输入窗未能及时启动，已结束等待。请回到运行工作台的 Windows 桌面重新打开输入窗。",
    unsafe_endpoint: "供应商地址未通过安全检查。请核对官方 HTTPS 基础地址。",
    non_public_endpoint: "此地址未解析到公开的供应商服务。请核对官方 HTTPS 基础地址。"
  };
  const v2SubscriptionEndpoint = /(?:token[-_.]?plan|coding[-_.]?plan|claude[-_.]?code|(?:^|[./-])coding(?:[./-]|$))/i;
  const v2Purposes = {language: "语言与工具调用", image: "图片生成", video: "视频生成"};
  let v2Snapshot = null;
  let v2AccountsSignature = "";
  let v2Request = null;
  let v2Timer = null;
  let v2WindowAccountId = null;
  let v2WindowPollUntil = null;
  const v2WindowPollDurationMs = 140_000;

  function v2Method() {
    const provider = v2Snapshot?.providers.find((item) => item.id === el("mc-v2-provider").value);
    return provider?.methods.find((item) => item.id === el("mc-v2-method").value);
  }

  function v2EndpointIssue(method, input) {
    if (!method?.base_required || !input) return null;
    const unchecked = input.replace(/^[a-z][a-z0-9+.-]*:\/\//i, "").split(/[?#]/, 1)[0];
    if (v2SubscriptionEndpoint.test(unchecked)) return "token_plan_direct_disabled";
    let endpoint;
    try {
      endpoint = new URL(input);
    } catch {
      return "invalid_catalog_endpoint";
    }
    const path = endpoint.pathname.replace(/\/+$/, "");
    if (!input.startsWith("https://") || endpoint.port || endpoint.username || endpoint.password ||
        /[?#]/.test(input) || path.endsWith("/models") || !endpoint.hostname.includes(".")) {
      return "invalid_catalog_endpoint";
    }
    const anthropicPath = /\/apps\/anthropic(?:\/v1)?$/i.test(path);
    const openAIPath = /\/compatible-mode\/v1$/i.test(path);
    if ((method.id === "openai-compatible" && (anthropicPath || endpoint.hostname === "api.anthropic.com")) ||
        (method.id === "anthropic-compatible" && (openAIPath || endpoint.hostname === "api.openai.com"))) {
      return "catalog_protocol_mismatch";
    }
    return null;
  }

  function v2BeijingPlan(method, value) {
    const available = v2Snapshot?.providers.find(item => item.id === "bailian")?.methods.find(item => item.id === "personal-token-plan");
    return available?.catalog === "supported" && el("mc-v2-provider").value === "custom" &&
      method?.id === "openai-compatible" && /^https:\/\/token-plan\.cn-beijing\.maas\.aliyuncs\.com\/compatible-mode\/v1\/?$/i.test(value);
  }

  function v2UpdateEndpoint(method) {
    const field = el(method?.workspace_required ? "mc-v2-workspace" : "mc-v2-base-url");
    const value = field.value.trim();
    const reserved = method?.workspace_required && /^(?:token-plan|coding-plan|coding)$/i.test(value);
    const useBeijing = v2BeijingPlan(method, value);
    const issue = reserved ? "token_plan_direct_disabled" : useBeijing ? null : v2EndpointIssue(method, value);
    notice("mc-v2-endpoint-status", issue ? v2ConnectionIssues[issue] : "", Boolean(issue));
    if (issue) field.setAttribute("aria-invalid", "true");
    else field.removeAttribute("aria-invalid");
    el("mc-v2-open").textContent = method?.catalog === "unsupported" ? "记录账户配置" : "输入 API Key";
    el("mc-v2-open").disabled = !method || method.catalog === "blocked" || Boolean(v2Request) || Boolean(issue) ||
      Boolean(v2Snapshot?.accounts.some((account) => account.credential === "pending"));
    return issue;
  }

  function v2SelectSetup() {
    const providerSelect = el("mc-v2-provider");
    const methodSelect = el("mc-v2-method");
    const providers = v2Snapshot?.providers || [];
    const provider = providers.find((item) => item.id === providerSelect.value);
    const methodId = methodSelect.value;
    setOptions(providerSelect, [["", "请选择供应商"], ...providers.map((entry) => [entry.id, entry.label])], provider?.id || "");
    setOptions(methodSelect, [["", "请选择连接方式"], ...(provider?.methods || []).map((entry) => [entry.id, entry.label])],
      provider?.methods.some((entry) => entry.id === methodId) ? methodId : "");
    providerSelect.disabled = !providers.length;
    methodSelect.disabled = !provider;
    const method = v2Method();
    el("mc-v2-base-field").hidden = !method?.base_required;
    el("mc-v2-base-url").required = Boolean(method?.base_required);
    el("mc-v2-workspace-field").hidden = !method?.workspace_required;
    el("mc-v2-workspace").required = Boolean(method?.workspace_required);
    el("mc-v2-method-detail").textContent = method ? [method.protocol && "协议 " + method.protocol, method.endpoint && "目录 " + method.endpoint, method.detail].filter(Boolean).join("。") : "先选择供应商和连接方式。";
    const references = Array.isArray(method?.reference) ? method.reference : [];
    el("mc-v2-reference").hidden = !references.length;
    el("mc-v2-reference-list").replaceChildren(...references.map((entry) => {
      const item = node("li", entry.label || entry.id);
      if (entry.url && entry.url.startsWith("https://")) {
        const link = node("a", entry.label);
        link.href = entry.url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        item.replaceChildren(link);
      }
      return item;
    }));
    v2UpdateEndpoint(method);
  }

  // cli-sub-gating:start (pure; tests/workbench/verify_cli_model_connections_ui.py evaluates this block as shipped)
  const cliProvider = "cli-subscription";
  const cliSignInStates = ["not_logged_in", "wrong_auth_method", "login_unknown"];
  function cliView(account, picked, strings) {
    const probe = account?.probe || null;
    const known = probe && Object.prototype.hasOwnProperty.call(strings.probeStates, probe.state);
    const state = probe ? (known ? probe.state : "error") : null;
    const selected = Boolean(picked && picked.provider === cliProvider && picked.account_id === account?.id);
    const execution = selected ? picked.execution : "not_wired";
    const forcible = state === "login_unknown" && execution === "cli_login_unknown_forcible";
    return {
      state, detecting: !probe,
      installText: !probe ? "正在检测本机命令行工具，检测不消耗订阅额度。"
        : probe.installed ? "已安装" + (probe.version ? " · 版本 " + probe.version : "") : "未检测到安装",
      statusText: state ? strings.probeStates[state] : "检测中，请稍候。",
      terminalSignIn: cliSignInStates.includes(state),
      showTest: forcible,
      uncertainty: forcible ? strings.notices.login_unknown_uncertainty : "",
      canSubmit: selected && (execution === "cli_session_confirmed" || forcible),
      confirmRequired: forcible
    };
  }
  function cliPurposeAccounts(accounts, purpose) {
    return (Array.isArray(accounts) ? accounts : []).filter((account) => purpose === "language" || account?.provider !== cliProvider);
  }
  function cliModelSource(model) {
    return {listed: "命令行列出", curated: "推荐清单 · 未验证", manual: "手动填入准确 ID · 未验证"}[model?.source] || "来源未知 · 未验证";
  }
  function cliStoredReason(error, strings) {
    return strings && typeof error === "string" && error.indexOf("cli_") === 0 ? strings.storedReasonText(error) : null;
  }
  function cliProbeCurrent(pending, accountId, token, generation) {
    return pending.get(accountId) === token && token.generation === generation;
  }
  function cliTaskGate(assignment) {
    const cli = assignment?.provider === cliProvider;
    const execution = cli ? assignment.execution : null;
    return {cli, allowed: execution === "cli_session_confirmed" || execution === "cli_login_unknown_forcible",
      confirmRequired: execution === "cli_login_unknown_forcible"};
  }
  function cliTaskRunnable(purpose, assignment, supported) {
    if (assignment?.provider === cliProvider) return purpose === "language" && cliTaskGate(assignment).allowed;
    return Boolean(assignment) && supported.has(assignment.execution);
  }
  const cliStopOpenStates = ["submitting", "submitted", "pending", "unknown"];
  function cliLanguageRecord(operation) {
    return operation?.purpose === "language" && typeof operation.submission_may_have_started === "boolean";
  }
  function cliStopEligible(operation) {
    return cliLanguageRecord(operation) && cliStopOpenStates.includes(operation.state);
  }
  function cliSubmissionNotice(operation) {
    return operation?.state === "failed" && operation.submission_may_have_started === true;
  }
  function cliStopPath(taskId, operationId) {
    return "/api/tasks/" + encodeURIComponent(taskId) + "/provider-operations/" + encodeURIComponent(operationId) + "/stop";
  }
  function cliStopBody() {
    return {approved: true};
  }
  function cliStopRecord(response, operation) {
    if (!response || typeof response !== "object" || Array.isArray(response) || !operation) return null;
    return response.id === operation.id && response.purpose === "language" && response.account_id === operation.account_id &&
      response.model_id === operation.model_id && typeof response.state === "string" ? response : null;
  }
  function cliStopAnnouncement(record, strings) {
    if (record.state === "succeeded") return "文案已在停止前完成，结果已保留。";
    if (record.state !== "failed") return "已发送停止请求。请刷新本机回执核对状态。";
    if (record.error === "cli_cancelled") return "已停止这次文案生成。";
    return cliStoredReason(record.error, strings) || strings.storedReasonText(record.error);
  }
  function cliStopApply(operations, record) {
    return operations.map((entry) => entry.id === record.id ? record : entry);
  }
  const cliStopErrors = {
    invalid_payload: "本机未接受这次停止请求，任务记录未改动。请刷新本机回执后再试。",
    approval_required: "停止请求缺少确认，任务记录未改动。请刷新本机回执后再试。",
    missing_task: "本机找不到这个任务，可能已被移除。请返回任务列表后重新打开。",
    missing_operation: "本机找不到这条请求记录。请刷新本机回执，核对最新状态。",
    method_not_allowed: "本机不接受这种停止方式，任务记录未改动。请刷新页面后再试。",
    not_found: "当前本机服务还不能停止这条请求。请刷新页面后再试。",
    LOCAL_UNREACHABLE: "暂未收到本机响应，无法确认是否已停止。请刷新本机回执核对状态。"
  };
  const cliStopFallback = "未能确认是否已停止。请刷新本机回执核对状态，避免重复提交。";
  function cliStopErrorText(code, strings) {
    if (code === "not_cli_language_operation") return strings.requestErrors.not_cli_language_operation;
    return Object.prototype.hasOwnProperty.call(cliStopErrors, code) ? cliStopErrors[code] : cliStopFallback;
  }
  // cli-sub-gating:end

  function cliAttemptId() {
    return Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) => byte.toString(16).padStart(2, "0")).join("");
  }

  const cliPending = new Map();
  const cliAutoDetected = new Set();
  let cliGeneration = 0;

  const cliMissingText = "命令行订阅提示文字未能加载，请刷新页面后重试。";
  const cliMissingStrings = {
    probeStates: Object.fromEntries(["not_installed", "version_unsupported", "not_logged_in", "wrong_auth_method", "login_unknown",
      "session_confirmed", "busy", "offline", "error"].map((key) => [key, cliMissingText])),
    notices: {login_unknown_uncertainty: cliMissingText, submission_may_have_started: cliMissingText},
    requestErrors: {not_cli_language_operation: cliMissingText},
    outcomeText: () => cliMissingText, storedReasonText: () => cliMissingText
  };

  function cliStrings() {
    return window.DTCliSubscriptionStrings || cliMissingStrings;
  }

  function cliAssignmentNote(assignment) {
    if (assignment.execution === "cli_session_confirmed") return "已保存。订阅登录已确认，可用于文案任务。";
    if (assignment.execution === "cli_login_unknown_forcible") return "已保存。登录状态未确认：验证或提交前需本人确认，可能消耗订阅额度。";
    if (assignment.state === "capability_unverified") return "已保存。所选模型当前不可用，已保留原选择，未自动替换。";
    return "已保存。请在账户下重新检测命令行工具后再使用。";
  }

  async function cliDetect(accountId, refresh) {
    if (!v2ModelWorkspace()) return;
    const token = {generation: cliGeneration};
    cliPending.set(accountId, token);
    v2Render();
    let snapshot = null;
    let failure = null;
    try {
      snapshot = await request("/api/model-workspace/cli-detect", refresh ? {account_id: accountId, refresh: true} : {account_id: accountId});
    } catch (error) {
      failure = error;
    }
    if (pending_is_stale(accountId, token)) return;
    cliPending.delete(accountId);
    if (token.generation !== cliGeneration || v2Request) {
      v2Render();
      return;
    }
    if (snapshot) {
      try {
        v2SetSnapshot(snapshot);
        const account = v2Snapshot.accounts.find((item) => item.id === accountId);
        if (refresh && account) notice("mc-v2-status", account.label + "：" + cliView(account, null, cliStrings()).statusText);
      } catch {
        notice("mc-v2-status", cliStrings().outcomeText("failed"), true);
      }
    } else {
      notice("mc-v2-status", cliStrings().outcomeText(failure?.code), true);
    }
    v2Render();
  }

  function pending_is_stale(accountId, token) {
    return cliPending.get(accountId) !== token;
  }

  async function cliTest(account, picked) {
    const confirmText = "验证会通过订阅账号向 " + picked.model_id + " 发送一段示例文字，可能消耗订阅额度。确认验证？";
    if (!window.confirm(confirmText)) return;
    const token = {generation: cliGeneration};
    cliPending.set(account.id, token);
    v2Render();
    try {
      const snapshot = await request("/api/model-workspace/cli-test",
        {account_id: account.id, model_id: picked.model_id, cli_revision: picked.cli_revision, approved: true});
      if (cliProbeCurrent(cliPending, account.id, token, cliGeneration)) {
        v2SetSnapshot(snapshot);
        notice("mc-v2-status", "连接验证已返回有效结果。");
      }
    } catch (error) {
      notice("mc-v2-status", cliStrings().outcomeText(error?.code), true);
    } finally {
      if (cliPending.get(account.id) === token) cliPending.delete(account.id);
      v2Render();
    }
  }

  function cliAutoDetect() {
    for (const account of v2Snapshot?.accounts || []) {
      if (account.provider !== cliProvider || account.probe || cliAutoDetected.has(account.id) || cliPending.has(account.id)) continue;
      cliAutoDetected.add(account.id);
      cliDetect(account.id, false);
    }
  }

  function cliPanel(account) {
    const strings = cliStrings();
    const picked = v2Snapshot?.assignments?.language;
    const view = cliView(account, picked, strings);
    if (!window.DTCliSubscriptionStrings) view.showTest = false;
    const box = node("div", "", "cli-sub-panel");
    box.dataset.cliAccount = account.id;
    box.dataset.cliState = view.state || "detecting";
    box.append(node("p", view.installText, "muted"));
    const status = node("p", view.statusText, "cli-sub-state");
    status.id = "cli-sub-state-" + account.id;
    status.setAttribute("role", "status");
    status.setAttribute("aria-live", "polite");
    box.append(status);
    if (view.terminalSignIn) {
      box.append(node("p", "登录请在单独的终端窗口中用该工具自带的方式完成；工作台不会代为登录，也不读取登录凭据。", "ws-help"));
    }
    if (view.uncertainty) box.append(node("p", view.uncertainty, "notice cli-sub-uncertainty"));
    const actions = node("div", "", "ws-actions");
    const busy = Boolean(v2Request) || cliPending.has(account.id);
    const redetect = control("重新检测", (event) => {
      if (event.isTrusted) cliDetect(account.id, true);
    }, "button outline");
    redetect.dataset.v2Action = "cli-detect";
    redetect.dataset.accountId = account.id;
    redetect.disabled = busy;
    actions.append(redetect);
    if (view.showTest) {
      const test = control("验证连接（使用订阅额度）", (event) => {
        if (event.isTrusted) cliTest(account, picked);
      }, "button outline");
      test.dataset.v2Action = "cli-test";
      test.dataset.accountId = account.id;
      test.disabled = busy;
      actions.append(test);
    }
    const disconnect = v2StatusAction("断开本次连接", "close", {account_id: account.id}, account, "button outline");
    disconnect.disabled = busy;
    actions.append(disconnect);
    box.append(actions);
    return box;
  }

  function v2OptionKey(account, model) {
    return JSON.stringify([account, model]);
  }

  function v2ModelSource(model, account, ready) {
    // Effective synthetic provenance (model, account, purpose readiness, catalog_source) wins over every other label,
    // even when the snapshot is not a fixture. model.source falls back to account.catalog_source when omitted.
    const source = v2MediaPick(model?.source, account?.catalog_source);
    if (ready?.fixture || source === "fixture" || account?.catalog_source === "fixture"
      || model?.protocol_state === "protocol_fixture" || account?.protocol_state === "protocol_fixture") return "协议替身 · 合成条目";
    if (source === "manual") return "手动填入 · 未验证";
    if (source === "curated") return "官方参考 · 未验证";
    if (v2Snapshot.fixture) return "接口返回 · 本机替身";
    return source === "workspace" ? "接口返回 · 工作空间目录" : "接口返回 · 账户目录";
  }

  // One fixture verdict for Model Connections and task launch, so MIX snapshots never disagree.
  function v2EffectiveFixture(purpose, assignment, ready) {
    if (!assignment || purpose === "language") return false;
    const savedAccount = v2Snapshot?.accounts?.find((item) => item.id === assignment.account_id);
    const savedShared = savedAccount?.media_readiness?.[purpose] || {};
    const savedModel = savedAccount?.models?.find((item) => item.id === assignment.model_id);
    const resolvedReady = ready ?? (savedAccount
      ? v2MediaReadiness(savedAccount, savedModel || {id: assignment.model_id}, purpose) : null);
    return Boolean(resolvedReady?.fixture || assignment.source === "fixture"
      || assignment.protocol_state === "protocol_fixture" || savedAccount?.protocol_state === "protocol_fixture"
      || savedAccount?.source === "fixture" || savedAccount?.catalog_source === "fixture"
      || savedShared.protocol_state === "protocol_fixture" || savedShared.source === "fixture"
      || savedModel?.source === "fixture" || savedModel?.protocol_state === "protocol_fixture");
  }

  function v2Execution(purpose, assignment, ready) {
    if (!assignment) return "尚未选定模型。";
    if (assignment.provider === cliProvider) return cliAssignmentNote(assignment);
    const effectiveFixture = v2EffectiveFixture(purpose, assignment, ready);
    const state = {credential_required: "已保存。运行前请在本机重新连接账户。",
      catalog_required: "已保存。请重新获取此账户的目录。",
      capability_unverified: "已保存。此模型的能力和调用权限仍需验证。"}[assignment.state];
    if (state) return state;
    // S2: a Flow pick only claims runnable when this Workbench can actually launch it from a task.
    if (purpose !== "language" && (v2FlowProviders.has(assignment.provider) || assignment.execution === "flow_ready")
        && !flowLaunchable(purpose, assignment, ready)) {
      return effectiveFixture
        ? "已保存。当前为协议替身步骤，不会发起真实调用。商品任务暂未开放此用途的入口。"
        : "已保存。当前工作台尚未启用此用途的真实调用。";
    }
    if (purpose !== "language" && (["flow_ready", "runnable"].includes(assignment.execution)
      || assignment.runnable === true || assignment.readiness === "runnable")) {
      const synthetic = Boolean(v2Snapshot?.fixture || effectiveFixture || assignment.execution === "provider_fixture_ready");
      const quota = assignment.quota_summary ?? assignment.credit_quote;
      const quotaText = quota == null ? "" : "额度：" + (typeof quota === "object"
        ? Object.entries(quota).map(([key, value]) => key + " " + value).join("，") : quota) + "。";
      return "已保存，可在商品任务中确认后使用。" + quotaText
        + (synthetic ? "当前为协议替身步骤，不会发起真实调用。" : "每次生成前仍需本人确认，提交后无法取消。");
    }
    if (purpose !== "language" && assignment.execution === "provider_fixture_ready")
      return v2Snapshot?.fixture ? "已保存。可用本机替身验证此用途。" : "已保存。当前为协议替身步骤，不会发起真实调用。";
    if (purpose !== "language" && effectiveFixture) return "已保存。当前为协议替身步骤，不会发起真实调用。";
    if (assignment.execution === "token_plan_visual_ready") return "已保存。可在商品任务中确认使用此套餐，账号调用权限待验证。";
    if (assignment.execution === "token_plan_visual_fixture") return "已保存。可用本机替身预检商品任务。";
    if (assignment.execution === "provider_ready") return "已保存。此用途支持发起请求，账号推理权限待实际确认。";
    if (assignment.execution === "provider_fixture_ready" && v2Snapshot?.fixture) return "已保存。可用本机替身验证此用途。";
    if (assignment.execution === "fixture_ready" && v2Snapshot?.fixture) return "已保存，可在本机测试路由。真实调用未验证。";
    return purpose === "language"
      ? "已保存。工具调用和真实任务执行尚未验证。"
      : "已保存。当前工作台尚未启用此用途的真实调用。";
  }

  // v2-purpose-choices:start (pure; tests/workbench/verify-tokenplan-dropdowns.cjs evaluates this block as shipped)
  function v2PurposeChoices(account, purpose) {
    const all = Array.isArray(account?.models) ? account.models : [];
    const listed = account?.models_by_purpose?.[purpose];
    const models = Array.isArray(listed)
      ? listed.map((id) => all.find((model) => model.id === id) || {id, capabilities: [], source: "catalog"})
      : all.filter((model) => (model.capabilities || []).includes(purpose) || (model.manual_purposes || []).includes(purpose));
    const support = purpose === "language" ? null : account?.generation_capabilities?.[purpose];
    const disabled = Boolean(support && support.supported === false);
    return {models, disabled, reason: disabled ? support.reason || "此连接方式不支持该用途。" : ""};
  }
  // v2-purpose-choices:end

  // v2-media-readiness:start (pure; image/video only - language keeps v2PurposeChoices exactly as shipped)
  // One adapter over the centralized /api/model-workspace snapshot. Existing keys keep working
  // (generation_capabilities, assignments[*].state/execution, account.credential, model.source).
  // Candidate shared public keys, read only when present (Role 1 + Role 2 confirm before Slice 2):
  //   runnable | execution | readiness, reason | support_reason, source, protocol_state, caller_state,
  //   local_readiness, entitlement_state, last_outcome, input_modes, quota_summary | credit_quote.
  // A missing key never upgrades a row: Flow needs an explicit runnable === true.
  const v2FlowProviders = new Set(["google-flow", "gflow"]);
  const v2TokenPlanMethods = new Set(["personal-token-plan", "team-token-plan"]);
  const v2FlowUnsupported = /^(imagen[-_]?3[-_.]?5|imagen[-_]?4)/i;
  // Legacy-snapshot fallback only: routes already wired for ("bailian", "workspace-payg") when no readiness key is present.
  const v2WiredPayg = {image: ["wan2.6-t2i"], video: ["wan2.7-t2v", "wan2.7-t2v-2026-06-12"]};
  const v2MediaReasons = {
    token_plan_media_unsupported: "百炼 Token Plan 兼容端点不支持图片或视频生成。请使用单独的 DashScope API Key 或其他支持图片、视频生成的渠道。",
    entitlement_rejected: "服务商拒绝了此账号的调用权限。",
    caller_restricted: "当前调用方无权用此模型生成图片或视频。",
    cli_language_only: "本机订阅只支持语言任务。",
    not_wired: "当前工作台未接入此连接方式的图片或视频生成。请选择支持相应用途的连接。",
    credential_required: "需要在本机重新连接此账户后才能运行。",
    catalog_required: "需要重新获取此账户的目录。",
    flow_not_ready: "Google Flow 尚未就绪，暂不可选。",
    flow_logged_out: "Google Flow 未登录，请先在本机登录。",
    flow_busy: "Google Flow 配置正被其他任务占用，请稍后再试。",
    model_retired: "此模型已停用，不可选。",
    model_unsupported: "Google Flow 不支持此模型。",
    model_unavailable: "此模型当前不可用。",
    entitlement_unverified: "账号调用权限尚未验证。",
    protocol_fixture: "协议替身步骤，不会发起真实调用。",
  };
  function v2MediaPick(...values) {
    return values.find((value) => value !== undefined && value !== null && value !== "");
  }
  // Local-profile states that block at any level (account, account.media_readiness[purpose], model row).
  const v2LocalBlocks = {logged_out: "flow_logged_out", not_logged_in: "flow_logged_out", busy: "flow_busy", locked: "flow_busy",
    profile_busy: "flow_busy", profile_locked: "flow_busy", credential_required: "credential_required"};
  function v2MediaReadiness(account, model, purpose, today = new Date().toISOString().slice(0, 10)) {
    const row = model || {};
    const support = account?.generation_capabilities?.[purpose] || {};
    const shared = account?.media_readiness?.[purpose] || {};
    const state = row.readiness;
    const flowAccount = v2FlowProviders.has(account?.provider);
    const present = (value) => value !== undefined && value !== null && value !== "";
    // Blocks are read at every level; a positive decision is read only from the model row.
    const every = (key) => [account?.[key], shared[key], row[key]].filter(present);
    // Negative readiness/execution values at any level (account, purpose, row) block; ONLY row.runnable === true is positive.
    // execution ("flow_ready", "provider_ready", ...) and readiness (true, "runnable", {runnable: true}) never enable a row.
    const negativeState = (value) => value === false || ["not_wired", "unsupported"].includes(value) || value?.runnable === false;
    const notWiredState = (value) => ["not_wired", "unsupported"].includes(value) || ["not_wired", "unsupported"].includes(value?.state);
    const decision = row.runnable === false || every("readiness").some(negativeState)
      || every("execution").includes("not_wired") ? false : row.runnable === true ? true : undefined;
    const field = (key) => v2MediaPick(row[key], shared[key], account?.[key]) ?? null;
    const keys = {source: v2MediaPick(row.source, account?.catalog_source, "catalog"),
      protocol_state: field("protocol_state"), caller_state: field("caller_state"), local_readiness: field("local_readiness"),
      entitlement_state: field("entitlement_state"), last_outcome: field("last_outcome"), input_modes: field("input_modes"),
      quota: v2MediaPick(field("quota_summary"), field("credit_quote")) ?? null};
    keys.fixture = every("source").includes("fixture") || every("protocol_state").includes("protocol_fixture")
      || account?.catalog_source === "fixture";
    const detail = v2MediaPick(row.reason, row.support_reason, state?.reason, shared.reason);
    const verdict = (selectable, runnable, code, reason) => ({selectable, runnable, code,
      reason: reason || v2MediaReasons[code] || (selectable ? "" : v2MediaReasons.model_unavailable), ...keys});
    const block = (code, reason) => verdict(false, false, code, reason);
    // Hard invariant (v1.1-r1 D1-D3): Token Plan media is never runnable, whatever a row, prefix or manual entry claims.
    if (v2TokenPlanMethods.has(account?.method)) return block("token_plan_media_unsupported", support.reason);
    // 1. Blocking states at every level, before any positive path (a row-level "ready"/"ok" never overrides them).
    const caller = every("caller_state").find((value) => ["caller_restricted", "token_plan_media_unsupported"].includes(value));
    if (caller) return block(caller, detail);
    if (account?.provider === cliProvider) return block("cli_language_only");
    if (support.supported === false) return block("not_wired", support.reason);
    if (every("protocol_state").includes("unsupported") || every("execution").includes("not_wired")
      || every("readiness").some(notWiredState)) return block("not_wired", detail || support.reason);
    if (every("entitlement_state").includes("rejected_by_provider")) return block("entitlement_rejected", detail);
    // Retirement blocks at every level (account, account.media_readiness[purpose], model row).
    const retire = every("retires_on").concat(every("retire_date"), every("retiring_on"))[0];
    const retiredFlag = every("retired").includes(true) || every("retiring").includes(true)
      || every("lifecycle").some((value) => ["retired", "retiring"].includes(value));
    if (retiredFlag || retire)
      return block("model_retired", detail || (retire ? (String(retire) > today ? "此模型将于 " : "此模型已于 ") + retire + " 停用，不可选。" : ""));
    const local = every("local_readiness");
    const localBlock = local.map((value) => v2LocalBlocks[value]).find(Boolean);
    if (localBlock) return block(localBlock, detail);
    // Flow uses its local login, not the API-key window: every reported level must say "ready", and one must exist.
    if (flowAccount && (!local.length || local.some((value) => value !== "ready"))) return block("flow_not_ready", detail);
    // Account/purpose runnable may only block.
    if (account?.runnable === false || shared.runnable === false || decision === false)
      return block(every("caller_state").some((value) => value !== "ok") ? "caller_restricted" : "model_unavailable", detail);
    // 2. Positive decision comes only from the model row (protocol_state "wired" alone never enables a model).
    if (flowAccount) {
      if (v2FlowUnsupported.test(row.id || "")) return block("model_unsupported", detail);
      if (decision !== true) return block("flow_not_ready", detail);
    } else {
      const credentialReady = !account?.credential || account.credential === "ready";
      // Legacy fallback only when runnable, execution and readiness are ALL absent (a non-boolean runnable is a decision).
      const hasDecision = row.runnable !== undefined || row.execution !== undefined || row.readiness !== undefined;
      const legacy = !hasDecision && account?.provider === "bailian" && account?.method === "workspace-payg"
        && (v2WiredPayg[purpose] || []).includes(row.id) && (row.capabilities || []).includes(purpose);
      if (decision !== true && !legacy) return block("not_wired", detail);
      if (legacy && account?.credential !== "ready" || !credentialReady) return block("credential_required", detail);
    }
    if (keys.fixture && keys.entitlement_state === "unverified")
      return verdict(true, true, "protocol_fixture", v2MediaReasons.protocol_fixture + v2MediaReasons.entitlement_unverified);
    if (keys.entitlement_state === "unverified") return verdict(true, true, "entitlement_unverified");
    if (keys.fixture) return verdict(true, true, "protocol_fixture");
    return verdict(true, true, "ready");
  }
  // v2-media-readiness:end

  const v2SavedUnavailable = new Set(["credential_required", "catalog_required", "flow_not_ready", "caller_restricted",
    "model_retired", "model_unavailable", "token_plan_media_unsupported", "entitlement_rejected"]);
  const v2ReconnectCodes = new Set(["credential_required", "catalog_required", "flow_not_ready", "flow_logged_out", "flow_busy"]);

  function v2Repair(purpose, assignment, option, ready) {
    const note = el("mc-v2-note-" + purpose);
    let repair = el("mc-v2-repair-" + purpose);
    const code = !assignment ? "" : v2SavedUnavailable.has(assignment.state) ? assignment.state
      : !option || option.disabled ? ready?.code || "model_unavailable" : "";
    if (!repair) {
      repair = node("button", "修复此选择", "button outline ws-repair");
      repair.type = "button";
      repair.id = "mc-v2-repair-" + purpose;
      repair.setAttribute("aria-describedby", note.id);
      repair.addEventListener("click", () => {
        const status = el("mc-v2-assign-status");
        if (v2ReconnectCodes.has(repair.dataset.code)) {
          v2FocusProvider();
          status.textContent = "请在上方重新连接账户或刷新目录；已保存的" + v2Purposes[purpose] + "选择保持不变。";
        } else {
          el("mc-v2-assign-" + purpose).focus();
          status.textContent = "请改选可用模型，或选“暂不配置”清除；改选前已保存的" + v2Purposes[purpose] + "选择保持不变。";
        }
        status.hidden = false;
      });
      note.after(repair);
    }
    repair.dataset.code = code;
    repair.hidden = !code;
    repair.disabled = Boolean(v2Request);
    if (code) {
      const reason = (ready && !ready.selectable && ready.reason) || v2MediaReasons[code] || v2MediaReasons.model_unavailable;
      note.textContent = "已保存 " + assignment.model_id + "，当前不可用：" + reason + " 未自动替换。";
    }
  }

  function v2FocusProvider() {
    const provider = el("mc-v2-provider");
    const still = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    provider.scrollIntoView({block: "center", behavior: still ? "auto" : "smooth"});
    provider.focus({preventScroll: true});
  }

  function v2Assignments() {
    for (const purpose of purposes) {
      const select = el("mc-v2-assign-" + purpose);
      const assignment = v2Snapshot?.assignments[purpose];
      const media = purpose !== "language";
      const groups = [];
      const reasons = new Set();
      const readiness = new Map();
      let usable = 0;
      for (const account of cliPurposeAccounts(v2Snapshot?.accounts, purpose)) {
        const {models, disabled, reason} = v2PurposeChoices(account, purpose);
        if (reason) reasons.add(reason);
        if (!models.length) continue;
        const group = node("optgroup");
        group.label = account.label + (disabled ? " · 此连接不支持" : "");
        for (const model of models) {
          const capabilities = model.capabilities || [];
          const declaration = (model.manual_purposes || []).includes(purpose) && !capabilities.includes(purpose) ? " · 用途手填，待验证" : "";
          const inferred = model.capability_source === "catalog_inferred" ? " · 按编号推断用途" : "";
          const ready = media ? v2MediaReadiness(account, model, purpose) : null;
          const blocked = disabled || Boolean(ready && !ready.selectable);
          const status = ready?.reason && !disabled ? " · " + ready.reason : "";
          const option = new Option(model.id + " · " + (account.provider === cliProvider ? cliModelSource(model) : v2ModelSource(model, account, ready)) + inferred + declaration + (blocked ? " · 不可选" : "") + status,
            v2OptionKey(account.id, model.id));
          option.disabled = blocked;
          if (ready) {
            option.dataset.readiness = ready.code;
            readiness.set(option.value, ready);
            if (blocked && !disabled) reasons.add(ready.reason);
          }
          if (!blocked) usable += 1;
          group.append(option);
        }
        groups.push(group);
      }
      const support = purpose === "language" ? null : el("mc-v2-support-" + purpose);
      if (support) {
        support.textContent = [...reasons].join(" ");
        support.hidden = !reasons.size;
        const add = el("mc-v2-add-channel-" + purpose);
        add.hidden = !reasons.size || usable > 0;
        if (!add.dataset.wired) {
          add.dataset.wired = "1";
          add.addEventListener("click", v2FocusProvider);
        }
      }
      const selected = assignment ? v2OptionKey(assignment.account_id, assignment.model_id) : "";
      select.replaceChildren(new Option("暂不配置", ""), ...groups);
      let current = Array.from(select.options).find((option) => option.value === selected);
      if (selected && !current) {
        current = new Option(assignment.model_id + (assignment.provider === cliProvider
          ? " · 已保存，当前不可用（未自动替换）" : " · 已保存，需重新获取目录"), selected);
        current.disabled = true;
        select.add(current);
      }
      select.value = selected;
      select.disabled = Boolean(v2Request);
      el("mc-v2-note-" + purpose).textContent = v2Execution(purpose, assignment, readiness.get(selected));
      if (media) v2Repair(purpose, assignment, current, readiness.get(selected));
    }
  }

  function v2StatusAction(text, action, payload, account, style) {
    const button = control(text, (event) => {
      if (event.isTrusted) v2Change(action, payload);
    }, style);
    button.dataset.v2Action = action;
    button.dataset.accountId = account.id;
    button.disabled = Boolean(v2Request);
    return button;
  }



  function v2ModelList(account) {
    const details = node("details", "", "ws-model-list");
    details.append(node("summary", "查看 " + account.models.length + " 个模型"));
    const wrap = node("div", "", "table-wrap");
    const table = node("table");
    const head = node("thead");
    const header = node("tr");
    for (const title of ["模型", "已知能力", "来源", "验证状态"]) {
      const cell = node("th", title);
      cell.scope = "col";
      header.append(cell);
    }
    head.append(header);
    const body = node("tbody");
    for (const model of account.models) {
      const capabilities = model.capabilities.map((value) => capabilityNames[value]).filter(Boolean);
      if (model.vision === true && !capabilities.includes("视觉理解")) capabilities.push("视觉理解");
      const classification = capabilities.length > 1 ? "多能力 · " + capabilities.join("、") : capabilities[0] || "能力未知";
      const capabilitySource = {official_reference: "官方参考", provider_metadata: "目录标注", catalog_inferred: "按编号推断", manual: "手动标注"}[model.capability_source];
      const mediaPurposes = ["image", "video"].filter((key) => (model.capabilities || []).includes(key)
        || (model.manual_purposes || []).includes(key) || (account.models_by_purpose?.[key] || []).includes(model.id));
      const readyList = mediaPurposes.map((key) => v2MediaReadiness(account, model, key));
      const ready = readyList[0] || null;
      const sourceReady = readyList.find((item) => item.fixture) || ready;
      const verification = model.capabilities.includes("language") ? "调用权限及工具调用未验证"
        : !ready ? "调用权限未验证" : ready.selectable ? ready.reason || "调用权限未验证" : "不可选 · " + ready.reason;
      const row = node("tr");
      row.append(node("td", model.id), node("td", [classification, capabilitySource].filter(Boolean).join(" · ")),
        node("td", v2ModelSource(model, account, sourceReady)), node("td", verification));
      body.append(row);
    }
    table.append(head, body);
    wrap.append(table);
    details.append(wrap);
    return details;
  }

  function v2Manual(account) {
    const form = node("form", "", "ws-manual");
    form.dataset.v2Manual = account.id;
    const field = node("input");
    field.name = "model_id";
    field.required = true;
    field.maxLength = 128;
    field.placeholder = "填写模型编号";
    field.setAttribute("aria-label", account.label + " 的模型编号");
    const purpose = node("select");
    purpose.name = "purpose";
    purpose.required = true;
    purpose.setAttribute("aria-label", account.label + " 的模型用途");
    purpose.append(new Option("选择模型用途", ""), ...Object.entries(v2Purposes).filter(([key]) => account.provider !== cliProvider || key === "language").map(([key, label]) => new Option(label, key)));
    const submit = node("button", "记录未验证模型", "button outline");
    submit.type = "submit";
    submit.disabled = Boolean(v2Request);
    const guard = node("p", "", "notice");
    guard.id = "mc-v2-manual-guard-" + account.id;
    guard.setAttribute("role", "status");
    guard.hidden = true;
    purpose.setAttribute("aria-describedby", guard.id);
    const blockedReason = () => {
      if (!purpose.value || purpose.value === "language") return "";
      const listed = v2PurposeChoices(account, purpose.value).reason;
      if (listed) return listed;
      if (v2TokenPlanMethods.has(account?.method)
        || ["caller_restricted", "token_plan_media_unsupported"].includes(account?.caller_state)) return v2MediaReasons.token_plan_media_unsupported;
      if (v2FlowProviders.has(account?.provider)) return "Google Flow 模型只能从已就绪的目录中选择，不能手动填入。";
      return "";
    };
    form.v2Guard = () => {
      const reason = blockedReason();
      guard.textContent = reason;
      guard.hidden = !reason;
    };
    purpose.addEventListener("change", form.v2Guard);
    form.append(field, purpose, submit, guard);
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      if (!event.isTrusted || !field.value.trim()) return;
      form.v2Guard();
      if (blockedReason()) {
        purpose.focus();
        return;
      }
      v2Change("manual", {account_id: account.id, model_id: field.value.trim(), purpose: purpose.value});
    });
    return form;
  }

  function v2WindowMessage(account) {
    if (!account) return "";
    if (v2ConnectionIssues[account.code]) return v2ConnectionIssues[account.code];
    if (account.credential === "pending") {
      return account.window_state === "visible"
        ? "本机窗口已打开。请到 Windows 输入 Key 或取消。"
        : "正在打开 Windows 本机输入窗。";
    }
    return v2Credentials[account.credential] || "";
  }

  function v2WatchCredentialWindow(account) {
    if (!account) return;
    if (account.credential === "pending") {
      v2WindowAccountId = account.id;
      notice("mc-v2-status", v2WindowMessage(account));
    } else if (v2WindowAccountId === account.id) {
      v2WindowAccountId = null;
      notice("mc-v2-status", v2WindowMessage(account), account.credential === "failed");
    }
  }

  function v2Account(account) {
    const provider = v2Snapshot.providers.find((item) => item.id === account.provider);
    const method = provider?.methods.find((item) => item.id === account.method);
    const row = node("article", "", "ws-account");
    row.dataset.v2Account = account.id;
    row.dataset.catalogState = account.catalog_state;
    row.dataset.credentialState = account.credential;
    if (account.window_state) row.dataset.windowState = account.window_state;
    const heading = node("div", "", "ws-intro-row");
    const meta = node("div");
    meta.append(node("h4", account.label), node("p", [provider?.label, method?.label, method?.protocol, account.workspace_id, account.base_url].filter(Boolean).join(" · "), "muted"));
    const actions = node("div", "", "ws-actions");
    if (method?.catalog === "supported") {
      if (account.credential === "ready") {
        actions.append(v2StatusAction("获取可用模型", "catalog", {account_id: account.id}, account, "button primary"));
      } else if (account.credential !== "pending") {
        actions.append(v2StatusAction("重新输入 Key", "open", {account_id: account.id}, account, "button outline"));
      }
      if (account.credential === "ready") {
        actions.append(v2StatusAction("移除本次凭据", "close", {account_id: account.id}, account, "button danger"));
      }
    }
    const remove = control("删除账户", (event) => {
      if (event.isTrusted && window.confirm("删除此本机账户，并清除相应用途？")) v2Change("remove", {account_id: account.id});
    }, "button danger");
    remove.dataset.v2Action = "remove";
    remove.dataset.accountId = account.id;
    remove.disabled = Boolean(v2Request) || account.credential === "pending";
    actions.append(remove);
    heading.append(meta, actions);
    row.append(heading);
    if (account.provider === cliProvider) row.append(cliPanel(account));
    if (method?.catalog === "supported") {
      const credential = v2Snapshot?.fixture && account.credential === "ready" ? "本机替身已就绪（未输入 Key）。"
        : v2WindowMessage(account) || "请重新输入 Key。";
      row.append(node("p", credential, "muted"));
    }
    const catalogStatus = account.catalog_state === "listed" && account.catalog_source === "workspace"
      ? "接口已返回工作空间目录。模型调用权限仍需单独验证。"
      : v2ConnectionIssues[account.code] ? "" : v2Catalogs[account.catalog_state] || "请刷新本机状态。";
    if (catalogStatus) row.append(node("p", catalogStatus, account.catalog_state === "denied" ? "notice error" : "ws-help"));
    if (account.models.length) row.append(v2ModelList(account));
    if (method && method.catalog !== "blocked" && account.credential !== "pending") {
      row.append(v2Manual(account));
    }
    return row;
  }

  function v2Render() {
    v2SelectSetup();
    const active = document.activeElement;
    const activeAction = active?.dataset?.v2Action;
    const activeAccount = active?.dataset?.accountId;
    const accounts = el("mc-v2-accounts");
    el("mc-v2-empty").hidden = Boolean(v2Snapshot?.accounts.length);
    const accountList = v2Snapshot?.accounts || [];
    const signature = JSON.stringify([accountList, v2Snapshot?.assignments?.language || null, [...cliPending.keys()]]);
    if (signature !== v2AccountsSignature) {
      v2AccountsSignature = signature;
      const previous = new Map(Array.from(accounts.children, (row) => [row.dataset.v2Account, row]));
      const activeForm = active?.closest?.("[data-v2-manual]");
      accounts.replaceChildren(...accountList.map((account) => {
        const old = previous.get(account.id);
        const row = v2Account(account);
        const oldForm = old?.querySelector("[data-v2-manual]");
        const newForm = row.querySelector("[data-v2-manual]");
        if (oldForm && newForm) {
          newForm.elements.model_id.value = oldForm.elements.model_id.value;
          newForm.elements.purpose.value = oldForm.elements.purpose.value;
          newForm.v2Guard?.();
        }
        if (old?.querySelector("details[open]") && row.querySelector("details")) row.querySelector("details").open = true;
        return row;
      }));
      if (activeAction && activeAccount) {
        [...accounts.querySelectorAll("[data-v2-action]")].find((button) =>
          button.dataset.accountId === activeAccount && button.dataset.v2Action === activeAction)?.focus();
      } else if (activeForm && active.name) {
        [...accounts.querySelectorAll("[data-v2-manual]")].find((form) =>
          form.dataset.v2Manual === activeForm.dataset.v2Manual)?.elements.namedItem(active.name)?.focus();
      }
    }
    v2Assignments();
    updateNeeds();
  }

  function v2SetSnapshot(payload) {
    if (payload?.workspace !== "provider-catalog-v2") throw new Error("unexpected_snapshot");
    v2Snapshot = payload;
  }

  async function v2Change(action = "", payload) {
    if (!v2ModelWorkspace() || v2Request) return;
    clearTimeout(v2Timer);
    if (action) cliGeneration += 1;
    else cliAutoDetected.clear();
    const target = action === "assign" ? "mc-v2-assign-status" : "mc-v2-status";
    if (action === "catalog") notice(target, v2Snapshot?.fixture
      ? "正在从本机替身获取目录。"
      : "正在向所选供应商获取目录。此操作不发起推理。");
    v2Request = request("/api/model-workspace" + (action ? "/" + action : ""), payload);
    el("mc-v2-open").disabled = true;
    el("mc-v2-refresh").disabled = true;
    try {
      v2SetSnapshot(await v2Request);
      const manualSetup = action === "open" && v2Method()?.catalog === "unsupported" && !payload?.account_id;
      const messages = {open: manualSetup
        ? "已保存账户信息。此方式没有已验证的账号目录查询，可在账户下手动填写准确模型 ID。"
        : "请查看下方账户的本机输入状态；完成后点获取目录。",
        catalog: "目录操作结束。请查看对应账户的结果。", manual: "已记录模型，能力和调用权限仍需验证。",
        assign: payload?.model_id ? "已保存此用途。" : "此用途已清除。",
        close: "本次本机凭据已移除。", remove: "本机账户已删除。"};
      if (action) notice(target, messages[action]);
      if (action === "open" && !manualSetup) {
        v2WatchCredentialWindow(v2Snapshot.accounts.find((account) => account.credential === "pending"));
      } else if (!action && v2WindowAccountId) {
        v2WatchCredentialWindow(v2Snapshot.accounts.find((account) => account.id === v2WindowAccountId));
      }
    } catch (error) {
      const fixes = {catalog_denied: "没有目录读取权限。请核对账号、Key 和工作空间。",
        catalog_unsupported: "该连接方式未支持按账号读取目录。", catalog_failed: "目录查询失败，请核对工作空间或重新输入 Key。",
        invalid_workspace: "工作空间编号无效，请核对后重试。", model_workspace_blocked: "该方式暂不可通过 D&T 接入。",
        LOCAL_UNREACHABLE: "无法连接本机工作台，请刷新本机状态后重试。",
        token_plan_media_unsupported: "百炼 Token Plan 兼容端点不支持图片或视频生成。请使用单独的 DashScope API Key 或其他支持图片、视频生成的渠道。"};
      notice(target, v2ConnectionIssues[error.code] || fixes[error.code] ||
        "这项操作没有完成，请刷新状态后重试。", true);
      if (action === "open" && !payload?.account_id &&
          ["token_plan_direct_disabled", "catalog_protocol_mismatch", "invalid_catalog_endpoint"].includes(error.code)) {
        el(v2Method()?.base_required ? "mc-v2-base-url" : v2Method()?.workspace_required ? "mc-v2-workspace" : "mc-v2-method").focus();
      }
    } finally {
      v2Request = null;
      el("mc-v2-refresh").disabled = false;
      v2Render();
    }
    cliAutoDetect();
    const pendingWindow = v2Snapshot?.accounts.some((account) => account.credential === "pending");
    if (pendingWindow) {
      if (v2WindowPollUntil === null) v2WindowPollUntil = Date.now() + v2WindowPollDurationMs;
    } else {
      v2WindowPollUntil = null;
    }
    const catalogLoading = v2Snapshot?.accounts.some((account) => account.catalog_state === "loading");
    if (catalogLoading || (pendingWindow && Date.now() < v2WindowPollUntil)) {
      v2Timer = setTimeout(v2Change, 800);
    } else if (pendingWindow && v2WindowAccountId) {
      notice("mc-v2-status", "输入窗状态尚未更新。请检查 Windows 输入窗，再点「刷新本机状态」。", true);
    }
  }

  function closeCatalogueDetails() {
    for (const details of el("mc-v2-accounts").querySelectorAll("details[open]")) details.open = false;
  }

  el("mc-v2-provider").addEventListener("change", () => {
    closeCatalogueDetails();
    el("mc-v2-method").value = "";
    el("mc-v2-label").value = "";
    el("mc-v2-base-url").value = "";
    el("mc-v2-workspace").value = "";
    notice("mc-v2-status");
    v2SelectSetup();
  });
  el("mc-v2-method").addEventListener("change", () => {
    closeCatalogueDetails();
    el("mc-v2-base-url").value = "";
    el("mc-v2-workspace").value = "";
    notice("mc-v2-status");
    v2SelectSetup();
  });
  el("mc-v2-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const method = v2Method();
    if (!event.isTrusted || !method || method.catalog === "blocked" || v2UpdateEndpoint(method)) return;
    const base = el("mc-v2-base-url").value.trim();
    const connection = v2BeijingPlan(method, base) ? {provider: "bailian", method: "personal-token-plan"} : {
      provider: el("mc-v2-provider").value,
      method: method.id,
      ...(method.workspace_required ? {workspace_id: el("mc-v2-workspace").value.trim()} : {}),
      ...(method.base_required ? {base_url: base} : {})
    };
    v2Change("open", {...connection, label: el("mc-v2-label").value.trim()});
  });
  el("mc-v2-base-url").addEventListener("input", () => {
    closeCatalogueDetails();
    notice("mc-v2-status");
    v2UpdateEndpoint(v2Method());
  });
  el("mc-v2-workspace").addEventListener("input", () => v2UpdateEndpoint(v2Method()));
  el("mc-v2-refresh").addEventListener("click", () => v2Change());
  for (const purpose of purposes) {
    el("mc-v2-assign-" + purpose).addEventListener("change", (event) => {
      const [account_id, model_id] = event.target.value ? JSON.parse(event.target.value) : [null, null];
      if (purpose !== "language" && event.target.value) {
        // Defence in depth: a blocked media row never reaches /api/model-workspace/assign.
        const option = Array.from(event.target.options).find((item) => item.value === event.target.value);
        const account = v2Snapshot?.accounts?.find((item) => item.id === account_id);
        const model = account?.models?.find((item) => item.id === model_id) || {id: model_id, capabilities: [], source: "catalog"};
        const ready = account ? v2MediaReadiness(account, model, purpose) : null;
        if (!option || option.disabled || !ready?.selectable) {
          const saved = v2Snapshot?.assignments?.[purpose];
          event.target.value = saved ? v2OptionKey(saved.account_id, saved.model_id) : "";
          const status = el("mc-v2-assign-status");
          status.textContent = ready?.reason || v2MediaReasons.model_unavailable;
          status.hidden = false;
          return;
        }
      }
      v2Change("assign", {purpose, account_id, model_id});
    });
  }




  const taskOperationCopy = {
    language: {name: "语言模型", start: "用语言模型处理商品", download: "下载返回文本"},
    image: {name: "图片生成模型", start: "生成新图片", prompt: "你想生成什么图片？", download: "下载生成图片"},
    video: {name: "视频生成模型", start: "生成新镜头", prompt: "你想生成什么镜头？", download: "下载生成视频"}
  };
  const taskOperationStates = {
    submitting: "正在提交，请勿重复操作", submitted: "已提交，可查询进度",
    pending: "供应商处理中", succeeded: "已返回结果", failed: "这次操作未完成",
    unknown: "提交结果不明，系统已停止，未重新提交"
  };
  const taskOperationOpen = new Set(["submitting", "submitted", "pending", "unknown"]);
  const taskOperationSupported = new Set(["provider_ready", "provider_fixture_ready"]);
  const flowLabel = "协议替身 · 不会发起真实调用";

  // Only the synthetic protocol fixture has a reviewed task route; live Flow stays non-runnable.
  // Image and Video launch only against a binding-level fixture; S2 and mixed snapshots stay blocked.
  function flowLaunchable(purpose, assignment, ready) {
    return (purpose === "image" || purpose === "video") && v2FlowProviders.has(assignment?.provider) &&
      assignment.execution === "flow_ready" && Boolean(v2EffectiveFixture(purpose, assignment, ready));
  }

  function flowOperation(operation) {
    const account = v2Snapshot?.accounts?.find((item) => item.id === operation?.account_id);
    return v2FlowProviders.has(account?.provider) || ["nano2", "veo_lite"].includes(operation?.model_id);
  }

  function flowExpiry(value) {
    const seconds = typeof value === "number" ? value : Date.parse(value) / 1000;
    if (!Number.isFinite(seconds)) return "";
    const left = Math.max(0, Math.round(seconds - Date.now() / 1000));
    const time = new Date(seconds * 1000).toLocaleTimeString("zh-CN", {hour12: false});
    return "确认有效至 " + time + "（约 " + left + " 秒内）";
  }

  function flowMediaRequest(purpose, assignment, prompt) {
    return {purpose, account_id: assignment.account_id, model_id: assignment.model_id,
      mode: purpose === "video" ? "t2v" : "t2i", prompt, project_id: assignment.flow_project || "dt-workbench",
      aspect: "9:16", count: 1, duration: purpose === "video" ? 8 : null,
      task_version: taskOperationList.version, revision: taskOperationList.revision};
  }

  function flowOfferTerms(offer) {
    const billing = offer.billing || {};
    const parts = ["生成数量 " + offer.count];
    if (billing.window_id != null) parts.push("额度窗口 " + billing.window_id);
    if (billing.remaining != null) parts.push("剩余 " + billing.remaining + " 次（替身）");
    if (billing.credits != null) parts.push("预计 " + billing.credits + " 积分（替身）");
    if (billing.exact_enforcement != null) parts.push(billing.exact_enforcement ? "按确切额度执行" : "额度为估算");
    parts.push(flowExpiry(offer.expires_at));
    return parts.filter(Boolean).join(" · ") + "。";
  }

  const flowGuidance = {
    not_found: "本机未启用协议替身入口。请刷新页面后核对模型连接。",
    approval_required: "需要本人确认后才能提交。",
    consent_required: "生成描述或条款已变更，请重新打开确认窗。",
    consent_stale: "确认已过期，请重新打开确认窗核对条款。",
    billing_changed: "额度或计费条款已变更，请重新打开确认窗核对。",
    flow_not_ready: "Google Flow 暂未就绪，未提交。请稍后再试。",
    media_operation_busy: "已有一条生成请求在处理，请先刷新本机回执。",
    task_changed: "任务已经更新，请刷新执行记录后重新确认。",
    token_plan_media_unsupported: "Token Plan 套餐不支持图片或视频生成，请在模型连接改选其他账户。",
    unsupported_route: "此账户的连接方式不支持这一步。请到模型连接改选其他账户。",
    invalid_prompt: "生成描述无法使用，请修改后重新打开确认窗。",
    selection_changed: "模型连接已变更，请重新打开确认窗核对当前选择。",
    model_unavailable: "所选模型暂时不可用，请到模型连接核对。"
  };

  async function askFlowMediaOffer(purpose, task, assignment, prompt) {
    const dialog = el("workspace-task-provider-confirm");
    const body = flowMediaRequest(purpose, assignment, prompt);
    // A late offer must not open its dialog on a different entry than the one that asked for it.
    const originPage = context.page, originVideoNew = videoEntryActive();
    const sameOriginEntry = () => context.page === originPage && videoEntryActive() === originVideoNew &&
      (!originVideoNew || purpose === "video");
    const offerNotice = "正在向本机读取这次生成的条款…";
    // Clear only this offer's own loading notice, never a newer unrelated one.
    const clearOfferNotice = () => {
      if (el("workspace-task-operation-status").textContent === offerNotice) notice("workspace-task-operation-status");
    };
    taskOperationBusy = true;
    drawTaskOperationControls();
    notice("workspace-task-operation-status", offerNotice);
    try {
      const offer = await request(taskOperationPath(task.id) + "/media-offer", body);
      if (!taskOperationsPage() || !sameOriginEntry() || Boolean(bindVideoTask.pending) ||
          context.task?.id !== task.id || dialog.open) {
        clearOfferNotice();
        return;
      }
      if (!/^[0-9a-f]{32}$/.test(offer?.offer_id || "") || offer.fixture !== true || typeof offer.count !== "number") throw Object.assign(new Error("offer"), {code: "offer_invalid"});
      notice("workspace-task-operation-status");
      el("workspace-task-provider-confirm-title").textContent = (purpose === "video" ? "确认生成视频 · " : "确认生成图片 · ") + flowLabel;
      // Fill all four C-4 fact rows on every open so no earlier dialog's account or model lingers.
      el("workspace-task-provider-confirm-account").textContent = (assignment.label || "所选账户") + "（协议替身）";
      el("workspace-task-provider-confirm-model").textContent = [assignment.model_id, taskOperationCopy[purpose].name,
        "任务版本 " + body.task_version].join(" · ");
      el("workspace-task-provider-confirm-details").textContent = "仅使用你填写的生成描述。" + flowOfferTerms(offer);
      el("workspace-task-provider-confirm-charges").textContent = "原图、其他素材和草稿留在本机；" + flowLabel + "。本次不调用 Google Flow，不产生费用。";
      el("workspace-task-provider-confirm-cli").hidden = true;
      el("workspace-task-provider-confirm-ack-row").hidden = true;
      el("workspace-task-provider-confirm-ack").checked = false;
      el("workspace-task-provider-approve").textContent = "确认生成";
      el("workspace-task-provider-approve").disabled = false;
      taskOperationApproval = {taskId: task.id, version: body.task_version, revision: body.revision, purpose,
        operation: null, account_id: body.account_id, model_id: body.model_id, prompt, cli: false,
        confirmRequired: false, flow: {...body, offer_id: offer.offer_id}, originPage, originVideoNew};
      dialog.returnValue = "";
      dialog.showModal();
    } catch (error) {
      if (context.task?.id === task.id && sameOriginEntry()) {
        notice("workspace-task-operation-status", flowGuidance[error.code] || "未能读取生成条款，未提交。请刷新本机回执后重试。", true);
      } else clearOfferNotice();
    } finally {
      taskOperationBusy = false;
      drawTaskOperationControls();
      // A task bound while this offer was pending skipped its receipt load; load it now.
      if (taskOperationsPage() && context.task && taskOperationList?.task_id !== context.task.id && !bindVideoTask.pending) {
        loadTaskOperations(context.task, true);
      }
      if (!dialog.open && taskOperationsPage() && sameOriginEntry() && context.task?.id === task.id
          && (!document.activeElement || document.activeElement === document.body)) {
        restoreTaskOperationFocus({purpose, operation: null});
      }
    }
  }
  const taskOperationActions = {};
  let taskOperationList = null;
  let taskOperationTaskId = null;
  let taskOperationBusy = false;
  let taskOperationApproval = null;
  let ordinaryChainApproval = null;
  let ordinaryChainStarting = false;

  function ordinaryChainEligible(task) {
    const status = task?.token_plan_acceptance;
    return context.session?.ordinary_visual_chain === true && task?.site === "CN" &&
      status?.flow === "new_poster" && status.detail?.requested === true;
  }

  function ordinaryChainSelection(task) {
    const picked = v2Snapshot?.assignments.language;
    const executions = v2Snapshot?.fixture ? ["provider_fixture_ready", "token_plan_visual_fixture"] : ["provider_ready", "token_plan_visual_ready"];
    if (!ordinaryChainEligible(task) || !v2ModelWorkspace() ||
        !executions.includes(picked?.execution) || context.page !== "poster" ||
        taskOperationList?.task_id !== task?.id || !Number.isInteger(taskOperationList?.version) ||
        !/^[0-9a-f]{64}$/.test(taskOperationList?.revision || "")) return null;
    return picked;
  }

  function showOrdinaryVisualChain(task) {
    if (context.session?.ordinary_visual_chain !== true) return false;
    const status = task?.token_plan_acceptance;
    const details = status?.detail;
    const eligible = ordinaryChainEligible(task);
    const state = status?.state;
    const active = ["starting", "drafting", "waiting_for_review", "receiving"].includes(state);
    const picked = eligible ? ordinaryChainSelection(task) : null;
    const draft = task?.status === "awaiting_selling_points" && !task?.confirmed_copy && !task?.versions?.length;
    const busy = ordinaryChainStarting || taskOperationBusy || context.detailSaving;
    const note = el("poster-token-plan-detail");
    const button = el("poster-token-plan-start");
    const receipt = el("poster-token-plan-receipt");
    el("poster-token-plan-status").hidden = !eligible;
    el("poster-customer-consent-note").hidden = true;
    el("poster-token-plan-old-notice").hidden = true;
    el("poster-token-plan-new-notice").hidden = true;
    const scope = el("poster-token-plan-new-scope");
    scope.hidden = !eligible;
    scope.textContent = "制作会复用已保存的商品事实和图片。海报出图前需要你确认排版。";
    el("poster-token-plan-launch").hidden = !eligible || active || state === "completed";
    receipt.hidden = state !== "completed" || !/^[0-9a-f]{32}$/.test(status.mall_task_id || "");
    button.textContent = "开始制作商品三件套";
    button.disabled = Boolean(!status?.can_start || !details?.ready || !draft || !picked || busy);
    // Note precedence (enforced by tests/workbench/verify-g6-workspace-design-reason.cjs):
    //   1. an active or completed state's own copy;
    //   2. state "blocked" with a known status.reason -> the shared copy from blockedReasonCopy()
    //      in app.js, ahead of the !details?.ready / !draft / !picked guards, so customer mode shows
    //      the same reason text as showTokenPlan() (the start button stays disabled by the guards);
    //   3. otherwise the guards in order: !details?.ready, blocked && !draft, !draft, !picked,
    //      blocked (unknown or missing reason), then the ready copy.
    const reasonCopy = blockedReasonCopy(status);
    note.textContent = reasonCopy || ({
      starting: "正在启动商品三件套任务。",
      drafting: "所选语言模型正在处理卖点和排版。",
      waiting_for_review: "排版已准备好。请核对文案、商品图片和版面，再确认渲染。",
      receiving: "正在生成主图和详情页，并由商城接收同版文件。",
      completed: v2Snapshot?.fixture
        ? "本机预检已完成，可打开商城同版收件核对文件。"
        : "商城已接收同版文件，可打开收件核对三件套和可编辑 PSD。"
    })[state] || (!details?.ready
      ? "请先补齐商品详情页资料。"
      : state === "blocked" && !draft
        ? "这次制作未完成。请保留此任务的回执，再用新草稿继续。"
        : !draft
          ? "当前任务已有确认文案或成品。继续使用下方的原稿和取件入口。"
          : !picked
            ? "请先在模型连接选择已接通且支持工具调用的语言模型，再刷新任务执行记录。"
            : state === "blocked"
              ? "上次制作未完成。请核对当前草稿和模型连接后重试。"
              : "使用已选语言模型，把本机商品图片做成主图、海报和详情页。");
    return true;
  }

  async function openOrdinaryVisualChain(task) {
    const dialog = el("workspace-task-ordinary-chain-confirm");
    const picked = ordinaryChainSelection(task);
    if (!picked || !task || dialog.open || el("poster-token-plan-start").disabled) return;
    ordinaryChainStarting = true;
    notice("poster-token-plan-error");
    showOrdinaryVisualChain(task);
    try {
      const snapshot = await request(taskOperationPath(task.id));
      if (context.page !== "poster" || context.task !== task) return;
      if (snapshot?.task_id !== task.id || !Array.isArray(snapshot.operations)) throw new Error("task_mismatch");
      taskOperationList = snapshot;
      const selection = ordinaryChainSelection(task);
      if (selection?.account_id !== picked.account_id || selection?.model_id !== picked.model_id) {
        notice("poster-token-plan-error", "语言模型选择已变更。请核对模型连接后重新打开确认窗。", true);
        return;
      }
      ordinaryChainApproval = {
        taskId: task.id, account_id: selection.account_id, model_id: selection.model_id,
        task_version: snapshot.version, revision: snapshot.revision, execution: selection.execution
      };
      const fixture = Boolean(v2Snapshot.fixture);
      const tokenPlan = selection.provider === "bailian" && selection.method === "personal-token-plan";
      const accountLabel = selection.label || "所选账户";
      el("workspace-task-ordinary-chain-account").textContent = fixture
        ? accountLabel + "（本机测试接口）"
        : tokenPlan ? accountLabel + "（阿里云百炼 · Token Plan）" : accountLabel;
      el("workspace-task-ordinary-chain-target").textContent =
        [selection.model_id, fixture ? "商品三件套预检" : "商品三件套制作", "任务版本 " + snapshot.version].join(" · ");
      el("workspace-task-ordinary-chain-scope").textContent = fixture
        ? "本机预检使用测试接口，不向真实供应商发送数据；核对排版后确认出图，再由商城接收同版。"
        : "发送商品名称、已保存的商品事实和选用的详情文字、任务与版本标识、卖点 Skill 的工具指令和核对结果摘要。";
      el("workspace-task-ordinary-chain-cost").textContent = fixture
        ? "商品照片与导出文件留在本机；本次预检不调用真实供应商，不产生模型费用。"
        : tokenPlan
          ? "图片、PSD 和其他导出文件留在本机；最多发起 7 次语言模型请求，按所选北京 Token Plan 套餐结算，海报出图前需你确认排版。"
          : "图片、PSD 和其他导出文件留在本机；最多发起 7 次语言模型请求，费用按所选账户规则结算，海报出图前需要你确认排版。";
      dialog.returnValue = "";
      showDialog(dialog);
    } catch {
      if (context.task?.id === task.id) {
        notice("poster-token-plan-error", "暂时读不到任务版本。请刷新执行记录后重试。", true);
      }
    } finally {
      ordinaryChainStarting = false;
      showOrdinaryVisualChain(context.task);
    }
  }

  async function runOrdinaryVisualChain(approval) {
    const {taskId, account_id, model_id, task_version, revision, execution} = approval;
    const task = context.task;
    const picked = ordinaryChainSelection(task);
    if (ordinaryChainStarting || taskOperationBusy || task?.id !== taskId) return;
    if (picked?.account_id !== account_id || picked?.model_id !== model_id || picked?.execution !== execution ||
        taskOperationList?.version !== task_version || taskOperationList?.revision !== revision) {
      notice("poster-token-plan-error", "任务或模型选择已经变更，请刷新执行记录后重新确认。", true);
      return;
    }
    ordinaryChainStarting = true;
    notice("poster-token-plan-error");
    showOrdinaryVisualChain(task);
    const base = "/api/tasks/" + encodeURIComponent(taskId);
    try {
      const response = await request(base + "/ordinary-visual-chain",
        {approved: true, account_id, model_id, task_version, revision});
      if (context.task?.id !== taskId) return;
      if (response?.task?.id !== taskId) throw new Error("task_mismatch");
      adoptTask(response.task);
      context.pollFailures = 0;
      pollTask(taskId);
    } catch (error) {
      if (context.task?.id !== taskId) return;
      try {
        const {task: latest} = await request(base);
        if (latest?.id === taskId && context.task?.id === taskId) {
          adoptTask(latest);
          context.pollFailures = 0;
          pollTask(taskId);
        }
      } catch {}
      if (context.task?.id === taskId) {
        const guidance = {
          task_changed: "任务已经更新，请刷新执行记录并核对当前输入。",
          selection_changed: "语言模型选择已经变更，请到模型连接核对后重新确认。",
          visual_material_missing: "缺少商品详情页资料。请补齐页面列出的信息后重试。",
          account_busy: "当前账户正在处理另一个操作，请等该操作结束后再尝试。"
        };
        notice("poster-token-plan-error", guidance[error.code] ||
          "本次启动未得到可验证回执。请从任务记录查看当前状态，确认未启动后再重试。", true);
        loadTaskOperations(context.task, true);
      }
    } finally {
      ordinaryChainStarting = false;
      showOrdinaryVisualChain(context.task);
    }
  }

  // Standalone Video Tasks -> 生成新镜头 reuses the owned saved task and its offer / confirm / poll / pickup path.
  function videoEntryActive() {
    return context.page === "video" && el("workspace-video-new").checked;
  }

  function taskOperationsPage() {
    return context.page === "poster" || videoEntryActive();
  }

  // Moves the one task-operations section between its Poster home and the Video Tasks card; no duplicate ids.
  function placeTaskOperations() {
    const section = el("workspace-task-provider-operations");
    placeTaskOperations.home ||= {parent: section.parentNode, next: section.nextSibling};
    const {parent, next} = placeTaskOperations.home;
    const target = videoEntryActive() ? el("workspace-video-cloud") : parent;
    if (section.parentNode === target) return;
    if (target === parent) parent.insertBefore(section, next && next.parentNode === parent ? next : null);
    else target.append(section);
  }

  // Owned saved product tasks the Video entry can bind to, newest first as the task list keeps them.
  function videoOwnedTasks() {
    return (context.jobs || []).filter((job) => job?.id && pageForTask(job) === "poster");
  }

  // Cold entry (context.task === null): bind the newest owned saved task without leaving #video-view.
  async function bindVideoTask(id) {
    const token = bindVideoTask.token = (bindVideoTask.token || 0) + 1;
    bindVideoTask.failed ||= new Set();
    // A keyboard switch disables the focused selector below; remember to hand focus back once it settles.
    const selectEl = document.getElementById("workspace-video-task-select");
    const restoreSelectFocus = Boolean(selectEl && document.activeElement === selectEl);
    // The task held when the switch began: a refresh of that same task must not cancel the switch.
    bindVideoTask.fromTaskId = context.task?.id || null;
    bindVideoTask.pending = id;
    renderVideoTaskBar();
    drawTaskOperationControls();
    notice("workspace-video-task-status");
    try {
      const response = await request("/api/tasks/" + encodeURIComponent(id));
      // Leaving the entry mid-request must not adopt the task over whatever page the user moved to.
      if (token !== bindVideoTask.token || !videoEntryActive()) return;
      if (response?.task?.id !== id) throw new Error("task_mismatch");
      bindVideoTask.failed.delete(id);
      // Clear the lock first so adopting the task loads its receipt.
      bindVideoTask.pending = null;
      bindVideoTask.fromTaskId = null;
      notice("workspace-video-task-status");
      // Same handoff as openTask: pollTask(id) stops the previous task's poller and keeps polling an active task.
      adoptTask(response.task);
      notice("poster-status");
      context.pollFailures = 0;
      pollTask(id);
    } catch {
      if (token === bindVideoTask.token && videoEntryActive()) {
        bindVideoTask.failed.add(id);
        notice("workspace-video-task-status", "未能打开这个商品任务。可改选其他任务，或刷新页面后重试。", true);
      }
    } finally {
      // A cancelled or superseded bind settles silently.
      if (token === bindVideoTask.token) {
        bindVideoTask.pending = null;
        bindVideoTask.fromTaskId = null;
        updateNeeds();
        // Return focus to the re-enabled selector, unless the user moved it elsewhere or left the entry.
        const target = document.getElementById("workspace-video-task-select");
        const active = document.activeElement;
        if (restoreSelectFocus && videoEntryActive() && !document.querySelector("dialog[open]")
            && (!active || active === document.body) && target?.isConnected && !target.hidden
            && target.getClientRects().length && !target.disabled) {
          target.focus({preventScroll: true});
        }
      }
    }
  }

  // Invalidate an in-flight Video bind and release its lock at once.
  function cancelVideoBind() {
    if (!bindVideoTask.pending) return;
    bindVideoTask.token = (bindVideoTask.token || 0) + 1;
    bindVideoTask.pending = null;
    bindVideoTask.fromTaskId = null;
  }

  function autoBindVideoTask() {
    if (!v2ModelWorkspace() || !videoEntryActive() || context.task || bindVideoTask.pending) return;
    const latest = videoOwnedTasks().find((job) => !bindVideoTask.failed?.has(job.id));
    if (latest) bindVideoTask(latest.id);
  }

  // Shows which saved task 生成新镜头 uses, lets the user switch, or leads to creating one when none exists.
  function renderVideoTaskBar() {
    let bar = document.getElementById("workspace-video-task");
    if (!bar) {
      bar = node("div", "", "field");
      bar.id = "workspace-video-task";
      const label = node("label", "用于生成新镜头的商品任务");
      label.htmlFor = "workspace-video-task-select";
      const select = node("select");
      select.id = "workspace-video-task-select";
      select.addEventListener("change", () => {
        if (select.value && select.value !== context.task?.id) bindVideoTask(select.value);
      });
      const empty = node("p", "还没有已保存的商品任务。先新建并保存一个商品任务，再回到这里生成新镜头。", "muted");
      empty.id = "workspace-video-task-empty";
      empty.setAttribute("role", "status");
      const create = control("新建商品任务", (event) => {
        if (event.isTrusted) newProduct();
      });
      create.id = "workspace-video-task-create";
      const status = node("p", "", "notice");
      status.id = "workspace-video-task-status";
      status.setAttribute("role", "status");
      status.hidden = true;
      bar.append(label, select, empty, create, status);
      (el("workspace-video-cloud").querySelector("[data-v2-dispatch-wrap='video']") || el("workspace-video-need")).after(bar);
    }
    const [label, select, empty, create] = bar.children;
    const tasks = videoOwnedTasks();
    if (context.task?.id && !tasks.some((job) => job.id === context.task.id)) tasks.unshift(context.task);
    bar.hidden = !v2ModelWorkspace() || !videoEntryActive();
    if (bar.hidden) notice("workspace-video-task-status");
    label.hidden = select.hidden = !tasks.length;
    empty.hidden = create.hidden = Boolean(tasks.length);
    const signature = JSON.stringify(tasks.map((job) => [job.id, job.title]));
    if (select.dataset.signature !== signature) {
      select.dataset.signature = signature;
      select.replaceChildren(...tasks.map((job) => {
        const option = node("option", job.title || "未命名任务");
        option.value = job.id;
        return option;
      }));
    }
    select.value = bindVideoTask.pending || context.task?.id || "";
    select.disabled = Boolean(bindVideoTask.pending);
    select.setAttribute("aria-busy", bindVideoTask.pending ? "true" : "false");
  }

  function taskOperationPath(taskId, operationId = "") {
    return "/api/tasks/" + encodeURIComponent(taskId) + "/provider-operations" +
      (operationId ? "/" + encodeURIComponent(operationId) : "");
  }

  function drawTaskOperationControls() {
    const task = taskOperationsPage() ? context.task : null;
    const versionText = el("workspace-task-operation-version");
    const switching = typeof bindVideoTask === "function" && Boolean(bindVideoTask.pending);
    // While a Video task switch is pending, show none of the previous task's version or receipt rows.
    const matching = Boolean(task && !switching && taskOperationList?.task_id === task.id);
    const locked = taskOperationBusy || switching;
    versionText.textContent = matching ? "当前任务版本：" + taskOperationList.version : "";
    for (const purpose of purposes) {
      const ui = taskOperationActions[purpose];
      ui.section.hidden = videoEntryActive() && purpose !== "video";
      const assignment = v2Snapshot?.assignments[purpose];
      ui.model.textContent = v2TaskLabel(purpose);
      const useExistingCopy = purpose === "language" && Boolean(task?.confirmed_copy);
      const useTriad = purpose === "language" && ordinaryChainEligible(task);
      const operations = matching ? taskOperationList.operations.filter((item) => item.purpose === purpose) : [];
      const unresolved = operations.find((item) => taskOperationOpen.has(item.state));
      const canRun = !useExistingCopy && !useTriad && (cliTaskRunnable(purpose, assignment, taskOperationSupported)
        || (typeof flowLaunchable === "function" && flowLaunchable(purpose, assignment)));
      ui.scope.textContent = useExistingCopy
        ? "此任务沿用你已确认的文案。"
        : useTriad
        ? "从本页的「开始制作商品三件套」运行正式卖点 Skill 与制作流程。"
        : purpose === "language"
        ? "向所选模型发送和分析已保存的商品名称和执行所需的公开信息。"
        : "仅发送下面填写的生成描述。生成文件可单独取回，原商品图和草稿会保留。";
      ui.inputField.hidden = !ui.prompt || !canRun || Boolean(unresolved);
      ui.start.hidden = !canRun || Boolean(unresolved);
      ui.start.disabled = locked || !matching;
      ui.results.hidden = !operations.length;
      ui.results.replaceChildren(...operations.map((operation) => taskOperationRow(task, operation, purpose)));
    }
    el("workspace-task-operations-refresh").disabled = locked;
    if (context.page === "poster") showOrdinaryVisualChain(task);
  }

  function taskOperationRow(task, operation, purpose) {
    const locked = taskOperationBusy || (typeof bindVideoTask === "function" && Boolean(bindVideoTask.pending));
    const item = node("li");
    const status = taskOperationStates[operation.state] || "暂时无法读取状态";
    item.append(node("p", [status, operation.model_id, operation.task_version && "版本 " + operation.task_version].filter(Boolean).join(" · ")));
    if (operation.state === "unknown" && !operation.job_id) {
      item.append(node("p", "供应商未确认接单。请先在供应商处核对这次请求，再决定下一步。", "muted"));
    }
    if (operation.state === "failed" && operation.error) {
      item.append(node("p", cliStoredReason(operation.error, cliStrings()) || "可核对账户、模型权限及输入内容。", "muted"));
    }
    if (cliSubmissionNotice(operation)) {
      item.append(node("p", cliStrings().notices.submission_may_have_started, "muted"));
    }
    if (cliStopEligible(operation)) {
      const stop = control("停止这次文案生成", (event) => {
        if (event.isTrusted) stopTaskOperation(operation);
      });
      stop.dataset.workspaceTaskStop = operation.id;
      stop.disabled = locked;
      stop.setAttribute("aria-busy", taskOperationBusy ? "true" : "false");
      item.append(stop);
    }
    if (flowOperation(operation) && (v2Snapshot?.fixture || operation.fixture === true || operation.source === "fixture")) {
      item.append(node("p", flowLabel, "muted"));
    }
    if ((purpose === "video" || (purpose === "image" && flowOperation(operation))) &&
        operation.job_id && ["submitted", "pending"].includes(operation.state)) {
      const noun = purpose === "video" ? "视频" : "图片";
      if (operation.error) {
        item.append(node("p", "暂时未能从供应商取到结果。可用原账户继续查询这条" + noun + "。", "muted"));
      }
      const poll = control("查询这条" + noun + "的进度", (event) => {
        if (event.isTrusted) askTaskOperation(purpose, operation);
      });
      poll.id = "workspace-task-poll-" + purpose;
      poll.disabled = locked;
      item.append(poll);
    }
    const output = taskOperationPath(task.id, operation.id) + "/output";
    if (operation.state === "succeeded" && operation.output_href === output) {
      const link = node("a", taskOperationCopy[purpose].download, "button outline");
      link.href = output;
      link.dataset.workspaceTaskDownload = purpose;
      link.download = "";
      item.append(link);
    }
    if (operation.state === "succeeded" && typeof operation.preview === "string" && operation.preview) {
      item.append(node("p", operation.preview, "muted"));
    }
    return item;
  }

  async function loadTaskOperations(task, quiet = false) {
    if (!task || taskOperationBusy || (typeof bindVideoTask === "function" && Boolean(bindVideoTask.pending))) return;
    taskOperationBusy = true;
    drawTaskOperationControls();
    if (!quiet) notice("workspace-task-operation-status", "正在刷新本机回执…");
    try {
      const response = await request(taskOperationPath(task.id));
      if (taskOperationTaskId !== task.id) return;
      if (response?.task_id !== task.id || !Array.isArray(response.operations)) throw new Error("task_mismatch");
      taskOperationList = response;
      notice("workspace-task-operation-status");
    } catch {
      if (taskOperationTaskId === task.id) {
        notice("workspace-task-operation-status", "未能读取本机回执。刷新后再检查，避免重复提交。", true);
      }
    } finally {
      taskOperationBusy = false;
      drawTaskOperationControls();
      if (taskOperationTaskId && taskOperationTaskId !== task.id) loadTaskOperations(context.task, true);
    }
  }

  function askTaskOperation(purpose, operation = null) {
    const task = context.task;
    const assignment = v2Snapshot?.assignments[purpose];
    const dialog = el("workspace-task-provider-confirm");
    // Inline checks only: the CLI harness runs this function in an isolated VM.
    const onVideoEntry = context.page === "video" && Boolean(el("workspace-video-new")?.checked);
    const onTaskPage = context.page === "poster" || onVideoEntry;
    const videoBindPending = typeof bindVideoTask === "function" && Boolean(bindVideoTask.pending);
    if (!task || !onTaskPage || taskOperationBusy || videoBindPending || dialog.open ||
        (onVideoEntry && purpose !== "video") || taskOperationList?.task_id !== task.id) return;
    const flow = !operation && typeof flowLaunchable === "function" && flowLaunchable(purpose, assignment);
    if (!operation && !flow && !cliTaskRunnable(purpose, assignment, taskOperationSupported)) return;
    if (purpose === "language" && (task.confirmed_copy || ordinaryChainEligible(task))) return;
    const ui = taskOperationActions[purpose];
    if (!operation && purpose !== "language" && ui.prompt && !ui.prompt.value.trim()) {
      notice("workspace-task-operation-status", "请先写下希望模型生成的内容。", true);
      ui.prompt.focus();
      return;
    }
    const text = ui.prompt?.value.trim() || "";
    if (flow) {
      askFlowMediaOffer(purpose, task, assignment, text);
      return;
    }
    const noun = purpose === "image" ? "图片" : "视频";
    const account = operation
      ? v2Snapshot?.accounts?.find((entry) => entry.id === operation.account_id)?.label || "原提交账户"
      : assignment.label || "所选账户";
    const model = operation?.model_id || assignment.model_id;
    // Synthetic Flow jobs carry fixture provenance on the operation even when the workspace snapshot is live.
    // Inline literals only: the CLI harness runs this function in an isolated VM.
    const opFixture = Boolean(operation && (operation.fixture === true || operation.source === "fixture"));
    const fixture = Boolean(v2Snapshot?.fixture || opFixture);
    const taskVersion = operation?.task_version ?? taskOperationList?.version;
    const data = operation ? "这次只发送该" + noun + "生成的查询标识。"
      : purpose === "language" ? "发送此任务已保存的商品文字及完成当前步骤所需的工具消息。"
      : "仅发送你填写的生成描述。";
    const kept = operation ? "本机原图、草稿与既有文件保持不变；"
      : purpose === "language" ? "原图和成品留在本机；" : "原图、其他素材和草稿留在本机；";
    el("workspace-task-provider-confirm-title").textContent = operation
      ? "确认查询" + noun + "进度" + (opFixture ? " · 协议替身 · 不会发起真实调用" : "")
      : "确认调用所选模型";
    el("workspace-task-provider-confirm-account").textContent = fixture ? account + "（本机测试接口）" : account;
    el("workspace-task-provider-confirm-model").textContent = [model, taskOperationCopy[purpose].name,
      ...(operation ? ["查询" + noun + "进度"] : []), "任务版本 " + taskVersion].join(" · ");
    el("workspace-task-provider-confirm-details").textContent = data;
    el("workspace-task-provider-confirm-charges").textContent = kept + (opFixture
      ? "协议替身 · 不会发起真实调用。本次不调用真实供应商，不产生费用。"
      : fixture
      ? "此实例只使用本机测试接口，无真实供应商请求或费用。"
      : "本次使用所选模型，费用按该服务商账户规则计算。");
    el("workspace-task-provider-approve").textContent = operation ? "确认查询" : "确认开始";
    const gate = operation ? {cli: false} : cliTaskGate(assignment);
    const cliNotice = el("workspace-task-provider-confirm-cli");
    const ackRow = el("workspace-task-provider-confirm-ack-row");
    const ack = el("workspace-task-provider-confirm-ack");
    if (gate.cli) {
      const methodLabel = v2Snapshot?.providers?.find((item) => item.id === cliProvider)?.methods
        ?.find((item) => item.id === assignment.method)?.label || assignment.method;
      const facts = typeof task.facts === "string" ? task.facts
        : Array.isArray(task.facts) ? task.facts.join("\n") : task.facts == null ? "" : JSON.stringify(task.facts);
      // Plain text only: the exact saved title, facts and instruction the language request carries.
      el("workspace-task-provider-confirm-details").textContent = [
        "本地命令行订阅 · " + methodLabel + " · " + model + " · " + taskOperationCopy[purpose].name +
        "。将发送以下已保存内容" + (text ? "和你的补充说明" : "") + "，以及生成卖点所需的固定说明文字。原图和成品留在本机。",
        "商品名称：" + (task.title || ""),
        "商品事实：",
        facts,
        ...(text ? ["补充说明：", text] : [])
      ].join("\n");
      el("workspace-task-provider-confirm-charges").textContent = "使用你本机命令行工具登录的订阅账号运行，会占用该订阅的额度。";
    }
    cliNotice.textContent = gate.confirmRequired ? cliStrings().notices.login_unknown_uncertainty : "";
    cliNotice.hidden = !gate.confirmRequired;
    ackRow.hidden = !gate.confirmRequired;
    ack.checked = false;
    el("workspace-task-provider-approve").disabled = Boolean(gate.confirmRequired);
    taskOperationApproval = {
      taskId: task.id, version: taskOperationList.version, revision: taskOperationList.revision,
      purpose, operation, account_id: operation?.account_id || assignment.account_id, model_id: model, prompt: text,
      originPage: context.page, originVideoNew: onVideoEntry,
      cli: Boolean(gate.cli), confirmRequired: Boolean(gate.confirmRequired),
      cli_revision: gate.cli ? assignment.cli_revision : null, attempt_id: gate.cli ? cliAttemptId() : null
    };
    dialog.returnValue = "";
    if (typeof showDialog === "function") showDialog(dialog);
    else dialog.showModal();
  }

  async function runTaskOperation(approval) {
    const {taskId, purpose, operation, account_id, model_id, prompt} = approval;
    const selection = v2Snapshot?.assignments[purpose];
    if (taskOperationBusy || (typeof bindVideoTask === "function" && Boolean(bindVideoTask.pending)) || !taskOperationsPage() || context.task?.id !== taskId ||
        (approval.originPage && (context.page !== approval.originPage || videoEntryActive() !== Boolean(approval.originVideoNew))) ||
        (videoEntryActive() && purpose !== "video") ||
        taskOperationList?.version !== approval.version || taskOperationList?.revision !== approval.revision ||
        (!operation && (selection?.account_id !== account_id || selection?.model_id !== model_id ||
          !(approval.flow ? typeof flowLaunchable === "function" && flowLaunchable(purpose, selection)
            : cliTaskRunnable(purpose, selection, taskOperationSupported))))) return;
    if (approval.cli && (selection?.cli_revision !== approval.cli_revision ||
        (approval.confirmRequired && !el("workspace-task-provider-confirm-ack").checked))) {
      notice("workspace-task-operation-status", cliStrings().outcomeText("selection_changed"), true);
      return;
    }
    taskOperationBusy = true;
    drawTaskOperationControls();
    const path = approval.flow ? taskOperationPath(taskId) + "/media-confirm"
      : taskOperationPath(taskId, operation?.id) + (operation ? "/poll" : "");
    notice("workspace-task-operation-status", operation ? "正在查询这条" + (purpose === "image" ? "图片" : "视频") + "的进度…"
      : approval.flow ? "正在提交（" + flowLabel + "）…" : "正在请求所选模型…");
    try {
      const response = await request(path, operation ? {approved: true}
        : approval.flow ? {...approval.flow, approved: true}
        : {purpose, account_id, model_id, prompt, approved: true, task_version: approval.version, revision: approval.revision,
          ...(approval.cli ? {attempt_id: approval.attempt_id, cli_revision: approval.cli_revision} : {})});
      const result = response?.operation;
      if (!result || result.purpose !== purpose || result.account_id !== account_id || result.model_id !== model_id ||
          (operation && result.id !== operation.id)) throw new Error("operation_mismatch");
      if (taskOperationTaskId === taskId) {
        const previous = taskOperationList.operations.filter((entry) => entry.id !== result.id);
        taskOperationList.operations = [result, ...previous];
        notice("workspace-task-operation-status");
        if (purpose === "language" && result.state === "succeeded") {
          refreshProductAfterLanguage(taskId);
        }
      }
    } catch (error) {
      if (taskOperationTaskId === taskId) {
        const guidance = {purpose_unavailable: "所选模型暂时不能用于这一步。请查看模型连接状态。",
          provider_operations_blocked: "该连接方式不能从 D&T 发起调用。请查看模型连接状态。",
          provider_operation_in_progress: "已有一条请求需要核对。请刷新本机回执。",
          LOCAL_UNREACHABLE: "暂未收到本机响应。请先刷新本机回执，核对这次请求后再继续。"};
        notice("workspace-task-operation-status", guidance[error.code] || (approval.flow && flowGuidance[error.code]) || (approval.cli
          ? cliStrings().outcomeText(error.code)
          : "这次操作未得到可核对的结果。请刷新本机回执以确认，避免重复提交。"), true);
        taskOperationList = null;
      }
    } finally {
      taskOperationBusy = false;
      drawTaskOperationControls();
      if (taskOperationTaskId && taskOperationTaskId !== taskId) loadTaskOperations(context.task, true);
      if (!document.activeElement || document.activeElement === document.body) restoreTaskOperationFocus(approval);
    }
  }

  // Native <dialog> cannot return focus to a control that was disabled while the offer loaded.
  function restoreTaskOperationFocus(approval) {
    const usable = (item) => Boolean(item && !item.hidden && !item.disabled && item.getClientRects().length);
    const target = approval?.operation ? el("workspace-task-poll-" + approval.purpose)
      : approval ? el("workspace-task-start-" + approval.purpose) : null;
    const fallback = el("workspace-task-operations-refresh");
    if (usable(target)) target.focus();
    else if (usable(fallback)) fallback.focus();
  }

  async function stopTaskOperation(operation) {
    const task = context.task;
    if (!task || context.page !== "poster" || taskOperationBusy || taskOperationList?.task_id !== task.id ||
        !cliStopEligible(operation)) return;
    const taskId = task.id;
    taskOperationBusy = true;
    drawTaskOperationControls();
    notice("workspace-task-operation-status", "正在停止这次文案生成…");
    try {
      const record = cliStopRecord(await request(cliStopPath(taskId, operation.id), cliStopBody()), operation);
      if (!record) throw new Error("operation_mismatch");
      if (taskOperationTaskId === taskId && taskOperationList?.task_id === taskId) {
        taskOperationList.operations = cliStopApply(taskOperationList.operations, record);
        notice("workspace-task-operation-status", cliStopAnnouncement(record, cliStrings()));
        if (record.state === "succeeded") refreshProductAfterLanguage(taskId);
      }
    } catch (error) {
      if (taskOperationTaskId === taskId) {
        notice("workspace-task-operation-status", cliStopErrorText(error?.code, cliStrings()), true);
      }
    } finally {
      taskOperationBusy = false;
      drawTaskOperationControls();
      if (!document.activeElement || document.activeElement === document.body) {
        el("workspace-task-operations-refresh").focus();
      }
      if (taskOperationTaskId && taskOperationTaskId !== taskId) loadTaskOperations(context.task, true);
    }
  }

  async function refreshProductAfterLanguage(taskId) {
    try {
      const response = await request("/api/tasks/" + encodeURIComponent(taskId));
      if (response?.task?.id !== taskId || context.task?.id !== taskId) return;
      adoptTask(response.task);
      if (taskOperationsPage()) loadTaskOperations(context.task, true);
    } catch {
      // The saved operation receipt remains readable. Reopening the task refreshes product data.
    }
  }

  function initTaskOperations() {
    const cards = el("workspace-task-operation-cards");
    for (const purpose of purposes) {
      const copy = taskOperationCopy[purpose];
      const section = node("section", "", "field");
      const title = node("h4", copy.name);
      const model = node("p", "", "muted");
      const scope = node("p", "", "muted");
      const inputField = node("div", "", "field");
      let prompt = null;
      if (copy.prompt) {
        prompt = node("textarea");
        prompt.id = "workspace-task-prompt-" + purpose;
        prompt.maxLength = 2000;
        prompt.rows = 2;
        const label = node("label", copy.prompt);
        label.htmlFor = prompt.id;
        inputField.append(label, prompt);
      }
      const start = control(copy.start, (event) => {
        if (event.isTrusted) askTaskOperation(purpose);
      });
      start.id = "workspace-task-start-" + purpose;
      const results = node("ul");
      results.id = "workspace-task-result-" + purpose;
      results.setAttribute("aria-live", "polite");
      section.append(title, model, scope, inputField, start, results);
      cards.append(section);
      taskOperationActions[purpose] = {section, model, scope, inputField, prompt, start, results};
    }
    const chain = el("workspace-task-ordinary-chain-confirm");
    chain.querySelector("form").addEventListener("submit", (event) => {
      if (!event.isTrusted) event.preventDefault();
    });
    chain.addEventListener("close", () => {
      const approval = ordinaryChainApproval;
      ordinaryChainApproval = null;
      if (approval && chain.returnValue === "approve") runOrdinaryVisualChain(approval);
    });
    el("workspace-task-provider-confirm").querySelector("form").addEventListener("submit", (event) => {
      if (!event.isTrusted) event.preventDefault();
    });
    el("workspace-task-provider-confirm-ack").addEventListener("change", (event) => {
      el("workspace-task-provider-approve").disabled = !event.target.checked;
    });
    el("workspace-task-provider-confirm").addEventListener("close", (event) => {
      const approval = taskOperationApproval;
      taskOperationApproval = null;
      if (approval && event.target.returnValue === "approve") runTaskOperation(approval);
      else restoreTaskOperationFocus(approval);
    });
    el("workspace-task-operations-refresh").addEventListener("click", () => loadTaskOperations(context.task));
  }

  function updateTaskOperations() {
    // A Video bind still in flight must not hold the lock once the user has left the Video entry.
    if (!v2ModelWorkspace() || !videoEntryActive()) cancelVideoBind();
    placeTaskOperations();
    const task = taskOperationsPage() ? context.task : null;
    const section = el("workspace-task-provider-operations");
    const wasHidden = section.hidden;
    section.hidden = !v2ModelWorkspace() || !task;
    if (!v2ModelWorkspace()) return;
    // Track the saved task, not the page, so a typed prompt survives Poster <-> Video Tasks navigation.
    const id = context.task?.id || null;
    if (id !== taskOperationTaskId) {
      taskOperationTaskId = id;
      taskOperationList = null;
      taskOperationApproval = null;
      for (const {prompt} of Object.values(taskOperationActions)) {
        if (prompt) prompt.value = "";
      }
      notice("workspace-task-operation-status");
      if (task) loadTaskOperations(task, true);
    } else if (task && wasHidden) {
      // Reopening the entry restores saved progress from the local receipt.
      loadTaskOperations(task, true);
    }
    drawTaskOperationControls();
  }

  initTaskOperations();

  function v2TaskLabel(purpose) {
    const assignment = v2Snapshot?.assignments[purpose];
    return assignment ? [assignment.model_id, assignment.label, v2Execution(purpose, assignment)].filter(Boolean).join(" · ")
      : v2Execution(purpose, null);
  }

  function v2DispatchControl(target, purpose, applicable) {
    if (!applicable || !target || !v2Snapshot?.fixture || v2Snapshot.assignments[purpose]?.execution !== "fixture_ready") {
      target.hidden = true;
      return;
    }
    target.hidden = false;
  }

  async function v2Dispatch(purpose) {
    const button = document.querySelector("[data-v2-dispatch='" + purpose + "']");
    const result = document.querySelector("[data-v2-dispatch-result='" + purpose + "']");
    if (!v2Snapshot?.fixture || !v2Snapshot.assignments[purpose] || button.disabled) return;
    const assignment = v2Snapshot.assignments[purpose];
    button.disabled = true;
    result.textContent = "正在请求本机替身。";
    try {
      const receipt = await request("/api/model-workspace/dispatch-test", {purpose});
      if (receipt?.mode !== "fixture" || receipt.purpose !== purpose || receipt.model_id !== assignment.model_id ||
          receipt.account_id !== assignment.account_id) throw new Error("route_mismatch");
      result.textContent = "本机路由回执 · " + receipt.model_id + " · 真实调用未验证。";
    } catch {
      result.textContent = "本机路由未通过。请核对此用途的模型与账户。";
    } finally {
      button.disabled = false;
    }
  }

  function updateV2Needs() {
    updateTaskOperations();
    const newImage = el("workspace-image-new").checked;
    const newVideo = el("workspace-video-new").checked;
    const task = context.task;
    const language = v2Snapshot?.assignments.language;
    const confirmedCopy = Boolean(task?.confirmed_copy);
    el("workspace-model-shortcut").textContent = language ? "已选择语言模型" : "添加账户并按用途选择模型";
    el("workspace-language-need").textContent = confirmedCopy
      ? "本任务已有确认文案，本机排版沿用该文案。新任务的卖点 Skill 和商城 Agent 需要可执行的语言模型。"
      : "卖点草稿 · " + v2TaskLabel("language");
    el("workspace-image-gate").hidden = !newImage;
    el("workspace-image-summary").textContent = newImage ? v2TaskLabel("image") : "商品图和版式在本机处理，无需生图";
    el("workspace-image-need").textContent = v2TaskLabel("image") + " 可改用已有商品图继续。";
    const douyinReview = Boolean(el("workspace-video-douyin-review")?.checked);
    el("workspace-video-local").hidden = newVideo || douyinReview;
    el("workspace-video-cloud").hidden = !newVideo || douyinReview;
    if (el("workspace-video-douyin")) el("workspace-video-douyin").hidden = !douyinReview;
    el("workspace-video-need").textContent = v2TaskLabel("video") + " 可改用已有视频继续剪辑。";
    renderVideoTaskBar();
    autoBindVideoTask();
    for (const [purpose, applicable] of [["language", !confirmedCopy], ["image", newImage], ["video", newVideo]]) {
      const control = document.querySelector("[data-v2-dispatch='" + purpose + "']");
      v2DispatchControl(control, purpose, applicable);
    }
  }

  for (const button of document.querySelectorAll("[data-v2-dispatch]")) {
    button.addEventListener("click", (event) => {
      if (event.isTrusted) v2Dispatch(button.dataset.v2Dispatch);
    });
  }


  function updateNeeds() {
    if (v2ModelWorkspace()) {
      updateV2Needs();
      return;
    }
    if (customerModelWorkspace()) {
      updateCustomerNeeds();
      return;
    }
    const picked = currentModel("language");
    el("workspace-model-shortcut").textContent = picked?.model.runnable
      ? "已配置语言模型替身" : "尚未配置语言模型";
    el("workspace-language-need").textContent = picked?.model.runnable
      ? picked.model.name + " · 本机替身"
      : "待配置支持工具调用的模型";
    const newImage = el("workspace-image-new").checked;
    el("workspace-image-gate").hidden = !newImage;
    el("workspace-image-summary").textContent = newImage ? "生成新图片需要配置" : "用已有商品图，无需配置";
    el("workspace-image-need").textContent = currentModel("image")
      ? "已选图片生成模型。此预览还无法发起生图，可先用已有图片或稍后处理。"
      : "生成新产品图需要选择图片生成模型。可以先改用已有图片或稍后处理。";
    const newVideo = el("workspace-video-new").checked;
    const douyinReview = Boolean(el("workspace-video-douyin-review")?.checked);
    el("workspace-video-local").hidden = newVideo || douyinReview;
    el("workspace-video-cloud").hidden = !newVideo || douyinReview;
    if (el("workspace-video-douyin")) el("workspace-video-douyin").hidden = !douyinReview;
    el("workspace-video-need").textContent = currentModel("video")
      ? "已选视频生成模型。此预览还无法生成新镜头，可先使用已有视频或稍后处理。"
      : "生成新镜头需要配置视频生成模型。已有视频可直接剪辑。";
  }

  window.DTWorkspace = {
    openModels,
    reloadCustomer,
    reloadV2: v2Change,
    showOrdinaryVisualChain,
    openOrdinaryVisualChain,
    canSave() {
      if (v2ModelWorkspace() || !el("workspace-image-new").checked) return true;
      notice("poster-status", "新图片还未准备好。改用已有图片后可保存这份资料。", true);
      return false;
    },
    canStart(task) {
      if (v2ModelWorkspace()) {
        notice("poster-token-plan-error", "当前连接配置还不能执行真实商品会话。可查看模型的验证状态。", true);
        return false;
      }
      if (!task) {
        notice("poster-status", "请先保存商品图片和资料。可以先在模型连接里查看已配置的模型。", true);
        return false;
      }
      if (task.token_plan_acceptance?.detail?.requested && !task.token_plan_acceptance.detail.ready) {
        notice("poster-token-plan-error", modelAccessReason(task), true);
        if (!el("poster-task-detail-edit").hidden) el("poster-task-detail-edit").open = true;
        return false;
      }
      if (customerModelWorkspace() && customerSnapshot?.connection?.state === "ready") return true;
      if (!customerModelWorkspace() && currentModel("language")?.model.runnable) return true;
      notice("poster-token-plan-error", customerModelWorkspace() ? "请在 Windows 本机窗口选择支持工具调用的语言模型，再回到原任务开始。" : "请先选一个支持工具调用的语言模型，再回来开始生成。", true);
      openModels("poster");
      return false;
    }
  };

  el("workspace-model-form").addEventListener("submit", (event) => {
    event.preventDefault();
    if (!event.isTrusted || !snapshot || pending) return;
    const plan = activePlan();
    const typed = el("mc-key").value;
    el("mc-key").value = "";
    if (typed && !demoScenarios.has(typed)) {
      notice("mc-connect-status", "这个预览仅接受本地测试替身。请勿输入真实 API Key。", true);
      return;
    }
    notice("mc-connect-status", "正在读取本机替身目录。");
    change("connect", {
      provider: el("mc-provider").value,
      plan: plan.id,
      workspace: plan.needs_workspace ? el("mc-workspace").value.trim() : "",
      label: el("mc-label").value.trim(),
      key: typed || el("mc-scenario").value,
      ...(reconnect && reconnect.provider === el("mc-provider").value && reconnect.plan === plan.id
        && reconnect.workspace === (plan.needs_workspace ? el("mc-workspace").value.trim() : "") ? {account_id: reconnect.id} : {})
    }, "mc-connect-status", plan.source === "official"
      ? "官方套餐目录已载入。此账户的权限尚未验证。"
      : "替身目录已处理。请查看下方账户及目录结果。");
  });
  el("mc-provider").addEventListener("change", () => { reconnect = null; providerChange(); });
  el("mc-plan").addEventListener("change", () => { reconnect = null; planChange(); });
  for (const purpose of purposes) {
    el("mc-assign-" + purpose).addEventListener("change", (event) => {
      const value = event.target.value;
      const colon = value.indexOf(":");
      const selection = value ? {account_id: value.slice(0, colon), model_id: value.slice(colon + 1)}
        : {account_id: null, model_id: null};
      change("assign", {purpose, ...selection}, "mc-assign-status", value ? "已保存此用途。" : "此用途已清除。");
    });
  }
  for (const [id, view] of [
    ["workspace-open-video", "video"], ["workspace-all-tasks", "tasks"], ["workspace-open-roles", "role"],
    ["workspace-video-transcribe", "transcription"], ["workspace-video-later", "home"], ["workspace-image-later", "home"]
  ]) el(id).addEventListener("click", () => setPage(view, true));
  for (const id of ["workspace-new-product", "workspace-reset-product"]) el(id).addEventListener("click", newProduct);
  for (const id of ["workspace-open-models", "settings-model-link"]) el(id).addEventListener("click", () => openModels());
  for (const id of ["workspace-product-models", "workspace-image-models"]) el(id).addEventListener("click", () => openModels("poster"));
  el("workspace-video-models").addEventListener("click", () => openModels("video"));
  el("mc-return").addEventListener("click", () => {
    const view = returnView || "home";
    const trigger = modelReturnFocus;
    returnView = null;
    modelReturnFocus = null;
    setPage(view, true);
    if (trigger?.isConnected && trigger.getClientRects().length) trigger.focus({preventScroll:true});
  });
  el("workspace-video-edit").addEventListener("click", () => {
    const site = context.task?.site;
    if (["CN", "PH"].includes(site)) el("role-site").value = site;
    updateRoleControls();
    el("role-tool").value = "director-local-montage";
    updateRoleControls();
    setPage("role", true);
  });
  el("workspace-video-reuse").addEventListener("click", () => {
    el("workspace-video-existing").checked = true;
    updateNeeds();
  });
  el("workspace-image-reuse").addEventListener("click", () => {
    el("workspace-image-existing").checked = true;
    updateNeeds();
  });
  for (const id of ["workspace-image-existing", "workspace-image-new", "workspace-video-new", "workspace-video-existing"]) {
    el(id).addEventListener("change", updateNeeds);
  }
  function productChanged() {
    context.draftRevision += 1;
    draftedProduct = true;
    clearedProduct = null;
    writeProductDraft();
    updateDraftActions();
  }
  el("poster-form").addEventListener("input", productChanged);
  el("poster-form").addEventListener("change", event => {
    if (event.target.type === "file") productChanged();
  });
  el("workspace-clear-product").addEventListener("click", () => {
    if (!draftedProduct || context.submitting || !window.confirm("清空这份未保存的商品草稿？可以在继续编辑前撤回。")) return;
    clearedProduct = captureProduct();
    resetProductForm();
    updateDraftActions();
    notice("workspace-draft-status", "草稿已清空。继续编辑前，可以撤回清空。");
    el("workspace-undo-product").focus();
  });
  el("workspace-undo-product").addEventListener("click", () => {
    if (!clearedProduct || context.submitting) return;
    const input = clearedProduct;
    clearedProduct = null;
    draftedProduct = true;
    context.draftRevision += 1;
    const filesRestored = applyProduct(input);
    writeProductDraft();
    updateDraftActions();
    notice("workspace-draft-status", filesRestored ? "原草稿已恢复。" : "原文字已恢复，请重新选择图片。");
    el("workspace-clear-product").focus();
  });
  el("product-file").addEventListener("change", updateLocalPreview);
  el("workspace-source-preview").addEventListener("error", () => { el("workspace-source-preview").hidden = true; });
  function activateModelWorkspace() {
    const v2 = v2ModelWorkspace();
    const customer = customerModelWorkspace();
    el("mc-v2-content").hidden = !v2;
    el("mc-customer-content").hidden = v2 || !customer;
    el("mc-preview-content").hidden = v2 || customer;
    el("mc-preview-intro").hidden = v2 || customer;
    el("mc-customer-intro").hidden = v2 || !customer;
    if (v2) {
      el("mc-title").textContent = "模型连接";
      el("workspace-local-files-note").textContent = "商品照片、草稿和导出文件留在本机。获取模型目录不会发送商品资料。";
      v2Change();
    } else if (customer) {
      el("mc-title").textContent = "模型连接";
      reloadCustomer();
    } else if (context.session?.model_workspace_preview) reloadModels();
  }
  document.addEventListener("dt-session", activateModelWorkspace);
  document.addEventListener("dt-view", (event) => {
    if (event.detail !== "models") returnView = null;
    el("mc-return").hidden = !returnView;
    if (event.detail === "models") {
      if (v2ModelWorkspace()) v2Change();
      else if (customerModelWorkspace()) reloadCustomer();
      else if (!snapshot && context.session?.model_workspace_preview) reloadModels();
    }
    if (event.detail === "home") renderRecent();
    if (event.detail === "poster") renderProductState();
    if (v2ModelWorkspace()) updateNeeds();
  });
  document.addEventListener("dt-tasks", () => {
    renderRecent();
    if (v2ModelWorkspace()) updateNeeds();
  });
  document.addEventListener("dt-task", () => {
    renderRecent();
    renderProductState();
    // bindVideoTask clears pending before adopting. A different task adopted now came from elsewhere;
    // a background refresh of the task held when the switch began (pollTask) leaves the switch alone.
    if (bindVideoTask.pending && (context.task?.id || null) !== bindVideoTask.fromTaskId) cancelVideoBind();
    updateNeeds();
  });
  document.addEventListener("dt-saved-product", event => {
    if (event.detail?.clearDraft) {
      clearedProduct = null;
      resetProductForm();
      notice("workspace-draft-status");
      updateDraftActions();
    }
    if (event.detail?.showSaved && context.page === "poster") {
      window.scrollTo(0, 0);
      el("workspace-result-heading").focus({preventScroll:true});
    }
  });
  restoreProductDraft();
  if (context.session) activateModelWorkspace();
  renderProductState();
  updateNeeds();
})();
