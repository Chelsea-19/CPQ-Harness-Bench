"""Statistical inference utilities for CPQ-Harness-Bench (Wilson CIs & exact McNemar tests)."""

from __future__ import annotations

import math
from typing import Any


def wilson_ci(successes: int, total: int, z: float = 1.959963984540054) -> tuple[float, float]:
    """Return 95% Wilson score confidence interval (lower, upper) in [0, 1]."""
    if total <= 0:
        return (0.0, 0.0)
    p = successes / total
    z2 = z * z
    denom = 1.0 + z2 / total
    center = (p + z2 / (2.0 * total)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * total)) / total)) / denom
    return (max(0.0, round(center - half, 4)), min(1.0, round(center + half, 4)))


def exact_mcnemar_test(paired_a: list[bool], paired_b: list[bool]) -> dict[str, Any]:
    """Exact two-sided binomial McNemar test on paired binary outcomes (A vs B).

    n10: A succeeded, B failed.
    n01: A failed, B succeeded.
    """
    if len(paired_a) != len(paired_b):
        raise ValueError("Paired lists must have equal length.")
    n10 = sum(1 for a, b in zip(paired_a, paired_b) if a and not b)
    n01 = sum(1 for a, b in zip(paired_a, paired_b) if (not a) and b)
    discordant = n10 + n01
    if discordant == 0:
        p_val = 1.0
    else:
        k = min(n10, n01)
        tail = sum(math.comb(discordant, i) for i in range(k + 1)) / (2 ** discordant)
        p_val = min(1.0, 2.0 * tail)

    if p_val < 0.001:
        sig = "***"
    elif p_val < 0.01:
        sig = "**"
    elif p_val < 0.05:
        sig = "*"
    else:
        sig = "ns"

    rate_a = sum(paired_a) / len(paired_a) if paired_a else 0.0
    rate_b = sum(paired_b) / len(paired_b) if paired_b else 0.0
    return {
        "n": len(paired_a),
        "rate_a": round(rate_a, 4),
        "rate_b": round(rate_b, 4),
        "delta_pp": round((rate_a - rate_b) * 100.0, 2),
        "n10": n10,
        "n01": n01,
        "p_value": round(p_val, 6),
        "stars": sig,
    }


def paired_mcnemar_from_records(
    recs_a: list[dict[str, Any]],
    recs_b: list[dict[str, Any]],
    metric_key: str = "task_success",
) -> dict[str, Any]:
    """Align two variant record lists by task_id and compute exact McNemar test."""
    map_a = {r["task_id"]: bool(r[metric_key]) for r in recs_a}
    map_b = {r["task_id"]: bool(r[metric_key]) for r in recs_b}
    if not map_a or len(map_a)!=len(recs_a) or len(map_b)!=len(recs_b) or map_a.keys()!=map_b.keys():
        raise ValueError("Need complete unique pairs")
    common = sorted(set(map_a.keys()) & set(map_b.keys()))
    return exact_mcnemar_test([map_a[t] for t in common], [map_b[t] for t in common])


def format_pct_ci(rate: float, ci: tuple[float, float], stars: str = "") -> str:
    star_tex = f"$^{{{stars}}}$" if stars and stars != "ns" else ""
    return f"{rate*100:.1f} {{\\scriptsize [{ci[0]*100:.1f},{ci[1]*100:.1f}]}}{star_tex}"
