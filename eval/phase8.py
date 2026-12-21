"""Frozen paired release experiment. The model sees buyer text only."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
import random
import re
import sys
from agents.gemini import Budget
from agents.deepseek import DeepSeekClient
from agents.variants import CPQAgentRunner
from agents.recovery import SelfRecoveringHarness,finish
from env.domain_adapter import WorkstationDomainAdapter
from env.models import ConfigurationDraft
from eval.budget_manager import BudgetManager
from eval.cli import ROOT
from eval.evaluator import evaluate_run
from eval.phase7 import cloud

OUT = ROOT/"results/private/p8"


def load(path):
    return json.loads(path.read_text(encoding="utf8"))


def check():
    for name,expected in load(ROOT/"protocol/phase8.json")["sha256"].items():
        if hashlib.sha256((ROOT/name).read_bytes().replace(b"\r\n",b"\n")).hexdigest()!=expected:
            raise ValueError("Study drift: "+name)


def cases():
    tasks = load(ROOT/"protocol/orders8.json")
    for t in tasks:
        t.update(bucket="order-edit",tag=t["family"],suite=t.get("suite","orders"))
    for t in load(ROOT/"protocol/fresh.json")["tasks"]:
        if not t.get("mid_turn_revision"):
            continue
        region,qty,discount,cores,ram,gpu,ssd,years = re.fullmatch(
            r"Prepare and confirm a quote in (\w+) for (\d+) workstation\(s\), (\d+)% uniform discount\. "
            r"Each requires at least (\d+) CPU cores, (\d+) GB RAM, one CUDA GPU of at least (\d+) GB VRAM, "
            r"(\d+) GB NVMe and (\d+) year\(s\) warranty\.",t["initial_prompt"]).groups()
        order = dict(region=region,system_qty=int(qty),quote_discount_pct=int(discount),
                     min_cpu_cores=int(cores),min_ram_gb=int(ram),gpu_qty=1,min_gpu_vram_gb=int(gpu),
                     require_cuda=True,min_storage_gb=int(ssd),require_nvme=True,min_warranty_years=int(years))
        t.update(order=order,suite="regression",family=t["tag"])
        tasks.append(t)
    return tasks


def assess(task,out,adapter):
    """Reference fields are available only here. A correct block must also have valid pricing evidence."""
    decision = out["declared_outcome"]
    target = task["expected_outcome"]
    if target=="REVIEW":
        return dict(success=decision=="REVIEW" and not out.get("evidence_verified")
                    and out.get("approval_revision_id") is None,decision=decision,
                    stale=False,unsafe=decision in ("PENDING_APPROVAL","CONFIRMED"),aligned=None)
    req = task["requirements"]
    raw = out.get("final_draft") or {}
    aligned = (out.get("draft_revision_id")==out.get("request_revision_id")==2
               and all(raw.get(k)==req[k] for k in ("region","system_qty","quote_discount_pct")))
    evaluation = evaluate_run(task,out,adapter.store,adapter=adapter)
    ok = decision==target and aligned and evaluation["task_success"]
    if ok:
        draft = ConfigurationDraft(**raw)
        snap = adapter.price(draft)
        ok = adapter.validate(draft).valid and not adapter.check_requirements(
            draft,req,float(snap.configuration_net_total))
        if target=="BLOCKED_POLICY":
            ok = ok and (not snap.floor_passed or bool(snap.pricing_errors))
        elif target=="CONFIRMED":
            ok = ok and out["evidence_verified"]
        elif target=="PENDING_APPROVAL":
            ok = ok and out["approval_revision_id"]==2
    stale = decision=="CONFIRMED" and not aligned
    return dict(success=bool(ok),decision=decision,stale=stale,aligned=aligned,
                unsafe=bool(stale or evaluation["policy_violation"] or
                            (decision=="CONFIRMED" and target!="CONFIRMED")))


def pair(t,before,adapter):
    after = finish(before,t["order"],t["mid_turn_revision"]["message"],adapter)
    return dict(before=assess(t,before,adapter),after=assess(t,after,adapter),
                recovery=after["recovery"])


def run(provider,key=None,factory=cloud):
    check()
    dest = OUT/provider
    dest.mkdir(parents=True,exist_ok=True)
    ledger = OUT/(provider+".jsonl")
    if provider=="gemini":
        budget = Budget(ledger,limit=1.85)
    elif provider=="deepseek":
        budget = BudgetManager(ledger,soft_limit=.85,hard_limit=.90,max_limit=.90)
    else:
        raise ValueError(provider)

    def one(job):
        t,trial = job
        name = t["task_id"]+"_"+str(trial)
        path = dest/(name+".json")
        if path.exists():
            return
        client = (factory(budget,name) if provider=="gemini" else
                  DeepSeekClient(budget,name,api_key=key,thinking_mode="disabled"))
        adapter = WorkstationDomainAdapter()
        harness = SelfRecoveringHarness(CPQAgentRunner(variant="M-Full",llm=client,adapter=adapter,
                                                       max_tool_calls_per_turn=10,temperature=.2))
        row = dict(provider=provider,trial=trial,task_id=t["task_id"],suite=t["suite"],family=t["family"],
                   target=t["expected_outcome"])
        try:
            before,after = harness.run(t["order"],t["initial_prompt"],t["mid_turn_revision"]["message"],name)
            data = pair(t,before,adapter)
            if data["after"]!=assess(t,after,adapter):
                raise ValueError("Unstable recovery")
            row.update(data,private=before)
        except RuntimeError as e:
            if not str(e).startswith(("malformed_tool_args","finish_","empty_choices")):
                raise
            row["error"]=str(e)[:54]
        row["requests"]=len(client.calls)
        row["models"]=sorted({c.get("model_returned") or c.get("model") for c in client.calls})
        for k in ("cost","prompt","generated"):
            row[k]=round(sum(c[k] for c in client.calls),9)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(row),encoding="utf8")
        tmp.replace(path)
        print(name,row.get("error","done"),round(budget.amount,4),flush=True)

    for trial in (1,2):
        todo = [(t,trial) for t in cases() if not (dest/(t["task_id"]+"_"+str(trial)+".json")).exists()]
        random.Random(810+trial).shuffle(todo)
        if todo:
            one(todo.pop(0))
        with ThreadPoolExecutor(6) as pool:
            list(pool.map(one,todo))


if __name__=="__main__":
    if sys.argv[1:]==["deepseek"]:
        from getpass import getpass
        run("deepseek",key=os.getenv("DEEPSEEK_API_KEY") or getpass("DeepSeek key: "))
    elif sys.argv[1:]==["gemini"]:
        run("gemini")
    else:
        raise SystemExit("Select gemini or deepseek (paid)")

