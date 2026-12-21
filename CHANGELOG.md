# Changelog

## 2.2.0 · 2026-12-21

- Add a bounded pre-delivery recovery harness and offline five-case replay.
- Publish two paired trials per provider, including review controls, wording stress and the post hoc repair.
- Add a browser recovery lab, deterministic injections and manuscript tables.

## 2.1.0 · 2026-12-21

- Bind buyer revisions to live tools and invalidate approval evidence on edits.
- Repair LF data verification and preserve older protocol sources.
- Add global Gemini and DeepSeek Flash reruns, three-class routing metrics and recorded case explorer.
- Test Windows and Linux, including offline Streamlit interactions.

## v2.0.0 (2026-12-21)
- **Phase 4 Cross-Model Replication**: Added `agents/deepseek.py`, `eval/budget_manager.py`, `eval/phase4.py`, `eval/report4.py`, and DeepSeek Flash (`DeepSeek-V4.1-Flash-1214`, non-thinking) replication across Fresh Stress, Original Stress, Repeatability, and Workstation/Microgrid domains.
- **Phase 5 Benchmark Enhancements**:
  - `eval/evaluator_v2.py` & `DomainWorkflowSession` revision consistency tracking (`request_revision_id`, stale confirmation detection).
  - `data/industrial_v2.json` & `env/industrial_rules.py`: 24 new tasks across 12 distinct enterprise templates.
  - `data/hard_auth_v2.json` & `eval/hard_auth.py`: 72 balanced authorization cases across 9 categories with `ABSTAIN` support.
  - `eval/ablation.py`: 6-way configurable harness ablation.
- **Phase 6 Open-Source & Demo**: Expanded CLI (`quickstart`, `validate-protocol`, `compare`, `replay`, `report`, `estimate-cost`), Streamlit interactive demo (`demo/`), vector figures, and updated manuscript.

## v1.2.0
- Added live Gemini 3.5 Flash-Lite evaluation, single-endpoint Cloud replication, and v1.1 deterministic evaluator.
