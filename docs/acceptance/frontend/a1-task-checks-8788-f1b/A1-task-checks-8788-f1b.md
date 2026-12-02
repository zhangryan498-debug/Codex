# A1 task checks · 8788 on F1b · Slice 1 (rendered read-only A1.1 re-check) · round 3

- Owner: Frontend Lead. First review: Framework Builder & Reviewer (Role 2).
- Target: `http://127.0.0.1:8788/`, listener pid 36084 (python.exe, parent 33956 venv shim), `--profile ...\.local\customer-profiles\bava-tokenplan-new-customer-redesign --foreground-token-plan --customer-model-workspace`.
- Code: worktree `.local\v2-f1b-preview-test-wording`, HEAD `refs/heads/fix/v2-f1b-customer-mode-preview-test-wording` = `7976257c707e96a7a29d3b3a36bcde120fc63290` (read from the worktree `.git` pointer and the loose ref file).
- `git status` of the worktree: **not verified**. There is no git client on this computer: none on PATH, Program Files or LocalAppData, no WSL distro installed, and no dulwich/pygit2 in the project venv. See `env-recheck.txt`.
- Method: built-in browser tab t4, GET only. The only clicks were the left-nav view switches. No task creation, saves, settings changes, uploads, key entry or restart. 「填入示例」 was **not** clicked.
- All paths below are relative to this folder (`docs/acceptance/frontend/a1-task-checks-8788-f1b/`).

## Result table

| # | Check | Verdict | Evidence | Command / browser step |
|---|---|---|---|---|
| (a) | Sample-load buttons absent or blocked in customer mode | **PASS** | `browser-eval-raw.json` (`views.*.sampleActions`, `views.岗位工具.roleExample`, `session_fixtures`), `screen-05-role-tools.png` | Eval round 2 (2026-12-02T15:25:15Z): clicked each of the 7 nav buttons, waited 800 ms, then counted `.sample-actions` and read `#role-example` state. `session.fixtures` came from `fetch('/api/session')` in the same eval |
| (b) | Preview/test wording removed except allowed functional phrases | **PASS** (8 text or attribute matches across 3 views, each ruled below) | `browser-eval-raw.json` (7 view keys), `screen-05-role-tools.png`, `screen-06-model-connection.png`, `browser-eval-results.json` (round 1, three named strings) | Same eval. For keywords 预览 测试 演示 样例 示例 本机替身 it collected every visible text node, every visible `placeholder/title/aria-label/value/alt` attribute, input values and the options of visible selects |
| (c) | Favicon 204 with 0 bytes | **PASS** | `browser-eval-results.json` (`favicon`) | `fetch('/favicon.ico')` in the page: status 204, no content-type, 0 bytes, no `<link rel=icon>` |
| (d) | `/api/session` customer on, preview off, right profile | **PASS** | `browser-eval-results.json` (`session`), `browser-eval-raw.json` (`session_fixtures`) | `fetch('/api/session')`: 200, profile `bava-tokenplan-new-customer-redesign`, `model_workspace_customer=true`, `model_workspace_preview=false`, `poster_agent_fixture`, `model_workspace_protocol_fixture` and `model_workspace_catalog_fixture` all false, `fixtures = {}` (empty, nothing true), settings mode `demo`, model `offline-demo`, has_key false |
| (e) | No writes to the profile folder | **PASS** | Round 1: `profile-before.csv`, `profile-after.csv`, `profile-diff.txt`. Round 2: `profile-before-r2.csv`, `profile-after-r2.csv`, `profile-diff-r2.txt` | Recursive `Get-ChildItem -Force` + `Get-FileHash SHA256` before and after each browser session, then `Compare-Object` on Path, Length, LastWriteTimeUtc and SHA256. **Round 1:** one literal difference, in the `.app.lock` row's SHA256 field. `profile-before.csv` has `"\.app.lock","False","1","2026-11-26T16:29:51.2239321Z",` (blank) and `profile-after.csv` has `"\.app.lock","False","1","2026-11-26T16:29:51.2239321Z","LOCKED"`. Both mean the hash was unavailable because pid 36084 holds the file open. Length (1) and LastWriteTimeUtc (2026-11-26T16:29:51.2239321Z) are identical, and the other 4 rows are identical on all four columns. **Round 2:** `profile-before-r2.csv` and `profile-after-r2.csv` are byte-identical, both SHA-256 `ADA78A0737172738076394433B89D7EA5E51821B42115E3B89CA12CEF628D95D` |

## (a) detail: `#role-example` 「填入示例」 on 岗位工具

- The F2 criterion is in `docs/acceptance/frontend/a1-1-8788-readonly/A1.1-8788-readonly-acceptance.md:108` (F1b worktree):
  > **F2.** The 商品任务 page in customer mode shows enabled "载入中国模拟样例 / 载入菲律宾模拟样例" buttons (`session.fixtures` has CN and PH `simulated: true` entries, `app.js:2161–2163`). Wen's probe said "all fixture flags false". That holds for `*_fixture` booleans, but `fixtures` is non-empty. Not clicked.
