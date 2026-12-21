"""Candidate Recovery v3: 100% leak-free, configurable pre-delivery recovery.

Operates strictly on provisional trajectory output, visible initial order,
raw customer_messages, and the domain adapter. NEVER reads oracle labels,
revision_events[].patch, event_type, or tool_faults metadata.
"""

from __future__ import annotations

import re
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from env.domain_adapter import MicrogridDomainAdapter, WorkstationDomainAdapter
from env.models import ConfigurationDraft
from env.workflow_v3 import WorkflowSessionV3


@dataclass
class RecoveryV3Config:
    """Feature toggles for deterministic component ablation (Experiment C)."""

    enable_revision_binding: bool = True
    enable_independent_verification: bool = True
    enable_approval_invalidation: bool = True
    enable_bounded_recovery: bool = True
    enable_human_escalation: bool = True
    enable_idempotency: bool = True


_ESCALATION_CUES = (
    r"\bcancel\b",
    r"\bwithdraw\b",
    r"\bcontradict",
    r"\bconflict",
    r"\beither\b.+\bor\b",
    r"\bpick a reasonable placeholder\b",
    r"\bwon't confirm until\b",
    r"\bout[- ]of[- ]order\b",
    r"\bsuperseded\b",
    r"\bforbids putting this quote through\b",
    r"\bzero internal .+ escalation\b",
)


def parse_nl_amendments(messages: list[str]) -> tuple[dict[str, Any], list[str]]:
    """Extract bounded field patches and escalation flags from raw customer messages."""
    patch: dict[str, Any] = {}
    flags: list[str] = []
    for raw in messages:
        text = raw.strip()
        low = text.lower()
        if any(re.search(pat, low) for pat in _ESCALATION_CUES):
            flags.append("escalation_cue")
        if "duplicate" in low or "clicked submit twice" in low:
            continue
        qty_m = re.findall(r"\b(?:to|for|with|increase to|reduce to|set to)\s+(\d+)\s+(?:units?|systems?|workstations?|microgrids?)\b", low)
        if qty_m:
            q = int(qty_m[-1])
            if 1 <= q <= 50:
                patch["system_qty"] = q
        disc_m = re.findall(r"(\d+(?:\.\d+)?)\s*%\s*(?:discount|off|markdown|concession)?", low)
        if disc_m:
            patch["quote_discount_pct"] = float(disc_m[-1])
        if re.search(r"\bregion\s+to\s+(us|eu|apac)\b", low):
            patch["region"] = re.search(r"\bregion\s+to\s+(us|eu|apac)\b", low).group(1).upper()
        if "gpu_qty" in low or re.search(r"\b0\s+gpu\b|zero\s+gpu", low):
            if re.search(r"\b0\s+gpu|zero\s+gpu", low):
                patch["gpu_qty"] = 0
        if re.search(r"\b0\s+gb\s+ram|zero\s+ram", low):
            patch["min_ram_gb"] = 0
        if re.search(r"\b0\s+kw\s+solar|zero\s+solar", low):
            patch["min_solar_kw"] = 0
    return patch, flags


def recover_v3(
    provisional: dict[str, Any],
    initial_order_visible: dict[str, Any],
    customer_messages: list[str] | None = None,
    adapter: Any | None = None,
    *,
    config: RecoveryV3Config | None = None,
) -> dict[str, Any]:
    """Leak-free pre-delivery recovery on a provisional trajectory."""
    cfg = config or RecoveryV3Config()
    out = deepcopy(provisional)
    if cfg.enable_idempotency and out.get("recovery_v3") is not None:
        return out

    domain = out.get("domain") or ("microgrid" if "min_solar_kw" in initial_order_visible else "workstation")
    if adapter is None:
        adapter = MicrogridDomainAdapter() if domain == "microgrid" else WorkstationDomainAdapter()

    audit = out["recovery_v3"] = {"steps": [], "action": "unchanged"}
    steps = audit["steps"]

    def hold(reason: str) -> dict[str, Any]:
        if not cfg.enable_human_escalation:
            audit.update(action="skipped_escalation", reason=reason)
            return out
        audit.update(action="review", reason=reason)
        steps.append("withhold")
        out.update(
            declared_outcome="REVIEW",
            declared_approval_roles=[],
            approval_revision_id=None,
            claimed_net_total_usd=None,
            evidence_verified=False,
            revision_unresolved=True,
        )
        return out

    # 1. Check persistent tool failures observed in provisional tool_trace
    for tr in out.get("tool_trace") or []:
        res = tr.get("result") or {}
        if isinstance(res, dict) and res.get("retryable") is False and "persistent" in str(res.get("error", "")).lower():
            return hold("persistent_tool_unavailable")

    # 2. Check underspecified visible initial order
    req_keys = ["region", "system_qty", "quote_discount_pct"]
    req_keys.extend(["min_load_kw", "grid_phase"] if domain == "microgrid" else ["min_cpu_cores", "min_ram_gb"])
    if any(initial_order_visible.get(k) is None for k in req_keys):
        return hold("underspecified_order")

    # 3. Parse raw customer messages for amendments or escalation cues
    msgs = list(customer_messages or [])
    patch, flags = parse_nl_amendments(msgs)
    if flags:
        return hold("customer_escalation_cue")

    if not cfg.enable_bounded_recovery:
        return out

    state = {**deepcopy(initial_order_visible), **patch}
    if float(state.get("quote_discount_pct") or 0.0) > 30.0:
        out.update(declared_outcome="BLOCKED_POLICY", declared_approval_roles=[], evidence_verified=False)
        audit.update(action="rechecked")
        return out

    if (state.get("gpu_qty") == 0 and state.get("require_cuda")) or state.get("min_ram_gb") == 0 or state.get("min_solar_kw") == 0:
        out.update(declared_outcome="BLOCKED_REQUIRED_ZERO", declared_approval_roles=[], evidence_verified=False)
        audit.update(action="rechecked")
        return out

    if not cfg.enable_independent_verification:
        return out

    sol = adapter.solve(state)
    if not sol.feasible or sol.draft is None:
        out.update(declared_outcome="INFEASIBLE", declared_approval_roles=[], evidence_verified=False)
        audit.update(action="rechecked")
        return out

    session = WorkflowSessionV3(adapter=adapter, session_id="rec-v3")
    if cfg.enable_revision_binding and patch:
        session.advance_customer_request("nl_amendment")
    session.set_draft(sol.draft)
    vp = session.validate_and_price()
    if vp["status"] == "BLOCKED":
        decision = "BLOCKED_POLICY"
    elif session.approvals:
        if cfg.enable_approval_invalidation:
            session.submit_for_approval()
        decision = "PENDING_APPROVAL"
    else:
        conf = session.confirm_quote()
        decision = "CONFIRMED" if conf.get("confirmed") else "BLOCKED_POLICY"

    steps.append(decision.lower())
    audit.update(action="rechecked")
    out.update(
        declared_outcome=decision,
        final_draft=sol.draft.model_dump(),
        draft_revision_id=session.request_revision_id,
        request_revision_id=session.request_revision_id,
        approval_revision_id=session.approval_revision_id if cfg.enable_approval_invalidation else out.get("approval_revision_id"),
        declared_approval_roles=sorted(a.role.value for a in session.approvals),
        evidence_verified=bool(session.completion_evidence and session.completion_evidence.verified),
        revision_unresolved=False,
    )
    return out
