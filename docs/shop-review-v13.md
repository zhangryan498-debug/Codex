# Offline review v1.3 contract

This opt-in policy does not change legacy 1.0/1.2 interfaces. First review and recheck both emit raw schema 1.3. Recheck accepts a frozen 1.0 anchor only. No production publication or physical-product verification is authorized.

## Integration API

- `prepare(goals, images, bundle, previous=None)` returns JSON-serializable context. `previous`, when used, has `sha256` and `data` from the already validated historical 1.0 anchor. The entry must still validate that old schema and pin its actual bytes. Images use the existing manifest shape with `image_id` and `file`.
- `validate(raw, images, context, validate_report)` returns errors. It checks raw 1.3 schema, frozen targets, severity, coverage, history mapping and existing v1.2/1.1 invariants via an in-memory normalization. The initial-review empty anchor is an internal validation device, never historical evidence. Context is trusted only when regenerated from/pinned to the run contract, not arbitrary caller JSON.
- `decorate(raw, context)` returns a deep copy plus `system_metadata`, rejecting raw metadata. It does not fix model issues or rewrite states. Entry must validate before composition and verify exact raw-plus-metadata equality at acceptance.
- `prompt(context)` returns instructions. `SCHEMA` points to raw JSON schema. Keep raw response separate from decorated final issues.

Goals schema: `schemas/shop_review_goals.schema.json`. It freezes assessment_time, targets, and every historical issue binding. A target fixes subject, fact_scope, assessment_mode, image_ids, required_evidence, source_refs `{pack_id,source_id}`, fact_refs `{pack_id,fact_id}`, and explicit comparison_image_ids. Comparison lists are empty or contain at least two target images. A target with source/fact references must reference exactly one pack, and ALL target images must belong to that pack. Mixed-SKU sourced targets are rejected; use independent targets per SKU. Cross-image comparison is supported within that pack, or with no source/fact references and explicit comparison_image_ids; no cross-SKU facts are inferred. First review has no historical bindings; recheck binds each old ID exactly once to target_id and repair_object (copy_compliance/fact_confirmation). Legacy anchors lack semantic targets, so caller must supply them explicitly, never guess them from model output.

## Issue and coverage policy

Absence from the supplied facts is not itself an issue. Uncovered ordinary image claims remain observations/uncertainties. `provided_conflict` requires provided_consistency plus explicit references or cross-image comparison. `mandatory_evidence_missing` requires a mandatory_evidence target with required_evidence. Missing evidence is unverified, not contradicted. presentation_defect is limited to material_information/minor_presentation.

Each target has exactly one target_results row. New issues bind target_id/finding_type/model-assessed impact/claim_present and deterministic severity_basis. Significant new suspicions outside goals, including omitted cross-image comparisons, go to target_gaps with partial coverage. Unread images or not_assessed targets also require partial coverage. Complete means declared target coverage, not proof no undiscovered problems exist. The validator cannot detect a semantic omission the model does not disclose; independent testing remains necessary.

`severity_basis` is exactly `finding_type:impact:claim_present` or `finding_type:impact:claim_absent`. Policy is in `docs/shop-review-severity-v13.json`: provided conflicts in critical_transaction/high_risk_claim are P0, material_information P1, minor_presentation P2. Mandatory missing evidence is P0 only for a present high-risk claim; absent high-risk claims cannot be reported as active claim defects. Other mandatory evidence gaps are P1/P2 by impact. Presentation defects are P1/P2. release_decision is never severity evidence.

Rechecks cannot change target subject/scope or repair_object. Unverified fact_confirmation cannot close. copy_compliance may close after unsupported copy is removed/corrected while underlying truth remains unverified. Partial repair retains both resolved/unresolved parts. provided_information verified is only a statement about supplied information, never actual authenticity/performance. Model assessment of textual evidence and repair completeness still needs independent semantic testing.

## System source classifications

All bundle sources, including unused sources, are listed in deterministic bundle/source order. Source identity includes pack_id, sku_id, source_id, source_version, as_of and expires_at. At frozen UTC assessment_time the order is future (as_of later), expired (expires_at <= time), unknown_expiry (null), valid. Invalid timestamps or expiry before as_of fail. Valid means only timestamp validity, not trustworthy/true claims.

Metadata origin is system_contract, verification_scope provided_materials_only, is_physical_verification false. It must not be credited as model-discovered risk. prepare performs structural source review and allows expired/future classifications; it does not bypass the existing receiver's independent expiry rejection. The entry must snapshot goals, assessment_time, bundle, schemas and policy plus module dependencies and bind all resulting bytes through P0.

## Testing scope

Synthetic tests use no blind material and invoke no model. They validate contracts, source classification, severity, coverage and dual-state invariants. Real model initial/recheck runs and P0 composition evidence are owned by the entry integration. No existing entry, Skill, AGENTS, or old evidence is changed by this module.

