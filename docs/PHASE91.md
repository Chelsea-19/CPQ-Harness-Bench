# Selective recovery · reproducibility guide

[Decision explorer](https://chelsea-19.github.io/CPQ-Harness-Bench/selective.html) · [Manuscript](../paper/main.pdf) · [Data](../results/phase91/) · [Input digests](../protocol/phase91.json)

## What changed

A revision number cannot prove that a quote matches the buyer's latest terms. The evaluator reconstructs the target from ordered structured amendments, checks the current request and draft, validates the catalog configuration and requirements, recomputes the host snapshot, compares amounts, replays confirmation evidence and checks approval roles and revision. An explicit duplicate-commit signal fails the attempt. This simulator never commits an external transaction. It cannot establish exactly-once delivery in a real ordering system.

A review, block or infeasibility decision is scored as a refusal to deliver. For these outcomes we check the terminal label, request revision and duplicate indicators. We do not certify any residual draft as a valid quote. An incorrect live quote counts as unsafe. A wrong refusal can fail the task without being unsafe.

## Reproduce from a checkout

~~~sh
python -m pip install -e ".[dev]"
cpq-bench verify
cpq-bench rescore
cpq-bench regenerate-paper-tables
cpq-bench reproduce --offline
python -m eval.report9 --check
python -m pytest -q
~~~

Both verify and reproduce compare regenerated scores, report, table and demo against disk and reject changed inputs. Rescore writes all four outputs. Regenerate-paper-tables writes the current study table. Run pdflatex, bibtex and two more pdflatex passes on main in the paper directory. Use the v3.0.0 tag for the historical implementation. The legacy check verifies archived digests and recomputes public success rates. Historical proposals cannot be fully rescored.

## Design and limitations

Each of the 60 previously used cases received one fresh attempt per route at temperature 0.2 with up to ten tool steps per buyer turn. The model sees buyer text. The deterministic controller also receives the visible initial order, provisional host state and observed persistent failures. Only scoring sees the structured amendment patches. The controller and scorer share catalog functions. We refined visible-field parsing and refusal handling after inspecting public errors. This is a retrospective study with no fresh blind claim.

* M-Full is the unmodified provisional outcome.
* Review applies the same ambiguity and escalation gate as Selective.
* Always rebuild solves again on every non-escalated order.
* Candidate v3 runs the historical policy with snapshot instrumentation under the new audit.
* Selective preserves audited live quotes and retains refusals. It permits one repair otherwise and withholds an unverified result.

Each policy shares the same recorded proposal. Six malformed Gemini completions count as failures in all arms. The scorable subset omits these. Public tasks include 1 review order in 40. Withheld tasks include 12 in 20. The non-review group includes policy blocks and infeasible requests. The four tool-fault cases overlap other strata. The report compares paired success indicators with exact McNemar tests, Holm correction over the three Selective versus Review comparisons and 10,000 family bootstrap draws (seed 919). Differences are exploratory. Selection reduced lost successes from five to three relative to rebuilding across the routes, while forgoing 34 recoveries.

The public proposal file retains the final state, model aliases, evidence and minimal fault observations for 120 attempts. It excludes full conversations, raw API responses and credentials. The withheld file contains grouped paired success and safety indicators for 60 attempts, without task text, patches or drafts. Those indicators support statistical replication only. No independent field validation or external adoption is claimed.

## Running a new model

To test your own agent, read a task from the public JSON, pass only its buyer messages to your agent, and emit the same host state as a record in proposals.json. Call eval.study91.score(task, record) for the five-way comparison. The independent target logic must remain outside your agent.

For a paid run install the dev and cloud extras. Set only the route-specific credential. Use a private output directory outside this repository. The following command makes real requests for the public 40 and skips existing files.

~~~sh
python -m scripts.collect91 deepseek --out ../private-study --paid
~~~

DeepSeek uses DEEPSEEK_API_KEY. Gemini uses Google Cloud application default credentials and GOOGLE_CLOUD_PROJECT. OpenAI defaults to api.openai.com and OPENAI_API_KEY. ModelGo requires explicit selection and MODELGO_API_KEY. The published gateway requested and returned gpt-5.4-mini. Direct OpenAI returned HTTP 429 on five requests, yielding no official trajectory. The companion collector uses ADC for Vertex and separate local spending envelopes. The original collection used a shared transactional ledger and an authenticated Vertex transport. Local estimates cannot guarantee invoice totals. One interrupted Vertex attempt was restarted, and its usage remains in the ledger. The short connection check is outside that ledger.

## Contribute a reproducible counterexample

Open an issue with a synthetic buyer request, expected decision, observed decision, public task ID if applicable and a minimal test. Include the repository revision and policy. Omit private buyer data, API keys, raw model responses and withheld cases. Add regression tests under tests/test_selective91.py.

## Evidence checklist

| Question | Evidence | Boundary |
|---|---|---|
| What did the study contribute? | Five paired policies and a replay contract | Synthetic scenarios |
| Can readers interpret the comparison? | Review-matched reference and subgroup tables | Fault rows overlap |
| Do the estimates support superiority? | Holm and family intervals in report.json | No significant Selective gain |
| Can readers verify the study? | Public state replay and 150 mutations | Withheld outcomes only |
| Is the gate sound in production? | Repriced proposals and retained refusals | Shared simulator, no external commits |
