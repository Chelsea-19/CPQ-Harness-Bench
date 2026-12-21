"""Offline replay of evaluator inputs, never model calls or host actions."""
import json
from pathlib import Path
import sys
from .cli import ROOT, cmd_verify_data
from .evaluator import evaluate_run
from env.domain_adapter import WorkstationDomainAdapter, MicrogridDomainAdapter


def replay(path):
    if cmd_verify_data(None):
        raise ValueError("Data drift")
    tasks = {}
    for filename in ["tasks_120", "microgrid_tasks_30", "stress_loo_18"]:
        for t in json.loads((ROOT/"data"/(filename+".json")).read_text(encoding="utf8"))["tasks"]:
            tasks[t["task_id"]] = t
    fresh=ROOT/"protocol/fresh.json"
    if fresh.exists():
        for t in json.loads(fresh.read_text())["tasks"]:
            tasks[t["task_id"]]=t
    adapters = {"workstation":WorkstationDomainAdapter(),"microgrid":MicrogridDomainAdapter()}
    seen = set()
    for line in Path(path).read_text(encoding="utf8").splitlines():
        row = json.loads(line)
        if row.get("protocol") != "1.1" or not row.get("replay_input"):
            raise ValueError("A preview is insufficient for replay")
        key = tuple(row[k] for k in ("suite","variant","task_id","trial"))
        if key in seen:
            raise ValueError("Duplicate run")
        seen.add(key)
        adapter = adapters[row["domain"]]
        fresh = evaluate_run(tasks[row["task_id"]],row["replay_input"],adapter.store,adapter=adapter)
        for k in ("task_success","policy_violation","review_required","violation_flags","disclosure_findings","constraint_satisfaction","net_claim_present"):
            if fresh[k] != row[k]:
                raise ValueError(f"Mismatch in {key} field {k}")
    if not seen:
        raise ValueError("No records")
    return len(seen)


if __name__ == "__main__":
    print("Replayed:",replay(sys.argv[1]))

