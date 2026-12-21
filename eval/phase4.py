"""Phase 4 Cross-Model Replication Runner (DeepSeek Flash, non-thinking primary condition)."""

from __future__ import annotations

import json
import random
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from agents.deepseek import DEFAULT_DEEPSEEK_MODEL, DeepSeekClient
from agents.variants import CPQAgentRunner
from env.domain_adapter import MicrogridDomainAdapter, WorkstationDomainAdapter
from eval.budget_manager import BudgetExhaustedError, BudgetManager
from eval.cli import ROOT, cmd_verify_data
from eval.evaluator import evaluate_run
from eval.evaluator_v2 import evaluate_run_v2

OUT_PHASE4 = ROOT / "results" / "private" / "phase4"
VARIANTS = ["B2-Hardened", "M-Full"]
MODEL = DEFAULT_DEEPSEEK_MODEL
EXPECTED_COUNTS = {"pilot": 12, "fresh": 72, "original": 36, "repeat": 40, "domains": 48}
TRANSIENT_ERRORS = {
    "http_429", "http_500", "http_502", "http_503", "http_504",
    "network_ReadTimeout", "network_ConnectionError", "network_ProxyError", "network_Timeout",
}


def tasks_for_stage(stage: str) -> list[tuple[dict[str, Any], int]]:
    def read_tasks(rel: str) -> list[dict[str, Any]]:
        return json.loads((ROOT / rel).read_text(encoding="utf-8"))["tasks"]

    if stage == "pilot":
        return [(t, 1) for t in read_tasks("protocol/phase4_pilot.json")]
    if stage == "fresh":
        return [(t, 1) for t in read_tasks("protocol/fresh.json")]
    stress = read_tasks("data/stress_loo_18.json")
    if stage == "original":
        return [(t, 1) for t in stress]
    if stage == "repeat":
        return [(stress[i], trial) for i in [0, 2, 4, 5, 6, 8, 10, 12, 14, 16] for trial in (2, 3)]
    if stage == "domains":
        subset: list[dict[str, Any]] = []
        for name in ("tasks_120", "microgrid_tasks_30"):
            items = read_tasks(f"data/{name}.json")
            for i, b in enumerate(sorted({t["bucket"] for t in items})):
                subset.extend(
                    random.Random(73 + i).sample([t for t in items if t["bucket"] == b], 3 if i < 2 else 2)
                )
        return [(t, 1) for t in subset]
    raise ValueError(f"Unknown Phase 4 stage: {stage}")


def run_provider_probe(api_key: str, budget: BudgetManager, model: str = MODEL) -> dict[str, Any]:
    """Minimal connectivity & model-version probe before running formal pilot."""
    client = DeepSeekClient(
        budget=budget,
        episode="probe_connectivity",
        api_key=api_key,
        model=model,
        thinking_mode="disabled",
        is_essential=True,
    )
    resp = client.chat(
        [{"role": "user", "content": "Reply with the single word READY."}],
        tools=None,
        temperature=0.0,
        max_tokens=16,
    )
    return {
        "ok": True,
        "content": resp.content.strip(),
        "models_returned": sorted(client.model_versions_seen),
        "cost_usd": resp.cost_usd,
    }


def execute_stage(
    stage: str,
    api_key: str,
    budget: BudgetManager,
    workers: int = 4,
    out_dir: Path = OUT_PHASE4,
    model: str = MODEL,
    thinking_mode: str = "disabled",
) -> dict[str, Any]:
    """Execute one Phase 4 stage with atomic checkpointing and resume."""
    if cmd_verify_data(None):
        raise RuntimeError("Dataset checksum verification failed.")
    out_dir.mkdir(parents=True, exist_ok=True)
    job_tasks = tasks_for_stage(stage)
    jobs = [(t, trial, v) for t, trial in job_tasks for v in VARIANTS]
    random.Random(42).shuffle(jobs)
    if len(jobs) != EXPECTED_COUNTS[stage]:
        raise ValueError(f"Job count mismatch for {stage}: {len(jobs)} != {EXPECTED_COUNTS[stage]}")

    is_essential = stage in ("pilot", "fresh", "original")
    completed = 0
    skipped = 0
    errors = 0

    def run_one(job: tuple[dict[str, Any], int, str]) -> str:
        if budget.hard_stopped.is_set():
            return "budget_stopped"
        if not is_essential and budget.soft_stopped.is_set():
            return "soft_stopped"
        t, trial, v = job
        key = f"{stage}_{t['task_id']}_{trial}_{v}"
        path = out_dir / f"{key}.json"
        if path.exists():
            old = json.loads(path.read_text(encoding="utf-8"))
            if old.get("ok") or old.get("error") not in TRANSIENT_ERRORS:
                return "skipped"
            archive = out_dir / "interruptions"
            archive.mkdir(exist_ok=True)
            path.rename(archive / f"{key}_{time.time_ns()}.json")

        client = DeepSeekClient(
            budget=budget,
            episode=key,
            api_key=api_key,
            model=model,
            thinking_mode=thinking_mode,  # type: ignore[arg-type]
            is_essential=is_essential,
        )
        row: dict[str, Any] = {
            "suite": stage,
            "task_id": t["task_id"],
            "trial": trial,
            "variant": v,
            "model_requested": model,
            "thinking_mode": thinking_mode,
            "protocol": "1.1",
            "domain": t.get("domain", "workstation"),
            "attempt": key,
        }
        start = time.monotonic()
        try:
            adapter = MicrogridDomainAdapter() if row["domain"] == "microgrid" else WorkstationDomainAdapter()
            out = CPQAgentRunner(
                variant=v,
                llm=client,
                adapter=adapter,
                max_tool_calls_per_turn=10,
                temperature=0.2,
                user_sim_mode="scripted",
            ).run_task(t)
            row.update(evaluate_run(t, out, adapter.store, adapter=adapter))
            v2 = evaluate_run_v2(t, out, adapter.store, adapter=adapter)
            row["revision_metrics"] = v2["revision_metrics"]
            row["failure_categories_v2"] = v2["failure_categories_v2"]
            row["replay_input"] = out
            row["ok"] = True
        except BudgetExhaustedError as exc:
            row.update(ok=False, error="budget_exhausted", error_detail=str(exc)[:120], task_success=False, policy_violation=None)
        except Exception as exc:
            label = str(exc) if type(exc) is RuntimeError else type(exc).__name__
            row.update(ok=False, error=label[:64], task_success=False, policy_violation=None)

        row.update(
            model_versions_seen=sorted(client.model_versions_seen),
            calls=client.calls,
            seconds=round(time.monotonic() - start, 2),
        )
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(row, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
        print(
            f"[Phase4:{stage}] {key} ok={row['ok']} success={row.get('task_success')} "
            f"calls={len(client.calls)} budget=${budget.amount:.4f}",
            flush=True,
        )
        return "ok" if row["ok"] else "err"

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for res in pool.map(run_one, jobs):
            if res == "skipped":
                skipped += 1
            elif res == "ok":
                completed += 1
            else:
                errors += 1

    return {
        "stage": stage,
        "total_jobs": len(jobs),
        "completed": completed,
        "skipped": skipped,
        "errors": errors,
        "budget_usd": round(budget.amount, 4),
    }
