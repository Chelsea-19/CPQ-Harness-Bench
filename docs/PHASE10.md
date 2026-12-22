# Adaptive recovery · v3.2

[Interactive study](https://chelsea-19.github.io/CPQ-Harness-Bench/) · [Data](../results/phase10/) · [Integrations](../integrations/) · [Paper](../paper/main.pdf)

## Study boundaries

We published the [controller and design](https://github.com/Chelsea-19/CPQ-Harness-Bench/commit/86d0611) before writing a standalone Python generator. The [next commit](https://github.com/Chelsea-19/CPQ-Harness-Bench/commit/37b3f03) locked the generator and order digests before inference. Generation used a separate interpreter, a random seed and no imports from benchmark logic. The seed is in orders.json. We checked 72 distinct IDs, 36 complete pairs, review intent and absence of normalized initial-prompt matches with the previous 60 tasks. This is internal prospective separation. No independent human panel or external company authored these tasks. The domains reuse some amendment patterns. The released suite is now public and unsuitable as a future unseen holdout.

Every model saw the initial prompt and ordered buyer messages. The deterministic host also received the initial order, provisional state and observed persistent tool errors. Structured patches and intent annotations were reserved for evaluation. The controller has no provider-specific routing. Its output remains provisional. The simulator cannot provide exactly-once guarantees for a real purchase.

## Reproduce the study

Use a Python 3.10–3.12 source checkout. No credentials are needed.

~~~sh
python -m pip install -e ".[dev]"
python -m eval.phase10 replay --route deepseek --task T10-G01-1
python -m pytest tests/test_adaptive.py
python -m eval.phase10 verify
~~~

The verification command checks frozen input digests, reruns 216 proposals under five policies plus a separately labelled guard, recomputes group statistics and compares the generated table and browser payload. The build command writes regenerated outputs. The tests regenerate the suite from its seed. Running the experiments live is optional and nondeterministic. The public companion scripts.collect10 uses local ADC on Vertex and separate spending envelopes. Use a new private output path outside the repository, a single provider and explicit --paid. See [credential setup](PHASE91.md). The study used one shared SQLite ledger with conservative reservations, Google Cloud global, DeepSeek non-thinking and the ModelGo alias gpt-5.4-mini. The gateway backend is unverified. All 216 minimized host records are available. Full provider transcripts, request identifiers and credentials are excluded.

## Interpretation

Each row in scores.json contains the five frozen outcomes and one post hoc check. Success requires the reference terminal decision and the relevant host contract. A risky live quote fails even if its revision numbers match. The selective baseline preserves provisional refusals. Adaptive challenges them once and revalidates a replacement. Rebuild repeats the solve for every order that did not trigger the common escalation rule. Each model's 72 attempts share their proposals across policies. No extra model requests are made by recovery. An intervention is a local routing attempt and is not a measured latency saving.

Thirteen malformed Gemini attempts count as failures in all arms. The primary exact paired tests compare Adaptive against Selective. Only the ModelGo comparison survived Holm adjustment. The confidence intervals resample paired families 10,000 times with seed 1010. Related wording across domains can reduce effective diversity. Results by domain, fault and review status are descriptive. Use the scorable group for the Gemini sensitivity check.

### Two instructive failures

* **T10-G01-1** illustrates the warranty ambiguity. A two-year request can be an exact term or a lower bound. The simulator can supply a longer EU service plan, while the frozen reference treats the request as infeasible. A reference disagreement is not proof of a real regulatory breach.
* **T10-G10-1** asks for solar capacity to fall to zero while the installation still requires it. The host can preserve hardware satisfying the original request. The updated guard checks for required zero quantities before delivery.

The sensitivity group excludes 16 warranty-disputed orders on each route. The separate guarded action asks for clarification on a warranty conflict and blocks explicit zero requirements. It recorded no unsafe proposals on these data. The guard was written after inspecting failures and has no new blind evidence.

## Research audit

| Question | Evidence | Limit |
|---|---|---|
| Did the rule change after lock? | Frozen controller and input manifest | New guard is exploratory |
| Are comparisons readable? | Per-task transitions, matched model outputs | No inference across routes |
| Is the gain general? | Exact tests and paired family intervals | Only one route significant |
| Can others reproduce it? | Public proposals, generator, CLI, two SDK examples | Provider provenance is self-reported |
| Can it be deployed safely? | Conflicting warranty and zero-capacity cases | External validation still required |
