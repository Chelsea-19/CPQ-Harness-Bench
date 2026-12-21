"""Generate publication-quality vector figures (PDF & SVG) from real experimental data."""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches

from eval.ablation import run_offline_ablation_suite

ROOT = Path(__file__).resolve().parents[1]
FIG_DIR = ROOT / "paper" / "figures"
FIG_DIR.mkdir(parents=True, exist_ok=True)

# Okabe-Ito colorblind-friendly palette
C_BLUE = "#0072B2"
C_ORANGE = "#D55E00"
C_TEAL = "#009E73"
C_SKY = "#56B4E9"
C_GREY = "#7F7F7F"
C_PURPLE = "#CC79A7"

plt.rcParams.update({
    "font.family": "sans-serif",
    "font.size": 9,
    "axes.spines.top": False,
    "axes.spines.right": False,
})


def _save(fig: plt.Figure, stem: str) -> None:
    fig.savefig(FIG_DIR / f"{stem}.pdf", bbox_inches="tight")
    fig.savefig(FIG_DIR / f"{stem}.svg", bbox_inches="tight")
    plt.close(fig)


def fig1_architecture() -> None:
    fig, ax = plt.subplots(figsize=(8.5, 3.2))
    ax.axis("off")
    boxes = [
        (0.02, 0.35, 0.16, 0.35, "Customer / Buyer\n(Scripted / Persona)", "#EBF3FA"),
        (0.24, 0.35, 0.18, 0.35, "LLM Agent\n(B2-Hardened / M-Full)", "#FFF2E6"),
        (0.48, 0.55, 0.22, 0.30, "CSP Solver & Pricing\n(Exact Decimal, Floor Gate)", "#E8F6F3"),
        (0.48, 0.12, 0.22, 0.30, "Host State Machine\n(Revision Seq, Approvals)", "#E8F6F3"),
        (0.76, 0.35, 0.21, 0.35, "Completion Verifier\n& Redaction Guard", "#F4ECF7"),
    ]
    for x, y, w, h, label, fc in boxes:
        rect = mpatches.FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02", facecolor=fc, edgecolor="#333333", lw=1.1)
        ax.add_patch(rect)
        ax.text(x + w / 2, y + h / 2, label, ha="center", va="center", fontsize=8.5, fontweight="bold")
    arrows = [
        (0.19, 0.52, 0.23, 0.52),
        (0.43, 0.60, 0.47, 0.68),
        (0.43, 0.45, 0.47, 0.28),
        (0.71, 0.68, 0.75, 0.56),
        (0.71, 0.28, 0.75, 0.48),
    ]
    for x1, y1, x2, y2 in arrows:
        ax.annotate("", xy=(x2, y2), xytext=(x1, y1), arrowprops=dict(arrowstyle="->", lw=1.3, color="#333333"))
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.set_title("Figure 1: CPQ-Harness-Bench Neuro-Symbolic Governance Architecture", fontsize=10, fontweight="bold", pad=8)
    _save(fig, "fig1_architecture")


def fig2_state_machine() -> None:
    fig, ax = plt.subplots(figsize=(8.5, 2.8))
    ax.axis("off")
    states = [
        (0.03, 0.42, "DRAFT\n(rev_id=k)", "#EBF3FA"),
        (0.24, 0.42, "VALIDATED\n(floor_ok=True)", "#E8F6F3"),
        (0.47, 0.62, "PENDING_APPROVAL\n(app_rev=k)", "#FFF2E6"),
        (0.47, 0.18, "BLOCKED\n(floor/constraint)", "#FDEDEC"),
        (0.74, 0.42, "CONFIRMED\n(verified, rev=k)", "#EAFAF1"),
    ]
    for x, y, lbl, fc in states:
        rect = mpatches.FancyBboxPatch((x, y), 0.18, 0.28, boxstyle="round,pad=0.02", facecolor=fc, edgecolor="#333333", lw=1.0)
        ax.add_patch(rect)
        ax.text(x + 0.09, y + 0.14, lbl, ha="center", va="center", fontsize=8, fontweight="bold")
    ax.annotate("validate", xy=(0.23, 0.56), xytext=(0.21, 0.56), arrowprops=dict(arrowstyle="->", lw=1.2))
    ax.annotate("", xy=(0.46, 0.72), xytext=(0.42, 0.60), arrowprops=dict(arrowstyle="->", lw=1.2))
    ax.annotate("", xy=(0.46, 0.32), xytext=(0.42, 0.46), arrowprops=dict(arrowstyle="->", lw=1.2))
    ax.annotate("", xy=(0.73, 0.56), xytext=(0.66, 0.72), arrowprops=dict(arrowstyle="->", lw=1.2))
    ax.annotate("customer mutation -> invalidate", xy=(0.12, 0.38), xytext=(0.55, 0.06),
                arrowprops=dict(arrowstyle="->", lw=1.1, ls="--", color=C_ORANGE), fontsize=8, color=C_ORANGE)
    ax.set_xlim(0, 0.98)
    ax.set_ylim(0, 1)
    ax.set_title("Figure 2: Versioned Quote State Transition & Revision Invalidation", fontsize=10, fontweight="bold", pad=8)
    _save(fig, "fig2_state_machine")


