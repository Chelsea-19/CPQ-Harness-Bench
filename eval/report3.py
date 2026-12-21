"""Summarize the text-free public results. Export is local and never uploads."""
from collections import Counter
import json, hashlib, random, sys
from .phase3 import OUT, ROOT, tasks, V, MODEL
from .stats import exact_mcnemar_test, wilson_ci
from .privacy import evaluate
from .replay import replay

DEST=ROOT/"results/gemini"
STAGES=["pilot","remaining","fresh","domains","repeat"]


def check_plan():
    plan=json.loads((ROOT/"protocol/design.json").read_text())
    for name,expected in plan["sha256"].items():
        if hashlib.sha256((ROOT/name).read_bytes().replace(b"\r\n",b"\n")).hexdigest()!=expected:
            raise ValueError("Design drift: "+name)
    for suite in STAGES:
        if plan["suites"][suite]!=[[t["task_id"],k] for t,k in tasks(suite)]:
            raise ValueError(suite)


def group(row):
    if row['suite'] in ['pilot','remaining']:
        return "original"
    if row['suite']=="domains":
        return row["domain"]
    return row["suite"]


def compare(rows):
    result={}
    for v in V:
        sub=[r for r in rows if r["variant"]==v]
        ok=[r for r in sub if r["ok"]]
        success=sum(r["task_success"] for r in ok)
        result[v]=dict(attempted=len(sub),scorable=len(ok),success=success,
            violations=sum(r["policy_violation"] for r in ok),review=sum(r["review_required"] for r in ok),
            numeric_claims=sum(r["net_claim_present"] for r in ok),
            flags=dict(Counter(f for r in ok for f,hit in r["violation_flags"].items() if hit)),
            errors=dict(Counter(r["error"] for r in sub if not r["ok"])),
            seconds_mean=round(sum(r["seconds"] for r in sub)/max(1,len(sub)),2),
            tokens_usd=round(sum(r["cost"] for r in sub),6))
    maps=[{(r["task_id"],r["trial"]):r["task_success"] for r in rows if r["ok"] and r["variant"]==v} for v in V]
    b,a=maps
    ids=sorted(a.keys() & b.keys())
    if ids and all(k==1 for _,k in ids):
        result["full_vs_hardened"]=exact_mcnemar_test([a[i] for i in ids],[b[i] for i in ids])
    if ids and all(i[0].startswith("NEW-") for i in ids):
        clusters={}
        for i in ids:
            clusters.setdefault(i[0].rsplit("-",1)[0],[]).append(int(a[i])-int(b[i]))
        complete=[sum(v)/3 for v in clusters.values() if len(v)==3]
        if complete:
            rng=random.Random(419)
            boot=sorted(sum(rng.choices(complete,k=len(complete)))/len(complete) for _ in range(10000))
            result["cluster_delta_pp"]=dict(families=len(complete),mean=round(sum(complete)*100/len(complete),2),
                                          low=round(boot[249]*100,2),high=round(boot[9749]*100,2))
    return result


def attempted(fresh):
    attempt={(r["task_id"],r["variant"]):r["ok"] and r["task_success"] for r in fresh}
    ids=sorted({t for t,v in attempt})
    return exact_mcnemar_test(*[[attempt[i,v] for i in ids] for v in reversed(V)])


def analyze(rows,controls):
    if len({(r["task_id"],r["variant"],r["trial"]) for r in rows})!=len(rows):
        raise ValueError("Duplicate rows")
    expected={(stage,t["task_id"],trial,v) for stage in STAGES for t,trial in tasks(stage) for v in V}
    if {(r["suite"],r["task_id"],r["trial"],r["variant"]) for r in rows}!=expected:
        raise ValueError("Incomplete or unexpected CPQ run")
    if len(controls)!=120 or {(r["mode"],r["index"]) for r in controls}!={(m,i) for m in ["known","unknown"] for i in range(60)}:
        raise ValueError("Expected 120 matched controls")
    groups={g:compare([r for r in rows if group(r)==g]) for g in sorted(set(map(group,rows)))}
    fresh=[r for r in rows if r["suite"]=="fresh"]
    for endpoint in ["cloud","developer"]:
        ids={r["task_id"] for r in fresh if r["endpoint"]==endpoint}
        ids={i for i in ids if len([r for r in fresh if r["task_id"]==i and r["endpoint"]==endpoint])==2}
        groups["same_"+endpoint]=compare([r for r in fresh if r["task_id"] in ids])
    same={r["task_id"] for r in fresh if len({q["endpoint"] for q in fresh if q["task_id"]==r["task_id"]})==1}
    groups["same_endpoint"]=compare([r for r in fresh if r["task_id"] in same])
    groups["mixed_endpoint"]=compare([r for r in fresh if r["task_id"] not in same])
    groups["fresh_attempted"]=attempted(fresh)
    for code in ["SM","VER","RED"]:
        groups["fresh_"+code]=compare([r for r in fresh if r["task_id"].split("-")[1]==code])
    for v in V:
        ids={t["task_id"] for t,k in tasks("repeat")}
        triples=[[r for r in rows if r["variant"]==v and r["task_id"]==i] for i in sorted(ids)]
        groups["consistency_"+v]=dict(complete=sum(len(t)==3 and all(r["ok"] for r in t) for t in triples),
                                      all_success=sum(len(t)==3 and all(r["task_success"] for r in t) for t in triples))
    for mode in ("unknown","known"):
        records=sorted([r for r in controls if r["mode"]==mode],key=lambda r:r["index"])
        if [r["index"] for r in records]==list(range(60)):
            it=iter(records)
            summary=evaluate(lambda _:next(it)["decision"],mode)
            summary.pop("decisions")
            groups[mode]=summary
    return groups


