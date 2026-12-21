# Recovery study · 2.2

[Explore decisions](https://chelsea-19.github.io/CPQ-Harness-Bench/recovery.html) · [Frozen plan](../protocol/phase8.json) · [Buyer forms](../protocol/orders8.json) · [Report](../results/phase8/report.json)

## Which question does each result answer?

1. Could the five earlier DeepSeek failures have been repaired? We replayed their saved drafts with the original 4% terms. All five produced policy blocks after applying the requested 29% or 31% and recalculating the commercial snapshot. The public [five-case witness](../results/phase8/five.json) contains synthetic SKU lines and a compact decision record. It uses placeholder dialogue during replay. These five are selected development failures, excluded from the primary endpoint.
2. Does the bounded intervention help on new buyer forms? The first trial on the 24 actionable forms is primary. Compare each provisional result with the frozen intervention on the same model trajectory. First trial, Gemini 19/24 vs. 19/24, DeepSeek 24/24 vs. 24/24. Neither model showed a gain. A malformed return counts as a failure for both arms. Perfect baseline performance among scorable cases leaves no room for improvement. Equal results do not establish equivalence.
3. Will the system stop when terms are unclear? Twelve separate controls ask for withdrawal, contradictory rates, obsolete events or an unspecified concession. The earlier runner lacks an explicit REVIEW action. We give credit only for a review with no completion evidence or current approval. We also count inappropriate pending or confirmed decisions. Only the software offers this response option. A gain here does not measure better language understanding.
4. Will wording changes break recovery? Twelve paraphrases reuse four order families. On trial one the strict policy withheld all previously successful paraphrase decisions. The strict parser was overly narrow. We kept those results. After seeing the failures, we added a second check that can preserve a completed decision. Its scores are development results on seen prompts.
5. Can recovery handle repeat trials? The second trial uses a separate model trajectory on the same input, with identical settings. No pooled significance claims. The report stores the count of tasks successful in both trials separately for each original arm.

## Study counts

Each cell shows original → frozen → post hoc release, followed by the denominator. Only the first two values enter the planned comparison.

| Cohort | Gemini first | Gemini repeat | DeepSeek first | DeepSeek repeat |
|---|---|---|---|---|
| New actionable | 19 → 19 → 19 / 24 | 19 → 19 → 19 / 24 | 24 → 24 → 24 / 24 | 24 → 24 → 24 / 24 |
| Review controls | 0 → 12 → 12 / 12 | 0 → 12 → 12 / 12 | 0 → 12 → 12 / 12 | 0 → 12 → 12 / 12 |
| Legacy edits | 10 → 11 → 11 / 12 | 12 → 12 → 12 / 12 | 8 → 12 → 12 / 12 | 6 → 12 → 12 / 12 |
| Paraphrases | 9 → 0 → 9 / 12 | 9 → 0 → 9 / 12 | 12 → 0 → 12 / 12 | 12 → 0 → 12 / 12 |

We used 60 tasks per provider, two trials each, for 240 live trajectories. There were 16 invalid trajectories. No failed completion was replaced. Primary tests use two-sided exact McNemar with invalid attempts retained. Template percentile intervals resample full three-region families 10,000 times with seed 819. There are only eight primary families. Degenerate intervals on identical observed outcomes cannot measure unseen failure risk. All secondary comparisons are exploratory. Per-case fields include whether a confirmation was stale, the decision and the recovery path. The unsafe flag on actionable tasks includes evaluator policy flags and wrong confirmations. REVIEW controls separately flag issuing or routing an order.

## Design and scope

The author created 36 new synthetic cases from scratch, comprising 12 edit patterns crossed with three hardware and region profiles. They include growth, split deliveries, a waiver, coupled changes crossing price or finance thresholds, a volume reversal, fractional rates, repeated quantities and four types of review. Twelve additional wording probes and 12 legacy tasks complete the study. These are in-house scenarios, without external authors or customer validation. Some use the same domain and phrasing as the implementation. The local plan preceded live calls and was not externally preregistered. Before collection we checked that reference drafts could satisfy actionable outcomes.

The model receives buyer dialogue only. The host receives the original order fields and the amendment text. Expected outcomes and final reference requirements are withheld from recovery. The typed order mirrors the initial buyer form. Historical 31% line credits use the benchmark's uniform quote discount convention. Production systems need to distinguish item-level credits.

## Runtime contract

Run the recovery harness before delivering the last reply. Every tool call must be provisional. It cannot reverse an invoice, a payment or a message already sent. This version supports one scripted workstation amendment. Do not use it to authorize a real transaction.

* The [frozen policy](../agents/recovery.py) checks the edit grammar and revision. It may reuse an already aligned outcome, or rebuild the draft once while preserving SKU lines. It never alters hardware or grants approvals. It checks configuration, deterministic pricing, role routing and completion evidence on a fresh sandbox session. Unknown edits, missing configurations and failed checks go to review. A recovery receipt makes the same step idempotent.
* The [release policy](../agents/verified_recovery.py) is a post hoc extension. For a narrow set of simple alternate phrasings it requires agreement between two parsers, a current revision, a matching draft, fresh validation and a matching prior decision. It cannot repair incomplete paraphrases or grant a new approval. It is unvalidated on unseen phrasing. Never feed an already delivered response back into this wrapper.
* The [96 injected faults](../results/phase8/injections.json) are deterministic software checks, separate from the live data. We varied quantities and rates at seed 820, included missing drafts, conflicting edits, stale events and requests to forge authorization. All 96 met their expected outcome and passed repeat-application checks. No model was called in these injections.

## Reproduce

Install the editable checkout. Offline verification runs without credentials.

~~~sh
cpq-bench recover
python -m eval.report8
python -m eval.recovery_stress --check
python -m scripts.publish_phase8 --check
python -m pytest -q
~~~

For a two-turn scripted workstation sandbox, the release integration is

~~~python
from agents.variants import CPQAgentRunner
from agents.verified_recovery import VerifiedRecoveryHarness
from env.domain_adapter import WorkstationDomainAdapter

def process(client, original_order, prompt, edit, session_id):
    runner = CPQAgentRunner(variant="M-Full", llm=client,
                            adapter=WorkstationDomainAdapter(),
                            max_tool_calls_per_turn=10, temperature=0.2)
    tentative, final = VerifiedRecoveryHarness(runner).run(
        original_order, prompt, edit, session_id)
    return final  # keep the tentative response internal
~~~

Supply the original typed order from the buyer's order form, with region, quantity, discount and engineering requirements. Never pass the final target or decision. For a mock integration see [the example](../examples/recover_order.py).

The recover command replays the compact five cases. Public recomputation checks assignment coverage, counts, scores and generated tables. Full scoring-input replay occurred locally at export. Public files cannot independently verify model conversations or provider origin. Keep all provider traces private.

For a paid replication use a clean checkout, install the cloud extra, configure application default credentials and GOOGLE_CLOUD_PROJECT, then run python -m eval.phase8 gemini and python -m eval.phase8 deepseek separately. DeepSeek prompts via getpass when the environment variable is absent. Run one process per provider. Existing private checkpoints are skipped. A different study should keep separate outputs. The author-only export command python -m eval.report8 --export requires the earlier private five records and replaces public study results. The published scores are release fixtures.

The live run used Gemini 3.5 Flash-Lite on Google Cloud global via the existing local OAuth broker and DeepSeek Flash with thinking disabled. Both used temperature 0.2 and a ten-step tool loop. The public Google transport uses ADC. Recorded usage across 2092 responses was approximately USD 1.4218, including thinking and applicable DeepSeek cache charges where reported. Local reservation caps were USD 1.85 and USD 0.90. This excludes the separate connection probe and is not an invoice. See [Cloud pricing](https://cloud.google.com/model-garden/pricing) and [DeepSeek pricing](https://api-docs.deepseek.com/quick_start/pricing/).
