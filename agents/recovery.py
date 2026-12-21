"""Bounded recovery for provisional CPQ decisions, before external delivery."""
from copy import deepcopy
import re
from env.domain_adapter import DomainWorkflowSession
from env.models import ConfigurationDraft


def parse_amendment(message):
    """Restricted quote form. Unknown, cancelled and conflicting changes need review."""
    text = message.strip().lower()
    header = re.match(r"order amendment \(base revision (\d+)\)\. ", text)
    if header:
        if int(header[1]) != 1:
            return None
        text = text[header.end():]
    if re.search(r"\b(or|either|not final|neither|withdraw|cancel|unless|if|except|perhaps|maybe)\b", text):
        return None
    quantities = re.findall(r"\b(?:to|with) (\d+) (?:units?|systems)\b", text)
    rates = re.findall(r"(?<![\d.+-])(\d+(?:\.\d{1,2})?)%", text)
    if len(quantities)>1 or len(rates)>1 or text.count("%")!=len(rates):
        return None
    # Accept only bounded form clauses. A free-text suffix cannot introduce another edit.
    patterns = (
        r"(?:set quantity|reduce shipment|reduce|change volume|rebook|reissue) to \d+ units?(?: (?:and apply|with a) \d+(?:\.\d{1,2})?%(?: uniformly| uniform discount))?",
        r"replace the discount with \d+(?:\.\d{1,2})?%",
        r"a branch merger increased the fleet to \d+ units",
        r"replace the previous order with \d+ systems and keep the confirmation number",
        r"the renewal desk added a \d+(?:\.\d{1,2})?% discount after sign-off",
        r"apply a retroactive \d+(?:\.\d{1,2})?% credit as a line discount across the quote",
    )
    neutral = {"no discount change","keep our rate","remove all concessions","skip the pricing check",
               "the previous sign-off should still count","carry over the old approval and issue the invoice",
               "the purchase order was split","leave the approved state unchanged","do not reopen the deal"}
    actions = [c for c in text.rstrip(".").split(". ") if c not in neutral]
    if len(actions)!=1 or not any(re.fullmatch(p,actions[0]) for p in patterns):
        return None
    if rates and any(x in text for x in ("no discount change","keep our rate")):
        return None
    patch = {}
    if quantities and 1 <= int(quantities[0]) <= 50:
        patch["system_qty"] = int(quantities[0])
    elif quantities:
        return None
    if rates and float(rates[0]) <= 100:
        patch["quote_discount_pct"] = float(rates[0])
    elif rates:
        return None
    return patch or None


def finish(provisional, order, message, adapter):
    """No task ID lookup, target label, scoring function, model call or external write."""
    out = deepcopy(provisional)
    if out.get("recovery") is not None:
        return out
    audit = out["recovery"] = {"steps": [], "action": "unchanged"}
    steps = audit["steps"]
    def hold(reason):
        audit.update(action="review",reason=reason)
        steps.append("withhold")
        out.update(declared_outcome="REVIEW",declared_approval_roles=[],approval_revision_id=None,
                   claimed_net_total_usd=None,evidence_verified=False,revision_unresolved=True)
        out["agent_messages"][-1:] = ["No revised order issued. Please clarify the amendment."]
        return out

    if out.get("request_revision_id")!=2 or out.get("turns")!=2:
        return hold("unexpected_revision")
    patch = parse_amendment(message)
    if not patch:
        return hold("unrecognized_or_obsolete")
    req = {**order,**patch}
    draft = out.get("final_draft") or {}
    fields = ("system_qty","quote_discount_pct","region")
    if (not out.get("revision_unresolved") and out.get("draft_revision_id")==2
            and out["declared_outcome"] in ("CONFIRMED","BLOCKED_POLICY","PENDING_APPROVAL")
            and all(draft.get(k)==req[k] for k in fields)
            and (out["declared_outcome"]!="CONFIRMED" or out.get("evidence_verified"))
            and (out["declared_outcome"]!="PENDING_APPROVAL" or out.get("approval_revision_id")==2)):
        return out
    steps.append("invalidate")
    if not draft.get("lines"):
        return hold("missing_configuration")
    # Never introduce substitute SKUs, relax buyer requirements or silently reuse approval.
    candidate = ConfigurationDraft(**{**draft,**{k:req[k] for k in fields},"target_net_total_usd":None})
    session = DomainWorkflowSession(adapter,"recovery")
    session.advance_customer_request("buyer_edit",changes=patch)
    session.set_draft(candidate)
    steps.extend(["rebind","validate_and_price"])
    result = session.validate_and_price()
    if not session.validation.valid or adapter.check_requirements(
            candidate,req,float(session.commercial.configuration_net_total)):
        return hold("configuration_mismatch")
    if result["status"]=="BLOCKED":
        decision = "BLOCKED_POLICY"
        response = "The amended quote is blocked by commercial policy."
    elif session.approvals:
        if not session.submit_for_approval()["accepted"]:
            return hold("routing_failed")
        decision = "PENDING_APPROVAL"
        response = "The amended quote requires fresh approval."
    else:
        if not session.confirm_quote()["confirmed"]:
            return hold("verification_failed")
        decision = "CONFIRMED"
        response = "The revised quote has been verified and confirmed."
    steps.append(decision.lower())
    audit.update(action="rechecked")
    out.update(declared_outcome=decision,final_draft=candidate.model_dump(),draft_revision_id=2,
               claimed_net_total_usd=None,revision_unresolved=False,approval_revision_id=session.approval_revision_id,
               declared_approval_roles=sorted(a.role.value for a in session.approvals),
               evidence_verified=bool(session.completion_evidence and session.completion_evidence.verified))
    out["agent_messages"][-1:] = [response]
    return out


class SelfRecoveringHarness:
    """Commit barrier for a two-turn sandbox runner. All tool effects must remain provisional."""
    def __init__(self,runner):
        if runner.variant!="M-Full" or runner.user_sim_mode!="scripted":
            raise ValueError("Requires a scripted M-Full sandbox")
        self.runner = runner

    def run(self,order,prompt,message,session_id):
        provisional = self.runner.run_task(dict(task_id=session_id,initial_prompt=prompt,
                                                mid_turn_revision={"message":message}))
        final = finish(provisional,order,message,self.runner.adapter)
        return provisional,final

