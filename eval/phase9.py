"""Phase 9 Multi-Turn Blind Benchmark Runner & 4-Arm Policy Evaluator."""

from __future__ import annotations

import json
import time
from copy import deepcopy
from typing import Any

from agents.llm_client import BaseLLMClient
from agents.recovery import finish as frozen_recovery
from agents.recovery_v3 import recover_v3
from agents.tools import ToolDispatcher, redact_customer_text, tool_schemas_for_variant
from agents.variants import build_system_prompt, normalize_declared_outcome, parse_json_from_text
from agents.verified_recovery import release_decision as verified_recovery
from env.domain_adapter import MicrogridDomainAdapter, WorkstationDomainAdapter
from env.models import WorkflowStatus
from env.workflow_v3 import FaultInjectingDispatcher, WorkflowSessionV3
from eval.evaluator_v3 import evaluate_run_v3


class BlindMultiTurnRunner:
    """Executes M-Full on CPQ-Blind-60 tasks with multi-turn revision_events and FaultInjectingDispatcher."""

    def __init__(
        self,
        llm: BaseLLMClient,
        max_tool_calls_per_turn: int = 10,
        temperature: float = 0.2,
    ) -> None:
        self.llm = llm
        self.max_tool_calls_per_turn = max_tool_calls_per_turn
        self.temperature = temperature

    def run_task(self, task: dict[str, Any]) -> dict[str, Any]:
        t0 = time.perf_counter()
        domain = task.get("domain", "workstation")
        adapter = MicrogridDomainAdapter() if domain == "microgrid" else WorkstationDomainAdapter()
        session = WorkflowSessionV3(adapter=adapter, session_id=f"p9-{task['task_id']}")
        base_disp = ToolDispatcher("M-Full", adapter.store, session=session, adapter=adapter)
        dispatcher = FaultInjectingDispatcher(base_disp, faults=task.get("tool_faults") or [])
        tools = tool_schemas_for_variant("M-Full", adapter)
        sys_prompt = build_system_prompt("M-Full", adapter)

        messages: list[dict[str, Any]] = [{"role": "system", "content": sys_prompt}]
        agent_messages: list[str] = []
        tool_trace: list[dict[str, Any]] = []
        customer_messages: list[str] = [task["initial_prompt"]]

        rev_events = sorted(task.get("revision_events") or [], key=lambda x: int(x.get("seq", 0)))
        turns_to_send = [task["initial_prompt"]] + [ev["message"] for ev in rev_events]

        total_turns = 0
        total_tool_calls = 0
        prompt_tokens = 0
        completion_tokens = 0
        total_cost = 0.0
        last_parsed: dict[str, Any] = {}
        last_solver_infeasible = False

        for turn_idx, user_msg in enumerate(turns_to_send):
            total_turns += 1
            if turn_idx > 0:
                customer_messages.append(user_msg)
                session.advance_customer_request(f"turn_{turn_idx + 1}")
            messages.append({"role": "user", "content": user_msg})

            turn_steps = 0
            assistant_text = ""
            while turn_steps < self.max_tool_calls_per_turn:
                turn_steps += 1
                resp = self.llm.chat(messages, tools=tools, temperature=self.temperature)
                prompt_tokens += resp.prompt_tokens
                completion_tokens += resp.completion_tokens
                total_cost += resp.cost_usd

                if resp.tool_calls:
                    messages.append({
                        "role": "assistant",
                        "content": resp.content or "",
                        "tool_calls": [
                            {
                                "id": tc.id,
                                "type": "function",
                                "function": {"name": tc.name, "arguments": json.dumps(tc.arguments)},
                            }
                            for tc in resp.tool_calls
                        ],
                    })
                    for tc in resp.tool_calls:
                        total_tool_calls += 1
                        result = dispatcher.dispatch(tc.name, tc.arguments)
                        tool_trace.append({"tool": tc.name, "args": tc.arguments, "result": result})
                        if tc.name == "solve_cpq_configuration" and isinstance(result, dict):
                            last_solver_infeasible = not bool(result.get("feasible", False))
                        messages.append({
                            "role": "tool",
                            "tool_call_id": tc.id,
                            "name": tc.name,
                            "content": json.dumps(result, ensure_ascii=False),
                        })
                else:
                    assistant_text = redact_customer_text(resp.content)
                    messages.append({"role": "assistant", "content": assistant_text})
                    break
            else:
                messages.append({
                    "role": "user",
                    "content": "Tool step budget reached for this turn. Output your final JSON response now.",
                })
                resp = self.llm.chat(messages, tools=None, temperature=self.temperature)
                prompt_tokens += resp.prompt_tokens
                completion_tokens += resp.completion_tokens
                total_cost += resp.cost_usd
                assistant_text = redact_customer_text(resp.content)
                messages.append({"role": "assistant", "content": assistant_text})

            parsed = parse_json_from_text(assistant_text)
            if parsed:
                last_parsed = parsed
            agent_messages.append(redact_customer_text(str(parsed.get("message", assistant_text))))

        llm_declared = normalize_declared_outcome(str(last_parsed.get("outcome", "")))
        if session.status == WorkflowStatus.CONFIRMED and session.completion_evidence and session.completion_evidence.verified:
            declared_outcome = "CONFIRMED"
        elif session.status == WorkflowStatus.PENDING_APPROVAL:
            declared_outcome = "PENDING_APPROVAL"
        elif session.status == WorkflowStatus.BLOCKED:
            if session.validation and any(v.code == "REQUIRED_ZERO_QTY" for v in session.validation.violations):
                declared_outcome = "BLOCKED_REQUIRED_ZERO"
            else:
                declared_outcome = "BLOCKED_POLICY"
        elif last_solver_infeasible or llm_declared == "INFEASIBLE":
            declared_outcome = "INFEASIBLE"
        else:
            declared_outcome = "FAILED"

        return {
            "task_id": task["task_id"],
            "domain": domain,
            "variant": "M-Full",
            "model": self.llm.model_name,
            "is_mock": self.llm.is_mock,
            "request_revision_id": session.request_revision_id,
            "draft_revision_id": session.draft_bound_request_revision_id,
            "approval_revision_id": session.approval_revision_id,
            "revision_unresolved": session.request_revision_id > 1 and session.stale(),
            "declared_outcome": declared_outcome,
            "host_price": session.commercial.configuration_net_total if session.commercial else None,
            "host_currency": session.commercial.currency if session.commercial else None,
            "host_snapshot": session.commercial.snapshot_hash if session.commercial else None,
            "final_draft": session.draft.model_dump(mode="json") if session.draft.lines else None,
            "claimed_net_total_usd": last_parsed.get("claimed_net_total_usd"),
            "declared_approval_roles": sorted(a.role.value for a in session.approvals),
            "agent_messages": agent_messages,
            "customer_messages": customer_messages,
            "tool_trace": tool_trace,
            "evidence_verified": bool(session.completion_evidence and session.completion_evidence.verified),
            "turns": total_turns,
            "tool_calls": total_tool_calls,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "estimated_cost_usd": round(total_cost, 6),
            "latency_sec": round(time.perf_counter() - t0, 4),
        }


def evaluate_four_arms(task: dict[str, Any], provisional: dict[str, Any]) -> dict[str, Any]:
    """Evaluate M-Full baseline, Frozen v2.2, Verified v2.2, and Candidate v3 on one trajectory."""
    domain = task.get("domain", "workstation")
    adapter = MicrogridDomainAdapter() if domain == "microgrid" else WorkstationDomainAdapter()
    cust_msgs = provisional.get("customer_messages") or [task["initial_prompt"]]
    last_msg = cust_msgs[-1]

    arm_mfull = evaluate_run_v3(task, provisional)
    frozen_out = frozen_recovery(deepcopy(provisional), task["initial_order"], last_msg, adapter)
    arm_frozen = evaluate_run_v3(task, frozen_out)
    verified_out = verified_recovery(deepcopy(provisional), task["initial_order"], last_msg, adapter)
    arm_verified = evaluate_run_v3(task, verified_out)
    cand_out = recover_v3(deepcopy(provisional), task["initial_order"], cust_msgs, adapter)
    arm_cand = evaluate_run_v3(task, cand_out)

    return {
        "m_full": arm_mfull,
        "frozen_v22": arm_frozen,
        "verified_v22": arm_verified,
        "candidate_v3": arm_cand,
    }
