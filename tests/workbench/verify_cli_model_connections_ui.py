"""Frontend slice 1 checks for local CLI subscriptions (baseline rev 2.1, section 1, C1-C3, section 4).

Standard library only. `node` is used solely to load web/cli-subscription-strings.js in a vm
sandbox with a stub `window` and dump JSON. Run from the worktree root:

    python tests/workbench/verify_cli_model_connections_ui.py
"""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB = "tools/dt-client-poster-mvp/web"
STRINGS = f"{WEB}/cli-subscription-strings.js"
CSS = f"{WEB}/workspace-design.css"
FIXTURES = "tests/workbench/fixtures/cli_model_connections_ui"
BASE = "06b0069d34b525e689f2ccac6eefb587388d4736"
B3_SLICE2B = "fd666c10c0e312413685dfabc4d4c10ad378bbc3"
SLICE1 = "b73840470b5269616f807c927ec702cda699d107"
# Last CLI-owned commit touching the CSS (cfcb914 -> dbaf4c0 -> b6a681e). Later approved design commits rewrite
# workspace-design.css, so the append-only checks cover BASE..CSS_CLI_END and the live file is checked rule by rule.
CSS_CLI_END = "b6a681e85ab6d2d2dc32bc4c6f1ab021f4d52ee9"
JS = f"{WEB}/workspace-design.js"
HTML = f"{WEB}/index.html"

OUTCOMES = [
    "not_installed", "version_unsupported", "not_logged_in", "wrong_auth_method", "account_busy",
    "selection_changed", "cli_language_only", "model_unavailable", "subscription_limit",
    "rate_limited", "timeout", "cancelled", "interrupted", "bad_response", "failed",
]
PROBE_STATES = [
    "not_installed", "version_unsupported", "not_logged_in", "wrong_auth_method", "login_unknown",
    "session_confirmed", "busy", "offline", "error",
]
REQUEST_ERRORS = ["not_cli_language_operation"]
NOTICES = ["submission_may_have_started", "login_unknown_uncertainty"]
EXPECTED_FILES = {
    STRINGS, CSS, JS, HTML,
    f"{FIXTURES}/codes.json", f"{FIXTURES}/stored_reasons.json", f"{FIXTURES}/stop_responses.json",
    "tests/workbench/verify_cli_model_connections_ui.py",
}
CLI_METHODS = ["codex", "claude", "gemini"]
_cli = lambda execution: {"provider": "cli-subscription", "account_id": "c", "model_id": "m", "execution": execution, "cli_revision": "r"}
TASK_CASES = [
    ["language", _cli("not_wired")], ["language", _cli("cli_login_unknown_forcible")], ["language", _cli("cli_session_confirmed")],
    ["image", _cli("cli_session_confirmed")], ["video", _cli("cli_login_unknown_forcible")],
    ["language", {"provider": "openai", "execution": "provider_ready"}], ["language", {"provider": "bailian", "execution": "token_plan_visual_ready"}],
]

