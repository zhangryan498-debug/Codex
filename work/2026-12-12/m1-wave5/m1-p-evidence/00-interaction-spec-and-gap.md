# M1-P — Draft preview & revision history: interaction spec and gap (re-pinned r2)

- Owner: Frontend Lead. Track A (review R2 -> R1 -> R2 on the code PR; this doc needs no verdict).
- Plan of record: `work/2026-12-12/product-aligned-plan/final-plan-r1.md` (SHA-256 `EDF076CFACDA074534313299EFE9DC1CBFE91642A84DA96F610867FE91D2151E`), row M1-P, line 126.
- Base: dt-project `a2a95b6b9d37caec9dc7673fc3aa4caec519cbe1` (PR #112, M1-L2 merged). Branch `feat/m1-p-draft-preview-history` (worktree `C:\Users\Administrator\Documents\DT-wt-m1p`).
- **Active contract (pinned):** `work/2026-12-12/m1-reviews/m1p-draft-route-decision-agreed.md` SHA-256 `AA4B967DD9DE294B1B325DB92FB34B1923E9FE5CF45B1D952D2CE36C22DC2EF4`, **as amended by** `work/2026-12-12/m1-reviews/m1l2-line263-amendment-agreed.md` SHA-256 `6F8714929AFFF21C43C1B3424C87DA6FC90C1B71AF0EB3B3B567E96C2B756C6B`. Where this spec and the contract differ, the contract wins.
- Supersedes: r1 of this file (SHA-256 `586BCC9E7EAA493ABF150B5AB3119462F951C227D41F18C3C62018695707DB14`). Changes in r2 are the amendment §6.1 deltas: header re-pin, §2 visibility, §3 field alignment + `data-m1p-verified` + POST 500 rule, §5 token + high-water mark, §6 conditional focus, §10 CDP Fetch interception, §11 nested error envelope, r1 §11 item 11 removed (delays now come from client-side CDP Fetch interception only).
- DT-ACC-r1: nothing in this flow or its verifier needs Ryan at a device, a re-confirmation, an exact phrase or a time window.

## 1. Gap (closed by M1-L2)

r1 found that `SellerDraftStore` had no HTTP route (G1), `/api/m1/decision` carried no seller title or supported dimensions (G2), and drafts exist only for a current `prepare` decision (G4). M1-L2 (PR #112, merged at `a2a95b6b`) added `GET`/`POST /api/m1/draft` per the active contract. M1-P calls that route as merged and changes no server code.

## 2. Placement

- Inside the M1-C panel (`m1ChoicePanel`, `web/app.js`), sub-section `section.m1p-draft` below "决定记录".
- Visibility: rendered whenever `view.current?.actor_choice === "prepare"` **or** `draftView.drafts.length > 0` (contract §6.2), so the Pass-1 `historical` card stays visible on Pass-2 `ELIMINATE_RED_LINE` (`actor_choice: null`) and on a rev-2 `defer`. It also stays visible while a request it started is in flight or while it shows an error.
- One action button: **「准备本地草稿」** (`button.m1p-prepare`, type=button). It is the only control that creates a draft. No publish, listing, purchase, upload or reuse control exists (0 live controls).
- Copy follows the M1-C language (Chinese UI, `unknown` kept literal).

## 3. States

`section.m1p-draft[data-m1p-state]` and `section.m1p-draft[data-m1p-verified]` (`"false" | "pending" | "true"`) are the single source of truth; the verifier reads them. Fields come from contract §5.1–§5.2: view `state`, `can_prepare`, `can_reuse`, `blocked_reason`, `current_draft`, `drafts`, `revision_history`, `current_decision_id`, `current_decision_revision`; flat `DraftEntry` fields `title`, `dimensions_cm`, `dimensions_unit`, `seller_source_sha256`, `decision_revision`, `draft_task_id`, `draft_state`, `reuse_allowed`, `seller_identity.sku_id` / `sku_revision`.

| State | Entered when | Visible | Button | Accessible name of section |
|---|---|---|---|---|
| `loading` | Decision or draft read in progress, nothing verified yet. | previous content stays | disabled | `本地草稿：读取中：商品 <loop_product_id>` |
| `idle` | Verified GET with `state: "READY_TO_PREPARE"`, `can_prepare: true`. | Hint "当前决定还没有本地草稿。"; earlier `historical` cards stay listed. | enabled | `本地草稿：待准备：…` |
| `preparing` | User activates the button; POST in flight. | `role=status` "正在准备本地草稿…"; previous content stays. | disabled + `aria-disabled=true`; `aria-busy=true` on section | `本地草稿：准备中：…` |
| `shown` | Verified GET with `current_draft` (`LOCAL_SYNTHETIC_DRAFT`, `CURRENT`). | Title, three dimensions, source line, revision line. | disabled (`can_prepare: false`) | `本地草稿：当前：…` |
| `historical` | Verified GET with `current_draft: null`, not `READY_TO_PREPARE`, and at least one `HISTORICAL` draft. | Pass-1 card with visible badge **「historical · 已失效」**, struck card heading, line "第 1 版决定的草稿，已被第 2 版取代，不能复用。", plus the blocked reason. | disabled; no reuse/copy control | `本地草稿：historical：…` |
| `blocked` | Verified GET with `can_prepare: false`, no current draft and no historical draft. | Reason text from `blocked_reason` (closed set `NO_DECISION`, `RENEWAL_PENDING`, `ELIMINATE_RED_LINE`, `DRAFT_BLOCKED_INELIGIBLE_DECISION`, `DRAFT_BLOCKED_MISSING_TERM_EVIDENCE`) as code + Chinese line, not styled as an error. | disabled | `本地草稿：已阻止：…` |
| `error` | Still-current POST failure (any status, incl. `500`), or a failed read during reconciliation. | `role=alert` (`tabIndex=-1`) with the safe server `error.message`; while unverified, no current card; earlier `historical` cards shown as "未核实 · historical · 已失效" (`data-m1p-locked="true"`). | disabled | `本地草稿：出错：…` |

Rules:
- Supported dimensions are rendered only from `DraftEntry.dimensions_cm` with `dimensions_unit`, as a `dl` with three `dt/dd` rows (长 / 宽 / 高); if `null`, "尺寸：unknown". Never derived from `description`, screening `dimensions`, competitor data or the near-match.
- Title is rendered only from `DraftEntry.title` (seller `title_terms`). No client-side rewriting; long text wraps (`overflow-wrap:anywhere`), full text stays in the DOM.
- Each card has a source line: short `seller_source_sha256` hashes, `decision_revision`, `draft_task_id`, `seller_identity.sku_id` and `sku_revision`.
- **POST `500` (amendment §2.3):** on a still-current `POST /api/m1/draft` `500`, set `data-m1p-verified="false"`, disable preparation and reuse, show no POST-success notice ("已准备…") and no unverified current card, keep prior verified `historical` cards visibly unverified/locked, show `role="alert"` with the safe message (e.g. "本机程序未完成请求。") **without claiming that nothing was saved**, and **reconcile once automatically**: `GET /api/m1/decision` (through the M1-C panel `load()`) then `GET /api/m1/draft`, fenced as §5, with zero automatic POST. Only a fresh, matching, verified GET sets `data-m1p-verified="true"` and the state above; the failure notice stays in the alert with "已重新读取最新记录，以下为核实后的状态。". If reconciliation fails (network / `5xx` / `422`), stay `error` + `data-m1p-verified="false"`, keep actions disabled, keep the alert, and show **「重新读取」** (`button.m1p-reload`, ≥ 44×44 CSS px, keyboard reachable). The same single reconciliation is used for `409` (contract §6.2) and other POST failures.

## 4. Revision history and Pass-2 invalidation

- Draft cards come from `drafts`, newest first (server order). A separate list renders `revision_history` (newest first): "第 N 版 · 准备/暂缓/系统停止 · 草稿：当前 / historical · 已失效 / 无".
- When revision 2 exists, the Pass-1 card is `historical`, `data-reuse-allowed="false"`, and the button state is computed from revision 2 only (`can_prepare` of the current view).
- The UI never infers historical status client-side alone. Defence in depth: a view whose `current_draft` or any `CURRENT` draft has a `decision_revision` other than `current_decision_revision` is never shown; it triggers the single reconciliation, then `error` "草稿与当前决定版本不一致".

## 5. Stale / delayed responses (Pass-1 race)

- Every request carries a client token `{epoch, loop_product_id, screening, decision_id, decision_revision}` captured at send time from the verified M1-C view.
- The epoch is bumped whenever M1-C starts a decision read (selection change, reopen, reload, renewal, M1-C decision save readback) and when a verified M1-C view arrives.
- On response (200 **or** error, including `500`): apply only if the token is still current (same epoch, same `loop_product_id`, `decision_id`, `decision_revision` as the authoritative M1-C view), the body's `screening` / `loop_product_id` / `current_decision_id` / `current_decision_revision` match the token, and `current_decision_revision` is not below the per-case revision high-water mark. Otherwise the response is dropped silently: no state change, no button change, no recovery started, no focus move, no announcement, alert untouched; `section.dataset.m1pDropped` increments (test hook).
- A delayed Pass-1 POST/GET therefore cannot re-enable 「准备本地草稿」, cannot replace the revision-2 card, and cannot clear the `historical` badge or an active error.
- A POST `200` is never rendered directly; one fenced read-only GET rebuilds the verified view.
- Panel reopen/reload re-reads GET; it does not reuse in-memory drafts.

## 6. Preservation of errors, input and focus

- Error: the alert stays until the next successful apply for a current token or the user activates 「重新读取」; a dropped stale response never clears it.
- Input: the M1-C reason textarea and choice radios are not touched by any draft response; the M1-C local draft key (`m1c-draft:<loop_product_id>`) is not read or written by M1-P.
- Focus on error: if focus is inside M1-C controls, it stays there (the alert announces without interrupting); if focus is inside `section.m1p-draft` (e.g. the now-disabled button) or lost to `body`, focus moves to `role="alert"` (`tabIndex=-1`).
- Focus on success: on starting the POST, focus moves from the button to the section heading (`h4`, `tabIndex=-1`) so it never drops to `body`; after success it returns to the button if still enabled, else to the current card heading (`h5.m1p-card-title`, `tabIndex=-1`). Stale drops never move focus.
- No success feedback on failure (no "已准备本地草稿。", no unverified card).

## 7. Keyboard flow — 1366×768

Tab order within the panel: M1-C controls -> 「准备本地草稿」 -> 「重新读取」 (when shown). Card and section headings take focus only programmatically. Enter/Space activate the button. Visible focus ring (`:focus-visible`, ≥ 3:1 contrast). No keyboard trap; Shift+Tab returns to M1-C controls.

## 8. Touch flow — 390×844

- Button min target 44×44 CSS px; dimensions `dl` stacks to one column below 480px; cards are 100% wide with `min-width:0`; long titles wrap.
- 0px horizontal overflow: `document.scrollingElement.scrollWidth - clientWidth === 0` and no `.m1p-draft *` with right edge > viewport.
- Tap via CDP `Input.dispatchTouchEvent` (same as M1-C verifier).

## 9. Light / Dark and reduced motion

- Colours only from existing workspace tokens (no new hex values); the `historical` badge uses the existing warning bg/border token pair and text, never colour alone. Text contrast ≥ 4.5:1 in both schemes.
- `preparing` uses a transition only under `@media (prefers-reduced-motion: no-preference)`; with `reduce`, changes are instant and no transition/animation duration > 0 on `.m1p-draft *`.

## 10. Acceptance mapping (plan line 126 -> spec -> verifier check)

Delayed and failing responses are produced by **CDP Fetch interception** (`Fetch.enable` with a `/api/m1/draft` pattern, pause, then fulfil or fail the request) inside `tests/workbench/verify-m1p-draft-preview.cjs`. The server is used exactly as merged; no server-side test switch exists or is needed.

| Plan item (verbatim fragment) | Spec | Verifier check (`tests/workbench/verify-m1p-draft-preview.cjs`, slice 2) |
|---|---|---|
| "Isolated QA run exits 0" | §12 | Disposable profile dir, free port != 8788 (assert), Python harness with injected clock; exit code 0 only if all checks pass |
| "0 outbound requests" | §12 | Egress audit as M1-C: every request host is 127.0.0.1:<port>; other = 0 |
| "1366×768 keyboard" | §7 | Keyboard-only: Tab to button, Enter, assert state `shown`, focus target |
| "390×844 touch" | §8 | Touch-only via CDP touch events |
| "Light & Dark" | §9 | Both `prefers-color-scheme` emulations; contrast on title, badge |
| "prefers-reduced-motion" | §9 | Emulate `reduce`; computed transition/animation durations = 0 |
| "0px overflow" | §8 | scrollWidth + element right-edge check, every viewport/theme |
| "one action renders supported seller title and dimensions" | §2, §3 `shown` | Exactly one `.m1p-prepare`; after one activation, title === fixture seller title, three dims === fixture `dimensions_cm`; competitor/near-match strings absent |
| "revision 2 marks Pass-1 draft historical" | §4 | Save rev 2 via M1-C; Pass-1 card has `historical` text + `data-draft-state="HISTORICAL"` |
| "and disables reuse" | §3, §4 | No reuse control; `data-reuse-allowed="false"`; button disabled; server `reuse_allowed: false` |
| "a delayed Pass-1 response cannot re-enable preparation" | §5 | Fetch-intercept and hold the Pass-1 POST, save rev 2, release; button unchanged, `m1pDropped` +1 |
| "or overwrite revision-2 state" | §5 | Same run: section state/text after release equals snapshot before release |
| POST 500 (a) | §3 | Current POST `500` after real publish -> single auto-reconcile verifies `shown`; no "已准备" toast, no claim that nothing was saved |
| POST 500 (b) | §3 | Current POST `500` + failed reconciliation GET -> stays `error`, `data-m1p-verified="false"`, actions disabled, alert + `button.m1p-reload` visible |
| POST 500 (c) | §3, §5 | Pass-2 renewal during recovery -> reconciles to `historical`/stopped, never re-enables prepare |
| POST 500 (d) | §5 | Delayed/stale POST `500` -> dropped (`m1pDropped` +1), no recovery, prior state/alert/focus unchanged |
| "errors … preserved" | §6 | Alert present; stale release does not clear it |
| "input … preserved" | §6 | M1-C reason typed before action unchanged after success/error/stale |
| "focus … preserved" | §6 | `document.activeElement` after success, error (both focus origins), stale drop |
| M1-C regression | — | `verify-m1c-choice-panel.cjs` exits 0 on the M1-P head |

All rows run at 1366×768 keyboard and 390×844 touch, Light and Dark, and `prefers-reduced-motion: reduce`.

## 11. Contract facts M1-P relies on (from the active contract; no new requests)

1. `GET /api/m1/draft?screening=<id>` -> view (§5.2); `POST /api/m1/draft` with body `{screening, decision_id}` only (§5.3), idempotent. Loopback, same-origin `POST` with `X-DT-Local: 1`, server clock; the client never sends `now`.
2. `DraftEntry` per contract §5.1 (flat fields listed in §3 above).
3. Errors use the nested envelope `{"error": {"code": "<error_code>", "message": "<safe reason>"}}` for `400`/`403`/`409`/`422`/`500`; the exact `500` body is `{"error":{"code":"internal_error","message":"本机程序未完成请求。"}}`. A `500` gives no guarantee of absence or eligibility; M1-P reconciles via verified GET.

## 12. Isolated QA definition

Disposable Chrome profile (temp dir, deleted after run), unreserved port != 8788 (8788 untouched), injected clock, synthetic fixture only, 0 outbound requests, 0 `gflow` calls, 0 font downloads. Known base failures (verify-workbench `DT_PSD_DEPENDENCY` for `@napi-rs/canvas`; run seller-mapping before customer-mode-surfaces to avoid `__pycache__` residue) are reported as-is, not fixed or hidden; no threshold is lowered.
