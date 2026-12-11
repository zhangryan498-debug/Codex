# F5 test failure ledger

## Current baseline at `28760e4a`

Windows full discovery used bundled Python 3.12.14. The base checkout had no project interpreter. For the comparable second pass, the same discovery interpreter ran with a disposable standard-library-only `.venv` available to PowerShell at `.venv/Scripts/python.exe`. The venv was created with `python -m venv --without-pip` from local Python. [Local evidence receipt](../work/2026-12-12/dt-ledger-post-97-98/receipt.md)

```powershell
& $python -B -X utf8 -m unittest discover -s scripts -p 'test_*.py' -v
```

| Discovery runner | Project venv | Tests run | Failures | Errors | Skips | Exit |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Bundled Python | Absent | 648 | 8 | 1 | 0 | 1 |
| Bundled Python | Stdlib-only | 648 | 0 | 1 | 0 | 1 |
| Stdlib venv Python | Stdlib-only | 560 | 14 | 6 | 0 | 1 |

The bundled-Python passes reported zero failure or error IDs outside the [original 12](../work/2026-12-12/dt-ledger-post-97-98/../dt-project-preexisting-triage/triage.md). Direct discovery using venv Python reported 19 additional IDs, including five module-load errors for missing Pillow (`PIL`). The [ID comparison](../work/2026-12-12/dt-ledger-post-97-98/id-comparison.txt) lists every failure and error for all three runs. The direct run documents the limits of a package-free discovery interpreter.

