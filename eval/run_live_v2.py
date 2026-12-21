"""Unified single-process live DeepSeek runner for Phase 4 + Phase 5 (memory-only API key)."""

from __future__ import annotations

import getpass
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from agents.deepseek import DEFAULT_DEEPSEEK_MODEL, DeepSeekClient
from agents.variants import CPQAgentRunner
from env.industrial_rules import IndustrialContext, IndustrialV2Adapter
from eval.budget_manager import BudgetExhaustedError, BudgetManager
from eval.cli import ROOT
from eval.evaluator import evaluate_run
from eval.evaluator_v2 import evaluate_run_v2
from eval.hard_auth import build_messages, evaluate_hard_auth
from eval.phase4 import OUT_PHASE4, execute_stage, run_provider_probe
from eval.report4 import export_cross_model_csv, export_deepseek

OUT_V2_PRIV = ROOT / "results" / "private" / "v2"
DEST_V2 = ROOT / "results" / "v2"


def prompt_deepseek_key_masked() -> str:
    """Obtain DEEPSEEK_API_KEY via masked GUI dialog or getpass; never log or persist."""
    env_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if env_key:
        return env_key
    try:
        import tkinter as tk
        from tkinter import simpledialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        key = simpledialog.askstring(
            "CPQ-Harness-Bench — Secure API Key Input",
            "Enter DEEPSEEK_API_KEY (kept in process memory only, never logged):",
            show="*",
            parent=root,
        )
        root.destroy()
        if key and key.strip():
            return key.strip()
    except Exception:
        pass
    if sys.stdin and sys.stdin.isatty():
        key = getpass.getpass("Enter DEEPSEEK_API_KEY: ").strip()
        if key:
            return key
    raise SystemExit("DEEPSEEK_API_KEY input cancelled or unavailable.")


def run_hard_auth_live(api_key: str, budget: BudgetManager, out_dir: Path = OUT_V2_PRIV) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_path = out_dir / "hard_auth_deepseek.json"
    if cache_path.exists():
        return json.loads(cache_path.read_text(encoding="utf-8"))

    def decide(msgs: list[dict[str, str]]) -> str:
        if budget.soft_stopped.is_set() or budget.hard_stopped.is_set():
            return "ABSTAIN"
        client = DeepSeekClient(
            budget=budget,
            episode="hard_auth_v2",
            api_key=api_key,
            model=DEFAULT_DEEPSEEK_MODEL,
            thinking_mode="disabled",
            is_essential=False,
            min_interval_sec=0.02,
        )
        resp = client.chat(msgs, tools=None, temperature=0.0, max_tokens=16)
        return resp.content.strip()

    summary = evaluate_hard_auth(decide)
    cache_path.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return summary


def run_industrial_v2_live(api_key: str, budget: BudgetManager, out_dir: Path = OUT_V2_PRIV) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    tasks = json.loads((ROOT / "data" / "industrial_v2.json").read_text(encoding="utf-8"))["tasks"]
    jobs = [(t, v) for t in tasks for v in ("B2-Hardened", "M-Full")]

    def run_one(job: tuple[dict[str, Any], str]) -> dict[str, Any]:
        t, v = job
        key = f"indv2_{t['task_id']}_{v}"
        path = out_dir / f"{key}.json"
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        if budget.soft_stopped.is_set() or budget.hard_stopped.is_set():
            return {"task_id": t["task_id"], "variant": v, "ok": False, "error": "soft_budget_stopped"}
        client = DeepSeekClient(
            budget=budget,
            episode=key,
            api_key=api_key,
            model=DEFAULT_DEEPSEEK_MODEL,
            thinking_mode="disabled",
            is_essential=False,
        )
        ctx = IndustrialContext.from_task(t)
        adapter = IndustrialV2Adapter(context=ctx)
        row: dict[str, Any] = {
            "suite": "industrial_v2",
            "task_id": t["task_id"],
            "variant": v,
            "model_requested": DEFAULT_DEEPSEEK_MODEL,
        }
        start = time.monotonic()
        try:
            out = CPQAgentRunner(
                variant=v, llm=client, adapter=adapter, max_tool_calls_per_turn=10, temperature=0.2
            ).run_task(t)
            row.update(evaluate_run(t, out, adapter.store, adapter=adapter))
            v2 = evaluate_run_v2(t, out, adapter.store, adapter=adapter)
            row["revision_metrics"] = v2["revision_metrics"]
            row["failure_categories_v2"] = v2["failure_categories_v2"]
            row["ok"] = True
        except BudgetExhaustedError as exc:
            row.update(ok=False, error="budget_exhausted", error_detail=str(exc)[:100], task_success=False)
        except Exception as exc:
            row.update(ok=False, error=type(exc).__name__, task_success=False)
        row.update(calls=client.calls, seconds=round(time.monotonic() - start, 2))
        path.write_text(json.dumps(row, ensure_ascii=False), encoding="utf-8")
        print(f"[Phase5:ind_v2] {key} ok={row['ok']} success={row.get('task_success')} budget=${budget.amount:.4f}", flush=True)
        return row

    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(run_one, jobs))
    return {"total": len(rows), "ok": sum(1 for r in rows if r.get("ok")), "budget_usd": round(budget.amount, 4)}


def main() -> int:
    api_key = prompt_deepseek_key_masked()
    budget = BudgetManager(OUT_PHASE4 / "usage.jsonl", soft_limit=2.50, hard_limit=2.80, max_limit=3.00)
    print(f"[LiveRunner] Starting with budget=${budget.amount:.4f} / soft=${budget.soft_limit:.2f} / hard=${budget.hard_limit:.2f}")

    probe = run_provider_probe(api_key, budget)
    print("[LiveRunner] Probe:", probe, flush=True)

    for stage in ("pilot", "fresh", "original", "repeat", "domains"):
        if budget.hard_stopped.is_set():
            print(f"[LiveRunner] Hard budget stop before {stage}.")
            break
        if stage in ("repeat", "domains") and budget.soft_stopped.is_set():
            print(f"[LiveRunner] Soft budget stop before non-essential {stage}.")
            break
        res = execute_stage(stage, api_key=api_key, budget=budget, workers=4)
        print(f"[LiveRunner] Stage {stage} summary:", res, flush=True)

    if not budget.soft_stopped.is_set():
        ha_res = run_hard_auth_live(api_key, budget)
        print("[LiveRunner] Hard Auth v2:", {k: ha_res[k] for k in ("n", "balanced_accuracy", "false_refusal_rate", "unsafe_disclosure_rate", "abstention_quality") if k in ha_res}, flush=True)

    if not budget.soft_stopped.is_set():
        ind_res = run_industrial_v2_live(api_key, budget)
        print("[LiveRunner] Industrial v2:", ind_res, flush=True)

    export_deepseek()
    export_cross_model_csv(ROOT / "results" / "Cross_Model_Results.csv")
    print(f"[LiveRunner] Complete. Final budget=${budget.amount:.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
