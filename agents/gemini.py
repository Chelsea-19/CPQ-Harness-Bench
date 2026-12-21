"""Gemini REST adapter. Keep the entire model content for signed function turns."""
from threading import Event
import json
import os
import time
from threading import Lock
from pathlib import Path
import requests
from agents.llm_client import BaseLLMClient, LLMResponse, ToolCallRequest

MODEL = "gemini-3.5-flash-lite"
URL = "https://generativelanguage.googleapis.com/v1beta/models/" + MODEL + ":generateContent"


class Budget:
    """One process, durable reservations. Keep unknown charges at reserved value."""
    def __init__(self, path, limit=4.65):
        self.path = Path(path)
        self.lock = Lock()
        self.paused=Event()
        self.pace_lock=Lock()
        self.next_time=0
        self.interval=float(os.getenv("CPQ_INTERVAL","4.25"))
        self.limit = limit
        self.amount = 0
        if self.path.exists():
            for line in self.path.read_text().splitlines():
                self.amount += json.loads(line)["delta"]

    def pace(self):
        with self.pace_lock:
            time.sleep(max(0,self.next_time-time.monotonic()))
            if self.paused.is_set():
                raise RuntimeError("paused")
            self.next_time=time.monotonic()+self.interval

    def change(self, delta, **entry):
        with self.lock:
            if delta > 0 and self.amount + delta > self.limit:
                self.paused.set()
                raise RuntimeError("local_cost_limit")
            with self.path.open("a",encoding="utf8") as f:
                f.write(json.dumps(dict(delta=delta, **entry))+"\n")
            self.amount += delta


def pricing(prompt, generated):
    return (prompt*.30+generated*2.50)/1e6


class Gemini(BaseLLMClient):
    model_name = MODEL

    def __init__(self,budget,episode):
        self.budget,self.episode = budget,episode
        self.content = {}
        self.session = requests.Session()
        self.calls = []

    def payload(self,messages,tools,temperature,max_tokens):
        contents = []
        obj = {"contents":contents, "generationConfig":{"temperature":temperature,
               "maxOutputTokens":max_tokens,"thinkingConfig":{"thinkingLevel":"minimal"}}}
        for m in messages:
            if m["role"]=="system":
                obj["systemInstruction"]={"parts":[{"text":m["content"]}]}
            elif m["role"]=="tool":
                item = {"name":m["name"],"response":{"result":json.loads(m["content"])}}
                original = self.content[m["tool_call_id"]]
                for part in original["parts"]:
                    fc = part.get("functionCall",{})
                    if fc.get("id")==m["tool_call_id"]:
                        item["id"]=fc["id"]
                if not contents or "functionResponse" not in contents[-1]["parts"][0]:
                    contents.append({"role":"user","parts":[]})
                contents[-1]["parts"].append({"functionResponse":item})
            elif m.get("tool_calls"):
                contents.append(self.content[m["tool_calls"][0]["id"]])
            else:
                contents.append({"role":"model" if m["role"]=="assistant" else "user",
                                 "parts":[{"text":m["content"] or " "}]})
        if tools:
            decl=[]
            for t in tools:
                fn=dict(t["function"])
                schema=fn.pop("parameters")
                if schema.get("properties"):
                    fn["parametersJsonSchema"]=schema
                decl.append(fn)
            obj["tools"]=[{"functionDeclarations":decl}]
        return obj

    def chat(self,messages,tools=None,temperature=.2,max_tokens=1200):
        start = time.monotonic()
        body=self.payload(messages,tools,temperature,max_tokens)
        reserve=pricing(len(json.dumps(body).encode())+2048,max_tokens+1024)
        for attempt in range(6):
            self.budget.pace()
            self.budget.change(reserve,episode=self.episode,event="reserve")
            try:
                r=self.session.post(URL,headers={"x-goog-api-key":os.environ["GEMINI_API_KEY"]},
                                    json=body,timeout=(10,90),allow_redirects=False)
            except requests.RequestException as exc:
                raise RuntimeError(type(exc).__name__) from None
            if r.status_code==200:
                break
            if r.status_code in (400,401,403,404,429,503):
                self.budget.change(-reserve,episode=self.episode,event=r.status_code)
            if r.status_code==429:
                try:
                    details=r.json()["error"].get("details",[])
                except (ValueError,KeyError):
                    details=[]
                reasons=[v.get("quotaId","") for d in details for v in d.get("violations",[])]
                if any("PerDay" in q for q in reasons):
                    self.budget.paused.set()
                    raise RuntimeError("daily_limit")
                delay=next((int(float(d["retryDelay"].rstrip("s"))) for d in details if "retryDelay" in d),30)
                if attempt<5:
                    time.sleep(min(delay+2,90))
                    continue
            if r.status_code in (500,502,503,504) and attempt<5:
                time.sleep(2**attempt)
                continue
            if r.status_code in (401,403,404,429,503):
                self.budget.paused.set()
            raise RuntimeError("http_"+str(r.status_code))
        data=r.json()
        usage=data["usageMetadata"]
        p=usage["promptTokenCount"]+usage.get("toolUsePromptTokenCount",0)
        g=max(usage["totalTokenCount"]-usage["promptTokenCount"],
              usage.get("candidatesTokenCount",0)+usage.get("thoughtsTokenCount",0))
        cost=pricing(p,g)
        info=dict(episode=self.episode,model=data.get("modelVersion"),prompt=p,generated=g,cost=cost)
        self.budget.change(cost-reserve,event="usage",**info)
        self.calls.append(info)
        cand=data["candidates"][0]
        if cand.get("finishReason")!="STOP":
            raise RuntimeError("finish_"+str(cand.get("finishReason")))
        content=cand["content"]
        calls=[]
        text=[]
        for i,part in enumerate(content["parts"]):
            if "functionCall" in part:
                fn=part["functionCall"]
                key=fn.get("id") or f"tc-{len(self.calls)}-{i}"
                self.content[key]=content
                calls.append(ToolCallRequest(key,fn["name"],fn.get("args",{})))
            elif not part.get("thought"):
                text.append(part.get("text",""))
        return LLMResponse("".join(text),calls,p,g,cost,time.monotonic()-start)

