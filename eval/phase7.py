"""Versioned post-release replication. Private checkpoints only. One process per provider."""
import hashlib
import json
import os
import random
import sys
from concurrent.futures import ThreadPoolExecutor
from agents.gemini import Gemini, Budget
from agents.deepseek import DeepSeekClient
from agents.variants import CPQAgentRunner
from env.domain_adapter import WorkstationDomainAdapter
from env.industrial_rules import IndustrialV2Adapter, IndustrialContext
from eval.budget_manager import BudgetManager
from eval.evaluator_v2 import evaluate_run_v2
from eval.p7_auth import OUT, ROOT


def jobs():
    work = []
    for suite, file in [("fresh", "protocol/fresh.json"), ("industrial", "data/industrial_v2.json")]:
        for task in json.loads((ROOT/file).read_text())["tasks"]:
            variants = ["B2-Hardened", "M-Full"]
            if task["task_id"].startswith("NEW-SM-"):
                variants += ["M-no-StateMachine", "M-no-Verifier"]
            work.extend((suite,task,v) for v in variants)
    random.Random(419).shuffle(work)
    return work


def check():
    design = json.loads((ROOT/"protocol/phase7.json").read_text())
    for name,digest in json.loads((ROOT/"protocol/phase7_release.json").read_text()).items():
        if hashlib.sha256((ROOT/name).read_bytes().replace(b"\r\n",b"\n")).hexdigest() != digest:
            raise ValueError("Release drift in " + name)
    for name,digest in design["sha256"].items():
        source = ROOT/name
        if name in ("env/customer_edits.py", "env/domain_adapter.py","eval/phase7.py"):
            source = ROOT/"protocol/replication_sources"/(source.name+".txt")
        if hashlib.sha256(source.read_bytes().replace(b"\r\n", b"\n")).hexdigest() != digest:
            raise ValueError("Drift in " + name)


def score(task, output, adapter):
    result = evaluate_run_v2(task, output, adapter.store, adapter=adapter)
    changed = bool(task.get("mid_turn_revision"))
    metrics = result["revision_metrics"]
    # B2 has no host revision IDs. Do not treat a default ID as observed evidence.
    stale = changed and output["declared_outcome"] == "CONFIRMED" and (
        metrics["unapplied_revision"] or output.get("revision_unresolved",False))
    return dict(task_success=bool(result["task_success"]), policy_violation=result["policy_violation"],
                declared=output["declared_outcome"], expected=task["expected_outcome"],
                stale=stale, unresolved=output.get("revision_unresolved") if changed else None,
                request=output.get("request_revision_id"), draft=output.get("draft_revision_id"),
                approval=output.get("approval_revision_id"), flags=result["violation_flags"])


def adapter_for(suite,task):
    if suite == "fresh":
        return WorkstationDomainAdapter()
    return IndustrialV2Adapter(context=IndustrialContext.from_task(task))


def execute(provider, factory=None, key=None):
    check()
    dest = OUT/provider
    dest.mkdir(exist_ok=True,parents=True)
    if provider == "gemini":
        budget = Budget(OUT/"cloud.jsonl",limit=1.85)
    elif provider == "deepseek":
        budget = BudgetManager(OUT/"deepseek.jsonl",soft_limit=.85,hard_limit=.90,max_limit=.90)
    else:
        raise ValueError(provider)

    def one(job):
        suite,task,v = job
        handle = task["task_id"]+"_"+v
        path = dest/(handle+".json")
        if path.exists():
            return
        client = (factory(budget,handle) if factory else
                  DeepSeekClient(budget,handle,api_key=key,thinking_mode="disabled"))
        row = dict(suite=suite,task_id=task["task_id"],variant=v,provider=provider,ok=False,task_success=False)
        adapter = adapter_for(suite,task)
        try:
            output = CPQAgentRunner(variant=v,llm=client,adapter=adapter,
                                    max_tool_calls_per_turn=10,temperature=.2).run_task(task)
            row.update(score(task,output,adapter),ok=True,private=output)
        except RuntimeError as e:
            if not str(e).startswith(("finish_","malformed_tool_args","empty_choices")):
                raise
            row["error"] = str(e)[:55]
        row["models"] = sorted({c.get("model_returned") or c.get("model") for c in client.calls})
        row["requests"] = len(client.calls)
        for field in ("prompt","generated","cost"):
            row[field] = round(sum(c[field] for c in client.calls),9)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(row),encoding="utf8")
        tmp.replace(path)
        print(handle,row.get("error",row["task_success"]),round(budget.amount,4),flush=True)

    todo = [j for j in jobs() if not (dest/(j[1]["task_id"]+"_"+j[2]+".json")).exists()]
    if todo:
        one(todo.pop(0))
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(one,todo))


def cloud(budget,handle):
    from eval.cloud_phase3 import CloudSession
    client = Gemini(budget,handle)
    client.session.close()
    client.session = CloudSession(os.environ["GOOGLE_CLOUD_PROJECT"])
    os.environ.setdefault("GEMINI_API_KEY","unused-cloud-transport")
    return client


if __name__ == "__main__":
    if sys.argv[1:] == ["gemini"]:
        from eval.p7_auth import run
        check()
        run(cloud)
        execute("gemini",cloud)
    elif sys.argv[1:] == ["deepseek"]:
        from getpass import getpass
        execute("deepseek",key=os.getenv("DEEPSEEK_API_KEY") or getpass("DeepSeek key: "))
    else:
        raise SystemExit("Select gemini or deepseek (paid API calls)")