- On 8788 now: `.sample-actions` has 0 elements on all 7 views, and `session.fixtures = {}`. So the F2 sample-load controls are absent.
- 「填入示例」 (`index.html:434` `<button id="role-example" type="button" class="button outline" hidden>`) is visible and enabled only on 岗位工具. That matches the A1 state, where the app sets it at `app.js:736–738`.
- What a click does, read from `tools/dt-client-poster-mvp/web/app.js:2236–2252` (it was not clicked): it takes `roleExample(selectedRoleTool())` (`app.js:443–445`: the selected role tool's `input_examples[site]` or `input_example` from the session's `role_tools`). It then saves the current textarea text for undo, writes the example JSON into the `#role-input` textarea, and shows the notice 「示例已填入。可以撤回示例，恢复原来的材料。」. A second click restores the previous text.
  - It calls no `request()` and does no fetch. Nothing is sent to the server, nothing is saved, and the profile is not touched.
- Ruling: this is an input helper that fills the form and can be undone. It is not a sample-load control under F2, because F2 is about server-side simulated fixtures from `session.fixtures`. **PASS.**
- Not verified on 8788: the wording of the text the click would insert (no click was made). The F1b test checks it (`tests/workbench/verify-customer-mode-surfaces.cjs:10–11`: "…and the text 填入示例 inserts"; `:596`).

## (b) detail: visible matches per view (from `browser-eval-raw.json`)

Count: **8 text or attribute matches across 3 views**. 商品任务 has 1 「结果预览」 aria-label. 岗位工具 has 1 「填入示例」 button label. 模型连接 has 2 account headings and 4 aria-labels derived from the account labels. That gives 1 + 1 + 2 + 4 = 8, and the other 4 views have 0.

| View | Hit | Where | Ruling |
|---|---|---|---|
| 首页 | none | | PASS |
| 商品任务 | aria-label 「结果预览」 | `section.panel.result` (`index.html:268`) | Allowed: `CUSTOMER_ALLOWED` entry 1, `tests/workbench/verify-customer-mode-surfaces.cjs:77` ("functional: accessible name of the poster result area (index.html)"); also `:171` `action: "allowed"` |
| 视频任务 | none | | PASS |
| 任务记录 | none | | PASS |
| 岗位工具 | text 「填入示例」 | `button#role-example` | Functional control label (see (a)). The F1b wording criterion covers 预览/测试 (`verify-customer-mode-surfaces.cjs:10–12`), so 示例 is outside the `CUSTOMER_ALLOWED` list, and the test explicitly treats this button as a control whose *inserted* text is checked. Not preview/test wording. PASS |
| 模型连接 | text 「bailianc测试」, 「bailian测试」 (2 × `h4`); aria-labels 「bailianc测试 的模型编号 / 的模型用途」, 「bailian测试 的模型编号 / 的模型用途」 (4) | Account cards, `screen-06-model-connection.png` | **Customer data, not UI wording.** These are the `label` values of the two saved accounts: profile file `provider-model-assignment.json` → `accounts[0].label = "bailianc测试"` (id `2f7d7d12…a524`), `accounts[1].label = "bailian测试"` (id `eb3eb577…2abf`); the same values come back in `GET /api/model-workspace` → `accounts[].label` (excerpt in `browser-eval-raw.json`, `model_workspace_accounts_excerpt`; no key material in either). The aria-labels are the app's own template 「<label> 的模型编号 / 的模型用途」. PASS |
| 设置 | none | | PASS |

Round-1 named strings (`browser-eval-results.json`, the same on every view): 「预览尚未启用系统安全保存」 is in the DOM (1 text node), 0 visible. 「这里只演示本机替身，请勿输入真实 API Key」 is in the DOM (1 text node), 0 visible. 「仅本机测试凭据」 has 0 text nodes, 1 attribute hit and 0 visible. Role 2 reproduced these at 22:25.

Open interpretation point: two of the strings are still in the served markup, just hidden. This passes if "removed" means "not rendered". It does not pass if A1.1 requires removing them from the DOM.

## (c) detail: favicon

- Finding: `A1.1-8788-readonly-acceptance.md:109`: "**F3.** `GET /favicon.ico` → 404 (browser automatic request). Cosmetic."
- Accepted check: `tests/workbench/verify-customer-mode-surfaces.cjs:7` "Both: GET /favicon.ico is not a 404." and `:438–441`:
  ```js
  async function favicon(kind, origin) {
    const res = await call(origin, "GET", "/favicon.ico");
    assert([200, 204].includes(res.status), kind + ": GET /favicon.ico returned " + res.status);
    pass(kind + " favicon", {request: "GET /favicon.ico", status: res.status});
  ```
- 8788 answers 204 with 0 bytes. That is in `[200, 204]` and not a 404. The check sets no body-size requirement. **PASS.**

## Files

| File | What |
|---|---|
| `env-recheck.txt` | pid / HEAD / git availability re-checks |
| `browser-eval-raw.json` | round 2 raw per-view scan (7 view keys), `session.fixtures`, `/api/model-workspace` account excerpt |
| `browser-eval-results.json` | round 1 summary of the three named strings, session and favicon (kept; superseded for (b) by the raw file) |
| `screen-05-role-tools.png`, `screen-06-model-connection.png` | screenshots of the two views with a ruling |
| `profile-*.csv`, `profile-*.stamp.txt`, `profile-diff*.txt` | before/after listings and diffs, rounds 1 and 2 |
| `commit_evidence.py` | copy of the standard-library script that wrote this commit (loose objects + one new ref) |
