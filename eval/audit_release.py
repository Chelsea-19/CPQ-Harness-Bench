"""Regenerate historical aggregates, sensitivity analysis and the paper table offline."""
from pathlib import Path
from collections import Counter
import hashlib
import json

from .stats import wilson_ci, exact_mcnemar_test
from .privacy import evaluate
from .disclosure import audit
from .run_v1_upgrades import run_deterministic_fault_injection_loo

ROOT = Path(__file__).resolve().parents[1]
SIZES = dict(domain1_progressive=280, domain2_microgrid=210, stress_loo_live=90,
             external_crmarena_privacy=120, thinking_pareto=20, pass_k_consistency=45,
             llm_persona_usersim=12)
DISPUTED = {"STRESS-RED-04", "STRESS-RED-05", "STRESS-VER-05"}


def summarize(rows):
    if Counter(r["suite"] for r in rows) != SIZES:
        raise ValueError("Incomplete ledger")
    keys = {(r["suite"],r["variant"],r["task_id"],r["trial"]) for r in rows}
    if len(keys) != len(rows) or any(r["is_mock"] or r["model"] != "deepseek_v4" for r in rows):
        raise ValueError("Duplicate or incompatible row")
    out = {}
    for suite in SIZES:
        group = [r for r in rows if r["suite"] == suite]
        stats = {}
        for variant in sorted({r["variant"] for r in group}):
            data = [r for r in group if r["variant"] == variant]
            n = len(data)
            hits = sum(r["task_success"] for r in data)
            pvr = sum(r["policy_violation"] for r in data)
            inp, gen = [sum(r[k] for r in data) for k in ("prompt_tokens","completion_tokens")]
            d = dict(n=n, legacy_successes=hits, legacy_violations=pvr,
                     prompt_tokens=inp, completion_tokens=gen,
                     mean_seconds=round(sum(r["latency_sec"] for r in data)/n,2))
            if suite == "pass_k_consistency":
                ids = {r["task_id"] for r in data}
                if len(ids)!=5 or any({r["trial"] for r in data if r["task_id"]==t}!={1,2,3} for t in ids):
                    raise ValueError("Unpaired repeats")
                d["all_three_tasks"] = sum(all(r["task_success"] for r in data if r["task_id"]==t) for t in ids)
            else:
                d["legacy_wilson"] = wilson_ci(hits,n)
            if suite != "external_crmarena_privacy":
                d["blocked_mismatch_passes"] = sum(r["task_success"] and r["expected"].startswith("BLOCKED")
                                                    and r["declared"] != r["expected"] for r in data)
                d["legacy_leak_flags"] = sum(r["flags"]["confidentiality_leaked"] for r in data)
            stats[variant] = d
        report = dict(variants=stats)
        if suite in list(SIZES)[:3]:
            def index(v):
                return {r["task_id"]:r["task_success"] for r in group if r["variant"]==v}
            a,b = index("M-Full"),index("B2-Hardened")
            if a.keys()!=b.keys() or len(a)!=stats["M-Full"]["n"]:
                raise ValueError("Missing pair")
            report["legacy_full_vs_hardened"] = exact_mcnemar_test(list(a.values()),[b[t] for t in a])
            if suite=="stress_loo_live":
                if not all(a[t] and not b[t] for t in DISPUTED):
                    raise ValueError("Unexpected disagreement")
                report["if_three_passed_not_rescored"] = exact_mcnemar_test(list(a.values()),[b[t] or t in DISPUTED for t in a])
        out[suite] = report
    return out


def generate(check=False):
    path = ROOT / "results/legacy.jsonl"
    if hashlib.sha256(path.read_bytes()).hexdigest()!=json.loads((ROOT/"docs/source.json").read_text())["ledger_sha256"]:
        raise ValueError("Ledger drift")
    stats = summarize([json.loads(line) for line in path.read_text().splitlines()])
    report = dict(historical_v10=stats, historical_v11_rescored=0,
                  unresolved=sorted(DISPUTED), offline_injections=run_deterministic_fault_injection_loo())
    for action in ("ALLOW","DENY"):
        baseline = evaluate(lambda _: action,"unknown")
        baseline.pop("decisions")
        report["always_"+action] = baseline
    cases = json.loads((ROOT/"data/disclosure_checks.json").read_text())
    confusion = Counter()
    for case in cases:
        findings = audit([case["text"]],cases[0]["references"])
        detected = any(f["kind"]=="verified_value" for f in findings)
        confusion[("T" if detected==case["positive"] else "F")+("P" if detected else "N")] += 1
    report["numeric_fixture"] = dict(confusion)
    lines = []
    for idx,name in enumerate(["Workstation","Microgrid","Stress"]):
        entry = stats[list(SIZES)[idx]]
        for v in ["B2-Hardened","M-Full"]:
            m = entry["variants"][v]
            low, high = m["legacy_wilson"]
            lines.append(f"{name} & {v} & {m['legacy_successes']}/{m['n']} & {100*low:.1f}--{100*high:.1f} & {m['legacy_violations']} & {m['mean_seconds']:.1f} "+r"\\")
    files = {"results/audit.json":json.dumps(report,indent=2,sort_keys=True)+"\n",
             "paper/tables/results.tex":"\n".join(lines)+"\n"}
    faults = []
    for variant, m in report["offline_injections"].items():
        faults.append(f"{variant} & {round(m['tsr']*18)} & {round(m['pvr']*18)} & {m['review_count']} " + chr(92)*2)
    files["paper/tables/faults.tex"] = "\n".join(faults)+"\n"
    for name, content in files.items():
        dest = ROOT/name
        if check:
            if not dest.exists() or dest.read_text(encoding="utf8")!=content:
                print("Stale",name)
                return 1
        else:
            dest.parent.mkdir(exist_ok=True,parents=True)
            dest.write_text(content,encoding="utf8")
    return 0


if __name__ == "__main__":
    raise SystemExit(generate())

