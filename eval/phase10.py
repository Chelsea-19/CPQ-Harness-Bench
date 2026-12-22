"""Offline paired analysis of the locked Phase 10 study."""

import argparse
import hashlib
import json
import sys
from collections import Counter, defaultdict

from agents.adaptive import adaptive
from agents.selective import counterfactuals
from env.domain_adapter import MicrogridDomainAdapter, WorkstationDomainAdapter
from eval.evaluator_v3 import evaluate_run_v3
from eval.statistical_analysis_v3 import family_cluster_bootstrap
from scipy.stats import binomtest
from agents.guarded import guard
from eval.oracle_v3 import compute_oracle_v3
from eval.study91 import ROOT, read, render

DEST = ROOT / "results/phase10"
ROUTES = ("deepseek", "gemini", "modelgo")
ARMS = ("baseline", "review", "selective", "always", "adaptive", "guarded")


def digest(path):
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def orders():
    lock = read(ROOT / "protocol/phase10_lock.json")
    for field, path in [("orders", DEST / "orders.json"), ("generator", ROOT / "scripts/design10.py")]:
        if digest(path) != lock[field]:
            raise ValueError("Frozen study mismatch: " + field)
    tasks = read(DEST / "orders.json")["tasks"]
    index = {t["task_id"]: t for t in tasks}
    families = Counter(t["family_id"] for t in tasks)
    if len(index) != 72 or len(tasks) != 72 or len(families) != 36 or set(families.values()) != {2}:
        raise ValueError("Incomplete or duplicate study")
    return index


def outcomes(task, proposal):
    adapter = MicrogridDomainAdapter() if task["domain"] == "microgrid" else WorkstationDomainAdapter()
    messages = [task["initial_prompt"]] + [e["message"] for e in task["revision_events"]]
    args = (task["initial_order"], messages, proposal, adapter)
    decision = adaptive(*args)
    arms = counterfactuals(*args)
    arms["adaptive"] = decision.proposal
    arms["guarded"] = guard(task["initial_order"], messages, decision, adapter).proposal
    scores = {a: evaluate_run_v3(task, arms[a]) for a in ARMS}
    expected = scores["baseline"]["expected_outcome"]
    if task["intended_review"] != (expected == "REVIEW"):
        raise ValueError("Review contract changed")
    return dict(
        task=task["task_id"],
        family=task["family_id"],
        domain=task["domain"],
        fault=bool(task["tool_faults"]),
        expected=expected,
        warranty=compute_oracle_v3(task)["reason"] == "below_regional_warranty",
        action=decision.action,
        reason=decision.reason,
        rebuilds=decision.rebuilds,
        error=bool(proposal.get("error")),
        outcomes={a: s["failure_mode"] for a, s in scores.items()},
        decisions={a: s["declared_outcome"] for a, s in scores.items()},
        unsafe={a: s["unsafe"] for a, s in scores.items()},
    )


def comparison(rows, ref):
    paired = Counter((x["outcomes"][ref] == "success", x["outcomes"]["adaptive"] == "success") for x in rows)
    old = paired[True, True] + paired[True, False]
    return dict(
        recovered=paired[False, True],
        lost=paired[True, False],
        regression=round(paired[True, False] / old, 5) if old else None,
    )


def metrics(rows):
    return dict(
        n=len(rows),
        errors=sum(r["error"] for r in rows),
        success={a: sum(r["outcomes"][a] == "success" for r in rows) for a in ARMS},
        unsafe={a: sum(r["unsafe"][a] for r in rows) for a in ARMS},
        vs_selective=comparison(rows, "selective"),
        vs_always=comparison(rows, "always"),
        attempts=sum(r["rebuilds"] for r in rows),
        actions=dict(Counter(r["action"] for r in rows)),
    )


