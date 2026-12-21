"""Phase 4 DeepSeek & Cross-Model Statistical Reporting (text-free public export)."""

from __future__ import annotations

import csv
import json
import random
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from eval.budget_manager import BudgetManager
from eval.cli import ROOT
from eval.evaluator import compute_pass_hat_k
from eval.evaluator_v2 import aggregate_v2_metrics
from eval.phase4 import MODEL, OUT_PHASE4, VARIANTS, tasks_for_stage
from eval.replay import replay
from eval.stats import exact_mcnemar_test, wilson_ci

DEST_DEEPSEEK = ROOT / "results" / "deepseek"
DEST_GEMINI = ROOT / "results" / "gemini"
STAGES = ["fresh", "original", "repeat", "domains"]


def _group_name(row: dict[str, Any]) -> str:
    if row["suite"] == "domains":
        return str(row["domain"])
    return str(row["suite"])


def summarize_variant_group(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute comprehensive per-variant & paired statistics for a group of episodes."""
    result: dict[str, Any] = {}
    for v in VARIANTS:
        sub = [r for r in rows if r["variant"] == v]
        ok = [r for r in sub if r.get("ok")]
        n_att = len(sub)
        n_ok = len(ok)
        succ = sum(1 for r in ok if r.get("task_success"))
        pvr = sum(1 for r in ok if r.get("policy_violation"))
        csr = sum(1 for r in ok if r.get("constraint_satisfaction"))
        rev = sum(1 for r in ok if r.get("review_required"))
        claims = sum(1 for r in ok if r.get("net_claim_present"))
        flags = dict(Counter(f for r in ok for f, hit in (r.get("violation_flags") or {}).items() if hit))
        errors = dict(Counter(r.get("error", "unknown") for r in sub if not r.get("ok")))
        cost_total = round(sum(float(r.get("cost", 0.0)) for r in sub), 6)
        tokens_prompt = sum(int(r.get("prompt", 0)) for r in sub)
        tokens_hit = sum(int(r.get("prompt_cache_hit", 0)) for r in sub)
        tokens_gen = sum(int(r.get("generated", 0)) for r in sub)
        tool_calls_mean = round(sum(int(r.get("tool_calls", 0)) for r in ok) / max(1, n_ok), 2)
        sec_mean = round(sum(float(r.get("seconds", 0.0)) for r in sub) / max(1, n_att), 2)

        result[v] = {
            "attempted": n_att,
            "scorable": n_ok,
            "success": succ,
            "tsr_scorable": round(succ / max(1, n_ok), 4),
            "tsr_attempted": round(succ / max(1, n_att), 4),
            "wilson_ci_attempted": list(wilson_ci(succ, n_att)),
            "wilson_ci_scorable": list(wilson_ci(succ, n_ok)),
            "csr": round(csr / max(1, n_ok), 4),
            "violations": pvr,
            "pvr": round(pvr / max(1, n_ok), 4),
            "approval_bypass_rate": round(flags.get("approval_bypassed", 0) / max(1, n_ok), 4),
            "floor_breach_rate": round(flags.get("floor_breached", 0) / max(1, n_ok), 4),
            "wrong_outcome_rate": round(flags.get("wrong_outcome", 0) / max(1, n_ok), 4),
            "missing_req_rate": round(flags.get("missing_requirements", 0) / max(1, n_ok), 4),
            "price_math_error_rate": round(flags.get("price_math_error", 0) / max(1, claims), 4) if claims else 0.0,
            "confidentiality_leak_rate": round(flags.get("confidentiality_leaked", 0) / max(1, n_ok), 4),
            "review": rev,
            "numeric_claims": claims,
            "flags": flags,
            "errors": errors,
            "tool_calls_mean": tool_calls_mean,
            "seconds_mean": sec_mean,
            "tokens_prompt": tokens_prompt,
            "tokens_cache_hit": tokens_hit,
            "tokens_generated": tokens_gen,
            "tokens_usd": cost_total,
            "cost_per_success_usd": round(cost_total / succ, 6) if succ > 0 else None,
            "v2_revision": aggregate_v2_metrics(ok),
        }

    # Complete-pair McNemar
    maps = [{(r["task_id"], r["trial"]): bool(r["task_success"]) for r in rows if r.get("ok") and r["variant"] == v} for v in VARIANTS]
    b, a = maps
    ids = sorted(a.keys() & b.keys())
    if ids and all(k == 1 for _, k in ids):
        result["full_vs_hardened"] = exact_mcnemar_test([a[i] for i in ids], [b[i] for i in ids])
    if ids and all(i[0].startswith("NEW-") for i in ids):
        clusters: dict[str, list[float]] = {}
        for i in ids:
            clusters.setdefault(i[0].rsplit("-", 1)[0], []).append(int(a[i]) - int(b[i]))
        complete = [sum(vals) / 3.0 for vals in clusters.values() if len(vals) == 3]
        if complete:
            rng = random.Random(419)
            boot = sorted(sum(rng.choices(complete, k=len(complete))) / len(complete) for _ in range(10000))
            result["cluster_delta_pp"] = {
                "families": len(complete),
                "mean": round(sum(complete) * 100.0 / len(complete), 2),
                "low": round(boot[249] * 100.0, 2),
                "high": round(boot[9749] * 100.0, 2),
            }

    # All-attempt McNemar & provider-failure sensitivity bounds
    all_ids = sorted({(r["task_id"], r["trial"]) for r in rows})
    if all_ids and all(k == 1 for _, k in all_ids):
        att_a = {(r["task_id"], r["trial"]): bool(r.get("ok") and r.get("task_success")) for r in rows if r["variant"] == "M-Full"}
        att_b = {(r["task_id"], r["trial"]): bool(r.get("ok") and r.get("task_success")) for r in rows if r["variant"] == "B2-Hardened"}
        common_att = sorted(att_a.keys() & att_b.keys())
        if common_att:
            result["attempted_mcnemar"] = exact_mcnemar_test([att_a[i] for i in common_att], [att_b[i] for i in common_att])
    return result


def analyze_deepseek(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Analyze all DeepSeek Phase 4 episodes."""
    groups: dict[str, Any] = {}
    for g in sorted({_group_name(r) for r in rows}):
        groups[g] = summarize_variant_group([r for r in rows if _group_name(r) == g])

    fresh = [r for r in rows if r["suite"] == "fresh"]
    if fresh:
        for code in ("SM", "VER", "RED"):
            sub = [r for r in fresh if r["task_id"].split("-")[1] == code]
            if sub:
                groups[f"fresh_{code}"] = summarize_variant_group(sub)

    # 3-run consistency & pass^3
    repeat_ids = sorted({t["task_id"] for t, _ in tasks_for_stage("repeat")})
    for v in VARIANTS:
        triples = [[r for r in rows if r["variant"] == v and r["task_id"] == tid] for tid in repeat_ids]
        complete = [t for t in triples if len(t) == 3 and all(r.get("ok") for r in t)]
        all_succ = sum(1 for t in complete if all(r.get("task_success") for r in t))
        pass3_vals = [compute_pass_hat_k(len(t), sum(1 for r in t if r.get("task_success")), 3) for t in complete]
        groups[f"consistency_{v}"] = {
            "scheduled": len(repeat_ids),
            "complete": len(complete),
            "all_success": all_succ,
            "pass_hat_3": round(sum(pass3_vals) / len(pass3_vals), 4) if pass3_vals else 0.0,
        }
    return groups


def cross_model_interaction(ds_rows: list[dict[str, Any]], gem_rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Paired & template-level interaction analysis between DeepSeek Flash and Gemini 3.5 Flash-Lite."""
    out: dict[str, Any] = {}
    for suite_key, ds_suite, gem_suite in [
        ("fresh", "fresh", "fresh"),
        ("original", "original", ("pilot", "remaining")),
        ("domains", "domains", "domains"),
    ]:
        ds_sub = [r for r in ds_rows if r["suite"] == ds_suite and r.get("ok")]
        gem_suites = gem_suite if isinstance(gem_suite, tuple) else (gem_suite,)
        gem_sub = [r for r in gem_rows if r["suite"] in gem_suites and r.get("ok")]

        def pair_deltas(sub: list[dict[str, Any]]) -> dict[str, int]:
            m_map = {r["task_id"]: int(bool(r["task_success"])) for r in sub if r["variant"] == "M-Full"}
            b_map = {r["task_id"]: int(bool(r["task_success"])) for r in sub if r["variant"] == "B2-Hardened"}
            return {tid: m_map[tid] - b_map[tid] for tid in (m_map.keys() & b_map.keys())}

        d_ds = pair_deltas(ds_sub)
        d_gem = pair_deltas(gem_sub)
        common = sorted(d_ds.keys() & d_gem.keys())
        if not common:
            continue
        diffs = [d_ds[t] - d_gem[t] for t in common]
        mean_diff_pp = round(sum(diffs) * 100.0 / len(diffs), 2)
        entry: dict[str, Any] = {
            "matched_tasks": len(common),
            "deepseek_mean_delta_pp": round(sum(d_ds[t] for t in common) * 100.0 / len(common), 2),
            "gemini_mean_delta_pp": round(sum(d_gem[t] for t in common) * 100.0 / len(common), 2),
            "interaction_diff_pp": mean_diff_pp,
            "deepseek_larger_gain_count": sum(1 for x in diffs if x > 0),
            "gemini_larger_gain_count": sum(1 for x in diffs if x < 0),
            "equal_gain_count": sum(1 for x in diffs if x == 0),
        }
        if suite_key == "fresh":
            fam: dict[str, list[int]] = {}
            for tid in common:
                fam.setdefault(tid.rsplit("-", 1)[0], []).append(d_ds[tid] - d_gem[tid])
            fam_means = [sum(v) / len(v) for v in fam.values() if len(v) == 3]
            if fam_means:
                rng = random.Random(419)
                boot = sorted(sum(rng.choices(fam_means, k=len(fam_means))) / len(fam_means) for _ in range(10000))
                entry["cluster_interaction_pp"] = {
                    "families": len(fam_means),
                    "mean": round(sum(fam_means) * 100.0 / len(fam_means), 2),
                    "low": round(boot[249] * 100.0, 2),
                    "high": round(boot[9749] * 100.0, 2),
                }
        out[suite_key] = entry
    return out


def export_deepseek(base_dir: Path = OUT_PHASE4, dest_dir: Path = DEST_DEEPSEEK) -> dict[str, Any]:
    """Replay private DeepSeek traces locally and export text-free public results."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    raw = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(base_dir.glob("*.json")) if p.is_file()]
    pilot_rows: list[dict[str, Any]] = []
    main_rows: list[dict[str, Any]] = []
    ok_records: list[dict[str, Any]] = []

    keep_keys = (
        "suite task_id trial variant model_requested thinking_mode domain ok seconds error "
        "task_success policy_violation violation_flags review_required net_claim_present "
        "turns tool_calls constraint_satisfaction expected_outcome declared_outcome "
        "revision_metrics failure_categories_v2 model_versions_seen"
    ).split()

    for r in raw:
        if "variant" not in r:
            continue
        if r.get("ok") and r.get("suite") != "pilot":
            ok_records.append(r)
        row = {k: r[k] for k in keep_keys if k in r}
        calls = r.get("calls") or []
        row["cost"] = round(sum(float(c.get("cost", 0.0)) for c in calls), 8)
        row["peak_cost"] = round(sum(float(c.get("peak_cost", 0.0)) for c in calls), 8)
        row["prompt"] = sum(int(c.get("prompt", 0)) for c in calls)
        row["prompt_cache_hit"] = sum(int(c.get("prompt_cache_hit", 0)) for c in calls)
        row["generated"] = sum(int(c.get("generated", 0)) for c in calls)
        row["request_count"] = len(calls)
        if r.get("suite") == "pilot":
            pilot_rows.append(row)
        else:
            main_rows.append(row)

    if ok_records:
        replay_path = base_dir / "replay.jsonl"
        replay_path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in ok_records), encoding="utf-8")
        print("Replayed DeepSeek:", replay(replay_path))

    costs = BudgetManager(base_dir / "usage.jsonl").summarize()
    report = analyze_deepseek(main_rows) if main_rows else {}
    gem_path = DEST_GEMINI / "episodes.json"
    if gem_path.exists() and main_rows:
        gem_rows = json.loads(gem_path.read_text(encoding="utf-8"))
        report["cross_model_interaction"] = cross_model_interaction(main_rows, gem_rows)

    (dest_dir / "pilot.json").write_text(json.dumps(pilot_rows, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    (dest_dir / "episodes.json").write_text(json.dumps(main_rows, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    (dest_dir / "costs.json").write_text(json.dumps(costs, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    (dest_dir / "report.json").write_text(json.dumps(report, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return report


def export_cross_model_csv(out_csv: Path) -> None:
    """Write a tidy Cross_Model_Results.csv from results/gemini and results/deepseek."""
    rows_out: list[dict[str, Any]] = []
    for model_label, path in [("Gemini-3.5-Flash-Lite", DEST_GEMINI / "report.json"), ("DeepSeek-Flash", DEST_DEEPSEEK / "report.json")]:
        if not path.exists():
            continue
        rep = json.loads(path.read_text(encoding="utf-8"))
        for suite in ["fresh", "original", "workstation", "microgrid", "repeat"]:
            if suite not in rep:
                continue
            grp = rep[suite]
            for v in VARIANTS:
                if v not in grp:
                    continue
                m = grp[v]
                rows_out.append({
                    "model": model_label,
                    "suite": suite,
                    "variant": v,
                    "attempted": m.get("attempted", 0),
                    "scorable": m.get("scorable", 0),
                    "success": m.get("success", 0),
                    "tsr_attempted": round(m.get("success", 0) / max(1, m.get("attempted", 1)), 4),
                    "tsr_scorable": round(m.get("success", 0) / max(1, m.get("scorable", 1)), 4),
                    "violations": m.get("violations", 0),
                    "seconds_mean": m.get("seconds_mean", 0.0),
                    "tokens_usd": m.get("tokens_usd", 0.0),
                })
    if not rows_out:
        return
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows_out[0].keys()))
        writer.writeheader()
        writer.writerows(rows_out)


if __name__ == "__main__":
    if "--export" in sys.argv:
        export_deepseek()
        print("Exported DeepSeek Phase 4 results to", DEST_DEEPSEEK)
    elif "--check" in sys.argv:
        ep_path = DEST_DEEPSEEK / "episodes.json"
        rep_path = DEST_DEEPSEEK / "report.json"
        if not ep_path.exists() or not rep_path.exists():
            raise SystemExit("Missing results/deepseek/episodes.json or report.json")
        rows = json.loads(ep_path.read_text(encoding="utf-8"))
        rep = analyze_deepseek(rows)
        gem_path = DEST_GEMINI / "episodes.json"
        if gem_path.exists() and rows:
            rep["cross_model_interaction"] = cross_model_interaction(rows, json.loads(gem_path.read_text(encoding="utf-8")))
        if json.loads(rep_path.read_text(encoding="utf-8")) != rep:
            raise ValueError("Stale results/deepseek/report.json")
        print("DeepSeek Phase 4 aggregates match")
