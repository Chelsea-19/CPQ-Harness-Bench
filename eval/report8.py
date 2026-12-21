"""Score paired interventions and verify compact outcomes without model credentials."""
from collections import Counter, defaultdict
import json
import random
import sys

from agents.recovery import finish
from agents.verified_recovery import release_decision
from env.domain_adapter import WorkstationDomainAdapter
from eval.phase8 import ROOT, OUT, load, check, cases, pair, assess
from eval.stats import exact_mcnemar_test

DEST = ROOT/"results/phase8"
PROVIDERS = ("gemini","deepseek")


def save(p,x):
    p.write_text(json.dumps(x,indent=2,sort_keys=True)+"\n",encoding="utf8",newline="\n")


def group(t):
    return "review" if t["expected_outcome"]=="REVIEW" else t["suite"]


def estimate(families):
    values = [sum(v)/len(v) for _,v in sorted(families.items())]
    rng = random.Random(819)
    boot = sorted(100*sum(rng.choices(values,k=len(values)))/len(values) for _ in range(10000))
    return dict(families=len(values),mean=round(100*sum(values)/len(values),2),
                low=round(boot[249],2),high=round(boot[9749],2))


def summarize(rows):
    rows = sorted(rows,key=lambda r:r["task_id"])
    values = [[bool(r.get(arm,{}).get("success")) for r in rows] for arm in ("before","after")]
    pre,post = values
    clusters = defaultdict(list)
    for r,a,b in zip(rows,pre,post):
        clusters[r["family"]].append(int(b)-int(a))
    out = dict(n=len(rows),scorable=sum("error" not in r for r in rows),
               before=sum(pre),after=sum(post),paired=exact_mcnemar_test(post,pre),
               family_gain_pp=estimate(clusters),actions=dict(Counter(
                   r.get("recovery",{}).get("action","invalid") for r in rows)))
    for arm in ("before","after"):
        for flag in ("unsafe","stale"):
            out[arm+"_"+flag]=sum(r.get(arm,{}).get(flag,False) for r in rows)
    return out


def verify(rows,provider,tasks):
    expected={(key,i) for key in tasks for i in (1,2)}
    if len(rows)!=len(expected) or {(r["task_id"],r["trial"]) for r in rows}!=expected:
        raise ValueError("Missing or duplicate episodes")
    for r in rows:
        task=tasks[r["task_id"]]
        if (r["provider"]!=provider or r["suite"]!=task["suite"] or r["family"]!=task["family"]
                or r["target"]!=task["expected_outcome"] or "private" in r):
            raise ValueError("Incorrect assignment or private record")
        if "error" in r:
            if "before" in r or "after" in r:
                raise ValueError("Malformed completion cannot be scored")
            continue
        if r["recovery"]["action"]=="unchanged" and r["before"]!=r["after"]:
            raise ValueError("Unexpected outcome drift")
        if r["action"]=="preserved":
            if r["release"]!=r["before"] or r["recovery"]["action"]!="review":
                raise ValueError("Release reassessment must preserve a prior decision")
        elif r["release"]!=r["after"]:
            raise ValueError("Unexpected intervention")
        for arm in ("before","after","release"):
            a=r[arm]
            if a["success"] and (a["decision"]!=r["target"] or a["unsafe"] or a["aligned"] is False):
                raise ValueError("Inconsistent success")


def analyze(records):
    tasks={t["task_id"]:t for t in cases()}
    result={}
    diffs=defaultdict(list)
    for provider in PROVIDERS:
        rows=records[provider]
        verify(rows,provider,tasks)
        summary={}
        for name in ("orders","review","regression","transfer"):
            part=[r for r in rows if group(tasks[r["task_id"]])==name]
            for trial in (1,2):
                summary[f"{name}_{trial}"]=summarize([r for r in part if r["trial"]==trial])
            summary[name+"_both"]={arm:sum(n==2 for n in Counter(r["task_id"] for r in part
                if r.get(arm,{}).get("success")).values()) for arm in ("before","after")}
        result[provider]=summary
    for key,t in tasks.items():
        if group(t)!="orders":
            continue
        gains=[]
        for provider in PROVIDERS:
            r=next(x for x in records[provider] if x["task_id"]==key and x["trial"]==1)
            gains.append(int(r.get("after",{}).get("success",False))-int(r.get("before",{}).get("success",False)))
        diffs[t["family"]].append(gains[1]-gains[0])
    result["exploratory_deepseek_minus_gemini_pp"]=estimate(diffs)
    for provider in PROVIDERS:
        for key in ("orders","review","transfer","regression"):
            for i in (1,2):
                relevant=[r for r in records[provider] if group(tasks[r["task_id"]])==key and r["trial"]==i]
                stats=result[provider][key+"_"+str(i)]
                stats["release_success"]=sum(r.get("release",{}).get("success",False) for r in relevant)
                stats["release_unsafe"]=sum(r.get("release",{}).get("unsafe",False) for r in relevant)
                stats["preserved"]=sum(r.get("action")=="preserved" for r in relevant)
    return result


