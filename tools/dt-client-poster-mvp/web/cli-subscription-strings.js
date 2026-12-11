/* Fixed Chinese user-facing strings for local CLI subscriptions (baseline rev 2.1, §1 / C1–C3).
 * Plain browser script: no imports. Loaded by index.html before workspace-design.js (slice F1). */
(function (root) {
  "use strict";

  var outcomes = Object.freeze({
    not_installed: "未检测到该命令行工具，任务没有发送。请先安装，再点击“重新检测”后重新提交。",
    version_unsupported: "该命令行工具的版本尚未通过兼容验证，任务没有发送。请换用已支持的版本，重新检测后再提交。",
    not_logged_in: "命令行工具尚未登录。请在单独的终端窗口中，用该工具自带的方式登录订阅账户，然后重新检测再提交。",
    wrong_auth_method: "当前登录方式不是订阅账户登录。请在单独的终端窗口中改用订阅账户登录，重新检测后再提交。",
    account_busy: "该订阅账户正在处理另一项任务。请等它完成后再提交。",
    selection_changed: "模型选择已经变化。请在模型连接中确认当前模型后重新提交。",
    cli_language_only: "本地命令行订阅只能用于文案任务。图片和视频请改用其他模型连接。",
    model_unavailable: "所选模型当前不可用。请在模型连接中重新选择模型后再提交。",
    subscription_limit: "订阅额度已用完或已达上限。请等额度恢复后再提交，或改用其他模型连接。",
    rate_limited: "请求过于频繁，服务方暂时限流。请稍等片刻后重新提交。",
    timeout: "任务未在规定时间内完成，已经停止，没有保存文案。请稍后重新提交。",
    cancelled: "任务已停止，没有保存文案。如需继续，请重新提交。",
    interrupted: "任务因工作台中断而没有完成，系统不会自动重试。请核对后重新提交。",
    bad_response: "返回结果没有通过校验，没有保存文案。请重新提交。",
    failed: "任务没有完成，也没有保存文案。请点击“重新检测”后再试。"
  });

  var probeStates = Object.freeze({
    not_installed: "未安装：没有检测到该命令行工具。安装后请点击“重新检测”。",
    version_unsupported: "版本不受支持：已安装的版本尚未通过兼容验证。请换用已支持的版本后重新检测。",
    not_logged_in: "未登录：请在单独的终端窗口中登录订阅账户，然后重新检测。",
    wrong_auth_method: "登录方式不符：当前不是订阅账户登录。请在单独的终端窗口中改用订阅账户登录后重新检测。",
    login_unknown: "登录状态未确认：暂时无法确认是否为订阅账户登录。请在单独的终端窗口中检查登录方式，然后点击“重新检测”。",
    session_confirmed: "已确认订阅登录，可用于文案任务。",
    busy: "忙碌中：该命令行工具正在处理另一项任务，请稍后再试。",
    offline: "无法连接：请检查网络后点击“重新检测”。",
    error: "检测未完成：请稍后点击“重新检测”。"
  });

  var requestErrors = Object.freeze({
    not_cli_language_operation: "只有本地命令行订阅的文案任务可以在这里停止，该任务记录保持不变。"
  });

  var notices = Object.freeze({
    submission_may_have_started: "请求可能已经发给服务方。即使已经停止，服务方仍可能计入本次用量。",
    login_unknown_uncertainty: "本次任务只会通过订阅账户运行，但提交前未能确认登录状态和订阅额度。提交后可能消耗本次订阅用量。请确认后再提交。"
  });

  var own = Object.prototype.hasOwnProperty;

  function outcomeText(code) {
    return typeof code === "string" && own.call(outcomes, code) ? outcomes[code] : outcomes.failed;
  }

  function storedReasonText(reason) {
    if (typeof reason !== "string" || reason.indexOf("cli_") !== 0) return outcomes.failed;
    var code = reason.slice(4);
    return own.call(outcomes, code) ? outcomes[code] : outcomes.failed;
  }

  root.DTCliSubscriptionStrings = Object.freeze({
    outcomes: outcomes,
    probeStates: probeStates,
    requestErrors: requestErrors,
    notices: notices,
    outcomeText: outcomeText,
    storedReasonText: storedReasonText
  });
})(typeof window !== "undefined" ? window : this);