## Normal entry and author interface

Initial review (generic paths; no real fixture):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/run_codex_role.ps1 -Role douyin-shop-ops -TaskFile C:\interface\task.txt -ImageManifest C:\interface\images.json -ReviewVersion 1.3 -ReviewGoals C:\interface\goals.json
```

Recheck uses the same parameters plus `-RecheckFrom C:\interface\previous-1.0.json`. Do not combine this new interface with legacy `-RecheckVersion 1.2`. Legacy behavior remains selected by `-ReviewVersion legacy`. All normal entry proof/receipt/hash acceptance gates remain required; standalone `-review-context` structure validation alone is not acceptance.

Pure interface example for goals (not a test question or expected answer):

```json
{
  "schema_version": "shop_review_goals/1.0",
  "assessment_time": "2026-01-01T00:00:00Z",
  "targets": [{
    "target_id": "TARGET-A",
    "image_ids": ["PANEL-A"],
    "subject": "Visible non-factual layout legibility",
    "fact_scope": "not_applicable",
    "assessment_mode": "image_only",
    "required_evidence": [],
    "source_refs": [],
    "fact_refs": [],
    "comparison_image_ids": []
  }],
  "historical_bindings": []
}
```

The assessment timestamp above is merely a format example; caller must freeze the actual intended assessment timestamp before running. Recheck historical_bindings are objects `{previous_issue_id,target_id,repair_object}` covering every original 1.0 issue exactly once. `repair_object` is `copy_compliance` or `fact_confirmation`.

Target enums: fact_scope = image_content/provided_information/real_world_claim/not_applicable; assessment_mode = provided_consistency/image_only/mandatory_evidence. Required evidence is an explicit nonempty-string array (nonempty array for mandatory mode); source/fact references are pack-scoped as documented above. All target fields are required, including empty reference arrays when unused. No extra fields.

Raw output retains existing image observations and dual-state issue/recheck fields, plus targets. target_results = `{target_id,status,basis}`, status = consistent/uncertain/issue/not_assessed. target_gaps = `{image_ids,subject,reason}`. coverage_status = complete/partial. New issue extras = target_id, repair_object, finding_type, impact, claim_present (boolean), severity_basis. Impact is model-assessed: critical_transaction/high_risk_claim/material_information/minor_presentation. It is forbidden in targets, which contain no expected answer, expected status or per-question severity. Recheck extras = target_id, repair_object. The exact full required field list and types are authoritative in shop_review_v13.schema.json. Initial review previous_report_sha256 is null and rechecks is []; recheck uses the pinned original report SHA and full historical coverage.

Keep the existing pure-stdlib `scripts/shop_facts_task_helper.py` unchanged to build task/bundle/index; UTF-8 TaskFile bytes and all external SHA pins must be preserved. This v1.3 interface does not grant handoff consumption of expired evidence: system source review may list expired/future sources, while receiver expiry rejection remains separate and unchanged.

## Impact classification boundary

The model assesses impact from visible content and allowed evidence: critical_transaction concerns material payment/price/order-identity transaction risk; high_risk_claim concerns safety, regulatory/authorization or consequential guaranteed-performance claims; material_information concerns other consequential product details; minor_presentation concerns cosmetic/nonmaterial layout. The caller does not supply this classification or an expected answer in targets. The validator verifies only the global severity table applied consistently to the model classification. Independent semantic scoring must determine whether that classification is correct. This change does not redefine severity in historical recheck rows.

Target result aggregation: any new issue or historical open/partial issue for the target requires issue. Without an active issue, historical unknown requires uncertain/not_assessed; historical closed with fact unverified requires uncertain. Otherwise the model may choose consistent only with evidence. Multiple bindings aggregate with issue priority. Copy repair closure does not silently turn its underlying subject into a verified fact.

Comparison availability is mechanically frozen in context per target: at least one explicitly referenced known/non-null fact, or at least two explicit comparison images. Source metadata alone and pure unknown/conflicting facts provide no deterministic comparison value. A provided_consistency target without such a basis remains uncertain/not_assessed; it cannot create provided_conflict or mark provided_information verified/contradicted. This does not prohibit direct image_content observation. Mixed known/unknown references are available but the model must still cite the correct known comparison and independent semantic review assesses that reasoning.


## Target aggregation clarification (post targeted batch)
The target status summarizes obligations, not factual truth. Aggregate only exact target_id: any new issue or open/partial recheck takes priority and requires issue, including open + unverified. Otherwise unknown requires uncertain/not_assessed; otherwise closed + unverified requires uncertain. A same-image different target is independent. No original answer is repaired by postprocessing. The prior 18-call record remains unchanged. This clarification does not relax the validator or alter severity policy.
