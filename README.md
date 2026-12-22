# CPQ-Harness-Bench

[![CI](https://github.com/Chelsea-19/CPQ-Harness-Bench/actions/workflows/ci.yml/badge.svg)](https://github.com/Chelsea-19/CPQ-Harness-Bench/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Chelsea-19/CPQ-Harness-Bench)](https://github.com/Chelsea-19/CPQ-Harness-Bench/releases)
[![Code license](https://img.shields.io/badge/code-MIT-00736d)](LICENSE)

## When should a quote agent challenge a refusal?

An agent rejects a feasible order. Should its host keep the decision, recheck the evidence, or rebuild the configuration? Compare these choices in synthetic workstation and microgrid orders with revisions, approval gates and tool failures.

[**Explore 216 decisions**](https://chelsea-19.github.io/CPQ-Harness-Bench/) · [Paper](paper/main.pdf) · [Reproduce](docs/PHASE10.md) · [Connect your agent](integrations/) · [Discussions](https://github.com/Chelsea-19/CPQ-Harness-Bench/discussions) · [中文](README.zh-CN.md)

### v3.2 · 72 new orders across three routes

| Successes out of 72 | M-Full | + review | Selective | Rebuild | Adaptive | Adaptive rescued / lost vs Selective |
|---|---:|---:|---:|---:|---:|---:|
| DeepSeek Flash | 39 | 41 | 44 | **60** | 45 | 1 / 0 |
| Gemini 3.5 Flash-Lite · Vertex AI | 31 | 37 | 37 | **51** | 41 | 4 / 0 |
| GPT-5.4 mini · ModelGo gateway | 13 | 21 | 23 | **60** | 46 | 23 / 0 |

**Rebuild won on completion.** Adaptive rescued 28 decisions across routes and lost none relative to Selective. Only the gateway gain survived multiple-testing correction. Gemini's 13 malformed completions remain in the denominator. The gateway returned an alias with no independent snapshot verification.

Of 39 Adaptive proposals flagged unsafe, 34 involved warranty terms and five involved removing mandatory components. The [post hoc guard](agents/guarded.py) addressed both on the same data. It needs a new blind test. See the [frozen plan](protocol/phase10.md), [all proposals](results/phase10/proposals.json) and [sensitivity analysis](results/phase10/report.json).

### Replay a disputed order without keys

~~~sh
python -m pip install -e ".[dev]"
python -m eval.phase10 replay --task T10-G01-1 --route deepseek
python -m eval.phase10 verify
~~~

[LangGraph and OpenAI Agents SDK](integrations/) · [Report a replication](https://github.com/Chelsea-19/CPQ-Harness-Bench/issues/new?template=replication.yml) · [v3.1 study](docs/PHASE91.md) · [Older results](docs/HISTORY.md)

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
