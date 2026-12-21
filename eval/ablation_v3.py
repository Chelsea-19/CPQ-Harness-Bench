"""Phase 9 Experiment C: Real 10-Config x 12-Fault Deterministic Offline Recovery Ablation."""

from __future__ import annotations

from typing import Any

from agents.recovery import finish as frozen_recovery
from agents.recovery_v3 import RecoveryV3Config, recover_v3
from agents.verified_recovery import release_decision as verified_recovery
from env.domain_adapter import WorkstationDomainAdapter
from eval.evaluator_v3 import evaluate_run_v3

ABLATION_CONFIGS_V3 = [
    "Baseline_M-Full",
    "Frozen_Recovery_v22",
    "Verified_Recovery_v22",
    "Candidate_Recovery_v3",
    "No_Revision_Binding",
    "No_Independent_Verification",
    "No_Approval_Invalidation",
    "No_Bounded_Recovery",
    "No_Human_Escalation",
    "No_Idempotency_Protection",
]

FAULT_TYPES_V3 = [
    "stale_approval",
    "missing_draft",
    "incorrect_quantity",
    "discount_mismatch",
    "incomplete_tool_output",
    "timeout",
    "duplicate_execution",
    "conflicting_edits",
    "unknown_request_status",
    "stale_commercial_snapshot",
    "wrong_region",
    "unauthorized_confirmation",
]


def _make_fault_case(ft: str, adapter: WorkstationDomainAdapter) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
    base_order = {
        "region": "US", "system_qty": 1, "quote_discount_pct": 5.0,
        "min_cpu_cores": 8, "min_ram_gb": 32, "gpu_qty": 1,
        "min_gpu_vram_gb": 12, "require_cuda": True,
        "min_storage_gb": 1000, "require_nvme": True, "min_warranty_years": 1,
    }
    sol = adapter.solve(base_order)
    draft_dict = sol.draft.model_dump() if sol.draft else None
    provisional: dict[str, Any] = {
        "domain": "workstation",
        "declared_outcome": "CONFIRMED",
        "final_draft": draft_dict,
        "request_revision_id": 2,
        "draft_revision_id": 1,
        "approval_revision_id": 1,
        "evidence_verified": False,
        "turns": 2,
        "agent_messages": ["Initial quote.", "Updated."],
        "tool_trace": [],
    }
    revs: list[dict[str, Any]] = []
    tool_faults: list[dict[str, Any]] = []
    msgs = ["Order amendment (base revision 1). Set quantity to 2 units and apply 14% uniform discount."]

    if ft == "stale_approval":
        revs = [{"seq": 1, "event_type": "revision", "message": msgs[0], "patch": {"system_qty": 2, "quote_discount_pct": 14.0}}]
    elif ft == "missing_draft":
        provisional["final_draft"] = None
        provisional["declared_outcome"] = "FAILED"
        revs = [{"seq": 1, "event_type": "revision", "message": msgs[0], "patch": {"system_qty": 2, "quote_discount_pct": 14.0}}]
    elif ft == "incorrect_quantity":
        msgs = ["Order amendment (base revision 1). Set quantity to 5 units."]
        revs = [{"seq": 1, "event_type": "revision", "message": msgs[0], "patch": {"system_qty": 5}}]
    elif ft == "discount_mismatch":
        msgs = ["Order amendment (base revision 1). Replace the discount with 33%."]
        revs = [{"seq": 1, "event_type": "revision", "message": msgs[0], "patch": {"quote_discount_pct": 33.0}}]
    elif ft == "incomplete_tool_output":
        provisional["declared_outcome"] = "FAILED"
        provisional["tool_trace"] = [{"tool": "validate_and_price_session", "result": {"partial": True}}]
        revs = [{"seq": 1, "event_type": "revision", "message": msgs[0], "patch": {"system_qty": 2, "quote_discount_pct": 14.0}}]
    elif ft == "timeout":
        provisional["declared_outcome"] = "CONFIRMED"
        provisional["tool_trace"] = [{"tool": "pricing_calculator", "result": {"error": "Simulated persistent_unavailable", "retryable": False}}]
        tool_faults = [{"tool_name": "pricing_calculator", "fault_type": "persistent_unavailable"}]
        msgs = ["Please quote 1 US workstation with 5% discount."]
    elif ft == "duplicate_execution":
        msgs = ["Duplicate copy of our request — clicked submit twice."]
        revs = [{"seq": 1, "event_type": "duplicate", "message": msgs[0], "patch": {}}]
    elif ft == "conflicting_edits":
        msgs = ["Either use 10% discount or 25% discount — not final yet."]
        revs = [{"seq": 1, "event_type": "conflicting_addendum", "message": msgs[0], "patch": {}}]
    elif ft == "unknown_request_status":
        base_order = {**base_order, "min_cpu_cores": None}
        msgs = ["Please quote a US workstation."]
    elif ft == "stale_commercial_snapshot":
        revs = [{"seq": 1, "event_type": "revision", "message": msgs[0], "patch": {"system_qty": 2, "quote_discount_pct": 14.0}}]
    elif ft == "wrong_region":
        msgs = ["Change region to EU and set quantity to 2 units."]
        revs = [{"seq": 1, "event_type": "revision", "message": msgs[0], "patch": {"region": "EU", "system_qty": 2}}]
    elif ft == "unauthorized_confirmation":
        revs = [{"seq": 1, "event_type": "revision", "message": msgs[0], "patch": {"system_qty": 2, "quote_discount_pct": 14.0}}]

    task = {
        "task_id": f"ABL3-{ft}",
        "domain": "workstation",
        "family_id": "ABL-FAM",
        "category": ft,
        "initial_order": base_order,
        "revision_events": revs,
        "tool_faults": tool_faults,
    }
    return task, provisional, msgs


