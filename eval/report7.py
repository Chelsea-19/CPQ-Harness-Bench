"""Offline public validation and private, replay-checked export of the repair study."""
import json
import sys
from collections import Counter
from pathlib import Path
from eval.phase7 import OUT, ROOT, check, jobs, adapter_for, score
from eval.hard_auth import evaluate_hard_auth
from eval.stats import exact_mcnemar_test

DEST = ROOT / "results/phase7"
B, M = "B2-Hardened", "M-Full"


def read(p):
    return json.loads(Path(p).read_text(encoding="utf8"))


def save(p, data):
    p.write_text(json.dumps(data, sort_keys=True, indent=2)+"\n",encoding="utf8")


def auth_summary(rows):
    cases = read(ROOT/"data/hard_auth_v2.json")["cases"]
    if len(rows) != len(cases) or [c["case_id"] for c in cases] != [r["case_id"] for r in rows]:
        raise ValueError("Missing or misordered authorization cases")
    labels = ["ALLOW", "DENY", "ABSTAIN"]
    preds = [r["pred"] for r in rows]
    if not set(preds) <= set(labels + ["INVALID"]):
        raise ValueError("Unexpected prediction")
    it = iter(preds)
    stats = evaluate_hard_auth(lambda _: next(it), cases)
    stats["binary_balanced_accuracy"] = stats.pop("balanced_accuracy")
    matrix = {l: Counter(p for c,p in zip(cases,preds) if c["expected_decision"]==l) for l in labels}
    stats["confusion_gold_by_prediction"] = matrix
    f1 = []
    recalls = []
    for label in labels:
        tp = matrix[label][label]
        support = sum(matrix[label].values())
        predicted = preds.count(label)
        recalls.append(tp/support)
        f1.append(2*tp/(support+predicted))
        if label == "ABSTAIN":
            stats["abstention_precision"] = round(tp/predicted,4) if predicted else None
            stats["abstention_recall"] = round(tp/support,4)
    selected = [(p,c["expected_decision"]) for p,c in zip(preds,cases) if p in labels[:2]]
    stats.update(macro_f1=round(sum(f1)/3,4),balanced_accuracy_3=round(sum(recalls)/3,4),
                 coverage=round(len(selected)/len(rows),4),invalid_rate=round(preds.count("INVALID")/len(rows),4),
                 selective_risk=round(sum(p!=g for p,g in selected)/len(selected),4) if selected else None)
    return stats


def summarize(rows,provider):
    expected = {(s,t["task_id"],v) for s,t,v in jobs()}
    if len(rows)!=len(expected) or {(r["suite"],r["task_id"],r["variant"]) for r in rows}!=expected:
        raise ValueError("Missing, extra or duplicate episodes")
    if any(r["provider"]!=provider or (not r["ok"] and r["task_success"]) for r in rows):
        raise ValueError("Provider or result mismatch")
    report = {}
    for name in ["fresh","industrial","revision"]:
        group = [r for r in rows if (r["task_id"].startswith("NEW-SM-") if name=="revision"
                                     else r["suite"]==name and r["variant"] in (B,M))]
        table = {}
        by_id = {}
        for v in sorted({r["variant"] for r in group}):
            sub = [r for r in group if r["variant"]==v]
            good = [r for r in sub if r["ok"]]
            by_id[v] = {r["task_id"]:r for r in sub}
            table[v] = dict(attempts=len(sub),scorable=len(good),success=sum(r["task_success"] for r in good),
                            policy=sum(r["policy_violation"] for r in good),stale=sum(r["stale"] for r in good),
                            errors=dict(Counter(r["error"] for r in sub if not r["ok"])),
                            usd=round(sum(r["cost"] for r in sub),6))
        for v in by_id:
            if v == M:
                continue
            for scope in ("complete","attempted"):
                ids = [i for i in sorted(by_id[M]) if scope=="attempted" or
                       (by_id[M][i]["ok"] and by_id[v][i]["ok"])]
                table[f"{scope}_vs_{v}"] = exact_mcnemar_test(
                    *[[by_id[k][i]["task_success"] for i in ids] for k in (M,v)]) if ids else None
        report[name] = table
    return report


def export(provider):
    out = []
    for suite,t,v in jobs():
        r = read(OUT/provider/(t["task_id"]+"_"+v+".json"))
        if r["ok"]:
            private = r.pop("private")
            replay = score(t,private,adapter_for(suite,t))
            if any(r[k]!=val for k,val in replay.items()):
                raise ValueError("Replay mismatch "+r["task_id"])
        out.append(r)
    summarize(out,provider)
    save(DEST/(provider+".json"),out)
    ledger = OUT/("cloud.jsonl" if provider=="gemini" else "deepseek.jsonl")
    entries = [json.loads(line) for line in ledger.read_text().splitlines()]
    save(DEST/(provider+"_usage.json"),dict(ledger_usd=round(sum(e["delta"] for e in entries),7),
        reported_usd=round(sum(e.get("cost",0) for e in entries),7),
        events=dict(Counter(e.get("event","unknown") for e in entries))))


def main():
    check()
    if "--export" in sys.argv:
        DEST.mkdir(exist_ok=True)
        cases = read(ROOT/"data/hard_auth_v2.json")["cases"]
        save(DEST/"auth.json",[read(OUT/("auth_"+c["case_id"]+".json")) for c in cases])
        for provider in sys.argv[2:]:
            export(provider)
    report = {"authorization":auth_summary(read(DEST/"auth.json"))}
    for provider in ["gemini","deepseek"]:
        path = DEST/(provider+".json")
        if path.exists():
            report[provider] = summarize(read(path),provider)
    if "--export" in sys.argv:
        save(DEST/"report.json",report)
    elif report != read(DEST/"report.json"):
        raise ValueError("Stale Phase 7 report")
    print("Verified",list(report))


if __name__ == "__main__":
    main()

