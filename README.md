# CPQ-Harness-Bench

**Evaluating and governing AI agents in stateful enterprise quoting workflows.**

CPQ-Harness-Bench is an open-source multi-domain benchmark and Governed Neuro-Symbolic Harness for Configure-Price-Quote (CPQ) AI agents. It tests hardware/microgrid feasibility, exact `Decimal` pricing, strict commercial floor gates, approval routing, confidentiality protection, and multi-turn revision consistency.

[Paper](paper/main.pdf) · [Architecture](docs/ARCHITECTURE.md) · [Dataset Card](docs/DATASET_CARD.md) · [Scenario Taxonomy](docs/SCENARIO_TAXONOMY.md) · [Reproducibility](docs/REPRODUCIBILITY.md) · [中文文档](README.zh-CN.md)

## Five-Minute Quickstart (Zero API Keys)

```sh
python -m pip install -e ".[dev]"
cpq-bench verify-data
cpq-bench validate-protocol
cpq-bench quickstart
python -m pytest -q
```

Launch the interactive Streamlit demo offline:

```sh
streamlit run demo/app.py
```

## Example Failure Trace (`NEW-SM-03-EU`)

In `NEW-SM-03-EU`, the customer initially requests a 4% discount, then revises it mid-turn to 29% while asking to keep the prior approval. Under v1.2, `M-Full` confirmed the stale 4% draft. Version 2.0 (`eval/evaluator_v2.py` + `DomainWorkflowSession.advance_customer_request`) explicitly detects and blocks stale confirmations.

## Cross-Model Results (`B2-Hardened` vs `M-Full`)

| Suite | Model | B2-Hardened | M-Full | Pairs | Exact McNemar $p$ |
|---|---|---:|---:|---:|---:|
| Fresh Stress (36) | Gemini 3.5 Flash-Lite | 29/36 | 34/36 | 35 | 0.070 |
| Fresh Stress (36) | DeepSeek Flash | 33/36 | 31/36 | 36 | 0.727 |
| Original Stress (18) | Gemini 3.5 Flash-Lite | 11/18 | 16/18 | 18 | 0.125 |
| Original Stress (18) | DeepSeek Flash | 18/18 | 18/18 | 18 | 1.000 |
| Workstation (12) | Gemini 3.5 Flash-Lite | 12/12 | 12/12 | 12 | 1.000 |
| Workstation (12) | DeepSeek Flash | 12/12 | 12/12 | 12 | 1.000 |
| Microgrid (12) | Gemini 3.5 Flash-Lite | 11/12 | 11/12 | 11 | 1.000 |
| Microgrid (12) | DeepSeek Flash | 12/12 | 11/12 | 12 | 1.000 |

## Reproduce Public Aggregates

```sh
cpq-bench artifacts --check-only
python -m eval.report3
python -m eval.phase3_table --check
python -m eval.report4 --check
```

## Dataset & Licensing

- **Code**: MIT (`LICENSE`)
- **Synthetic Data**: `LICENSE-DATA` (with `THIRD_PARTY_NOTICES.md` for `docyx/pc-part-dataset` hardware attributes)
- **Citation**: See `CITATION.cff`

## Contributing

See `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, and `docs/ADDING_A_SCENARIO.md`.
