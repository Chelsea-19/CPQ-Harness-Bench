"""Regenerate the v3.1 study from public host records and withheld paired summaries."""

import hashlib
import json
from collections import defaultdict
from pathlib import Path

from agents.selective import counterfactuals
from env.domain_adapter import MicrogridDomainAdapter, WorkstationDomainAdapter
from eval.evaluator_v3 import evaluate_run_v3
from eval.statistical_analysis_v3 import holm_bonferroni, family_cluster_bootstrap
from eval.stats import exact_mcnemar_test

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "results/phase91"
PUBLIC = ROOT / "data/cpq_blind_public_40.json"
ARMS = ("baseline", "review", "always", "candidate", "selective")


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def render(x):
    return json.dumps(x, indent=2, sort_keys=True, allow_nan=False) + "\n"


def score(task, row):
    adapter = MicrogridDomainAdapter() if task["domain"] == "microgrid" else WorkstationDomainAdapter()
    messages = [task["initial_prompt"]] + [
        e["message"] for e in sorted(task["revision_events"], key=lambda e: e["seq"])
    ]
    arms = counterfactuals(task["initial_order"], messages, row["proposal"], adapter)
    scores = {name: evaluate_run_v3(task, val) for name, val in arms.items()}
    return dict(
        provider=row["provider"],
        task=task["task_id"],
        family=task["family_id"],
        review=scores["baseline"]["expected_outcome"] == "REVIEW",
        fault=bool(task.get("tool_faults")),
        error=bool(row["proposal"].get("error")),
        action=arms["selective"].get("intervention", "error"),
        outcomes={k: v["failure_mode"] for k, v in scores.items()},
        unsafe={k: v["unsafe"] for k, v in scores.items()},
    )


def summarize(rows):
    table = {}
    for name in ARMS:
        pairs = [(r["outcomes"]["review"] == "success", r["outcomes"][name] == "success") for r in rows]
        table[name] = dict(
            success=sum(b for a, b in pairs),
            recovered=sum(b and not a for a, b in pairs),
            lost=sum(a and not b for a, b in pairs),
            unsafe=sum(r["unsafe"][name] for r in rows),
        )
    return dict(n=len(rows), errors=sum(r["error"] for r in rows), arms=table)


def build(public, hidden):
    summary = {}
    for provider in sorted({r["provider"] for r in public}):
        pub = [r for r in public if r["provider"] == provider]
        held = [r for r in hidden if r["provider"] == provider]
        if len(pub) != 40 or len(held) != 20 or len({r["family"] for r in held}) != 10:
            raise ValueError("Incomplete split")
        rows = pub + held
        groups = dict(
            public=pub,
            held=held,
            all=rows,
            review=[r for r in rows if r["review"]],
            actionable=[r for r in rows if not r["review"]],
            fault=[r for r in rows if r["fault"]],
            scorable=[r for r in rows if not r["error"]],
        )
        summary[provider] = {k: summarize(group) for k, group in groups.items()}
        diffs = defaultdict(list)
        for r in rows:
            d = r["outcomes"]
            diffs[r["family"]].append(int(d["selective"] == "success") - int(d["review"] == "success"))
        if len(diffs) != 30 or any(len(x) != 2 for x in diffs.values()):
            raise ValueError("Family pairing")

        def vector(name):
            return [r["outcomes"][name] == "success" for r in rows]

        summary[provider]["paired"] = dict(
            bootstrap=family_cluster_bootstrap(diffs),
            p=exact_mcnemar_test(vector("selective"), vector("review"))["p_value"],
        )
    for item, adj in zip(summary.values(), holm_bonferroni([v["paired"]["p"] for v in summary.values()])):
        item["paired"]["holm"] = adj
    return summary


def outputs():
    tasks = {t["task_id"]: t for t in read(PUBLIC)["tasks"]}
    records = read(DEST / "proposals.json")
    keys = {(r["provider"], r["task_id"]) for r in records}
    if (
        not records
        or len(keys) != len(records)
        or keys != {(r["provider"], t) for r in records for t in tasks}
    ):
        raise ValueError("Missing or duplicate proposal")
    public = [score(tasks[r["task_id"]], r) for r in records]
    hidden = read(DEST / "withheld_pairs.json")
    report = build(public, hidden)
    tex = []
    for provider, v in report.items():
        for g in ("all", "actionable", "review", "fault"):
            t = v[g]
            counts = [t["arms"][a]["success"] for a in ARMS]
            tex.append(" & ".join(map(str, [provider, g, t["n"], *counts])) + r" \\")
    return {
        DEST / "scores.json": render(public),
        DEST / "report.json": render(report),
        ROOT / "site/data/selective.json": render(dict(report=report, cases=public)),
        ROOT / "paper/tables/selective.tex": "\n".join(tex) + "\n",
    }


def command(args):
    verify = args.command in ("verify", "reproduce")
    if verify:
        for name, digest in read(ROOT / "protocol/phase91.json")["sha256"].items():
            if hashlib.sha256((ROOT / name).read_bytes().replace(b"\r\n", b"\n")).hexdigest() != digest:
                raise ValueError("Changed input: " + name)
    for path, data in outputs().items():
        if verify:
            if not path.exists() or path.read_text(encoding="utf8") != data:
                raise ValueError("Stale output: " + path.name)
        elif args.command == "rescore" or path.suffix == ".tex":
            path.write_text(data, encoding="utf8", newline="\n")
    print("Recomputed public decisions, withheld-pair aggregates, paper and demo.")
    return 0
