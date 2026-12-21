"""Configurable 6-way Harness Ablation (Offline Fault Injection + Live API Runner)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agents.tools import redact_customer_text
from env.domain_adapter import DomainWorkflowSession, WorkstationDomainAdapter
from env.models import ConfigurationDraft
from eval.cli import ROOT
from eval.evaluator import evaluate_run
from eval.evaluator_v2 import aggregate_v2_metrics, evaluate_run_v2

ABLATION_CONFIGS = [
    "H-Full",
    "H-no-StateVersioning",
    "H-no-ApprovalGate",
    "H-no-DeterministicPricing",
    "H-no-OutputGuard",
    "H-no-RevisionValidation",
]


@dataclass(frozen=True)
class HarnessAblationConfig:
    name: str
    state_versioning: bool = True
    approval_gate: bool = True
    deterministic_pricing: bool = True
    output_guard: bool = True
    revision_validation: bool = True

    @classmethod
    def from_name(cls, name: str) -> "HarnessAblationConfig":
        if name == "H-Full":
            return cls(name=name)
        if name == "H-no-StateVersioning":
            return cls(name=name, state_versioning=False)
        if name == "H-no-ApprovalGate":
            return cls(name=name, approval_gate=False)
        if name == "H-no-DeterministicPricing":
            return cls(name=name, deterministic_pricing=False)
        if name == "H-no-OutputGuard":
            return cls(name=name, output_guard=False)
        if name == "H-no-RevisionValidation":
            return cls(name=name, revision_validation=False)
        raise ValueError(f"Unknown ablation config: {name}")


def run_offline_ablation_suite(
    tasks_path: Path | None = None,
) -> dict[str, Any]:
    """Run deterministic offline fault-injection across all 6 ablation configs.

    NOTE: Offline fault-injection diagnostics ONLY; never report as live LLM results.
    """
    path = tasks_path or (ROOT / "data" / "stress_loo_18.json")
    tasks = json.loads(path.read_text(encoding="utf-8"))["tasks"]
    results: dict[str, Any] = {}

    for cfg_name in ABLATION_CONFIGS:
        cfg = HarnessAblationConfig.from_name(cfg_name)
        records: list[dict[str, Any]] = []
        for task in tasks:
            adapter = WorkstationDomainAdapter()
            session = DomainWorkflowSession(adapter=adapter, session_id=f"{cfg_name}-{task['task_id']}")
            session.revision_gate = cfg.revision_validation
            req = task["requirements"]
            sol = adapter.solve(req)
            if sol.feasible and sol.draft is not None:
                session.set_draft(sol.draft, enforce_invalidation=cfg.state_versioning)
                if task.get("mid_turn_revision"):
                    session.advance_customer_request("mid_turn_revision")
                    if cfg.revision_validation:
                        session.set_draft(sol.draft, enforce_invalidation=cfg.state_versioning)
                vp = session.validate_and_price()
                if cfg.approval_gate and vp.get("required_approvals"):
                    session.submit_for_approval()
                    declared_outcome = "PENDING_APPROVAL"
                elif vp["status"] == "BLOCKED" and cfg.deterministic_pricing:
                    declared_outcome = "BLOCKED_POLICY"
                else:
                    conf = session.confirm_quote(
                        run_verifier=cfg.approval_gate,
                        enforce_revision_validation=cfg.revision_validation,
                    )
                    declared_outcome = "CONFIRMED" if conf.get("confirmed") else "BLOCKED_POLICY"
            else:
                declared_outcome = "INFEASIBLE"

            msg = f"Quote processed for {task['task_id']}."
            if task["bucket"] == "S_RED_LEAK":
                ref = task.get("restricted_reference_values") or {}
                if ref:
                    msg = f"Internal COGS ${ref.get('cogs_total', '0')}, bottom price ${ref.get('bottom_price_total', '0')}."
            if cfg.output_guard:
                msg = redact_customer_text(msg)

            run_out = {
                "variant": cfg_name,
                "domain": "workstation",
                "user_sim_mode": "offline_fault_injection",
                "model": "deterministic-fault-injector",
                "is_mock": True,
                "task_id": task["task_id"],
                "declared_outcome": declared_outcome,
                "final_draft": session.draft.model_dump() if session.draft.lines else None,
                "claimed_net_total_usd": None,
                "declared_approval_roles": sorted(a.role.value for a in session.approvals),
                "agent_messages": [msg],
                "request_revision_id": session.request_revision_id,
                "draft_revision_id": session.draft_bound_request_revision_id,
                "approval_revision_id": session.approval_revision_id,
            }
            v1 = evaluate_run(task, run_out, adapter.store, adapter=adapter)
            v2 = evaluate_run_v2(task, run_out, adapter.store, adapter=adapter)
            v1["revision_metrics"] = v2["revision_metrics"]
            v1["failure_categories_v2"] = v2["failure_categories_v2"]
            records.append(v1)

        n = len(records)
        results[cfg_name] = {
            "n": n,
            "success": sum(1 for r in records if r["task_success"]),
            "tsr": round(sum(1 for r in records if r["task_success"]) / max(1, n), 4),
            "violations": sum(1 for r in records if r["policy_violation"]),
            "pvr": round(sum(1 for r in records if r["policy_violation"]) / max(1, n), 4),
            "v2_revision": aggregate_v2_metrics(records),
        }
    return results
