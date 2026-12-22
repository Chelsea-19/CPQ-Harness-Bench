"""Evidence-gated recovery over visible orders. The output is never an external commit."""

from dataclasses import dataclass
from typing import Any

from agents.selective import interpret, reroute, withhold
from env.quote_audit import LIVE, audit

REFUSALS = frozenset(("INFEASIBLE", "BLOCKED_POLICY", "BLOCKED_REQUIRED_ZERO"))


@dataclass(frozen=True)
class Decision:
    proposal: dict[str, Any]
    action: str
    reason: str
    rebuilds: int


def adaptive(initial, messages, provisional, adapter):
    """Keep a verified quote. Challenge unsupported refusals once under the same policy."""
    prev = provisional
    if prev.get("error"):
        return Decision(prev, "error", "no_proposal", 0)

    def hold(reason, attempts=0):
        out = withhold(prev, reason)
        out.update(confirmation=None, draft_revision_id=None, revision_unresolved=True)
        return Decision(out, "review", reason, attempts)

    if prev.get("duplicate_commits") or prev.get("idempotency_violation"):
        return hold("duplicate_commit")
    if not messages or any(
        "persistent_unavailable" in str(t.get("result")) for t in prev.get("tool_trace", [])
    ):
        return hold("missing_observation")
    state, ambiguous = interpret(initial, messages)
    required = ["region", "system_qty", "quote_discount_pct"]
    required += (
        ["grid_phase", "min_load_kw"]
        if adapter.domain_name == "microgrid"
        else ["min_cpu_cores", "min_ram_gb"]
    )
    if ambiguous or any(state.get(k) is None for k in required):
        return hold("ambiguous")
    rev = len(messages)
    if rev != prev.get("request_revision_id"):
        return hold("unbound_turn")
    outcome = prev.get("declared_outcome")
    issue = audit(adapter, state, rev, prev)
    if prev.get("binding_denial"):
        return hold("external_denial")
    if outcome in LIVE and not issue:
        return Decision(prev, "preserve", "verified_live", 0)
    if outcome == "REVIEW":
        return hold("operator_hold")
    try:
        replacement = reroute(prev, state, rev, adapter)
    except (KeyError, ValueError, TypeError, ArithmeticError):
        return hold("invalid_request", 1)
    new = replacement["declared_outcome"]
    if new in REFUSALS:
        return Decision(dict(replacement, confirmation=None), "refuse", "recomputed_constraint", 1)
    if new not in LIVE or audit(adapter, state, rev, replacement):
        return hold("unverified_rebuild", 1)
    reason = "unsupported_refusal" if outcome in REFUSALS else issue or "incomplete"
    return Decision(replacement, "replace", reason, 1)
