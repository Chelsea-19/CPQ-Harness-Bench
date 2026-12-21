"""Extra, single-endpoint check. Run after the main stages."""
from . import phase3
from agents.gemini import Budget


def run(workers):
    old_out, old_budget = phase3.OUT, phase3.Budget
    main = Budget(old_out / "usage.jsonl")
    remaining = min(2.50, main.limit - main.amount)
    if remaining <= 0:
        raise RuntimeError("Main ledger exhausted")
    try:
        phase3.OUT = phase3.ROOT / "results/private/cloud_repeat"
        phase3.Budget = lambda path: Budget(path, limit=remaining)
        phase3.execute("fresh", workers)
    finally:
        phase3.OUT, phase3.Budget = old_out, old_budget
