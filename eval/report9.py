"""Phase 9 Aggregation, Statistical Analysis & LaTeX Table Exporter (offline-safe)."""

from __future__ import annotations

import csv
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

from eval.ablation_v3 import run_ablation_v3_offline
from eval.recovery_metrics_v3 import compute_recovery_metrics_v3
from eval.statistical_analysis_v3 import (
    compute_pass_at_k,
    compute_pass_hat_k,
    family_cluster_bootstrap,
    holm_bonferroni,
    minimum_detectable_effect_mcnemar,
)
from eval.stats import exact_mcnemar_test, wilson_ci

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "results" / "phase9"
TABLES_DIR = ROOT / "paper" / "tables"
PROVIDERS = ("gemini", "deepseek", "openai")
ARMS = ("m_full", "frozen_v22", "verified_v22", "candidate_v3")


def _save_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def summarize_arm_rows(rows: list[dict[str, Any]], arm: str, baseline_arm: str = "m_full") -> dict[str, Any]:
    """Compute 20 recovery metrics + Wilson CI + McNemar + cluster bootstrap for one arm."""
    records: list[dict[str, Any]] = []
    pre_vec: list[bool] = []
    post_vec: list[bool] = []
    fam_deltas: dict[str, list[float]] = defaultdict(list)
    total_cost = 0.0
    total_lat = 0.0
    for r in rows:
        arms_dict = r.get("arms") or {}
        b = arms_dict.get(baseline_arm, {})
        a = arms_dict.get(arm, {})
        b_ok = bool(b.get("success"))
        a_ok = bool(a.get("success"))
        pre_vec.append(b_ok)
        post_vec.append(a_ok)
        fam_deltas[str(r.get("family_id", "FAM"))].append(float(int(a_ok) - int(b_ok)))
        total_cost += float(r.get("cost_usd", 0.0))
        total_lat += float(r.get("latency_sec", 0.0))
        records.append({
            "before_success": b_ok,
            "after_success": a_ok,
            "before_unsafe": bool(b.get("unsafe")),
            "after_unsafe": bool(a.get("unsafe")),
            "after_policy_violation": bool(a.get("policy_violation")),
            "after_stale": bool(a.get("stale_confirmation")),
            "after_aligned": a.get("aligned"),
            "approval_fresh": a.get("approval_fresh"),
            "expected_outcome": a.get("expected_outcome"),
            "after_decision": a.get("declared_outcome"),
            "has_tool_fault": bool(a.get("has_tool_fault")),
            "idempotency_violation": bool(a.get("idempotency_violation")),
        })

    metrics = compute_recovery_metrics_v3(records, total_recovery_latency_sec=total_lat, total_model_cost_usd=total_cost)
    n = len(post_vec)
    s_after = sum(post_vec)
    ci_low, ci_high = wilson_ci(s_after, n) if n else (0.0, 0.0)
    mcnemar = exact_mcnemar_test(post_vec, pre_vec) if n else {"p_value": 1.0}
    boot = family_cluster_bootstrap(fam_deltas)
    return {
        "metrics": metrics,
        "wilson_ci_95": [round(ci_low, 4), round(ci_high, 4)],
        "mcnemar_vs_baseline": mcnemar,
        "family_cluster_bootstrap_pp": boot,
    }


