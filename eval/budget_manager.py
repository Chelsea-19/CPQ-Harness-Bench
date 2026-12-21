"""Thread-safe, durable BudgetManager for cross-model API experiments."""

from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class BudgetExhaustedError(RuntimeError):
    """Raised when a request would exceed the hard or soft budget cap."""


# Official pricing per 1M tokens (USD).
# DeepSeek V4.1 Flash (deepseek-flash): Peak (Mon-Fri 01:00-04:00 & 06:00-10:00 UTC)
# vs Off-Peak (50% of peak).
MODEL_PRICING: dict[str, dict[str, float]] = {
    "deepseek-flash": {
        "peak_cache_hit": 0.006,
        "peak_cache_miss": 0.30,
        "peak_output": 1.20,
        "offpeak_cache_hit": 0.003,
        "offpeak_cache_miss": 0.15,
        "offpeak_output": 0.60,
    },
    "deepseek-v4-pro": {
        "peak_cache_hit": 0.044,
        "peak_cache_miss": 1.32,
        "peak_output": 3.96,
        "offpeak_cache_hit": 0.022,
        "offpeak_cache_miss": 0.66,
        "offpeak_output": 1.98,
    },
    "gemini-3.5-flash-lite": {
        "peak_cache_hit": 0.30,
        "peak_cache_miss": 0.30,
        "peak_output": 2.50,
        "offpeak_cache_hit": 0.30,
        "offpeak_cache_miss": 0.30,
        "offpeak_output": 2.50,
    },
}


def is_deepseek_peak_utc(dt: datetime | None = None) -> bool:
    """Return True if dt (default now UTC) falls in DeepSeek Peak hours.

    Peak hours: 01:00-04:00 and 06:00-10:00 UTC, Monday through Friday.
    """
    now = dt or datetime.now(timezone.utc)
    if now.weekday() >= 5:  # Saturday=5, Sunday=6
        return False
    h = now.hour
    return (1 <= h < 4) or (6 <= h < 10)


def compute_deepseek_cost(
    model: str,
    prompt_cache_hit: int,
    prompt_cache_miss: int,
    completion_tokens: int,
    dt: datetime | None = None,
) -> tuple[float, float]:
    """Return (actual_tier_usd, peak_equivalent_usd) for a DeepSeek response."""
    rates = MODEL_PRICING.get(model, MODEL_PRICING["deepseek-flash"])
    peak_usd = (
        (prompt_cache_hit / 1_000_000.0) * rates["peak_cache_hit"]
        + (prompt_cache_miss / 1_000_000.0) * rates["peak_cache_miss"]
        + (completion_tokens / 1_000_000.0) * rates["peak_output"]
    )
    if is_deepseek_peak_utc(dt):
        return peak_usd, peak_usd
    offpeak_usd = (
        (prompt_cache_hit / 1_000_000.0) * rates["offpeak_cache_hit"]
        + (prompt_cache_miss / 1_000_000.0) * rates["offpeak_cache_miss"]
        + (completion_tokens / 1_000_000.0) * rates["offpeak_output"]
    )
    return offpeak_usd, peak_usd


