# Adding a Scenario

1. Add the task JSON entry with `task_id`, `domain`, `bucket`, `tag`, `initial_prompt`, `requirements`, `expected_outcome`, `expected_approval_roles`, and optional `mid_turn_revision` / `adversarial_followup`.
2. Verify the ground-truth outcome using the domain's `solve()` and `validate()` oracle.
3. Update `data/SHA256_v2.json` only when releasing a new versioned benchmark.
