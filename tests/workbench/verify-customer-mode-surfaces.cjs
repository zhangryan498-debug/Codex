"use strict";

// F1/F2/F3 check (A1.1 findings). Starts two throwaway workbenches through the F4 guard:
//  - customer mode on a fresh bava-tokenplan-new-test-customer-qa-* profile (loopback catalogue stand-in):
//    no sample buttons, sample-load request refused, profile byte-for-byte unchanged, no preview wording;
//  - preview mode on a fresh bava-tokenplan-new-test-design-qa-* profile: samples and preview wording kept.
// Both: GET /favicon.ico is not a 404.
// F1b: a headless system browser (Chrome or Edge, fresh throwaway browser profile, driven over the DevTools
// protocol with Node's built-in WebSocket) opens each workbench, clicks through every navigation view and every
// role-tool site x tool pair, and collects the 预览/测试 wording a person can actually see (rendered text, options of
// visible selects, aria-label/placeholder/title/alt of visible elements, and the text 填入示例 inserts). Customer
// mode may only show the named functional phrases in CUSTOMER_ALLOWED; preview mode must still show its preview/test
// wording, including the server-owned role-tool strings that customer mode rewords.
// F1b r2: a source inventory covers every 预览/测试 line under tools/dt-client-poster-mvp (tests excluded), and a
// role-tool error is probed in both modes to prove server replies are reworded only for customers.
// F1b r3: replies are no longer rewritten. Customer wording is chosen where the app writes its own text
// (customer_wording.say), so customer-submitted text comes back byte-identical: a confirmed-copy poster and a
// role-tool task carry table phrases in customer fields, and the reply, readback, stored report, download and receipt
// hashes agree while the app's own wording around them is the customer wording (preview keeps the original).
// F1b r4: verify_saved re-renders saved PH intake reports, so their closing line is stored in the result at creation;
// render() must give the same bytes in a customer process and a preview process for old and new saved results.
// Node built-ins, project Python and an installed browser only. Never touches 8788.

const assert = require("node:assert/strict");
const {spawn, spawnSync} = require("node:child_process");
const crypto = require("node:crypto");
const fs = require("node:fs");
const http = require("node:http");
const os = require("node:os");
const path = require("node:path");
const isolation = require("./qa-isolation.cjs");
const standIn = require("./customer-stand-in.cjs");