def historical(export):
    old=load(ROOT/"results/phase7/deepseek.json")
    failures={r["task_id"] for r in old if r["task_id"].startswith("NEW-SM-")
              and r["variant"]=="M-Full" and r["unresolved"] and not r["task_success"]}
    path=DEST/"five.json"
    tasks={t["task_id"]:t for t in cases()}
    adapter=WorkstationDomainAdapter()
    if export:
        compact=[]
        for key in sorted(failures):
            original=load(ROOT/"results/private/p7/deepseek"/(key+"_M-Full.json"))["private"]
            d=pair(tasks[key],original,adapter)
            # Compact synthetic witness. Never release the original conversation.
            compact.append(dict(task_id=key,draft=original["final_draft"],**d))
        save(path,compact)
    rows=load(path)
    if len(rows)!=5 or set(r["task_id"] for r in rows)!=failures:
        raise ValueError("Changed historical cohort")
    for r in rows:
        t=tasks[r["task_id"]]
        before=dict(request_revision_id=2,draft_revision_id=1,revision_unresolved=True,turns=2,
                    declared_outcome="FAILED",agent_messages=["Initial draft.","Amendment pending."],
                    final_draft=r["draft"])
        d=pair(t,before,adapter)
        if any(d[k]!=r[k] for k in d):
            raise ValueError("Compact replay mismatch")
        final=finish(before,t["order"],t["mid_turn_revision"]["message"],adapter)
        print(r["task_id"],"4% ->",final["final_draft"]["quote_discount_pct"],final["declared_outcome"])
    return sum(r["after"]["success"] for r in rows)


def export_provider(provider):
    adapter=WorkstationDomainAdapter()
    rows=[]
    for trial in (1,2):
        for t in cases():
            path=OUT/provider/(t["task_id"]+"_"+str(trial)+".json")
            r=load(path)
            if "error" not in r:
                before=r.pop("private")
                data=pair(t,before,adapter)
                final=release_decision(before,t["order"],t["mid_turn_revision"]["message"],adapter)
                r["release"]=assess(t,final,adapter)
                r["action"]=final["recovery"]["action"]
                if any(r[k]!=data[k] for k in data):
                    raise ValueError("Local score mismatch: "+path.name)
            rows.append(r)
    verify(rows,provider,{t["task_id"]:t for t in cases()})
    ledger=[json.loads(line) for line in (OUT/(provider+".jsonl")).read_text().splitlines()]
    usage=dict(events=dict(Counter(str(i["event"]) for i in ledger)),
               cost=round(sum(i.get("cost",0) for i in ledger),7),
               reserved_and_settled=round(sum(i["delta"] for i in ledger),7))
    save(DEST/(provider+".json"),rows)
    save(DEST/(provider+"_cost.json"),usage)


def main(export=False):
    check()
    if export:
        DEST.mkdir(exist_ok=True,parents=True)
        for provider in PROVIDERS:
            export_provider(provider)
    report=analyze({p:load(DEST/(p+".json")) for p in PROVIDERS})
    report["historical_recovered"]=historical(export)
    for p in PROVIDERS:
        rows=load(DEST/(p+".json"))
        usage=load(DEST/(p+"_cost.json"))
        if sum(r["requests"] for r in rows)>usage["events"]["usage"]:
            raise ValueError("Underreported usage")
        report[p]["cost"]=usage
    if export:
        save(DEST/"report.json",report)
    elif load(DEST/"report.json")!=report:
        raise ValueError("Rebuild Phase 8 aggregates")
    print("Phase 8 checks passed")
    return report


if __name__=="__main__":
    main("--export" in sys.argv)
