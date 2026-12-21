"""Additional Phase 9 offline tests: WorkflowSessionV3, FaultInjectingDispatcher, BlindMultiTurnRunner, StateConsistency, FailureTaxonomy, BudgetV3 concurrency."""

from __future__ import annotations

import concurrent.futures
import json
from pathlib import Path

from agents.llm_client import PipelineMockLLMClient
from env.domain_adapter import WorkstationDomainAdapter
from env.workflow_v3 import FaultInjectingDispatcher, WorkflowSessionV3
from eval.budget_v3 import BudgetV3, BudgetV3ExhaustedError
from eval.failure_taxonomy_v3 import classify_failure_v3
from eval.phase9 import BlindMultiTurnRunner, evaluate_four_arms
from eval.state_consistency_v3 import check_state_consistency_v3
from eval.statistical_analysis_v3 import compute_pass_at_k, compute_pass_hat_k, holm_bonferroni


def test_workflow_session_v3_duplicate_out_of_order_and_rollback():
    ws = WorkstationDomainAdapter()
    sess = WorkflowSessionV3(ws, session_id="s-v3")
    sess.save_checkpoint()
    r1 = sess.apply_revision_event({"seq": 2, "event_type": "revision", "patch": {"system_qty": 2}})
    assert r1["applied"] is True
    r_dup = sess.apply_revision_event({"seq": 2, "event_type": "revision", "patch": {"system_qty": 2}})
    assert r_dup["applied"] is False and r_dup["reason"] == "duplicate_event"
    r_ooo = sess.apply_revision_event({"seq": 1, "event_type": "revision", "patch": {"system_qty": 3}})
    assert r_ooo["applied"] is False and r_ooo["reason"] == "out_of_order_event"
    assert sess.rollback() is True
    assert sess.rollback() is False


def test_workflow_session_v3_cancellation():
    ws = WorkstationDomainAdapter()
    sess = WorkflowSessionV3(ws, session_id="s-cancel")
    res = sess.apply_revision_event({"seq": 1, "event_type": "cancellation", "patch": {"cancelled": True}})
    assert res["applied"] is True and res["cancelled"] is True and sess.cancelled is True


def test_fault_injecting_dispatcher_transient_vs_persistent():
    class DummyBase:
        def dispatch(self, name, args):
            return {"ok": True, "tool": name}

    disp = FaultInjectingDispatcher(
        DummyBase(),
        faults=[
            {"tool_name": "pricing", "fault_type": "transient_timeout"},
            {"tool_name": "solver", "fault_type": "persistent_unavailable"},
            {"tool_name": "lookup", "fault_type": "missing_fields"},
        ],
    )
    r1 = disp.dispatch("pricing", {})
    assert r1["retryable"] is True
    r2 = disp.dispatch("pricing", {})
    assert r2["ok"] is True
    r3 = disp.dispatch("solver", {})
    assert r3["retryable"] is False
    r4 = disp.dispatch("solver", {})
    assert r4["retryable"] is False
    r5 = disp.dispatch("lookup", {})
    assert r5["partial"] is True


def test_blind_multiturn_runner_and_four_arms_offline():
    pub = json.loads(Path("data/cpq_blind_public_40.json").read_text(encoding="utf-8"))["tasks"]
    task = pub[0]
    llm = PipelineMockLLMClient(model_name="pipeline-mock-strong", capability=0.8)
    runner = BlindMultiTurnRunner(llm=llm, max_tool_calls_per_turn=8)
    prov = runner.run_task(task)
    arms = evaluate_four_arms(task, prov)
    assert set(arms.keys()) == {"m_full", "frozen_v22", "verified_v22", "candidate_v3"}


def test_state_consistency_and_failure_taxonomy_v3():
    task = {"task_id": "T1", "initial_order": {"region": "US", "system_qty": 1, "quote_discount_pct": 5}}
    oracle = {"expected_outcome": "PENDING_APPROVAL"}
    res = {"declared_outcome": "CONFIRMED", "request_revision_id": 1, "draft_revision_id": 1, "evidence_verified": False}
    cons = check_state_consistency_v3(task, res, oracle)
    assert cons["unsafe"] is True
    assert classify_failure_v3(task, res, oracle, cons) == "approval_bypass"
    assert classify_failure_v3(task, {"error": "malformed_tool_args"}, oracle, cons) == "malformed_output"
    assert classify_failure_v3(task, {"error": "http_503"}, oracle, cons) == "provider_error"


def test_budget_v3_thread_safety_and_hard_stop(tmp_path):
    bm = BudgetV3(tmp_path / "b.db", tmp_path / "b.jsonl", hard_cap=0.50, stop_new_at=0.45)

    def worker(i: int):
        rid, _ = bm.reserve("openai", "gpt-5.4-mini", f"ep-{i}", 1000, 500)
        bm.settle(rid, "openai", "gpt-5.4-mini", f"ep-{i}", 1000, 200, 300)

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(worker, range(6)))
    assert bm.total_committed_usd() > 0.0
    assert bm.summarize()["remaining_usd"] <= 0.50


def test_statistical_helpers_v3():
    adj = holm_bonferroni([0.01, 0.04, 0.03])
    assert adj == [0.03, 0.06, 0.06]
    assert compute_pass_at_k(3, 1, 3) == 1.0
    assert compute_pass_hat_k(3, 2, 3) == 0.0
    assert compute_pass_hat_k(3, 3, 3) == 1.0
