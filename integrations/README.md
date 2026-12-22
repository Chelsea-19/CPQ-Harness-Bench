# Bring a quote agent

Use a source checkout. Install the benchmark in one environment and the two frameworks in a second environment. Both the OpenAI SDK and this research repo use a top-level Python package named agents. A subprocess keeps their imports separate and forwards only the synthetic proposal and task ID.

~~~sh
python -m pip install -e ".[dev]"
export CPQ_PYTHON="$(python -c 'import sys; print(sys.executable)')"
python -m venv ../cpq-frameworks
../cpq-frameworks/bin/python -m pip install -r integrations/requirements.txt
../cpq-frameworks/bin/python integrations/langgraph_replay.py
../cpq-frameworks/bin/python integrations/sdk_replay.py
~~~

PowerShell users can set `$env:CPQ_PYTHON = (Get-Command python).Source` and use `../cpq-frameworks/Scripts/python.exe`. Run the files directly with PYTHONPATH unset. The LangGraph example routes an audited order to review or archive. The OpenAI Agents SDK example invokes the decorated tool through its local tool context. Neither example starts an LLM or needs API credentials. Use these for offline evaluation only. The scorer returns benchmark labels, which must stay outside the inference loop.

## Language-independent protocol

~~~sh
python -m eval.phase10 replay --task T10-W16-1 --route deepseek
echo '{"declared_outcome":"FAILED","request_revision_id":2}' | python -m eval.phase10 score --task T10-W16-1
~~~

Pass a single JSON object on stdin (up to 64 KiB). The same interface works with check_order(task_id, proposal) in bridge.py. Supported routes for replay are deepseek, gemini and modelgo.

1. Use only initial_prompt and the ordered customer messages when running your agent. Reserve structured amendments, review intent and scoring outputs for the evaluator.
2. Collect the final host state with BlindMultiTurnRunner and minimize it with eval.record91.minimize. Use the proposal member of a public record as the schema example. A live quote needs actual catalog lines, revisions, host price and snapshot, roles and, for a confirmation, evidence. A model's text cannot stand in for the host state.
3. Score after the proposal is frozen. Read outcomes.baseline for your original result and outcomes.adaptive for the paired intervention. Decisions, safety flags and reason explain the transition. Use trusted local fixtures only.
4. Report successes, all attempted cases including errors, policy version, exact route and cost. Keep any tuned cases separate from prospective results.

[Share an independent run](https://github.com/Chelsea-19/CPQ-Harness-Bench/issues/new?template=replication.yml) · [Discuss a conflicting policy](https://github.com/Chelsea-19/CPQ-Harness-Bench/discussions)

Only consented independent reports with a reproducible command and a public result may be listed as external replications. Maintainer CI, SDK smoke tests and issue counts do not establish adoption.
