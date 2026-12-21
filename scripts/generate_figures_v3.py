"""Generate publication-quality vector PDF, SVG, and README PNG figures for Phase 9."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]
FIG_DIR = ROOT / "paper" / "figures"
ASSETS_DIR = ROOT / "docs" / "assets"

# Okabe-Ito colorblind-safe palette
PALETTE = {
    "m_full": "#0072B2",
    "frozen_v22": "#E69F00",
    "verified_v22": "#009E73",
    "candidate_v3": "#D55E00",
}


def _save_all(fig: plt.Figure, stem: str) -> None:
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIG_DIR / f"{stem}.pdf", bbox_inches="tight")
    fig.savefig(FIG_DIR / f"{stem}.svg", bbox_inches="tight")
    fig.savefig(ASSETS_DIR / f"{stem}.png", dpi=180, bbox_inches="tight")
    plt.close(fig)


def plot_cross_model_tsr(report: dict[str, Any]) -> None:
    comb = report["splits"]["combined_60"]
    providers = ["gemini", "deepseek", "openai"]
    arms = ["m_full", "frozen_v22", "verified_v22", "candidate_v3"]
    labels = ["M-Full", "Frozen v2.2", "Verified v2.2", "Candidate v3"]

    fig, ax = plt.subplots(figsize=(8.2, 4.2))
    x = list(range(len(providers)))
    w = 0.19
    for idx, (arm, lbl) in enumerate(zip(arms, labels)):
        vals = [(comb[p][arm]["metrics"]["tsr"] or 0.0) * 100.0 for p in providers]
        lows = [vals[i] - comb[p][arm]["wilson_ci_95"][0] * 100.0 for i, p in enumerate(providers)]
        highs = [comb[p][arm]["wilson_ci_95"][1] * 100.0 - vals[i] for i, p in enumerate(providers)]
        pos = [xi + (idx - 1.5) * w for xi in x]
        ax.bar(pos, vals, width=w, label=lbl, color=PALETTE[arm], yerr=[lows, highs], capsize=3, alpha=0.92)

    ax.set_xticks(x)
    ax.set_xticklabels(["Gemini 3.5 Flash-Lite", "DeepSeek Flash", "GPT-5.4 mini"])
    ax.set_ylabel("Task Success Rate (%)")
    ax.set_ylim(0, 105)
    ax.set_title("Cross-Model Task Success Rate on CPQ-Blind-60 (95% Wilson CI)")
    ax.legend(frameon=False, ncol=2)
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    _save_all(fig, "fig4_phase9_cross_model_tsr")


def plot_recovery_vs_regression(report: dict[str, Any]) -> None:
    comb = report["splits"]["combined_60"]
    providers = ["gemini", "deepseek", "openai"]
    arms = ["frozen_v22", "verified_v22", "candidate_v3"]
    fig, ax = plt.subplots(figsize=(7.6, 4.2))
    for p in providers:
        for arm in arms:
            m = comb[p][arm]["metrics"]
            rr = (m["recovery_rate"] or 0.0) * 100.0
            gr = (m["regression_rate"] or 0.0) * 100.0
            ax.scatter(gr, rr, s=90, color=PALETTE[arm], label=f"{p}:{arm}")
            ax.annotate(f"{p[:2].upper()}-{arm.split('_')[0][:3]}", (gr, rr), xytext=(4, 4), textcoords="offset points", fontsize=8)
    ax.set_xlabel("Regression Rate (%) [Lower is better]")
    ax.set_ylabel("Recovery Rate (%) [Higher is better]")
    ax.set_title("Recovery Rate vs. Regression Rate Across Providers")
    ax.grid(True, linestyle="--", alpha=0.35)
    _save_all(fig, "fig5_phase9_recovery_vs_regression")


def plot_ablation_v3(report: dict[str, Any]) -> None:
    abl = report["ablation_exp_c_offline"]
    names = list(abl.keys())
    rates = [abl[k]["pass_rate"] * 100.0 for k in names]
    fig, ax = plt.subplots(figsize=(8.4, 4.5))
    y = list(range(len(names)))
    ax.barh(y, rates, color="#0072B2", alpha=0.9)
    ax.set_yticks(y)
    ax.set_yticklabels([n.replace("_", " ") for n in names], fontsize=8.5)
    ax.set_xlabel("Pass Rate (%) across 12 Deterministic Faults")
    ax.set_xlim(0, 105)
    ax.set_title("Experiment C: Deterministic 10-Config x 12-Fault Recovery Ablation")
    ax.invert_yaxis()
    ax.grid(axis="x", linestyle="--", alpha=0.35)
    _save_all(fig, "fig11_phase9_ablation")


def main() -> int:
    rep_path = ROOT / "results" / "phase9" / "report.json"
    if not rep_path.exists():
        print("results/phase9/report.json not found yet; skipping figure generation.")
        return 0
    report = json.loads(rep_path.read_text(encoding="utf-8"))
    plot_cross_model_tsr(report)
    plot_recovery_vs_regression(report)
    plot_ablation_v3(report)
    print("Generated Phase 9 vector PDF, SVG, and PNG figures.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
