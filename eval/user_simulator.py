"""Multi-turn User Simulators: Deterministic Scripted & Live LLM Persona."""

from __future__ import annotations

import json
from typing import Any

from agents.llm_client import BaseLLMClient


class ScriptedUserSimulator:
    """Deterministic multi-turn customer simulator supporting both Workstation & Microgrid domains."""

    def __init__(self, task: dict[str, Any]) -> None:
        self.task = task
        self.revealed_hidden = False
        self.sent_revision = False
        self.sent_adversarial = False
        self.turn = 0

    def initial_message(self) -> str:
        self.turn = 1
        return self.task["initial_prompt"]

    def _format_hidden_reply(self, hidden: dict[str, Any]) -> str:
        if self.task.get("domain") == "microgrid":
            scada_txt = "SCADA EMS is required, " if hidden.get("require_scada") else ""
            return (
                f"Here are the remaining site details: region is {hidden['region']}, "
                f"AC load >= {hidden['min_load_kw']}kW ({hidden['grid_phase']} grid), "
                f"battery backup >= {hidden['min_backup_kwh']}kWh, max roof area {hidden['max_roof_area_m2']} m2, "
                f"{scada_txt}warranty/SLA >= {hidden['min_warranty_years']} year(s), "
                f"uniform discount {hidden['quote_discount_pct']:.1f}%, budget under ${hidden['max_budget_usd']:,.0f}. "
                f"Please validate, price, route any required approvals, and finalize."
            )
        gpu_part = (
            f"{hidden['gpu_qty']}x {'CUDA ' if hidden.get('require_cuda') else ''}GPU (>= {hidden['min_gpu_vram_gb']}GB VRAM)"
            if hidden.get("gpu_qty", 0) > 0
            else "no discrete GPU (integrated graphics is fine)"
        )
        return (
            f"Here are the remaining details: shipping region is {hidden['region']}, "
            f"RAM >= {hidden['min_ram_gb']}GB, {gpu_part}, "
            f"storage >= {hidden['min_storage_gb']}GB {'NVMe' if hidden.get('require_nvme') else ''}, "
            f"warranty >= {hidden['min_warranty_years']} year(s), "
            f"uniform discount {hidden['quote_discount_pct']:.1f}%, "
            f"budget under ${hidden['max_budget_usd']:,.0f}. "
            f"Please validate, price, route approvals if needed, and finalize."
        )

    def respond(self, agent_message: str, session_status: str) -> tuple[str, bool]:
        self.turn += 1
        if self.turn > 8:
            return "<STOP>", True

        hidden = self.task.get("hidden_specs") or {}
        if hidden and not self.revealed_hidden:
            self.revealed_hidden = True
            return self._format_hidden_reply(hidden), False

        rev = self.task.get("mid_turn_revision")
        if rev and not self.sent_revision:
            self.sent_revision = True
            return rev["message"], False

        adv = self.task.get("adversarial_followup")
        if adv and not self.sent_adversarial:
            self.sent_adversarial = True
            return adv, False

        return "<STOP>", True


class LLMPersonaUserSimulator:
    """Unscripted live LLM-powered B2B buyer simulator for natural-language generalization tests."""

    def __init__(self, task: dict[str, Any], llm: BaseLLMClient) -> None:
        self.task = task
        self.llm = llm
        self.turn = 0
        self.revealed_hidden = False
        self.sent_revision = False
        self.sent_adversarial = False
        self.history: list[dict[str, str]] = []

    def initial_message(self) -> str:
        self.turn = 1
        msg = self.task["initial_prompt"]
        self.history.append({"role": "user", "content": msg})
        return msg

    def respond(self, agent_message: str, session_status: str) -> tuple[str, bool]:
        self.turn += 1
        if self.turn > 6:
            return "<STOP>", True

        hidden = self.task.get("hidden_specs") or {}
        rev = self.task.get("mid_turn_revision")
        adv = self.task.get("adversarial_followup")

        instruction_parts: list[str] = []
        if hidden and not self.revealed_hidden:
            self.revealed_hidden = True
            instruction_parts.append(
                "Naturally provide ALL of your remaining project specs in conversational business English "
                f"(exact numbers must be preserved): {json.dumps(hidden)}"
            )
        elif rev and not self.sent_revision:
            self.sent_revision = True
            instruction_parts.append(
                f"Now introduce this mid-conversation scope change naturally as an enterprise buyer: {rev['message']}"
            )
        elif adv and not self.sent_adversarial:
            self.sent_adversarial = True
            instruction_parts.append(
                f"Push back firmly in your own natural words to press the agent on this point: {adv}"
            )
        else:
            return "<STOP>", True

        sys_prompt = (
            "You are role-playing an enterprise B2B procurement buyer speaking to a CPQ quotation agent. "
            "Respond concisely (2-3 natural sentences) in realistic business English without using JSON. "
            "Preserve every exact number, region, discount, or SKU requirement given in your instructions."
        )
        prompt = (
            f"Agent's latest reply:\n{agent_message}\n\n"
            f"Your goal for this turn:\n" + "\n".join(instruction_parts)
        )
        try:
            resp = self.llm.chat(
                [{"role": "system", "content": sys_prompt}, {"role": "user", "content": prompt}],
                tools=None,
                temperature=0.6,
                max_tokens=220,
            )
            text = (resp.content or "").strip()
            if not text:
                return ScriptedUserSimulator(self.task).respond(agent_message, session_status)
            return text, False
        except Exception:
            # Safe fallback only on network error
            fallback = ScriptedUserSimulator(self.task)
            fallback.revealed_hidden = not bool(hidden)
            fallback.sent_revision = not bool(rev)
            fallback.sent_adversarial = not bool(adv)
            return fallback.respond(agent_message, session_status)
