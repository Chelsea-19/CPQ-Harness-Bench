"""Minimal example showing how to implement a custom pre-delivery recovery policy."""

from __future__ import annotations

from copy import deepcopy
from typing import Any


def custom_recovery_policy(provisional: dict[str, Any], initial_order_visible: dict[str, Any]) -> dict[str, Any]:
    """Example policy: escalate any provisional FAILED outcome to REVIEW."""
    out = deepcopy(provisional)
    if out.get("declared_outcome") == "FAILED":
        out["declared_outcome"] = "REVIEW"
        out["recovery_custom"] = {"action": "review", "reason": "provisional_failed"}
    return out
