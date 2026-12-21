"""Phase 9 Statistical Analysis: McNemar, Wilson CI, Cluster Bootstrap, Holm-Bonferroni, pass@k & pass^k."""

from __future__ import annotations

import math
import random
from typing import Any

from eval.stats import exact_mcnemar_test, wilson_ci


def holm_bonferroni(p_values: list[float]) -> list[float]:
    """Return Holm-Bonferroni adjusted p-values preserving original order."""
    m = len(p_values)
    if m == 0:
        return []
    indexed = sorted(enumerate(p_values), key=lambda x: x[1])
    adj = [0.0] * m
    prev = 0.0
    for rank, (orig_idx, p) in enumerate(indexed):
        val = min(1.0, max(prev, p * (m - rank)))
        adj[orig_idx] = round(val, 6)
        prev = val
    return adj


def family_cluster_bootstrap(
    family_deltas: dict[str, list[float]],
    n_boot: int = 10000,
    seed: int = 919,
) -> dict[str, Any]:
    """Cluster-bootstrap family-level mean differences (percentage points)."""
    means = [sum(v) / len(v) for v in family_deltas.values() if v]
    if not means:
        return {"families": 0, "mean_pp": 0.0, "ci_low_pp": 0.0, "ci_high_pp": 0.0}
    rng = random.Random(seed)
    k = len(means)
    boot = sorted(sum(rng.choices(means, k=k)) / k for _ in range(n_boot))
    return {
        "families": k,
        "mean_pp": round(sum(means) * 100.0 / k, 2),
        "ci_low_pp": round(boot[int(0.025 * n_boot)] * 100.0, 2),
        "ci_high_pp": round(boot[int(0.975 * n_boot)] * 100.0, 2),
    }


def compute_pass_at_k(n: int, c: int, k: int) -> float:
    """pass@k: probability at least 1 of k trials succeeds = 1 - C(n-c, k)/C(n, k)."""
    if n < k:
        return 0.0
    if n - c < k:
        return 1.0
    return round(1.0 - math.comb(n - c, k) / math.comb(n, k), 4)


def compute_pass_hat_k(n: int, c: int, k: int) -> float:
    """pass^k: probability all k trials succeed = C(c, k)/C(n, k)."""
    if n < k or c < k:
        return 0.0
    return round(math.comb(c, k) / math.comb(n, k), 4)


def minimum_detectable_effect_mcnemar(n_pairs: int, discordant_rate: float = 0.25, alpha: float = 0.05) -> dict[str, Any]:
    """Approximate MDE (percentage points) for exact McNemar at 80% power."""
    z_alpha = 1.96
    z_beta = 0.8416
    disc = max(1.0, n_pairs * discordant_rate)
    mde_pp = ((z_alpha + z_beta) * math.sqrt(disc) / max(1, n_pairs)) * 100.0
    return {"n_pairs": n_pairs, "assumed_discordant_rate": discordant_rate, "mde_pp_80pct_power": round(mde_pp, 2)}
