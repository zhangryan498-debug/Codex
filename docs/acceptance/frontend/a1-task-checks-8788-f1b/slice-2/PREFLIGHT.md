# A1 Slice 2 — pre-flight (Frontend Lead, 2026-12-02 ~22:45 Asia/Jakarta)

Status: pre-flight complete; NO task created; nothing written to 8788 or the customer profile.

## 1. A1 step definitions (source used in "#v2 A1 customer journey on test copy")
File: `tests/workbench/verify-customer-journey.cjs` (F1b worktree
`C:\Users\Administrator\Documents\D&T\.local\v2-f1b-preview-test-wording`, ref 7976257)
- Step 3, L305–311: `// 2. Saved product task.` … `step("3 saved product task", {versions: 0, task_version: main.version});`
- Step 4, L327–336: `// 3. Start through the ordinary visual chain and wait for the review gate.` POST `/api/tasks/<id>/ordinary-visual-chain` with consent `{approved, account_id, model_id:"qwen-plus", task_version, revision}` → 202, wait for `awaiting_layout_review`, versions 0 → `step("4 ordinary visual chain drafted via model tool calls; waiting for review", …)`
- Step 5, L351–360: `// 4. Confirm and produce.` POST `/layout-review` (all boxes checked) → `token_plan_acceptance.state === "completed"`, 1 version → `step("5 confirmed and produced", …)`
- Step 6, L362–365: `// 5. Download; check task and version binding.` `downloads(taskId, mall)` → `step("6 download matches task and version", …)`
- Step 7, L390–408: `// 6. Cold reopen: kill the server, start a new one on the same profile and port.` → `step("7 cold reopen hash parity", …)` — needs a restart, so it belongs to Slice 3.
- Download list: the files that `downloads(taskId, mall)` fetches (version 1 PSD/PNG and the `mall_main_bundle` package). Exact list still to be quoted from the helper's definition in the next slice.

## 2. Server state
- pid 36084 is listening on 127.0.0.1:8788. Command line: F1b worktree `launch.py`, `--profile …\.local\customer-profiles\bava-tokenplan-new-customer-redesign --port 8788 --foreground-token-plan --customer-model-workspace`.
- F1b ref `refs/heads/fix/v2-f1b-customer-mode-preview-test-wording` = 7976257c707e96a7a29d3b3a36bcde120fc63290 (f4-pr repo).
- `refs/heads/test/v2-a1-task-checks-8788-f1b` = e6d1d29b50620567f7b62b827105b44cbea32954.

## 3. Profile "before": `profile-listing-before.tsv` (3 files; `.app.lock` is held by the server, so its hash reads LOCKED)

## 4. External or paid calls (read before running anything)
- Step 3 (create the saved task): local only.
- Step 4: `server.py:3177–3203` → `customer_models.operation_child("language", account_id, model_id)` then the `OrdinaryVisualChain` runner. Both saved accounts are `bailian / personal-token-plan` with base `https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1` (paid, external). The current model-workspace assignments are `language=null, image=null, video=null`, and Slice 1 showed neither account has a valid key.
  - Expected: a local 409 refusal from `operation_child`, with no outbound call. This has not been run yet.
- Steps 5–6 need step 4 to reach the review gate, so they cannot pass unless a valid key and a language assignment exist. Adding those is a settings and credential change, which is out of scope.
- GETs made this turn: `/api/session`, `/api/model-workspace` and `/api/tasks` (saved as `pre-*.json`, kept local and not to be committed because `pre-session.json` is 131 KB of customer session data).
