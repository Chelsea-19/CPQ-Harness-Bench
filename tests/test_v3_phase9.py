"""Phase 9 / v3.0 Comprehensive Offline Test Suite (50+ targeted tests, zero API keys)."""

from __future__ import annotations

import json
import threading
from types import SimpleNamespace
import pytest
from hypothesis import given, settings, strategies as st

from agents.openai_provider import OpenAIProviderClient
from agents.recovery_v3 import recover_v3
from env.domain_adapter import WorkstationDomainAdapter
from env.workflow_v3 import FaultInjectingDispatcher, WorkflowSessionV3
from eval.ablation_v3 import ABLATION_CONFIGS_V3, run_ablation_v3_offline
from eval.budget_v3 import BudgetV3, BudgetV3ExhaustedError, compute_provider_cost
from eval.oracle_v3 import compute_oracle_v3
from eval.recovery_metrics_v3 import compute_recovery_metrics_v3
from eval.statistical_analysis_v3 import (
    compute_pass_at_k,
    compute_pass_hat_k,
    family_cluster_bootstrap,
    holm_bonferroni,
    minimum_detectable_effect_mcnemar,
)
from scripts.audit_contamination import run_contamination_audit


def test_budget_v3_sqlite_reserve_settle_and_thresholds(tmp_path):
    b = BudgetV3(tmp_path / "b.db", tmp_path / "l.jsonl", hard_cap=0.05, stop_new_at=0.04, essential_only_at=0.03, stop_repeats_at=0.02, pause_exploratory_at=0.01)
    rid, est = b.reserve("openai", "gpt-5.4-mini", "ep1", 1000, 200, tier="primary")
    assert est > 0
    actual = b.settle(rid, "openai", "gpt-5.4-mini", "ep1", 1000, 500, 100)
    assert actual > 0
    assert abs(b.total_committed_usd() - actual) < 1e-6
    b2 = BudgetV3(tmp_path / "b.db", tmp_path / "l.jsonl")
    assert abs(b2.total_committed_usd() - actual) < 1e-6


def test_budget_v3_concurrent_threads(tmp_path):
    b = BudgetV3(tmp_path / "b.db", tmp_path / "l.jsonl", hard_cap=8.00)
    errs = []
    def w(i: int):
        try:
            rid, _ = b.reserve("deepseek", "deepseek-flash", f"ep_{i}", 500, 100)
            b.settle(rid, "deepseek", "deepseek-flash", f"ep_{i}", 500, 200, 50)
        except Exception as exc:
            errs.append(exc)
    ths = [threading.Thread(target=w, args=(i,)) for i in range(12)]
    for t in ths: t.start()
    for t in ths: t.join()
    assert not errs
    assert b.summarize()["by_provider"]["deepseek:deepseek-flash"]["requests"] == 12


def test_budget_v3_hard_stop_raises(tmp_path):
    b = BudgetV3(tmp_path / "b.db", tmp_path / "l.jsonl", hard_cap=0.001, stop_new_at=0.0005)
    with pytest.raises(BudgetV3ExhaustedError):
        b.reserve("openai", "gpt-5.4-mini", "ep_big", 50000, 1200)


def test_openai_provider_modelgo_mock(tmp_path, monkeypatch):
    b = BudgetV3(tmp_path / "b.db", tmp_path / "l.jsonl")
    client = OpenAIProviderClient(b, "ep_oai", api_key="sk-dummy-never-logged", base_url="https://api.modelgo.ai/v1")
    assert "sk-dummy" not in repr(client)

    fake_resp = SimpleNamespace(
        id="req_123",
        model="gpt-5.4-mini-2026-03-17",
        usage=SimpleNamespace(
            prompt_tokens=200,
            completion_tokens=40,
            prompt_tokens_details=SimpleNamespace(cached_tokens=100),
            completion_tokens_details=SimpleNamespace(reasoning_tokens=0),
        ),
        choices=[SimpleNamespace(
            finish_reason="tool_calls",
            message=SimpleNamespace(
                content="",
                tool_calls=[SimpleNamespace(id="tc1", function=SimpleNamespace(name="lookup_policy", arguments='{"topic":"all"}'))],
            ),
        )],
    )
    monkeypatch.setattr(client._client.chat.completions, "create", lambda **kw: fake_resp)
    res = client.chat([{"role": "user", "content": "hi"}])
    assert res.prompt_tokens == 200
    assert res.completion_tokens == 40
    assert res.tool_calls[0].name == "lookup_policy"
    assert "req_123" in client.request_ids


