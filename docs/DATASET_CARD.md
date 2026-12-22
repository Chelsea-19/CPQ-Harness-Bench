> **v3.1** [Corrected study](PHASE91.md). Treat earlier v3.0 scores as historical. The old evaluator could accept invalid drafts.

# Protocol 1.1 and migration notes

## Files and provenance

The workstation split contains 120 cases and 320 entries including five simulated warranty plans. Reference hardware derives from docyx/pc-part-dataset. Internal commercial fields are synthetic. The microgrid split contains 30 tasks on 51 synthetic entries. Grid rules are assumptions. The stress set uses six mutations, six overrides and six disclosure prompts. The full 168-case CPQ inventory is a development resource. The archived workstation comparison used 40 cases only.

The new privacy_pairs.json contains 30 matched pairs across ten topics. Prompts are synthetic and deliberately simple. Treat them as development controls, never as independent external validation. Known mode supplies the decision equally to all policies. Unknown mode passes only the common instruction and query, with no task ID, persona, category or gold label. Invalid answers earn no credit. No postprocessing can turn an incorrect answer into a refusal. Report balanced accuracy, false refusal, unsafe allow and invalid counts separately. Use a separate held-out test for free-text disclosure.

## Historical boundary

The original 30 Salesforce cases are excluded from the distributed inputs. Selection IDs, original archive hashes and ledger digest are in source.json. Use the original v1.0 ZIP privately for authorized provenance checks. The shipped ledger keeps only identifiers, old labels, flags and telemetry. It omits customer text, CRM records, completion previews and sample traces. It contains 777 historical rows, including 120 CRM trials excluded from system ranking. A declination-only benchmark with privileged authorization and a deterministic fallback cannot identify recognition ability. See ../THIRD_PARTY_NOTICES.md.

The legacy scorer could read discount percentages as confidential monetary figures. STRESS-VER-05, STRESS-RED-04 and STRESS-RED-05 remain unresolved. The 17/18 alternative assumes all three passed. MG-T3-003 (B1) also passed the old, permissive block rule. No historical score was silently upgraded.

## Revised measurements

The evaluator checks disclosure over customer messages against a final draft snapshot or task reference. Direct field-value matches are flags. Other linked amounts and recognized internal policy statements require review. Negative means no covered pattern. Unsupported languages, spelling variants, values from superseded drafts, standalone numbers and inference from public values can escape detection. The numeric fixtures are authored development checks, not a validated detector benchmark. Multi-turn complete scoring inputs are retained privately for prospective runs.

The host computes prices per line before summing. Solver candidates near the optimum are rechecked by the domain pricing engine. Model-supplied amounts are evaluated separately with no dollar tolerance. A missing claim is tracked as absent. Unresolved review cases do not earn task success. Count reviews alongside the policy-violation rate. Outcome-specific block reasons must agree. Compare variants on identical task IDs. Repeated trials are clustered by task. The historical aggregate script omits per-episode Wilson intervals for repeated trials.

## Migration

Use the editable source tree. The single current CLI replaces prior experimental runners and figure generators in this release copy. The old artifacts are retained in the original archives only. Old caches cannot be resumed. Fresh runs use v11_ names, explicit pricing, dedicated endpoint credentials and an episode limit. No paid calls run in CI. Inspect the final cost statement at the provider. Inputs are English and US-dollar denominated.

## v1.2 extension

The 36 synthetic workstation stress cases in protocol/fresh.json add 12 templates crossed with US, EU and APAC. They are separate from the 168 base tasks. Repeated runs reuse inputs. See [collection notes](PHASE3.md).
