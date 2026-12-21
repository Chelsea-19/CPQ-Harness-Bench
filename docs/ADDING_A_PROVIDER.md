# Adding a Model Provider

Implement `BaseLLMClient` (`agents/llm_client.py`):
1. Subclass `BaseLLMClient` and implement `chat(messages, tools=None, temperature=0.2, max_tokens=1200) -> LLMResponse`.
2. Integrate `BudgetManager` (`eval/budget_manager.py`) for pre-request reservations and post-response settlements.
3. Preserve malformed tool arguments or non-standard finish reasons as errors (`ok=False`) rather than retrying silently.
4. Document any schema or thinking-mode differences in `protocol/provider_differences.md`.
