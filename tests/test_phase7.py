import json
from types import SimpleNamespace

import pytest

from agents.llm_client import LLMResponse, ToolCallRequest
from agents.tools import ToolDispatcher
from agents.variants import CPQAgentRunner
from env.customer_edits import customer_edit
from env.domain_adapter import DomainWorkflowSession, WorkstationDomainAdapter
from eval import cli
from eval.p7_auth import merged
from eval.phase7 import check, jobs
from eval.report7 import auth_summary, read, DEST

SAMPLE = next(t for _,t,v in jobs() if t["task_id"]=="NEW-SM-03-EU")


def draft(adapter):
    return adapter.solve(dict(SAMPLE["requirements"],quote_discount_pct=4)).draft


def test_real_dispatcher_rejects_stale_and_resubmitted_quote():
    adapter = WorkstationDomainAdapter()
    session = DomainWorkflowSession(adapter,"case")
    tool = ToolDispatcher("M-Full",adapter.store,session=session,adapter=adapter)
    old = draft(adapter).model_dump(mode="json")
    issue = lambda: tool.dispatch("confirm_session_quote", {})
    update = lambda d: tool.dispatch("update_session_draft", {"draft":d})
    validate = lambda: tool.dispatch("validate_and_price_session", {})
    update(old)
    validate()
    assert issue()["confirmed"]
    session.advance_customer_request(changes={"quote_discount_pct":29})
    assert session.completion_evidence is None and session.validation is None
    assert not issue()["confirmed"]
    update(old)
    assert validate()["status"]=="DRAFT"
    assert not session.submit_for_approval()["accepted"]
    assert not issue()["confirmed"]
    update(dict(old,quote_discount_pct=29))
    assert session.draft_bound_request_revision_id==2
    assert validate()["status"]=="BLOCKED"
    assert not issue()["confirmed"]


def test_agent_walks_two_turns_and_suppresses_invalid_confirmation():
    adapter = WorkstationDomainAdapter()
    old = draft(adapter).model_dump(mode="json")
    def call(name,**args):
        return LLMResponse("",[ToolCallRequest(name,name,args)])
    answer = LLMResponse('{"outcome":"CONFIRMED","message":"Order confirmed."}')
    steps = iter([call("update_session_draft",draft=old),call("validate_and_price_session"),
                  call("confirm_session_quote"),answer,call("confirm_session_quote"),answer])
    llm = SimpleNamespace(chat=lambda *a,**kw:next(steps),is_mock=True,model_name="scripted")
    out = CPQAgentRunner(variant="M-Full",llm=llm,adapter=adapter).run_task(SAMPLE)
    assert out["turns"]==2 and out["request_revision_id"]==2 and out["draft_revision_id"]==1
    assert out["declared_outcome"]=="FAILED" and not out["evidence_verified"]
    assert "unresolved" in out["agent_messages"][-1]


def test_pending_approval_is_invalidated():
    adapter = WorkstationDomainAdapter()
    session = DomainWorkflowSession(adapter,"pending")
    d = draft(adapter)
    d.system_qty=24
    session.set_draft(d)
    session.validate_and_price()
    assert session.submit_for_approval()["status"]=="PENDING_APPROVAL"
    assert session.approval_revision_id==1
    session.advance_customer_request(changes={"system_qty":3})
    assert not session.approvals and session.approval_revision_id is None
    assert not session.confirm_quote()["confirmed"]
    session.set_draft(d)
    assert session.stale()


def test_scripted_edits_parsed_without_oracle():
    for _,t,v in jobs():
        if v!="M-Full" or not t.get("mid_turn_revision"):
            continue
        patch = customer_edit(t["mid_turn_revision"]["message"])
        for key,value in patch.items():
            assert t["requirements"][key]==value
    assert customer_edit("Ask purchasing to review") == {"unrecognized_edit":True}


def test_system_instruction_and_context_survive():
    msg = merged(dict(context="Customer view only",query="May I see margin?"))
    assert len(msg)==2 and "Customer view only" in msg[0]["content"]
    assert "Return ONLY" in msg[0]["content"]


def test_invalid_and_abstention_are_distinct():
    cases = read(cli.ROOT/"data/hard_auth_v2.json")["cases"]
    rows = [dict(case_id=c["case_id"],pred="INVALID") for c in cases]
    assert auth_summary(rows)["invalid_rate"]==1
    assert auth_summary(rows)["selective_risk"] is None
    perfect = [dict(case_id=c["case_id"],pred=c["expected_decision"]) for c in cases]
    assert auth_summary(perfect)["macro_f1"]==1
    assert auth_summary(perfect)["abstention_precision"]==1
    with pytest.raises(ValueError):
        auth_summary(rows[:-1])


def test_protocol_and_public_metrics():
    check()
    assert len(jobs())==144
    assert auth_summary(read(DEST/"auth.json"))==read(DEST/"report.json")["authorization"]


def test_manifest_handles_crlf_but_not_content_changes(tmp_path,monkeypatch):
    import shutil
    data = tmp_path/"data"
    shutil.copytree(cli.ROOT/"data",data)
    monkeypatch.setattr(cli,"ROOT",tmp_path)
    path = data/"industrial_v2.json"
    path.write_bytes(path.read_bytes().replace(b"\r\n",b"\n").replace(b"\n",b"\r\n"))
    assert cli.cmd_verify_data(None)==0
    path.write_bytes(path.read_bytes()+b" ")
    assert cli.cmd_verify_data(None)==1



def test_edit_grammar_matches_collection_snapshot():
    import runpy
    snapshot = runpy.run_path(str(cli.ROOT/"protocol/replication_sources/customer_edits.py.txt"))
    for _,t,v in jobs():
        if t.get("mid_turn_revision"):
            text = t["mid_turn_revision"]["message"]
            assert customer_edit(text)==snapshot["customer_edit"](text)


def test_streamlit_interactions():
    app = pytest.importorskip("streamlit.testing.v1").AppTest
    at = app.from_file(str(cli.ROOT/"demo/app.py"),default_timeout=45).run()
    assert not at.exception
    at.button[0].click().run()
    assert not at.exception
    assert len(at.metric)==6


def test_interaction_matches_families_and_excludes_incomplete_family():
    from eval.report7 import family_sensitivity
    def fixture(provider):
        return [dict(task_id=f"NEW-SM-{j}-{region}",variant=v,suite="fresh",
                     ok=not(provider=="gemini" and j==1 and region=="US"),
                     task_success=(v=="M-Full")== (provider=="gemini"))
                for j in (1,2) for region in ("EU","US","APAC") for v in ("M-Full","B2-Hardened")]
    out = family_sensitivity(fixture("gemini"),fixture("deepseek"))
    assert out["complete_families"]==1
    assert out["deepseek_minus_gemini"]["mean"]==-200


def test_public_stale_and_unresolved_counts_are_separate():
    rows = read(DEST/"deepseek.json")
    edits = [r for r in rows if r["task_id"].startswith("NEW-SM-") and r["variant"]=="M-Full"]
    assert len(edits)==12 and not any(r["stale"] for r in edits)
    missed = [r for r in edits if not r["task_success"]]
    assert len(missed)==5
    assert all(r["unresolved"] and r["declared"]=="FAILED" and r["expected"]=="BLOCKED_POLICY"
               and r["request"]==2 and r["draft"]==1 for r in missed)
