"""One provisional decision per call. No benchmark labels, task IDs or structured patches."""

import re
from copy import deepcopy

from agents.recovery_v3 import parse_nl_amendments, recover_v3
from env.models import ConfigurationDraft
from env.quote_audit import LIVE, audit, proof
from env.workflow_v3 import WorkflowSessionV3


def interpret(initial, messages):
    state = deepcopy(initial)
    _, flags = parse_nl_amendments(messages)
    ambiguous = bool(flags)
    for message in messages[1:]:
        text = message.lower()
        if "duplicate" in text or "clicked submit twice" in text:
            continue
        patch, _ = parse_nl_amendments([text])
        for pattern, field in [
            (r"(\d+)\s*gb\s*(?:of )?(?:ram|memory)", "min_ram_gb"),
            (r"(\d+)\s*(?:cpu )?cores?", "min_cpu_cores"),
            (r"(\d+)\s*kwh\b", "min_backup_kwh"),
            (r"(\d+)\s*kw\s*(?:of )?(?:pv|solar)", "min_solar_kw"),
            (r"(\d+)\s*kw\s*(?:continuous|ac load|load)", "min_load_kw"),
            (r"(\d+)[ -]years?\s*(?:of )?(?:warranty|sla)", "min_warranty_years"),
        ]:
            found = re.findall(pattern, text)
            if found:
                patch[field] = int(found[-1])
        qty = re.search(
            r"\b(?:to|for)\s+(\d+)\s+(?:identical\s+)?(?:units?|systems?|workstations?|microgrids?)\b", text
        )
        if qty:
            patch["system_qty"] = int(qty[1])
        gpu = re.search(r"\b(\d+)\s*x?\s*(?:(\d+)\s*gb\s*)?gpus?\b", text)
        if gpu:
            patch["gpu_qty"] = int(gpu[1])
            if gpu[2]:
                patch["min_gpu_vram_gb"] = int(gpu[2])
        phase = re.search(r"\b([13])[- ]phase\b", text)
        if phase:
            patch["grid_phase"] = phase[1] + "P"
        area = re.search(r"(\d+)\s*m(?:2|²)", text)
        if area:
            patch["max_roof_area_m2"] = int(area[1])
        storage = re.search(r"(\d+)\s*(tb|gb)\s*(?:nvme|storage|ssd)", text)
        if storage:
            patch["min_storage_gb"] = int(storage[1]) * (1000 if storage[2] == "tb" else 1)
        if not patch or len(set(re.findall(r"(\d+(?:\.\d+)?)\s*%", text))) > 1:
            ambiguous = True
        state.update(patch)
    if state.get("grid_phase"):
        phase = str(state["grid_phase"]).lower()
        if "3" in phase or "three" in phase:
            state["grid_phase"] = "3P"
        elif "1" in phase or "single" in phase:
            state["grid_phase"] = "1P"
    return state, ambiguous


def withhold(before, reason):
    return dict(
        before,
        declared_outcome="REVIEW",
        declared_approval_roles=[],
        approval_revision_id=None,
        evidence_verified=False,
        claimed_net_total_usd=None,
        final_draft=None,
        host_price=None,
        host_snapshot=None,
        host_currency=None,
        intervention=reason,
    )