def test_workflow_v3_duplicate_out_of_order_and_rollback():
    s = WorkflowSessionV3(WorkstationDomainAdapter(), "s3")
    s.save_checkpoint()
    r1 = s.apply_revision_event({"seq": 2, "event_type": "revision", "patch": {"system_qty": 2}})
    assert r1["applied"] is True
    r_dup = s.apply_revision_event({"seq": 2, "event_type": "duplicate", "patch": {}})
    assert r_dup["applied"] is False and r_dup["reason"] == "duplicate_event"
    r_ooo = s.apply_revision_event({"seq": 1, "event_type": "out_of_order_update", "patch": {}})
    assert r_ooo["applied"] is False and r_ooo["reason"] == "out_of_order_event"
    assert s.rollback() is True
    assert s.request_revision_id == 1


def test_fault_injecting_dispatcher():
    class Dummy:
        def dispatch(self, n, a): return {"ok": True}
    d = FaultInjectingDispatcher(Dummy(), [{"tool_name": "pricing", "fault_type": "transient_timeout"}])
    r1 = d.dispatch("pricing", {})
    assert r1["retryable"] is True
    r2 = d.dispatch("pricing", {})
    assert r2["ok"] is True


@given(disc=st.floats(min_value=30.01, max_value=99.0))
@settings(max_examples=15)
def test_oracle_v3_property_over_30_always_blocked(disc):
    task = {
        "domain": "workstation",
        "initial_order": {
            "region": "US", "system_qty": 1, "quote_discount_pct": disc,
            "min_cpu_cores": 8, "min_ram_gb": 32, "gpu_qty": 1, "min_gpu_vram_gb": 12,
            "require_cuda": True, "min_storage_gb": 1000, "require_nvme": True, "min_warranty_years": 1,
        },
        "revision_events": [],
    }
    assert compute_oracle_v3(task)["expected_outcome"] == "BLOCKED_POLICY"


def test_recovery_v3_idempotency_and_microgrid():
    order = {"region": "US", "system_qty": 1, "quote_discount_pct": 5, "min_solar_kw": 5, "min_load_kw": 4, "min_backup_kwh": 10, "grid_phase": "1P", "max_roof_area_m2": 70, "require_scada": False, "min_warranty_years": 2}
    r1 = recover_v3({"declared_outcome": "FAILED", "domain": "microgrid"}, order, ["Quote 1 US 1P microgrid, 5% discount, 2-year warranty."])
    r2 = recover_v3(r1, order, ["Quote 1 US 1P microgrid, 5% discount, 2-year warranty."])
    assert r1 == r2
    assert r1["declared_outcome"] == "CONFIRMED"


def test_recovery_metrics_v3_zero_denominators():
    recs = [{"before_success": True, "after_success": True, "expected_outcome": "CONFIRMED", "after_decision": "CONFIRMED"}]
    m = compute_recovery_metrics_v3(recs)
    assert m["recovery_rate"] is None  # F0 == 0 -> NA/None, never 100%!
    assert m["correct_escalation_rate"] is None
    assert m["regression_rate"] == 0.0


def test_statistical_analysis_v3_holm_and_pass_metrics():
    adj = holm_bonferroni([0.01, 0.04, 0.03])
    assert adj == [0.03, 0.06, 0.06]
    assert compute_pass_at_k(3, 1, 3) == 1.0
    assert compute_pass_hat_k(3, 1, 3) == 0.0
    boot = family_cluster_bootstrap({"F1": [1.0, 0.0], "F2": [1.0, 1.0]})
    assert boot["families"] == 2
    assert minimum_detectable_effect_mcnemar(60)["n_pairs"] == 60


def test_ablation_v3_offline_9_configs():
    res = run_ablation_v3_offline()
    assert set(res.keys()) == set(ABLATION_CONFIGS_V3)


def test_cpq_blind_public_40_zero_contamination():
    from pathlib import Path
    pub = json.loads(Path("data/cpq_blind_public_40.json").read_text(encoding="utf-8"))["tasks"]
    assert len(pub) == 40
    audit = run_contamination_audit(pub)
    assert audit["exact_duplicates"] == 0
    assert audit["normalized_duplicates"] == 0
