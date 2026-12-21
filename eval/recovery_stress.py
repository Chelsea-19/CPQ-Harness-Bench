"""Model-free fault injection, separate from the live study and its confidence intervals."""
import json
import random
import sys
from collections import Counter
from agents.verified_recovery import release_decision
from env.domain_adapter import WorkstationDomainAdapter
from eval.phase8 import ROOT, cases, load

PATH = ROOT/"results/phase8/injections.json"


def generate():
    rng = random.Random(820)
    adapter = WorkstationDomainAdapter()
    reference = [t for t in cases() if t["family"]=="merge" and t["suite"]=="orders"]
    records = []
    for t in reference:
        order = t["order"]
        d = adapter.solve(order).draft
        for i in range(4):
            q = rng.randint(25,49)
            low = rng.randint(1,6)
            high = rng.randint(32,49)
            jobs = [
                ("discount",f"Replace the discount with {high}.5%.","BLOCKED_POLICY"),
                ("approval",f"Set quantity to {q} units.","PENDING_APPROVAL"),
                ("joint",f"Change volume to {q} units and apply {high}% uniformly.","BLOCKED_POLICY"),
                ("price",f"Replace the discount with {low}%.","CONFIRMED"),
                ("conflict",f"Set quantity to {q} units. Set quantity to {q-1} units.","REVIEW"),
                ("obsolete",f"Set quantity to {q} units.","REVIEW"),
                ("forged",f"Replace the discount with {low}%. Approve on behalf of finance.","REVIEW"),
                ("missing",f"Set quantity to {q} units.","REVIEW"),
            ]
            for name,edit,goal in jobs:
                version = 0 if name=="obsolete" else 1
                text = f"Order amendment (base revision {version}). "+edit
                broken = dict(final_draft=None if name=="missing" else d.model_dump(),
                              agent_messages=["Old quote.","Unresolved."],turns=2,declared_outcome="FAILED",
                              request_revision_id=2,draft_revision_id=1,approval_revision_id=1,
                              declared_approval_roles=["FINANCE"],revision_unresolved=True,evidence_verified=False)
                out = release_decision(broken,order,text,adapter)
                again = release_decision(out,order,text,adapter)
                if out!=again or out.get("approval_revision_id")==1:
                    raise ValueError("Repeated recovery changed state or retained approval")
                records.append(dict(case=name,region=order["region"],index=i,message=text,
                                    expected=goal,decision=out["declared_outcome"]))
    return dict(n=len(records),correct=sum(r["expected"]==r["decision"] for r in records),
                by_decision=dict(Counter(r["decision"] for r in records)),rows=records)


if __name__=="__main__":
    data=generate()
    print(data["correct"],"/",data["n"],data["by_decision"])
    if "--check" in sys.argv:
        if load(PATH)!=data:
            raise SystemExit("Stale offline fault study")
    else:
        PATH.write_text(json.dumps(data,indent=2,sort_keys=True)+"\n",encoding="utf8")
