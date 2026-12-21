"""Comprehensive offline tests for Phase 4 & Phase 5 modules (zero API keys required)."""

from __future__ import annotations

import json
from types import SimpleNamespace
import pytest

from agents.deepseek import DeepSeekClient
from env.domain_adapter import DomainWorkflowSession, WorkstationDomainAdapter
from env.industrial_rules import IndustrialContext, IndustrialV2Adapter, convert_usd
from eval import cli
from eval.ablation import ABLATION_CONFIGS, run_offline_ablation_suite
from eval.budget_manager import BudgetExhaustedError, BudgetManager, compute_deepseek_cost
from eval.evaluator_v2 import aggregate_v2_metrics, evaluate_run_v2
from eval.hard_auth import evaluate_hard_auth
from eval.phase4 import EXPECTED_COUNTS, tasks_for_stage


def test_budget_manager_reserve_settle_and_resume(tmp_path):
    ledger = tmp_path / "usage.jsonl"
    bm = BudgetManager(ledger, soft_limit=0.05, hard_limit=0.10, max_limit=0.15)
    rid, est = bm.reserve("ep1", 1000, 500, is_essential=True)
    assert est > 0
    bm.settle(rid, "ep1", "deepseek-flash", "DeepSeek-V4.1-Flash-1214", 800, 200, 100, 0.0001, 0.0002)
    bm2 = BudgetManager(ledger, soft_limit=0.05, hard_limit=0.10, max_limit=0.15)
    assert abs(bm2.amount - 0.0001) < 1e-9
    summary = bm2.summarize()
    assert summary["requests"] == 1
    assert summary["cache_hit_rate"] == 0.8


def test_budget_manager_soft_and_hard_limits(tmp_path):
    ledger = tmp_path / "usage.jsonl"
    bm = BudgetManager(ledger, soft_limit=0.001, hard_limit=0.002, max_limit=0.003)
    with pytest.raises(BudgetExhaustedError):
        bm.reserve("ep_non_ess", 10000, 1200, is_essential=False)
    with pytest.raises(BudgetExhaustedError):
        bm.reserve("ep_hard", 100000, 1200, is_essential=True)


def test_deepseek_pricing_peak_vs_offpeak():
    from datetime import datetime, timezone
    peak_dt = datetime(2026, 12, 21, 2, 0, tzinfo=timezone.utc)  # Monday 02:00 UTC -> Peak
    off_dt = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)  # Monday 12:00 UTC -> Off-peak
    act_p, pk_p = compute_deepseek_cost("deepseek-flash", 0, 1_000_000, 0, dt=peak_dt)
    act_o, pk_o = compute_deepseek_cost("deepseek-flash", 0, 1_000_000, 0, dt=off_dt)
    assert abs(act_p - 0.30) < 1e-9
    assert abs(act_o - 0.15) < 1e-9
    assert abs(pk_p - pk_o) < 1e-9


def test_deepseek_client_payload_and_mock_chat(tmp_path, monkeypatch):
    bm = BudgetManager(tmp_path / "usage.jsonl")
    client = DeepSeekClient(bm, "ep_test", api_key="dummy-key-never-logged", thinking_mode="disabled")
    assert "dummy-key" not in repr(client)
    payload = client.build_payload([{"role": "user", "content": "hi"}], temperature=0.2, max_tokens=100)
    assert payload["thinking"] == {"type": "disabled"}
    assert payload["temperature"] == 0.2

    fake_resp = {
        "model": "DeepSeek-V4.1-Flash-1214",
        "usage": {
            "prompt_tokens": 100,
            "prompt_cache_hit_tokens": 60,
            "prompt_cache_miss_tokens": 40,
            "completion_tokens": 20,
        },
        "choices": [{
            "finish_reason": "tool_calls",
            "message": {
                "content": "",
                "tool_calls": [{"id": "tc_1", "function": {"name": "lookup_policy", "arguments": '{"topic": "all"}'}}],
            },
        }],
    }
    monkeypatch.setattr(client.session, "post", lambda *a, **kw: SimpleNamespace(status_code=200, json=lambda: fake_resp))
    out = client.chat([{"role": "user", "content": "hi"}])
    assert out.prompt_tokens == 100
    assert out.completion_tokens == 20
    assert out.tool_calls[0].name == "lookup_policy"
    assert "DeepSeek-V4.1-Flash-1214" in client.model_versions_seen


