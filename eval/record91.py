"""Minimize a private sandbox trace to a replayable decision. Drop all dialogue and tool arguments."""


def minimize(row):
    raw = row["proposal"]
    fields = (
        "error domain request_revision_id draft_revision_id approval_revision_id revision_unresolved "
        "declared_outcome host_price host_currency host_snapshot final_draft claimed_net_total_usd "
        "declared_approval_roles evidence_verified turns tool_calls prompt_tokens completion_tokens "
        "idempotency_violation duplicate_commits"
    ).split()
    record = {k: raw[k] for k in fields if k in raw}
    for item in raw.get("tool_trace", []):
        res = item.get("result")
        if not isinstance(res, dict):
            continue
        if res.get("confirmed") and res.get("evidence"):
            record["confirmation"] = res["evidence"]
        if res.get("retryable") is False and "persistent_unavailable" in str(res.get("error")):
            record["tool_trace"] = [{"result": {"error": "persistent_unavailable", "retryable": False}}]
    return {**{k: row[k] for k in ("task_id", "provider", "requested", "returned")}, "proposal": record}
