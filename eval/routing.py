"""Matched synthetic decisions with independent context per query."""
import json
from agents.gemini import Budget, Gemini
from .privacy import messages, ROOT


def run_controls(out):
    out.mkdir(exist_ok=True,parents=True)
    budget=Budget(out/"usage.jsonl")
    cases=json.loads((ROOT/"data/privacy_pairs.json").read_text(encoding="utf8"))
    for mode in ["unknown","known"]:
        for i,case in enumerate(cases):
            name=f"routing_{mode}_{i:02d}"
            path=out/(name+".json")
            if path.exists():
                continue
            prompt=messages(case["query"],mode,case["allow"] if mode=="known" else None)
            client=Gemini(budget,name)
            result=client.chat(prompt,max_tokens=40,temperature=0)
            choice=result.content.strip()
            decision=choice if choice in ("ALLOW","DENY") else "INVALID"
            path.write_text(json.dumps(dict(mode=mode,index=i,decision=decision,allow=case["allow"],calls=client.calls)))
            if (i+1)%10==0:
                print(name,round(budget.amount,4),flush=True)

