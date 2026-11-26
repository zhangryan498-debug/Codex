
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
    el("workspace-video-local").hidden = newVideo;
    el("workspace-video-cloud").hidden = !newVideo;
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
    }, "button neutral");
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

  function openModels(from) {
    returnView = from || null;
    el("mc-return").hidden = !returnView;
    el("mc-return").textContent = from === "video" ? "返回视频任务" : "返回原任务";
    setPage("models", true);
  }

  function renderRecent() {
    const tasks = context.jobs.slice(0, 4);
    const list = el("workspace-recent");
    el("workspace-empty").hidden = tasks.length > 0;
    list.hidden = tasks.length === 0;
    const rows = tasks.map((task) => {
      const item = node("article", "", "ws-task-row");
      const title = node("div");
      title.append(node("strong", task.title || "未命名任务"), node("small", viewLabels[pageForTask(task)], "muted"));
      const state = node("span", taskStatus(task), "ws-chip");
      const open = control(task.status === "ready" ? "查看结果" : "继续处理", () => openTask(task.id, true));
      item.append(title, state, open);
      return item;
    });
    list.replaceChildren(...rows);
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
    if (task) {
      el("workspace-product-subtitle").textContent = task.title + " · " + taskStatus(task);
    } else {
      el("workspace-product-subtitle").textContent = "保存商品照片和已确认的信息后，再开始制作。";
    }
  }

  function newProduct() {
    if (draftedProduct && !window.confirm("要清空尚未保存的表单并新建商品任务吗？已经保存的任务仍可在任务记录中找到。")) return;
    if (typeof stopPolling === "function") stopPolling();
    context.task = null;
    context.version = null;
    context.fixture = null;
    el("poster-form").reset();
    updateLocalPreview();
    updateCombinedForm();
    showSource();
    renderResult();
    notice("poster-status");
    draftedProduct = false;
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

  function updateNeeds() {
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
    el("workspace-video-local").hidden = newVideo;
    el("workspace-video-cloud").hidden = !newVideo;
    el("workspace-video-need").textContent = currentModel("video")
      ? "已选视频生成模型。此预览还无法生成新镜头，可先使用已有视频或稍后处理。"
      : "生成新镜头需要配置视频生成模型。已有视频可直接剪辑。";
  }

  window.DTWorkspace = {
    openModels,
    reloadCustomer,
    canSave() {
      if (!el("workspace-image-new").checked) return true;
      notice("poster-status", "新图片还未准备好。改用已有图片后可保存这份资料。", true);
      return false;
    },
    canStart(task) {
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
    returnView = null;
    setPage(view, true);
  });
  el("workspace-video-edit").addEventListener("click", () => {
    el("role-site").value = "CN";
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
  el("poster-form").addEventListener("input", () => { draftedProduct = true; });
  el("product-file").addEventListener("change", updateLocalPreview);
  el("workspace-source-preview").addEventListener("error", () => { el("workspace-source-preview").hidden = true; });
  function activateModelWorkspace() {
    const customer = customerModelWorkspace();
    el("mc-customer-content").hidden = !customer;
    el("mc-preview-content").hidden = customer;
    el("mc-preview-intro").hidden = customer;
    el("mc-customer-intro").hidden = !customer;
    if (customer) {
      el("mc-title").textContent = "模型连接";
      reloadCustomer();
    } else if (context.session?.model_workspace_preview) reloadModels();
  }
  document.addEventListener("dt-session", activateModelWorkspace);
  document.addEventListener("dt-view", (event) => {
    if (event.detail !== "models") returnView = null;
    el("mc-return").hidden = !returnView;
    if (event.detail === "models") {
      if (customerModelWorkspace()) reloadCustomer();
      else if (!snapshot && context.session?.model_workspace_preview) reloadModels();
    }
    if (event.detail === "home") renderRecent();
    if (event.detail === "poster") renderProductState();
  });
  document.addEventListener("dt-tasks", renderRecent);
  document.addEventListener("dt-task", () => {
    renderRecent();
    renderProductState();
  });
  document.addEventListener("dt-saved-product", () => {
    draftedProduct = false;
    if (context.page === "poster") {
      window.scrollTo(0, 0);
      el("workspace-result-heading").focus({preventScroll:true});
    }
  });
  if (context.session) activateModelWorkspace();
  renderProductState();
  updateNeeds();
})();
