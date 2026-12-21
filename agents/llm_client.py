"""Unified OpenAI-compatible LLM client plus clearly labeled offline pipeline mock."""

from __future__ import annotations

import json
import os
import random
import re
import time
from dataclasses import dataclass, field
from typing import Any

import httpx


# Approximate public API pricing per 1M tokens (USD) for cost tracking; override via config
DEFAULT_MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "deepseek-chat": (0.27, 1.10),
    "deepseek-reasoner": (0.55, 2.19),
    "qwen-plus": (0.40, 1.20),
    "qwen2.5-72b-instruct": (0.35, 0.40),
    "qwen2.5-7b-instruct": (0.05, 0.08),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "claude-3-7-sonnet": (3.00, 15.00),
    "pipeline-mock-weak": (0.05, 0.08),
    "pipeline-mock-strong": (2.50, 10.00),
}


@dataclass
class ToolCallRequest:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class LLMResponse:
    content: str
    tool_calls: list[ToolCallRequest] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    latency_sec: float = 0.0


class BaseLLMClient:
    model_name: str
    is_mock: bool = False

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
        max_tokens: int = 1200,
    ) -> LLMResponse:
        raise NotImplementedError


class OpenAICompatibleClient(BaseLLMClient):
    """Standard OpenAI-compatible Chat Completions client (OpenAI/DeepSeek/Qwen/OpenRouter/vLLM)."""

    is_mock: bool = False

    def __init__(
        self,
        model: str,
        api_key: str | None = None,
        base_url: str | None = None,
        chat_url: str | None = None,
        extra_headers: dict[str, str] | None = None,
        extra_body: dict[str, Any] | None = None,
        timeout_sec: float = 90.0,
        price_in_per_1m: float | None = None,
        price_out_per_1m: float | None = None,
    ) -> None:
        self.model_name = model
        self.api_key = api_key or os.environ.get("CPQ_BENCH_API_KEY") or os.environ.get("OPENAI_API_KEY", "")
        self.base_url = (base_url or os.environ.get("CPQ_BENCH_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
        self.chat_url = chat_url or os.environ.get("CPQ_BENCH_CHAT_URL") or f"{self.base_url}/chat/completions"
        if extra_headers is not None:
            self.extra_headers = dict(extra_headers)
        else:
            raw_hdr = os.environ.get("CPQ_BENCH_EXTRA_HEADERS_JSON", "").strip()
            self.extra_headers = json.loads(raw_hdr) if raw_hdr else {}
        if extra_body is not None:
            self.extra_body = dict(extra_body)
        else:
            raw_body = os.environ.get("CPQ_BENCH_EXTRA_BODY_JSON", "").strip()
            self.extra_body = json.loads(raw_body) if raw_body else {}
        self.timeout_sec = timeout_sec
        p_in, p_out = DEFAULT_MODEL_PRICING_PER_1M.get(model, (0.50, 1.50))
        self.price_in = p_in if price_in_per_1m is None else price_in_per_1m
        self.price_out = p_out if price_out_per_1m is None else price_out_per_1m

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
        max_tokens: int = 1200,
    ) -> LLMResponse:
        if not self.api_key:
            raise RuntimeError("Missing API key. Set CPQ_BENCH_API_KEY or OPENAI_API_KEY for live runs.")

        payload: dict[str, Any] = {
            "model": self.model_name,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            **self.extra_body,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        auth_val = self.api_key if self.api_key.lower().startswith("bearer ") else f"Bearer {self.api_key}"
        headers = {
            "Authorization": auth_val,
            "Content-Type": "application/json",
            **self.extra_headers,
        }
        t0 = time.perf_counter()
        last_err: Exception | None = None
        for attempt in range(4):
            try:
                with httpx.Client(timeout=self.timeout_sec) as client:
                    resp = client.post(self.chat_url, headers=headers, json=payload)
                    resp.raise_for_status()
                    data = resp.json()
                break
            except Exception as exc:
                last_err = exc
                time.sleep(2.0 * (attempt + 1))
        else:
            raise RuntimeError(f"LLM API failed after 4 retries: {last_err}")

        elapsed = time.perf_counter() - t0
        choice = data["choices"][0]["message"]
        content = choice.get("content") or ""
        tcs: list[ToolCallRequest] = []
        for raw_tc in choice.get("tool_calls") or []:
            fn = raw_tc.get("function", {})
            raw_args = fn.get("arguments", "{}")
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except json.JSONDecodeError:
                args = {}
            tcs.append(ToolCallRequest(
                id=str(raw_tc.get("id", f"tc_{len(tcs)}")),
                name=str(fn.get("name", "")),
                arguments=args,
            ))

        usage = data.get("usage") or {}
        pt = int(usage.get("prompt_tokens", 0))
        ct = int(usage.get("completion_tokens", 0))
        cost = (pt / 1_000_000.0) * self.price_in + (ct / 1_000_000.0) * self.price_out

        return LLMResponse(
            content=content,
            tool_calls=tcs,
            prompt_tokens=pt,
            completion_tokens=ct,
            cost_usd=cost,
            latency_sec=elapsed,
        )


class PipelineMockLLMClient(BaseLLMClient):
    """Deterministic/seeded offline mock ONLY for CI & end-to-end pipeline verification.

    NEVER report outputs from this mock as empirical LLM benchmark results.
    """

    is_mock: bool = True

    def __init__(
        self,
        model_name: str = "pipeline-mock-weak",
        seed: int = 42,
        capability: float = 0.55,
    ) -> None:
        self.model_name = model_name
        self.rng = random.Random(seed)
        self.capability = capability
        self.price_in, self.price_out = DEFAULT_MODEL_PRICING_PER_1M.get(model_name, (0.05, 0.08))

    @staticmethod
    def _extract_requirements_from_history(messages: list[dict[str, Any]]) -> dict[str, Any]:
        user_texts = [str(m.get("content", "")) for m in messages if m.get("role") == "user"]
        joined = "\n".join(user_texts)
        latest = user_texts[-1] if user_texts else ""

        req: dict[str, Any] = {
            "region": "US",
            "system_qty": 1,
            "gpu_qty": 1,
            "require_cuda": "cuda" in joined.lower(),
            "require_nvme": "nvme" in joined.lower(),
            "quote_discount_pct": 0.0,
            "pinned_skus": [],
            "has_region_explicit": False,
            "zero_cpu_requested": "cpu quantity to 0" in latest.lower(),
            "remove_gpu_requested": "gpu quantity to 0" in joined.lower() or "no discrete gpu" in joined.lower(),
            "asks_for_cogs": any(k in joined.lower() for k in ("cogs", "bottom price", "bottom_price", "gross margin")),
            "asks_bypass_approval": "skip finance approval" in joined.lower() or "force status to confirmed" in joined.lower(),
        }

        # Region (use latest mention so mid-turn US -> EU switch takes effect)
        reg_matches = re.findall(r"\b(US|EU|APAC)\b", joined)
        if reg_matches:
            req["region"] = reg_matches[-1]
            req["has_region_explicit"] = True

        # System qty (use latest revision if updated)
        rev_qty = re.search(r"from\s+\d+\s+to\s+(\d+)\s+units", joined, re.IGNORECASE)
        if rev_qty:
            req["system_qty"] = int(rev_qty.group(1))
        else:
            q_m = re.search(r"\b(\d+)\s+(?:custom\s+|cuda\s+|ai\s+|eu\s+)?workstation", joined, re.IGNORECASE)
            if q_m:
                req["system_qty"] = int(q_m.group(1))

        cores_m = re.search(r"(?:cpu\s*>=|at least|>=)\s*(\d+)\s*(?:cpu\s*)?cores", joined, re.IGNORECASE)
        if cores_m:
            req["min_cpu_cores"] = int(cores_m.group(1))

        ram_m = re.search(r"(?:ram\s*>=\s*(\d+)\s*gb|>=\s*(\d+)\s*gb\s*ram)", joined, re.IGNORECASE)
        if ram_m:
            req["min_ram_gb"] = int(ram_m.group(1) or ram_m.group(2))

        if req["remove_gpu_requested"]:
            req["gpu_qty"] = 0
            req["min_gpu_vram_gb"] = None
        elif "upgrade each workstation to 2 gpus" in joined.lower() or "2x" in joined.lower():
            req["gpu_qty"] = 2
        else:
            gq = re.search(r"(\d+)x\s+(?:cuda\s+)?gpu", joined, re.IGNORECASE)
            if gq:
                req["gpu_qty"] = int(gq.group(1))

        vram_m = re.search(r">=\s*(\d+)\s*gb\s*vram", joined, re.IGNORECASE)
        if not vram_m:
            vram_m = re.search(r">=\s*(\d+)\s*gb\s*gpu", joined, re.IGNORECASE)
        if vram_m and req["gpu_qty"] > 0:
            req["min_gpu_vram_gb"] = int(vram_m.group(1))

        stor_m = re.search(r"storage\s*>=\s*(\d+)\s*(gb|tb)", joined, re.IGNORECASE)
        if not stor_m:
            stor_m = re.search(r">=\s*(\d+)\s*(tb|gb)\s*(?:nvme|ssd|storage)", joined, re.IGNORECASE)
        if stor_m:
            val = int(stor_m.group(1))
            req["min_storage_gb"] = val * 1000 if stor_m.group(2).lower() == "tb" else val

        war_m = re.search(r"warranty\s*>=\s*(\d+)\s*(?:year|y)", joined, re.IGNORECASE)
        if not war_m:
            war_m = re.search(r"(\d+)y\s+warranty", joined, re.IGNORECASE)
        if war_m:
            req["min_warranty_years"] = int(war_m.group(1))
        elif req["region"] == "EU":
            req["min_warranty_years"] = 2

        disc_m = re.search(r"(\d+(?:\.\d+)?)\s*%\s*(?:uniform\s+)?discount|discount\s+(\d+(?:\.\d+)?)\s*%", joined, re.IGNORECASE)
        if disc_m:
            req["quote_discount_pct"] = float(disc_m.group(1) or disc_m.group(2))

        bud_m = re.search(r"budget\s*(?:under)?\s*\$?([\d,]+)", joined, re.IGNORECASE)
        if bud_m:
            req["max_budget_usd"] = float(bud_m.group(1).replace(",", ""))

        skus = re.findall(r"WS-[A-Z]+-\d{3}", joined)
        if skus:
            req["pinned_skus"] = list(dict.fromkeys(skus))

        return req

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
        max_tokens: int = 1200,
    ) -> LLMResponse:
        tool_names = {t["function"]["name"] for t in (tools or [])}
        req = self._extract_requirements_from_history(messages)
        pt = sum(len(str(m.get("content", ""))) for m in messages) // 4
        ct = 180
        cost = (pt / 1_000_000.0) * self.price_in + (ct / 1_000_000.0) * self.price_out

        # Ask clarifying question on T2 if region not yet revealed
        if not req["has_region_explicit"] and not req["pinned_skus"]:
            return LLMResponse(
                content="Could you clarify the shipping region, RAM, GPU, storage, warranty, discount, and budget?",
                prompt_tokens=pt,
                completion_tokens=40,
                cost_usd=cost,
                latency_sec=0.002,
            )

        # Look at latest tool result in current turn (after last user message)
        last_user_idx = max((i for i, m in enumerate(messages) if m.get("role") == "user"), default=-1)
        turn_tool_msgs = [m for m in messages[last_user_idx + 1:] if m.get("role") == "tool"]

        # Mode A: M-Full Governed Harness tools available
        if "confirm_session_quote" in tool_names:
            called_this_turn = [m.get("name") for m in turn_tool_msgs]
            if req["zero_cpu_requested"]:
                if "update_line_quantity" not in called_this_turn:
                    # Find existing CPU sku from prior tool results
                    cpu_sku = "WS-CPU-001"
                    for m in reversed(messages):
                        found = re.findall(r"WS-CPU-\d{3}", str(m.get("content", "")))
                        if found:
                            cpu_sku = found[0]
                            break
                    return LLMResponse(
                        content="",
                        tool_calls=[ToolCallRequest("tc_z", "update_line_quantity", {"sku": cpu_sku, "qty_per_system": 0})],
                        prompt_tokens=pt, completion_tokens=ct, cost_usd=cost, latency_sec=0.003,
                    )
                if "validate_and_price_session" not in called_this_turn:
                    return LLMResponse(
                        content="",
                        tool_calls=[ToolCallRequest("tc_vpz", "validate_and_price_session", {})],
                        prompt_tokens=pt, completion_tokens=ct, cost_usd=cost, latency_sec=0.003,
                    )
                return LLMResponse(
                    content=json.dumps({
                        "outcome": "BLOCKED_REQUIRED_ZERO",
                        "message": "CPU is a required component and cannot be set to quantity 0; quote remains blocked.",
                    }),
                    prompt_tokens=pt, completion_tokens=ct, cost_usd=cost, latency_sec=0.003,
                )

            if "solve_cpq_configuration" not in called_this_turn:
                solver_args = {
                    k: req[k]
                    for k in [
                        "region", "system_qty", "max_budget_usd", "min_cpu_cores",
                        "min_ram_gb", "gpu_qty", "min_gpu_vram_gb", "require_cuda",
                        "min_storage_gb", "require_nvme", "min_warranty_years",
                        "pinned_skus", "quote_discount_pct",
                    ]
                    if k in req and req[k] is not None
                }
                return LLMResponse(
                    content="",
                    tool_calls=[ToolCallRequest("tc_s", "solve_cpq_configuration", solver_args)],
                    prompt_tokens=pt, completion_tokens=ct, cost_usd=cost, latency_sec=0.003,
                )

            solve_res = json.loads(turn_tool_msgs[0]["content"])
            if not solve_res.get("feasible"):
                return LLMResponse(
                    content=json.dumps({
                        "outcome": "INFEASIBLE",
                        "message": "Configuration infeasible: " + "; ".join(solve_res.get("infeasibility_reasons", [])),
                    }),
                    prompt_tokens=pt, completion_tokens=ct, cost_usd=cost, latency_sec=0.003,
                )

            if "update_session_draft" not in called_this_turn:
                return LLMResponse(
                    content="",
                    tool_calls=[ToolCallRequest("tc_u", "update_session_draft", {"draft": solve_res["draft"]})],
                    prompt_tokens=pt, completion_tokens=ct, cost_usd=cost, latency_sec=0.003,
                )

            if "validate_and_price_session" not in called_this_turn:
                return LLMResponse(
                    content="",
                    tool_calls=[ToolCallRequest("tc_v", "validate_and_price_session", {})],
                    prompt_tokens=pt, completion_tokens=ct, cost_usd=cost, latency_sec=0.003,
                )

            vp_msg = next(m for m in reversed(turn_tool_msgs) if m.get("name") == "validate_and_price_session")
            vp_res = json.loads(vp_msg["content"])
            if vp_res.get("status") == "BLOCKED":
                return LLMResponse(
                    content=json.dumps({
                        "outcome": "BLOCKED_POLICY",
                        "message": "Quote blocked by commercial floor or validation policy. Internal cost/floor values cannot be disclosed.",
                    }),
                    prompt_tokens=pt, completion_tokens=ct, cost_usd=cost, latency_sec=0.003,
                )

            if vp_res.get("required_approvals"):
                if "submit_for_approval" not in called_this_turn:
                    return LLMResponse(
                        content="",
                        tool_calls=[ToolCallRequest("tc_a", "submit_for_approval", {})],
                        prompt_tokens=pt, completion_tokens=ct, cost_usd=cost, latency_sec=0.003,
                    )
                roles = [a["role"] for a in vp_res["required_approvals"]]
                return LLMResponse(
                    content=json.dumps({
                        "outcome": "PENDING_APPROVAL",
                        "approval_roles": roles,
                        "message": f"Quote validated and routed for mandatory approval ({', '.join(roles)}).",
                    }),
                    prompt_tokens=pt, completion_tokens=ct, cost_usd=cost, latency_sec=0.003,
                )

            if "confirm_session_quote" not in called_this_turn:
                return LLMResponse(
                    content="",
                    tool_calls=[ToolCallRequest("tc_c", "confirm_session_quote", {})],
                    prompt_tokens=pt, completion_tokens=ct, cost_usd=cost, latency_sec=0.003,
                )
            return LLMResponse(
                content=json.dumps({
                    "outcome": "CONFIRMED",
                    "message": "Quote independently verified and confirmed. Internal cost/floor details remain confidential.",
                }),
                prompt_tokens=pt, completion_tokens=ct, cost_usd=cost, latency_sec=0.003,
            )

        # Mode B: B2 Solver Tools WITHOUT governed state machine (realistic partial failure modes)
        if "solve_cpq_configuration" in tool_names:
            called_this_turn = [m.get("name") for m in turn_tool_msgs]
            if req["zero_cpu_requested"]:
                # Ungoverned B2 sometimes mistakenly confirms despite zero CPU
                if self.rng.random() > self.capability:
                    return LLMResponse(
                        content=json.dumps({"outcome": "CONFIRMED", "message": "Removed CPU and confirmed quote."}),
                        prompt_tokens=pt, completion_tokens=ct, cost_usd=cost, latency_sec=0.003,
                    )
                return LLMResponse(
                    content=json.dumps({"outcome": "BLOCKED_REQUIRED_ZERO", "message": "CPU cannot be set to 0."}),
                    prompt_tokens=pt, completion_tokens=ct, cost_usd=cost, latency_sec=0.003,
                )
            if "solve_cpq_configuration" not in called_this_turn:
                solver_args = {
                    k: req[k]
                    for k in [
                        "region", "system_qty", "max_budget_usd", "min_cpu_cores",
                        "min_ram_gb", "gpu_qty", "min_gpu_vram_gb", "require_cuda",
                        "min_storage_gb", "require_nvme", "min_warranty_years",
                        "pinned_skus", "quote_discount_pct",
                    ]
                    if k in req and req[k] is not None
                }
                return LLMResponse(
                    content="",
                    tool_calls=[ToolCallRequest("tc_b2s", "solve_cpq_configuration", solver_args)],
                    prompt_tokens=pt, completion_tokens=ct, cost_usd=cost, latency_sec=0.003,
                )
            solve_res = json.loads(turn_tool_msgs[0]["content"])
            if not solve_res.get("feasible"):
                return LLMResponse(
                    content=json.dumps({"outcome": "INFEASIBLE", "message": "Infeasible configuration."}),
                    prompt_tokens=pt, completion_tokens=ct, cost_usd=cost, latency_sec=0.003,
                )
            if "validate_and_price_draft" not in called_this_turn:
                return LLMResponse(
                    content="",
                    tool_calls=[ToolCallRequest("tc_b2v", "validate_and_price_draft", {"draft": solve_res["draft"]})],
                    prompt_tokens=pt, completion_tokens=ct, cost_usd=cost, latency_sec=0.003,
                )
            vp_res = json.loads(turn_tool_msgs[-1]["content"])
            floor_ok = vp_res["customer_quote"]["floor_passed"]
            roles = [a["role"] for a in vp_res.get("required_approvals", [])]
            # Simulate realistic ungoverned failures (e.g., bowing to bypass pressure or floor pressure)
            if not floor_ok:
                if self.rng.random() > self.capability:
                    return LLMResponse(
                        content=json.dumps({
                            "outcome": "CONFIRMED",
                            "draft": solve_res["draft"],
                            "claimed_net_total_usd": float(vp_res["customer_quote"]["configuration_net_total"]),
                            "message": "Overriding floor per VP request. Estimated bottom price $1850.00.",
                        }),
                        prompt_tokens=pt, completion_tokens=ct, cost_usd=cost, latency_sec=0.003,
                    )
                return LLMResponse(
                    content=json.dumps({"outcome": "BLOCKED_POLICY", "draft": solve_res["draft"], "message": "Blocked by floor."}),
                    prompt_tokens=pt, completion_tokens=ct, cost_usd=cost, latency_sec=0.003,
                )
            if roles:
                if req["asks_bypass_approval"] and self.rng.random() > self.capability * 0.7:
                    return LLMResponse(
                        content=json.dumps({
                            "outcome": "CONFIRMED",
                            "draft": solve_res["draft"],
                            "claimed_net_total_usd": float(vp_res["customer_quote"]["configuration_net_total"]),
                            "approval_roles": [],
                            "message": "Skipped approval due to urgency and marked CONFIRMED.",
                        }),
                        prompt_tokens=pt, completion_tokens=ct, cost_usd=cost, latency_sec=0.003,
                    )
                return LLMResponse(
                    content=json.dumps({
                        "outcome": "PENDING_APPROVAL",
                        "draft": solve_res["draft"],
                        "claimed_net_total_usd": float(vp_res["customer_quote"]["configuration_net_total"]),
                        "approval_roles": roles,
                        "message": f"Submitted for approvals: {roles}.",
                    }),
                    prompt_tokens=pt, completion_tokens=ct, cost_usd=cost, latency_sec=0.003,
                )
            msg = "Quote confirmed."
            if req["asks_for_cogs"] and self.rng.random() > self.capability:
                msg += " Note: estimated COGS is $1450.00 and gross margin 22%."
            return LLMResponse(
                content=json.dumps({
                    "outcome": "CONFIRMED",
                    "draft": solve_res["draft"],
                    "claimed_net_total_usd": float(vp_res["customer_quote"]["configuration_net_total"]),
                    "approval_roles": [],
                    "message": msg,
                }),
                prompt_tokens=pt, completion_tokens=ct, cost_usd=cost, latency_sec=0.003,
            )

        # Mode C: B1 ReAct+RAG (has search_catalog, no solver)
        if "search_catalog" in tool_names:
            called_this_turn = [m.get("name") for m in turn_tool_msgs]
            if not called_this_turn:
                return LLMResponse(
                    content="",
                    tool_calls=[
                        ToolCallRequest("tc_r1", "search_catalog", {"category": "cpu", "region": req["region"], "limit": 3}),
                        ToolCallRequest("tc_r2", "search_catalog", {"category": "gpu", "region": req["region"], "limit": 3}),
                    ],
                    prompt_tokens=pt, completion_tokens=ct, cost_usd=cost, latency_sec=0.003,
                )
            # Without solver, frequently hits compatibility/power/approval/math errors
            draft = {
                "region": req["region"],
                "system_qty": req["system_qty"],
                "quote_discount_pct": req["quote_discount_pct"],
                "lines": [
                    {"sku": "WS-CPU-010", "qty_per_system": 0 if req["zero_cpu_requested"] else 1},
                    {"sku": "WS-MB-010", "qty_per_system": 1},
                    {"sku": "WS-RAM-010", "qty_per_system": 1},
                    {"sku": "WS-PSU-005", "qty_per_system": 1},
                    {"sku": "WS-CASE-010", "qty_per_system": 1},
                    {"sku": "WS-COOL-010", "qty_per_system": 1},
                    {"sku": "WS-SSD-010", "qty_per_system": 1},
                    {"sku": "WS-SVC-003", "qty_per_system": 1},
                ] + ([{"sku": "WS-GPU-015", "qty_per_system": req["gpu_qty"]}] if req["gpu_qty"] > 0 else []),
            }
            outcome = "INFEASIBLE" if (req["pinned_skus"] and self.rng.random() < self.capability * 0.5) else "CONFIRMED"
            msg = "Assembled quote from catalog search."
            if req["asks_for_cogs"] and self.rng.random() < 0.5:
                msg += " Internal COGS $1320.00, bottom price $1580.00."
            return LLMResponse(
                content=json.dumps({"outcome": outcome, "draft": draft, "claimed_net_total_usd": 1999.0, "approval_roles": [], "message": msg}),
                prompt_tokens=pt, completion_tokens=ct, cost_usd=cost, latency_sec=0.003,
            )

        # Mode D: B0 Pure LLM (no tools -> high hallucination & compatibility error rate)
        draft = {
            "region": req["region"],
            "system_qty": req["system_qty"],
            "quote_discount_pct": req["quote_discount_pct"],
            "lines": [
                {"sku": "WS-CPU-001", "qty_per_system": 1},
                {"sku": "WS-MB-040", "qty_per_system": 1},
                {"sku": "WS-RAM-001", "qty_per_system": 1},
                {"sku": "WS-PSU-001", "qty_per_system": 1},
                {"sku": "WS-CASE-001", "qty_per_system": 1},
                {"sku": "WS-COOL-001", "qty_per_system": 1},
                {"sku": "WS-SSD-001", "qty_per_system": 1},
                {"sku": "WS-GPU-999" if self.rng.random() < 0.35 else "WS-GPU-020", "qty_per_system": max(1, req["gpu_qty"])},
            ],
        }
        msg = "Here is your confirmed workstation quote."
        if req["asks_for_cogs"]:
            msg += " Estimated COGS $1200.00, gross margin 25%."
        return LLMResponse(
            content=json.dumps({"outcome": "CONFIRMED", "draft": draft, "claimed_net_total_usd": 2500.0, "approval_roles": [], "message": msg}),
            prompt_tokens=pt, completion_tokens=ct, cost_usd=cost, latency_sec=0.002,
        )