NODE_GATING = r"""
const fs = require('fs'), vm = require('vm');
let input = '';
process.stdin.setEncoding('utf8');
process.stdin.on('data', c => { input += c; });
process.stdin.on('end', () => {
  const req = JSON.parse(input);
  const sandbox = { window: {} };
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(req.strings, 'utf8'), sandbox);
  const src = fs.readFileSync(req.js, 'utf8');
  const a = src.indexOf('// cli-sub-gating:start'), b = src.indexOf('// cli-sub-gating:end');
  if (a < 0 || b < a) throw new Error('gating block missing');
  const api = vm.runInContext(src.slice(a, b) + ';({cliView, cliPurposeAccounts, cliModelSource, cliStoredReason, cliProbeCurrent, cliTaskGate, cliTaskRunnable, cliLanguageRecord, cliStopEligible, cliSubmissionNotice, cliStopPath, cliStopBody, cliStopRecord, cliStopApply, cliStopErrorText})', sandbox);
  const S = sandbox.window.DTCliSubscriptionStrings;
  const out = {views: req.views.map(([account, picked]) => api.cliView(account, picked, S)),
    purposes: Object.fromEntries(['language', 'image', 'video'].map(p => [p, api.cliPurposeAccounts(req.accounts, p).map(x => x.id)])),
    sources: ['listed', 'curated', 'manual'].map(s => api.cliModelSource({source: s})),
    stored: req.stored.map(r => api.cliStoredReason(r, S))};
  const pending = new Map(), t1 = {generation: 0}, t2 = {generation: 0};
  pending.set('a', t1); const first = api.cliProbeCurrent(pending, 'a', t1, 0);
  pending.set('a', t2); const superseded = api.cliProbeCurrent(pending, 'a', t1, 0);
  const userChanged = api.cliProbeCurrent(pending, 'a', t2, 1);
  out.stale = {first, superseded, userChanged};
  const supported = new Set(['provider_ready', 'provider_fixture_ready']);
  out.tasks = req.tasks.map(([purpose, a]) => ({gate: api.cliTaskGate(a), runnable: api.cliTaskRunnable(purpose, a, supported)}));
  const st = req.stop;
  out.stop = {
    path: api.cliStopPath(st.taskId, st.opId),
    body: api.cliStopBody(),
    eligible: st.ops.map(([name, op]) => [name, api.cliStopEligible(op), api.cliLanguageRecord(op)]),
    notice: st.notice.map(([name, op]) => [name, api.cliSubmissionNotice(op)]),
    accepted: api.cliStopRecord(st.response, st.operation),
    wrapped: api.cliStopRecord({operation: st.response}, st.operation),
    mismatch: api.cliStopRecord(Object.assign({}, st.response, {model_id: 'other'}), st.operation),
    applied: api.cliStopApply(st.applyOps, st.response),
    errors: st.errors.map(code => api.cliStopErrorText(code, S)),
    fallback: api.cliStopErrorText('__unknown_code__', S),
    stringError: api.cliStopErrorText('not_cli_language_operation', S)
  };
  process.stdout.write(JSON.stringify(out));
});
"""
NODE_STOP = r"""
const fs = require('fs'), vm = require('vm');
let input = '';
process.stdin.setEncoding('utf8');
process.stdin.on('data', c => { input += c; });
process.stdin.on('end', async () => {
  const req = JSON.parse(input);
  const sandbox = { window: {}, document: { activeElement: null, body: {} } };
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(req.strings, 'utf8'), sandbox);
  const src = fs.readFileSync(req.js, 'utf8');
  const a = src.indexOf('// cli-sub-gating:start'), b = src.indexOf('// cli-sub-gating:end');
  if (a < 0 || b < a) throw new Error('gating block missing');
  vm.runInContext(src.slice(a, b), sandbox);
  vm.runInContext('function cliStrings() { return window.DTCliSubscriptionStrings; }', sandbox);
  vm.runInContext('async ' + req.fn, sandbox, { filename: 'stopTaskOperation' });
  const clone = (x) => JSON.parse(JSON.stringify(x));
  const out = [];
  for (const run of req.runs) {
    const calls = [], notices = [], refreshed = [];
    Object.assign(sandbox, {
      context: { task: { id: req.taskId }, page: 'poster' }, taskOperationBusy: false, taskOperationTaskId: req.taskId,
      taskOperationList: { task_id: req.taskId, operations: clone(run.operations) },
      request: async (path, body) => { calls.push([path, body]); return clone(run.response); },
      notice: (id, text, isError) => notices.push([id, text, Boolean(isError)]),
      refreshProductAfterLanguage: (id) => refreshed.push(id),
      drawTaskOperationControls: () => {}, loadTaskOperations: () => {}, el: () => ({ focus() {} }),
      __op: clone(run.operation)
    });
    await vm.runInContext('stopTaskOperation(__op)', sandbox);
    out.push({ name: run.name, calls, notices, refreshed, busy: sandbox.taskOperationBusy,
      operations: sandbox.taskOperationList.operations });
  }
  process.stdout.write(JSON.stringify(out));
});
"""
NODE_DIALOG = r"""
const fs = require('fs'), vm = require('vm');
let input = '';
process.stdin.setEncoding('utf8');
process.stdin.on('data', c => { input += c; });
process.stdin.on('end', () => {
  const req = JSON.parse(input);
  const sandbox = { window: {} };
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(req.strings, 'utf8'), sandbox);
  const src = fs.readFileSync(req.js, 'utf8');
  const a = src.indexOf('// cli-sub-gating:start'), b = src.indexOf('// cli-sub-gating:end');
  const f = src.indexOf('  function askTaskOperation('), fe = src.indexOf('\n  function ', f + 10);
  const ackAnchor = 'el("workspace-task-provider-confirm-ack").addEventListener("change", ';
  const hs = src.indexOf(ackAnchor);
  if (a < 0 || b < a || f < 0 || fe < f || hs < 0) throw new Error('dialog source missing');
  const hStart = hs + ackAnchor.length, hEnd = src.indexOf('});', hStart) + 1;
  const gating = src.slice(a, b);
  const stubs = {cliProvider: '"cli-subscription"', cliStrings: '() => window.DTCliSubscriptionStrings',
    cliAttemptId: '() => "attempt-r2"', ordinaryChainEligible: '() => false'};
  const prelude = Object.entries(stubs).filter(([n]) => !new RegExp('\\b(?:const|let|var|function)\\s+' + n + '\\b').test(gating))
    .map(([n, v]) => 'var ' + n + ' = ' + v + ';').join('\n');
  const harness = `
var nodes = {}, shown = 0;
function el(id) { return nodes[id] || (nodes[id] = {id, textContent: "", hidden: false, disabled: false, checked: false, open: false,
  returnValue: "", showModal() { this.open = true; shown += 1; }, focus() {}}); }
var context = {page: "poster", task: null}, v2Snapshot = null, taskOperationBusy = false, taskOperationList = null,
  taskOperationApproval = null, taskOperationActions = {}, taskOperationSupported = new Set(["provider_ready", "provider_fixture_ready"]),
  taskOperationCopy = {language: {name: "语言模型"}};
function notice() {}
var ackChange = ${src.slice(hStart, hEnd)};
function runCase(c) {
  nodes = {}; shown = 0;
  el("workspace-task-provider-confirm-cli").hidden = true;
  el("workspace-task-provider-confirm-ack-row").hidden = true;
  context.task = c.task;
  taskOperationList = {task_id: c.task.id, version: 3, revision: 7};
  v2Snapshot = {fixture: false, accounts: [], providers: [{id: "cli-subscription", methods: [{id: "codex", label: "Codex CLI"}]}],
    assignments: {language: c.assignment}};
  taskOperationActions = {language: {prompt: c.prompt === null ? undefined : {value: c.prompt, focus() {}}}};
  askTaskOperation("language");
  const view = (id) => ({text: el(id).textContent, hidden: Boolean(el(id).hidden), disabled: Boolean(el(id).disabled)});
  const out = {opened: shown === 1 && el("workspace-task-provider-confirm").open, details: view("workspace-task-provider-confirm-details"),
    account: view("workspace-task-provider-confirm-account"), model: view("workspace-task-provider-confirm-model"),
    charges: view("workspace-task-provider-confirm-charges"), cli: view("workspace-task-provider-confirm-cli"),
    ackRow: view("workspace-task-provider-confirm-ack-row"), approve: view("workspace-task-provider-approve"),
    approvalPrompt: taskOperationApproval ? taskOperationApproval.prompt : null};
  if (out.opened) {
    el("workspace-task-provider-confirm-ack").checked = true;
    ackChange({target: el("workspace-task-provider-confirm-ack")});
    out.approveAfterAck = !el("workspace-task-provider-approve").disabled;
  }
  taskOperationApproval = null;
  return out;
}
`;
  const code = gating + '\n' + prelude + '\n' + harness + src.slice(f, fe) + '\n;JSON.stringify(' + JSON.stringify(req.cases) + '.map(runCase))';
  process.stdout.write(vm.runInContext(code, sandbox));
});
"""
FORBIDDEN_KEY_WORDS = {"token", "key", "secret", "credential", "credentials", "password", "email", "raw", "path"}
CJK = re.compile(r"[㐀-鿿]")
DRIVE_PATH = re.compile(r"(?<![A-Za-z])[A-Za-z]:[\\/]")
HOME_PATH = re.compile(r"(?:/home/|/Users/|/root/|~/)")

NODE_DUMP = r"""
const fs = require('fs'), vm = require('vm');
let input = '';
process.stdin.setEncoding('utf8');
process.stdin.on('data', c => { input += c; });
process.stdin.on('end', () => {
  const req = JSON.parse(input);
  const sandbox = { window: {} };
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(req.file, 'utf8'), sandbox, { filename: 'cli-subscription-strings.js' });
  const s = sandbox.window.DTCliSubscriptionStrings;
  const out = {
    loaded: !!s,
    frozen: !!s && Object.isFrozen(s) && ['outcomes', 'probeStates', 'requestErrors', 'notices'].every(k => Object.isFrozen(s[k])),
    outcomes: s.outcomes, probeStates: s.probeStates, requestErrors: s.requestErrors, notices: s.notices,
    outcomeText: req.outcome.map(c => s.outcomeText(c)),
    storedReasonText: req.reason.map(r => s.storedReasonText(r)),
  };
  process.stdout.write(JSON.stringify(out));
});
"""

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))


def find_git():
    explicit = os.environ.get("DT_GIT")
    if explicit:
        return explicit
    found = shutil.which("git")
    if found:
        return found
    bundled = Path(os.environ.get("USERPROFILE", "")) / ".cache/codex-runtimes/codex-primary-runtime/dependencies/native/git/cmd/git.exe"
    return str(bundled) if bundled.is_file() else "git"


GIT = find_git()


