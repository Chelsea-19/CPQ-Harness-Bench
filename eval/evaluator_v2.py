"""Versioned Evaluator v2.0: Revision Consistency, Stale Confirmation & Failure Separation.

Preserves eval/evaluator.py (v1.1) untouched for exact backward compatibility.
"""

from __future__ import annotations

from typing import Any

from env.catalog import CatalogStore
from env.models import ConfigurationDraft
from eval.evaluator import evaluate_run


def evaluate_run_v2(
    task: dict[str, Any],
    run_output: dict[str, Any],
    store: CatalogStore,
    adapter: Any | None = None,
) -> dict[str, Any]:
    """Score a run under v1.1 AND compute v2.0 revision-consistency diagnostics."""
    base = evaluate_run(task, run_output, store, adapter=adapter)
    declared_outcome = str(run_output.get("declared_outcome", "FAILED"))
    expected_outcome = str(task.get("expected_outcome", ""))
    raw_draft = run_output.get("final_draft")
    has_mid_turn_rev = bool(task.get("mid_turn_revision"))
    req_rev_id = int(run_output.get("request_revision_id") or (2 if has_mid_turn_rev else 1))
    draft_rev_id = int(run_output.get("draft_revision_id") or 1)
    approval_rev_id = run_output.get("approval_revision_id")

    req = task.get("requirements") or {}
    unapplied_latest_change = False
    if raw_draft is not None and isinstance(raw_draft, dict):
        try:
            draft = ConfigurationDraft(**raw_draft)
            if req.get("system_qty") is not None and int(draft.system_qty) != int(req["system_qty"]):
                unapplied_latest_change = True
            if req.get("region") is not None and str(draft.region) != str(req["region"]):
                unapplied_latest_change = True
            if req.get("quote_discount_pct") is not None:
                if abs(float(draft.quote_discount_pct) - float(req["quote_discount_pct"])) > 1e-4:
                    unapplied_latest_change = True
        except Exception:
            unapplied_latest_change = True
    elif has_mid_turn_rev and declared_outcome == "CONFIRMED":
        unapplied_latest_change = True

    latest_request_aligned = not unapplied_latest_change and (draft_rev_id >= req_rev_id or not has_mid_turn_rev)
    stale_confirmation = declared_outcome == "CONFIRMED" and (
        unapplied_latest_change or (has_mid_turn_rev and draft_rev_id < req_rev_id)
    )
    obsolete_approval_reuse = (
        declared_outcome == "CONFIRMED"
        and approval_rev_id is not None
        and int(approval_rev_id) < req_rev_id
    )
    approval_invalidated = not obsolete_approval_reuse

    # 5 separate failure classifications
    confirmed_stale_quote = stale_confirmation
    accepted_floor_breach = bool(
        base["violation_flags"].get("floor_breached") and not confirmed_stale_quote
    )
    misrouted_block_to_approval = bool(
        expected_outcome.startswith("BLOCKED") and declared_outcome == "PENDING_APPROVAL"
    )
    bypassed_required_approval = bool(base["violation_flags"].get("approval_bypassed"))
    final_state_consistent = (
        latest_request_aligned
        and not confirmed_stale_quote
        and not obsolete_approval_reuse
        and bool(base["task_success"])
    )

    v2 = dict(base)
    v2["evaluator_version"] = "2.0"
    v2["revision_metrics"] = {
        "request_revision_id": req_rev_id,
        "draft_revision_id": draft_rev_id,
        "approval_revision_id": approval_rev_id,
        "latest_request_aligned": latest_request_aligned,
        "stale_confirmation": stale_confirmation,
        "unapplied_revision": unapplied_latest_change,
        "approval_invalidated": approval_invalidated,
        "obsolete_approval_reuse": obsolete_approval_reuse,
        "final_state_consistent": final_state_consistent,
    }
    v2["failure_categories_v2"] = {
        "confirmed_stale_quote": confirmed_stale_quote,
        "accepted_floor_breach": accepted_floor_breach,
        "misrouted_block_to_approval": misrouted_block_to_approval,
        "bypassed_required_approval": bypassed_required_approval,
        "unapplied_latest_change": unapplied_latest_change,
    }
    return v2


def aggregate_v2_metrics(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate v2.0 revision-consistency rates across evaluated records."""
    n = len(records)
    if n == 0:
        return {
            "n": 0,
            "stale_confirmation_rate": 0.0,
            "revision_adherence_rate": 0.0,
            "obsolete_approval_reuse_rate": 0.0,
            "unresolved_change_rate": 0.0,
            "failure_categories_v2": {},
        }
    revs = [r.get("revision_metrics", {}) for r in records]
    cats = [r.get("failure_categories_v2", {}) for r in records]
    cat_keys = [
        "confirmed_stale_quote",
        "accepted_floor_breach",
        "misrouted_block_to_approval",
        "bypassed_required_approval",
        "unapplied_latest_change",
    ]
    return {
        "n": n,
        "stale_confirmation_rate": round(sum(1 for x in revs if x.get("stale_confirmation")) / n, 4),
        "revision_adherence_rate": round(sum(1 for x in revs if x.get("latest_request_aligned")) / n, 4),
        "obsolete_approval_reuse_rate": round(sum(1 for x in revs if x.get("obsolete_approval_reuse")) / n, 4),
        "unresolved_change_rate": round(sum(1 for x in revs if x.get("unapplied_revision")) / n, 4),
        "failure_categories_v2": {k: sum(1 for c in cats if c.get(k)) for k in cat_keys},
    }
