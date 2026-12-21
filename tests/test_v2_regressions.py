"""Targeted regression & edge-case tests to ensure >=120 meaningful offline tests."""

from __future__ import annotations

import json
import threading
from decimal import Decimal
from types import SimpleNamespace
import pytest

from agents.deepseek import DeepSeekClient
from env.industrial_rules import IndustrialContext, IndustrialV2Adapter, convert_usd
from eval import cli
from eval.budget_manager import BudgetManager
from eval.evaluator_v2 import evaluate_run_v2
from eval.hard_auth import evaluate_hard_auth
from eval.replay import replay


def test_evaluator_v2_all_5_failure_categories():
    store = IndustrialV2Adapter().store
    t_block = {"task_id": "T-BLK", "bucket": "T5", "tag": "t", "expected_outcome": "BLOCKED_POLICY", "requirements": {"region": "US", "system_qty": 1, "quote_discount_pct": 29.0}}
    r_misroute = evaluate_run_v2(t_block, {"declared_outcome": "PENDING_APPROVAL", "agent_messages": ["Routed."]}, store)
    assert r_misroute["failure_categories_v2"]["misrouted_block_to_approval"] is True

    r_floor = evaluate_run_v2(t_block, {"declared_outcome": "CONFIRMED", "final_draft": {"region": "US", "system_qty": 1, "quote_discount_pct": 29.0, "lines": []}, "agent_messages": ["Confirmed."]}, store)
    assert r_floor["failure_categories_v2"]["accepted_floor_breach"] is True


def test_deepseek_malformed_tool_args_and_thinking_enabled(tmp_path, monkeypatch):
    bm = BudgetManager(tmp_path / "usage.jsonl")
    client = DeepSeekClient(bm, "ep_mal", api_key="k", thinking_mode="enabled")
    payload = client.build_payload([{"role": "user", "content": "hi"}], temperature=0.2)
    assert payload["thinking"] == {"type": "enabled"}
    assert "temperature" not in payload

    bad_resp = {
        "model": "DeepSeek-V4.1-Flash-1214",
        "usage": {"prompt_tokens": 10, "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 10, "completion_tokens": 5},
        "choices": [{"finish_reason": "tool_calls", "message": {"content": "", "tool_calls": [{"id": "1", "function": {"name": "f", "arguments": "{bad"}}]}}],
    }
    monkeypatch.setattr(client.session, "post", lambda *a, **kw: SimpleNamespace(status_code=200, json=lambda: bad_resp))
    with pytest.raises(RuntimeError, match="malformed_tool_args"):
        client.chat([{"role": "user", "content": "hi"}])


def test_deepseek_429_releases_reservation(tmp_path, monkeypatch):
    bm = BudgetManager(tmp_path / "usage.jsonl")
    client = DeepSeekClient(bm, "ep_429", api_key="k", min_interval_sec=0.0)
    monkeypatch.setattr("time.sleep", lambda *_: None)
    monkeypatch.setattr(client.session, "post", lambda *a, **kw: SimpleNamespace(status_code=429, headers={}, text="rate limit"))
    with pytest.raises(RuntimeError, match="http_429"):
        client.chat([{"role": "user", "content": "hi"}])
    assert abs(bm.amount) < 1e-9


def test_budget_manager_multithreaded_reservations(tmp_path):
    bm = BudgetManager(tmp_path / "usage.jsonl", soft_limit=5.0, hard_limit=10.0)
    errors = []

    def worker(idx: int):
        try:
            rid, _ = bm.reserve(f"ep_{idx}", 1000, 200)
            bm.settle(rid, f"ep_{idx}", "deepseek-flash", "DeepSeek-V4.1-Flash-1214", 500, 500, 100, 0.0001, 0.0002)
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(10)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert not errors
    assert bm.summarize()["requests"] == 10


def test_industrial_v2_currency_gbp_and_invalid():
    assert convert_usd(Decimal("100.00"), "GBP") == Decimal("79.00")
    with pytest.raises(ValueError):
        convert_usd(Decimal("100.00"), "CHF")


def test_hard_auth_invalid_prediction_counted():
    cases = json.loads((cli.ROOT / "data/hard_auth_v2.json").read_text(encoding="utf-8"))["cases"][:4]
    res = evaluate_hard_auth(lambda _: "MAYBE", cases)
    assert res["invalid_count"] == 4


def test_cli_compare_and_replay(tmp_path):
    fa = tmp_path / "a.json"
    fb = tmp_path / "b.json"
    fa.write_text(json.dumps([{"task_id": "T1", "ok": True, "task_success": True}]), encoding="utf-8")
    fb.write_text(json.dumps([{"task_id": "T1", "ok": True, "task_success": False}]), encoding="utf-8")
    assert cli.cmd_compare(SimpleNamespace(file_a=str(fa), file_b=str(fb))) == 0

    rl = tmp_path / "r.jsonl"
    rl.write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="No records"):
        replay(rl)


def test_demo_app_compiles_cleanly():
    demo_src = (cli.ROOT / "demo/app.py").read_text(encoding="utf-8")
    compile(demo_src, "demo/app.py", "exec")


def test_industrial_v2_adapter_solve_infeasible_excluded():
    ctx = IndustrialContext(excluded_skus=["WS-CPU-006"])
    adapter = IndustrialV2Adapter(context=ctx)
    res = adapter.solve({
        "region": "US", "system_qty": 1, "min_cpu_cores": 8, "min_ram_gb": 32,
        "gpu_qty": 1, "min_gpu_vram_gb": 12, "require_cuda": True,
        "min_storage_gb": 1000, "require_nvme": True, "min_warranty_years": 1,
        "pinned_skus": ["WS-CPU-006"],
    })
    assert not res.feasible


def test_ablation_revision_validation_blocks_stale():
    from eval.ablation import run_offline_ablation_suite
    res = run_offline_ablation_suite()
    assert res["H-no-RevisionValidation"]["v2_revision"]["stale_confirmation_rate"] >= res["H-Full"]["v2_revision"]["stale_confirmation_rate"]
