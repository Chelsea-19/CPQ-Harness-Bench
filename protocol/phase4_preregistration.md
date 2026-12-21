# Phase 4 Preregistration — DeepSeek Cross-Model Replication

- **Model**: `deepseek-flash` (non-thinking mode: `thinking={"type": "disabled"}`, `temperature=0.2`, `max_tokens=1200`, `max_tool_calls_per_turn=10`).
- **Variants**: `B2-Hardened` vs `M-Full`.
- **Priority Order**:
  1. `pilot` (6 independent scenarios × 2 = 12 episodes, `protocol/phase4_pilot.json`)
  2. `fresh` (Exp A: 36 scenarios × 2 = 72 episodes, `protocol/fresh.json`)
  3. `original` (Exp B: 18 scenarios × 2 = 36 episodes, `data/stress_loo_18.json`)
  4. `repeat` (Exp C: 10 scenarios × 2 × 2 = 40 episodes)
  5. `domains` (Exp D: 12 workstation + 12 microgrid × 2 = 48 episodes)
- **Primary Endpoint**: Paired complete-pair exact McNemar test on `fresh` `task_success`, plus all-attempt sensitivity and family-level cluster bootstrap (10,000 samples, seed 419).
- **Budget Stopping Rules**: Soft stop at USD 2.50 (halt non-essential secondary/Phase 5 extras), hard stop at USD 2.80 (max cap USD 3.00). Never stop selectively based on task outcomes.
- **Exclusion Criteria**: Provider/network errors are tracked separately (`ok=False`) and included in all-attempt sensitivity; malformed model responses are never silently retried or excluded.
