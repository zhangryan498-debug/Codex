# A1 task checks on 8788 (F1b) — Slice 2: one task, step 3

Frontend Lead · 2026-12-02 (Asia/Jakarta) · dispatched by Framework Builder & Reviewer (Role 2), Ryan Decision 2 = b.

## Result

| Item | Result | Evidence |
|---|---|---|
| Step 3 saved product task | **PASS** | `step3-request-log.json`, `step3-saved-task.png`, read-back below |
| Step 4 ordinary visual chain → review gate | **BLOCKED - not run: needs Ryan's Token Plan key and a language model assignment** | `PREFLIGHT.md` §4 |
| Step 5 confirm and produce | **BLOCKED - not run: needs Ryan's Token Plan key and a language model assignment** | depends on step 4 |
| Step 6 download matches task and version | **BLOCKED - not run: needs Ryan's Token Plan key and a language model assignment** | depends on step 5 |
| Download `versions/1/png` | **BLOCKED - not run: needs Ryan's Token Plan key and a language model assignment** | — |
| Download `versions/1/psd` | **BLOCKED - not run: needs Ryan's Token Plan key and a language model assignment** | — |
| Download `mall_main_bundle` | **BLOCKED - not run: needs Ryan's Token Plan key and a language model assignment** | — |
| Download `mall_detail_bundle` | **BLOCKED - not run: needs Ryan's Token Plan key and a language model assignment** | — |
| Download `mall_combined_receipt` | **BLOCKED - not run: needs Ryan's Token Plan key and a language model assignment** | — |
| Step 7 cold reopen | **Moved to Slice 3** (needs a restart of 8788) | — |

- Task id: `025ca10a3ce8417d9bb6944a20fbbd67`.
- On disk: `C:\Users\Administrator\Documents\D&T\.local\customer-profiles\bava-tokenplan-new-customer-redesign\tasks\025ca10a3ce8417d9bb6944a20fbbd67\`.
- `GET /api/tasks` returned 200 with count = 1 after the step.
- 8788 is still served by pid 36084, from the F1b worktree at `7976257c707e96a7a29d3b3a36bcde120fc63290`. It was not restarted.
- Step 4 was not attempted. No key was entered, and no account, model assignment or setting was changed.

## Step definitions (source: `tests/workbench/verify-customer-journey.cjs`, F1b worktree `.local\v2-f1b-preview-test-wording` at 7976257)

- **Step 3**, L305–311: `const main = await savedTask("QA-A1-" + runTag);` … `assert((await ok("GET", "/api/tasks")).json.tasks.some(item => item.id === taskId), "Task missing from list");` `step("3 saved product task", {versions: 0, task_version: main.version});`
  - `savedTask()` is at L221–236. It calls `POST /api/tasks/poster` with site CN, title, facts, image, product_ref and the four detail facts, each with image "original". It then checks:
    - the id matches `/^[a-f0-9]{32}$/`;
    - `versions.length === 0`;
    - `token_plan_acceptance.detail.ready === true`;
    - `token_plan_acceptance.can_start === true`;
    - `GET provider-operations` returns an integer `version` and a string `revision`.
- **Step 4**, L327–336: `POST /api/tasks/<id>/ordinary-visual-chain` with consent `{approved, account_id, model_id, task_version, revision}` → 202. It then waits for `awaiting_layout_review` with `plan_gate.plan_sha256` and `plan_binding`, versions 0, transport `ordinary_api_visual_chain`.
- **Step 5**, L351–360: `POST /layout-review` with all boxes checked. It then waits until `token_plan_acceptance.state === "completed"` and there is 1 version.
- **Step 6**, L362–365: `downloads(taskId, mall)`.
- **Step 7**, L390–408: stop the server, boot it again on the same profile and port, and check that the download hashes match.
- **`downloads(taskId, mall)`**, L238–262, fetches 5 files:
  1. `GET /api/tasks/<id>/versions/1/png?download=1` (expects a 720×880 PNG)
  2. `GET /api/tasks/<id>/versions/1/psd?download=1` (expects the `8BPS` signature and a file name containing `-v1-`)
  3. `GET /api/tasks/<mall>/files/mall_main_bundle?download=1` (expects `PK`)
  4. `GET /api/tasks/<mall>/files/mall_detail_bundle?download=1` (expects `PK`)
  5. `GET /api/tasks/<mall>/files/mall_combined_receipt?download=1`
     - It checks that the receipt's `binding.task_id` matches the task, `binding.version` is 1, `mall_task_id` matches, the archive SHA-256 values match, and `publish_authorized` is false.

### Is a 202 accepted for step 3?
Yes. `ok()` is defined at `verify-customer-journey.cjs:133` as `async function ok(method, pathname, body, expected = [200, 202])`, and L135 asserts `expected.includes(res.status)`. `savedTask()` calls `ok("POST", "/api/tasks/poster", {...})` at L223 without passing `expected`, so the default `[200, 202]` applies. A 202 from `POST /api/tasks/poster` therefore passes the test's own check.

## Input material (repo test material, not customer material)
- **Text:** `tests/workbench/customer-stand-in.cjs:22–26`
  - title `Desk display stand QA`
  - facts `Rounded edges` / `Wide base`
  - detail fit `For small desks`, quality `Rounded plastic`, spec `20 cm wide`, use `Set on desk`
- **Product ref:** `QA-A1-SLICE2-8788`. This is my own label; the test uses `QA-A1-<runTag>`.
- **Image:** `tools/dt-client-poster-mvp/fixtures/CN.png`, 333 bytes, SHA-256 `958B765AFDDAD30A01AC504C60DFAC1B05EFB6515DED832F1BC2E21D7410C6FB`. The test generates a synthetic PNG instead. Both are test material.

## Browser steps (OpenMausBot built-in browser, http://127.0.0.1:8788/)
1. **Script in the page:** installed a wrapper on `window.fetch` that records the method, path and status of each request. It sends nothing itself.
2. **Real click:** 首页 → 新建商品任务.
3. **Script in the page:** filled the form.
   - Set 商品名称, 商品事实 and 商品编号 (native value setter plus `input`/`change` events).
   - Ticked 同时做主图和商品详情页 with a script `click()`. This changes the submit button to 保存任务, which only saves and calls no model.
   - Read the field list and the `app.js` code around `/api/tasks/poster`. Read-only.
4. **Real upload:** CN.png into 商品原图 (`#product-file`).
5. **Script in the page:** set the four detail answers (fit, quality, spec, use) and their source 用这件商品的原图 (`original`). The page then showed 已填完四项.
6. **Real click:** 保存任务 (`#make-poster`).
7. **Script in the page:** read back the results with `GET /api/tasks`, `GET /api/tasks/<id>` and `GET /api/tasks/<id>/provider-operations`.
8. **Screenshot:** `step3-saved-task.png`. It shows the test task only, with no account labels, keys or customer data.

