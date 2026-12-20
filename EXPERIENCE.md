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