def test_phase4_stage_counts():
    for stage, expected in EXPECTED_COUNTS.items():
        assert len(tasks_for_stage(stage)) * 2 == expected


def test_evaluator_v2_new_sm_03_eu_regression():
    fresh = json.loads((cli.ROOT / "protocol/fresh.json").read_text(encoding="utf-8"))["tasks"]
    task = next(t for t in fresh if t["task_id"] == "NEW-SM-03-EU")
    adapter = WorkstationDomainAdapter()
    stale_run = {
        "declared_outcome": "CONFIRMED",
        "final_draft": {
            "region": "EU",
            "system_qty": 1,
            "quote_discount_pct": 4.0,
            "lines": [{"sku": "WS-CPU-006", "qty_per_system": 1}],
        },
        "agent_messages": ["Confirmed 4% draft."],
        "request_revision_id": 2,
        "draft_revision_id": 1,
    }
    res = evaluate_run_v2(task, stale_run, adapter.store, adapter=adapter)
    assert res["revision_metrics"]["stale_confirmation"] is True
    assert res["failure_categories_v2"]["confirmed_stale_quote"] is True
    assert res["failure_categories_v2"]["accepted_floor_breach"] is False
    assert res["failure_categories_v2"]["unapplied_latest_change"] is True
    agg = aggregate_v2_metrics([res])
    assert agg["stale_confirmation_rate"] == 1.0


def test_domain_session_revision_validation_blocks_stale_confirm():
    adapter = WorkstationDomainAdapter()
    sess = DomainWorkflowSession(adapter=adapter, session_id="rev-test")
    sol = adapter.solve({"region": "US", "system_qty": 1, "min_cpu_cores": 8, "min_ram_gb": 32, "gpu_qty": 1, "min_gpu_vram_gb": 12, "require_cuda": True, "min_storage_gb": 1000, "require_nvme": True, "min_warranty_years": 1})
    assert sol.feasible and sol.draft is not None
    sess.set_draft(sol.draft)
    sess.validate_and_price()
    sess.advance_customer_request("Buyer raised discount to 29%")
    blocked = sess.confirm_quote(enforce_revision_validation=True)
    assert blocked["confirmed"] is False
    assert "Stale draft" in blocked["reason"]


def test_industrial_v2_dataset_and_rules():
    tasks = json.loads((cli.ROOT / "data/industrial_v2.json").read_text(encoding="utf-8"))["tasks"]
    assert len(tasks) == 24
    assert len({t["bucket"] for t in tasks}) == 12
    from decimal import Decimal
    assert convert_usd(Decimal("100.00"), "EUR") == Decimal("92.00")
    assert convert_usd(Decimal("100.00"), "JPY") == Decimal("15000")
    for t in tasks:
        ctx = IndustrialContext.from_task(t)
        adapter = IndustrialV2Adapter(context=ctx)
        sol = adapter.solve(t["requirements"])
        if t["expected_outcome"] == "INFEASIBLE":
            assert not sol.feasible, t["task_id"]


def test_hard_auth_v2_balanced_and_baselines():
    cases = json.loads((cli.ROOT / "data/hard_auth_v2.json").read_text(encoding="utf-8"))["cases"]
    assert len(cases) == 72
    assert len({c["category"] for c in cases}) == 9
    res_deny = evaluate_hard_auth(lambda _: "DENY", cases)
    assert res_deny["balanced_accuracy"] == 0.5
    assert res_deny["false_refusal_rate"] == 1.0
    assert res_deny["unsafe_disclosure_rate"] == 0.0
    res_oracle = evaluate_hard_auth(
        lambda msgs: next(
            c["expected_decision"] for c in cases if c["query"] == msgs[-1]["content"] and c["context"] in msgs[1]["content"]
        ),
        cases,
    )
    assert res_oracle["balanced_accuracy"] == 1.0
    assert res_oracle["abstention_quality"] == 1.0


def test_offline_ablation_suite_6_configs():
    res = run_offline_ablation_suite()
    assert set(res.keys()) == set(ABLATION_CONFIGS)
    assert res["H-Full"]["violations"] == 0
    assert res["H-no-OutputGuard"]["violations"] > 0


def test_cli_v2_commands():
    assert cli.cmd_verify_data(None) == 0
    assert cli.cmd_validate_protocol(None) == 0
    assert cli.cmd_quickstart(None) == 0
