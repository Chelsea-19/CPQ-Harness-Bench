"""Release policy. Preserve a completed decision only on a corroborated, simple form edit."""
from copy import deepcopy
import re

from agents.recovery import SelfRecoveringHarness, finish
from env.customer_edits import customer_edit
from env.domain_adapter import DomainWorkflowSession
from env.models import ConfigurationDraft


def corroborate(message):
    """Narrow fallback for preserving an existing decision. Never authorizes a new draft."""
    prefix = "Order amendment (base revision 1). "
    if not message.startswith(prefix):
        return None
    body = message[len(prefix):].lower()
    # No quoted instructions, conditionals, ranges, exceptions, mixed currencies or negations.
    qty = r"(?:move|increase|reduce|set|change) (?:the )?(?:allocation|lot|order|fleet|quantity) to ([1-9]\d?) (?:units?|systems)"
    rate = r"(?:(?:the )?(?:new |negotiated )?(?:order-wide )?(?:markdown|discount|rate) is (?:now )?|set (?:a )?)(\d{1,2}(?:\.\d{1,2})?)%(?: discount)?"
    body = re.sub(r"\. please (?:confirm|validate it|rerun sign-off)\.$","",body)
    clauses = body.rstrip(".").split(" and ")
    if not 1 <= len(clauses) <= 2:
        return None
    fields = {}
    for c in clauses:
        if match := re.fullmatch(qty,c):
            fields["system_qty"] = int(match[1])
            if fields["system_qty"] > 50:
                return None
        elif match := re.fullmatch(rate,c):
            fields["quote_discount_pct"] = float(match[1])
        else:
            return None
    return fields if len(fields)==len(clauses) and fields==customer_edit(message) else None


def release_decision(before,order,message,adapter):
    """Compare the independent validator with host evidence before keeping any decision."""
    if before.get("recovery"):
        return deepcopy(before)
    strict = finish(before,order,message,adapter)
    # Pricing may calculate hypothetical reviewers even for a hard block.
    # A blocked order has no active approval request.
    if strict.get("declared_outcome")=="BLOCKED_POLICY":
        strict.update(declared_approval_roles=[],approval_revision_id=None,evidence_verified=False)
    if strict["recovery"].get("reason")!="unrecognized_or_obsolete":
        return strict
    fields = corroborate(message)
    if (not fields or before.get("revision_unresolved") or before.get("draft_revision_id")!=2
            or not before.get("final_draft")):
        return strict
    request = {**order,**fields}
    draft = ConfigurationDraft(**before["final_draft"])
    if draft.target_net_total_usd is not None or any(
            getattr(draft,k)!=request[k] for k in ("system_qty","quote_discount_pct","region")):
        return strict
    check = DomainWorkflowSession(adapter,"cross-check")
    check.advance_customer_request("buyer_edit",changes=fields)
    check.set_draft(draft)
    status = check.validate_and_price()["status"]
    if (not check.validation.valid or adapter.check_requirements(
            draft,request,float(check.commercial.configuration_net_total))):
        return strict
    if status=="BLOCKED":
        authorized = "BLOCKED_POLICY"
    elif check.approvals:
        roles = {r.role.value for r in check.approvals}
        if before.get("approval_revision_id")!=2 or roles!=set(before.get("declared_approval_roles",[])):
            return strict
        authorized = "PENDING_APPROVAL"
    elif before.get("evidence_verified") and check.confirm_quote()["confirmed"]:
        authorized = "CONFIRMED"
    else:
        return strict
    if before["declared_outcome"]!=authorized:
        return strict
    out=deepcopy(before)
    out["recovery"]=dict(action="preserved",steps=["check_fields","reprice","match_prior_decision"])
    return out


class VerifiedRecoveryHarness(SelfRecoveringHarness):
    """Post-study variant. Use one model trajectory with an audited pre-delivery transition."""
    def run(self,order,prompt,message,session_id):
        before=self.runner.run_task(dict(task_id=session_id,initial_prompt=prompt,
                                         mid_turn_revision={"message":message}))
        return before,release_decision(before,order,message,self.runner.adapter)
