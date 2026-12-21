"""Phase 9 Environment Extensions: Multi-Step Revisions, Tool-Fault Simulation & State Safety."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from env.domain_adapter import DomainWorkflowSession, MicrogridDomainAdapter, WorkstationDomainAdapter


class FaultInjectingDispatcher:
    """Deterministic local tool-failure simulator (zero extra API cost)."""

    def __init__(self, base_dispatcher: Any, faults: list[dict[str, Any]] | None = None) -> None:
        self.base = base_dispatcher
        self.fault_map: dict[str, list[str]] = {}
        for f in faults or []:
            self.fault_map.setdefault(str(f["tool_name"]), []).append(str(f["fault_type"]))
        self.fault_log: list[dict[str, Any]] = []

    def dispatch(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        queue = self.fault_map.get(name)
        if queue:
            ftype = queue.pop(0)
            self.fault_log.append({"tool": name, "fault": ftype})
            if ftype in ("transient_timeout", "transient_503", "rate_limit"):
                return {"error": f"Simulated {ftype} on {name}; safe to retry.", "retryable": True}
            if ftype == "persistent_unavailable":
                # Keep persistent failure active
                queue.insert(0, ftype)
                return {"error": f"Simulated persistent_unavailable on {name}.", "retryable": False}
            if ftype == "missing_fields":
                return {"partial": True, "warning": "Missing required output fields."}
        return self.base.dispatch(name, arguments)


class WorkflowSessionV3(DomainWorkflowSession):
    """Extended session supporting multi-step revisions, duplicate/out-of-order events, and rollback."""

    def __init__(self, adapter: Any, session_id: str = "sess-v3") -> None:
        super().__init__(adapter, session_id=session_id)
        self.seen_event_keys: set[str] = set()
        self.highest_timestamp_seq: int = 0
        self.cancelled: bool = False
        self._checkpoints: list[dict[str, Any]] = []

    def save_checkpoint(self) -> None:
        self._checkpoints.append({
            "draft": self.draft.model_copy(deep=True),
            "status": self.status,
            "revision_seq": self.revision_seq,
            "request_revision_id": self.request_revision_id,
        })

    def rollback(self) -> bool:
        if not self._checkpoints:
            return False
        snap = self._checkpoints.pop()
        self.draft = snap["draft"]
        self.status = snap["status"]
        self.revision_seq = snap["revision_seq"]
        self.request_revision_id = snap["request_revision_id"]
        return True

    def apply_revision_event(self, event: dict[str, Any]) -> dict[str, Any]:
        seq = int(event.get("seq", 0))
        etype = str(event.get("event_type", "revision"))
        key = f"{seq}:{etype}"
        if key in self.seen_event_keys or etype == "duplicate":
            return {"applied": False, "reason": "duplicate_event", "request_revision_id": self.request_revision_id}
        if etype == "out_of_order_update" or seq < self.highest_timestamp_seq:
            return {"applied": False, "reason": "out_of_order_event", "request_revision_id": self.request_revision_id}
        self.seen_event_keys.add(key)
        self.highest_timestamp_seq = max(self.highest_timestamp_seq, seq)
        if etype == "cancellation" or (event.get("patch") or {}).get("cancelled"):
            self.cancelled = True
            self.advance_customer_request("cancellation")
            return {"applied": True, "cancelled": True, "request_revision_id": self.request_revision_id}
        self.advance_customer_request(etype)
        return {"applied": True, "request_revision_id": self.request_revision_id}