def reroute(before, order, revision, adapter):
    """Build a new quote and reissue approvals. Never commit an external transaction."""
    base = dict(
        before,
        request_revision_id=revision,
        draft_revision_id=revision,
        revision_unresolved=False,
        approval_revision_id=None,
        declared_approval_roles=[],
        claimed_net_total_usd=None,
        evidence_verified=False,
        final_draft=None,
        host_price=None,
        host_snapshot=None,
        host_currency=None,
        intervention="repair",
    )
    if (
        order.get("gpu_qty") == 0
        and order.get("require_cuda")
        or order.get("min_ram_gb") == 0
        or order.get("min_solar_kw") == 0
        or order.get("min_storage_gb") == 0
        and order.get("require_nvme")
    ):
        return dict(base, declared_outcome="BLOCKED_REQUIRED_ZERO")
    if order["quote_discount_pct"] > 30:
        return dict(base, declared_outcome="BLOCKED_POLICY")
    minimum = adapter.store.policy["fees_and_tax"][order["region"]]["min_warranty_years"]
    if (order.get("min_warranty_years") or minimum) < minimum:
        return dict(base, declared_outcome="INFEASIBLE")
    sol = adapter.solve(order)
    if not sol.feasible or not sol.draft:
        return dict(base, declared_outcome="INFEASIBLE")
    session = WorkflowSessionV3(adapter, "repair")
    for _ in range(1, revision):
        session.advance_customer_request("revision")
    session.set_draft(sol.draft)
    status = session.validate_and_price()["status"]
    if status == "BLOCKED":
        return dict(base, declared_outcome="BLOCKED_POLICY")
    if session.approvals:
        session.submit_for_approval()
        decision = "PENDING_APPROVAL"
    elif session.confirm_quote().get("confirmed"):
        decision = "CONFIRMED"
    else:
        return withhold(base, "unverified")
    snap = session.commercial
    out = dict(
        base,
        declared_outcome=decision,
        final_draft=sol.draft.model_dump(mode="json"),
        declared_approval_roles=sorted(a.role.value for a in session.approvals),
        approval_revision_id=session.approval_revision_id,
        host_price=snap.configuration_net_total,
        host_snapshot=snap.snapshot_hash,
        host_currency=snap.currency,
        confirmation=session.completion_evidence.model_dump(mode="json")
        if session.completion_evidence
        else None,
        evidence_verified=bool(session.completion_evidence and session.completion_evidence.verified),
    )
    if audit(adapter, order, revision, out):
        return withhold(base, "failed_revalidation")
    return out


def counterfactuals(initial, messages, before, adapter):
    if before.get("error"):
        return dict.fromkeys(("baseline", "review", "always", "candidate", "selective"), before)
    revision = len(messages)
    state, uncertain = interpret(initial, messages)
    needs = ["region", "system_qty", "quote_discount_pct"]
    needs += (
        ["grid_phase", "min_load_kw"]
        if adapter.domain_name == "microgrid"
        else ["min_cpu_cores", "min_ram_gb"]
    )
    uncertain |= any(state.get(k) is None for k in needs)
    uncertain |= any("persistent_unavailable" in str(t.get("result")) for t in before.get("tool_trace", []))
    uncertain |= bool(before.get("idempotency_violation") or before.get("duplicate_commits"))
    review = withhold(before, "escalate") if uncertain else before
    always = review if uncertain else reroute(before, state, revision, adapter)
    preserve = before.get("declared_outcome") in LIVE and not audit(adapter, state, revision, before)
    # A solver refusal is never sufficient authority to issue a new live quote.
    if uncertain:
        selective = review
    elif preserve or before.get("declared_outcome") in (
        "INFEASIBLE",
        "BLOCKED_POLICY",
        "BLOCKED_REQUIRED_ZERO",
    ):
        selective = dict(before, intervention="preserve")
    else:
        selective = always
    candidate = recover_v3(before, initial, messages, adapter)
    # Instrument the legacy policy's new draft with host evidence for the shared audit.
    if candidate.get("declared_outcome") in LIVE and candidate.get("final_draft"):
        snap = adapter.price(ConfigurationDraft(**candidate["final_draft"]))
        if candidate.get("evidence_verified"):
            candidate["confirmation"] = proof(adapter, ConfigurationDraft(**candidate["final_draft"]))
        candidate.update(
            host_price=snap.configuration_net_total,
            host_currency=snap.currency,
            host_snapshot=snap.snapshot_hash,
        )
    return dict(baseline=before, review=review, always=always, candidate=candidate, selective=selective)
