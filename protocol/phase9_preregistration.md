# Phase 9 Pre-Registration: Independent Evaluation & Cross-Model Generalization

- **Dataset:** `CPQ-Blind-60` (30 families × 2 instances = 60 tasks; 40 public in `data/cpq_blind_public_40.json`, 20 hidden by family).
- **Providers:** Gemini (`gemini-3.5-flash-lite` Vertex AI global), DeepSeek (`deepseek-flash` non-thinking), OpenAI (`gpt-5.4-mini-2026-03-17` via ModelGo `https://api.modelgo.ai/v1`).
- **Experiment A (Primary):** 60 blind tasks × 3 providers = 180 live trajectories; each scored across 4 deterministic arms (`M-Full`, `Frozen v2.2`, `Verified v2.2`, `Candidate v3`).
- **Experiment B (Reliability):** 15 stratified blind tasks (seed `919`) × 3 providers × 2 additional trials = 90 live trajectories (3 trials total for `pass@1`, `pass@3`, `pass^3`).
- **Experiment C (Ablation):** 10-config × 12-fault deterministic offline ablation (`eval/ablation_v3.py`).
- **Primary Endpoints:** Task Success Rate (TSR), Recovery Rate (RR), Regression Rate (GR), Net Recovery Gain (NRG).
- **Budget Cap:** USD 8.00 shared across all providers (`eval/budget_v3.py`).
