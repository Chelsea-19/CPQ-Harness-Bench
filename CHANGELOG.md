# Changelog

## [3.0.0] - 2026-12-21
### Added
- **Independent Blind Benchmark (`CPQ-Blind-60`)**: 30 distinct task families × 2 instances = 60 tasks, split by family into 40 public (`data/cpq_blind_public_40.json`) and 20 hidden tasks, with 0 exact/normalized duplicates against 276 historical tasks.
- **Third Model Family (`OpenAI GPT-5.4 mini`)**: Added `agents/openai_provider.py` (via ModelGo `https://api.modelgo.ai/v1`) alongside `Gemini 3.5 Flash-Lite` and `DeepSeek Flash` (non-thinking), governed by unified SQLite WAL + JSONL `BudgetV3` (`eval/budget_v3.py`).
- **Leak-Free Recovery (`agents/recovery_v3.py`) & 10×12 Ablation (`eval/ablation_v3.py`)**: Evaluates 4 arms (`M-Full`, `Frozen v2.2`, `Verified v2.2`, `Candidate v3`) across 180 live trajectories + 90 stratified repeat trajectories.
- **Interactive Demo v3 (`site/generalization.html`)** and **200+ Offline Tests**.
