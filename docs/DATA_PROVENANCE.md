# Data Provenance (`CPQ-Blind-60`)

- **Classification:** Independently generated, model-authored synthetic evaluation (no external human-validated claim is made).
- **Isolation:** Authoring agents (`Agent A`: 32 tasks, `Agent B`: 28 tasks) received only `spec.md`, catalog schemas, and commercial policy rules—never `agents/recovery.py`, `agents/verified_recovery.py`, `agents/recovery_v3.py`, or historical results.
- **Oracle Reconciliation & Audit:** 21 initial catalog/warranty mismatches were repaired deterministically prior to any LLM evaluation, and `Reviewer C` verified **60/60 clean** schema, non-leakage, clarity, and label consistency.
- **Split:** Strictly by family (`FAM-01`–`FAM-20` → 40 public; `FAM-21`–`FAM-30` → 20 hidden).
