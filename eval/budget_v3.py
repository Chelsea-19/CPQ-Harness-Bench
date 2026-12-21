"""Transactional SQLite + JSONL BudgetManager v3 shared across Gemini, DeepSeek, and OpenAI."""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class BudgetV3ExhaustedError(RuntimeError):
    """Raised when a request would exceed the active budget threshold."""


# Official verified rates per 1M tokens (USD)
PROVIDER_RATES_PER_1M: dict[str, dict[str, float]] = {
    "gemini-3.5-flash-lite": {
        "input": 0.30,
        "cached_input": 0.30,
        "output": 2.50,
    },
    "deepseek-flash": {
        "input": 0.15,          # off-peak; peak=0.30
        "cached_input": 0.003,  # off-peak; peak=0.006
        "output": 0.60,         # off-peak; peak=1.20
        "peak_input": 0.30,
        "peak_cached_input": 0.006,
        "peak_output": 1.20,
    },
    "gpt-5.4-mini-2026-03-17": {
        "input": 0.75,
        "cached_input": 0.075,
        "output": 4.50,
    },
    "gpt-5.4-mini": {
        "input": 0.75,
        "cached_input": 0.075,
        "output": 4.50,
    },
}


def compute_provider_cost(
    model: str,
    input_tokens: int,
    cached_input_tokens: int,
    output_tokens: int,
    reasoning_tokens: int = 0,
    peak: bool = False,
    reasoning_included_in_output: bool = True,
) -> float:
    """Compute exact estimated USD from official provider rates."""
    rates = PROVIDER_RATES_PER_1M.get(model)
    if rates is None:
        # Fallback to conservative GPT-5.4 mini rate if unknown snapshot
        rates = PROVIDER_RATES_PER_1M["gpt-5.4-mini"]
    uncached = max(0, input_tokens - cached_input_tokens)
    r_in = rates.get("peak_input", rates["input"]) if peak else rates["input"]
    r_cache = rates.get("peak_cached_input", rates["cached_input"]) if peak else rates["cached_input"]
    r_out = rates.get("peak_output", rates["output"]) if peak else rates["output"]
    billable_out = output_tokens if reasoning_included_in_output else (output_tokens + reasoning_tokens)
    return (
        (uncached / 1_000_000.0) * r_in
        + (cached_input_tokens / 1_000_000.0) * r_cache
        + (billable_out / 1_000_000.0) * r_out
    )


