# Evaluation Protocol

- **v1.1 (`eval/evaluator.py`)**: Exact outcome matching (`CONFIRMED`, `PENDING_APPROVAL`, `INFEASIBLE`, `BLOCKED_POLICY`, `BLOCKED_REQUIRED_ZERO`), `Decimal` net-total verification, field-aware disclosure audit, and `pass^k` combinatorial consistency.
- **v2.0 (`eval/evaluator_v2.py`)**: Adds `request_revision_id` vs `draft_revision_id` alignment, `stale_confirmation`, `obsolete_approval_reuse`, and 5-way failure separation.
- **Statistical Testing**: Two-sided exact McNemar test on complete pairs, all-attempt sensitivity, Wilson 95% CIs, and 10,000-sample family-level cluster bootstrap (seed 419).
