# A1 task checks on 8788 (F1b) - Slice 3: restart 8788 and reopen

Requested by Framework Builder & Reviewer (Role 2); the restart was approved by Ryan (Decision 2 = b, restart allowed). Parent commit: `d2ce468b77f3bbe59c6e82c1693af3538101b331`.

## Result

| Check | Expected | Observed | Result |
|---|---|---|---|
| Old listener confirmed before stop | pid 36084 (shim 33956), `--port 8788`, profile `bava-tokenplan-new-customer-redesign` | pid 36084, parent 33956; both command lines contain `--port 8788` and that profile | PASS |
| Port free after stop | not listening | not listening; 36084 and 33956 both gone | PASS |
| New pid | != 36084 | **21056** (shim **27196**) | PASS |
| Port 8788 listening | 127.0.0.1:8788 | 127.0.0.1:8788, pid 21056 | PASS |
| GET /api/session | 200, profile bava-tokenplan-new-customer-redesign, customer on, preview off | 200, `profile`=bava-tokenplan-new-customer-redesign, `model_workspace_customer`=true, `model_workspace_preview`=false | PASS |
| GET /api/tasks | count 1, same id | count 1, id 025ca10a3ce8417d9bb6944a20fbbd67 | PASS |
| Task fields | same as before | all 12 fields equal (table below) | PASS |
| Reopen in browser | task opens | 任务记录 lists "Desk display stand QA / 商品任务 / 抖音中国 / 待提炼 / 2026/12/2 22:36"; 查看 opens 商品任务 "Desk display stand QA · 待提炼" at step 2 加材料 (`a1-slice-3-task-reopened.png`) | PASS |
| Profile diff | product.png and task.json same size and SHA-256 | no differences across all 5 entries | PASS |
| Download hashes (A1 step 7, verify-customer-journey.cjs:390-408) | - | the task has 0 versions, so there are no outputs or downloads to compare | **BLOCKED - not run** (same reason as steps 4-6) |

Step 4 was not attempted. No task was created or deleted, no key was entered, and no model or setting was changed.

## Exact start command (run unchanged)

```powershell
Start-Process -FilePath "C:\Users\Administrator\Documents\D&T\.local\window-only-release\.venv\Scripts\python.exe" -WorkingDirectory "C:\Users\Administrator\Documents\D&T\.local\v2-f1b-preview-test-wording" -WindowStyle Hidden -ArgumentList '-B','-X','utf8','"C:\Users\Administrator\Documents\D&T\.local\v2-f1b-preview-test-wording\tools\dt-client-poster-mvp\launch.py"','--project','"C:\Users\Administrator\Documents\D&T\.local\v2-f1b-preview-test-wording"','--engine','"C:\Users\Administrator\Documents\D&T\.local\window-only-release\tools\psd-engine\engine.cjs"','--node','"C:\Program Files\nodejs\node.exe"','--profile','"C:\Users\Administrator\Documents\D&T\.local\customer-profiles\bava-tokenplan-new-customer-redesign"','--port','8788','--foreground-token-plan','--customer-model-workspace'
```

This command has no stdout or stderr redirection, so the restart wrote nothing new to `work\8788-f1b\`. The server came up on the first try, so no retry was needed.

## Before / after field comparison

Values are taken from the raw read-backs with regular expressions, then the "after" values are checked again with a clean UTF-8 JSON parse. Full rows are in `field-readbacks.json`, which holds only these fields: no session or task bodies.

| Field | Before | After | Equal |
|---|---|---|---|
| session.profile | bava-tokenplan-new-customer-redesign | same | yes |
| session.model_workspace_customer | true | true | yes |
| session.model_workspace_preview | false | false | yes |
| tasks.count | 1 | 1 | yes |
| task.id | 025ca10a3ce8417d9bb6944a20fbbd67 | same | yes |
| task.status | awaiting_selling_points | same | yes |
| task.versions length | 0 | 0 | yes |
| detail.ready | true | true | yes |
| can_start | true | true | yes |
| binding version | 1 | 1 | yes |
| binding revision | afe78cd3ecfc70f8245c4f90289941a9e62c236ed807fc8d2da5c03a77cb0d54 | same | yes |

Cross-check against the clean JSON parse: all after values agree.

## Profile diff

`profile-listing-before.tsv` and `profile-listing-after.tsv` (path, size, LastWriteTimeUtc, SHA-256) are identical:
- `tasks\025ca...\product.png`: 304 B, `6cb51db0...a2cb`, unchanged
- `tasks\025ca...\task.json`: 2144 B, `8ce5f5b1...a9ef`, unchanged
- `provider-model-assignment.json`, `provider-task-operations\provider_operations.sqlite3`: unchanged
- `.app.lock`: 1 B, LastWriteTimeUtc 2026-11-26T16:29:51.2239321Z, the same before and after. The running server held it locked both times, so its content could not be hashed (`LOCKED-unreadable`).

## Files in this folder

`A1-slice-3.md`, `a1-slice-3-task-reopened.png`, `profile-listing-before.tsv`, `profile-listing-after.tsv`, `profile-listing-diff.txt`, `field-readbacks.json`, `commit_slice3.py` (a copy of the standard-library commit script; it is run beside `commit_evidence.py` from the slice-1 tool).