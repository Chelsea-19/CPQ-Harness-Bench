import json
import pytest
from eval.replay import replay
from eval.cli import ROOT
from eval.evaluator import evaluate_run
from env.domain_adapter import WorkstationDomainAdapter


def test_roundtrip(tmp_path):
    adapter = WorkstationDomainAdapter()
    task = json.loads((ROOT/"data/tasks_120.json").read_text(encoding="utf8"))["tasks"][0]
    raw = dict(declared_outcome="FAILED",agent_messages=["Sorry"])
    row = dict(evaluate_run(task,raw,adapter.store,adapter=adapter),
               protocol="1.1",suite="demo",variant="unit",trial=1,replay_input=raw)
    f = tmp_path / "test.jsonl"
    f.write_text(json.dumps(row))
    assert replay(f)==1
    row["task_success"] = not row["task_success"]
    f.write_text(json.dumps(row))
    with pytest.raises(ValueError,match="Mismatch"):
        replay(f)
    with pytest.raises(ValueError,match="preview"):
        replay(ROOT/"results/legacy.jsonl")

