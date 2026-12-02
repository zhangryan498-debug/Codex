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
SLICE1 = "b73840470b5269616f807c927ec702cda699d107"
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
  const api = vm.runInContext(src.slice(a, b) + ';({cliView, cliPurposeAccounts, cliModelSource, cliStoredReason, cliProbeCurrent, cliTaskGate, cliTaskRunnable})', sandbox);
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


def css_selectors(text):
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    selectors, at_rules, buf, stack = [], [], "", []
    for ch in text:
        if ch == "{":
            prelude = " ".join(buf.split())
            buf = ""
            if prelude.startswith("@"):
                at_rules.append(prelude)
                stack.append("at")
            else:
                selectors.append(prelude)
                stack.append("rule")
        elif ch == "}":
            buf = ""
            if stack:
                stack.pop()
        elif ch == ";":
            buf = ""
        else:
            buf += ch
    parts = []
    for sel in selectors:
        depth, cur = 0, ""
        for ch in sel:
            depth += ch in "(["
            depth -= ch in ")]"
            if ch == "," and depth == 0:
                parts.append(cur.strip())
                cur = ""
            else:
                cur += ch
        parts.append(cur.strip())
    return parts, at_rules


def main():
    fixtures = ROOT / FIXTURES
    codes = json.loads((fixtures / "codes.json").read_text(encoding="utf-8"))
    stored = json.loads((fixtures / "stored_reasons.json").read_text(encoding="utf-8"))
    stop = json.loads((fixtures / "stop_responses.json").read_text(encoding="utf-8"))

    # 1. Closed key sets, strings file and codes.json.
    reasons = [row["reason"] for row in stored["reasons"]]
    outcome_cases = ["timeout", "cli_language_only", "nonsense", "", "__proto__"]
    reason_cases = ["cli_cli_language_only", "cli_timeout", "timeout", "cli_nonsense", "cli_", "CLI_timeout"] + reasons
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
    expected_reason = [o["cli_language_only"], o["timeout"], f, f, f, f] + [o[row["outcome"]] for row in stored["reasons"]]
    for case, got, want in zip(reason_cases, s["storedReasonText"], expected_reason):
        check(f"storedReasonText({case!r})", got == want)
    check("stored_reasons covers each outcome once as cli_+code",
          [row["outcome"] for row in stored["reasons"]] == OUTCOMES and all(r["reason"] == "cli_" + r["outcome"] for r in stored["reasons"]))
    check("stored_reasons includes literal cli_cli_language_only", "cli_cli_language_only" in reasons)

    # 3. Stop response fixture shape (frontend-proposed).
    check("stop_responses carries _status marker", stop.get("_status") == "frontend-proposed; Backend Lead/Role 1 agreement required before F1 integration")
    check("stop request body is exactly {approved: true}", stop.get("request_body") == {"approved": True})
    term = stop["already_terminal_cli_language"]
    check("terminal stop returns 200 with unchanged terminal language record",
          term["http_status"] == 200 and term["response"] == term["record_before"] and term["response"]["purpose"] == "language"
          and term["response"]["state"] == "failed" and str(term["response"]["error"]).startswith("cli_")
          and term["response"]["error"][4:] in OUTCOMES)
    rej = stop["non_cli_language_operation"]
    check("non-CLI stop returns 409 not_cli_language_operation with record unchanged",
          rej["http_status"] == 409 and rej["response"]["error"]["code"] == "not_cli_language_operation"
          and rej["record_after"] == rej["record_before"])
    check("409 message equals requestErrors string", rej["response"]["error"]["message"] == s["requestErrors"]["not_cli_language_operation"])

    # 4. Forbidden fixture content.
    for path in sorted(fixtures.glob("*.json")):
        text = path.read_text(encoding="utf-8")
        check(f"{path.name}: no drive-letter or home path", not (DRIVE_PATH.search(text) or HOME_PATH.search(text)))
        check(f"{path.name}: no .exe", ".exe" not in text.lower())
        check(f"{path.name}: no @", "@" not in text)
        bad = sorted(k for k in walk_keys(json.loads(text)) if key_words(k) & FORBIDDEN_KEY_WORDS)
        check(f"{path.name}: no forbidden key names", not bad, bad)

    # 5. CSS is append-only and scoped.
    diff = git("diff", BASE, "--", CSS)
    removed = [ln for ln in diff.splitlines() if ln.startswith("-") and not ln.startswith("---")]
    check("CSS diff has no removed lines", not removed, removed[:3])
    original = git("show", f"{BASE}:{CSS}").replace("\r\n", "\n")
    current = (ROOT / CSS).read_text(encoding="utf-8").replace("\r\n", "\n")
    check("CSS original content is an untouched prefix", current.startswith(original))
    appended = current[len(original):]
    selectors, at_rules = css_selectors(appended)
    check("CSS appended block has selectors", len(selectors) > 0)
    stray = [sel for sel in selectors if not sel.startswith(".cli-sub-")]
    check(f"every added selector starts with .cli-sub- ({len(selectors)})", not stray, stray[:3])
    check("appended CSS has prefers-reduced-motion", any("prefers-reduced-motion" in a for a in at_rules))
    check("appended CSS has a max-width media query", any(re.search(r"max-width\s*:", a) for a in at_rules))
    check("appended CSS has :focus-visible", any(":focus-visible" in sel for sel in selectors))
    check("appended CSS has a prefers-color-scheme:dark block", any(re.search(r"prefers-color-scheme\s*:\s*dark", a) for a in at_rules))
    check("appended CSS adds no hard-coded colours", not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", re.sub(r"/\*.*?\*/", "", appended, flags=re.S)))

    # 6. Branch touches only allowed frontend files; stop fixture stays as slice 1 left it (F1 part 2).
    names = {n.strip() for n in git("diff", "--name-only", f"{BASE}..HEAD").splitlines() if n.strip()}
    stray = sorted(n for n in names if n not in EXPECTED_FILES and not n.startswith(FIXTURES + "/"))
    check("branch diff stays inside allowed frontend files", not stray, stray)
    check("branch diff includes F1 wiring files", {JS, HTML, STRINGS} <= names)
    check("no backend .py touched", not any(n.startswith("tools/dt-client-poster-mvp/") and n.endswith(".py") for n in names))
    stop_path = f"{FIXTURES}/stop_responses.json"
    stop_then = git("show", f"{SLICE1}:{stop_path}")
    stop_now = (ROOT / stop_path).read_bytes().decode("utf-8")
    check("stop_responses.json parsed JSON equals slice 1 (F1 part 2 owns changes)", json.loads(stop_now) == json.loads(stop_then))
    check("stop_responses.json differs from slice 1 only in line endings", stop_now.replace("\r\n", "\n") == stop_then.replace("\r\n", "\n"))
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
                                            "accounts": accounts, "stored": stored_cases, "tasks": TASK_CASES}))
    if done.returncode != 0:
        raise RuntimeError(f"node gating failed: {done.stderr.strip()[:300]}")
    g = json.loads(done.stdout)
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
    api_expected = ((api_acct.get("label") or "所选账户") + " · R2-Model-api · 语言模型。"
                    "将发送此任务已保存的商品文字及完成当前步骤所需的工具消息。原图和成品留在本机。")
    check("dialog API Key provider_ready: opens with unchanged non-CLI copy", api["opened"] and api["details"]["text"] == api_expected
          and api["charges"]["text"] == "费用按该服务商账户规则计算。本次使用你选定的模型。")
    check("dialog API Key provider_ready: no CLI uncertainty/ack, approve enabled",
          api["cli"]["hidden"] and api["ackRow"]["hidden"] and not api["approve"]["disabled"])
    check("confirm details paragraph keeps line breaks via static class",
          'id="workspace-task-provider-confirm-details" class="cli-sub-sent"' in html)
    check("dialog details use textContent, never innerHTML", "confirm-details\").innerHTML" not in js)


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
