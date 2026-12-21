"""Minimal example showing how to add a custom OpenAI-compatible provider adapter."""

from __future__ import annotations

from agents.llm_client import BaseLLMClient, LLMResponse


class CustomProviderExample(BaseLLMClient):
    is_mock = True

    def __init__(self, model_name: str = "custom-model-v1") -> None:
        self.model_name = model_name

    def chat(self, messages, tools=None, temperature: float = 0.2, max_tokens: int = 1200) -> LLMResponse:
        return LLMResponse(
            content='{"outcome": "CONFIRMED", "message": "Example quote confirmed."}',
            tool_calls=[],
            prompt_tokens=100,
            completion_tokens=20,
            cost_usd=0.0,
            latency_sec=0.01,
        )