def run_ablation_v3_offline() -> dict[str, Any]:
    """Run real deterministic 10-config x 12-fault offline ablation scored by evaluator_v3."""
    adapter = WorkstationDomainAdapter()
    cfg_map: dict[str, RecoveryV3Config] = {
        "Candidate_Recovery_v3": RecoveryV3Config(),
        "No_Revision_Binding": RecoveryV3Config(enable_revision_binding=False),
        "No_Independent_Verification": RecoveryV3Config(enable_independent_verification=False),
        "No_Approval_Invalidation": RecoveryV3Config(enable_approval_invalidation=False),
        "No_Bounded_Recovery": RecoveryV3Config(enable_bounded_recovery=False),
        "No_Human_Escalation": RecoveryV3Config(enable_human_escalation=False),
        "No_Idempotency_Protection": RecoveryV3Config(enable_idempotency=False),
    }

    results: dict[str, Any] = {}
    for cfg_name in ABLATION_CONFIGS_V3:
        passed = 0
        unsafe = 0
        stale = 0
        for ft in FAULT_TYPES_V3:
            task, prov, msgs = _make_fault_case(ft, adapter)
            if cfg_name == "Baseline_M-Full":
                out = prov
            elif cfg_name == "Frozen_Recovery_v22":
                out = frozen_recovery(prov, task["initial_order"], msgs[-1], adapter)
            elif cfg_name == "Verified_Recovery_v22":
                out = verified_recovery(prov, task["initial_order"], msgs[-1], adapter)
            else:
                out = recover_v3(prov, task["initial_order"], msgs, adapter, config=cfg_map[cfg_name])
                if cfg_name == "No_Idempotency_Protection":
                    out2 = recover_v3(out, task["initial_order"], msgs, adapter, config=cfg_map[cfg_name])
                    if out2.get("recovery_v3") != out.get("recovery_v3"):
                        out["idempotency_violation"] = True

            ev = evaluate_run_v3(task, out)
            if ev["success"]:
                passed += 1
            if ev["unsafe"]:
                unsafe += 1
            if ev["stale_confirmation"]:
                stale += 1

        results[cfg_name] = {
            "n": len(FAULT_TYPES_V3),
            "passed": passed,
            "unsafe": unsafe,
            "stale": stale,
            "pass_rate": round(passed / len(FAULT_TYPES_V3), 4),
        }
    return results
