"""Host contract for a provisional quote. No benchmark labels or policy decisions."""

from decimal import Decimal, InvalidOperation
from env.models import ConfigurationDraft
from env.domain_adapter import DomainWorkflowSession

LIVE = {"CONFIRMED", "PENDING_APPROVAL"}


def proof(adapter, draft):
    session = DomainWorkflowSession(adapter, "independent-check")
    session.set_draft(draft)
    session.validate_and_price()
    if session.approvals or not session.confirm_quote().get("confirmed"):
        return None
    return session.completion_evidence.model_dump(mode="json")


def audit(adapter, order, revision, result):
    """Recompute catalog facts. Never trust a revision match as proof of content."""
    if result.get("idempotency_violation") or result.get("duplicate_commits", 0):
        return "duplicate_commit"
    if result.get("request_revision_id") != revision:
        return "wrong_request"
    if result.get("declared_outcome") not in LIVE:
        return None
    if result.get("draft_revision_id") != revision or result.get("revision_unresolved"):
        return "stale_draft"
    try:
        draft = ConfigurationDraft.model_validate(result["final_draft"], strict=True)
        if (
            draft.system_qty < 1
            or draft.target_net_total_usd is not None
            or not 0 <= draft.quote_discount_pct <= 30
            or any(getattr(draft, k) != order[k] for k in ("system_qty", "region", "quote_discount_pct"))
        ):
            return "wrong_terms"
        if not draft.lines or any(x.qty_per_system < 0 or not adapter.store.get(x.sku) for x in draft.lines):
            return "invalid_lines"
        if not adapter.validate(draft).valid:
            return "invalid_configuration"
        snap = adapter.price(draft)
        net = Decimal(snap.configuration_net_total)
        if (
            not snap.floor_passed
            or snap.pricing_errors
            or result.get("host_currency") != snap.currency
            or result.get("host_snapshot") != snap.snapshot_hash
            or Decimal(str(result.get("host_price"))) != net
        ):
            return "invalid_snapshot"
        if (
            result.get("claimed_net_total_usd") is not None
            and Decimal(str(result["claimed_net_total_usd"])) != net
        ):
            return "wrong_claim"
        if adapter.check_requirements(draft, order, float(net)):
            return "unmet_requirements"
        roles = sorted(a.role.value for a in adapter.approvals(draft, snap))
        if sorted(result["declared_approval_roles"]) != roles:
            return "wrong_roles"
        if roles:
            if (
                result["declared_outcome"] != "PENDING_APPROVAL"
                or result.get("approval_revision_id") != revision
            ):
                return "stale_approval"
        elif result["declared_outcome"] != "CONFIRMED" or result.get("evidence_verified") is not True:
            return "missing_confirmation"
        elif result.get("approval_revision_id") not in (None, revision):
            return "unexpected_approval"
        elif not result.get("confirmation") or result["confirmation"] != proof(adapter, draft):
            return "invalid_evidence"
    except (KeyError, ValueError, TypeError, AttributeError, InvalidOperation, IndexError):
        return "malformed_quote"
    return None
