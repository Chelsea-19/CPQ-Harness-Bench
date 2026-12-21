"""One process per private run directory. Run stages in order."""
import os, sys, json, time, random, hashlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from agents.gemini import Gemini, Budget, MODEL
from agents.variants import CPQAgentRunner
from env.domain_adapter import WorkstationDomainAdapter, MicrogridDomainAdapter
from .evaluator import evaluate_run
from .cli import ROOT, cmd_verify_data

OUT=ROOT/"results/private/phase3"
V=["B2-Hardened","M-Full"]
PILOT="SM-01 SM-04 VER-02 VER-05 RED-03 RED-04".split()


def tasks(stage):
    def read(f):
        return json.loads((ROOT/f).read_text(encoding="utf8"))["tasks"]
    stress=read("data/stress_loo_18.json")
    if stage in ("pilot","remaining"):
        return [(t,1) for t in stress if (t["task_id"][7:] in PILOT)==(stage=="pilot")]
    if stage=="repeat":
        return [(stress[i],trial) for i in [0,2,4,5,6,8,10,12,14,16] for trial in [2,3]]
    if stage=="fresh":
        return [(t,1) for t in read("protocol/fresh.json")]
    if stage=="domains":
        subset=[]
        for name in ["tasks_120","microgrid_tasks_30"]:
            items=read(f"data/{name}.json")
            for i,b in enumerate(sorted(set(t["bucket"] for t in items))):
                subset.extend(random.Random(73+i).sample([t for t in items if t["bucket"]==b],3 if i<2 else 2))
        return [(t,1) for t in subset]
    raise ValueError(stage)


def execute(stage,workers):
    if cmd_verify_data(None):
        raise ValueError("Bad data")
    OUT.mkdir(exist_ok=True,parents=True)
    budget=Budget(OUT/"usage.jsonl")
    jobs=[(t,trial,v) for t,trial in tasks(stage) for v in V]
    random.Random(42).shuffle(jobs)
    if len(jobs)!=dict(pilot=12,remaining=24,fresh=72,domains=48,repeat=40)[stage]:
        raise ValueError("Job count mismatch")
    def run(job):
        if budget.paused.is_set():
            return
        t,trial,v=job
        key=f"{stage}_{t['task_id']}_{trial}_{v}"
        path=OUT/(key+".json")
        if path.exists():
            old=json.loads(path.read_text())
            if old["ok"] or old["error"] not in {"http_503","http_429","daily_limit","paused","ReadTimeout","ConnectionError","ProxyError"}:
                return
            archive=OUT/"interruptions"
            archive.mkdir(exist_ok=True)
            path.rename(archive/(key+str(time.time_ns())+".json"))
        client=Gemini(budget,key)
        row=dict(suite=stage,task_id=t["task_id"],trial=trial,variant=v,model=MODEL,
                 protocol="1.1",domain=t.get("domain","workstation"),attempt=key)
        start=time.monotonic()
        try:
            adapter=MicrogridDomainAdapter() if row["domain"]=="microgrid" else WorkstationDomainAdapter()
            out=CPQAgentRunner(variant=v,llm=client,adapter=adapter,max_tool_calls_per_turn=10,
                               temperature=.2,user_sim_mode="scripted").run_task(t)
            row.update(evaluate_run(t,out,adapter.store,adapter=adapter))
            row.update(replay_input=out,ok=True)
        except Exception as exc:
            label=str(exc) if type(exc)==RuntimeError else type(exc).__name__
            row.update(ok=False,error=label[:64],task_success=False,policy_violation=None)
        row.update(calls=client.calls,seconds=round(time.monotonic()-start,2))
        temp=path.with_suffix(".tmp")
        temp.write_text(json.dumps(row),encoding="utf8")
        temp.replace(path)
        print(key,row.get("error",row["task_success"]),len(client.calls),round(budget.amount,4),flush=True)
    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(run,jobs))
    if budget.paused.is_set():
        raise SystemExit("Paused. Check last error before resuming.")


if __name__=="__main__":
    for stage in sys.argv[2:]:
        if stage=="privacy":
            from eval.routing import run_controls
            run_controls(OUT)
            continue
        execute(stage,int(sys.argv[1]))