def summarize(rows):
    report = {}
    for route in ROUTES:
        data = [r for r in rows if r["provider"] == route]
        groups = dict(
            all=data,
            sensitivity=[r for r in data if not r["warranty"]],
            review=[r for r in data if r["expected"] == "REVIEW"],
            other=[r for r in data if r["expected"] != "REVIEW"],
            fault=[r for r in data if r["fault"]],
            scorable=[r for r in data if not r["error"]],
        )
        for domain in ("workstation", "microgrid"):
            groups[domain] = [r for r in data if r["domain"] == domain]
        d = report[route] = {k: metrics(v) for k, v in groups.items()}
        a = [r["outcomes"]["adaptive"] == "success" for r in data]
        b = [r["outcomes"]["selective"] == "success" for r in data]
        deltas = defaultdict(list)
        for x, y, r in zip(a, b, data):
            deltas[r["family"]].append(int(x) - int(y))
        # Keep full precision through Holm adjustment, including p below 5e-7.
        discordant = sum(x != y for x, y in zip(a, b))
        gains = sum(x and not y for x, y in zip(a, b))
        raw = binomtest(gains, discordant, 0.5).pvalue if discordant else 1.0
        d["test"] = dict(bootstrap=family_cluster_bootstrap(deltas, seed=1010), p=float(raw))
    previous = 0.0
    for i, route in enumerate(sorted(ROUTES, key=lambda p: report[p]["test"]["p"])):
        test = report[route]["test"]
        previous = min(1.0, max(previous, (len(ROUTES) - i) * test["p"]))
        test["holm"] = previous
    return report


def outputs():
    tasks = orders()
    records = read(DEST / "proposals.json")
    ids = [(r["provider"], r["task_id"]) for r in records]
    if len(ids) != 216 or set(ids) != {(p, t) for p in ROUTES for t in tasks}:
        raise ValueError("Expected one attempt per route and order")
    rows = [dict(provider=r["provider"], **outcomes(tasks[r["task_id"]], r["proposal"])) for r in records]
    report = summarize(rows)
    tex = []
    for name, d in report.items():
        item = d["all"]
        change = item["vs_selective"]
        tex.append(
            " & ".join(
                str(x)
                for x in [
                    name,
                    *[item["success"][a] for a in ARMS[:-1]],
                    change["recovered"],
                    change["lost"],
                    item["unsafe"]["adaptive"],
                    r"$<0.001$" if d["test"]["holm"] < 0.001 else d["test"]["holm"],
                ]
            )
            + r" \\"
        )
    prompts = {
        k: [t["initial_prompt"]] + [e["message"] for e in t["revision_events"]] for k, t in tasks.items()
    }
    return {
        DEST / "report.json": render(report),
        DEST / "scores.json": render(rows),
        ROOT / "paper/tables/adaptive.tex": "\n".join(tex) + "\n",
        ROOT / "site/data/adaptive.json": render(dict(report=report, rows=rows, prompts=prompts)),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("verify", "build", "replay", "score"))
    parser.add_argument("--route", choices=ROUTES, default="deepseek")
    parser.add_argument("--task")
    arg = parser.parse_args()
    if arg.command in ("score", "replay"):
        tasks = orders()
        if arg.task not in tasks:
            parser.error("Expected a public Phase 10 task ID")
        if arg.command == "score":
            raw = sys.stdin.buffer.read(65537)
            if len(raw) > 65536:
                parser.error("Oversized input")
            proposal = json.loads(raw)
            if not isinstance(proposal, dict):
                parser.error("Expected a JSON object")
        else:
            proposal = next(
                r["proposal"]
                for r in read(DEST / "proposals.json")
                if r["provider"] == arg.route and r["task_id"] == arg.task
            )
        print(render(outcomes(tasks[arg.task], proposal)))
        return
    if arg.command == "verify":
        for name, h in read(ROOT / "protocol/phase10_manifest.json").items():
            if digest(ROOT / name) != h:
                raise ValueError("Changed input: " + name)
    for path, content in outputs().items():
        if arg.command == "build":
            path.write_text(content, encoding="utf8", newline="\n")
        elif path.read_text(encoding="utf8") != content:
            raise ValueError("Stale output: " + str(path))
    print(
        "Recomputed 216 attempts, 1,080 frozen scores and 216 post hoc guard checks, paired tests, manuscript table and demo."
    )


if __name__ == "__main__":
    main()