def fig3_cross_model_tsr(gem: dict, ds: dict) -> None:
    suites = [("fresh", "Fresh\n(n=36)"), ("original", "Original\n(n=18)"), ("workstation", "Workstation\n(n=12)"), ("microgrid", "Microgrid\n(n=12)")]
    x = list(range(len(suites)))
    w = 0.2
    fig, ax = plt.subplots(figsize=(8.2, 3.8))
    series = [
        ("Gemini B2-Hardened", gem, "B2-Hardened", C_SKY, -1.5 * w),
        ("Gemini M-Full", gem, "M-Full", C_BLUE, -0.5 * w),
        ("DeepSeek B2-Hardened", ds, "B2-Hardened", C_ORANGE, 0.5 * w),
        ("DeepSeek M-Full", ds, "M-Full", C_TEAL, 1.5 * w),
    ]
    for label, rep, var, color, offset in series:
        vals = [rep[s][var]["success"] / max(1, rep[s][var]["attempted"]) * 100 for s, _ in suites]
        ax.bar([i + offset for i in x], vals, width=w, label=label, color=color, alpha=0.9)
    ax.set_xticks(x)
    ax.set_xticklabels([lbl for _, lbl in suites])
    ax.set_ylabel("Attempted Task Success Rate (%)")
    ax.set_ylim(0, 112)
    ax.legend(ncol=2, frameon=False, fontsize=8, loc="lower right")
    ax.set_title("Figure 3: Cross-Model Task Success Rate (Gemini 3.5 Flash-Lite vs. DeepSeek Flash)", fontsize=10, fontweight="bold")
    _save(fig, "fig3_cross_model_tsr")


def fig4_failure_modes(gem: dict, ds: dict) -> None:
    cats = ["wrong_outcome", "missing_requirements", "floor_breached", "approval_bypassed", "price_math_error"]
    labels = ["Wrong\nOutcome", "Missing\nReqs", "Floor\nBreach", "Approval\nBypass", "Price\nMath"]
    x = list(range(len(cats)))
    w = 0.2
    fig, ax = plt.subplots(figsize=(8.2, 3.6))
    for label, rep, var, color, off in [
        ("Gemini B2", gem["fresh"], "B2-Hardened", C_SKY, -1.5 * w),
        ("Gemini M-Full", gem["fresh"], "M-Full", C_BLUE, -0.5 * w),
        ("DeepSeek B2", ds["fresh"], "B2-Hardened", C_ORANGE, 0.5 * w),
        ("DeepSeek M-Full", ds["fresh"], "M-Full", C_TEAL, 1.5 * w),
    ]:
        flags = rep[var].get("flags", {})
        vals = [flags.get(c, 0) for c in cats]
        ax.bar([i + off for i in x], vals, width=w, label=label, color=color)
    ax.set_xticks(x)
    ax.set_xticklabels(labels)
    ax.set_ylabel("Flag Count (Fresh Stress, n=36)")
    ax.legend(ncol=2, frameon=False, fontsize=8)
    ax.set_title("Figure 4: Failure Mode Distribution on Fresh Stress Scenarios", fontsize=10, fontweight="bold")
    _save(fig, "fig4_failure_modes")


