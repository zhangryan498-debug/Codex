# D&T experience log

This append-only log records verified, adopted fixes under the [Option 4+ improvement SOP](docs/rules/option4-plus-improvement-sop.md). Append one entry per adopted fix. Preserve previous entries. Link corrections and rollbacks to the earlier id in the lesson. Keep secrets and personal data out of evidence.

## Entry schema

Use these seven required fields in order. Replace placeholders with verified values. Select one component from c1..c8 and one tier.

```yaml
id: <unique stable identifier>
date: <YYYY-MM-DD in Mountain time>
component: <c1|c2|c3|c4|c5|c6|c7|c8>
tier: <Tier 1|Tier 2>
cue: <observable failure and triggering conditions>
lesson: <adopted correction and how to verify it>
evidence: <commit or PR head SHA, verdict file hash, or receipt path>
```

## Entries

```yaml
id: opt4-2026-12-20-c4-pre-seal-checklist
date: 2026-12-20
component: c4
tier: Tier 1
cue: Read-only cards and notes reached review with copied ranges, wrong stage and schema claims, incorrect token mappings, stale verdicts, inconsistent counts and PowerShell 5.1 commands that dropped empty arguments and printed System.Object[].
lesson: Apply docs/rules/pre-seal-evidence-checklist.md before sealing. Resolve claims against pinned originals, recompute unique IDs and totals, test snippets with synthetic inputs, refresh round status and verify the final bytes and manifest.
evidence: |
  work/2026-12-20/gap-b15-art-b13-accepted-pin-addendum/role2-verdict.md SHA-256 C7EAF7D8E588E2DA7EEDBF09E3DFC961512158DB36D0322C252DD8DD1D2E4108
  work/2026-12-20/gap-b15-art-launch-card/role2-verdict.md SHA-256 DF83086C0A09B833119B5DB32610A58D0BDE795F9E252512592E3D818F48B657
  work/2026-12-20/gap-b15-art-parity-triage-card/role2-verdict.md SHA-256 8714DFC473896A2CCB354472E111022981230ACD34F674762B3E52D680271EC0
  work/2026-12-20/gap-b15-fe-parity-triage-runbook/role2-verdict.md SHA-256 0937E2187AF6CF863362AC5AAE5A2452F8B459277656EBE76E2BB67DD7F65889
  work/2026-12-20/gap-option4-plus-failure-catalog-delta/role1-verdict.md SHA-256 F88076296F6A90B77F44292FE6FF4FF20D0FB2F1A09A3E2DE86D01B0EDAEB345
```

```yaml
id: opt4-2026-12-25-c3-scoped-memory-recall
date: 2026-12-25
component: c3
tier: Tier 1
cue: A retired decision can resurface in a handoff when a successor is missed or room fallback is attempted after retirement.
lesson: Use current scoped search and a fresh lookup receipt. Keep retired records in owner audit only. Replay the retired-head and bilingual retrieval tests in both normal and optimized Python before adoption.
evidence: a59d3a6ce4ba5bf68dcdad5537a332984712a534 tests/test_dt_memory_governance_p1.py test_retired_head_never_falls_back
```
