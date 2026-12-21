"""Offline provisional-order exercise. Run from the repository root as a module."""
import argparse
from copy import deepcopy
from agents.verified_recovery import release_decision
from env.domain_adapter import WorkstationDomainAdapter
from eval.phase8 import cases


def simulate(message):
    adapter=WorkstationDomainAdapter()
    order=next(t["order"] for t in cases() if t["task_id"]=="P8-merge-US")
    proposal=adapter.solve(order)
    if not proposal.feasible or proposal.draft is None:
        raise ValueError("Example configuration unavailable")
    old=proposal.draft.model_dump()
    before=dict(final_draft=deepcopy(old),request_revision_id=2,draft_revision_id=1,
                turns=2,revision_unresolved=True,evidence_verified=False,declared_outcome="FAILED",
                declared_approval_roles=[],approval_revision_id=None,agent_messages=["Draft ready.","Waiting."])
    after=release_decision(before,order,message,adapter)
    return old,after


if __name__=="__main__":
    parser=argparse.ArgumentParser(description="Simulate a failed edit before delivery. No network calls.")
    parser.add_argument("message",nargs="?",default="Set quantity to 26 units.")
    old,after=simulate(parser.parse_args().message)
    print("Original terms:",old["system_qty"],"units at",old["quote_discount_pct"],"% discount")
    print("Steps:"," -> ".join(after["recovery"]["steps"]))
    print("Final decision:",after["declared_outcome"])
    print("Approval roles:",after["declared_approval_roles"])
    print("Reply:",after["agent_messages"][-1])