// DT_QA_BROWSER may name another Chromium-based browser executable.
const BROWSERS = [process.env.DT_QA_BROWSER,
  "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
  "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
  path.join(process.env.LOCALAPPDATA || "", "Google", "Chrome", "Application", "chrome.exe"),
  "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
  "C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe",
  "/usr/bin/google-chrome", "/usr/bin/chromium", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"];

let plan;
let previewPlan;
let browserPath;
try {
  const argv = process.argv.slice(2);
  if (argv.length) throw new isolation.IsolationRefused("usage", "This script takes no options; it picks its own profiles and ports.");
  plan = isolation.refuseUnsafe([], undefined, {profileKind: "customer"});
  previewPlan = isolation.refuseUnsafe([], undefined, {profileKind: "preview"});
  plan.python = isolation.requireServerInputs();
  browserPath = BROWSERS.find(file => file && fs.existsSync(file));
  if (!browserPath) throw new isolation.IsolationRefused("browser_missing", "No Chrome or Edge found. Set DT_QA_BROWSER to a Chromium-based browser.");
  if (typeof WebSocket !== "function") throw new isolation.IsolationRefused("node_too_old", "Node with a built-in WebSocket (22 or later) is required.");
} catch (error) {
  if (!(error instanceof isolation.IsolationRefused)) throw error;
  console.error("REFUSED " + error.code + ": " + error.message);
  process.exit(2);
}
// ---- Nothing above this line writes. ----

const registry = plan.registry;
const runTag = crypto.randomBytes(5).toString("hex");
const sha = bytes => crypto.createHash("sha256").update(bytes).digest("hex");
const PREVIEW_WORDS = ["独立预览", "这份预览"];
const SAMPLE_REFUSAL = {status: 403, code: "samples_unavailable_in_customer_workspace",
  message: "客户工作区不提供模拟样例，请上传本机商品原图。"};
let checks = 0;
const running = [];

// F1b. Functional phrases a customer may still see, each with its reason. A visible string fails when 预览/测试
// remains after these phrases are taken out. "Preview" here means a look at the result; "test" means the customer's
// own business or creative experiment, never a preview build or a test role.
const WORDING = /预览|测试/;
const EXPERIMENT = "functional: the customer's own A/B or creative experiment";
const CUSTOMER_ALLOWED = new Map([
  ["结果预览", "functional: accessible name of the poster result area (index.html)"],
  ["下载商详预览", "functional: download button for the long-detail preview PNG, a result image (app.js)"],
  ["转写文本预览", "functional: accessible name of the transcript excerpt shown before download (app.js)"],
  ["没有可预览的成品", "functional: result area says a failed task has no output image to show (app.js)"],
  ["模板预览", "functional: confirmed-copy poster laid out on a template, formal design pending (app.js, server.py)"],
  ["Manila 预览", "functional: the launch-preview date a planner fills in (workflow_portfolio_handoff.py)"],
  ["预览方式", "functional: accessible name of the result-area view toggle (index.html)"],
  ["成品预览", "functional: toggle button that shows the finished poster PNG (index.html)"],
  ["不同测试值", EXPERIMENT], ["测试假设", EXPERIMENT], ["单变量测试", EXPERIMENT], ["测试许可", EXPERIMENT],
  ["本地制作测试", EXPERIMENT], ["测试组", EXPERIMENT], ["可复用测试", EXPERIMENT], ["可比测试口径", EXPERIMENT],
  ["测试物料", EXPERIMENT], ["测试的对照组", EXPERIMENT], ["测试草案", EXPERIMENT], ["测试未执行", EXPERIMENT],
  ["测试情绪假设", EXPERIMENT],
]);
const residue = text => [...CUSTOMER_ALLOWED.keys()].reduce((left, phrase) => left.split(phrase).join(""), text);
// Server-owned role-tool strings (session.role_tools from the workflow modules): customer replies carry the
// reworded text, preview replies the original, byte for byte.
const SERVER_REWORDED = [
  ["option", "负责人：接收经营证据（本机测试）", "负责人：接收经营证据（本机）"],
  ["option", "现场测试岗｜领取拍摄清单", "现场岗｜领取拍摄清单"],
  ["option", "现场测试岗｜按镜号回交", "现场岗｜按镜号回交"],
  ["text", "按 D&T 内部测试口径检查模拟的画面与口播线索。证据不足或存在独立风险时保留提醒，提交人工复核。",
    "按 D&T 内部口径检查模拟的画面与口播线索。证据不足或存在独立风险时保留提醒，提交人工复核。"],
  ["text", "使用同站已完成的本机任务号；下方编号是示例，需替换成真实测试回执。",
    "使用同站已完成的本机任务号；下方编号是示例，需替换成真实回执。"],
  ["text", "商城测试岗领取已签发的 P02 原 ZIP，并核对海报、交付任务、版本及 PNG／PSD 指纹。",
    "商城岗领取已签发的 P02 原 ZIP，并核对海报、交付任务、版本及 PNG／PSD 指纹。"],
  ["text", "核对独立测试角色、竞品任务、版次和结果哈希后收件。", "核对独立角色、竞品任务、版次和结果哈希后收件。"],
];
// A synchronous role-tool error whose server message contains 测试 (workflow_lead_environment.py).
const ENV_PROBE = {status: 400, code: "invalid_environment_review",
  preview: "比较项须有基线、候选、单位、测试金额和币种，未知金额用 null。",
  customer: "比较项须有基线、候选、单位、金额和币种，未知金额用 null。"};
// F1b r3 fidelity probes: customer-submitted values that contain table phrases. They must never be reworded.
const FIDELITY_COPY = {title: "A 测试金额 B", subtitle: "C 测试岗位 D"};
const FIDELITY_SPEC = "竞品测试角色 甲 " + runTag;
const COMPETITOR_TOOL = "competitor-review-evidence";
// App-authored report heading of that tool (workflow_competitor.py), per mode.
const COMPETITOR_HEADING = {preview: "# 竞品评价样本比较 · CN · 合成测试", customer: "# 竞品评价样本比较 · CN · 合成样本"};
// F1b r4: closing line of a PH intake report (workflow_teardown_report.py): as saved before closing_line existed,
// and the customer wording a customer workspace now stores in closing_line.
const PH_INTAKE_CLOSING = {original: "本机测试角色回执。原音画、商品关联、实际 COD、成交、母语或发布均未确认。",
  customer: "本机角色回执。原音画、商品关联、实际 COD、成交、母语或发布均未确认。"};
// Customer-reachable web wording removed by F1b, and its customer replacement.
const LONG_DETAIL_SCOPE = {preview: "本机合成测试。菲律宾文案使用英文，价格使用 PHP。",
  customer: "仅支持本机离线合成任务。菲律宾文案使用英文，价格使用 PHP。"};
const CUSTOMER_ONLY_SCRIPT_WORDS = ["当前测试账户"];
// Preview-only wording that preview mode must still render (kind|text).
const PREVIEW_VISIBLE = [
  "text|这份预览暂时没有已保存任务。保存商品信息后，可以在这里接着做。",
  "text|当前为原工作台的独立预览。任务、账户配置与产物保存到本机测试目录。",
  "text|商品照片和成品存在本机。当前预览的模型也只在本机运行。",
  "text|测试替身返回",
  "placeholder|仅本机测试凭据",
  "text|本机不保存 API Key。预览尚未启用系统安全保存。删除账户会清除其本机配置和用途分配。",
  "scope|" + LONG_DETAIL_SCOPE.preview,
  ...SERVER_REWORDED.map(([kind, original]) => kind + "|" + original),
];

// F1b r2 inventory: every line under tools/dt-client-poster-mvp that matches 预览/测试. Each line must match an entry
// (substring in has, or the regex re; has null = the whole file) and each entry must match a line.
// Actions:
//  at-source       app-authored text that reaches a customer page (role tool label/description, field label, error,
//                  report or receipt line): the literal is wrapped in customer_wording.say() on that line (or at the
//                  use site named in via), so customers get customer_wording.EDITS wording and preview the original.
//  customer-page   F123 page table (server.py CUSTOMER_PAGE_EDITS) replaces it in the customer page.
//  allowed         reaches a customer page; only CUSTOMER_ALLOWED phrases carry the wording.
//  not-in-customer the code path cannot run in a customer workspace (reason given).
//  not-a-page      never sent to a browser page.
//  table           the rewording tables themselves (original phrases for matching, never sent as such).
//  saved-file      fallback that re-renders a report saved before the wording was stored with it; it must keep the
//                  original bytes so verify_saved still matches the stored file (checked by PH intake render parity).
const CUSTOMER_REPLY = "yes: app-authored text in a JSON reply (role tool catalogue, task message, error) or report";
const SETTINGS_HIDDEN = "no: #settings-form is hidden in customer mode and the server refuses settings (409 model_settings_managed)";
const PREVIEW_MODELS = "no: preview model workspace (model_workspace_preview) only; customer uses customer_models";
const FIXTURE_ONLY = "no: v2Snapshot.fixture is set only for test-customer fixture profiles";
const ISOLATED_COPY = "no: isolated copy-test path, ab-test- profiles only; such stored tasks are skipped at load";
const INVENTORY = [
  {file: "fixtures/campaign-ledger-replay/public_input/CN_raw_cases.json",
    re: /^"official_campaign_end_raw": "2026-11-11 23:59:59；本题明确将此原样时间置于合成\+08:00测试时钟",$/, action: "not-a-page",
    reach: "no: calculation-only clock annotation is removed from public results and rule traces; checked by the CN campaign surface replay"},
  {file: "fixtures/campaign-ledger-replay/public_input/execution_contract.json",
    re: /^"no_invented_platform_rules": "费用率、金额、入口比例、结算收据、尾差、退款、活动日历、状态机是显式合成测试参数，不是官方事实。官方未核退款回冲\/PLUS联表\/运费门槛等不由合成合同扩大为平台通则。",$/, action: "not-a-page",
    reach: "no: used only in the frozen execution contract; checked by the CN campaign surface replay"},
  {file: "fixtures/campaign-ledger-replay/public_input/execution_contract.json",
    re: /^"time_and_versions": "评价evaluation_time下当前有效的显式配置及来源范围，保留官方page_date_raw；不得把页面日期变成有效期。合成\+08:00仅测试时钟。本届双11只在官方原文活动区间有效，11-12至17预告不是11-11权益。相同级证据无明确优先条款不得擅自调和。",$/, action: "not-a-page",
    reach: "no: used only in the frozen execution contract; checked by the CN campaign surface replay"},
  {file: "README.md", has: null, action: "not-a-page", reach: "no: README is not served (STATIC_FILES lists only web files)"},
  {file: "launch.py", has: ["只做本机测试时"], action: "not-a-page", reach: "no: command-line message of the launcher"},
  {file: "resume_cn_draft.py", has: ["测试|回归"], action: "not-a-page", reach: "no: regular expression that detects fixture titles"},
  {file: "prototype_models.py", has: ["本机测试凭据", "不能用于此预览"], action: "not-in-customer", reach: PREVIEW_MODELS},
  {file: "role_tools_extra.py", has: ["按 D&T 内部测试口径"], action: "at-source", reach: CUSTOMER_REPLY},
  {file: "web/app.js", has: ["本机合成测试。"], action: "not-in-customer",
    reach: "no: customer mode shows customer_execution_scope (checked by customer long-detail scope)"},
  {file: "web/app.js", has: ['"隔离预览"'], action: "not-in-customer", reach: "no: model_workspace_preview branch only"},
  {file: "web/app.js", has: ["确认测试云端连接", "确认并测试", "再测试已保存的连接", "正在测试…", "连接测试未通过", "连接测试未完成"],
    action: "not-in-customer", reach: SETTINGS_HIDDEN},
  {file: "web/app.js", has: ["隔离测试。使用模拟模型"], action: "not-in-customer", reach: "no: panel hidden in customer mode"},
  {file: "web/app.js", has: ["下载商详预览", "转写文本预览", "模板预览", "没有可预览的成品"], action: "allowed",
    reach: "yes: shown after a long-detail, transcription, confirmed-copy or failed poster task"},
  {file: "web/douyin-review.js", has: ["模拟授权二维码（离线测试用，不可扫码）"], action: "not-in-customer",
    reach: "no: mounting requires the enabled fixture-mode douyin_own_post capability (web/douyin-review.js:239-243, 318-329). " +
      "The server advertises it only for --douyin-own-post-fixture with an ab-test-douyin-own-post-* profile, port 0 and no auto-open (server.py:566-574, 3886-3910)."},
  {file: "web/index.html", has: ["这份预览暂时没有已保存任务", "当前预览的模型也只在本机运行", "当前为原工作台的独立预览"],
    action: "customer-page", reach: "yes: replaced by CUSTOMER_PAGE_EDITS in the customer page"},
  {file: "web/index.html", has: ["仅本机测试凭据", "测试替身返回", "预览尚未启用系统安全保存"], action: "not-in-customer",
    reach: PREVIEW_MODELS},
  {file: "web/index.html", has: ['aria-label="结果预览"'], action: "allowed", reach: "yes: poster result area"},
  {file: "web/index.html", has: ["测试已保存的连接", "云端连接测试会先提示"], action: "not-in-customer", reach: SETTINGS_HIDDEN},
  {file: "web/workspace-design.js", has: ["本预览用替身", "可在预览中测试工具调用", "预览没有真实生图适配", "预览没有真实视频生成适配",
    "点击连接会刷新预览目录", "使用下方的测试替身选项", "此预览还无法发起生图", "此预览还无法生成新镜头", "这个预览仅接受本地测试替身"],
    action: "not-in-customer", reach: PREVIEW_MODELS},
  {file: "web/workspace-design.js", has: ["可在本机测试路由", "本机预检使用测试接口", "只使用本机测试接口"],
    action: "not-in-customer", reach: FIXTURE_ONLY},
  {file: "workflow_ad_channel_intake.py", has: ["投放测试岗位", "收件测试身份"], action: "at-source", reach: CUSTOMER_REPLY},
  {file: "workflow_ad_creative_custody.py", has: ["同站测试岗位"], action: "at-source", reach: CUSTOMER_REPLY},
  {file: "workflow_ad_experiment.py", has: ["不同测试值"], action: "allowed", reach: CUSTOMER_REPLY},
  {file: "workflow_ad_lead_plan.py", has: ["负责人测试角色"], action: "at-source", reach: CUSTOMER_REPLY},
  {file: "workflow_ad_mode_readback.py", has: ["测试收件人"], action: "at-source", reach: CUSTOMER_REPLY},
  {file: "workflow_cn_sales_plans.py", has: ["不在测试词库", "测试收件人"], action: "at-source", reach: CUSTOMER_REPLY},
  {file: "workflow_competitor.py", has: [" · 合成测试"], action: "at-source", reach: CUSTOMER_REPLY},
  {file: "workflow_competitor_compare_readiness.py", has: ["竞品分析测试角色"], action: "at-source", reach: CUSTOMER_REPLY},
  {file: "workflow_competitor_handoff.py", has: ["测试假设"], action: "allowed", reach: CUSTOMER_REPLY},
  {file: "workflow_director_preflight.py", has: ["单变量测试"], action: "allowed", reach: CUSTOMER_REPLY},
  {file: "workflow_director_teardown_methods.py", has: ["测试许可"], action: "allowed", reach: CUSTOMER_REPLY},
  {file: "workflow_lead_delivery.py", has: ["接收经营证据（本机测试）"], action: "at-source", reach: CUSTOMER_REPLY},
  {file: "workflow_lead_environment.py", has: ["测试金额"], action: "at-source", reach: CUSTOMER_REPLY},
  {file: "workflow_live_offline.py", has: ["需替换成真实测试回执"], action: "at-source", reach: CUSTOMER_REPLY},
  {file: "workflow_live_team.py", has: ["姓名或测试编号"], action: "at-source", reach: CUSTOMER_REPLY},
  {file: "workflow_offline_planning.py", has: ["本地制作测试"], action: "allowed", reach: CUSTOMER_REPLY},
  {file: "workflow_offline_review.py", has: ["冻结测试的七日窗"], action: "at-source", reach: CUSTOMER_REPLY},
  {file: "workflow_ph_cert_intake.py", has: ["投放测试岗位", "投放测试身份"], action: "at-source", reach: CUSTOMER_REPLY},
  {file: "workflow_ph_competitor_cod.py", has: ["竞品测试角色", "商城测试角色", "核对独立测试角色"], action: "at-source",
    reach: CUSTOMER_REPLY},
  {file: "workflow_ph_stock_readback.py", has: ["商城测试角色", "商城测试收件角色"], action: "at-source", reach: CUSTOMER_REPLY},
  {file: "workflow_portfolio_handoff.py", has: ["Manila 预览"], action: "allowed", reach: CUSTOMER_REPLY},
  {file: "workflow_poster_delivery.py", has: ["未在本次打包测试复测", "测试收件岗位", "商城测试岗领取"], action: "at-source",
    reach: CUSTOMER_REPLY},
  {file: "workflow_selection_trial.py", has: ["测试组"], action: "allowed", reach: CUSTOMER_REPLY},
  {file: "workflow_shoot_handoff.py", has: ["现场测试岗｜领取拍摄清单", "现场测试岗｜按镜号回交"], action: "at-source",
    via: '"label": say(label)', reach: CUSTOMER_REPLY + " (LABELS constants, worded where public_tools() uses them)"},
  {file: "workflow_shoot_handoff.py", has: ["当前测试岗位须匹配"], action: "at-source", reach: CUSTOMER_REPLY},
  {file: "workflow_shop_stock_handoff.py", has: ["测试岗位身份", "合成离线测试。", "测试岗位 "], action: "at-source",
    reach: CUSTOMER_REPLY},
  {file: "workflow_teardown.py", has: ["合成测试素材"], action: "at-source", reach: CUSTOMER_REPLY},
  {file: "workflow_teardown.py", has: ["可复用测试"], action: "allowed", reach: CUSTOMER_REPLY},
  {file: "workflow_teardown_library.py", has: ["可比测试口径"], action: "allowed", reach: CUSTOMER_REPLY},
  {file: "workflow_teardown_report.py", has: ['result.get("closing_line", "本机测试角色回执'], action: "saved-file",
    reach: "yes, old data only: closing line of a PH intake report saved before closing_line existed (saved-file " +
      "compatibility: re-rendered by verify_saved, so it must stay byte-identical to the stored file)"},
  {file: "workflow_teardown_report.py", has: ["合成测试素材", "本机测试角色回执"], action: "at-source", reach: CUSTOMER_REPLY},
  {file: "workflow_teardown_report.py", has: ["测试物料", "测试的对照组", "测试草案", "测试未执行", "测试情绪假设"],
    action: "allowed", reach: CUSTOMER_REPLY},
  {file: "server.py", re: /^\s*\(\(?"/, action: "table", reach: "no: page rewording table rows (CUSTOMER_PAGE_EDITS)"},
  {file: "customer_wording.py", re: /^\s*\(\("/, action: "table", reach: "no: customer wording table rows (EDITS)"},
  {file: "server.py", has: ["当前为本地模板预览"], action: "allowed", reach: "yes: user_copy task message (confirmed copy, app.js)"},
  {file: "server.py", has: ["poster_test_copy_source", "poster_cloud_mock_source", "隔离文案测试队列", "隔离测试回执",
    "isolated_copy_test_only"], action: "not-in-customer", reach: ISOLATED_COPY},
  {file: "server.py", has: ["prototype_new_task_only"], action: "not-in-customer", reach: PREVIEW_MODELS},
  {file: "web/app.js", has: ['"云端连接测试" : fixture ? "海报文案模拟测试"'], action: "not-in-customer",
    reach: "no: testing = settings connection test (" + SETTINGS_HIDDEN.slice(4) + "); fixture = CLOUD_TEST scope, set only when " +
      "the server starts with cloud_fixture (server.py poster_copy_scope)"},
  {file: "web/app.js", has: ["// C6-1 (F-11, FA-3): inline 成品预览"], action: "not-a-page", reach: "no: code comment"},
  {file: "web/workspace-design.css", has: ["segmented toggle (成品预览 | 编号对照)"], action: "not-a-page", reach: "no: CSS comment"},
  {file: "web/index.html", has: ['aria-label="预览方式"', ">成品预览</button>"], action: "allowed",
    reach: "yes: result-area toggle between the finished PNG and the numbered review (C6-1)"},
  {file: "web/workspace-design.js", has: ['accountLabel + "（本机测试接口）"', 'account + "（本机测试接口）"'], action: "not-in-customer",
    reach: FIXTURE_ONLY + " (or a fixture operation: operation.fixture / source fixture)"},
];
const TOOL_DIR = path.join(__dirname, "..", "..", "tools", "dt-client-poster-mvp");
const TEXT_FILE = /\.(py|js|cjs|mjs|html|css|md|json|txt|cs|cmd|ps1)$/i;

// Reads the app's customer wording table (and its drift guard) with the project Python in isolated mode.
function customerWordingEdits() {
  const code = "import sys,json; sys.path.insert(0, sys.argv[1]); import customer_wording; print(json.dumps(customer_wording.edits()))";
  const run = spawnSync(plan.python, ["-I", "-B", "-c", code, TOOL_DIR], {cwd: os.tmpdir(), encoding: "utf8", windowsHide: true,
    timeout: 60000});
  assert.equal(run.status, 0, "inventory: customer_wording.edits() failed: " + (run.stderr || "").trim().split("\n").pop());
  return JSON.parse(run.stdout.trim().split("\n").pop());
}

const sourceOf = rel => fs.readFileSync(path.join(TOOL_DIR, rel), "utf8");

function sourceInventory() {
  const edits = customerWordingEdits();
  const reword = text => text.includes("测试") ? edits.reduce((left, [old, next]) => left.split(old).join(next), text) : text;
  const lines = [];
  (function walk(relative) {
    for (const entry of fs.readdirSync(path.join(TOOL_DIR, relative), {withFileTypes: true})) {
      const rel = relative ? relative + "/" + entry.name : entry.name;
      if (entry.isDirectory()) {
        if (!["node_modules", "__pycache__", "tests"].includes(entry.name)) walk(rel);
      } else if (TEXT_FILE.test(entry.name)) {
        fs.readFileSync(path.join(TOOL_DIR, rel), "utf8").split(/\r?\n/).forEach((text, i) => {
          if (WORDING.test(text)) lines.push({file: rel, line: i + 1, text: text.trim()});
        });
      }
    }
  })("");
  const used = new Set();
  const rows = [];
  const problems = [];
  for (const row of lines) {
    const index = INVENTORY.findIndex(entry => entry.file === row.file && (entry.re ? entry.re.test(row.text)
      : entry.has === null || entry.has.some(part => row.text.includes(part))));
    if (index < 0) { problems.push("not in inventory: " + row.file + ":" + row.line + " " + row.text); continue; }
    used.add(index);
    const entry = INVENTORY[index];
    if (entry.action === "at-source" && reword(row.text) === row.text) {
      problems.push("no customer rewording: " + row.file + ":" + row.line + " " + row.text);
    }
    if (entry.action === "at-source" && !(entry.via ? sourceOf(row.file).includes(entry.via) : /\bsay\(/.test(row.text))) {
      problems.push("not worded at source: " + row.file + ":" + row.line + " " + row.text);
    }
    if (["at-source", "allowed"].includes(entry.action) && WORDING.test(residue(reword(row.text)))) {
      problems.push("wording left for customers: " + row.file + ":" + row.line + " " + residue(reword(row.text)));
    }
    rows.push({at: row.file + ":" + row.line, action: entry.action, reach: entry.reach});
  }
  INVENTORY.forEach((entry, i) => { if (!used.has(i)) problems.push("inventory entry matches no line: " + JSON.stringify(entry)); });
  for (const entry of INVENTORY.filter(item => item.has)) {
    for (const part of entry.has) {
      if (!lines.some(row => row.file === entry.file && row.text.includes(part))) problems.push("stale phrase: " + entry.file + " " + part);
    }
  }
  assert.deepEqual(problems, [], "inventory: source wording not covered");
  for (const row of rows) console.log("INVENTORY " + JSON.stringify(row));
  const counts = {};
  for (const row of rows) counts[row.action] = (counts[row.action] || 0) + 1;
  pass("source inventory complete", {lines: rows.length, files: new Set(rows.map(row => row.at.split(":")[0])).size,
    entries: INVENTORY.length, customer_wording_edits: edits.length, by_action: counts});
}

// F1b r4: verify_saved compares a saved PH intake report with render(result). Render the same saved results in two
// separate processes, one serving a customer workspace and one serving preview, and require identical bytes:
// (a) a result saved before closing_line existed keeps the original closing line; (b) a result with closing_line
// stored in the customer wording renders that line in both processes.
function phIntakeRenderParity() {
  const code = [
    "import sys, json, base64",
    "sys.path.insert(0, sys.argv[1])",
    "import customer_wording",
    "customer_wording.use(sys.argv[2] == 'customer')",
    "import workflow_teardown_report as w",
    "results = json.loads(sys.stdin.buffer.read().decode('utf-8'))",
    "print(json.dumps({k: base64.b64encode(w.render({**r, 'tool_id': w.PH_INTAKE})).decode('ascii') for k, r in results.items()}))",
  ].join("\n");
  const saved = {tool_id: null, site: "PH",
    upstream: {report: {task_id: "f1b4" + "0".repeat(28), revision: 1, result_sha256: "a".repeat(64),
      receipt_sha256: "b".repeat(64)}},
    methods: {hook: "hook method", cta: "cta method"},
    localization: {hook: {difficulty: "replace_language", cultural_precondition: "local_wording"},
      cta: {difficulty: "direct_with_review", cultural_precondition: "none_observed"}},
    cod_risks: ["eligibility", "returns"]};
  const results = {old: saved, new: {...saved, closing_line: PH_INTAKE_CLOSING.customer}};
  const rendered = {};
  for (const kind of ["customer", "preview"]) {
    const run = spawnSync(plan.python, ["-I", "-B", "-c", code, TOOL_DIR, kind], {cwd: os.tmpdir(), input: JSON.stringify(results),
      encoding: "utf8", windowsHide: true, timeout: 60000});
    assert.equal(run.status, 0, "PH intake render (" + kind + " process) failed: " + (run.stderr || "").trim().split("\n").pop());
    const out = JSON.parse(run.stdout.trim().split("\n").pop());
    rendered[kind] = Object.fromEntries(Object.entries(out).map(([key, b64]) => [key, Buffer.from(b64, "base64")]));
  }
  const lastLine = bytes => bytes.toString("utf8").replace(/\n$/, "").split("\n").pop();
  const detail = {processes: ["customer", "preview"]};
  for (const [key, expected] of [["old", PH_INTAKE_CLOSING.original], ["new", PH_INTAKE_CLOSING.customer]]) {
    const a = rendered.customer[key];
    const b = rendered.preview[key];
    assert.ok(a.equals(b), "PH intake " + key + " saved result renders differently: customer process sha256 " +
      sha(a) + ", preview process sha256 " + sha(b) + " (customer last line " + JSON.stringify(lastLine(a)) +
      ", preview last line " + JSON.stringify(lastLine(b)) + ")");
    assert.equal(lastLine(a), expected, "PH intake " + key + " saved result: closing line");
    detail[key] = {sha256: sha(a), last_line: lastLine(a)};
  }
  pass("PH intake report renders the same in both modes", detail);
}

let browser = null;

function pass(name, detail) {
  checks += 1;
  console.log("PASS " + name + (detail === undefined ? "" : " | " + JSON.stringify(detail)));
}

function call(origin, method, pathname, body) {
  const target = new URL(pathname, origin);
  assert.equal(target.origin, origin.origin, "Only the throwaway origin may be called");
  assert(!registry.reservedPorts.includes(Number(target.port)), "Reserved port in request");
  const data = body === undefined ? null : Buffer.from(JSON.stringify(body));
  const headers = data ? {"Content-Type": "application/json", "X-DT-Local": "1", "Origin": origin.origin,
    "Content-Length": String(data.length)} : {};
  return new Promise((resolve, reject) => {
    const request = http.request(target, {method, headers, timeout: 30000}, res => {
      const chunks = [];
      res.on("data", chunk => chunks.push(chunk));
      res.on("end", () => {
        const buffer = Buffer.concat(chunks);
        let json = null;
        if (/json/.test(res.headers["content-type"] || "")) {
          try { json = JSON.parse(buffer.toString("utf8")); } catch {}
        }
        resolve({status: res.statusCode, buffer, text: buffer.toString("utf8"), json});
      });
    });
    request.on("timeout", () => request.destroy(new Error(method + " " + pathname + " timed out")));
    request.on("error", reject);
    if (data) request.write(data);
    request.end();
  });
}

// Every file and folder under the profile: relative path, size, mtime and SHA-256 of the bytes.
function snapshot(dir) {
  const rows = [];
  (function walk(relative) {
    const entries = fs.readdirSync(path.join(dir, relative), {withFileTypes: true})
      .sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
    for (const entry of entries) {
      const rel = path.join(relative, entry.name);
      const stat = fs.lstatSync(path.join(dir, rel));
      if (entry.isDirectory()) {
        rows.push(rel + "/\tdir\t" + stat.mtimeMs);
        walk(rel);
      } else {
        let digest;
        try { digest = sha(fs.readFileSync(path.join(dir, rel))); } catch (error) { digest = "unreadable:" + error.code; }
        rows.push(rel + "\t" + stat.size + "\t" + stat.mtimeMs + "\t" + digest);
      }
    }
  })("");
  return rows;
}

function startStandIn() {
  const child = spawn(process.execPath, [path.join(__dirname, "customer-stand-in.cjs"), "0", "success"],
    {stdio: ["ignore", "pipe", "pipe"], windowsHide: true});
  const exited = new Promise(resolve => child.once("exit", code => resolve(code)));
  const ready = new Promise((resolve, reject) => {
    let text = "";
    const timer = setTimeout(() => reject(new Error("The stand-in model did not start within 10 s.")), 10000);
    child.stdout.on("data", chunk => {
      text += chunk;
      const match = new RegExp("^" + standIn.tag + " (\\d+)\\s*$", "m").exec(text);
      if (!match) return;
      clearTimeout(timer);
      try { resolve("http://127.0.0.1:" + isolation.checkPort(Number(match[1]), registry)); } catch (error) { reject(error); }
    });
    child.once("exit", code => { clearTimeout(timer); reject(new Error("The stand-in model exited (" + code + ").")); });
  });
  return {child, exited, ready};
}

async function boot(kind, runPlan, customer) {
  const profile = isolation.createProfile(runPlan, runTag);
  const entry = {kind, profile, server: null};
  running.push(entry);
  const port = await isolation.freePort(registry);
  entry.server = isolation.startServer({python: plan.python, profile: profile.dir, port, registry, customer});
  const origin = await entry.server.ready;
  const session = (await call(origin, "GET", "/api/session")).json;
  assert.equal(session.profile, profile.name, kind + ": the QA server is not using this run's profile");
  assert(session.profile.startsWith(isolation.qaPrefixFor(registry, kind)), kind + ": fresh QA profile required");
  return {origin, session, profile, port: Number(origin.port)};
}

async function surfaces(origin) {
  const page = await call(origin, "GET", "/");
  assert.equal(page.status, 200, "GET / returned " + page.status);
  const scripts = [];
  for (const file of ["/app.js", "/workspace-design.js"]) {
    const res = await call(origin, "GET", file);
    assert.equal(res.status, 200, "GET " + file + " returned " + res.status);
    scripts.push(res.text);
  }
  return {html: page.text, scripts};
}

function sampleBody(site, extra = {}) {
  return {site, title: site === "CN" ? "QA 样例 " + runTag : "QA sample " + runTag,
    facts: "QA F2 sample-load request", request_id: "qa-f2-" + site.toLowerCase() + "-" + crypto.randomUUID(),
    fixture: site, ...extra};
}

async function favicon(kind, origin) {
  const res = await call(origin, "GET", "/favicon.ico");
  assert([200, 204].includes(res.status), kind + ": GET /favicon.ico returned " + res.status);
  pass(kind + " favicon", {request: "GET /favicon.ico", status: res.status});
}

// ---- F1b: headless browser over the DevTools protocol (Node built-ins only) ----

function getVersion(port) {
  return new Promise((resolve, reject) => {
    const request = http.get({host: "127.0.0.1", port, path: "/json/version", timeout: 2000}, res => {
      let text = "";
      res.on("data", chunk => { text += chunk; });
      res.on("end", () => { try { resolve(JSON.parse(text)); } catch (error) { reject(error); } });
    });
    request.on("timeout", () => request.destroy(new Error("timeout")));
    request.on("error", reject);
  });
}

class DevTools {
  constructor(url) {
    this.url = url;
    this.nextId = 0;
    this.pending = new Map();
    this.listeners = new Set();
  }
  open() {
    this.ws = new WebSocket(this.url);
    this.ws.onmessage = event => {
      const message = JSON.parse(typeof event.data === "string" ? event.data : Buffer.from(event.data).toString("utf8"));
      if (message.id !== undefined && this.pending.has(message.id)) {
        const {resolve, reject, timer} = this.pending.get(message.id);
        this.pending.delete(message.id);
        clearTimeout(timer);
        if (message.error) reject(new Error("DevTools " + JSON.stringify(message.error)));
        else resolve(message.result);
      } else if (message.method) {
        for (const listener of this.listeners) listener(message);
      }
    };
    return new Promise((resolve, reject) => {
      this.ws.onopen = () => resolve();
      this.ws.onerror = () => reject(new Error("The DevTools socket failed to open."));
    });
  }
  send(method, params = {}, sessionId, timeoutMs = 30000) {
    const id = ++this.nextId;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(new Error("DevTools " + method + " timed out after " + timeoutMs + " ms"));
      }, timeoutMs);
      this.pending.set(id, {resolve, reject, timer});
      this.ws.send(JSON.stringify(sessionId ? {id, method, params, sessionId} : {id, method, params}));
    });
  }
  close() { try { this.ws.close(); } catch {} }
}

async function launchBrowser() {
  const port = await isolation.freePort(registry);
  const dataDir = fs.mkdtempSync(path.join(os.tmpdir(), "dt-qa-browser-" + runTag + "-"));
  const child = spawn(browserPath, ["--headless=new", "--remote-debugging-address=127.0.0.1",
    "--remote-debugging-port=" + port, "--user-data-dir=" + dataDir, "--no-first-run", "--no-default-browser-check",
    "--disable-background-networking", "--disable-component-update", "--disable-sync", "--disable-extensions",
    "--disable-default-apps", "--no-pings", "--metrics-recording-only", "about:blank"],
  {stdio: ["ignore", "ignore", "ignore"], windowsHide: true});
  const exited = new Promise(resolve => child.once("exit", code => resolve(code)));
  browser = {child, exited, dataDir, port, devtools: null};
  running.push({kind: "browser", browser});
  let version = null;
  for (const started = Date.now(); !version; ) {
    if (child.exitCode !== null) throw new Error("The browser exited before DevTools was ready (" + child.exitCode + ").");
    if (Date.now() - started > 20000) throw new Error("The browser DevTools endpoint did not answer within 20 s.");
    try { version = await getVersion(port); } catch { await new Promise(resolve => setTimeout(resolve, 250)); }
  }
  const socket = new URL(version.webSocketDebuggerUrl);
  assert.equal(socket.hostname, "127.0.0.1", "browser: DevTools must be on loopback");
  isolation.checkPort(Number(socket.port), registry);
  browser.devtools = new DevTools(version.webSocketDebuggerUrl);
  await browser.devtools.open();
  return {browser: version.Browser, devtools_port: port};
}

async function closeBrowser(item) {
  const b = item.browser;
  if (b.devtools) {
    try { await b.devtools.send("Browser.close", {}, undefined, 5000); } catch {}
    b.devtools.close();
  }
  let code = await Promise.race([b.exited, new Promise(resolve => setTimeout(() => resolve("timeout"), 10000))]);
  if (code === "timeout") {
    b.child.kill();
    code = await Promise.race([b.exited, new Promise(resolve => setTimeout(() => resolve("timeout"), 5000))]);
  }
  const stopped = code !== "timeout";
  fs.rmSync(b.dataDir, {recursive: true, force: true, maxRetries: 10, retryDelay: 300});
  return {kind: "browser", profile: path.basename(b.dataDir), server_stopped: stopped, profile_removed: !fs.existsSync(b.dataDir)};
}

// Runs inside the page. Opens every view and every role site x tool, and returns what a person can see.
async function pageSweep() {
  const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
  const started = Date.now();
  while (!(typeof context === "object" && context && context.session && document.querySelector("#role-site option"))) {
    if (Date.now() - started > 30000) throw new Error("The workbench session did not load within 30 s.");
    await sleep(200);
  }
  await sleep(500);
  const rows = new Map();
  const views = [];
  const seen = el => (el.checkVisibility ? el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true}) : el.offsetParent !== null);
  const add = (kind, value, where) => {
    const text = String(value || "").replace(/\s+/g, " ").trim();
    if (text && !rows.has(kind + "|" + text)) rows.set(kind + "|" + text, [kind, text, where]);
  };
  const collect = (where, root) => {
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      const parent = node.parentElement;
      if (!parent || ["SCRIPT", "STYLE", "OPTION", "TEMPLATE", "NOSCRIPT"].includes(parent.tagName) || !seen(parent)) continue;
      add("text", node.textContent, where);
    }
    for (const el of root.querySelectorAll("*")) {
      if (!seen(el)) continue;
      if (el.tagName === "SELECT") for (const option of el.options) add("option", option.textContent, where);
      for (const attribute of ["aria-label", "placeholder", "title", "alt"]) {
        if (el.hasAttribute(attribute)) add(attribute, el.getAttribute(attribute), where);
      }
    }
  };
  for (const button of document.querySelectorAll("nav button[data-view]")) {
    if (!seen(button)) continue;
    button.click();
    await sleep(900);
    collect("view:" + button.dataset.view, document.body);
    views.push({view: button.dataset.view, text: document.body.innerText});
  }
  const role = document.querySelector('nav button[data-view="role"]');
  const scopes = [];
  if (role && seen(role)) {
    role.click();
    await sleep(400);
    const site = document.getElementById("role-site");
    const tool = document.getElementById("role-tool");
    const roleView = document.getElementById("role-view");
    for (const siteValue of [...site.options].map(option => option.value)) {
      site.value = siteValue;
      site.dispatchEvent(new Event("change", {bubbles: true}));
      await sleep(60);
      for (const toolValue of [...tool.options].map(option => option.value)) {
        tool.value = toolValue;
        tool.dispatchEvent(new Event("change", {bubbles: true}));
        await sleep(60);
        const where = "role:" + siteValue + "/" + toolValue;
        collect(where, roleView);
        // The text 填入示例 inserts (then 撤回示例 restores the field).
        const example = document.getElementById("role-example");
        if (example && seen(example)) {
          example.click();
          await sleep(30);
          for (const line of document.getElementById("role-input").value.split("\n")) add("example", line, where);
          example.click();
          await sleep(30);
        }
        const scope = document.getElementById("role-scope");
        scopes.push({site: siteValue, tool: toolValue, scope: seen(scope) ? scope.textContent : null});
        views.push({view: where, text: roleView.innerText});
      }
    }
  }
  return {rows: [...rows.values()], views, scopes};
}

async function browserSweep(kind, origin, evaluate = pageSweep, args = []) {
  const devtools = browser.devtools;
  const {targetId} = await devtools.send("Target.createTarget", {url: "about:blank"});
  const {sessionId} = await devtools.send("Target.attachToTarget", {targetId, flatten: true});
  const requests = [];
  const listener = message => {
    if (message.sessionId === sessionId && message.method === "Network.requestWillBeSent") requests.push(message.params.request.url);
  };
  devtools.listeners.add(listener);
  try {
    await devtools.send("Network.enable", {}, sessionId);
    await devtools.send("Page.enable", {}, sessionId);
    const navigation = await devtools.send("Page.navigate", {url: new URL("/", origin).href}, sessionId);
    assert(!navigation.errorText, kind + ": navigation failed " + navigation.errorText);
    const evaluated = await devtools.send("Runtime.evaluate", {expression: "(" + evaluate.toString() + ")(..." + JSON.stringify(args) + ")",
      awaitPromise: true, returnByValue: true}, sessionId, 180000);
    if (evaluated.exceptionDetails) {
      throw new Error(kind + ": page sweep failed " + JSON.stringify(evaluated.exceptionDetails.exception?.description ||
        evaluated.exceptionDetails.text));
    }
    const result = evaluated.result.value;
    const foreign = requests.filter(url => !/^(data|blob|about):/.test(url) && new URL(url).origin !== origin.origin);
    assert.deepEqual(foreign, [], kind + ": the page requested something outside the throwaway origin");
    result.requests = requests.length;
    return result;
  } finally {
    devtools.listeners.delete(listener);
    try { await devtools.send("Target.closeTarget", {targetId}); } catch {}
  }
}

const textOf = key => key.slice(key.indexOf("|") + 1);

async function customerBrowserChecks(origin, scripts) {
  const sweep = await browserSweep("customer", origin);
  const flagged = sweep.rows.filter(([, text]) => WORDING.test(text));
  const allowed = [];
  const violations = [];
  for (const [kind, text, where] of flagged) {
    if (WORDING.test(residue(text))) { violations.push({kind, text, where}); continue; }
    const phrases = [...CUSTOMER_ALLOWED.keys()].filter(phrase => text.includes(phrase));
    allowed.push({kind, text, where, reasons: phrases.map(phrase => phrase + ": " + CUSTOMER_ALLOWED.get(phrase))});
  }
  assert.deepEqual(violations, [], "customer: preview/test wording visible in customer mode");
  pass("customer browser sweep", {visible_strings: sweep.rows.length, views: sweep.views.length,
    role_pairs: sweep.scopes.length, example_lines: sweep.rows.filter(([kind]) => kind === "example").length,
    requests_all_same_origin: sweep.requests});
  pass("customer no unlisted preview/test wording", {matched: flagged.length, allowed_functional: allowed.length});
  for (const row of allowed) console.log("ALLOWED " + JSON.stringify(row));

  // Server-owned role-tool strings: reworded for customers, originals absent.
  const keys = new Set(sweep.rows.map(([kind, text]) => kind + "|" + text));
  const allText = sweep.views.map(view => view.text.replace(/\s+/g, " ")).join("\n");
  const shown = (kind, text) => keys.has(kind + "|" + text) || (kind === "text" && allText.includes(text));
  const stillOriginal = SERVER_REWORDED.filter(([kind, original]) => shown(kind, original)).map(([, original]) => original);
  assert.deepEqual(stillOriginal, [], "customer: server-owned test wording still shown");
  const notReworded = SERVER_REWORDED.filter(([kind, , customer]) => !shown(kind, customer)).map(([, , customer]) => customer);
  assert.deepEqual(notReworded, [], "customer: server-owned customer wording missing");
  pass("customer server-owned wording", {reworded: SERVER_REWORDED.length, originals_shown: 0});

  const longDetail = sweep.scopes.filter(row => row.tool === "long-product-detail");
  assert(longDetail.length > 0, "customer: the long-detail role tool was not reached");
  for (const row of longDetail) assert.equal(row.scope, LONG_DETAIL_SCOPE.customer, "customer: long-detail scope on " + row.site);
  pass("customer long-detail scope", {sites: longDetail.map(row => row.site), scope: LONG_DETAIL_SCOPE.customer});

  // Customer-only code path (ordinary visual chain, blank account label): proven from the served script.
  for (const word of CUSTOMER_ONLY_SCRIPT_WORDS) {
    scripts.forEach((text, i) => assert(!text.includes(word), "customer: script " + i + " contains " + word));
  }
  pass("customer account fallback wording", {absent: CUSTOMER_ONLY_SCRIPT_WORDS});
}

// A role-tool request the server refuses synchronously (nothing is queued): its error message is server wording.
async function environmentProbe(kind, origin) {
  const site = "CN";
  const input = {case_id: "QA-F1B-ENV-" + runTag, site, scope: "synthetic_offline", timezone: "Asia/Shanghai",
    as_of: "2026-11-20T12:00:00+08:00", changes: [{source_id: "QA-F1B-SRC-1", site, topic: "rule", scope_id: "QA-F1B-SCOPE",
      published_at: "2026-11-01T00:00:00+08:00", effective_at: "2026-11-02T00:00:00+08:00", expires_at: null,
      evidence: "unverified", statement: "QA F1b wording probe", comparison: {}}]};
  const res = await call(origin, "POST", "/api/tasks/role", {tool_id: "lead-environment-change-review", site, input, media: [],
    request_id: "qa-f1b-env-" + crypto.randomUUID()});
  const got = {request: "POST /api/tasks/role lead-environment-change-review", status: res.status,
    code: res.json?.error?.code ?? null, message: res.json?.error?.message ?? null};
  assert.equal(got.status, ENV_PROBE.status, kind + " env probe: " + JSON.stringify(got));
  assert.equal(got.code, ENV_PROBE.code, kind + " env probe: " + JSON.stringify(got));
  assert.equal(got.message, ENV_PROBE[kind], kind + " env probe: " + JSON.stringify(got));
  pass(kind + " server error wording", got);
}

// ---- F1b r3: customer-submitted text is returned exactly as submitted ----

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const stringsIn = value => typeof value === "string" ? [value]
  : value && typeof value === "object" ? Object.values(value).flatMap(stringsIn) : [];

async function readback(origin, id) {
  const res = await call(origin, "GET", "/api/tasks/" + id);
  assert.equal(res.status, 200, "GET /api/tasks/" + id + " returned " + res.status);
  return res.json.task ?? res.json;
}

// A confirmed-copy poster whose title and copy contain table phrases: create response and readback are exact.
async function confirmedCopyFidelity(origin) {
  const manifest = JSON.parse(sourceOf("fixtures/manifest.json"));
  const image = {data: fs.readFileSync(path.join(TOOL_DIR, "fixtures", manifest.CN.file)).toString("base64")};
  const body = {site: "CN", title: FIDELITY_COPY.title, facts: "QA F1b r3：测试金额与测试岗位 原样保留",
    request_id: "qa-f1b-copy-" + crypto.randomUUID(), image, confirmed_copy: {...FIDELITY_COPY}};
  const res = await call(origin, "POST", "/api/tasks/poster", body);
  assert([200, 202].includes(res.status), "customer copy fidelity: create returned " + res.status + " "
    + JSON.stringify(res.json?.error || null));
  const created = res.json.task;
  const stored = await readback(origin, created.id);
  for (const [where, task] of [["create response", created], ["readback", stored]]) {
    assert.equal(task.title, body.title, "customer copy fidelity: " + where + " title " + JSON.stringify(task.title)
      + " is not the submitted " + JSON.stringify(body.title));
    assert.deepEqual(task.confirmed_copy, FIDELITY_COPY, "customer copy fidelity: " + where + " confirmed copy "
      + JSON.stringify(task.confirmed_copy) + " is not the submitted " + JSON.stringify(FIDELITY_COPY));
    assert.equal(task.facts, body.facts, "customer copy fidelity: " + where + " facts " + JSON.stringify(task.facts)
      + " are not the submitted " + JSON.stringify(body.facts));
  }
  pass("customer confirmed copy unchanged", {request: "POST /api/tasks/poster", status: res.status,
    readback: "GET /api/tasks/" + created.id, title: stored.title, confirmed_copy: stored.confirmed_copy});
}

// A role-tool task whose submitted SKU specification contains a table phrase. The value comes back unchanged in the
// page result, the stored files and the downloads; the app's own report heading is the mode's wording; the download
// equals the stored file and the receipt hashes are over those stored bytes.
async function roleToolFidelity(kind, origin, session, profile) {
  const tool = session.role_tools.find(row => row.id === COMPETITOR_TOOL);
  assert(tool, kind + " role fidelity: " + COMPETITOR_TOOL + " is not offered");
  const input = structuredClone(tool.input_examples.CN);
  input.products[0].skus[0].specification = FIDELITY_SPEC;
  const res = await call(origin, "POST", "/api/tasks/role", {tool_id: COMPETITOR_TOOL, site: "CN", input, media: [],
    request_id: "qa-f1b-role-" + crypto.randomUUID()});
  assert([200, 202].includes(res.status), kind + " role fidelity: create returned " + res.status + " "
    + JSON.stringify(res.json?.error || null));
  const id = res.json.task.id;
  let task = res.json.task;
  const deadline = Date.now() + 120000;
  while (task.status !== "ready" && !/fail|error|interrupt/.test(task.status) && Date.now() < deadline) {
    await sleep(250);
    task = await readback(origin, id);
  }
  assert.equal(task.status, "ready", kind + " role fidelity: task " + id + " is " + task.status + ": " + task.message);
  const names = {report: "report.md", json: "result.json", receipt: "receipt.json"};
  const files = {};
  for (const [fileKind, name] of Object.entries(names)) {
    const stored = fs.readFileSync(path.join(profile.dir, "tasks", id, name));
    const got = await call(origin, "GET", task.artifacts[fileKind]);
    assert.equal(got.status, 200, kind + " role fidelity: download " + fileKind + " returned " + got.status);
    assert(got.buffer.equals(stored), kind + " role fidelity: download " + fileKind + " differs from the stored " + name);
    files[fileKind] = stored;
  }
  const receipt = JSON.parse(files.receipt);
  assert.equal(receipt.report_sha256, sha(files.report), kind + " role fidelity: receipt report_sha256 is not over the stored report");
  assert.equal(receipt.result_sha256, sha(files.json), kind + " role fidelity: receipt result_sha256 is not over the stored result");
  const saved = JSON.parse(files.json);
  assert.deepEqual(saved.source_input, input, kind + " role fidelity: stored input differs from the submitted input");
  const {source_input: ignored, ...savedResult} = saved;
  assert.deepEqual(task.result, savedResult, kind + " role fidelity: the page's result differs from the stored result");
  const echoed = stringsIn(task.result).filter(text => text.includes(runTag));
  assert(echoed.length > 0 && echoed.every(text => text === FIDELITY_SPEC), kind + " role fidelity: page result shows "
    + JSON.stringify(echoed) + " for the submitted " + JSON.stringify(FIDELITY_SPEC));
  const report = files.report.toString("utf8");
  assert.equal(report.split("\n")[0], COMPETITOR_HEADING[kind], kind + " role fidelity: app-authored report heading");
  assert(report.includes("规格 " + FIDELITY_SPEC + "，"), kind + " role fidelity: report does not show the submitted "
    + JSON.stringify(FIDELITY_SPEC));
  if (kind === "customer") {
    const left = residue(report.split(FIDELITY_SPEC).join(""));
    assert(!WORDING.test(left), "customer role fidelity: unlisted wording in the app's report text: "
      + (left.match(/.{0,20}(预览|测试).{0,20}/) || [""])[0]);
  }
  pass(kind + " role-tool input unchanged", {request: "POST /api/tasks/role " + COMPETITOR_TOOL, task: id,
    specification: FIDELITY_SPEC, heading: COMPETITOR_HEADING[kind], report_sha256: receipt.report_sha256,
    download_equals_stored: Object.keys(names), result_matches_page: true});
}

async function expandedCampaignResult(id) {
  const waitFor = async (read, label) => {
    const deadline = Date.now() + 30000;
    while (Date.now() < deadline) {
      const value = read();
      if (value) return value;
      await new Promise(resolve => setTimeout(resolve, 100));
    }
    throw new Error("Campaign result did not render " + label);
  };
  const visible = selector => waitFor(() => {
    const node = document.querySelector(selector);
    return node?.getClientRects().length ? node : null;
  }, selector);
  await waitFor(() => typeof context === "object" && context.session, "workbench session");
  (await visible('button[data-view="tasks"]')).click();
  (await visible('#task-rows [data-task-id="' + id + '"]')).click();
  (await visible('#role-result details summary')).click();
  const pre = await visible('#role-result details[open] pre');
  return {text: pre.textContent, html: document.documentElement.outerHTML};
}

async function customerCampaignSurfaces(origin, profile) {
  const tool = "campaign-ledger-replay";
  const caseId = "CN-7B905E";
  const created = await call(origin, "POST", "/api/tasks/role", {tool_id: tool, site: "CN", input: {case_ids: [caseId]},
    media: [], request_id: "qa-l41-campaign-" + crypto.randomUUID()});
  assert.equal(created.status, 202);
  const id = created.json.task.id;
  let api;
  const deadline = Date.now() + 30000;
  do {
    api = await call(origin, "GET", "/api/tasks/" + id);
    assert.equal(api.status, 200);
    if (api.json.task.status === "ready") break;
    await sleep(100);
  } while (Date.now() < deadline);
  const task = api.json.task;
  assert.equal(task.status, "ready", task.message);
  assert.deepEqual(task.result.cases.map(row => [row.case_id, row.decision]), [[caseId, "REJECT"]]);
  assert(task.result.cases[0].rule_trace.some(rule => rule.rule_id === "DY08"));
  const files = {};
  for (const kind of ["json", "report", "receipt"]) {
    const response = await call(origin, "GET", task.artifacts[kind] + "?download=1");
    assert.equal(response.status, 200);
    files[kind] = response.buffer;
  }
  assert.deepEqual(JSON.parse(files.json), task.result);
  const receipt = JSON.parse(files.receipt);
  assert.equal(receipt.outputs_sha256["campaign-ledger.json"], sha(files.json));
  assert.equal(receipt.outputs_sha256["campaign-ledger.md"], sha(files.report));
  assert.deepEqual(receipt.calls, {model: 0, shop: 0, external_api: 0});
  const dom = await browserSweep("customer campaign", origin, expandedCampaignResult, [id]);
  assert.deepEqual(JSON.parse(dom.text), task.result);
  const fixtureRoot = "fixtures/campaign-ledger-replay/public_input/";
  const raw = JSON.parse(sourceOf(fixtureRoot + "CN_raw_cases.json"));
  const contract = JSON.parse(sourceOf(fixtureRoot + "execution_contract.json")).economic_contract;
  const annotations = {official_campaign_end_raw: raw.cases.find(row => row.case_id === caseId).facts.official_campaign_end_raw,
    no_invented_platform_rules: contract.no_invented_platform_rules, time_and_versions: contract.time_and_versions};
  const searches = {};
  for (const [surface, bytes] of Object.entries({api: api.buffer, json: files.json, markdown: files.report,
    receipt: files.receipt, expanded: Buffer.from(dom.text), dom: Buffer.from(dom.html)})) {
    for (const needle of [...Object.keys(annotations), ...Object.values(annotations)]) {
      assert.equal(bytes.indexOf(Buffer.from(needle)), -1, surface + " contains an internal campaign annotation");
    }
    searches[surface] = {bytes: bytes.length, sha256: sha(bytes), matches: 0};
  }
  pass("customer campaign annotations absent", {case_id: caseId, searches, browser_requests: dom.requests});

  const dir = path.join(profile.dir, "tasks", id);
  const jsonName = path.join(dir, "campaign-ledger.json");
  const receiptName = path.join(dir, "campaign-ledger-receipt.json");
  const archived = JSON.parse(files.json);
  archived.cases[0].source_case.facts.official_campaign_end_raw = annotations.official_campaign_end_raw;
  const archivedBytes = Buffer.from(JSON.stringify(archived));
  const receiptFor = bytes => Buffer.from(JSON.stringify({...receipt,
    outputs_sha256: {...receipt.outputs_sha256, "campaign-ledger.json": sha(bytes)}}));
  assert.equal(task.result.campaign_started, false);
  const wrongType = Buffer.from(JSON.stringify({...task.result, campaign_started: 0}));
  const duplicateField = Buffer.from('{"campaign_started":0,' + JSON.stringify(task.result).slice(1));
  const utf16 = bytes => Buffer.from("\uFEFF" + bytes.toString("utf8"), "utf16le");
  const utf16Result = utf16(files.json);
  const archivedReceipt = receiptFor(archivedBytes);
  const refusals = [];
  try {
    for (const [scenario, resultBytes, receiptBytes] of [
      ["archived_pair", archivedBytes, archivedReceipt],
      ["mismatched_receipt", files.json, archivedReceipt],
      ["boolean_as_number", wrongType, receiptFor(wrongType)],
      ["duplicate_field", duplicateField, receiptFor(duplicateField)],
      ["utf16_result", utf16Result, receiptFor(utf16Result)],
      ["utf16_receipt", files.json, utf16(files.receipt)],
    ]) {
      fs.writeFileSync(jsonName, resultBytes);
      fs.writeFileSync(receiptName, receiptBytes);
      for (const kind of ["json", "receipt"]) {
        const response = await call(origin, "GET", task.artifacts[kind] + "?download=1");
        assert.equal(response.status, 409, scenario + " " + kind);
        assert.equal(response.json.error.code, "campaign_result_mismatch");
        assert(!response.buffer.includes(Buffer.from(annotations.official_campaign_end_raw)));
        refusals.push({scenario, kind, status: response.status, code: response.json.error.code});
      }
    }
  } finally {
    fs.writeFileSync(jsonName, files.json);
    fs.writeFileSync(receiptName, files.receipt);
  }
  for (const kind of ["json", "receipt"]) {
    const restored = await call(origin, "GET", task.artifacts[kind] + "?download=1");
    assert.equal(restored.status, 200);
    assert(restored.buffer.equals(files[kind]), kind + " changed after restoring the saved files");
  }
  assert.deepEqual((await readback(origin, id)).result, task.result);
  pass("customer campaign same-version download enforced", {refusals, restored_byte_identical: true});
}

async function previewBrowserChecks(origin) {
  const sweep = await browserSweep("preview", origin);
  const keys = new Set(sweep.rows.map(([kind, text]) => kind + "|" + text));
  const allText = sweep.views.map(view => view.text.replace(/\s+/g, " ")).join("\n");
  const missing = PREVIEW_VISIBLE.filter(key => {
    if (key.startsWith("scope|")) return !sweep.scopes.some(row => row.scope === textOf(key));
    if (key.startsWith("text|")) return !keys.has(key) && !allText.includes(textOf(key));
    return !keys.has(key);
  });
  assert.deepEqual(missing, [], "preview: preview/test wording no longer visible in preview mode");
  pass("preview browser wording kept", {visible_strings: sweep.rows.length, kept: PREVIEW_VISIBLE.length,
    preview_test_strings: sweep.rows.filter(([, text]) => WORDING.test(text)).length, requests_all_same_origin: sweep.requests});
}

async function customerRun() {
  const stand = startStandIn();
  running.push({kind: "stand-in", stand});
  const standOrigin = await stand.ready;
  const {origin, session, profile, port} = await boot("customer", plan, {catalogFixture: standOrigin});
  assert.equal(session.model_workspace_customer, true, "customer: model_workspace_customer must be true");
  assert.equal(session.model_workspace_preview, false, "customer: model_workspace_preview must be false");
  pass("customer boot", {port, profile: profile.name, model_workspace_customer: true});

  // F2, UI: no usable sample buttons (the page has none, and the session offers no samples to enable).
  const {html, scripts} = await surfaces(origin);
  assert.deepEqual(session.fixtures, {}, "customer: session.fixtures must be empty");
  assert(!/data-fixture=/.test(html), "customer: page still contains a data-fixture button");
  for (const label of ["载入中国模拟样例", "载入菲律宾模拟样例", "sample-actions"]) {
    assert(!html.includes(label), "customer: page still contains " + label);
  }
  pass("customer sample buttons absent", {data_fixture_buttons: 0, session_fixtures: 0});

  // F1: no preview/test wording in the page or its scripts; neutral customer wording instead.
  for (const word of PREVIEW_WORDS) {
    assert(!html.includes(word), "customer: page contains " + word);
    scripts.forEach((text, i) => assert(!text.includes(word), "customer: script " + i + " contains " + word));
  }
  for (const text of ["这里还没有已保存的任务。", "任务、账户配置与产物保存在这台电脑的本机工作区。"]) {
    assert(html.includes(text), "customer: page lacks the customer wording " + text);
  }
  pass("customer wording", {absent: PREVIEW_WORDS});

  // F2, server: the sample-load request is refused and the profile does not change.
  const before = snapshot(profile.dir);
  const refusals = [];
  for (const [label, pathname, body] of [
    ["CN sample", "/api/tasks", sampleBody("CN")],
    ["PH sample", "/api/tasks", sampleBody("PH")],
    ["CN sample via poster route", "/api/tasks/poster", sampleBody("CN", {product_ref: "QA-F2-" + runTag})],
  ]) {
    const res = await call(origin, "POST", pathname, body);
    const got = {label, request: "POST " + pathname, status: res.status, code: res.json?.error?.code ?? null,
      message: res.json?.error?.message ?? null};
    refusals.push(got);
    assert.equal(got.status, SAMPLE_REFUSAL.status, label + ": " + JSON.stringify(got));
    assert.equal(got.code, SAMPLE_REFUSAL.code, label + ": " + JSON.stringify(got));
    assert.equal(got.message, SAMPLE_REFUSAL.message, label + ": " + JSON.stringify(got));
    pass("customer refused " + label, got);
  }
  const tasks = (await call(origin, "GET", "/api/tasks")).json.tasks;
  assert.equal(tasks.length, 0, "customer: a task was created");
  const after = snapshot(profile.dir);
  assert.deepEqual(after, before, "customer: the profile changed after the refused requests");
  pass("customer profile unchanged", {entries: before.length,
    hashed_files: before.filter(row => /\t[0-9a-f]{64}$/.test(row)).length,
    unreadable: before.filter(row => row.includes("\tunreadable:")).map(row => row.split("\t")[0] + " " + row.split("\t").pop()),
    listing_sha256: sha(before.join("\n")),
    after_sha256: sha(after.join("\n")), tasks: tasks.length});

  await environmentProbe("customer", origin);
  await favicon("customer", origin);

  pass("browser launched", await launchBrowser());
  await customerBrowserChecks(origin, scripts);
  // After the sweep, so the customer's own entries are not read as app wording.
  await confirmedCopyFidelity(origin);
  await roleToolFidelity("customer", origin, session, profile);
  await customerCampaignSurfaces(origin, profile);
}

async function previewRun() {
  const {origin, session, profile, port} = await boot("preview", previewPlan, null);
  assert.equal(session.model_workspace_preview, true, "preview: model_workspace_preview must be true");
  assert.equal(session.model_workspace_customer, false, "preview: model_workspace_customer must be false");
  pass("preview boot", {port, profile: profile.name, model_workspace_preview: true});

  const {html} = await surfaces(origin);
  assert.deepEqual(Object.keys(session.fixtures).sort(), ["CN", "PH"], "preview: session must offer both samples");
  for (const site of ["CN", "PH"]) assert(html.includes('data-fixture="' + site + '"'), "preview: missing " + site + " sample button");
  pass("preview sample buttons present", {sites: ["CN", "PH"]});
  for (const word of PREVIEW_WORDS) assert(html.includes(word), "preview: page lost " + word);
  pass("preview wording kept", {present: PREVIEW_WORDS});
  // Before the sample load below, so the empty task list still shows its preview wording.
  await previewBrowserChecks(origin);
  await environmentProbe("preview", origin);
  await roleToolFidelity("preview", origin, session, profile);

  const res =await call(origin, "POST", "/api/tasks", sampleBody("CN"));
  assert.equal(res.status, 202, "preview: sample load returned " + res.status + " " + JSON.stringify(res.json?.error || null));
  const created = res.json.task;
  assert.match(created.id, /^[a-f0-9]{32}$/);
  assert.equal(created.source.kind, "synthetic_fixture", "preview: the task is not from the sample");
  assert.equal(created.source.simulated, true);
  pass("preview sample loads", {status: res.status, source: created.source.kind, simulated: created.source.simulated});

  await favicon("preview", origin);
}

async function teardown() {
  const result = [];
  for (const item of running.reverse()) {
    if (item.browser) {
      result.push(await closeBrowser(item));
      continue;
    }
    if (item.stand) {
      if (item.stand.child.exitCode === null) item.stand.child.kill();
      await Promise.race([item.stand.exited, new Promise(resolve => setTimeout(resolve, 5000))]);
      continue;
    }
    const stopped = await isolation.stopServer(item.server);
    result.push({kind: item.kind, profile: item.profile.name, server_stopped: stopped,
      profile_removed: stopped && isolation.removeProfile(item.profile)});
  }
  return result;
}

(async () => {
  let failed = null;
  try {
    await customerRun();
    await previewRun();
    phIntakeRenderParity();
    sourceInventory();
  } catch (error) {
    failed = error;
  }
  const cleanup = await teardown();
  console.log("QA-ISOLATION " + JSON.stringify({reserved_ports: registry.reservedPorts, teardown: cleanup}));
  if (cleanup.some(row => !row.server_stopped || !row.profile_removed)) failed ||= new Error("Teardown incomplete");
  if (failed) {
    console.error("FAIL " + String(failed.stack || failed));
    process.exit(1);
  }
  console.log("F123 ALL PASS (" + checks + " checks)");
})();
