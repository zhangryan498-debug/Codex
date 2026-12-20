# Option 4+ improvement SOP

## Purpose & Scope

Use scheduled reflection to turn verified D&T failures into small, reviewed improvements. Wen owns triage and scheduling. Protect M3B Waves B13-B15 from interruptions. Defer Option 1 until after M3B closeout. Keep the sandbox runner, new venv, installs and paid API calls out of scope. Budget $0 extra spend. Under DT-ACC-r1, routine Tier 1 loops require zero Ryan action.

## Failure Taxonomy

Classify by the component that needs correction. These signatures are diagnostic examples. Verify each against the cited evidence before assigning work.

| Component and boundary | D&T failure signature | Evidence to inspect | Remediation and verification |
| --- | --- | --- | --- |
| c1 System prompt - Tier 2 | A lead skips independent review because shared department context conflicts with the live role. | Compare the dispatch and verdict trail with the relevant SOUL.md and bots.json soul field, using redacted excerpts. | Wen proposes one wording correction for Ryan's approval. After authorized application, check a sample handoff against the agreed chain. |
| c2 Guardrails - Tier 1 for repo rule docs, Tier 2 for live rules, approval levels and prohibitions | A task brief permits publishing to main under a feature-branch approval. | Compare the approval record, SOUL.md hard prohibitions, AGENTS.md and docs/rules/ with the requested target. | Stop publication. Clarify the repo example and review a negative case for main. Route any live change to Tier 2. |
| c3 Memory - Tier 1 for EXPERIENCE.md | An obsolete gate decision appears in a new M3B brief. | Trace revision and supersession in MEMORY.md, memory/*.md, team-memory.json, EXPERIENCE.md and the D&T Obsidian KB against the decision receipt. | Append a correction with evidence. Use governed memory procedures for live memory and verify that retrieval returns the current decision. |
| c4 Tool guidance - Tier 1 | A CLI invocation guide produces a receipt without the tested head SHA. | Compare operational manuals, templates and the recorded CLI usage with the actual receipt. | Correct the invocation and receipt template together for that failure. Check an offline fixture for the SHA. |
| c5 Subagents / Roles - Tier 1 for non-live repo role templates, configs and dispatch briefs, Tier 2 for live bots.json roles or routing | A TikTok task is dispatched to a Douyin role. | Compare the brief and assignment receipt with `runtime-agents/<role>/agent.md`, `.codex/agents/<role>.toml` and the approved role mapping. | Fix the source mapping, regenerate affected repo config and verify the role prefix. Escalate live routing separately. |
| c6 Skills - Tier 1 for repo .agents/skills/*/SKILL.md, Tier 2 for live private bot skills and personal preference rules | A teardown treats with_goods as a verified product ID. | Compare the playbook step with a saved product-entry fixture and report. | Clarify the repo step and replay the fixture. Confirm that missing identity stays unknown. Seek approval for live edits. |
| c7 Scripts - Tier 1 for deterministic scripts/ and tests/ | A verifier accepts a receipt for a different commit. | Inspect validation output, fixture SHA and expected revision. | Add a mismatched-head test, fix the verifier and run matching and mismatched cases offline. |
| c8 Plugins / Hooks / Automations - governed automation updates, Tier 2 for credentials, external accounts and routing | The zero-token failure monitor wakes Wen twice for one verdict. | Compare scheduled routine runs, incident identifiers, breaker state and redacted hook or MCP server integration receipts. | Deduplicate by change and event, test clean and repeated scans and enforce the breakers below. Use the governed automation process. Escalate credential or external integration account changes. |

## Single-Slice Diff & Review Discipline

1. Wen verifies the failure, identifies one component and tier, and records the evidence, expected outcome and owner. Group duplicates into one failure class.
2. Use one isolated branch and one PR per cycle for one failure class. Defer unrelated findings. Reproduce the cue, make the smallest correction and attach before and after checks with a rollback plan.
3. Require independent Track B review of the current head before any Tier 1 apply. Role 1 reviews backend. Role 2 reviews frontend/art. Changes to the head require fresh review. On REJECTED, record the outcome and return specific corrections to the owner.
4. After application, verify the outcome against the original cue. Record the merge or authorized change receipt and any rollback. Update the breaker before scheduling another cycle.

## Mandatory EXPERIENCE.md Capture

Every adopted fix must append a structured cue / lesson / evidence entry to [EXPERIENCE.md](../../EXPERIENCE.md). Include the entry in the Tier 1 fix PR so it lands on adoption. Cite stable test or verdict evidence available before merge. For an authorized Tier 2 fix, capture its verified receipt through a reviewed repo update. Preserve history by appending a linked correction if a lesson is superseded or rolled back.

## Zero-Token Failure Monitor Contract

Run a local scheduled scan 1-2 times/day. Read `work/option4-plus-breaker.json` first. If paused, suppress dispatch. If state is unreadable, halt improvements for review. Scan on-disk REJECTED verdicts under `work/` and incident logs. Ignore quoted examples and already processed events. Match distinct incidents by component and failure signature.

Return nothing on clean scans or isolated non-actionable findings (zero model tokens, $0). Wake only Wen for a repeat across distinct incidents or an actionable failure with evidence and a concrete next step. Include the signature, revision, evidence path and proposed owner. Exclude secrets. A wake authorizes triage only.

## Two-Tier Application Policy

- **Tier 1** covers repo assets such as .agents/skills, manuals, templates, repo rule docs, non-live role configs, validation scripts and EXPERIENCE.md. After the category reviewer records APPROVED on the current head and merge checks pass, automatically apply via merge commit to dt-project. Verify the resulting revision.
- **Tier 2** always requires Ryan's explicit human approval before application. Never apply unattended. This includes live bot standing instructions, personal preference rules, live skill edits, main, credentials, routing, external accounts and destructive operations. Wen records the scope and approval evidence. Honor valid relayed approval without asking Ryan to repeat it. Hold the affected action until authorized.

## Hard Circuit Breakers

- Limit improvements to 1-2 loops per day across the project, with a hard maximum of two. Skip empty cycles. Defer excess work.
- Keep the 30 tool calls / 15 minutes turn caps. At either limit, persist progress and report the next slice.
- Count each rejected or rolled-back Option 4+ change once. A verified successful change resets the streak. Clean scans and duplicate verdicts leave it unchanged.
- After two consecutive failures, immediately persist the following state in `work/option4-plus-breaker.json` and auto-pause the monitor automation. Verify the pause. Block further loops until Wen explicitly reviews the failure receipts, records the recovery decision and resumes the monitor under the applicable governance rules. Verify both the cleared pause state and the schedule before dispatch.

```json
{"consecutive_failures": 2, "paused": true}
```
