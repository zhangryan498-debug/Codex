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
id: opt4-2026-12-20-c7-pre-seal-verifier
date: 2026-12-20
component: c7
tier: Tier 1
cue: Six Role 2 verdict files dated 2026-12-20 by disk mtime after 09:24 MT begin with REJECTED. The CF-4 skill diff plan claimed a pre-seal pass despite blank A4 endpoints 57 and 78 and separator row 80.
lesson: Follow up opt4-2026-12-20-c4-pre-seal-checklist with scripts/verify_pre_seal_evidence.py after writing the candidate seal. Check the reported source and span counts, then compare --emit-quotes against each claim for semantic alignment. The 13 offline tests in scripts/test_verify_pre_seal_evidence.py passed. The rejected CF-4 plan exited 1 and the approved CF-4/CF-5 prelaunch wording matrix r2 exited 0.
evidence: |
  work/2026-12-20/gap-post-b15-art-cf4-skill-diff-and-rollback-plan/role2-verdict.md SHA-256 70EB811E362A6353686F6368D70B02C2571BF9C116C3AF8AEA0CFA027E3CE5CE
  work/2026-12-20/gap-post-b15-art-cf4-cf5-prelaunch-wording-matrix/role2-verdict.md SHA-256 59A51378F9A62AB7BAD89D407128E9F49F9FABE923276C2A01402FBE28299795
  work/2026-12-20/gap-post-b15-art-cf3-loading-prior-and-bc08d50a-fe-be-binding-addendum/role2-verdict.md SHA-256 31831F6725B009E91D6B84362D97ECB143C9B6401B80DA7A2481303E1994B678
  work/2026-12-20/gap-post-b15-art-cf5-rollback-and-quarantine-wording-integrity-spec/role2-verdict.md SHA-256 6D6BEF4333913586C4CBDD0AD57B4A38EB210434F9CC418805D25921E50D2FE7
  work/2026-12-20/gap-post-b15-art-cf3-cf5-offline-wording-lint-and-placeholder-guard-spec-r2/role2-verdict.md SHA-256 4A8808629831AA46353226C1A735B30A4E32E4B1A09F3E4BDFCDCB1D9EC47833
  work/2026-12-20/gap-post-b15-fe-cf3-cf5-offline-smoke-and-regression-verification-matrix/role2-verdict.md SHA-256 5B2ABBB49EC456F606CF5FD30D6AC1B00C1D6A1CE2829B907836FDC6A310ED91
```