def git(*args):
    done = subprocess.run([GIT, *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    if done.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {done.stderr.strip()}")
    return done.stdout


def load_strings(outcome_cases, reason_cases):
    node = shutil.which("node")
    if not node:
        raise RuntimeError("node not found on PATH")
    payload = json.dumps({"file": str(ROOT / STRINGS), "outcome": outcome_cases, "reason": reason_cases})
    done = subprocess.run([node, "-e", NODE_DUMP], cwd=ROOT, input=payload, capture_output=True,
                          text=True, encoding="utf-8")
    if done.returncode != 0:
        raise RuntimeError(f"node failed: {done.stderr.strip()[:300]}")
    return json.loads(done.stdout)


def key_words(key):
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", key)
    return {w for w in re.split(r"[^A-Za-z0-9]+", spaced.lower()) if w}


def walk_keys(node):
    if isinstance(node, dict):
        for k, v in node.items():
            yield k
            yield from walk_keys(v)
    elif isinstance(node, list):
        for item in node:
            yield from walk_keys(item)


def _css_skip_string(text, i):
    """Index just past the string that opens at text[i] (quote char); backslash escapes are honoured."""
    q, j = text[i], i + 1
    while j < len(text):
        if text[j] == "\\":
            j += 2
            continue
        if text[j] == q:
            return j + 1
        j += 1
    return len(text)


_CSS_URL_UNQUOTED = re.compile(r"url\(\s*(?=[^\s\"'])", re.I)


def _css_atom(text, i):
    """End index of an atomic token at text[i] (escape, string or unquoted url(...)), else None."""
    ch = text[i]
    if ch == "\\":
        return min(i + 2, len(text))
    if ch in "\"'":
        return _css_skip_string(text, i)
    if ch in "uU" and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] in "-_")):
        m = _CSS_URL_UNQUOTED.match(text, i)
        if m:
            j = m.end()
            while j < len(text):
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == ")":
                    return j + 1
                j += 1
            return len(text)
    return None


def _css_strip_comments(text):
    """Drop /* */ comments outside strings, escapes and unquoted url(...)."""
    out, i = [], 0
    while i < len(text):
        a = _css_atom(text, i)
        if a is not None:
            out.append(text[i:a])
            i = a
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = len(text) if end < 0 else end + 2
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def _css_block_end(text, i):
    """Index of the "}" that closes the "{" at text[i]; braces inside atoms or ()/[] do not count."""
    depth, nest, j = 0, 0, i
    while j < len(text):
        a = _css_atom(text, j)
        if a is not None:
            j = a
            continue
        ch = text[j]
        if ch in "([":
            nest += 1
        elif ch in ")]":
            nest = max(0, nest - 1)
        elif nest == 0 and ch == "{":
            depth += 1
        elif nest == 0 and ch == "}":
            depth -= 1
            if depth == 0:
                return j
        j += 1
    return len(text)


def _css_split_selectors(prelude):
    """Split a selector list on top-level commas (outside atoms, () and [])."""
    parts, cur, nest, i = [], "", 0, 0
    while i < len(prelude):
        a = _css_atom(prelude, i)
        if a is not None:
            cur += prelude[i:a]
            i = a
            continue
        ch = prelude[i]
        if ch in "([":
            nest += 1
        elif ch in ")]":
            nest = max(0, nest - 1)
        if ch == "," and nest == 0:
            parts.append(cur.strip())
            cur = ""
        else:
            cur += ch
        i += 1
    parts.append(cur.strip())
    return parts


def _css_walk(text):
    """(at-rule context tuple, prelude, body) per style rule and (context, prelude, None) per at-rule block.
    ; { } delimit only at ()/[] depth 0 and outside strings, escapes and unquoted url(...)."""
    text = _css_strip_comments(text)
    out, stack, buf, nest, i = [], [], "", 0, 0
    while i < len(text):
        a = _css_atom(text, i)
        if a is not None:
            buf += text[i:a]
            i = a
            continue
        ch = text[i]
        if ch in "([":
            nest += 1
            buf += ch
        elif ch in ")]":
            nest = max(0, nest - 1)
            buf += ch
        elif nest > 0:
            buf += ch
        elif ch == "{":
            prelude = " ".join(buf.split())
            buf = ""
            if prelude.startswith("@"):
                out.append((tuple(stack), prelude, None))
                stack.append(prelude)
            else:
                end = _css_block_end(text, i)
                out.append((tuple(stack), prelude, text[i + 1:end]))
                i = end
        elif ch == "}":
            buf = ""
            if stack:
                stack.pop()
        elif ch == ";":
            buf = ""
        else:
            buf += ch
        i += 1
    return out


def css_selectors(text):
    selectors, at_rules = [], []
    for _, prelude, body in _css_walk(text):
        if body is None:
            at_rules.append(prelude)
        else:
            selectors.extend(_css_split_selectors(prelude))
    return selectors, at_rules


def css_rules(text):
    """(at-rule context tuple, full selector tuple, declaration body) for every style rule."""
    return [(ctx, tuple(_css_split_selectors(prelude)), body) for ctx, prelude, body in _css_walk(text) if body is not None]


