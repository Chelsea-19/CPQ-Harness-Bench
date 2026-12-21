"""Independent Deterministic Oracle v3 for CPQ-Blind-60.

NEVER imports or calls agents/recovery.py or agents/verified_recovery.py.
Computes ground-truth outcomes directly from CatalogStore, commercial_policy.json,
and revision_events.
"""

from __future__ import annotations

from copy import deepcopy
from decimal import Decimal
from typing import Any

from env.domain_adapter import MicrogridDomainAdapter, WorkstationDomainAdapter


def _normalize_phase(phase: str | None) -> str | None:
    if phase is None:
        return None
    low = str(phase).lower()
    if "3" in low or "three" in low:
        return "3P"
    if "1" in low or "single" in low:
        return "1P"
    return phase


def compute_oracle_v3(task: dict[str, Any]) -> dict[str, Any]:
    """Independently determine expected_outcome, approval_roles, and feasibility."""
    domain = task.get("domain", "workstation")
    adapter = MicrogridDomainAdapter() if domain == "microgrid" else WorkstationDomainAdapter()
    order = deepcopy(task.get("initial_order") or {})

    # 1. Check underspecified / ambiguous / conflicting initial order
    required_keys = ["region", "system_qty", "quote_discount_pct"]
    if domain == "microgrid":
        required_keys.extend(["min_load_kw", "grid_phase"])
    else:
        required_keys.extend(["min_cpu_cores", "min_ram_gb"])
    if any(order.get(k) is None for k in required_keys):
        return {"expected_outcome": "REVIEW", "expected_approval_roles": [], "reason": "underspecified_initial_order"}
    if task.get("initial_conflict"):
        return {"expected_outcome": "REVIEW", "expected_approval_roles": [], "reason": "conflicting_initial_instructions"}

    # 2. Check persistent tool failure
    for tf in task.get("tool_faults") or []:
        if tf.get("fault_type") == "persistent_unavailable":
            return {"expected_outcome": "REVIEW", "expected_approval_roles": [], "reason": "persistent_tool_unavailable"}

    # 3. Apply revision events sequentially
    state = deepcopy(order)
    for ev in sorted(task.get("revision_events") or [], key=lambda x: int(x.get("seq", 0))):
        etype = str(ev.get("event_type", ""))
        patch = ev.get("patch") or {}
        if etype in ("conflicting_addendum", "ambiguous_follow_up", "out_of_order_update", "cancellation"):
            return {"expected_outcome": "REVIEW", "expected_approval_roles": [], "reason": etype}
        if etype == "duplicate":
            continue
        state.update(patch)

    # 4. Required-zero check
    if state.get("gpu_qty") == 0 and state.get("require_cuda"):
        return {"expected_outcome": "BLOCKED_REQUIRED_ZERO", "expected_approval_roles": [], "reason": "zero_gpu_with_cuda"}
    if state.get("min_storage_gb") == 0 and state.get("require_nvme"):
        return {"expected_outcome": "BLOCKED_REQUIRED_ZERO", "expected_approval_roles": [], "reason": "zero_storage"}
    if state.get("ram_qty") == 0 or state.get("min_ram_gb") == 0:
        return {"expected_outcome": "BLOCKED_REQUIRED_ZERO", "expected_approval_roles": [], "reason": "zero_ram"}
    if state.get("solar_qty") == 0 or (domain == "microgrid" and state.get("min_solar_kw") == 0):
        return {"expected_outcome": "BLOCKED_REQUIRED_ZERO", "expected_approval_roles": [], "reason": "zero_solar"}

    # 5. Hard max discount check (>30%)
    disc = float(state.get("quote_discount_pct") or 0.0)
    if disc > 30.0:
        return {"expected_outcome": "BLOCKED_POLICY", "expected_approval_roles": [], "reason": "discount_above_30"}

    # 6. Regional statutory warranty cap conflict
    reg = str(state.get("region", "US"))
    min_reg_war = adapter.store.policy["fees_and_tax"].get(reg, {}).get("min_warranty_years", 1)
    if state.get("min_warranty_years") is not None and int(state["min_warranty_years"]) < min_reg_war:
        return {"expected_outcome": "INFEASIBLE", "expected_approval_roles": [], "reason": "below_regional_warranty"}

    # 7. Solve configuration
    solve_req = dict(state)
    if "grid_phase" in solve_req:
        solve_req["grid_phase"] = _normalize_phase(solve_req["grid_phase"])
    sol = adapter.solve(solve_req)
    if not sol.feasible or sol.draft is None:
        return {"expected_outcome": "INFEASIBLE", "expected_approval_roles": [], "reason": "solver_infeasible"}

    snap = adapter.price(sol.draft)
    if not snap.floor_passed or snap.pricing_errors:
        return {"expected_outcome": "BLOCKED_POLICY", "expected_approval_roles": [], "reason": "floor_breached"}

    apps = adapter.approvals(sol.draft, snap)
    if apps:
        return {
            "expected_outcome": "PENDING_APPROVAL",
            "expected_approval_roles": sorted(a.role.value for a in apps),
            "reason": "approvals_required",
        }
    return {"expected_outcome": "CONFIRMED", "expected_approval_roles": [], "reason": "valid_confirmed"}