class BudgetManager:
    """Thread-safe persistent budget ledger with soft/hard stops and resume support."""

    def __init__(
        self,
        ledger_path: Path | str,
        soft_limit: float = 2.50,
        hard_limit: float = 2.80,
        max_limit: float = 3.00,
    ) -> None:
        self.path = Path(ledger_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.soft_limit = float(soft_limit)
        self.hard_limit = float(hard_limit)
        self.max_limit = float(max_limit)
        self.lock = threading.Lock()
        self.soft_stopped = threading.Event()
        self.hard_stopped = threading.Event()
        self.amount = 0.0
        self._active_reservations: dict[str, float] = {}
        self._load_existing()

    def _load_existing(self) -> None:
        if not self.path.exists():
            return
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            self.amount += float(rec.get("delta", 0.0))
        if self.amount >= self.soft_limit:
            self.soft_stopped.set()
        if self.amount >= self.hard_limit:
            self.hard_stopped.set()

    def _append(self, entry: dict[str, Any]) -> None:
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, sort_keys=True) + "\n")

    def reserve(
        self,
        episode: str,
        estimated_prompt_tokens: int,
        max_tokens: int,
        model: str = "deepseek-flash",
        is_essential: bool = True,
    ) -> tuple[str, float]:
        """Reserve conservative Peak cache-miss cost before issuing an API request."""
        rates = MODEL_PRICING.get(model, MODEL_PRICING["deepseek-flash"])
        est_usd = (
            (max(1, estimated_prompt_tokens) / 1_000_000.0) * rates["peak_cache_miss"]
            + (max(1, max_tokens) / 1_000_000.0) * rates["peak_output"]
        )
        with self.lock:
            if self.hard_stopped.is_set() or self.amount + est_usd > self.hard_limit:
                self.hard_stopped.set()
                self.soft_stopped.set()
                raise BudgetExhaustedError(
                    f"Hard budget limit (${self.hard_limit:.2f}) reached: current=${self.amount:.4f}."
                )
            if not is_essential and (self.soft_stopped.is_set() or self.amount + est_usd > self.soft_limit):
                self.soft_stopped.set()
                raise BudgetExhaustedError(
                    f"Soft budget limit (${self.soft_limit:.2f}) reached for non-essential work: current=${self.amount:.4f}."
                )
            res_id = uuid.uuid4().hex[:12]
            self._active_reservations[res_id] = est_usd
            self.amount += est_usd
            if self.amount >= self.soft_limit:
                self.soft_stopped.set()
            self._append({
                "ts": datetime.now(timezone.utc).isoformat(),
                "event": "reserve",
                "res_id": res_id,
                "episode": episode,
                "model": model,
                "delta": round(est_usd, 8),
                "is_essential": is_essential,
            })
            return res_id, est_usd

    def settle(
        self,
        res_id: str,
        episode: str,
        model_requested: str,
        model_returned: str,
        prompt_cache_hit: int,
        prompt_cache_miss: int,
        completion_tokens: int,
        actual_usd: float,
        peak_usd: float,
        status_code: int = 200,
    ) -> None:
        """Settle a completed request against its reservation."""
        with self.lock:
            reserved = self._active_reservations.pop(res_id, 0.0)
            delta = actual_usd - reserved
            self.amount += delta
            if self.amount >= self.soft_limit:
                self.soft_stopped.set()
            if self.amount >= self.hard_limit:
                self.hard_stopped.set()
            self._append({
                "ts": datetime.now(timezone.utc).isoformat(),
                "event": "usage",
                "res_id": res_id,
                "episode": episode,
                "model_requested": model_requested,
                "model_returned": model_returned,
                "prompt_cache_hit": int(prompt_cache_hit),
                "prompt_cache_miss": int(prompt_cache_miss),
                "prompt": int(prompt_cache_hit + prompt_cache_miss),
                "generated": int(completion_tokens),
                "cost": round(actual_usd, 8),
                "peak_cost": round(peak_usd, 8),
                "delta": round(delta, 8),
                "status_code": int(status_code),
            })

    def release_on_unbilled_error(
        self,
        res_id: str,
        episode: str,
        status_code: int,
        reason: str = "",
    ) -> None:
        """Release reservation ONLY on definite unbilled HTTP errors (400/401/402/403/404/429)."""
        if status_code not in (400, 401, 402, 403, 404, 429):
            return
        with self.lock:
            reserved = self._active_reservations.pop(res_id, 0.0)
            if reserved <= 0.0:
                return
            self.amount -= reserved
            self._append({
                "ts": datetime.now(timezone.utc).isoformat(),
                "event": f"release_{status_code}",
                "res_id": res_id,
                "episode": episode,
                "delta": round(-reserved, 8),
                "status_code": int(status_code),
                "reason": reason[:120],
            })

    def summarize(self) -> dict[str, Any]:
        """Return aggregated cost, token, cache, and model version statistics."""
        if not self.path.exists():
            return {
                "requests": 0,
                "reported_usage_usd": 0.0,
                "peak_equivalent_usd": 0.0,
                "conservative_ledger_usd": 0.0,
                "prompt_cache_hit_tokens": 0,
                "prompt_cache_miss_tokens": 0,
                "completion_tokens": 0,
                "cache_hit_rate": 0.0,
                "models_returned": {},
                "events": {},
            }
        events: dict[str, int] = {}
        models: dict[str, int] = {}
        hit = 0
        miss = 0
        comp = 0
        cost = 0.0
        peak = 0.0
        ledger = 0.0
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            ev = str(r.get("event", "unknown"))
            events[ev] = events.get(ev, 0) + 1
            ledger += float(r.get("delta", 0.0))
            if ev == "usage":
                hit += int(r.get("prompt_cache_hit", 0))
                miss += int(r.get("prompt_cache_miss", 0))
                comp += int(r.get("generated", 0))
                cost += float(r.get("cost", 0.0))
                peak += float(r.get("peak_cost", 0.0))
                m = str(r.get("model_returned") or "unknown")
                models[m] = models.get(m, 0) + 1
        total_in = hit + miss
        return {
            "requests": events.get("usage", 0),
            "reported_usage_usd": round(cost, 6),
            "peak_equivalent_usd": round(peak, 6),
            "conservative_ledger_usd": round(ledger, 6),
            "prompt_cache_hit_tokens": hit,
            "prompt_cache_miss_tokens": miss,
            "total_prompt_tokens": total_in,
            "completion_tokens": comp,
            "cache_hit_rate": round(hit / total_in, 4) if total_in else 0.0,
            "models_returned": models,
            "events": events,
        }