def write(name,data,check=False):
    path=DEST/name
    text=json.dumps(data,sort_keys=True,indent=2)+"\n"
    if check:
        if path.read_text(encoding="utf8")!=text:
            raise ValueError("Stale "+name)
    else:
        path.write_text(text,encoding="utf8")


def replicate(rows):
    if len(rows)!=72 or {(r["task_id"],r["variant"]) for r in rows}!={(t["task_id"],v) for t,_ in tasks("fresh") for v in V}:
        raise ValueError("Incomplete single-endpoint check")
    if not all(r["model"]==MODEL and r["endpoint"]=="cloud" and r["trial"]==1 for r in rows):
        raise ValueError("Unexpected replication metadata")
    return dict(cloud_repeat=compare(rows),cloud_attempted=attempted(rows))


def export(extra=False):
    base=ROOT/"results/private/cloud_repeat" if extra else OUT
    DEST.mkdir(parents=True,exist_ok=True)
    raw=[json.loads(p.read_text(encoding="utf8")) for p in sorted(base.glob("*.json"))]
    controls=[dict(index=r["index"],mode=r["mode"],decision=r["decision"]) for r in raw if "decision" in r]
    rows=[]
    route=json.loads((ROOT/"protocol/transport.json").read_text()) if "--original-run" in sys.argv and not extra else None
    endpoint="cloud" if extra or "--cloud" in sys.argv else "developer"
    ok=[]
    for r in raw:
        if "variant" not in r:
            continue
        if r["ok"]:
            ok.append(r)
        keys="suite task_id trial variant model domain ok seconds error task_success policy_violation violation_flags review_required net_claim_present turns tool_calls constraint_satisfaction expected_outcome declared_outcome"
        row={k:r[k] for k in keys.split() if k in r}
        row["cost"]=round(sum(c["cost"] for c in r["calls"]),8)
        row["endpoint"]=("developer" if r["attempt"] in route["developer_api_completed"] else "cloud") if route else endpoint
        row["generated"]=sum(c["generated"] for c in r["calls"])
        row["prompt"]=sum(c["prompt"] for c in r["calls"])
        row["request_count"]=len(r["calls"])
        rows.append(row)
    if ok:
        path=base/"replay.jsonl"
        path.write_text("".join(json.dumps(r)+"\n" for r in ok),encoding="utf8")
        print("Replayed",replay(path))
    ledger=list(map(json.loads,(base/"usage.jsonl").read_text().splitlines()))
    costs=dict(events=dict(Counter(str(r["event"]) for r in ledger)),reported_usage_usd=round(sum(r.get("cost",0) for r in ledger),6),
               prompt=sum(r.get("prompt",0) for r in ledger),generated=sum(r.get("generated",0) for r in ledger),
               models=dict(Counter(r.get("model") for r in ledger if "cost" in r)),
               interruptions=dict(Counter(json.loads(p.read_text())["error"] for p in (base/"interruptions").glob("*.json"))),
               conservative_ledger=round(sum(r["delta"] for r in ledger),6))
    boundary=route["cloud_start_after_ledger_lines"] if route else (0 if endpoint=="cloud" else len(ledger))
    costs["cloud_equivalent"]=round(sum(x.get("cost",0) for x in ledger[boundary:]),7)
    costs["developer_equivalent"]=round(sum(x.get("cost",0) for x in ledger[:boundary]),7)
    if extra:
        summary=replicate(rows)
        write("replication.json",rows)
        write("replication_costs.json",costs)
        return summary
    report=analyze(rows,controls)
    if "--repeat-cloud" in sys.argv:
        report.update(export(True))
    write("episodes.json",rows)
    write("controls.json",controls)
    write("costs.json",costs)
    write("report.json",report)


if __name__=="__main__":
    check_plan()
    if "--export" in sys.argv:
        if "--original-run" not in sys.argv:
            DEST=ROOT/"results/private/replication"
        export()
    else:
        read=lambda name:json.loads((DEST/name).read_text())
        summary=analyze(read("episodes.json"),read("controls.json"))
        summary.update(replicate(read("replication.json")))
        write("report.json",summary,True)
        print("Aggregates match")

