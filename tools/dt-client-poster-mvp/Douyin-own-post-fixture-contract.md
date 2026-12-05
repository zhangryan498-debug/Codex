# Douyin own-post review fixture HTTP contract

This contract applies to Phase 1 synthetic data. Start the existing workbench server on a disposable loopback origin.

~~~powershell
& $python -B tools/dt-client-poster-mvp/server.py --project . --engine tools/dt-client-poster-mvp --profile <new-local-folder-named-ab-test-douyin-own-post-*> --port 0 --douyin-own-post-fixture
~~~

Use the printed origin. The explicit fixture flag and resolved profile basename beginning with ab-test-douyin-own-post- are both required. Port 0 is mandatory. Model settings, model/agent combinations, and browser autostart are rejected in this fixture mode. The normal launcher defaults are unchanged. The fixture POST surface is limited to the role create endpoint and the task routes below. No runtime scenario parameter or command passthrough exists.

## Discovery and history

- GET /api/session advertises douyin_own_post only in eligible mode. Its value is {"enabled":true,"mode":"fixture","tool_id":"douyin-own-post-review","site":"CN","account_ref":"fixture-51fb8743","profile_ref":"<64 lowercase hex>"}.
- POST /api/tasks/role with {"tool_id":"douyin-own-post-review","site":"CN","request_id":"<32 lowercase hex>","input":{"account_ref":"<discovered account_ref>"}} returns 202 {"task":<existing role task view>}. Reuse the create request ID across retries. The task has kind role_tool, status ready, and source keys tool_id, account_ref and profile_ref. Use GET /api/tasks and GET /api/tasks/{id} for history. Use the dedicated route for review data.
- All POSTs require Content-Type application/json and X-DT-Local: 1. JSON objects must match the listed keys. Their wire length is 2–8192 bytes. The Host must equal the printed loopback address. When sent, Origin must equal that origin. Responses use Cache-Control: no-store. The browser should keep its current notes in memory until a draft save is acknowledged.

## Task routes

Paths below append to /api/tasks/{id}/own-post. The ID is 32 lowercase hex.
An unknown suffix returns 404 not_found for GET or POST. A supported path with the wrong GET or POST method returns 405 method_not_allowed.
The fixture gate also returns 404 not_found for POST /api/tasks/poster. The HTTP handler reads a complete, correctly framed body within the 8192-byte cap and a two-second total body read deadline. Route and method rejection precede JSON decoding and action dispatch. Accepted routes return 400 invalid_payload for an incomplete or invalid frame when request headers otherwise meet the local JSON requirements.

| Method and suffix | Request and response |
| --- | --- |
| GET with no suffix | 200 {"task_id","account_ref","profile_ref","draft","latest_receipt","stale","authorization","operation","qr_state","manual_fallback"}. Authorization is required or authorized. Draft is {"revision":integer,"notes":string} starting at revision 0. Latest receipt and operation may be null. Operation is running, completed (with receipt), or failed (with error_code). Each operation includes operation_id. QR state is null, pending, expired, cancelled or completed. |
| POST /draft | {"revision":nonnegative integer,"notes":string} with at most 4096 UTF-8 bytes of notes. Returns 200 with the acknowledged draft and increments its revision on change. An identical retry returns the acknowledged revision. A stale divergent revision returns 409 draft_conflict. |
| POST /qr-begin | {} returns 202 {"state":"pending","qr_session":"<opaque>","expires_in_seconds":30,"retry_after_seconds":1,"qr_image_path":"<relative URL>"}. Keep the QR session token in the active view's memory and omit it from history, logs, query strings, exports and receipt data. |
| GET /qr-image | Send X-DT-Own-Post-Session with the token; fetch the response as a blob and use a local object URL. Returns 200 image/png. The synthetic one-pixel placeholder carries no login data. Revoke the object URL on leaving the view or QR invalidation. Invalid token or binding returns 404 qr_unavailable. Expiry returns 410 qr_expired if observed before timer cleanup, then 404 qr_unavailable. The task summary reports expired until restart or a new QR. |
| POST /qr-complete | Send the same header and {"owner_confirmed":boolean}. Returns 202 {"state":"pending","retry_after_seconds":1} while waiting for confirmation or the retry interval. Returns 200 {"state":"completed"} after validated synthetic completion. A terminal error leaves authorization required, sets qr_state to cancelled and invalidates the token and image. Restart QR with /qr-begin. |
| POST /qr-cancel | Same header and {} return 200 {"state":"cancelled"}. Completion, cancellation, expiry and restart invalidate the token and image. Restart clears synthetic authorization. |
| POST /refresh | {"request_id":"<32 lowercase hex>"} returns 200 {"state":"completed","operation_id":"<id>","receipt":<receipt>} or 202 {"state":"running","operation_id":"<first id>"} for an overlapping click on the same task. Poll the task summary for that ID. In-process request deduplication retains up to 256 entries and 64 concurrent aliases. A new deliberate retry uses a new request ID. A different task sharing the account receives 409 account_busy while a read is in flight. GETs and draft saves do not launch a read. |
| POST /evidence | {"profile_ref":"<discovered ref>","account_ref":"<bound account>","revision":integer,"snapshot_sha256":"<64 lowercase hex>"} returns 200 {"snapshot":<snapshot>,"receipt":<receipt>}. Use the pin from a receipt and the task ID from its binding. Pin and stored packet are verified before returning data. Previous good revisions are available after restart. |
| POST /handoff | The same pin returns 200 {"role":"douyin-video-director","state":"prepared","receipt":<receipt>,"manual_fallback":<fallback>}. This prepares local metadata for the director to retrieve the same evidence. It does not dispatch or publish. |

