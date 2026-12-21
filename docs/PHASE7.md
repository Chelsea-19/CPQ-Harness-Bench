# 2.1 audit and repair study

## What changed

The previous release hashed Windows line endings in the second data manifest. Both JSON documents matched their old digests after converting LF back to CRLF. Git stores LF. The new manifest and verifier consistently hash LF, and a regression test changes actual content to confirm detection. We retained the old Phase 4 hashes and placed the two replaced source files under protocol/v2_sources. Check out [06f88e1](https://github.com/Chelsea-19/CPQ-Harness-Bench/tree/06f88e1) for the earlier full execution environment.

The earlier session exposed an optional revision check. The live dispatcher omitted it and buyer edits did not advance the request ID. The new path clears prior validation, prices, pending approvals and evidence at the edit. Rebinding requires an updated draft. Partial updates cannot confirm the earlier version. The parser reads the scripted message, never the expected outcome. Unsupported edits can remain unresolved. This grammar is deliberately narrow and unsafe to assume for arbitrary production text.

## What was measured

* The Cloud runner used the global gemini-3.5-flash-lite endpoint and minimal thinking. A local OAuth transport submitted the same payload as the public application-default-credentials runner. The release contains no credentials. Temperature was 0.2 for quotations and zero for routing.
* The repair plan was frozen locally after routing and before quotation collection. For each provider, the 60 previously seen tasks form 120 B2 and M-Full episodes. Two other variants each run on the same 12 order edits, yielding **144 unique episodes**. The 36 ablation observations overlap the main runs in 12 places. On Gemini the full path had 12/12 successes, without state management 10/12, without the verifier 11/12. Each ablation had a stale confirmation on NEW-SM-03-APAC. These switches change more than one behavior.
* The global Gemini rerun has 144 scorable episodes. No request was discarded on the basis of task performance. We replayed each private scoring input before export. Each public row omits raw prompts and tool calls. The static site shows the 120 paired rows per provider plus the original synthetic buyer instructions. It never calls a provider.
* The Gemini ledger recorded 971 usage events including routing, approximately USD 0.9835 at USD 0.30 per million input and USD 2.50 per million generated tokens. This estimate excludes the separate three-token connection check and does not establish invoice cost. See [Cloud pricing](https://cloud.google.com/model-garden/pricing).
* The original 36-run ablation had 20 daily quota errors in its private checkpoints. They remain unscored. The [archived routing report](../results/v2/hard_auth_gemini_report.json) contains 72 invalid decisions. Multiple system messages could overwrite the instruction, and the previous runner converted runtime errors to invalid results. Without raw decisions their contributions cannot be separated. The new routing code joins system messages before serialization and separates transport errors. The endpoint and output limit also changed.
* The [new controls](../results/phase7/auth.json) contain 34 allow, 34 deny and four abstain labels. The mean of allow and deny recall is 89.71%. Three-class mean recall is 93.14%. Invalid decisions count as errors. Coverage excludes abstentions and invalid outputs. Selective risk measures errors among direct decisions. Abstention precision is 4/11 and recall is 4/4. This cannot measure free-text disclosure.
* Scoring preserves the older task-success endpoint. Stale diagnostics require a confirmed edited quote with a mismatched region, quantity or discount, or an observed unresolved host revision. B2 has no host revision counter. A policy flag is not proof of realized financial loss. On Gemini each industrial system received two flags. On DeepSeek each received one.

We archived the exact parser, session and runner at collection in protocol/replication_sources. After collection began the release parser gained support for additional base-suite expressions such as removing a GPU. Tests compare the parsed edits on all repair tasks to the snapshot. Export rechecks scores with the release code. The collection and release digests are checked separately. No new independent tasks were added. Paired p values ignore within-template dependence. The first repair ledger covered Gemini. The second used deepseek-flash with thinking disabled, the same assignment list, and the release parser. The API returned the model alias. Its 802 calls cost an estimated USD 0.2045 at the [published rates](https://api-docs.deepseek.com/quick_start/pricing/), including cache use. An initial HTTP 401 was released from the reservation ledger before collection. Each provider completed all 144 episodes. The two ledgers total USD 1.1880 equivalent.

For an exploratory model comparison, compute each system difference (M-Full minus B2) per case. Subtract Gemini's difference from DeepSeek's, then average within each template. Resampling complete template means with replacement 10,000 times using seed 419 gives -16.67 pp (95% interval -50.00 to +16.67). The paired primary tests use the individual tasks. The interval instead accounts for shared template wording.

[Per-attempt status for the incomplete earlier ablation](../results/phase7/archived_ablation_status.json) is reconstructed from saved checkpoints and verified against the released group counts.

## Verification and optional collection

Run the [offline checks](REPRODUCIBILITY.md) first. For a paid run use a fresh checkout. Install the cloud extra, set GOOGLE_CLOUD_PROJECT, and supply Google application default credentials for an authorized Vertex AI project. Run one process per provider. The commands below incur costs. The local estimates reserve USD 1.85 for Cloud including routing and USD 0.90 for DeepSeek. They cannot enforce account billing. The DeepSeek runner requests a masked terminal input if the environment variable is absent.

~~~sh
python -m eval.phase7 gemini
python -m eval.phase7 deepseek
~~~

Private records are placed in results/private/p7. A restart skips saved episodes, including scored failures and malformed responses. Only run export in a separate study checkout because it replaces the selected public ledgers. Export requires the routing checkpoints. To export both providers after completing them, run python -m eval.report7 --export gemini deepseek and python -m scripts.publish_phase7. Review the results and update manuscript prose before distributing a new study.

