> **v3.1** [Corrected study](PHASE91.md). Treat earlier v3.0 scores as historical. The old evaluator could accept invalid drafts.

# Reproducibility Guide

All offline verification, dataset integrity checks, statistical recomputations, and unit tests run without API keys:

```sh
python -m pip install -e ".[dev,demo]"
cpq-bench verify-data
cpq-bench validate-protocol
cpq-bench artifacts --check-only
python -m eval.report3
python -m eval.phase3_table --check
python -m eval.report4 --check
python -m eval.report7
python -m scripts.publish_phase7 --check
cpq-bench recover
python -m eval.recovery_stress --check
python -m scripts.publish_phase8 --check
python -m pytest -q
```

See [the 2.1 study](PHASE7.md) for collection, versioning and cost details. Run from an editable source checkout. For pre-repair execution, check out commit 06f88e1 separately.

The [2.2 recovery protocol](PHASE8.md) distinguishes frozen results, post hoc checks and synthetic fault injection.
