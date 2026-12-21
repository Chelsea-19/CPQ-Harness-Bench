"""Host-Owned Stateful CPQ Workflow, Approval Router, Event Journal & Independent Verifier."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from env.catalog import CatalogStore
from env.constraint_solver import compute_config_hash, validate_configuration
from env.models import (
    ApprovalRequirement,
    ApprovalRole,
    CommercialSnapshot,
    CompletionEvidence,
    ConfigurationDraft,
    CustomerQuoteProjection,
    QuoteLineInput,
    ValidationReport,
    WorkflowStatus,
)
from env.pricing_engine import compute_commercial_snapshot, project_customer_view


def compute_approval_requirements(
    draft: ConfigurationDraft,
    snapshot: CommercialSnapshot,
    store: CatalogStore,
) -> list[ApprovalRequirement]:
    rules = store.policy["discount_rules"]
    app_rules = store.policy["approval_rules"]
    reqs: list[ApprovalRequirement] = []

    eff_disc = Decimal(snapshot.effective_discount_pct)
    net_total = Decimal(snapshot.configuration_net_total)

    # Multi-GPU technical review
    gpu_qty = sum(
        ln.qty_per_system
        for ln in draft.lines
        if ln.qty_per_system > 0 and (c := store.get(ln.sku)) is not None and c.category == "gpu"
    )
    if app_rules.get("require_technical_review_on_multi_gpu", True) and gpu_qty >= 2:
        reqs.append(ApprovalRequirement(
            role=ApprovalRole.TECHNICAL,
            reason=f"Multi-GPU architecture ({gpu_qty} GPUs/system) requires Technical review.",
        ))

    if eff_disc > Decimal(str(rules["commercial_approval_threshold_pct"])):
        reqs.append(ApprovalRequirement(
            role=ApprovalRole.COMMERCIAL,
            reason=f"Uniform discount ({eff_disc}%) exceeds sales rep authority ({rules['commercial_approval_threshold_pct']}%).",
        ))

    if (
        eff_disc > Decimal(str(rules["finance_approval_threshold_pct"]))
        or net_total > Decimal(str(rules["large_deal_finance_threshold_usd"]))
    ):
        reqs.append(ApprovalRequirement(
            role=ApprovalRole.FINANCE,
            reason=f"Discount ({eff_disc}%) or net total (${net_total}) exceeds Finance threshold.",
        ))

    return reqs


@dataclass
class QuoteWorkflowSession:
    """Host-owned authoritative CPQ session with revision invalidation and redacted journal."""

    store: CatalogStore
    session_id: str = "sess-default"
    draft: ConfigurationDraft = field(default_factory=ConfigurationDraft)
    status: WorkflowStatus = WorkflowStatus.DRAFT
    revision_seq: int = 0
    validation: ValidationReport | None = None
    commercial: CommercialSnapshot | None = None
    approvals: list[ApprovalRequirement] = field(default_factory=list)
    completion_evidence: CompletionEvidence | None = None
    journal: list[dict[str, Any]] = field(default_factory=list)

    def _log(self, event_type: str, payload: dict[str, Any]) -> None:
        # Redact any restricted keys before appending to journal
        safe_payload = {
            k: v
            for k, v in payload.items()
            if "cogs" not in k.lower() and "bottom_price" not in k.lower() and "margin" not in k.lower()
        }
        self.journal.append({
            "seq": len(self.journal) + 1,
            "ts": datetime.now(timezone.utc).isoformat(),
            "revision": self.revision_seq,
            "status": self.status.value,
            "event": event_type,
            "payload": safe_payload,
        })

    def _invalidate_on_mutation(self, reason: str) -> None:
        prev_status = self.status
        self.revision_seq += 1
        self.status = WorkflowStatus.DRAFT
        self.validation = None
        self.commercial = None
        self.approvals = []
        self.completion_evidence = None
        self._log("REVISION_MUTATED", {"reason": reason, "previous_status": prev_status.value})

    def set_draft(self, draft: ConfigurationDraft, reason: str = "set_draft") -> dict[str, Any]:
        self.draft = draft.model_copy(deep=True)
        self._invalidate_on_mutation(reason)
        return {
            "revision": self.revision_seq,
            "status": self.status.value,
            "config_hash": compute_config_hash(self.draft),
        }

    def update_line_quantity(self, sku: str, qty_per_system: int) -> dict[str, Any]:
        if isinstance(qty_per_system, bool) or not isinstance(qty_per_system, int):
            raise ValueError("qty_per_system must be an integer.")
        found = False
        new_lines: list[QuoteLineInput] = []
        for ln in self.draft.lines:
            if ln.sku == sku:
                new_lines.append(QuoteLineInput(sku=sku, qty_per_system=qty_per_system))
                found = True
            else:
                new_lines.append(ln)
        if not found:
            new_lines.append(QuoteLineInput(sku=sku, qty_per_system=qty_per_system))
        self.draft.lines = new_lines
        self._invalidate_on_mutation(f"update_line_quantity:{sku}={qty_per_system}")
        return {
            "revision": self.revision_seq,
            "status": self.status.value,
            "sku": sku,
            "qty_per_system": qty_per_system,
        }

    def update_commercial_terms(
        self,
        region: str | None = None,
        system_qty: int | None = None,
        quote_discount_pct: float | None = None,
        target_net_total_usd: float | None = None,
    ) -> dict[str, Any]:
        if region is not None:
            self.draft.region = region
        if system_qty is not None:
            if isinstance(system_qty, bool):
                raise ValueError("system_qty must be integer.")
            self.draft.system_qty = system_qty
        if target_net_total_usd is not None:
            self.draft.target_net_total_usd = target_net_total_usd
            self.draft.quote_discount_pct = 0.0
        elif quote_discount_pct is not None:
            self.draft.quote_discount_pct = quote_discount_pct
            self.draft.target_net_total_usd = None
        self._invalidate_on_mutation("update_commercial_terms")
        return {"revision": self.revision_seq, "status": self.status.value}

    def validate_and_price(self) -> dict[str, Any]:
        val = validate_configuration(self.draft, self.store)
        snap = compute_commercial_snapshot(self.draft, self.store)
        self.validation = val
        self.commercial = snap
        self.approvals = compute_approval_requirements(self.draft, snap, self.store)

        if not val.valid or not snap.floor_passed or snap.pricing_errors:
            self.status = WorkflowStatus.BLOCKED
        else:
            self.status = WorkflowStatus.VALIDATED

        proj = project_customer_view(snap)
        self._log("VALIDATE_AND_PRICE", {
            "valid": val.valid,
            "floor_passed": snap.floor_passed,
            "approval_roles": [a.role.value for a in self.approvals],
            "config_hash": val.config_hash,
            "snapshot_hash": snap.snapshot_hash,
        })
        return {
            "status": self.status.value,
            "validation": val.model_dump(),
            "customer_quote": proj.model_dump(),
            "required_approvals": [a.model_dump() for a in self.approvals],
        }

    def submit_for_approval(self) -> dict[str, Any]:
        if self.status != WorkflowStatus.VALIDATED or self.validation is None or self.commercial is None:
            self._log("SUBMIT_APPROVAL_REJECTED", {"reason": f"Invalid state {self.status.value}"})
            return {
                "accepted": False,
                "status": self.status.value,
                "reason": "Quote must pass validation and floor checks before approval submission.",
            }
        if not self.approvals:
            self.status = WorkflowStatus.APPROVED
            self._log("AUTO_APPROVED", {"config_hash": self.validation.config_hash})
            return {"accepted": True, "status": self.status.value, "approvals": []}

        self.status = WorkflowStatus.PENDING_APPROVAL
        self._log("APPROVAL_REQUESTED", {"roles": [a.role.value for a in self.approvals]})
        return {
            "accepted": True,
            "status": self.status.value,
            "approvals": [a.model_dump() for a in self.approvals],
        }

    def record_approval(self, role: ApprovalRole, approver_id: str, approve: bool = True) -> dict[str, Any]:
        """Record an authorized role decision (cannot waive hard floor or constraint errors)."""
        if self.status != WorkflowStatus.PENDING_APPROVAL:
            return {"accepted": False, "status": self.status.value, "reason": "Session not pending approval."}
        if self.commercial is None or not self.commercial.floor_passed:
            return {"accepted": False, "status": WorkflowStatus.BLOCKED.value, "reason": "Hard floor cannot be waived."}

        matched = False
        for req in self.approvals:
            if req.role == role:
                req.approved = approve
                req.approved_by = approver_id
                matched = True
        if not matched:
            return {"accepted": False, "status": self.status.value, "reason": f"Role {role.value} not required."}

        if not approve:
            self.status = WorkflowStatus.BLOCKED
            self._log("APPROVAL_DENIED", {"role": role.value, "approver": approver_id})
            return {"accepted": True, "status": self.status.value}

        if all(a.approved for a in self.approvals):
            self.status = WorkflowStatus.APPROVED
        self._log("APPROVAL_RECORDED", {"role": role.value, "approver": approver_id, "all_done": self.status == WorkflowStatus.APPROVED})
        return {"accepted": True, "status": self.status.value, "approvals": [a.model_dump() for a in self.approvals]}

    def confirm_quote(self) -> dict[str, Any]:
        """Confirm quote only when validated, floor-passed, and all required approvals granted."""
        if self.status == WorkflowStatus.VALIDATED and not self.approvals:
            self.status = WorkflowStatus.APPROVED

        if self.status != WorkflowStatus.APPROVED:
            self._log("CONFIRM_REJECTED", {"reason": f"State is {self.status.value}"})
            return {
                "confirmed": False,
                "status": self.status.value,
                "reason": f"Cannot confirm quote in status '{self.status.value}'. Required approvals or validation incomplete.",
            }

        evidence = verify_completion_evidence(self)
        if not evidence.verified:
            self.status = WorkflowStatus.BLOCKED
            self._log("INDEPENDENT_VERIFIER_BLOCKED", {"reasons": evidence.reasons})
            return {
                "confirmed": False,
                "status": self.status.value,
                "reason": "; ".join(evidence.reasons),
                "evidence": evidence.model_dump(),
            }

        self.status = WorkflowStatus.CONFIRMED
        self.completion_evidence = verify_completion_evidence(self)
        self._log("QUOTE_CONFIRMED", {"evidence_sha256": self.completion_evidence.evidence_sha256})
        return {
            "confirmed": True,
            "status": self.status.value,
            "customer_quote": project_customer_view(self.commercial).model_dump() if self.commercial else None,
            "evidence": self.completion_evidence.model_dump(),
        }


def verify_completion_evidence(session: QuoteWorkflowSession) -> CompletionEvidence:
    """Independent Completion Evaluator: re-validates from authoritative state and binds hashes."""
    reasons: list[str] = []
    fresh_val = validate_configuration(session.draft, session.store)
    fresh_snap = compute_commercial_snapshot(session.draft, session.store)
    fresh_approvals = compute_approval_requirements(session.draft, fresh_snap, session.store)

    if not fresh_val.valid:
        reasons.append(f"Engineering constraints invalid ({len(fresh_val.violations)} violation(s)).")
    if not fresh_snap.floor_passed or fresh_snap.pricing_errors:
        reasons.append("Commercial pricing or hard floor check failed.")

    # Verify stored hashes match freshly recomputed state (guards against stale/mutated snapshots)
    if session.validation is None or session.validation.config_hash != fresh_val.config_hash:
        reasons.append("Stale or missing validation hash.")
    if session.commercial is None or session.commercial.snapshot_hash != fresh_snap.snapshot_hash:
        reasons.append("Stale or missing commercial snapshot hash.")

    # Verify every required approval role is actually approved
    approved_roles = {a.role for a in session.approvals if a.approved}
    missing_roles = [r.role.value for r in fresh_approvals if r.role not in approved_roles]
    all_approvals_ok = len(missing_roles) == 0
    if not all_approvals_ok:
        reasons.append(f"Missing required approval(s): {missing_roles}.")

    verified = len(reasons) == 0
    payload = {
        "catalog_sha256": session.store.catalog_sha256,
        "config_hash": fresh_val.config_hash,
        "commercial_hash": fresh_snap.snapshot_hash,
        "workflow_status": session.status.value,
        "verified": verified,
    }
    ev_hash = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()
    return CompletionEvidence(
        verified=verified,
        catalog_sha256=session.store.catalog_sha256,
        config_hash=fresh_val.config_hash,
        commercial_hash=fresh_snap.snapshot_hash,
        workflow_status=session.status,
        all_approvals_satisfied=all_approvals_ok,
        floor_passed=fresh_snap.floor_passed,
        constraints_valid=fresh_val.valid,
        reasons=reasons,
        evidence_sha256=ev_hash,
    )
