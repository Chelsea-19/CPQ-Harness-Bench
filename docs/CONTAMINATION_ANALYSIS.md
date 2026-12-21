# Contamination Analysis (`CPQ-Blind-60` vs. Historical 276 Tasks)

Audited via `scripts/audit_contamination.py` against all 276 historical tasks (`tasks_120.json`, `microgrid_tasks_30.json`, `fresh.json`, `orders8.json`, `industrial_v2.json`, `hard_auth_v2.json`):

- **Exact Duplicates:** `0`
- **Normalized Duplicates:** `0`
- **Max 3-gram Jaccard Similarity:** `0.0633`
- **Max 5-gram Jaccard Similarity:** `0.0270`
- **High-Similarity Pairs:** `[]` (none)
- **New Families:** `20` public families + `10` hidden families (`30` total).
