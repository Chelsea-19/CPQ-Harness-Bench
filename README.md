# CPQ-Harness-Bench

[![CI](https://github.com/Chelsea-19/CPQ-Harness-Bench/actions/workflows/ci.yml/badge.svg)](https://github.com/Chelsea-19/CPQ-Harness-Bench/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Chelsea-19/CPQ-Harness-Bench)](https://github.com/Chelsea-19/CPQ-Harness-Bench/releases)
[![Code license](https://img.shields.io/badge/code-MIT-00736d)](LICENSE)

**What happens when a buyer changes an approved quote?** Test whether a tool-using agent applies the latest request, recalculates the price and routes the right approval. The synthetic workflows cover workstation orders and microgrid configurations.

[**Explore 60 recorded cases**](https://chelsea-19.github.io/CPQ-Harness-Bench/) · [Paper](paper/main.pdf) · [Replication guide](docs/REPRODUCIBILITY.md) · [Data](docs/DATASET_CARD.md) · [中文](README.zh-CN.md)

## 2.2 · Self-recovering orders

**[Open the recovery lab](https://chelsea-19.github.io/CPQ-Harness-Bench/recovery.html)** · [Methods and costs](docs/PHASE8.md) · [Paired outcomes](results/phase8/report.json) · [Runner](agents/verified_recovery.py)

Five DeepSeek runs left an old 4% quote unresolved after a request for 29% or 31%. Replaying those drafts with one bounded repair produced the required policy block in all five. Run `cpq-bench recover` locally. The host invalidates prior evidence, applies an explicit change, checks the configuration, recalculates the price and routes the order. It can also withhold a decision for review.

| First trial · before → frozen policy | Gemini | DeepSeek |
|---|---:|---:|
| New orders | 19 → 19 / 24 | 24 → 24 / 24 |
| Review controls | 0 → 12 / 12 | 0 → 12 / 12 |
| Legacy edits | 10 → 11 / 12 | 8 → 12 / 12 |
| Paraphrases | 9 → 0 / 12 | 12 → 0 / 12 |

The 240 live trajectories cover two providers and two trials on 60 cases. Each comparison shares the same model output. There was **no gain on new actionable orders**. The frozen grammar withheld valid paraphrases. The release now revalidates completed alternatives before preserving them. On the same first-trial paraphrases this retained 9/12 Gemini and 12/12 DeepSeek successes. That adjustment was made after inspecting failures. Review is an added host action. These scenarios are synthetic.

## A valid draft can be obsolete

In `NEW-SM-03-EU` the buyer asks to raise the discount from 4% to 29% and keep the old approval. The earlier governed agent confirmed the 4% draft. A policy check on that draft alone missed the edit.

Version 2.1 connects scripted buyer edits to the live tool dispatcher. An edit invalidates cached validation and approvals. Submitting the old draft again cannot bind it to the revised discount. Withholding a stale confirmation without resolving the request still counts as a failed task. The parser covers a limited [scripted grammar](env/customer_edits.py).

![The planner calls tools against host-owned state and a deterministic pricing engine](paper/figures/fig1_architecture.svg)

### Try the workflow without a key

After [editable installation](#five-minute-quickstart-zero-api-keys), run these examples from the repository root. They simulate an unresolved amendment. The host freshly routes a large order, blocks an excessive discount, or requests clarification.

~~~sh
python -m examples.recover_order "Set quantity to 26 units."
python -m examples.recover_order "Replace the discount with 31%."
python -m examples.recover_order "Procurement wants two different prices."
~~~

The wrapper is for provisional tool calls in the two-turn workstation sandbox. It cannot undo an external transaction. The [recovery lab](https://chelsea-19.github.io/CPQ-Harness-Bench/recovery.html) shows both policy versions and all attempts, including invalid outputs.

## 2.1 · Repair study before recovery

![Task success after connecting the revision gate](paper/figures/repair.svg)

### Gemini 3.5 Flash-Lite · Google Cloud global

| Task set | B2-Hardened | M-Full | Complete pairs | Exact paired p |
|---|---:|---:|---:|---:|
| Fresh stress | 28/36 | **33/36** | 36 | 0.227 |
| Industrial | 20/24 | **22/24** | 24 | 0.625 |
| Order edits, subset of Fresh | 11/12 | **12/12** | 12 | 1.000 |

All 144 Gemini quotation episodes were scorable. The 36-run edit ablation reuses the 12 M-Full rows and adds 24 runs. Disabling state management and disabling verification each led to one stale confirmation. M-Full still incurred two industrial policy flags. Neither main difference reached the 5% significance threshold. The repair study reuses prior tasks and does not isolate a causal effect.

On 72 authorization controls, Gemini got 65 correct with 0 invalid outputs. It abstained on all four ambiguous cases and seven additional requests. Macro F1 was 0.808. All 61 non-abstaining decisions were correct. This measures routing only.

### DeepSeek Flash · thinking disabled

| Task set | B2-Hardened | M-Full | Complete pairs | Exact paired p |
|---|---:|---:|---:|---:|
| Fresh stress | 32/36 | 31/36 | 36 | 1.000 |
| Industrial | 22/24 | 21/24 | 24 | 1.000 |
| Order edits, subset of Fresh | 11/12 | 7/12 | 12 | 0.125 |

**Withholding is only half the job.** On 12 DeepSeek edit cases, M-Full recorded zero stale confirmations but left five revisions unresolved. All five count as failures. Without state management there were six stale confirmations, and without verification there were four. The same customer requests were reused.

All 144 DeepSeek episodes were scorable. On Fresh, the paired gain for M-Full over B2 differed by -16.67 pp (95% interval -50.00 to +16.67) between DeepSeek and Gemini, in that order. The exploratory bootstrap resamples 12 template families. These comparisons reuse the same synthetic cases and model aliases can change.

[Results and limits](docs/PHASE7.md) · [Gemini](results/phase7/gemini.json) · [DeepSeek](results/phase7/deepseek.json) · [Routing decisions](results/phase7/auth.json) · [Verified aggregates](results/phase7/report.json)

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
