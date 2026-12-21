"""Dataset Leakage & Contamination Audit between CPQ-Blind-60 and all historical suites."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from eval.cli import ROOT


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", text.lower())).strip()


def _ngrams(text: str, n: int) -> set[tuple[str, ...]]:
    toks = _norm(text).split()
    if len(toks) < n:
        return {tuple(toks)} if toks else set()
    return {tuple(toks[i : i + n]) for i in range(len(toks) - n + 1)}


def _jaccard(a: set[Any], b: set[Any]) -> float:
    if not a and not b:
        return 0.0
    return len(a & b) / max(1, len(a | b))


def run_contamination_audit(blind_tasks: list[dict[str, Any]]) -> dict[str, Any]:
    hist_files = [
        "data/tasks_120.json",
        "data/microgrid_tasks_30.json",
        "data/stress_loo_18.json",
        "protocol/fresh.json",
        "data/industrial_v2.json",
        "protocol/orders8.json",
    ]
    hist_texts: list[tuple[str, str]] = []
    for rel in hist_files:
        p = ROOT / rel
        if not p.exists():
            continue
        raw = json.loads(p.read_text(encoding="utf-8"))
        items = raw["tasks"] if isinstance(raw, dict) else raw
        for t in items:
            hist_texts.append((t.get("task_id", rel), t.get("initial_prompt", "")))

    exact_dups = 0
    norm_dups = 0
    max_3gram = 0.0
    max_5gram = 0.0
    high_sim: list[dict[str, Any]] = []

    hist_norm = {(_norm(txt), tid) for tid, txt in hist_texts}
    hist_raw = {(txt, tid) for tid, txt in hist_texts}

    for bt in blind_tasks:
        txt = bt.get("initial_prompt", "")
        ntxt = _norm(txt)
        if any(txt == h for h, _ in hist_raw):
            exact_dups += 1
        if any(ntxt == h for h, _ in hist_norm):
            norm_dups += 1
        g3 = _ngrams(txt, 3)
        g5 = _ngrams(txt, 5)
        for htid, htxt in hist_texts:
            j3 = _jaccard(g3, _ngrams(htxt, 3))
            j5 = _jaccard(g5, _ngrams(htxt, 5))
            max_3gram = max(max_3gram, j3)
            max_5gram = max(max_5gram, j5)
            if j5 >= 0.35:
                high_sim.append({"blind_id": bt["task_id"], "hist_id": htid, "jaccard_5gram": round(j5, 4)})

    return {
        "blind_count": len(blind_tasks),
        "historical_count": len(hist_texts),
        "exact_duplicates": exact_dups,
        "normalized_duplicates": norm_dups,
        "max_3gram_jaccard": round(max_3gram, 4),
        "max_5gram_jaccard": round(max_5gram, 4),
        "high_similarity_pairs": high_sim[:20],
        "new_families": len({t["family_id"] for t in blind_tasks}),
    }


if __name__ == "__main__":
    pub = json.loads((ROOT / "data" / "cpq_blind_public_40.json").read_text(encoding="utf-8"))["tasks"]
    res = run_contamination_audit(pub)
    print(json.dumps(res, indent=2))
