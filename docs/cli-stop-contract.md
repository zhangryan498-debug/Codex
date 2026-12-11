# CLI language operation stop contract

B3 stop implementation and F1 stop integration await Role 2 confirmation. Authority is `framework-baseline-v2.md`, rev 2.1 §2 C1–C3, lines 33–37, SHA-256 `ED0C9858AA162E11F46F61258185B8C8A5A8B0D868619FD1C574766C343FECA1`. All backend citations refer to `tools/dt-client-poster-mvp/` on dt-project at `01035b0`. The frontend wording is quoted from its separate slice.

## Request

`POST /api/tasks/{task_id}/provider-operations/{operation_id}/stop`

Use the poll route's identifiers (32 and 64 lowercase hexadecimal characters respectively). The route belongs beside the matcher and poll handler in `provider_task_routes.py:12` and `provider_task_routes.py:175`, and beside the poll branch in the POST dispatcher in `server.py:3687–3702`. The JSON body has exactly one member with the boolean value shown.

```json
{"approved": true}
```

### Inherited request errors at 01035b0

| Request | HTTP status and error code | Source |
|---|---|---|
| Malformed JSON or a JSON value other than an object | 400 `invalid_payload` | `server.py:3567–3579` |
| Parsed object with a missing, extra or incorrect member, including numeric 1 for approval | 400 `approval_required` before taking the operation lock | Poll validation in `provider_task_routes.py:175–178` |
| Valid task identifier with no accessible task | 404 `missing_task` | `server.py:382`, `server.py:641–647` and `provider_task_routes.py:168–173` |
| Existing task with no matching operation bound to it | 404 `missing_operation` | `provider_task_routes.py:168–173` |
| GET on the matched stop path once the matcher includes stop | 405 `method_not_allowed` | `server.py:3618–3626` |

An unmatched API path uses the dispatcher's 404 `not_found` (`server.py:3674`, `server.py:3775`). All entries assume the existing request-origin and local-request checks pass where applicable.

## HTTP 200

Return the terminal operation's `public(record)` directly as the JSON body. The stop branch must send its own 200 before the dispatcher's shared 202 response. For an already terminal CLI language operation, return its existing public record. For an active one, signal its registered handle and return the winning terminal record, including a successful result if success committed first.

`provider_task_routes.py:102–122` defines the shape. Its common fields are `id`, `purpose`, `state`, `account_id`, `model_id`, `task_version`, `revision`, `job_id`, `error` and `fixture`. Preserve all fields emitted by that serializer, including `sha256`, `output_href` and `preview` for a successfully completed language operation.

Under `self.gate`, validate the task and operation binding. Serialize stop with the success commit. Reap the process tree and finish cleanup outside locks needed by the worker. Concurrent or repeated stops share the winning record and release the operation gate once. An inactive nonterminal operation cannot cancel another worker.

## HTTP 409

Classify the bound operation from its persisted C2 CLI discriminator and its language purpose. Disconnecting the current account leaves an existing CLI language receipt eligible for the same terminal response on repeat stop. For a bound non-CLI or non-language operation, leave the record intact and return the error envelope used by `server.py:3581–3586`.

```json
{"error":{"code":"not_cli_language_operation","message":"只有本地命令行订阅的文案任务可以在这里停止，该任务记录保持不变。"}}
```

The message matches `requestErrors.not_cli_language_operation` in `web/cli-subscription-strings.js` on `feat/cli-sub-f-slice1` at `cfcb914` exactly.

## Resolved CLI record & recovery rules

For every CLI language operation (identified by C2's persisted CLI discriminator), `public(record)` in `start`, `summary` and `stop` (HTTP 200) adds exactly one extra field to the `provider_task_routes.py:102–122` serializer: boolean `submission_may_have_started` (`true` if C2's pre-stdin flag was persisted before the first stdin write, `false` otherwise). Non-CLI records omit `submission_may_have_started`, and `public(record)` emits no separate `message` or `submission_notice` fields. F1 renders `DTCliSubscriptionStrings.storedReasonText(record.error)` and shows `DTCliSubscriptionStrings.notices.submission_may_have_started` iff `record.state === 'failed' && record.submission_may_have_started === true`.

At `launch()` under `self.gate`, register `ident` in `self.active` together with a per-operation cancellation token and completion event retained until the worker's `finally: with self.gate:` runs after terminal DB commit and process-tree cleanup; a missing subprocess handle alone never marks an operation inactive. While `ident in self.active`, `stop` signals that token under `self.gate`, waits outside `self.gate` for worker completion, and returns the winning terminal `public(record)` with HTTP 200. Startup `recover_cli()` transitions orphaned CLI `submitting` records to `failed`/`cli_interrupted` before accepting requests. After startup, CLI records never use `unknown`/`operation_interrupted`; if `summary` (`public(record)`) or `stop` sees a CLI language record with `state == 'submitting'` and `ident not in self.active` under `self.gate`, both transition only that record via `db.failed(spec, 'cli_interrupted')` without signaling any handle or touching `operation_gate`, and `stop` returns that terminal `public(record)` with HTTP 200.

## Agreement

Backend Lead agreement — APPROVED the closing technical text at SHA-256 2A9537456933F35C6DF64110D04F531AD811716CF58A90E4B6319F9389EC1021 (consultation b13fb3bb-05a7-4771-9cce-159ca001721d).

Role 1 sign-off — APPROVED for the closing design note.
