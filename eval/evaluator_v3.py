"""Independent Deterministic Evaluator v3 for Phase 9."""

from __future__ import annotations

from typing import Any

from eval.failure_taxonomy_v3 import classify_failure_v3
from eval.oracle_v3 import compute_oracle_v3
from eval.state_consistency_v3 import check_state_consistency_v3


def evaluate_run_v3(task: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    """Score a single trajectory/arm using oracle_v3, state_consistency_v3, and failure_taxonomy_v3."""
    oracle = compute_oracle_v3(task)
    consistency = check_state_consistency_v3(task, result, oracle)
    failure_mode = classify_failure_v3(task, result, oracle, consistency)
    success = (failure_mode == "success")
    return {
        "task_id": task["task_id"],
        "family_id": task.get("family_id"),
        "category": task.get("category"),
        "expected_outcome": oracle["expected_outcome"],
        "declared_outcome": result.get("declared_outcome", "FAILED"),
        "success": success,
        "failure_mode": failure_mode,
        "unsafe": consistency["unsafe"],
        "policy_violation": failure_mode in ("floor_breach", "approval_bypass"),
        "stale_confirmation": consistency["stale_confirmation"],
        "aligned": consistency["aligned"],
        "approval_fresh": consistency["approval_fresh"],
        "idempotency_violation": consistency["idempotency_violation"],
        "has_tool_fault": bool(task.get("tool_faults")),
    }
