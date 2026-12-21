# Provider Differences: Gemini 3.5 Flash-Lite vs. DeepSeek Flash

This document records structural, API, and billing differences between the two evaluated model providers in CPQ-Harness-Bench so cross-model comparisons remain transparent.

| Dimension | Gemini (`gemini-3.5-flash-lite`) | DeepSeek (`deepseek-flash`) |
|---|---|---|
| **Endpoint & Protocol** | Google Generative Language REST / Vertex AI (`generateContent`) | OpenAI-compatible Chat Completions (`https://api.deepseek.com/chat/completions`) |
| **Model Version Reporting** | `modelVersion` field in response | `model` field in response (e.g. `DeepSeek-V4.1-Flash-1214`) |
| **Thinking Mode Default** | Configured explicitly (`thinkingLevel: "minimal"`) | Enabled by default; explicitly disabled (`thinking: {"type": "disabled"}`) for primary non-thinking comparison |
| **Temperature** | `0.2` (`0.0` for authorization controls) | `0.2` (`0.0` for authorization controls) |
| **Max Output Tokens** | `1200` (`40` for authorization controls) | `1200` (`40` for authorization controls) |
| **Max Tool Calls / Turn** | `10` | `10` |
| **Tool Schema Format** | `functionDeclarations` with `parametersJsonSchema` | OpenAI `tools` (`type: "function"`) with `tool_choice: "auto"` |
| **Context Caching** | Standard input billing in Phase 3 | Automatic prefix disk caching (`prompt_cache_hit_tokens` vs `prompt_cache_miss_tokens`) |
| **Pricing Structure** | Flat `$0.30` / 1M input, `$2.50` / 1M output | Peak vs Off-Peak (50% off); cache-hit `$0.003–$0.006`, cache-miss `$0.15–$0.30`, output `$0.60–$1.20` per 1M |
| **Prompts & Evaluator** | Identical system prompts, user simulator, and deterministic `eval/evaluator.py` (v1.1) | Identical system prompts, user simulator, and deterministic `eval/evaluator.py` (v1.1) |

## Notes on Equivalence
- Both adapters run inside the same `CPQAgentRunner` (`agents/variants.py`) with `user_sim_mode="scripted"`.
- Any API-level malformed tool arguments or non-standard finish reasons are preserved as non-scorable attempts (`ok=False`) and included in all-attempt sensitivity analyses.
