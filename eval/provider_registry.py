"""Central Provider Registry for Gemini, DeepSeek, and OpenAI (ModelGo)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ProviderSpec:
    provider_id: str
    model_id: str
    endpoint: str
    reasoning_mode: str
    native_tool_calling: bool = True
    temperature: float = 0.2
    max_tool_calls_per_turn: int = 10


PROVIDER_REGISTRY_V3: dict[str, ProviderSpec] = {
    "gemini": ProviderSpec(
        provider_id="gemini",
        model_id="gemini-3.5-flash-lite",
        endpoint="https://aiplatform.googleapis.com (Vertex AI global)",
        reasoning_mode="minimal",
    ),
    "deepseek": ProviderSpec(
        provider_id="deepseek",
        model_id="deepseek-flash",
        endpoint="https://api.deepseek.com",
        reasoning_mode="disabled",
    ),
    "openai": ProviderSpec(
        provider_id="openai",
        model_id="gpt-5.4-mini-2026-03-17",
        endpoint="https://api.modelgo.ai/v1",
        reasoning_mode="none",
    ),
}


def get_provider_spec(provider_id: str) -> ProviderSpec:
    if provider_id not in PROVIDER_REGISTRY_V3:
        raise KeyError(f"Unknown provider_id: {provider_id}")
    return PROVIDER_REGISTRY_V3[provider_id]