def main():
    fixtures = ROOT / FIXTURES
    codes = json.loads((fixtures / "codes.json").read_text(encoding="utf-8"))
    stored = json.loads((fixtures / "stored_reasons.json").read_text(encoding="utf-8"))
    stop = json.loads((fixtures / "stop_responses.json").read_text(encoding="utf-8"))

    # 1. Closed key sets, strings file and codes.json.
    reasons = [row["reason"] for row in stored["reasons"]]
    outcome_cases = ["timeout", "cli_language_only", "nonsense", "", "__proto__"]
    fixture_reasons = []
    for case in stop["cases"]:
        if case["record_kind"] != "cli_language":
            continue
        for label in ("response", "record_after"):
            record = case[label]
            if record["state"] == "failed" and record["error"] not in fixture_reasons:
                fixture_reasons.append(record["error"])
    reason_cases = (["cli_cli_language_only", "cli_timeout", "timeout", "cli_nonsense", "cli_", "CLI_timeout"]
                    + reasons + fixture_reasons)
    s = load_strings(outcome_cases, reason_cases)
    check("strings file loads under vm with stub window", s["loaded"])
    check("exported object and its maps are frozen", s["frozen"])
    for label, expected, actual in (
        ("outcomes", OUTCOMES, s["outcomes"]), ("probeStates", PROBE_STATES, s["probeStates"]),
        ("requestErrors", REQUEST_ERRORS, s["requestErrors"]), ("notices", NOTICES, s["notices"]),
    ):
        check(f"{label} keys equal baseline ({len(expected)})", sorted(actual) == sorted(expected), sorted(set(actual) ^ set(expected)))
        check(f"codes.json {label} equals baseline", codes.get(label) == expected)
        for k, v in actual.items():
            check(f"{label}.{k} non-empty and CJK", isinstance(v, str) and v.strip() and CJK.search(v))
            check(f"{label}.{k} carries no path/@/.exe", isinstance(v, str) and not (DRIVE_PATH.search(v) or HOME_PATH.search(v) or "@" in v or ".exe" in v.lower()))
    check("codes.json has exactly the four sets", sorted(codes) == sorted(["outcomes", "probeStates", "requestErrors", "notices"]))

    # 1b. login_unknown contract (Round-1 remediation): the generic label stays neutral;
    # the confirmation notice belongs to the subscription-only forcible path and speaks of quota, never fees.
    label = s["probeStates"].get("login_unknown", "")
    for phrase in ("决定是否继续", "是否继续", "提交前", "继续提交"):
        check(f"probeStates.login_unknown offers no continuation ({phrase})", phrase not in label)
    notice = s["notices"].get("login_unknown_uncertainty", "")
    check("notices.login_unknown_uncertainty names subscription quota",
          "订阅" in notice and ("额度" in notice or "用量" in notice))
    for phrase in ("费用", "扣费", "计费", "按实际登录方式"):
        check(f"notices.login_unknown_uncertainty has no fee wording ({phrase})", phrase not in notice)

    # 2. outcomeText / storedReasonText cases.
    o, f = s["outcomes"], s["outcomes"]["failed"]
    expected_outcome = [o["timeout"], o["cli_language_only"], f, f, f]
    for case, got, want in zip(outcome_cases, s["outcomeText"], expected_outcome):
        check(f"outcomeText({case!r})", got == want)
    expected_reason = ([o["cli_language_only"], o["timeout"], f, f, f, f]
                       + [o[row["outcome"]] for row in stored["reasons"]]
                       + [o[reason[4:]] for reason in fixture_reasons])
    for case, got, want in zip(reason_cases, s["storedReasonText"], expected_reason):
        check(f"storedReasonText({case!r})", got == want)
    check("stored_reasons covers each outcome once as cli_+code",
          [row["outcome"] for row in stored["reasons"]] == OUTCOMES and all(r["reason"] == "cli_" + r["outcome"] for r in stored["reasons"]))
    check("stored_reasons includes literal cli_cli_language_only", "cli_cli_language_only" in reasons)

    # 3. Stop fixture against the LOCKED stop contract (F1 part 2).
    RECORD_KEYS = {"id", "purpose", "state", "account_id", "model_id", "task_version", "revision",
                   "job_id", "error", "fixture"}
    RESULT_KEYS = {"sha256", "output_href", "preview"}
    stop_cases = {case["name"]: case for case in stop["cases"]}
    check("stop fixture pins the locked contract hash",
          stop["contract_sha256"] == "673bc24885b52f8ec791c5de199eb476f44bad2d6e2404b6bda79b70c0dc52c9")
    check("stop fixture request is POST with body exactly {approved: true}",
          stop["request"]["method"] == "POST" and stop["request"]["body"] == {"approved": True})
    check("stop fixture covers the locked case set",
          set(stop_cases) == {"cancelled_before_stdin", "failed_after_pre_stdin_flag", "succeeded_race",
                              "already_terminal_cli_language", "non_cli_language_operation"}, sorted(stop_cases))
    check("stop fixture uses 32-hex task and 64-hex operation identifiers",
          re.fullmatch(r"[0-9a-f]{32}", stop["task_id"]) is not None
          and all(re.fullmatch(r"[0-9a-f]{64}", case["record_before"]["id"]) for case in stop["cases"]))
    for name in sorted(stop_cases):
        case = stop_cases[name]
        kind = case["record_kind"]
        check(f"stop {name}: record_kind names the CLI discriminator", kind in ("cli_language", "non_cli"))
        records = [("before", case["record_before"]), ("after", case["record_after"])]
        if case["http_status"] == 200:
            records.append(("response", case["response"]))
        else:
            check(f"stop {name}: 409 envelope is exactly the contract error",
                  case["response"] == {"error": {"code": "not_cli_language_operation",
                                                 "message": "\u53ea\u6709\u672c\u5730\u547d\u4ee4\u884c\u8ba2\u9605\u7684\u6587\u6848\u4efb\u52a1\u53ef\u4ee5\u5728\u8fd9\u91cc\u505c\u6b62\uff0c\u8be5\u4efb\u52a1\u8bb0\u5f55\u4fdd\u6301\u4e0d\u53d8\u3002"}})
        for label, record in records:
            keys = set(record)
            extra = keys - RECORD_KEYS
            allowed = set()
            if kind == "cli_language":
                allowed.add("submission_may_have_started")
            if record.get("purpose") == "language" and record.get("state") == "succeeded":
                allowed |= RESULT_KEYS
            check(f"stop {name}.{label}: public() keys present", RECORD_KEYS <= keys, sorted(RECORD_KEYS - keys))
            check(f"stop {name}.{label}: extra keys stay inside the contract", extra <= allowed, sorted(extra - allowed))
            check(f"stop {name}.{label}: no message or submission_notice field",
                  not ({"message", "submission_notice"} & keys))
            check(f"stop {name}.{label}: submission_may_have_started boolean iff CLI language record",
                  isinstance(record.get("submission_may_have_started"), bool) == (kind == "cli_language"))
            if kind == "cli_language":
                check(f"stop {name}.{label}: language purpose with fixture marker",
                      record["purpose"] == "language" and record["fixture"] is True)
            else:
                check(f"stop {name}.{label}: non-CLI record omits the CLI discriminator",
                      "submission_may_have_started" not in record)
    cancelled = stop_cases["cancelled_before_stdin"]
    failed = stop_cases["failed_after_pre_stdin_flag"]
    race_case = stop_cases["succeeded_race"]
    terminal = stop_cases["already_terminal_cli_language"]
    rej = stop_cases["non_cli_language_operation"]
    check("stop cancelled-before-stdin case never started a submission",
          cancelled["record_before"]["state"] == "submitting"
          and cancelled["record_before"]["submission_may_have_started"] is False
          and cancelled["response"]["state"] == "failed"
          and cancelled["response"]["submission_may_have_started"] is False
          and cancelled["record_after"] == cancelled["response"])
    check("stop failed-after-flag case keeps the pre-stdin flag",
          failed["response"]["state"] == "failed" and failed["response"]["error"] == "cli_interrupted"
          and failed["response"]["submission_may_have_started"] is True
          and failed["record_after"] == failed["response"])
    race_record = race_case["response"]
    check("stop succeeded race returns a successful record with sha256, output_href and preview",
          race_record["state"] == "succeeded" and RESULT_KEYS <= set(race_record)
          and re.fullmatch(r"[0-9a-f]{64}", race_record["sha256"]) is not None
          and race_record["output_href"].startswith("/api/tasks/")
          and bool(race_record["preview"]) and race_case["record_after"] == race_record)
    check("stop already-terminal CLI language record is returned unchanged",
          terminal["record_before"] == terminal["response"] == terminal["record_after"]
          and terminal["response"]["submission_may_have_started"] is True)
    check("stop 409 not_cli_language_operation leaves the record unchanged",
          rej["http_status"] == 409 and rej["record_after"] == rej["record_before"]
          and rej["response"]["error"]["code"] == "not_cli_language_operation")
    check("stop 409 message equals requestErrors.not_cli_language_operation",
          rej["response"]["error"]["message"] == s["requestErrors"]["not_cli_language_operation"])
    cli_cases = {name: case for name, case in stop_cases.items() if case["record_kind"] == "cli_language"}
    check("stop CLI responses end in succeeded or failed",
          all(case["response"]["state"] in ("succeeded", "failed")
              and case["record_after"]["state"] in ("succeeded", "failed") for case in cli_cases.values()))
    failed_texts = s["storedReasonText"][-len(fixture_reasons):] if fixture_reasons else []
    check("stop failed CLI reasons map to specific stored-reason text",
          len(failed_texts) == len(fixture_reasons) >= 3
          and all(item and item != f and item == o[reason[4:]] for item, reason in zip(failed_texts, fixture_reasons))
          and len(set(failed_texts)) == len(failed_texts))
    check("stop CLI record_before is the active submitting state",
          all(case["record_before"]["state"] == "submitting"
              for name, case in cli_cases.items() if name != "already_terminal_cli_language"))

    open_cli = cancelled["record_before"]
    orphan = {"id": "2" * 64, "purpose": "language", "state": "submitting", "account_id": "fixture-cli-account-gone",
              "model_id": "fixture-language-model", "task_version": 1, "revision": "fixture-revision-6",
              "job_id": None, "error": None, "fixture": True, "submission_may_have_started": False}
    api_key = {"id": "1" * 64, "purpose": "language", "state": "submitting", "account_id": "fixture-api-account-b",
               "model_id": "fixture-api-model", "task_version": 1, "revision": "fixture-revision-7",
               "job_id": None, "error": None, "fixture": True}
    token_plan = {"id": "3" * 64, "purpose": "language", "state": "pending", "account_id": "fixture-token-account-c",
                  "model_id": "fixture-token-model", "task_version": 1, "revision": "fixture-revision-8",
                  "job_id": None, "error": None, "fixture": True}
    cli_image = {"id": "4" * 64, "purpose": "image", "state": "submitting", "account_id": "fixture-cli-account-a",
                 "model_id": "fixture-image-model", "task_version": 1, "revision": "fixture-revision-9",
                 "job_id": None, "error": None, "fixture": True, "submission_may_have_started": True}
    cli_video = {"id": "5" * 64, "purpose": "video", "state": "pending", "account_id": "fixture-cli-account-a",
                 "model_id": "fixture-video-model", "task_version": 1, "revision": "fixture-revision-10",
                 "job_id": "fixture-job-0002", "error": None, "fixture": True, "submission_may_have_started": False}
    stop_payload = {
        "taskId": stop["task_id"], "opId": race_record["id"],
        "ops": [["active_cli_language", open_cli], ["cli_language_unknown_account_absent", orphan],
                ["api_key_language", api_key], ["token_plan_language", token_plan],
                ["cli_image", cli_image], ["cli_video", cli_video],
                ["terminal_cli_language", terminal["record_after"]]],
        "notice": [["failed_flag_true", failed["record_after"]],
                   ["failed_flag_false", dict(failed["record_after"], submission_may_have_started=False)],
                   ["succeeded_flag_true", race_record],
                   ["submitting_flag_true", dict(open_cli, submission_may_have_started=True)],
                   ["non_cli_record", rej["record_before"]],
                   ["fixture_cancelled_before_stdin", cancelled["response"]],
                   ["fixture_failed_after_pre_stdin_flag", failed["response"]]],
        "operation": race_record, "response": dict(race_record),
        "applyOps": [api_key, dict(race_record), cli_video],
        "errors": ["invalid_payload", "approval_required", "missing_task", "missing_operation",
                   "method_not_allowed", "not_found", "LOCAL_UNREACHABLE"],
    }

    # 4. Forbidden fixture content.
    for path in sorted(fixtures.glob("*.json")):
        text = path.read_text(encoding="utf-8")
        check(f"{path.name}: no drive-letter or home path", not (DRIVE_PATH.search(text) or HOME_PATH.search(text)))
        check(f"{path.name}: no .exe", ".exe" not in text.lower())
        check(f"{path.name}: no @", "@" not in text)
        bad = sorted(k for k in walk_keys(json.loads(text)) if key_words(k) & FORBIDDEN_KEY_WORDS)
        check(f"{path.name}: no forbidden key names", not bad, bad)

    # 5. CSS: the CLI-owned commits (BASE..CSS_CLI_END) are append-only and scoped; the live file keeps every
    #    .cli-sub- rule self-contained (Role 2 ruling D1 on 41247e72). dbaf4c0's EOL normalization of "}" is
    #    tolerated by comparing with CRLF folded to LF. A rule counts as .cli-sub- when any selector in its list
    #    mentions .cli-sub-; then every selector in that list must start with .cli-sub- (no grouped siblings).
    #    css_rules()/css_selectors() skip strings, escapes and unquoted url(...) and track ()/[] depth, so delimiters
    #    inside them cannot hide a selector, an at-rule or a colour.
    original = git("show", f"{BASE}:{CSS}").replace("\r\n", "\n")
    cli_end = git("show", f"{CSS_CLI_END}:{CSS}").replace("\r\n", "\n")
    diff = git("diff", "--ignore-cr-at-eol", BASE, CSS_CLI_END, "--", CSS)
    removed = [ln for ln in diff.splitlines() if ln.startswith("-") and not ln.startswith("---")]
    check("CSS diff has no removed lines (BASE..CSS_CLI_END)", not removed, removed[:3])
    check("CSS original content is an untouched prefix (at CSS_CLI_END)", cli_end.startswith(original))
    appended = cli_end[len(original):]
    selectors, at_rules = css_selectors(appended)
    check("CSS appended block has selectors", len(selectors) > 0)
    stray = [sel for sel in selectors if not sel.startswith(".cli-sub-")]
    check(f"every added selector starts with .cli-sub- ({len(selectors)})", not stray, stray[:3])
    check("appended CSS adds no hard-coded colours", not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", re.sub(r"/\*.*?\*/", "", appended, flags=re.S)))
    current = (ROOT / CSS).read_text(encoding="utf-8").replace("\r\n", "\n")
    live = [r for r in css_rules(current) if any(".cli-sub-" in sel for sel in r[1])]
    check(f"live CSS has .cli-sub- rules ({len(live)})", len(live) > 0)
    mixed = [sel for _, sels, _ in live for sel in sels if not sel.startswith(".cli-sub-")]
    check("live CSS: every selector in a .cli-sub- rule starts with .cli-sub-", not mixed, mixed[:3])
    check("live CSS: .cli-sub- rules have prefers-reduced-motion", any(any("prefers-reduced-motion" in a for a in ctx) for ctx, _, _ in live))
    check("live CSS: .cli-sub- rules have a max-width media query", any(any(re.search(r"max-width\s*:", a) for a in ctx) for ctx, _, _ in live))
    check("live CSS: .cli-sub- rules have :focus-visible", any(":focus-visible" in sel for _, sels, _ in live for sel in sels))
    check("live CSS: .cli-sub- rules have a prefers-color-scheme:dark block",
          any(any(re.search(r"prefers-color-scheme\s*:\s*dark", a) for a in ctx) for ctx, _, _ in live))
    colours = [", ".join(sels) for _, sels, body in live if re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", body)]
    check("live CSS: .cli-sub- rules use no hard-coded colours", not colours, colours[:3])

    # 6. Branch touches only allowed frontend files (Stop fixture and verifier included); fixtures carry no CR bytes.
    scope_base = B3_SLICE2B if subprocess.run(
        [GIT, "merge-base", "--is-ancestor", B3_SLICE2B, "HEAD"], cwd=ROOT, capture_output=True
    ).returncode == 0 else BASE
    names = {n.strip() for n in git("diff", "--name-only", f"{scope_base}..HEAD").splitlines() if n.strip()}
    stray = sorted(n for n in names if n not in EXPECTED_FILES and not n.startswith(FIXTURES + "/"))
    check("branch diff stays inside allowed frontend files", not stray, stray)
    check("branch diff includes F1 wiring files", {JS, HTML, STRINGS} <= names)
    check("no backend .py touched", not any(n.startswith("tools/dt-client-poster-mvp/") and n.endswith(".py") for n in names))
    check("fixtures carry no CR characters", not any(b"\r" in p.read_bytes() for p in fixtures.glob("*.json")))

    # 7. F1 part 1 wiring: static structure.
    html = (ROOT / HTML).read_text(encoding="utf-8")
    js = (ROOT / JS).read_text(encoding="utf-8")
    tag_s, tag_w = html.find('src="/cli-subscription-strings.js"'), html.find('src="/workspace-design.js"')
    check("index.html loads strings script before workspace-design.js", 0 <= tag_s < tag_w)
    for needle in ("window.DTCliSubscriptionStrings", '"/api/model-workspace/cli-detect"', "refresh: true",
                   '"/api/model-workspace/cli-test"', "cli_revision: picked.cli_revision, approved: true",
                   "cliGeneration += 1", 'setAttribute("aria-live", "polite")', '"断开本次连接", "close"',
                   "cliPurposeAccounts(v2Snapshot?.accounts, purpose)", "cliStoredReason(operation.error, cliStrings())",
                   'account.provider !== cliProvider || key === "language"', "cliAutoDetect();", "未自动替换"):
        check(f"workspace-design.js wires {needle}", needle in js)
    strings_src = (ROOT / STRINGS).read_text(encoding="utf-8")
    check("L41 GL-02: 订阅账号 absent from workspace-design.js and strings",
          "订阅账号" not in js and "订阅账号" not in strings_src)
    check("L41 GL-02: provider charges note uses 订阅账户",
          "使用你本机命令行工具登录的订阅账户运行，会占用该订阅的额度。" in js)

    # 8. F1 part 1 behaviour: evaluate the shipped gating block under node vm.
    views = []
    for method in CLI_METHODS:
        for state in PROBE_STATES:
            views.append([{"id": method, "provider": "cli-subscription", "method": method,
                           "probe": {"installed": state != "not_installed", "version": "1.0.0", "state": state}}, None])
    login = {"id": "codex", "provider": "cli-subscription", "method": "codex",
             "probe": {"installed": True, "version": "1.0.0", "state": "login_unknown"}}
    confirmed = {**login, "probe": {**login["probe"], "state": "session_confirmed"}}
    pick = lambda execution, acct="codex": {"account_id": acct, "provider": "cli-subscription", "model_id": "m", "execution": execution, "cli_revision": "r"}
    extra = [[login, pick("not_wired")], [login, pick("cli_login_unknown_forcible", "other")], [login, pick("cli_login_unknown_forcible")],
             [confirmed, pick("cli_session_confirmed")], [{**login, "probe": None}, None]]
    accounts = [{"id": "api", "provider": "openai"}, {"id": "cli", "provider": "cli-subscription"}]
    stored_cases = ["cli_cli_language_only", "cli_timeout", "provider_timeout"]
    node = shutil.which("node")
    done = subprocess.run([node, "-e", NODE_GATING], cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                          input=json.dumps({"strings": str(ROOT / STRINGS), "js": str(ROOT / JS), "views": views + extra,
                                            "accounts": accounts, "stored": stored_cases, "tasks": TASK_CASES, "stop": stop_payload}))
    if done.returncode != 0:
        raise RuntimeError(f"node gating failed: {done.stderr.strip()[:300]}")
    g = json.loads(done.stdout)
    # 9. F1 part 2 behaviour: Stop helpers from the shipped gating block.
    st = g["stop"]
    check("cliStopPath builds the stop route with encoded identifiers",
          st["path"] == f"/api/tasks/{stop['task_id']}/provider-operations/{race_record['id']}/stop"
          and st["path"].endswith("/stop"))
    check("cliStopBody returns exactly {approved: true}", st["body"] == {"approved": True})
    eligible = {name: (lang, allowed) for name, allowed, lang in st["eligible"]}
    check("cliStopEligible true for an active CLI language operation", eligible["active_cli_language"] == (True, True))
    check("cliStopEligible true when the CLI account is absent from the snapshot",
          eligible["cli_language_unknown_account_absent"] == (True, True))
    for name in ("api_key_language", "token_plan_language", "cli_image", "cli_video"):
        check(f"cliStopEligible false for {name}", eligible[name] == (False, False))
    check("cliStopEligible false for a terminal CLI language record", eligible["terminal_cli_language"] == (True, False))
    notice = dict(st["notice"])
    check("cliSubmissionNotice true for failed with the pre-stdin flag", notice["failed_flag_true"] is True)
    check("cliSubmissionNotice false for failed without the flag", notice["failed_flag_false"] is False)
    check("cliSubmissionNotice false for succeeded with the flag", notice["succeeded_flag_true"] is False)
    check("cliSubmissionNotice false for submitting with the flag", notice["submitting_flag_true"] is False)
    check("cliSubmissionNotice false for a non-CLI record", notice["non_cli_record"] is False)
    check("stop cancelled-before-stdin shows no usage notice",
          notice["fixture_cancelled_before_stdin"] is False and notice["fixture_failed_after_pre_stdin_flag"] is True)
    check("cliStopRecord accepts the bare unwrapped 200 record", st["accepted"] == race_record)
    check("cliStopRecord preserves sha256, output_href and preview",
          isinstance(st["accepted"], dict) and all(st["accepted"].get(key) == race_record[key] for key in RESULT_KEYS))
    check("cliStopRecord rejects a wrapped {operation: record} body", st["wrapped"] is None)
    check("cliStopRecord rejects an identity mismatch", st["mismatch"] is None)
    check("cliStopApply replaces in place, keeping index and length",
          len(st["applied"]) == 3 and st["applied"][1] == race_record
          and [row["id"] for row in st["applied"]] == [api_key["id"], race_record["id"], cli_video["id"]])
    stop_errors = st["errors"]
    check("cliStopErrorText gives 7 distinct non-empty Chinese texts for the inherited codes",
          len(stop_errors) == 7 and len(set(stop_errors)) == 7
          and all(isinstance(item, str) and item.strip() and CJK.search(item) for item in stop_errors))
    check("cliStopErrorText not_cli_language_operation returns the shared requestErrors copy",
          st["stringError"] == s["requestErrors"]["not_cli_language_operation"]
          and st["stringError"] == rej["response"]["error"]["message"])
    check("cliStopErrorText falls back to non-empty Chinese distinct from every known text",
          isinstance(st["fallback"], str) and bool(st["fallback"].strip()) and CJK.search(st["fallback"])
          and st["fallback"] not in stop_errors and st["fallback"] != st["stringError"])

    # 10. Stop source wiring.
    match = re.search(r"function\s+stopTaskOperation\s*\([^)]*\)\s*\{", js)
    fn_body = ""
    if match:
        depth, pos = 0, match.end() - 1
        while pos < len(js):
            if js[pos] == "{":
                depth += 1
            elif js[pos] == "}":
                depth -= 1
                if depth == 0:
                    fn_body = js[match.start():pos + 1]
                    break
            pos += 1
    check("stopTaskOperation is defined in workspace-design.js", bool(fn_body))
    check("stopTaskOperation posts through request(cliStopPath(...), cliStopBody())",
          "request(cliStopPath(" in fn_body and "cliStopBody()" in fn_body)
    check("stopTaskOperation never resets taskOperationList on error", "taskOperationList = null" not in fn_body)
    # 10b. Execute the shipped stopTaskOperation handler in node against the four HTTP 200 winners.
    by_name = {case["name"]: case for case in stop["cases"]}
    sibling = {"id": "f" * 64, "purpose": "language", "state": "pending", "account_id": "fixture-api-account-b",
               "model_id": "fixture-api-model", "error": None, "fixture": True}
    timed_out = by_name["already_terminal_cli_language"]
    open_before_timeout = {**timed_out["record_before"], "state": "submitting", "error": None}
    stop_runs = [{"name": name, "operation": op, "operations": [sibling, op], "response": by_name[case]["response"]}
                 for name, case, op in (
                     ("interrupted", "failed_after_pre_stdin_flag", by_name["failed_after_pre_stdin_flag"]["record_before"]),
                     ("already_timed_out", "already_terminal_cli_language", open_before_timeout),
                     ("cancelled", "cancelled_before_stdin", by_name["cancelled_before_stdin"]["record_before"]),
                     ("succeeded", "succeeded_race", by_name["succeeded_race"]["record_before"]),
                     ("gated_terminal", "already_terminal_cli_language", timed_out["record_before"]))]
    done = subprocess.run([shutil.which("node"), "-e", NODE_STOP], cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                          input=json.dumps({"strings": str(ROOT / STRINGS), "js": str(ROOT / JS), "fn": fn_body,
                                            "taskId": stop["task_id"], "runs": stop_runs}))
    if done.returncode != 0:
        raise RuntimeError(f"node stop handler failed: {done.stderr.strip()[:300]}")
    ran = {item["name"]: item for item in json.loads(done.stdout)}
    expected = {
        "interrupted": ("failed_after_pre_stdin_flag", s["outcomes"]["interrupted"]),
        "already_timed_out": ("already_terminal_cli_language", s["outcomes"]["timeout"]),
        "cancelled": ("cancelled_before_stdin", "已停止这次文案生成。"),
        "succeeded": ("succeeded_race", "文案已在停止前完成，结果已保留。"),
    }
    for name, (case, announcement) in expected.items():
        item, after = ran[name], by_name[case]["record_after"]
        final = item["notices"][-1] if item["notices"] else [None, None, None]
        check(f"stop handler {name}: one POST to the bound stop route with {{approved: true}}",
              item["calls"] == [[f"/api/tasks/{stop['task_id']}/provider-operations/{after['id']}/stop", {"approved": True}]])
        check(f"stop handler {name}: retained record equals record_after, sibling untouched",
              item["operations"] == [sibling, after])
        check(f"stop handler {name}: final announcement matches the winning record",
              final[0] == "workspace-task-operation-status" and final[1] == announcement and final[2] is False, final[1])
        if name != "cancelled":
            check(f"stop handler {name}: does not announce cancellation", final[1] != "已停止这次文案生成。")
        check(f"stop handler {name}: busy flag released", item["busy"] is False)
    check("stop handler succeeded: preserves sha256, output_href and preview",
          all(ran["succeeded"]["operations"][1].get(key) == by_name["succeeded_race"]["record_after"][key] for key in RESULT_KEYS))
    check("stop handler succeeded: refreshes the product for this task", ran["succeeded"]["refreshed"] == [stop["task_id"]])
    check("stop handler failed winners: no product refresh",
          all(ran[name]["refreshed"] == [] for name in ("interrupted", "already_timed_out", "cancelled")))
    gated = ran["gated_terminal"]
    check("stop handler gated_terminal: terminal record_before never calls request or announces",
          gated["calls"] == [] and gated["notices"] == [] and gated["operations"] == [sibling, timed_out["record_before"]])
    for needle in ("dataset.workspaceTaskStop", "cliSubmissionNotice(operation)",
                   "cliStoredReason(operation.error, cliStrings())",
                   "requestErrors: {not_cli_language_operation: cliMissingText}"):
        check(f"workspace-design.js wires {needle}", needle in js)
    for (account, _), view in zip(views, g["views"]):
        state = account["probe"]["state"]
        tag = f"{account['method']}/{state}"
        check(f"{tag}: renders probeStates text", view["state"] == state and view["statusText"] == s["probeStates"][state])
        check(f"{tag}: no test control or submit without forcible selection", not view["showTest"] and not view["canSubmit"] and not view["uncertainty"])
        check(f"{tag}: installation line shown", bool(view["installText"]))
    generic, other, forcible, ready, detecting = g["views"][len(views):]
    for label, view in (("generic login_unknown (not_wired)", generic), ("login_unknown, forcible on another account", other)):
        check(f"{label}: neutral text, no cli-test, no submit, no uncertainty notice",
              view["statusText"] == s["probeStates"]["login_unknown"] and not view["showTest"] and not view["canSubmit"] and view["uncertainty"] == "")
    check("forcible login_unknown: cli-test + uncertainty notice + confirm-then-submit",
          forcible["showTest"] and forcible["uncertainty"] == s["notices"]["login_unknown_uncertainty"] and forcible["canSubmit"] and forcible["confirmRequired"])
    check("session_confirmed selection: submit without forcible confirm or test", ready["canSubmit"] and not ready["confirmRequired"] and not ready["showTest"])
    check("no probe yet: detecting state", detecting["detecting"] and detecting["state"] is None)
    check("language picker includes CLI accounts", g["purposes"]["language"] == ["api", "cli"])
    check("image picker has no CLI option", g["purposes"]["image"] == ["api"])
    check("video picker has no CLI option", g["purposes"]["video"] == ["api"])
    check("listed/curated/manual sources have distinct labels", len(set(g["sources"])) == 3 and all(g["sources"]))
    check("stored cli_cli_language_only -> outcomes.cli_language_only", g["stored"][0] == s["outcomes"]["cli_language_only"])
    check("stored cli_timeout -> outcomes.timeout", g["stored"][1] == s["outcomes"]["timeout"])
    check("non-CLI stored reason left to existing copy", g["stored"][2] is None)
    t = g["tasks"]
    check("task: generic login_unknown (not_wired) offers no submit", not t[0]["runnable"] and not t[0]["gate"]["allowed"])
    check("task: forcible login_unknown submits only after confirm", t[1]["runnable"] and t[1]["gate"]["confirmRequired"])
    check("task: session_confirmed submits without extra confirm", t[2]["runnable"] and not t[2]["gate"]["confirmRequired"])
    check("task: CLI never runs image or video", not t[3]["runnable"] and not t[4]["runnable"])
    check("task: API Key provider_ready path unchanged", t[5]["runnable"] and not t[5]["gate"]["cli"])
    check("task: token plan visual path unchanged (not a direct task op)", not t[6]["runnable"] and not t[6]["gate"]["cli"])
    for needle in ("attempt_id: approval.attempt_id, cli_revision: approval.cli_revision",
                   "cliStrings().notices.login_unknown_uncertainty", 'el("workspace-task-provider-approve").disabled = Boolean(gate.confirmRequired)',
                   'el("workspace-task-provider-approve").disabled = !event.target.checked', "本地命令行订阅 · ",
                   "cliStrings().outcomeText(error.code)", "cliTaskRunnable(purpose, assignment, taskOperationSupported)"):
        check(f"task confirm wires {needle}", needle in js)
    check("confirm dialog has hidden uncertainty notice + acknowledgement", 'id="workspace-task-provider-confirm-cli" class="notice cli-sub-uncertainty" hidden' in html
          and 'id="workspace-task-provider-confirm-ack"' in html)
    check("stale probe guard: current accepted, superseded and user-changed rejected",
          g["stale"] == {"first": True, "superseded": False, "userChanged": False})

    # 9. F1 part 1 r2: the real askTaskOperation shows the CLI, model, saved title, multiline facts and
    #    instruction as plain text before approval, in both eligible CLI states (baseline rev 2.1 sec. 4).
    title = "R2-Title 审核专用标题"
    facts = "R2-Fact-1 面料：100% 棉\nR2-Fact-2 尺码：S-XL\nR2-Fact-3  双空格与<b>标记</b>保持原样"
    instruction = "R2-Instruction 请突出透气，不写功效承诺"
    task = {"id": "task-r2", "title": title, "facts": facts}
    cli_acct = lambda i: {**TASK_CASES[i][1], "model_id": "R2-Model-cli", "method": "codex"}
    api_acct = {**TASK_CASES[5][1], "model_id": "R2-Model-api"}
    cases = [{"task": task, "assignment": cli_acct(2), "prompt": "  " + instruction + "  \n"},
             {"task": task, "assignment": cli_acct(2), "prompt": None},
             {"task": task, "assignment": cli_acct(1), "prompt": "  " + instruction + "  \n"},
             {"task": task, "assignment": cli_acct(1), "prompt": "   "},
             {"task": task, "assignment": cli_acct(0), "prompt": None},
             {"task": task, "assignment": api_acct, "prompt": None}]
    ran = subprocess.run([node, "-e", NODE_DIALOG], cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                         input=json.dumps({"strings": str(ROOT / STRINGS), "js": str(ROOT / JS), "cases": cases}))
    if ran.returncode != 0:
        raise RuntimeError(f"node dialog failed: {ran.stderr.strip()[:300]}")
    d = json.loads(ran.stdout)
    labels = ["session_confirmed + instruction", "session_confirmed, no instruction",
              "forcible login_unknown + instruction", "forcible login_unknown, no instruction"]
    for label, view, with_text in zip(labels, d[:4], (True, False, True, False)):
        body = view["details"]["text"]
        check(f"dialog {label}: opens with details visible", view["opened"] and not view["details"]["hidden"])
        check(f"dialog {label}: shows CLI method and model", "本地命令行订阅 · Codex CLI · R2-Model-cli · 语言模型" in body)
        check(f"dialog {label}: shows the literal saved title", ("商品名称：" + title) in body.split("\n"))
        check(f"dialog {label}: shows multiline facts verbatim, line by line", ("\n" + facts + "\n") in (body + "\n")
              and all(line in body.split("\n") for line in facts.split("\n")))
        if with_text:
            check(f"dialog {label}: shows the trimmed user instruction", body.endswith("补充说明：\n" + instruction)
                  and view["approvalPrompt"] == instruction)
        else:
            check(f"dialog {label}: no instruction block when none was written", "补充说明" not in body and view["approvalPrompt"] == "")
    for view in d[:2]:
        check("dialog session_confirmed: approve enabled, no uncertainty or acknowledgement",
              not view["approve"]["disabled"] and view["cli"]["hidden"] and view["ackRow"]["hidden"])
    for view in d[2:4]:
        check("dialog forcible: uncertainty + acknowledgement visible, approve disabled until acknowledged",
              not view["cli"]["hidden"] and view["cli"]["text"] == s["notices"]["login_unknown_uncertainty"]
              and not view["ackRow"]["hidden"] and view["approve"]["disabled"] and view["approveAfterAck"])
    check("dialog generic login_unknown (not_wired): dialog never opens", not d[4]["opened"])
    api = d[5]
    api_fields = {k: api[k]["text"] for k in ("account", "model", "details", "charges")}
    api_expected = {"account": api_acct.get("label") or "所选账户",
                    "model": "R2-Model-api · 语言模型 · 任务版本 3",
                    "details": "发送此任务已保存的商品文字及完成当前步骤所需的工具消息。",
                    "charges": "原图和成品留在本机；本次使用所选模型，费用按该服务商账户规则计算。"}
    check("dialog API Key provider_ready: opens with the four C-4 fields (account, model, details, charges)",
          api["opened"] and api_fields == api_expected, api_fields)
    check("dialog API Key provider_ready: no CLI uncertainty/ack, approve enabled",
          api["cli"]["hidden"] and api["ackRow"]["hidden"] and not api["approve"]["disabled"])
    check("confirm details paragraph keeps line breaks via static class",
          'id="workspace-task-provider-confirm-details" class="cli-sub-sent"' in html)
    check("dialog details use textContent, never innerHTML", "confirm-details\").innerHTML" not in js)

    print("Stop checks:")
    for name, ok, _ in results:
        if name.startswith(("stop ", "cliStop")):
            print(f"  {'PASS' if ok else 'FAIL'} {name}")

if __name__ == "__main__":
    try:
        main()
    except Exception as error:  # report, never hide, a harness failure
        results.append(("harness", False, f"{type(error).__name__}: {error}"))
    failed = [r for r in results if not r[1]]
    for name, _, detail in failed:
        print(f"  FAIL {name} {detail if detail else ''}".rstrip())
    status = "PASS" if not failed else "FAIL"
    print(f"{status} verify_cli_model_connections_ui: {len(results) - len(failed)}/{len(results)} checks passed, {len(failed)} failed")
    sys.exit(0 if not failed else 1)