## Evidence and failures

The snapshot contains state (success, empty or partial), binding, site (CN/Douyin), simulated (true), captured_at, cli_version, window ({start,end}), and posts. Dates are ISO 8601 UTC. The binding contains profile_ref, account_ref, task_id and revision. Posts have a string post_id, published_at, and a fields object keyed by views, likes, comments and shares. Each field has value (integer or null), status (verified or unavailable), reason (null or not_provided), source (douyin-open-cli) and source_path (metrics.<field>). A verified numeric zero remains zero. Matching duplicate IDs collapse. Conflicting duplicates fail closed.

The receipt includes the same binding, site, simulated flag, captured_at, cli_version and window; source (douyin-open-cli), snapshot_sha256, reviewer_disposition (pending_review) and posts with exact post_id and field status, reason, source and source_path. The snapshot digest uses compact sorted-key UTF-8 JSON with literal Unicode. Receipts and snapshots are written together atomically. Draft text has separate revisions and is excluded from both evidence objects.

Route errors return {"error":{"code":"<code>","message":"<localized text>"},"manual_fallback":<fallback>}. Shared handler errors may omit manual_fallback. The fallback is {"source":"creator-center-manual","label":"抖音创作者中心","url":"https://creator.douyin.com/","automatic":false}. Display it as an operator-initiated choice. No fixture route opens the URL or reads Creator Center data. Keep previous evidence visible with its capture time and stale flag after a failed read or restart.

| HTTP | Codes |
| --- | --- |
| 400 | invalid_own_post_request, invalid_payload, invalid_role_tool (when the feature is off) |
| 403 | invalid_host, invalid_origin, invalid_request, authorization_required, authorization_revoked, account_mismatch |
| 404 | not_found, missing_task, qr_unavailable |
| 405 | method_not_allowed |
| 409 | account_busy, qr_active, already_authorized, evidence_mismatch, draft_conflict |
| 410 | qr_expired |
| 429 | rate_limited; honor error.retry_after_seconds before a new refresh |
| 500 | evidence_save_failed, internal_error |
| 502 | malformed_output, version_drift, unexpected_diagnostic |
| 504 | fixture_timeout |

## Verification

Run tools/dt-client-poster-mvp/tests/verify_douyin_own_post.py with the workbench Python runtime and -B. Its eleven HTTP test methods cover the §5 backend matrix.

| Test | §5 coverage |
| --- | --- |
| test_gate_allowlist_audit | Default-closed discovery and role creation, isolated routes, bounded input, origin guard, live/write refusal, no process or external target reached |
| test_create_rejects_invalid_tool_before_deduplication_or_persistence | Wrong tool IDs rejected for new and replayed requests with no task changes |
| test_route_suffix_and_method_errors | Unknown suffixes and wrong methods distinguished on an existing fixture task |
| test_rejected_post_bodies_over_http | Complete split-body 404 and 405 JSON responses, including invalid JSON at the wire cap, with task files and command counters unchanged |
| test_bad_post_framing_leaves_fixture_responsive | Invalid and oversized lengths, incomplete bodies, route precedence, and successful summary GET and draft POST controls |
| test_qr_begin_rejects_mismatched_result | Unexpected begin result leaves no QR session, timer, image or authorization |
| test_success_notice_empty_partial_and_ids | Success, empty account, partial fields versus zero, duplicate and conflicting IDs, benign stderr notice, raw output exclusion |
| test_single_flight | Duplicate task IDs and refresh clicks, cross-task account isolation and one executor call |
| test_auth_identity_timeout_rate_schema_and_retention | Missing/mismatched/revoked identity, timeout, malformed stdout, unknown stderr, version drift, rate-limit retry and last good retention |
| test_qr_lifecycle | Boolean confirmation and retry timing, expired, cancelled and completed QR, PNG validity, session/task binding, no-store, restart cleanup and fail-closed completion |
| test_restart_binding_tamper_draft_and_director | Draft revision and UTF-8 byte validation, deduplication and conflicts, history and restart retention, exact task/profile/account/revision/digest, tamper refusal, director handoff and manual fallback metadata |

Frontend view switches, keyboard, screen-reader, screen widths, reduced motion and theme checks belong to the separate frontend and integration slices.
