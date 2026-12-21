"""DeepSeek OpenAI-compatible REST adapter with thinking-mode control, cache accounting & budget safety."""

from __future__ import annotations

import json
import os
import time
from typing import Any, Literal

import requests

from agents.llm_client import BaseLLMClient, LLMResponse, ToolCallRequest
from eval.budget_manager import BudgetExhaustedError, BudgetManager, compute_deepseek_cost

DEFAULT_DEEPSEEK_MODEL = "deepseek-flash"
DEFAULT_DEEPSEEK_URL = "https://api.deepseek.com/chat/completions"


class DeepSeekClient(BaseLLMClient):
    """DeepSeek Chat Completions adapter with native tool calling and BudgetManager integration."""

    is_mock: bool = False

    def __init__(
        self,
        budget: BudgetManager,
        episode: str,
        api_key: str | None = None,
        model: str = DEFAULT_DEEPSEEK_MODEL,
        thinking_mode: Literal["disabled", "enabled"] = "disabled",
        url: str = DEFAULT_DEEPSEEK_URL,
        is_essential: bool = True,
        min_interval_sec: float = 0.05,
    ) -> None:
        self.budget = budget
        self.episode = episode
        self._api_key = api_key if api_key is not None else os.environ.get("DEEPSEEK_API_KEY", "")
        self.model_name = model
        self.thinking_mode = thinking_mode
        self.url = url
        self.is_essential = is_essential
        self.min_interval_sec = min_interval_sec
        self.session = requests.Session()
        self.calls: list[dict[str, Any]] = []
        self.model_versions_seen: set[str] = set()

    def __repr__(self) -> str:
        return f"DeepSeekClient(model={self.model_name!r}, thinking={self.thinking_mode!r}, episode={self.episode!r})"

    def build_payload(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
        max_tokens: int = 1200,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model_name,
            "messages": messages,
            "max_tokens": max_tokens,
            "thinking": {"type": self.thinking_mode},
        }
        if self.thinking_mode == "disabled":
            payload["temperature"] = temperature
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        return payload

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
        max_tokens: int = 1200,
    ) -> LLMResponse:
        if not self._api_key:
            raise RuntimeError("Missing DEEPSEEK_API_KEY in memory.")

        start = time.monotonic()
        payload = self.build_payload(messages, tools, temperature, max_tokens)
        est_prompt_tokens = max(128, len(json.dumps(payload, ensure_ascii=False).encode("utf-8")) // 3 + 256)
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

        resp: requests.Response | None = None
        for attempt in range(5):
            if self.min_interval_sec > 0:
                time.sleep(self.min_interval_sec)
            res_id, _ = self.budget.reserve(
                episode=self.episode,
                estimated_prompt_tokens=est_prompt_tokens,
                max_tokens=max_tokens,
                model=self.model_name,
                is_essential=self.is_essential,
            )
            try:
                resp = self.session.post(
                    self.url,
                    headers=headers,
                    json=payload,
                    timeout=(10, 90),
                    allow_redirects=False,
                )
            except requests.RequestException as exc:
                if attempt < 4:
                    time.sleep(min(2 ** attempt, 16))
                    continue
                raise RuntimeError(f"network_{type(exc).__name__}") from None

            if resp.status_code == 200:
                break

            self.budget.release_on_unbilled_error(
                res_id,
                self.episode,
                resp.status_code,
                reason=resp.text[:120] if resp.text else "",
            )
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < 4:
                retry_after = resp.headers.get("Retry-After")
                delay = float(retry_after) if retry_after and retry_after.isdigit() else min(2 ** (attempt + 1), 30)
                time.sleep(delay)
                continue
            if resp.status_code in (401, 402, 403):
                raise RuntimeError(f"auth_or_billing_http_{resp.status_code}")
            raise RuntimeError(f"http_{resp.status_code}")

        assert resp is not None
        data = resp.json()
        model_returned = str(data.get("model") or self.model_name)
        self.model_versions_seen.add(model_returned)

        usage = data.get("usage") or {}
        prompt_tokens = int(usage.get("prompt_tokens", 0))
        cache_hit = int(usage.get("prompt_cache_hit_tokens", 0))
        cache_miss = int(usage.get("prompt_cache_miss_tokens", max(0, prompt_tokens - cache_hit)))
        completion_tokens = int(usage.get("completion_tokens", 0))

        actual_usd, peak_usd = compute_deepseek_cost(
            self.model_name, cache_hit, cache_miss, completion_tokens
        )
        self.budget.settle(
            res_id=res_id,
            episode=self.episode,
            model_requested=self.model_name,
            model_returned=model_returned,
            prompt_cache_hit=cache_hit,
            prompt_cache_miss=cache_miss,
            completion_tokens=completion_tokens,
            actual_usd=actual_usd,
            peak_usd=peak_usd,
            status_code=200,
        )

        call_info = {
            "episode": self.episode,
            "model_requested": self.model_name,
            "model_returned": model_returned,
            "prompt": prompt_tokens,
            "prompt_cache_hit": cache_hit,
            "prompt_cache_miss": cache_miss,
            "generated": completion_tokens,
            "cost": actual_usd,
            "peak_cost": peak_usd,
        }
        self.calls.append(call_info)

        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError("empty_choices")
        choice = choices[0]
        finish_reason = str(choice.get("finish_reason") or "")
        if finish_reason not in ("stop", "tool_calls", ""):
            raise RuntimeError(f"finish_{finish_reason}")

        msg = choice.get("message") or {}
        content = msg.get("content") or ""
        tcs: list[ToolCallRequest] = []
        for idx, raw_tc in enumerate(msg.get("tool_calls") or []):
            fn = raw_tc.get("function") or {}
            raw_args = fn.get("arguments", "{}")
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except (json.JSONDecodeError, TypeError):
                raise RuntimeError("malformed_tool_args") from None
            tcs.append(
                ToolCallRequest(
                    id=str(raw_tc.get("id") or f"tc-{len(self.calls)}-{idx}"),
                    name=str(fn.get("name") or ""),
                    arguments=args,
                )
            )

        return LLMResponse(
            content=content,
            tool_calls=tcs,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cost_usd=actual_usd,
            latency_sec=time.monotonic() - start,
        )
