# CPQ-Harness-Bench

**Can a quoting agent revise an order without carrying forward an obsolete approval?** This research sandbox tests compatibility, decimal prices, approval routing and disclosure in multi-turn enterprise sales simulations. Version 1.2 adds live Gemini measurements and a single-endpoint repeat under the v1.1 scoring rules.

**One failure worth inspecting** · In [NEW-SM-03-EU](protocol/fresh.json), the buyer raised a 4% discount to 29%. The governed system confirmed the original draft. A final-state check can accept a valid old quote while missing a required block on the latest request.

[Paper](paper/main.pdf) · [Gemini results and replication](docs/PHASE3.md) · [中文实验报告](docs/Phase3-ZH.md) · [Data](docs/DATASET_CARD.md) · [Legacy audit](results/audit.json) · [Terms](THIRD_PARTY_NOTICES.md)

## Reproduce without a model

Use a source checkout and an isolated Python 3.11 environment. The data paths require editable installation. No credentials are needed.

```sh
python -m pip install -e ".[dev]"
cpq-bench verify-data
python -m eval.privacy
python -m pytest -q
cpq-bench artifacts --check-only
python -m eval.report3
python -m eval.phase3_table --check
```

To refresh the Gemini table run `python -m eval.phase3_table`. To refresh the legacy tables and aggregate JSON run `cpq-bench artifacts`. Inside paper/ run pdflatex main.tex, bibtex main, then pdflatex twice. Changes to the task files invalidate the checksums. Review the change and version the benchmark before updating the manifest.

## Results by evidence type

| Evidence | Hardened solver | Governed harness | Interpretation |
|---|---:|---:|---|
| Gemini, 36 new scenarios | 29/36 | 34/36 | 35 scorable pairs, exact p=0.070 |
| Gemini, cloud repeat | 27/36 | 36/36 | 36 scorable pairs, exact p=0.004 |
| Archived workstation | 39/40 | 39/40 | Paired success p=1 |
| Archived microgrid | 29/30 | 30/30 | Paired success p=1 |
| Archived stress | 14/18 | 18/18 | p=0.125. Three disputed flags |
| New scripted faults | Not tested | 12/18 | Zero policy flags under these faults |

The 777 legacy episodes share one model label. Their labels remain frozen. The 90 offline fault trials test five harness configurations. The 60 new authorization cases test routing decisions separately. Constant denial scores 50% balanced accuracy. The Gemini rows count malformed completions as failed attempts. The repeat reuses the same scenarios. The older DeepSeek records use a different scorer.

## Where to start

* `env/domain_adapter.py` connects domain validation, solving, pricing and workflow state.
* `agents/variants.py` runs the planner and records customer messages. The hosted state can override model declarations.
* `eval/disclosure.py` checks direct numeric matches. Review cases do not earn success. A zero flag count cannot prove absence of leaks.
* `eval/privacy.py` accepts a callable on a message list. Use evaluate(decide, "unknown") for blind routing and evaluate(decide, "known") to check compliance with explicit permissions.
* `python -m eval.replay results/private/v11_NAME/records.jsonl` compares saved scoring inputs to the recorded decisions. It cannot recover provider calls from old previews.

Use only synthetic requests. Do not use this benchmark to approve purchases, engineer equipment or certify compliance. Keep provider traces private. See CONTRIBUTING.md before reporting a reproduction.
