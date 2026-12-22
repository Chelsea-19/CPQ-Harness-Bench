# CPQ-Harness-Bench

[![CI](https://github.com/Chelsea-19/CPQ-Harness-Bench/actions/workflows/ci.yml/badge.svg)](https://github.com/Chelsea-19/CPQ-Harness-Bench/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Chelsea-19/CPQ-Harness-Bench)](https://github.com/Chelsea-19/CPQ-Harness-Bench/releases)
[![Code license](https://img.shields.io/badge/code-MIT-00736d)](LICENSE)

## When should a quote agent intervene?

A buyer changes an approved order. The agent can preserve a valid quote, rebuild a broken one, block a policy violation or send an ambiguous request for review. This benchmark checks the resulting configuration, price, evidence and approvals in synthetic workstation and microgrid workflows.

[**Try the decision explorer**](https://chelsea-19.github.io/CPQ-Harness-Bench/) · [Paper](paper/main.pdf) · [Study protocol](docs/PHASE91.md) · [120 replayable proposals](results/phase91/proposals.json) · [中文](README.zh-CN.md)

### v3.1 · Five policies on 180 new attempts

| Route · successes out of 60 | M-Full | + review | Rebuild | Legacy candidate | Selective | Selective rescued / lost vs + review |
|---|---:|---:|---:|---:|---:|---:|
| DeepSeek Flash | 42 | 45 | **47** | 29 | 45 | 1 / 1 |
| Gemini 3.5 Flash-Lite · Vertex AI | 30 | 35 | **44** | 27 | 37 | 3 / 1 |
| GPT-5.4 mini · ModelGo gateway | 17 | 24 | **47** | 29 | 24 | 1 / 1 |

**Rebuilding won on task completion.** Selective recovery kept refusals that a fresh solve could sometimes reverse. It lost one previously correct decision per route. None of its gains over the same review gate was significant after Holm adjustment. The gateway returned a model alias. Its backend snapshot is unverified.

The previous evaluator could accept invalid content when revision IDs matched. The [v3.0 results](docs/PHASE9.md) are historical. The public split has 1 review task in 40 and the withheld split has 12 in 20. Use [stratified results](results/phase91/report.json) when comparing policies. We refined the parser after seeing public failures. This is an exploratory study.

### Verify the study without API keys

Run from a source checkout with Python 3.10–3.12.

~~~sh
python -m pip install -e ".[dev]"
cpq-bench reproduce --offline
python -m pytest tests/test_selective91.py
~~~

[Inspect the policy](agents/selective.py) · [Check the audit](env/quote_audit.py) · [Reproduce or contribute a failure](docs/PHASE91.md) · [Earlier studies](docs/HISTORY.md)

## Five-Minute Quickstart (Zero API Keys)

```sh
python -m pip install -e ".[dev,demo]"
cpq-bench verify-data
cpq-bench validate-protocol
cpq-bench quickstart
python -m pytest -q
```

Launch the interactive Streamlit demo offline:

```sh
streamlit run demo/app.py
```

## Earlier cross-model evidence · before repair

Results below use the original implementations. Gemini failed to return a scorable output on one Fresh and one Microgrid attempt. Attempted counts include failures. Exact paired tests use complete pairs. The archived DeepSeek rows do not measure the 2.1 guard.

![Archived cross-model task success by model and suite](paper/figures/fig3_cross_model_tsr.svg)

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
python -m eval.report7
python -m scripts.publish_phase7 --check
python -m scripts.publish_phase8 --check
```

## Dataset & Licensing

- **Code**: MIT (`LICENSE`)
- **Synthetic Data**: `LICENSE-DATA` (with `THIRD_PARTY_NOTICES.md` for `docyx/pc-part-dataset` hardware attributes)
- **Citation**: See `CITATION.cff`

## Contributing

See `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, and `docs/ADDING_A_SCENARIO.md`.
