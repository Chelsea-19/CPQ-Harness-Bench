"""Phase 5 & Cross-Model Public Exporter + LaTeX Table Generator (DeepSeek + Gemini)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from eval.ablation import run_offline_ablation_suite
from eval.cli import ROOT
from eval.evaluator_v2 import aggregate_v2_metrics
from eval.report4 import DEST_DEEPSEEK, DEST_GEMINI, export_cross_model_csv
from eval.stats import exact_mcnemar_test

OUT_V2_PRIV = ROOT / "results" / "private" / "v2"
LEDGER_PATH = ROOT / "results" / "private" / "phase4" / "usage.jsonl"
DEST_V2 = ROOT / "results" / "v2"
TABLES_DIR = ROOT / "paper" / "tables"


def _summarize_ind_v2(rows: list[dict[str, Any]]) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    for v in ("B2-Hardened", "M-Full"):
        sub = [r for r in rows if r.get("variant") == v]
        ok = [r for r in sub if r.get("ok")]
        summary[v] = {
            "attempted": len(sub),
            "scorable": len(ok),
            "success": sum(1 for r in ok if r.get("task_success")),
            "violations": sum(1 for r in ok if r.get("policy_violation")),
            "v2_revision": aggregate_v2_metrics(ok),
        }
    m_map = {r["task_id"]: bool(r.get("task_success")) for r in rows if r.get("ok") and r.get("variant") == "M-Full"}
    b_map = {r["task_id"]: bool(r.get("task_success")) for r in rows if r.get("ok") and r.get("variant") == "B2-Hardened"}
    common = sorted(m_map.keys() & b_map.keys())
    if common:
        summary["full_vs_hardened"] = exact_mcnemar_test([m_map[k] for k in common], [b_map[k] for k in common])
    return summary


def _gemini_v2_costs() -> dict[str, Any]:
    if not LEDGER_PATH.exists():
        return {}
    reqs = 0
    prompt = 0
    gen = 0
    cost = 0.0
    for line in LEDGER_PATH.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        if r.get("event") == "usage" and "gemini" in str(r.get("model_requested", "")).lower():
            reqs += 1
            prompt += int(r.get("prompt", 0))
            gen += int(r.get("generated", 0))
            cost += float(r.get("cost", 0.0))
    return {"requests": reqs, "prompt_tokens": prompt, "generated_tokens": gen, "reported_usage_usd": round(cost, 6)}


def export_v2_public() -> dict[str, Any]:
    DEST_V2.mkdir(parents=True, exist_ok=True)
    TABLES_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Hard Authorization v2 (DeepSeek + Gemini)
    ha_ds = json.loads((OUT_V2_PRIV / "hard_auth_deepseek.json").read_text(encoding="utf-8")) if (OUT_V2_PRIV / "hard_auth_deepseek.json").exists() else {}
    ha_gem = json.loads((OUT_V2_PRIV / "hard_auth_gemini.json").read_text(encoding="utf-8")) if (OUT_V2_PRIV / "hard_auth_gemini.json").exists() else {}
    (DEST_V2 / "hard_auth_report.json").write_text(json.dumps(ha_ds, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (DEST_V2 / "hard_auth_gemini_report.json").write_text(json.dumps(ha_gem, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    # 2. Industrial v2 (DeepSeek + Gemini, text-free)
    keep = ("suite", "task_id", "variant", "model", "model_requested", "ok", "error", "task_success", "policy_violation", "constraint_satisfaction", "expected_outcome", "declared_outcome", "revision_metrics", "failure_categories_v2", "seconds")
    ds_ind_rows = [{k: r[k] for k in keep if k in r} for p in sorted(OUT_V2_PRIV.glob("indv2_IND-*.json")) for r in [json.loads(p.read_text(encoding="utf-8"))]]
    gem_ind_rows = [{k: r[k] for k in keep if k in r} for p in sorted(OUT_V2_PRIV.glob("indv2_gemini_IND-*.json")) for r in [json.loads(p.read_text(encoding="utf-8"))]]
    (DEST_V2 / "industrial_v2_episodes.json").write_text(json.dumps(ds_ind_rows, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (DEST_V2 / "industrial_v2_gemini_episodes.json").write_text(json.dumps(gem_ind_rows, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    ind_ds_sum = _summarize_ind_v2(ds_ind_rows)
    ind_gem_sum = _summarize_ind_v2(gem_ind_rows)
    (DEST_V2 / "industrial_v2_report.json").write_text(json.dumps(ind_ds_sum, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (DEST_V2 / "industrial_v2_gemini_report.json").write_text(json.dumps(ind_gem_sum, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    # 3. Offline 6-way ablation + Live Gemini ablation
    abl_off = run_offline_ablation_suite()
    (DEST_V2 / "ablation_offline_report.json").write_text(json.dumps(abl_off, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    abl_live_rows = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(OUT_V2_PRIV.glob("ablation_live_gemini_*.json"))]
    abl_live_sum: dict[str, Any] = {}
    for v in ("M-Full", "M-no-StateMachine", "M-no-Verifier"):
        sub = [r for r in abl_live_rows if r.get("variant") == v]
        ok = [r for r in sub if r.get("ok")]
        abl_live_sum[v] = {
            "attempted": len(sub),
            "scorable": len(ok),
            "success": sum(1 for r in ok if r.get("task_success")),
            "violations": sum(1 for r in ok if r.get("policy_violation")),
        }
    (DEST_V2 / "ablation_live_gemini_report.json").write_text(json.dumps(abl_live_sum, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    gem_v2_costs = _gemini_v2_costs()
    (DEST_V2 / "gemini_v2_costs.json").write_text(json.dumps(gem_v2_costs, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    # 4. Cross-Model JSON
    gem = json.loads((DEST_GEMINI / "report.json").read_text(encoding="utf-8"))
    ds = json.loads((DEST_DEEPSEEK / "report.json").read_text(encoding="utf-8")) if (DEST_DEEPSEEK / "report.json").exists() else {}
    cross = {
        "gemini_3_5_flash_lite": gem,
        "deepseek_flash": ds,
        "industrial_v2_deepseek": ind_ds_sum,
        "industrial_v2_gemini": ind_gem_sum,
        "hard_auth_v2_deepseek": ha_ds,
        "hard_auth_v2_gemini": ha_gem,
        "ablation_offline": abl_off,
        "ablation_live_gemini": abl_live_sum,
        "gemini_v2_costs": gem_v2_costs,
    }
    (ROOT / "results" / "Cross_Model_Results.json").write_text(json.dumps(cross, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    export_cross_model_csv(ROOT / "results" / "Cross_Model_Results.csv")

    # 5. LaTeX Tables
    ind_lines = []
    for m_lbl, grp in [("Gemini 3.5 Flash-Lite", ind_gem_sum), ("DeepSeek Flash", ind_ds_sum)]:
        for v in ("B2-Hardened", "M-Full"):
            m = grp.get(v, {})
            rev = m.get("v2_revision", {})
            ind_lines.append(
                f"{m_lbl} & {v} & {m.get('success', 0)}/{m.get('attempted', 0)} & {m.get('violations', 0)} & "
                f"{rev.get('stale_confirmation_rate', 0.0)*100:.1f}\\% \\\\"
            )
    (TABLES_DIR / "industrial_v2.tex").write_text("\n".join(ind_lines) + "\n", encoding="utf-8")

    ha_lines = []
    for cat, stats in sorted((ha_ds.get("by_category") or {}).items()):
        g_acc = (ha_gem.get("by_category") or {}).get(cat, {}).get("accuracy", 0.0)
        ha_lines.append(f"{cat.replace('_', ' ')} & {stats['n']} & {stats['accuracy']*100:.1f}\\% & {g_acc*100:.1f}\\% \\\\")
    (TABLES_DIR / "hard_auth.tex").write_text("\n".join(ha_lines) + "\n", encoding="utf-8")

    abl_lines = []
    for cfg_name, m in abl_off.items():
        rev = m.get("v2_revision", {})
        safe_name = cfg_name.replace("_", "\\_")
        abl_lines.append(
            f"Offline & {safe_name} & {m['success']}/{m['n']} & {m['violations']} & "
            f"{rev.get('stale_confirmation_rate', 0.0)*100:.1f}\\% \\\\"
        )
    for cfg_name, m in abl_live_sum.items():
        safe_name = cfg_name.replace("_", "\\_")
        abl_lines.append(
            f"Live Gemini & {safe_name} & {m['success']}/{m['scorable']} ({m['attempted']} att.) & {m['violations']} & --- \\\\"
        )
    (TABLES_DIR / "ablation_v2.tex").write_text("\n".join(abl_lines) + "\n", encoding="utf-8")
    return cross


if __name__ == "__main__":
    export_v2_public()
    print("Exported 2-model v2 public results and LaTeX tables.")
