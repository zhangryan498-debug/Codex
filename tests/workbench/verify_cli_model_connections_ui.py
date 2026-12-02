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
BASE = "origin/dt-project"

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
    STRINGS, CSS,
    f"{FIXTURES}/codes.json", f"{FIXTURES}/stored_reasons.json", f"{FIXTURES}/stop_responses.json",
    "tests/workbench/verify_cli_model_connections_ui.py",
}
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

    # 6. Branch touches only the slice files.
    names = {n.strip() for n in git("diff", "--name-only", f"{BASE}...HEAD").splitlines() if n.strip()}
    check("branch diff lists only slice files", names == EXPECTED_FILES, sorted(names ^ EXPECTED_FILES))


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
