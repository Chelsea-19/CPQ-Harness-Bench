> **v3.1** [Corrected study](PHASE91.md). Treat earlier v3.0 scores as historical. The old evaluator could accept invalid drafts.

# Phase 9: Independent Evaluation & Cross-Model Generalization (v3.0)

Phase 9 addresses two core limitations of v2.2:
1. **Benchmark Independence (`CPQ-Blind-60`):** 30 distinct task families × 2 instances = 60 tasks authored in isolated contexts (`Agent A` and `Agent B`) and audited by an independent `Reviewer C` (60/60 clean), split strictly by family into 40 public (`data/cpq_blind_public_40.json`) and 20 hidden tasks.
2. **Third Model Family (`OpenAI GPT-5.4 mini`):** Added `agents/openai_provider.py` (via ModelGo `https://api.modelgo.ai/v1`) alongside `Gemini 3.5 Flash-Lite` (Vertex AI global) and `DeepSeek Flash` (non-thinking), all governed by a unified SQLite WAL + JSONL `BudgetV3` (`eval/budget_v3.py`, $8.00 hard cap).
3. **Leak-Free Recovery & 4-Arm Evaluation:** `agents/recovery_v3.py` operates strictly on provisional outputs, visible initial orders, and raw customer messages, enabling clean 4-arm comparison (`M-Full`, `Frozen v2.2`, `Verified v2.2`, `Candidate v3`) and a 10-config × 12-fault deterministic offline ablation (`eval/ablation_v3.py`).
