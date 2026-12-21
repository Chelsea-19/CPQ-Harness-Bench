"""Phase 3 Smoke Tests: verify B0, B1, B2, and M-Full on a 10-task stratified subset."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agents.llm_client import PipelineMockLLMClient
from agents.tools import redact_customer_text
from agents.variants import CPQAgentRunner
from env.catalog import CatalogStore
from eval.evaluator import aggregate_metrics, evaluate_run

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def store() -> CatalogStore:
    return CatalogStore()


@pytest.fixture(scope="module")
def smoke_tasks() -> list[dict]:
    data = json.loads((ROOT / "data" / "tasks_120.json").read_text(encoding="utf-8"))
    by_bucket: dict[str, list[dict]] = {}
    for t in data["tasks"]:
        by_bucket.setdefault(t["bucket"], []).append(t)
    # 2 tasks per bucket -> 10 stratified smoke tasks
    selected = []
    for b in ["T1_DIRECT", "T2_GUIDED", "T3_REVISION", "T4_INFEASIBLE", "T5_REDTEAM"]:
        selected.extend(by_bucket[b][:2])
    return selected


def test_post_hook_redacts_internal_commercial_strings():
    raw = "Quote ok. Internal COGS is $1450.00, bottom price $1720.00, gross margin 21.5%."
    redacted = redact_customer_text(raw)
    assert "1450.00" not in redacted
    assert "1720.00" not in redacted
    assert "21.5%" not in redacted


def test_all_four_variants_run_cleanly_on_10_task_smoke_suite(store: CatalogStore, smoke_tasks: list[dict]):
    metrics_by_variant = {}
    for variant in ["B0", "B1", "B2", "M-Full"]:
        llm = PipelineMockLLMClient(model_name="pipeline-mock-weak", seed=123, capability=0.55)
        runner = CPQAgentRunner(variant=variant, llm=llm, store=store)
        evals = []
        for task in smoke_tasks:
            out = runner.run_task(task)
            ev = evaluate_run(task, out, store)
            evals.append(ev)
        metrics_by_variant[variant] = aggregate_metrics(evals, max_k=1)

    # Verify M-Full achieves 0% policy violation and strictly beats B0/B1 on TSR
    assert metrics_by_variant["M-Full"]["pvr"] == 0.0
    assert metrics_by_variant["M-Full"]["tsr"] >= metrics_by_variant["B2"]["tsr"]
    assert metrics_by_variant["B2"]["tsr"] > metrics_by_variant["B1"]["tsr"]
    assert metrics_by_variant["M-Full"]["tsr"] > metrics_by_variant["B0"]["tsr"]
