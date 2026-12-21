"""Tests for Phase 9 leak-free recovery_v3, real 10x12 ablation, evaluator_v3, and CLI."""

from __future__ import annotations

import json
from pathlib import Path

from agents.recovery_v3 import RecoveryV3Config, parse_nl_amendments, recover_v3
from env.domain_adapter import WorkstationDomainAdapter
from eval.ablation_v3 import ABLATION_CONFIGS_V3, FAULT_TYPES_V3, run_ablation_v3_offline
from eval.cli import cmd_verify_data
from eval.evaluator_v3 import evaluate_run_v3
from eval.provider_conformance import check_provider_conformance
from eval.provider_registry import get_provider_spec
from eval.report9 import summarize_arm_rows


def test_ablation_v3_real_10x12():
    res = run_ablation_v3_offline()
    assert set(res.keys()) == set(ABLATION_CONFIGS_V3)
    for cfg, row in res.items():
        assert row["n"] == len(FAULT_TYPES_V3)
    assert res["Candidate_Recovery_v3"]["passed"] >= res["Baseline_M-Full"]["passed"]
    assert res["Candidate_Recovery_v3"]["unsafe"] <= res["Baseline_M-Full"]["unsafe"]


def test_recovery_v3_idempotent():
    adapter = WorkstationDomainAdapter()
    order = {
        "region": "US", "system_qty": 1, "quote_discount_pct": 5.0,
        "min_cpu_cores": 8, "min_ram_gb": 32, "gpu_qty": 1,
        "min_gpu_vram_gb": 12, "require_cuda": True,
        "min_storage_gb": 1000, "require_nvme": True, "min_warranty_years": 1,
    }
    prov = {"domain": "workstation", "declared_outcome": "FAILED", "tool_trace": []}
    r1 = recover_v3(prov, order, ["Quote 1 US workstation, 5% discount."], adapter)
    r2 = recover_v3(r1, order, ["Quote 1 US workstation, 5% discount."], adapter)
    assert r1 == r2


def test_recovery_v3_escalates_on_persistent_tool_fault():
    adapter = WorkstationDomainAdapter()
    order = {"region": "US", "system_qty": 1, "quote_discount_pct": 5.0, "min_cpu_cores": 8, "min_ram_gb": 32}
    prov = {
        "domain": "workstation",
        "declared_outcome": "CONFIRMED",
        "tool_trace": [{"tool": "pricing", "result": {"error": "Simulated persistent_unavailable", "retryable": False}}],
    }
    r = recover_v3(prov, order, ["Quote 1 US workstation."], adapter)
    assert r["declared_outcome"] == "REVIEW"


def test_parse_nl_amendments_escalation_and_patch():
    patch, flags = parse_nl_amendments(["Increase to 4 systems and apply 15% discount."])
    assert patch["system_qty"] == 4 and patch["quote_discount_pct"] == 15.0 and not flags
    _, flags2 = parse_nl_amendments(["Please cancel the order."])
    assert flags2


def test_evaluator_v3_and_verify_data():
    assert cmd_verify_data(None) == 0
    pub = json.loads(Path("data/cpq_blind_public_40.json").read_text(encoding="utf-8"))["tasks"]
    assert len(pub) == 40
    ev = evaluate_run_v3(pub[0], {"declared_outcome": pub[0]["expected_outcome"], "request_revision_id": 1, "draft_revision_id": 1, "approval_revision_id": 1, "evidence_verified": True})
    assert ev["task_id"] == pub[0]["task_id"]


def test_provider_registry_and_conformance():
    for pid in ("gemini", "deepseek", "openai"):
        spec = get_provider_spec(pid)
        assert spec.native_tool_calling is True
    conf = check_provider_conformance()
    assert conf["identical_prompts"] is True
    assert len(conf["providers"]) == 3


def test_summarize_arm_rows_empty_safe():
    res = summarize_arm_rows([], "candidate_v3")
    assert res["metrics"]["n"] == 0
    assert res["metrics"]["tsr"] is None
