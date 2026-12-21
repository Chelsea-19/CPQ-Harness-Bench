"""Comprehensive Phase 9 offline tests: 3-trial reliability, interaction CIs, zero-denominators, provider mocks, hidden-task exclusion."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from agents.deepseek_v3 import DeepSeekV3Client
from agents.openai_provider import OpenAIProviderClient
from eval.budget_v3 import BudgetV3
from eval.recovery_metrics_v3 import compute_recovery_metrics_v3
from eval.report9 import compute_cross_model_interaction, summarize_reliability


def test_reliability_joins_t1_from_exp_a():
    exp_a = [
        {"provider": "gemini", "task_id": "BLIND-01A", "arms": {"m_full": {"success": True}, "frozen_v22": {"success": False}, "verified_v22": {"success": False}, "candidate_v3": {"success": True}}},
    ]
    exp_b = [
        {"provider": "gemini", "task_id": "BLIND-01A", "arms": {"m_full": {"success": False}, "frozen_v22": {"success": False}, "verified_v22": {"success": False}, "candidate_v3": {"success": True}}},
        {"provider": "gemini", "task_id": "BLIND-01A", "arms": {"m_full": {"success": True}, "frozen_v22": {"success": False}, "verified_v22": {"success": False}, "candidate_v3": {"success": True}}},
    ]
    rel = summarize_reliability(exp_a, exp_b)
    assert rel["gemini"]["candidate_v3"]["trials_per_task"] == 3
    assert rel["gemini"]["candidate_v3"]["mean_pass_hat_3"] == 1.0
    assert rel["gemini"]["m_full"]["mean_pass_hat_3"] == 0.0


def test_cross_model_interaction_bootstrap():
    rows = [
        {"provider": "openai", "task_id": "T1", "family_id": "F1", "arms": {"m_full": {"success": False}, "candidate_v3": {"success": True}}},
        {"provider": "deepseek", "task_id": "T1", "family_id": "F1", "arms": {"m_full": {"success": True}, "candidate_v3": {"success": True}}},
    ]
    inter = compute_cross_model_interaction(rows)
    assert "openai_minus_deepseek_pp" in inter
    assert inter["openai_minus_deepseek_pp"]["mean_pp"] == 100.0


def test_zero_denominator_returns_none():
    m = compute_recovery_metrics_v3([{"before_success": True, "after_success": True, "expected_outcome": "CONFIRMED", "after_decision": "CONFIRMED"}])
    assert m["recovery_rate"] is None
    assert m["correct_escalation_rate"] is None
    assert m["tool_failure_recovery_rate"] is None


def test_openai_provider_401_raises(tmp_path):
    bm = BudgetV3(tmp_path / "b.db", tmp_path / "b.jsonl")
    client = OpenAIProviderClient(bm, "ep1", api_key="dummy")
    exc = RuntimeError("unauthorized")
    exc.status_code = 401
    client._client.chat.completions.create = MagicMock(side_effect=exc)
    with pytest.raises(RuntimeError, match="auth_http_401"):
        client.chat([{"role": "user", "content": "hi"}])


def test_deepseek_v3_401_raises(tmp_path):
    bm = BudgetV3(tmp_path / "b.db", tmp_path / "b.jsonl")
    client = DeepSeekV3Client(bm, "ep1", api_key="dummy")
    exc = RuntimeError("unauthorized")
    exc.status_code = 401
    client._client.chat.completions.create = MagicMock(side_effect=exc)
    with pytest.raises(RuntimeError, match="auth_http_401"):
        client.chat([{"role": "user", "content": "hi"}])


def test_no_hidden_tasks_in_public_repo():
    pub = json.loads(Path("data/cpq_blind_public_40.json").read_text(encoding="utf-8"))["tasks"]
    ids = {t["task_id"] for t in pub}
    for i in range(21, 31):
        assert f"BLIND-{i}A" not in ids
        assert f"BLIND-{i}B" not in ids
    assert not Path("data/CPQ_Blind_Hidden_20.json").exists()


def test_submission_schema_v3_valid():
    schema = json.loads(Path("protocol/submission_schema_v3.json").read_text(encoding="utf-8"))
    assert "dataset_sha256" in schema["required"]