class BudgetV3:
    """Cross-provider, crash-safe transactional SQLite + append-only JSONL budget manager."""

    def __init__(
        self,
        db_path: Path | str,
        ledger_path: Path | str,
        hard_cap: float = 8.00,
        stop_new_at: float = 7.50,
        essential_only_at: float = 7.25,
        stop_repeats_at: float = 6.50,
        pause_exploratory_at: float = 5.50,
    ) -> None:
        self.db_path = Path(db_path)
        self.ledger_path = Path(ledger_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        self.hard_cap = float(hard_cap)
        self.stop_new_at = float(stop_new_at)
        self.essential_only_at = float(essential_only_at)
        self.stop_repeats_at = float(stop_repeats_at)
        self.pause_exploratory_at = float(pause_exploratory_at)
        self._lock = threading.Lock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0, isolation_level=None)
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS ledger (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    res_id TEXT NOT NULL,
                    event TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    model TEXT NOT NULL,
                    episode TEXT NOT NULL,
                    tier TEXT NOT NULL,
                    delta_usd REAL NOT NULL,
                    actual_usd REAL NOT NULL DEFAULT 0.0,
                    input_tokens INTEGER NOT NULL DEFAULT 0,
                    cached_tokens INTEGER NOT NULL DEFAULT 0,
                    output_tokens INTEGER NOT NULL DEFAULT 0,
                    reasoning_tokens INTEGER NOT NULL DEFAULT 0,
                    status_code INTEGER NOT NULL DEFAULT 200
                )
                """
            )

    def _append_jsonl(self, entry: dict[str, Any]) -> None:
        with self.ledger_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, sort_keys=True) + "\n")

    def total_committed_usd(self) -> float:
        with self._connect() as conn:
            row = conn.execute("SELECT COALESCE(SUM(delta_usd), 0.0) FROM ledger").fetchone()
            return float(row[0] or 0.0)

    def reserve(
        self,
        provider: str,
        model: str,
        episode: str,
        est_input_tokens: int,
        max_output_tokens: int,
        tier: str = "primary",
    ) -> tuple[str, float]:
        """Reserve conservative peak cost atomically before issuing a paid API request."""
        est_usd = compute_provider_cost(
            model=model,
            input_tokens=max(1, est_input_tokens),
            cached_input_tokens=0,
            output_tokens=max(1, max_output_tokens),
            peak=True,
        )
        with self._lock:
            with self._connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                current = float(conn.execute("SELECT COALESCE(SUM(delta_usd), 0.0) FROM ledger").fetchone()[0] or 0.0)
                projected = current + est_usd
                if projected > self.hard_cap or current >= self.stop_new_at:
                    conn.execute("ROLLBACK")
                    raise BudgetV3ExhaustedError(f"Global stop reached: current=${current:.4f}, projected=${projected:.4f}")
                if tier == "exploratory" and current >= self.pause_exploratory_at:
                    conn.execute("ROLLBACK")
                    raise BudgetV3ExhaustedError(f"Exploratory threshold (${self.pause_exploratory_at:.2f}) reached: ${current:.4f}")
                if tier == "repeat" and current >= self.stop_repeats_at:
                    conn.execute("ROLLBACK")
                    raise BudgetV3ExhaustedError(f"Repeat threshold (${self.stop_repeats_at:.2f}) reached: ${current:.4f}")
                if tier != "essential" and current >= self.essential_only_at:
                    conn.execute("ROLLBACK")
                    raise BudgetV3ExhaustedError(f"Essential-only threshold (${self.essential_only_at:.2f}) reached: ${current:.4f}")

                res_id = uuid.uuid4().hex[:12]
                ts = datetime.now(timezone.utc).isoformat()
                conn.execute(
                    "INSERT INTO ledger (ts, res_id, event, provider, model, episode, tier, delta_usd) VALUES (?, ?, 'reserve', ?, ?, ?, ?, ?)",
                    (ts, res_id, provider, model, episode, tier, round(est_usd, 8)),
                )
                conn.execute("COMMIT")
                self._append_jsonl({
                    "ts": ts, "res_id": res_id, "event": "reserve", "provider": provider,
                    "model": model, "episode": episode, "tier": tier, "delta_usd": round(est_usd, 8),
                })
                return res_id, est_usd

    def settle(
        self,
        res_id: str,
        provider: str,
        model: str,
        episode: str,
        input_tokens: int,
        cached_tokens: int,
        output_tokens: int,
        reasoning_tokens: int = 0,
        status_code: int = 200,
        peak: bool = False,
    ) -> float:
        actual_usd = compute_provider_cost(
            model=model,
            input_tokens=input_tokens,
            cached_input_tokens=cached_tokens,
            output_tokens=output_tokens,
            reasoning_tokens=reasoning_tokens,
            peak=peak,
        )
        with self._lock:
            with self._connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute(
                    "SELECT delta_usd FROM ledger WHERE res_id=? AND event='reserve'", (res_id,)
                ).fetchone()
                reserved = float(row[0]) if row else 0.0
                delta = actual_usd - reserved
                ts = datetime.now(timezone.utc).isoformat()
                conn.execute(
                    "INSERT INTO ledger (ts, res_id, event, provider, model, episode, tier, delta_usd, actual_usd, input_tokens, cached_tokens, output_tokens, reasoning_tokens, status_code) VALUES (?, ?, 'usage', ?, ?, ?, 'settled', ?, ?, ?, ?, ?, ?, ?)",
                    (ts, res_id, provider, model, episode, round(delta, 8), round(actual_usd, 8), input_tokens, cached_tokens, output_tokens, reasoning_tokens, status_code),
                )
                conn.execute("COMMIT")
                self._append_jsonl({
                    "ts": ts, "res_id": res_id, "event": "usage", "provider": provider,
                    "model": model, "episode": episode, "delta_usd": round(delta, 8),
                    "actual_usd": round(actual_usd, 8), "input_tokens": input_tokens,
                    "cached_tokens": cached_tokens, "output_tokens": output_tokens,
                    "reasoning_tokens": reasoning_tokens, "status_code": status_code,
                })
                return actual_usd

    def release_unbilled(self, res_id: str, provider: str, model: str, episode: str, status_code: int) -> None:
        if status_code not in (400, 401, 402, 403, 404, 429):
            return
        with self._lock:
            with self._connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute("SELECT delta_usd FROM ledger WHERE res_id=? AND event='reserve'", (res_id,)).fetchone()
                if row:
                    reserved = float(row[0])
                    ts = datetime.now(timezone.utc).isoformat()
                    conn.execute(
                        "INSERT INTO ledger (ts, res_id, event, provider, model, episode, tier, delta_usd, status_code) VALUES (?, ?, ?, ?, ?, ?, 'release', ?, ?)",
                        (ts, res_id, f"release_{status_code}", provider, model, episode, round(-reserved, 8), status_code),
                    )
                    self._append_jsonl({
                        "ts": ts, "res_id": res_id, "event": f"release_{status_code}",
                        "provider": provider, "model": model, "episode": episode, "delta_usd": round(-reserved, 8),
                    })
                conn.execute("COMMIT")

    def summarize(self) -> dict[str, Any]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT provider, model, COUNT(*), COALESCE(SUM(actual_usd),0), COALESCE(SUM(input_tokens),0), COALESCE(SUM(cached_tokens),0), COALESCE(SUM(output_tokens),0), COALESCE(SUM(reasoning_tokens),0) FROM ledger WHERE event='usage' GROUP BY provider, model"
            ).fetchall()
            total_committed = float(conn.execute("SELECT COALESCE(SUM(delta_usd),0) FROM ledger").fetchone()[0] or 0.0)
        by_provider = {
            f"{p}:{m}": {
                "requests": cnt, "actual_usd": round(usd, 6), "input_tokens": inp,
                "cached_tokens": cac, "output_tokens": out, "reasoning_tokens": rsn,
            }
            for p, m, cnt, usd, inp, cac, out, rsn in rows
        }
        return {
            "total_committed_usd": round(total_committed, 6),
            "remaining_usd": round(max(0.0, self.hard_cap - total_committed), 6),
            "by_provider": by_provider,
        }
