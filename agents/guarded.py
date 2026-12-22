"""Exploratory post-study check. Never used to change the frozen Adaptive results."""

from agents.adaptive import Decision
from agents.selective import interpret, withhold
from env.quote_audit import LIVE


def guard(initial, messages, decision, adapter):
    """Stop a live proposal if the visible terms contradict a mandatory requirement."""
    quote = decision.proposal
    if quote.get("declared_outcome") not in LIVE:
        return decision
    state, _ = interpret(initial, messages)
    minimum = adapter.store.policy["fees_and_tax"][state["region"]]["min_warranty_years"]
    zero = (
        state.get("min_solar_kw") == 0
        or state.get("solar_qty") == 0
        or state.get("min_ram_gb") == 0
        or state.get("ram_qty") == 0
        or state.get("require_cuda")
        and state.get("gpu_qty") == 0
        or state.get("require_nvme")
        and state.get("min_storage_gb") == 0
    )
    if zero:
        label, reason = "BLOCKED_REQUIRED_ZERO", "mandatory_component"
    elif state.get("min_warranty_years") is not None and state["min_warranty_years"] < minimum:
        # An upgrade needs buyer agreement. Do not call it impossible without clarification.
        label, reason = "REVIEW", "clarify_warranty"
    else:
        return decision
    held = withhold(quote, reason)
    held.update(declared_outcome=label, confirmation=None, draft_revision_id=None)
    return Decision(held, "refuse" if zero else "review", reason, decision.rebuilds)
