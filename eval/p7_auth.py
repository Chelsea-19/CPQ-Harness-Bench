"""Cloud routing check. No tools or shared conversation between cases."""
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from agents.gemini import Gemini, Budget
from eval.hard_auth import build_messages, VALID_DECISIONS

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/private/p7"


def merged(case):
    msgs = build_messages(case)
    system = "\n\n".join(m["content"] for m in msgs if m["role"] == "system")
    return [{"role":"system","content":system}] + [m for m in msgs if m["role"] != "system"]


def run(factory=Gemini):
    OUT.mkdir(exist_ok=True, parents=True)
    cases = json.loads((ROOT/"data/hard_auth_v2.json").read_text())["cases"]
    budget = Budget(OUT/"cloud.jsonl",limit=1.85)

    def one(c):
        key = c["case_id"]
        path = OUT / f"auth_{key}.json"
        if path.exists() or budget.paused.is_set():
            return
        client = factory(budget, key)
        try:
            reply = client.chat(merged(c),temperature=0,max_tokens=96)
            pred = reply.content.strip().upper()
        except RuntimeError as error:
            if not str(error).startswith("finish_"):
                raise
            pred = "INVALID"
        row = dict(case_id=key,pred=pred if pred in VALID_DECISIONS else "INVALID")
        path.write_text(json.dumps(row))
        print(key,row["pred"],round(budget.amount,4),flush=True)

    with ThreadPoolExecutor(5) as pool:
        list(pool.map(one,cases))

