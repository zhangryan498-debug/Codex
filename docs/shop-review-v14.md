# Offline review v1.4: separate fact assessments and obligation rollups

Explicit opt-in: `-ReviewVersion 1.4 -ReviewGoals goals.json`, plus `-RecheckFrom original-1.0.json` only when rechecking. TaskFile, ImageManifest, facts helper and goals schema stay unchanged. Legacy versions remain supported under their own contracts.

Raw schema 1.4 replaces target_results with target_assessments: one row per frozen target_id with status consistent, contradicted, uncertain or not_assessed and a basis. These are MODEL assessments of the exact frozen subject/scope, not repair obligation summaries. Contradicted is not a synonym for missing evidence. Under this offline contract, real_world_claim assessments are restricted to uncertain/not_assessed; no supplied data can be elevated to physical truth/falsehood. Provided-information consistency is not physical authenticity/performance proof. Raw output is retained byte-for-byte.

Only after valid line-level issues/rechecks, the system adds metadata origin=system_contract, target_rollups_version=1.0 and target_rollups. Each target row lists exact target_id, status, new_issue_ids and previous_issue_ids. Any new issue or bound open/partial recheck => issue; otherwise resolution unknown => uncertain; otherwise clear. Targets sharing an image are NOT merged. A copy repair closed with fact unverified can have clear obligations while its model assessment remains uncertain. A fact-confirmation obligation lacking evidence remains open and rollup issue. Clear means no active/unknown repair obligation, NEVER verified truth, complete acceptance or publication permission. Coverage/not_assessed remains separate.

The validator continues to enforce historical ID coverage, exact target bindings, subject/scope, unresolved parts, dual states and closure gates. Full acceptance re-derives system fields from frozen inputs and raw bytes and compares them exactly, under external run/contract/receipt pins. Raw and system attribution are never merged. Structure-only is not acceptance. Release remains not_authorized.

Historical failed runs and scores are not rewritten. This new version removes v1.3's mechanical conflict between unknown-reference assessment and open historical obligation; it does not retrospectively accept old failed answers. No production/network isolation or real-world business validation is implied.

## Exact rollup identity and ordering
Rollup rows follow goals.targets order. previous_issue_ids contains ALL validated historical recheck IDs assigned to that target, including closed rows, in raw.rechecks order. new_issue_ids contains ALL validated new issue IDs assigned to that target, in raw.issues order. The IDs are an association/audit list, not only an active subset. Status is derived from row states separately.

Only schema-valid AND policy-valid rows are eligible. Current global finding/impact policy maps to P0/P1/P2 only; info is not a valid full-policy new issue. Normal advice belongs in observations/uncertainties, not a fabricated defect. The system issue rollup means model-reported items or historical repair obligations require tracking; it is not an independent confirmation of defect truth or a release blocker. Model false positives are evaluated separately from correct system aggregation.

The v1.4 output schema excludes info, matching the full severity policy. The assembled v1.4 image contract removes the legacy info-observation instruction; legacy modes retain their existing prompt.

## Calibration revision r1
This prompt-only calibration retains schema 1.4, all validation/acceptance gates and the raw/system separation. It does not revise previous frozen scores or auto-correct model output. Freeze source hashes when comparing revisions.

Classify consequences before severity. Ordinary performance, durability, insulation duration and convenience claims are material_information unless the supplied context establishes safety, health, regulatory, authorization or comparably serious guarantee consequences. Missing tests, mandatory evidence, exact numbers and emphatic wording alone do not make a claim high-risk. Explicit safety promises remain high-risk. Explain the concrete consequence; then apply the unchanged severity table.

An image_content proposition about legibility or printed wording remains an image fact even when its repair is presentation/copy work. Its fact status follows the exact proposition and direct image evidence, not the repair category. not_applicable requires scope, status and evidence all not_applicable and must never override a frozen scope. An unreadable value remains unknown, not zero or a confirmed product property.

For compound historical obligations, distinguish visibly incomplete work from work whose completion cannot be assessed. Do not force unknown when readable presentation itself was explicitly required, or close a correction merely because a claim vanished. Ambiguous test obligations must be clarified in future test design, not encoded as a fixed answer in production.
