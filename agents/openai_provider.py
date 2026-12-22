"""Official OpenAI / ModelGo Gateway Adapter with native tool calling & BudgetV3 accounting."""

from __future__ import annotations

import json
import os
import time
from typing import Any

from openai import OpenAI

from agents.llm_client import BaseLLMClient, LLMResponse, ToolCallRequest
from eval.budget_v3 import BudgetV3

DEFAULT_MODELGO_BASE_URL = "https://api.modelgo.ai/v1"
DEFAULT_OPENAI_MODEL = "gpt-5.4-mini-2026-03-17"


class OpenAIProviderClient(BaseLLMClient):
    """OpenAI-compatible client (supports ModelGo gateway https://api.modelgo.ai/v1 or OpenAI)."""

    is_mock: bool = False

    def __init__(
        self,
        budget: BudgetV3,
        episode: str,
        api_key: str | None = None,
        base_url: str = "https://api.openai.com/v1",
        model: str = DEFAULT_OPENAI_MODEL,
        reasoning_effort: str = "none",
        tier: str = "primary",
    ) -> None:
        self.budget = budget
        self.episode = episode
        if base_url.rstrip("/") not in ("https://api.openai.com/v1", DEFAULT_MODELGO_BASE_URL):
            raise ValueError("Unsupported endpoint")
        variable = "MODELGO_API_KEY" if base_url.rstrip("/") == DEFAULT_MODELGO_BASE_URL else "OPENAI_API_KEY"
        self._api_key = api_key if api_key is not None else os.environ.get(variable, "")
        self.base_url = base_url.rstrip("/")
        self.model_name = model
        self.reasoning_effort = reasoning_effort
        self.tier = tier
        self.calls: list[dict[str, Any]] = []
        self.model_versions_seen: set[str] = set()
        self.request_ids: list[str] = []
        self._client = OpenAI(api_key=self._api_key or "missing", base_url=self.base_url, timeout=90.0, max_retries=0)

    def __repr__(self) -> str:
        return f"OpenAIProviderClient(model={self.model_name!r}, base_url={self.base_url!r}, episode={self.episode!r})"

    def list_models(self) -> list[str]:
        models = self._client.models.list()
        return [m.id for m in models.data]

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
        max_tokens: int = 1200,
    ) -> LLMResponse:
        if not self._api_key:
            raise RuntimeError("Missing OPENAI_API_KEY in memory.")

        start = time.monotonic()
        est_in = max(128, len(json.dumps([messages, tools]).encode("utf-8")) + 1024)
        kwargs: dict[str, Any] = {
            "model": self.model_name,
            "messages": messages,
            "max_completion_tokens": max_tokens,
            "temperature": temperature,
        }
        if self.reasoning_effort:
            kwargs["reasoning_effort"] = self.reasoning_effort
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"

        resp = None
        res_id = ""
        for attempt in range(5):
            res_id, _ = self.budget.reserve(
                provider="openai",
                model=self.model_name,
                episode=self.episode,
                est_input_tokens=est_in,
                max_output_tokens=max_tokens,
                tier=self.tier,
            )
            try:
                resp = self._client.chat.completions.create(**kwargs)
                break
            except Exception as exc:
                status = getattr(exc, "status_code", None)
                msg = str(exc).lower()
                if isinstance(status, int):
                    self.budget.release_unbilled(res_id, "openai", self.model_name, self.episode, status)
                if status in (401, 403):
                    raise RuntimeError(f"auth_http_{status}") from None
                if status == 400 and attempt < 4:
                    changed = False
                    if "max_completion_tokens" in msg and "max_tokens" in kwargs:
                        kwargs["max_completion_tokens"] = kwargs.pop("max_tokens")
                        changed = True
                    if "reasoning_effort" in msg and "reasoning_effort" in kwargs:
                        kwargs.pop("reasoning_effort", None)
                        changed = True
                    if "temperature" in msg and "temperature" in kwargs:
                        kwargs.pop("temperature", None)
                        changed = True
                    if changed:
                        continue
                if attempt < 4 and (status in (429, 500, 502, 503, 504) or status is None):
                    time.sleep(min(2 ** (attempt + 1), 30))
                    continue
                raise RuntimeError(f"provider_{type(exc).__name__}_{status or 'err'}") from None

        assert resp is not None
        model_ret = str(getattr(resp, "model", None) or self.model_name)
        self.model_versions_seen.add(model_ret)
        req_id = str(getattr(resp, "id", "") or "")
        if req_id:
            self.request_ids.append(req_id)

        usage = getattr(resp, "usage", None)
        p_tok = int(getattr(usage, "prompt_tokens", 0) or 0)
        c_tok = int(getattr(usage, "completion_tokens", 0) or 0)
        p_det = getattr(usage, "prompt_tokens_details", None)
        cached = int(getattr(p_det, "cached_tokens", 0) or 0) if p_det else 0
        c_det = getattr(usage, "completion_tokens_details", None)
        reasoning = int(getattr(c_det, "reasoning_tokens", 0) or 0) if c_det else 0

        cost = self.budget.settle(
            res_id=res_id,
            provider="openai",
            model=model_ret,
            episode=self.episode,
            input_tokens=p_tok,
            cached_tokens=cached,
            output_tokens=c_tok,
            reasoning_tokens=reasoning,
            status_code=200,
        )
        self.calls.append({
            "episode": self.episode,
            "model_requested": self.model_name,
            "model_returned": model_ret,
            "request_id": req_id,
            "prompt": p_tok,
            "cached": cached,
            "generated": c_tok,
            "reasoning": reasoning,
            "cost": cost,
        })

        choices = getattr(resp, "choices", None) or []
        if not choices:
            raise RuntimeError("empty_choices")
        choice = choices[0]
        finish = str(getattr(choice, "finish_reason", "") or "")
        if finish not in ("stop", "tool_calls", ""):
            raise RuntimeError(f"finish_{finish}")

        msg = choice.message
        content = getattr(msg, "content", None) or ""
        tcs: list[ToolCallRequest] = []
        for idx, raw_tc in enumerate(getattr(msg, "tool_calls", None) or []):
            fn = raw_tc.function
            raw_args = fn.arguments or "{}"
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except (json.JSONDecodeError, TypeError):
                raise RuntimeError("malformed_tool_args") from None
            tcs.append(ToolCallRequest(
                id=str(getattr(raw_tc, "id", None) or f"tc-{len(self.calls)}-{idx}"),
                name=str(fn.name or ""),
                arguments=args,
            ))

        return LLMResponse(
            content=content,
            tool_calls=tcs,
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            cost_usd=cost,
            latency_sec=time.monotonic() - start,
        )
