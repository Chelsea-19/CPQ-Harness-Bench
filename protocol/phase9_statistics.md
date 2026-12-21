# Phase 9 Statistical Analysis Plan

- **Paired Comparisons:** Exact two-sided McNemar test (`eval/stats.py:exact_mcnemar_test`).
- **Confidence Intervals:** 95% Wilson score intervals for proportions; 10,000-sample family-level cluster bootstrap (seed `919`) for paired gains.
- **Multiple Testing:** Holm-Bonferroni correction across the 9 primary provider × recovery-arm comparisons.
- **Power / MDE:** At $N=60$ paired tasks and assumed discordant rate $0.25$, 80% power detects $\approx 18.2$ percentage points.
- **Zero-Denominator Rule:** Returns `None` / `NA` (never `100%`).
- **All-Attempt vs Scorable:** Both reported; malformed/provider errors are never dropped silently.