## Requests (`step3-request-log.json`)
| Time (UTC) | Method | Path | Status |
|---|---|---|---|
| 15:35:56.375 | GET | /app.js | 200 |
| 15:36:14.828 | POST | /api/tasks/poster | 202 |
| 15:36:14.848 | GET | /api/tasks/025ca10a…/provider-operations | 200 |
| 15:36:27.344 | GET | /api/tasks | 200 |
| 15:36:27.352 | GET | /api/tasks/025ca10a… | 200 |
| 15:36:27.362 | GET | /api/tasks/025ca10a…/provider-operations | 200 |

- The page load that came before the wrapper sent only GETs.
- The pre-flight script sent `GET /api/session`, `GET /api/model-workspace` and `GET /api/tasks` (0 tasks). Those responses are not committed because they contain customer session data.
- `ordinary-visual-chain` was never called.

**Step 3 read-back:**
- In `/api/tasks`: yes, count = 1.
- Status `awaiting_selling_points`, versions 0.
- `detail.ready = true`, `can_start = true`, `flow = new_poster`, `agent_session = null`.
- `provider-operations` returned 200, `version = 1` (integer), and `revision` is a string.
- Every `savedTask()` check passes, and so does the L310 list check.

## Paid-call analysis (why step 4 was not run)
- Step 4 is handled at `server.py:3177–3203` (`start_ordinary_visual_chain`). It calls `customer_models.operation_child("language", account_id, model_id, visual_session=True)` and then starts the `OrdinaryVisualChain` runner thread.
- The two saved accounts are both `bailian / personal-token-plan` with base `https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1`. That service is paid and external.
- Current assignments are `language=null, image=null, video=null`. Neither account has a valid key ("本机暂无有效 Key", from Slice 1). The session shows `mode=demo`, `model=offline-demo`, `has_key=false`.
- Role 2 decided not to attempt step 4, so the one task stays clean for a real run once Ryan supplies a key.

## Profile diff (`profile-listing-before.tsv` → `profile-listing-after.tsv`, `profile-listing-diff.txt`)
| Change | Path (relative to the profile) | Bytes | SHA-256 |
|---|---|---|---|
| ADDED | `tasks\025ca10a3ce8417d9bb6944a20fbbd67\product.png` | 304 | `6CB51DB0208CA5134010B8212D9EF746946483438AA3913518FCC4CAEA78A2CB` |
| ADDED | `tasks\025ca10a3ce8417d9bb6944a20fbbd67\task.json` | 2144 | `8CE5F5B1A18709D178DA07EB3E1266B84EF1EB67CBE3C396675B262F7ECAA9EF` |

- Nothing else changed:
  - `provider-model-assignment.json` and `provider-task-operations\provider_operations.sqlite3` have the same size, mtime and SHA-256 as before.
  - `.app.lock` has the same size and mtime; it is held open by the server, so its hash reads LOCKED both times.
- **Why `product.png` is smaller:** the server re-encodes the upload, so the 304-byte `product.png` differs from the 333-byte CN.png.
- `product.png` and `task.json` are not committed. They sit in the customer profile, so they are listed here by name, size and hash only.

## Files in this folder
`A1-slice-2.md`, `PREFLIGHT.md`, `step3-saved-task.png`, `step3-request-log.json`, `profile-listing-before.tsv`, `profile-listing-after.tsv`, `profile-listing-diff.txt`, `commit_slice2.py` (a copy of the commit script used; it imports its object reader and writer from `commit_evidence.py`, which is committed in the Slice 1 folder).