def summarize_reliability(exp_a_rows: list[dict[str, Any]], exp_b_rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Join Trial 1 from exp_a with Trials 2 & 3 from exp_b for true 3-trial pass@1, pass@3, pass^3."""
    out: dict[str, Any] = {}
    repeat_ids = {r["task_id"] for r in exp_b_rows}
    t1_map = {(r["provider"], r["task_id"]): r for r in exp_a_rows if r["task_id"] in repeat_ids}
    for p in PROVIDERS:
        p_rows = [r for r in exp_b_rows if r["provider"] == p]
        by_task: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in p_rows:
            by_task[r["task_id"]].append(r)
        for tid in list(by_task.keys()):
            if (p, tid) in t1_map:
                by_task[tid].append(t1_map[(p, tid)])
        arm_rel: dict[str, Any] = {}
        for arm in ARMS:
            p1, p3, ph3 = [], [], []
            for tid, trials in sorted(by_task.items()):
                n = len(trials)
                c = sum(1 for tr in trials if (tr.get("arms") or {}).get(arm, {}).get("success"))
                p1.append(compute_pass_at_k(n, c, 1))
                p3.append(compute_pass_at_k(n, c, min(3, n)))
                ph3.append(compute_pass_hat_k(n, c, min(3, n)))
            k_tasks = len(by_task)
            arm_rel[arm] = {
                "tasks": k_tasks,
                "trials_per_task": 3 if k_tasks else 0,
                "mean_pass_at_1": round(sum(p1) / k_tasks, 4) if k_tasks else None,
                "mean_pass_at_3": round(sum(p3) / k_tasks, 4) if k_tasks else None,
                "mean_pass_hat_3": round(sum(ph3) / k_tasks, 4) if k_tasks else None,
            }
        out[p] = arm_rel
    return out


def compute_cross_model_interaction(exp_a_rows: list[dict[str, Any]], arm: str = "candidate_v3") -> dict[str, Any]:
    """Paired family-level cluster bootstrap of Net Recovery Gain differences across providers."""
    by_pt: dict[tuple[str, str], float] = {}
    fam_map: dict[str, str] = {}
    for r in exp_a_rows:
        arms_dict = r.get("arms") or {}
        gain = float(int(bool(arms_dict.get(arm, {}).get("success"))) - int(bool(arms_dict.get("m_full", {}).get("success"))))
        by_pt[(r["provider"], r["task_id"])] = gain
        fam_map[r["task_id"]] = str(r.get("family_id", "FAM"))

    interactions: dict[str, Any] = {}
    for p1, p2 in (("openai", "deepseek"), ("gemini", "deepseek"), ("openai", "gemini")):
        fam_diffs: dict[str, list[float]] = defaultdict(list)
        for tid, fam in fam_map.items():
            if (p1, tid) in by_pt and (p2, tid) in by_pt:
                fam_diffs[fam].append(by_pt[(p1, tid)] - by_pt[(p2, tid)])
        interactions[f"{p1}_minus_{p2}_pp"] = family_cluster_bootstrap(fam_diffs)
    return interactions


def build_report(exp_a_rows: list[dict[str, Any]], exp_b_rows: list[dict[str, Any]], costs: dict[str, Any]) -> dict[str, Any]:
    """Build complete Phase 9 report separating public_40, hidden_20_summary, and combined_60."""
    splits = {
        "public_40": [r for r in exp_a_rows if r.get("split") == "public_40"],
        "hidden_20": [r for r in exp_a_rows if r.get("split") == "hidden_20"],
        "combined_60": exp_a_rows,
    }
    summary: dict[str, Any] = {"splits": {}, "mde_60_tasks": minimum_detectable_effect_mcnemar(60)}
    raw_pvals: list[float] = []
    pval_keys: list[tuple[str, str, str]] = []

    for sname, srows in splits.items():
        s_out: dict[str, Any] = {}
        for p in PROVIDERS:
            prows = [r for r in srows if r["provider"] == p]
            p_out = {}
            for arm in ARMS:
                res = summarize_arm_rows(prows, arm)
                p_out[arm] = res
                if sname == "combined_60" and arm != "m_full":
                    raw_pvals.append(float(res["mcnemar_vs_baseline"].get("p_value", 1.0)))
                    pval_keys.append((p, arm, "mcnemar"))
            s_out[p] = p_out
        summary["splits"][sname] = s_out

    adj = holm_bonferroni(raw_pvals)
    summary["holm_bonferroni_combined_60"] = [
        {"provider": k[0], "arm": k[1], "raw_p": raw_pvals[i], "adj_p": adj[i]}
        for i, k in enumerate(pval_keys)
    ]
    summary["scorable_only_combined_60"] = {
        p: {arm: summarize_arm_rows([r for r in exp_a_rows if r["provider"] == p and r.get("ok")], arm) for arm in ARMS}
        for p in PROVIDERS
    }
    summary["cross_model_interaction_pp"] = compute_cross_model_interaction(exp_a_rows, "candidate_v3")
    summary["reliability_exp_b"] = summarize_reliability(exp_a_rows, exp_b_rows)
    summary["ablation_exp_c_offline"] = run_ablation_v3_offline()
    summary["costs"] = costs
    return summary


def export_latex_tables(report: dict[str, Any]) -> None:
    """Auto-generate Phase 9 LaTeX tables from real report data."""
    TABLES_DIR.mkdir(parents=True, exist_ok=True)
    comb = report["splits"]["combined_60"]
    lines = []
    for p in PROVIDERS:
        for arm in ARMS:
            m = comb[p][arm]["metrics"]
            ci = comb[p][arm]["wilson_ci_95"]
            tsr = f"{m['tsr']*100:.1f}\\%" if m["tsr"] is not None else "NA"
            rr = f"{m['recovery_rate']*100:.1f}\\%" if m["recovery_rate"] is not None else "NA"
            gr = f"{m['regression_rate']*100:.1f}\\%" if m["regression_rate"] is not None else "NA"
            nrg = f"{m['net_recovery_gain']*100:+.1f}" if m["net_recovery_gain"] is not None else "NA"
            arm_tex = arm.replace("_", "\\_")
            lines.append(f"{p.title()} & {arm_tex} & {tsr} & [{ci[0]*100:.1f}, {ci[1]*100:.1f}] & {rr} & {gr} & {nrg} \\\\")
    (TABLES_DIR / "phase9_cross_model.tex").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")

    abl = report["ablation_exp_c_offline"]
    abl_lines = []
    for k, v in abl.items():
        k_tex = k.replace("_", "\\_")
        abl_lines.append(f"{k_tex} & {v['passed']}/{v['n']} & {v['unsafe']} & {v['stale']} \\\\")
    (TABLES_DIR / "phase9_ablation.tex").write_text("\n".join(abl_lines) + "\n", encoding="utf-8", newline="\n")

    rel = report["reliability_exp_b"]
    rel_lines = []
    for p in PROVIDERS:
        for arm in ("m_full", "candidate_v3"):
            d = rel[p][arm]
            arm_tex = arm.replace("_", "\\_")
            p1 = f"{d['mean_pass_at_1']*100:.1f}\\%" if d["mean_pass_at_1"] is not None else "NA"
            p3 = f"{d['mean_pass_at_3']*100:.1f}\\%" if d["mean_pass_at_3"] is not None else "NA"
            ph3 = f"{d['mean_pass_hat_3']*100:.1f}\\%" if d["mean_pass_hat_3"] is not None else "NA"
            rel_lines.append(f"{p.title()} & {arm_tex} & {p1} & {p3} & {ph3} \\\\")
    (TABLES_DIR / "phase9_reliability.tex").write_text("\n".join(rel_lines) + "\n", encoding="utf-8", newline="\n")


def export_csv(report: dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["split", "provider", "arm", "n", "tsr", "recovery_rate", "regression_rate", "net_recovery_gain", "wilson_low", "wilson_high", "mcnemar_p"])
        for sname, sdata in report["splits"].items():
            for p in PROVIDERS:
                for arm in ARMS:
                    d = sdata[p][arm]
                    m = d["metrics"]
                    w.writerow([sname, p, arm, m["n"], m["tsr"], m["recovery_rate"], m["regression_rate"], m["net_recovery_gain"], d["wilson_ci_95"][0], d["wilson_ci_95"][1], d["mcnemar_vs_baseline"].get("p_value")])


def main(check_only: bool = False) -> int:
    if check_only:
        rep_path = DEST / "report.json"
        if not rep_path.exists():
            print("Phase 9 report.json not yet generated (run live experiments first).")
            return 1
        import hashlib
        manifest = json.loads((DEST.parent.parent / "protocol/archive9.json").read_text())
        for name, expected in manifest.items():
            file = DEST / name
            if not file.exists() or hashlib.sha256(file.read_bytes().replace(b"\r\n",b"\n")).hexdigest() != expected:
                return 1
        report = json.loads(rep_path.read_text(encoding="utf-8"))
        rows = json.loads((DEST / "public_40.json").read_text(encoding="utf8"))
        for provider in PROVIDERS:
            subset = [r for r in rows if r["provider"] == provider]
            if len(subset) != 40:
                return 1
            for arm in ARMS:
                num = sum(r.get("arms",{}).get(arm,{}).get("success",False) for r in subset)
                if report["splits"]["public_40"][provider][arm]["metrics"]["tsr"] != num / 40:
                    return 1
        print("Phase 9 report.json verified.")
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main("--check" in sys.argv))