| Original test ID | Status | Result or prerequisite | Evidence |
| --- | --- | --- | --- |
| `test_campaign_price_protocol.PriceProtocolTests.test_known_baseline_contract` | Resolved | [PR #97](https://github.com/zhangryan498-debug/Codex/pull/97) restored the reviewed protocol document. Passes in both comparable runs. | [Base discovery](../work/2026-12-12/dt-ledger-post-97-98/base-discovery.stderr.log#L107) |
| `test_campaign_price_protocol.PriceProtocolTests.test_protocol_trust_and_scope` | Resolved | [PR #97](https://github.com/zhangryan498-debug/Codex/pull/97) restored the reviewed protocol document. Passes in both comparable runs. | [Base discovery](../work/2026-12-12/dt-ledger-post-97-98/base-discovery.stderr.log#L112) |
| `test_local_asr.LocalAsrChecks.test_all_runtime_language_codes` | Environmental | The discovery interpreter must be able to import `faster_whisper.tokenizer` from the locked `faster-whisper==1.2.1`. Every discovery run errors without it. The deployed ASR interpreter passed the targeted test against all 100 codes in the PR #98 verification. | [Base error](../work/2026-12-12/dt-ledger-post-97-98/base-discovery.stderr.log#L657), [ASR evidence](../work/2026-12-12/dt-ledger-post-97-98/../dt-local-asr-test-registry/receipt.md) |
| `test_local_asr.LocalAsrChecks.test_input_hash_and_audio_format` | Resolved | [PR #98](https://github.com/zhangryan498-debug/Codex/pull/98) supplies a controlled language registry for audio validation. Passes in both comparable runs. | [Base discovery](../work/2026-12-12/dt-ledger-post-97-98/base-discovery.stderr.log#L341) |
| `test_campaign_price_intake.IntakeTests.test_validate_only_powershell_price_paths` | Environmental | PowerShell requires the checkout's `.venv/Scripts/python.exe`. A local stdlib-only venv satisfies it. Fails in base and passes with the venv. | [Base failure](../work/2026-12-12/dt-ledger-post-97-98/base-discovery.stderr.log#L668), [ID comparison](../work/2026-12-12/dt-ledger-post-97-98/id-comparison.txt) |
| `test_task_transport.TaskTransportTests.test_original_task_lossless_payloads (length=14)` | Environmental | PowerShell requires the checkout's `.venv/Scripts/python.exe`. A local stdlib-only venv satisfies it. Fails in base and passes with the venv. | [Base failure](../work/2026-12-12/dt-ledger-post-97-98/base-discovery.stderr.log#L773), [ID comparison](../work/2026-12-12/dt-ledger-post-97-98/id-comparison.txt) |
| `test_task_transport.TaskTransportTests.test_original_task_lossless_payloads (length=22)` | Environmental | PowerShell requires the checkout's `.venv/Scripts/python.exe`. A local stdlib-only venv satisfies it. Fails in base and passes with the venv. | [Base failure](../work/2026-12-12/dt-ledger-post-97-98/base-discovery.stderr.log#L746), [ID comparison](../work/2026-12-12/dt-ledger-post-97-98/id-comparison.txt) |
| `test_task_transport.TaskTransportTests.test_original_task_lossless_payloads (length=30)` | Environmental | PowerShell requires the checkout's `.venv/Scripts/python.exe`. A local stdlib-only venv satisfies it. Fails in base and passes with the venv. | [Base failure](../work/2026-12-12/dt-ledger-post-97-98/base-discovery.stderr.log#L800), [ID comparison](../work/2026-12-12/dt-ledger-post-97-98/id-comparison.txt) |
| `test_task_transport.TaskTransportTests.test_original_task_lossless_payloads (length=38)` | Environmental | PowerShell requires the checkout's `.venv/Scripts/python.exe`. A local stdlib-only venv satisfies it. Fails in base and passes with the venv. | [Base failure](../work/2026-12-12/dt-ledger-post-97-98/base-discovery.stderr.log#L719), [ID comparison](../work/2026-12-12/dt-ledger-post-97-98/id-comparison.txt) |
| `test_task_transport.TaskTransportTests.test_original_task_lossless_payloads (length=42)` | Environmental | PowerShell requires the checkout's `.venv/Scripts/python.exe`. A local stdlib-only venv satisfies it. Fails in base and passes with the venv. | [Base failure](../work/2026-12-12/dt-ledger-post-97-98/base-discovery.stderr.log#L692), [ID comparison](../work/2026-12-12/dt-ledger-post-97-98/id-comparison.txt) |
| `test_task_transport.TaskTransportTests.test_original_task_lossless_payloads (length=68000)` | Environmental | PowerShell requires the checkout's `.venv/Scripts/python.exe`. A local stdlib-only venv satisfies it. Fails in base and passes with the venv. | [Base failure](../work/2026-12-12/dt-ledger-post-97-98/base-discovery.stderr.log#L827), [ID comparison](../work/2026-12-12/dt-ledger-post-97-98/id-comparison.txt) |
| `test_task_transport.TaskTransportTests.test_taskfile_lossless_relative` | Environmental | PowerShell requires the checkout's `.venv/Scripts/python.exe`. A local stdlib-only venv satisfies it. Fails in base and passes with the venv. | [Base failure](../work/2026-12-12/dt-ledger-post-97-98/base-discovery.stderr.log#L854), [ID comparison](../work/2026-12-12/dt-ledger-post-97-98/id-comparison.txt) |

## Historical F5 baseline

Baseline `88b3b1dfb66f9661220d4fd16b10939167430988` on Windows 10 build 19045. Both discovery runs used the existing bundled Python 3.12.14. The project `.venv/Scripts/python.exe` and the optional `faster_whisper` package were absent. Bare `python.exe` on PATH resolved to the Windows Store alias.

```powershell
$python = Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'
& $python -B -X utf8 -m unittest discover -s scripts -p 'test_*.py' -v
```

| Run | Methods run | Passing methods | Failure records | Error records | Skip records | Exit |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Baseline | 622 | 571 | 8 | 52 | 0 | 1 |
| F5 | 622 | 571 | 2 | 0 | 56 | 1 |

The 60 baseline records span 51 test methods. `unittest` reports individual failed or skipped subtests separately from the 622 methods it ran. The earlier 58-record breakdown covered 41 shop-review document errors, 8 PowerShell wrapper failures, 4 stale campaign role lookups, 3 ad migration path errors and 2 ASR errors. The missing two were `test_known_baseline_contract` and `test_protocol_trust_and_scope`, both reading `docs/campaign-price-floor-offline.md`. Subtracting the 60 outcome records from 622 methods produced the earlier figure of 562.

## Findings and dispositions

| Baseline rows | Cause | F5 result |
| --- | --- | --- |
| 1–2 | Three legacy skill mirrors are absent for each ad-buyer role. | The four-way comparison reports a skip per role when the old copies are absent. It compares all legacy copies to the shipped skill when available. |
| 3 | The rebuild test read an absent legacy skill and stopped at the first role. | Fixed in this revision. Both ad-buyer subtests use the shipped Skills and check full text equality after the first and second rebuilds. The generator preserves both proposal-state sections and the TikTok Monid-first routing paragraph. |
| 4–5 | The historical campaign price-floor document is absent. | Both document checks report skips. The active protocol section still runs for each platform and role in the mirror test. |
| 6–9 | The campaign test read the stale `agents/<role>/agent.md` copies. | All four role subtests pass against the authoritative `runtime-agents/<role>/agent.md` and `.agents/skills/<role>-playbook/SKILL.md`. The test compares the price-floor sections and checks the ledger text and baseline heading. [Campaign role path evidence](#campaign-role-path-evidence). |
| 10–11 | `faster_whisper` is unavailable. | The vocabulary test and the WAV test's explicit-language subtest report skips. WAV format, hash, unsafe case ID, checksum, resume-range and timestamp checks still execute. |
| 12–52 | The shop-review severity policy is absent. The entry tests also need the corresponding frozen Markdown rules. | 24 policy cases and 17 entry cases report skips. Schema, evidence preparation, history and input-rejection cases that can run without the archived files still execute. |
| 53–60 | The PowerShell wrapper requires the project `.venv/Scripts/python.exe`. | All eight baseline failures report skips on this checkout. The wrapper's existing rejection test now reports an additional skip with the same reason. With its prerequisite present, it checks the argument error for both invalid invocations. |

The 56 skip records comprise 45 for missing archive inputs and 11 for environment prerequisites. They span 50 methods. Both remaining failures belong to one test method and expose pre-existing generator drift. The production generator and the shipped skills retain their baseline contents.

## Archive inputs excluded when absent

| Input | Tests affected |
| --- | --- |
| `docs/campaign-price-floor-offline.md` | Excluded in the baseline above. Restored from the reviewed 2026-11-11 v3 source freeze so both historical document checks can run. |
| `docs/shop-review-severity-v13.json` | Both shop-review policy versions and both entrypoint integration versions. The v1.3 and v1.4 CLI review paths read this policy before they can complete. |
| `docs/shop-review-v13.md`, `docs/shop-review-v14.md` | The v1.3 entrypoint binds the v1.3 Markdown rule. The v1.4 entrypoint binds both. |
| `runtime-agents/<role>/skills/<role>-playbook/SKILL.md`, `agents/<role>/skills/<role>-playbook/SKILL.md`, `skills/<role>-playbook/SKILL.md` | Legacy mirror checks for `douyin-ad-buyer` and `tiktok-ad-buyer`. The active skill lives under `.agents/skills/`. |
| `agents/<role>/agent.md` and the three legacy skill layouts above | Obsolete mirrors removed from the campaign test's path list. It now reads the active role and skill for `douyin-campaign-ops`, `tiktok-campaign-ops`, `douyin-shop-ops` and `tiktok-shop-ops`. |

Git history for these specific Markdown and JSON inputs was checked locally. Neither `main` nor `archive/history-filtered` contains them. The exclusions apply to these test inputs in the standalone checkout. The archive retention policy remains in [ARCHIVE-SCOPE.md](ARCHIVE-SCOPE.md). When a case has all its archive inputs, its original assertions run. Full shop-review v1.3/v1.4 integration remains unverified without the policy and versioned rule files.

## Baseline records

Each test ID maps to `scripts/<module>.py`. The line column refers to the baseline revision. Outcome records with the same method and different subtest parameters have separate rows.

Baseline cause counts are 5 `outdated path`, 45 `archive exclusion`, 10 `missing environment`, and 0 `real failure`. Row 3's F5 outcome records the generator drift exposed after correcting its outdated lookup.

| # | Baseline | Baseline cause class | Test ID and subtest | Test line | F5 outcome |
| ---: | --- | --- | --- | ---: | --- |
| 1 | ERROR | archive exclusion | `test_ad_skill_migration.AdMigrationTests.test_four_ad_mirrors (role='douyin-ad-buyer')` | 18 | Skip, legacy mirrors |
| 2 | ERROR | archive exclusion | `test_ad_skill_migration.AdMigrationTests.test_four_ad_mirrors (role='tiktok-ad-buyer')` | 18 | Skip, legacy mirrors |
| 3 | ERROR | outdated path | `test_ad_skill_migration.AdMigrationTests.test_review_rebuild_and_idempotence` | 9 | Fixed in this revision. Both rebuild subtests pass with the shipped Skills unchanged |
| 4 | ERROR | archive exclusion | `test_campaign_price_protocol.PriceProtocolTests.test_known_baseline_contract` | 33 | Skip, campaign document |
| 5 | ERROR | archive exclusion | `test_campaign_price_protocol.PriceProtocolTests.test_protocol_trust_and_scope` | 28 | Skip, campaign document |
| 6 | ERROR | outdated path | `test_campaign_price_protocol.PriceProtocolTests.test_role_and_skill_mirrors (role='douyin-campaign-ops')` | 10 | Pass |
| 7 | ERROR | outdated path | `test_campaign_price_protocol.PriceProtocolTests.test_role_and_skill_mirrors (role='tiktok-campaign-ops')` | 10 | Pass |
| 8 | ERROR | outdated path | `test_campaign_price_protocol.PriceProtocolTests.test_role_and_skill_mirrors (role='douyin-shop-ops')` | 10 | Pass |
| 9 | ERROR | outdated path | `test_campaign_price_protocol.PriceProtocolTests.test_role_and_skill_mirrors (role='tiktok-shop-ops')` | 10 | Pass |
| 10 | ERROR | missing environment | `test_local_asr.LocalAsrChecks.test_all_runtime_language_codes` | 13 | Skip, faster_whisper |
| 11 | ERROR | missing environment | `test_local_asr.LocalAsrChecks.test_input_hash_and_audio_format` | 44 | Skip explicit-language subtest, run WAV checks |
| 12 | ERROR | archive exclusion | `test_shop_review_policy_v13.Tests.test_conflicting_fact_cannot_contradict` | 144 | Skip, shop-review inputs |
| 13 | ERROR | archive exclusion | `test_shop_review_policy_v13.Tests.test_image_only_conflict_rejected` | 78 | Skip, shop-review inputs |
| 14 | ERROR | archive exclusion | `test_shop_review_policy_v13.Tests.test_issue_valid` | 22 | Skip, shop-review inputs |
| 15 | ERROR | archive exclusion | `test_shop_review_policy_v13.Tests.test_known_ref_mixed_unknown_available` | 154 | Skip, shop-review inputs |
| 16 | ERROR | archive exclusion | `test_shop_review_policy_v13.Tests.test_missing_evidence_not_false` | 80 | Skip, shop-review inputs |
| 17 | ERROR | archive exclusion | `test_shop_review_policy_v13.Tests.test_missing_fact_open_requires_target_issue` | 160 | Skip, shop-review inputs |
| 18 | ERROR | archive exclusion | `test_shop_review_policy_v13.Tests.test_partial_requires_both_parts` | 156 | Skip, shop-review inputs |
| 19 | ERROR | archive exclusion | `test_shop_review_policy_v13.Tests.test_prompt_distinguishes_truth_and_obligations` | 174 | Skip, shop-review inputs |
| 20 | ERROR | archive exclusion | `test_shop_review_policy_v13.Tests.test_prompt_exact_target_and_priority` | 176 | Skip, shop-review inputs |
| 21 | ERROR | archive exclusion | `test_shop_review_policy_v13.Tests.test_same_image_distinct_scope_not_merged` | 163 | Skip, shop-review inputs |
| 22 | ERROR | archive exclusion | `test_shop_review_policy_v13.Tests.test_scope_swap` | 82 | Skip, shop-review inputs |
| 23 | ERROR | archive exclusion | `test_shop_review_policy_v13.Tests.test_severity_inflation` | 83 | Skip, shop-review inputs |
| 24 | ERROR | archive exclusion | `test_shop_review_policy_v13.Tests.test_severity_table` | 85 | Skip, shop-review inputs |
| 25 | ERROR | archive exclusion | `test_shop_review_policy_v13.Tests.test_source_metadata_alone_not_value` | 146 | Skip, shop-review inputs |
| 26 | ERROR | archive exclusion | `test_shop_review_policy_v13.Tests.test_subject_swap` | 81 | Skip, shop-review inputs |
| 27 | ERROR | archive exclusion | `test_shop_review_policy_v13.Tests.test_unknown_fact_cannot_contradict` | 142 | Skip, shop-review inputs |
| 28 | ERROR | archive exclusion | `test_shop_review_policy_v14.Tests.test_issue_and_contradicted` | 22 | Skip, shop-review inputs |
| 29 | ERROR | archive exclusion | `test_shop_review_policy_v14.Tests.test_issue_priority_and_ids` | 60 | Skip, shop-review inputs |
| 30 | ERROR | archive exclusion | `test_shop_review_policy_v14.Tests.test_presentation_image_fact_not_applicable_still_rejected` | 70 | Skip, shop-review inputs |
| 31 | ERROR | archive exclusion | `test_shop_review_policy_v14.Tests.test_prompt_calibrates_consequence_not_emphasis` | 64 | Skip, shop-review inputs |
| 32 | ERROR | archive exclusion | `test_shop_review_policy_v14.Tests.test_prompt_preserves_frozen_scope_and_uncertainty` | 66 | Skip, shop-review inputs |
| 33 | ERROR | archive exclusion | `test_shop_review_policy_v14.Tests.test_prompt_separates_layers` | 62 | Skip, shop-review inputs |
| 34 | ERROR | archive exclusion | `test_shop_review_policy_v14.Tests.test_same_image_different_targets` | 34 | Skip, shop-review inputs |
| 35 | ERROR | archive exclusion | `test_shop_review_policy_v14.Tests.test_unknown_fact_no_false_issue` | 50 | Skip, shop-review inputs |
| 36 | ERROR | archive exclusion | `test_shop_v13_entry.V13EntryTests.test_initial_compose_gate` | 32 | Skip, shop-review inputs |
| 37 | ERROR | archive exclusion | `test_shop_v13_entry.V13EntryTests.test_recheck_compose_gate` | 37 | Skip, shop-review inputs |
| 38 | ERROR | archive exclusion | `test_shop_v13_entry.V13EntryTests.test_history_explicitly_preloaded_as_untrusted` | 39 | Skip, shop-review inputs |
| 39 | ERROR | archive exclusion | `test_shop_v13_entry.V13EntryTests.test_model_cannot_forge_system_metadata` | 47 | Skip, shop-review inputs |
| 40 | ERROR | archive exclusion | `test_shop_v13_entry.V13EntryTests.test_goal_change_fails_closed` | 49 | Skip, shop-review inputs |
| 41 | ERROR | archive exclusion | `test_shop_v13_entry.V13EntryTests.test_bound_goals_and_context_tampering` | 51 | Skip, shop-review inputs |
| 42 | ERROR | archive exclusion | `test_shop_v13_entry.V13EntryTests.test_decorated_metadata_tampering` | 55 | Skip, shop-review inputs |
| 43 | ERROR | archive exclusion | `test_shop_v14_entry.V14EntryTests.test_initial_compose_gate` | 32 | Skip, shop-review inputs |
| 44 | ERROR | archive exclusion | `test_shop_v14_entry.V14EntryTests.test_recheck_compose_gate` | 37 | Skip, shop-review inputs |
| 45 | ERROR | archive exclusion | `test_shop_v14_entry.V14EntryTests.test_history_explicitly_preloaded_as_untrusted` | 39 | Skip, shop-review inputs |
| 46 | ERROR | archive exclusion | `test_shop_v14_entry.V14EntryTests.test_model_cannot_forge_system_metadata` | 46 | Skip, shop-review inputs |
| 47 | ERROR | archive exclusion | `test_shop_v14_entry.V14EntryTests.test_goal_change_fails_closed` | 48 | Skip, shop-review inputs |
| 48 | ERROR | archive exclusion | `test_shop_v14_entry.V14EntryTests.test_bound_goals_and_context_tampering` | 50 | Skip, shop-review inputs |
| 49 | ERROR | archive exclusion | `test_shop_v14_entry.V14EntryTests.test_decorated_metadata_tampering` | 54 | Skip, shop-review inputs |
| 50 | ERROR | archive exclusion | `test_shop_v14_entry.V14EntryTests.test_derived_rollup_not_model_truth` | 56 | Skip, shop-review inputs |
| 51 | ERROR | archive exclusion | `test_shop_v14_entry.V14EntryTests.test_rollup_tampering_rejected` | 60 | Skip, shop-review inputs |
| 52 | ERROR | archive exclusion | `test_shop_v14_entry.V14EntryTests.test_full_prompt_has_no_legacy_info_instruction` | 62 | Skip, shop-review inputs |
| 53 | FAIL | missing environment | `test_campaign_price_intake.IntakeTests.test_validate_only_powershell_price_paths` | 248 | Skip, project Python |
| 54 | FAIL | missing environment | `test_task_transport.TaskTransportTests.test_original_task_lossless_payloads (length=42)` | 52 | Skip, project Python |
| 55 | FAIL | missing environment | `test_task_transport.TaskTransportTests.test_original_task_lossless_payloads (length=38)` | 52 | Skip, project Python |
| 56 | FAIL | missing environment | `test_task_transport.TaskTransportTests.test_original_task_lossless_payloads (length=22)` | 52 | Skip, project Python |
| 57 | FAIL | missing environment | `test_task_transport.TaskTransportTests.test_original_task_lossless_payloads (length=14)` | 52 | Skip, project Python |
| 58 | FAIL | missing environment | `test_task_transport.TaskTransportTests.test_original_task_lossless_payloads (length=30)` | 52 | Skip, project Python |
| 59 | FAIL | missing environment | `test_task_transport.TaskTransportTests.test_original_task_lossless_payloads (length=68000)` | 52 | Skip, project Python |
| 60 | FAIL | missing environment | `test_task_transport.TaskTransportTests.test_taskfile_lossless_relative` | 54 | Skip, project Python |

## Campaign role path evidence

The full discovery logs record the missing baseline paths and the passing F5 method that runs all four role subtests.

| Ledger row | Baseline lookup | F5 inputs and outcome |
| ---: | --- | --- |
| 6 | `agents/douyin-campaign-ops/agent.md` ([FileNotFoundError](../work/f5-test-ledger/baseline.log#L730)) | [runtime-agents/douyin-campaign-ops/agent.md](../runtime-agents/douyin-campaign-ops/agent.md) and [.agents/skills/douyin-campaign-ops-playbook/SKILL.md](../.agents/skills/douyin-campaign-ops-playbook/SKILL.md) ([Pass](../work/f5-test-ledger/after.log#L114)) |
| 7 | `agents/tiktok-campaign-ops/agent.md` ([FileNotFoundError](../work/f5-test-ledger/baseline.log#L745)) | [runtime-agents/tiktok-campaign-ops/agent.md](../runtime-agents/tiktok-campaign-ops/agent.md) and [.agents/skills/tiktok-campaign-ops-playbook/SKILL.md](../.agents/skills/tiktok-campaign-ops-playbook/SKILL.md) ([Pass](../work/f5-test-ledger/after.log#L114)) |
| 8 | `agents/douyin-shop-ops/agent.md` ([FileNotFoundError](../work/f5-test-ledger/baseline.log#L760)) | [runtime-agents/douyin-shop-ops/agent.md](../runtime-agents/douyin-shop-ops/agent.md) and [.agents/skills/douyin-shop-ops-playbook/SKILL.md](../.agents/skills/douyin-shop-ops-playbook/SKILL.md) ([Pass](../work/f5-test-ledger/after.log#L114)) |
| 9 | `agents/tiktok-shop-ops/agent.md` ([FileNotFoundError](../work/f5-test-ledger/baseline.log#L775)) | [runtime-agents/tiktok-shop-ops/agent.md](../runtime-agents/tiktok-shop-ops/agent.md) and [.agents/skills/tiktok-shop-ops-playbook/SKILL.md](../.agents/skills/tiktok-shop-ops-playbook/SKILL.md) ([Pass](../work/f5-test-ledger/after.log#L114)) |

## Verification

- Full discovery output from this worktree is in `work/f5-test-ledger/baseline.log` and `work/f5-test-ledger/after.log`. These are local test logs.
- Ran `python -B -X utf8 -m unittest -v test_task_transport test_campaign_price_intake.IntakeTests.test_validate_only_powershell_price_paths` from the `scripts/` directory of a temporary test copy. The copy used a standard-library venv created from the bundled interpreter without pip. All 8 test methods passed, including the lossless payload subtests and the PowerShell argument guard. The copy was removed after the run.
- A synthetic archive guard check passed with missing and supplied inputs. An unrelated missing file and invalid policy data still raised errors.
- The acceptance ledgers and their frozen counts remain `133 / 68 / 15 / 1`. Test results do not change business acceptance.
