from types import SimpleNamespace
import json
import pytest
from agents.gemini import Budget, Gemini, MODEL
from eval.phase3 import tasks
from eval.report3 import check_plan, compare


def test_protocol():
    check_plan()
    jobs=[(t["task_id"],k) for s in ["pilot","remaining","fresh","domains","repeat"] for t,k in tasks(s)]
    assert len(jobs)==len(set(jobs))==98
    assert len({t["tag"] for t,_ in tasks("fresh")})==12
    assert all((i,1) in jobs for i,k in jobs if k!=1)


def test_open_reservation(tmp_path):
    p=tmp_path/"log"
    b=Budget(p,0.10)
    b.change(.08)
    with pytest.raises(RuntimeError):
        Budget(p,0.10).change(.03)
    assert Budget(p).amount==.08


def test_signed_turn_and_usage(tmp_path,monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY","dummy")
    client=Gemini(Budget(tmp_path/"budget"),"test")
    part={"functionCall":{"name":"lookup","args":{"x":1}},"thoughtSignature":"fixture"}
    content={"role":"model","parts":[part]}
    answer=dict(usageMetadata=dict(totalTokenCount=15,promptTokenCount=9,candidatesTokenCount=2,
                thoughtsTokenCount=4),candidates=[dict(content=content,finishReason="STOP")])
    monkeypatch.setattr(client.session,"post",lambda *a,**kw:SimpleNamespace(status_code=200,json=lambda:answer))
    start=[dict(role="user",content="hello")]
    reply=client.chat(start)
    assert reply.completion_tokens==6
    key=reply.tool_calls[0].id
    history=start+[dict(role="assistant",tool_calls=[dict(id=key)]),
                   dict(role="tool",name="lookup",tool_call_id=key,content='{"result":4}')]
    payload=client.payload(history,None,.2,100)
    assert payload["contents"][1]==content
    assert payload["contents"][2]["parts"][0]["functionResponse"]["name"]=="lookup"


def test_pairing():
    def row(t,v,y):
        return dict(variant=v,task_id=t,trial=1,ok=True,task_success=y,net_claim_present=False,
                    seconds=1,cost=0,violation_flags={},review_required=False,policy_violation=False)
    rows=[row("NEW-SM-01-"+reg,v,v=="M-Full") for reg in ["US","EU","APAC"] for v in ["M-Full","B2-Hardened"]]
    r=compare(rows)
    assert r["cluster_delta_pp"]["families"]==1
    assert r["full_vs_hardened"]["p_value"]==.25


def test_release():
    from eval.report3 import analyze, replicate, DEST
    from eval.phase3_table import render, ROOT

    def read(name):
        return json.loads((DEST / name).read_text())

    rows = read("episodes.json")
    decisions = read("controls.json")
    extra = read("replication.json")
    report = analyze(rows, decisions)
    report.update(replicate(extra))
    assert report == read("report.json")
    assert render(report) == (ROOT / "paper/tables/gemini.tex").read_text()
    assert report["fresh_attempted"]["n"] == 36
    with pytest.raises(ValueError):
        analyze(rows[:-1], decisions)
    with pytest.raises(ValueError):
        analyze(rows, decisions[1:])
    with pytest.raises(ValueError):
        replicate(extra + extra[:1])
