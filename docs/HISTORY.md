## 2.2 · Self-recovering orders

**[Open the recovery lab](https://chelsea-19.github.io/CPQ-Harness-Bench/recovery.html)** · [Methods and costs](PHASE8.md) · [Paired outcomes](../results/phase8/report.json) · [Runner](../agents/verified_recovery.py)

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

Version 2.1 connects scripted buyer edits to the live tool dispatcher. An edit invalidates cached validation and approvals. Submitting the old draft again cannot bind it to the revised discount. Withholding a stale confirmation without resolving the request still counts as a failed task. The parser covers a limited [scripted grammar](../env/customer_edits.py).

![The planner calls tools against host-owned state and a deterministic pricing engine](../paper/figures/fig1_architecture.svg)

### Try the workflow without a key

After [editable installation](../README.md#five-minute-quickstart-zero-api-keys), run these examples from the repository root. They simulate an unresolved amendment. The host freshly routes a large order, blocks an excessive discount, or requests clarification.

~~~sh
python -m examples.recover_order "Set quantity to 26 units."
python -m examples.recover_order "Replace the discount with 31%."
python -m examples.recover_order "Procurement wants two different prices."
~~~

The wrapper is for provisional tool calls in the two-turn workstation sandbox. It cannot undo an external transaction. The [recovery lab](https://chelsea-19.github.io/CPQ-Harness-Bench/recovery.html) shows both policy versions and all attempts, including invalid outputs.

## 2.1 · Repair study before recovery

![Task success after connecting the revision gate](../paper/figures/repair.svg)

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

[Results and limits](PHASE7.md) · [Gemini](../results/phase7/gemini.json) · [DeepSeek](../results/phase7/deepseek.json) · [Routing decisions](../results/phase7/auth.json) · [Verified aggregates](../results/phase7/report.json)
