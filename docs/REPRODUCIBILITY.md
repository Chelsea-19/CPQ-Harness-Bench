# Reproducibility Guide

All offline verification, dataset integrity checks, statistical recomputations, and unit tests run without API keys:

```sh
python -m pip install -e ".[dev]"
cpq-bench verify-data
cpq-bench validate-protocol
cpq-bench artifacts --check-only
python -m eval.report3
python -m eval.phase3_table --check
python -m eval.report4 --check
python -m pytest -q
```