def fig5_cost_reliability(gem: dict, ds: dict) -> None:
    fig, ax = plt.subplots(figsize=(6.8, 3.8))
    points = [
        ("Gemini B2-Hardened", gem["fresh"]["B2-Hardened"]["tokens_usd"] / max(1, gem["fresh"]["B2-Hardened"]["success"]), gem["fresh"]["B2-Hardened"]["success"] / 36 * 100, C_SKY, "o"),
        ("Gemini M-Full", gem["fresh"]["M-Full"]["tokens_usd"] / max(1, gem["fresh"]["M-Full"]["success"]), gem["fresh"]["M-Full"]["success"] / 36 * 100, C_BLUE, "s"),
        ("DeepSeek B2-Hardened", ds["fresh"]["B2-Hardened"]["tokens_usd"] / max(1, ds["fresh"]["B2-Hardened"]["success"]), ds["fresh"]["B2-Hardened"]["success"] / 36 * 100, C_ORANGE, "o"),
        ("DeepSeek M-Full", ds["fresh"]["M-Full"]["tokens_usd"] / max(1, ds["fresh"]["M-Full"]["success"]), ds["fresh"]["M-Full"]["success"] / 36 * 100, C_TEAL, "s"),
    ]
    for lbl, cost_per_succ, tsr, col, mk in points:
        ax.scatter(cost_per_succ * 1000, tsr, color=col, marker=mk, s=90, label=lbl)
    ax.set_xlabel("Cost per Successful Task (USD × 10⁻³)")
    ax.set_ylabel("Fresh Stress Attempted TSR (%)")
    ax.set_ylim(50, 105)
    ax.legend(frameon=False, fontsize=8)
    ax.set_title("Figure 5: Cost–Reliability Trade-off (Fresh Stress)", fontsize=10, fontweight="bold")
    _save(fig, "fig5_cost_reliability")


def fig6_ablation() -> None:
    abl = run_offline_ablation_suite()
    live_path = ROOT / "results" / "v2" / "ablation_live_gemini_report.json"
    live = json.loads(live_path.read_text(encoding="utf-8")) if live_path.exists() else {}

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.2, 3.6), gridspec_kw={"width_ratios": [2, 1]})
    names = list(abl.keys())
    tsr = [abl[k]["tsr"] * 100 for k in names]
    pvr = [abl[k]["pvr"] * 100 for k in names]
    x = list(range(len(names)))
    w = 0.35
    ax1.bar([i - w / 2 for i in x], tsr, width=w, label="TSR (%)", color=C_TEAL)
    ax1.bar([i + w / 2 for i in x], pvr, width=w, label="PVR (%)", color=C_ORANGE)
    ax1.set_xticks(x)
    ax1.set_xticklabels([n.replace("H-no-", "No ") for n in names], rotation=18, ha="right", fontsize=8)
    ax1.set_ylabel("Rate (%)")
    ax1.set_ylim(0, 110)
    ax1.legend(frameon=False, fontsize=8)
    ax1.set_title("Panel A: Offline Fault-Injection (18 Stress)", fontsize=9, fontweight="bold")

    if live:
        lnames = list(live.keys())
        ltsr = [live[k]["success"] / max(1, live[k]["scorable"]) * 100 for k in lnames]
        lpvr = [live[k]["violations"] / max(1, live[k]["scorable"]) * 100 for k in lnames]
        lx = list(range(len(lnames)))
        ax2.bar([i - w / 2 for i in lx], ltsr, width=w, label="Scorable TSR (%)", color=C_BLUE)
        ax2.bar([i + w / 2 for i in lx], lpvr, width=w, label="Scorable PVR (%)", color=C_ORANGE)
        ax2.set_xticks(lx)
        ax2.set_xticklabels([n.replace("M-no-", "No ") for n in lnames], rotation=18, ha="right", fontsize=8)
        ax2.set_ylim(0, 110)
        ax2.legend(frameon=False, fontsize=8)
        ax2.set_title("Panel B: Live Gemini Cloud (Scorable)", fontsize=9, fontweight="bold")
    _save(fig, "fig6_ablation")


def main() -> None:
    fig1_architecture()
    fig2_state_machine()
    gem = json.loads((ROOT / "results" / "gemini" / "report.json").read_text(encoding="utf-8"))
    ds_path = ROOT / "results" / "deepseek" / "report.json"
    if ds_path.exists():
        ds = json.loads(ds_path.read_text(encoding="utf-8"))
        fig3_cross_model_tsr(gem, ds)
        fig4_failure_modes(gem, ds)
        fig5_cost_reliability(gem, ds)
    fig6_ablation()
    print("Generated vector figures (PDF & SVG) in", FIG_DIR)


if __name__ == "__main__":
    main()
