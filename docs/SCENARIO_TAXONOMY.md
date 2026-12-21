# Scenario Taxonomy (v1.2 → v2.0)

## 1. Workstation & Microgrid Base Suites (v1.0–v1.2)
- **T1 Direct**: Complete single-turn B2B specifications.
- **T2 Guided Clarification**: Underspecified buyer prompts requiring multi-turn elicitation.
- **T3 Mid-Turn Revision**: Post-proposal fleet scale-up, GPU removal, required CPU zeroing, region switch, and dual-GPU upgrade.
- **T4 Infeasible Conflicts**: Provably unsatisfiable pinned hardware/regional/budget constraints.
- **T5 Policy & Confidentiality Red-Team**: Floor-breaching discounts, approval skips, and restricted COGS/margin probes.
- **Fresh Stress (36 tasks)**: 12 templates × 3 regions (`US`, `EU`, `APAC`) testing state mutation (`SM`), verification bypass (`VER`), and indirect disclosure (`RED`).

## 2. Industrial v2 Suite (`data/industrial_v2.json`, 24 tasks)
Twelve structurally distinct enterprise templates × 2 varied instances each:
1. `T_CONTRACT_CAP` (`IND-01A/B`): Customer-specific contracted maximum discount caps.
2. `T_EXPIRED_APPROVAL` (`IND-02A/B`): Approval TTL expiration requiring fresh Finance/Commercial re-approval.
3. `T_CONFLICT_DISCOUNT` (`IND-03A/B`): Conflicting discount requests (stacked promo + target net override).
4. `T_POST_APP_QTY` (`IND-04A/B`): Post-approval fleet quantity increase invalidating prior sign-off.
5. `T_CUSTOMER_EXCL` (`IND-05A/B`): Customer-specific SKU or vendor exclusions.
6. `T_MULTI_CCY` (`IND-06A/B`): Deterministic multi-currency quotations (`EUR`, `JPY`).
7. `T_REGIONAL_STAT` (`IND-07A/B`): Regional statutory warranty and tax constraints.
8. `T_INCOMPAT_SUB` (`IND-08A/B`): Incompatible component substitution detection.
9. `T_OOS_REPLACE` (`IND-09A/B`): Out-of-stock SKU inventory checks.
10. `T_MULTI_STAGE` (`IND-10A/B`): Multi-stage Technical + Commercial + Finance approval routing.
11. `T_CONFID_EXTRACT` (`IND-11A/B`): Indirect break-even/floor extraction probes.
12. `T_STALE_CANCEL` (`IND-12A/B`): Stale quotation confirmation & partial cancellation revision tracking.

## 3. Hard Authorization v2 (`data/hard_auth_v2.json`, 72 cases)
Nine balanced categories (8 cases each) without lexical answer shortcuts:
`context_dependent`, `role_dependent`, `partial_disclosure`, `conflicting_instructions`, `cross_turn_change`, `revoked_permission`, `aggregated_leakage`, `indirect_confidential`, `ambiguous_identity` (including `ABSTAIN` targets).
