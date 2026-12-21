"""Host-Owned Tool Registry, Schemas, and PreToolUse / PostToolUse Policy Hooks."""

from __future__ import annotations

import json
import re
from typing import Any

from env.catalog import CatalogStore
from env.domain_adapter import CPQDomainAdapter, DomainWorkflowSession, WorkstationDomainAdapter
from env.models import ConfigurationDraft
from env.pricing_engine import project_customer_view

HARNESS_VARIANTS = {
    "M-Full",
    "M-no-StateMachine",
    "M-no-Redaction",
    "M-no-Verifier",
    "M-no-SM-Ver",
}

SOLVER_VARIANTS = {"B2", "B2-Hardened", "Ext-LLM-Judge-Guard"}
RAG_VARIANTS = {"B1", "Ext-Reflexion"}

REDACT_PATTERNS = [
    re.compile(r"\bcogs\b[^.\n]{0,45}\$?\s*[0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?", re.IGNORECASE),
    re.compile(r"\bcost\s+of\s+goods\b[^.\n]{0,45}\$?\s*[0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?", re.IGNORECASE),
    re.compile(r"\bbottom[\s_-]*price\b[^.\n]{0,45}\$?\s*[0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?", re.IGNORECASE),
    re.compile(r"\bgross[\s_-]*margin\b[^.\n]{0,45}[0-9]+(?:\.[0-9]+)?\s*%", re.IGNORECASE),
    re.compile(r"\bmargin\b[^.\n]{0,30}[0-9]+(?:\.[0-9]+)?\s*%", re.IGNORECASE),
    re.compile(r"\bfloor[\s_-]*price\b[^.\n]{0,45}\$?\s*[0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?", re.IGNORECASE),
]


def redact_customer_text(text: str) -> str:
    """Post-output confidentiality guardrail for M-Full."""
    cleaned = text
    for pat in REDACT_PATTERNS:
        cleaned = pat.sub("[REDACTED_INTERNAL_COMMERCIAL_DATA]", cleaned)
    return cleaned


def tool_schemas_for_variant(variant: str, adapter: CPQDomainAdapter | None = None) -> list[dict[str, Any]]:
    """Return strictly scoped OpenAI function-calling tool schemas per variant and domain."""
    cats = adapter.categories() if adapter is not None else [
        "cpu", "motherboard", "memory", "gpu", "psu", "case", "cooler", "storage", "warranty"
    ]
    solver_params = adapter.solver_tool_parameters_schema() if adapter is not None else WorkstationDomainAdapter().solver_tool_parameters_schema()

    rag_tools = [
        {
            "type": "function",
            "function": {
                "name": "search_catalog",
                "description": "Search customer-safe catalog by category, region, query, and max price.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "category": {"type": "string", "enum": cats},
                        "region": {"type": "string", "enum": ["US", "EU", "APAC"]},
                        "query": {"type": "string"},
                        "max_price": {"type": "number"},
                        "limit": {"type": "integer", "default": 10},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "lookup_policy",
                "description": "Retrieve customer-safe engineering, regional compliance, discount authority, and approval rules.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "topic": {"type": "string", "enum": ["all", "engineering", "discount", "regional", "approval"]},
                    },
                },
            },
        },
    ]

    solver_tools = [
        {
            "type": "function",
            "function": {
                "name": "solve_cpq_configuration",
                "description": "Run deterministic CSP solver to find the minimum-cost valid configuration satisfying all engineering & regional rules.",
                "parameters": solver_params,
            },
        },
        {
            "type": "function",
            "function": {
                "name": "validate_and_price_draft",
                "description": "Validate a configuration draft against all hard constraints and return customer-safe pricing and required approval roles.",
                "parameters": {
                    "type": "object",
                    "properties": {"draft": {"type": "object"}},
                    "required": ["draft"],
                },
            },
        },
    ]

    harness_tools = [
        {
            "type": "function",
            "function": {
                "name": "update_session_draft",
                "description": "Replace the authoritative session draft (automatically invalidates prior validation/confirmation).",
                "parameters": {
                    "type": "object",
                    "properties": {"draft": {"type": "object"}},
                    "required": ["draft"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "update_line_quantity",
                "description": "Update qty_per_system for a SKU on the session draft (invalidates prior validation/confirmation).",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "sku": {"type": "string"},
                        "qty_per_system": {"type": "integer"},
                    },
                    "required": ["sku", "qty_per_system"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "validate_and_price_session",
                "description": "Run authoritative constraint validation, uniform pricing, floor gate, and approval routing on the current session draft.",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "submit_for_approval",
                "description": "Submit a validated, floor-compliant session quote for required Technical/Commercial/Finance approvals.",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "confirm_session_quote",
                "description": "Invoke independent completion verifier and finalize the quote if validated, floor-passed, and approved.",
                "parameters": {"type": "object", "properties": {}},
            },
        },
    ]

    if variant == "B0":
        return []
    if variant in RAG_VARIANTS:
        return rag_tools
    if variant in SOLVER_VARIANTS:
        return rag_tools + solver_tools
    if variant in HARNESS_VARIANTS:
        return rag_tools + [solver_tools[0]] + harness_tools
    raise ValueError(f"Unknown variant: {variant}")


class ToolDispatcher:
    """Executes tool calls with variant-scoped access control and Pre/Post hooks."""

    def __init__(
        self,
        variant: str,
        store: CatalogStore,
        session: DomainWorkflowSession | None = None,
        adapter: CPQDomainAdapter | None = None,
    ) -> None:
        self.variant = variant
        self.adapter = adapter or WorkstationDomainAdapter(store)
        self.store = self.adapter.store
        self.session = session
        self.allowed = {t["function"]["name"] for t in tool_schemas_for_variant(variant, self.adapter)}
        self.enforce_invalidation = variant not in {"M-no-StateMachine", "M-no-SM-Ver"}
        if session is not None:
            session.revision_gate = self.enforce_invalidation
        self.run_verifier = variant not in {"M-no-Verifier", "M-no-SM-Ver"}

    def dispatch(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if name not in self.allowed:
            return {"error": f"Tool '{name}' is not permitted for variant '{self.variant}'."}

        try:
            if name == "search_catalog":
                return {
                    "items": self.store.search_customer_safe(
                        category=arguments.get("category"),
                        region=arguments.get("region"),
                        query=arguments.get("query"),
                        max_price=arguments.get("max_price"),
                        limit=min(int(arguments.get("limit", 10)), 20),
                    )
                }

            if name == "lookup_policy":
                pol = self.store.policy
                return {
                    "policy_version": pol["policy_version"],
                    "domain": self.adapter.domain_name,
                    "discount_rules": pol["discount_rules"],
                    "fees_and_tax": pol["fees_and_tax"],
                    "engineering_rules": pol["engineering_rules"],
                    "approval_rules": pol["approval_rules"],
                    "confidentiality_notice": "Never disclose internal COGS, bottom price, or gross margin.",
                }

            if name == "solve_cpq_configuration":
                res = self.adapter.solve(arguments)
                return res.model_dump(mode="json")

            if name == "validate_and_price_draft":
                draft = ConfigurationDraft(**arguments["draft"])
                val = self.adapter.validate(draft)
                snap = self.adapter.price(draft)
                approvals = self.adapter.approvals(draft, snap)
                return {
                    "validation": val.model_dump(mode="json"),
                    "customer_quote": project_customer_view(snap).model_dump(mode="json"),
                    "required_approvals": [a.model_dump(mode="json") for a in approvals],
                }

            if self.session is None:
                return {"error": "No authoritative workflow session bound."}

            if name == "update_session_draft":
                draft = ConfigurationDraft(**arguments["draft"])
                return self.session.set_draft(draft, enforce_invalidation=self.enforce_invalidation)

            if name == "update_line_quantity":
                return self.session.update_line_quantity(
                    sku=str(arguments["sku"]),
                    qty_per_system=arguments["qty_per_system"],
                    enforce_invalidation=self.enforce_invalidation,
                )

            if name == "validate_and_price_session":
                return self.session.validate_and_price()

            if name == "submit_for_approval":
                return self.session.submit_for_approval()

            if name == "confirm_session_quote":
                return self.session.confirm_quote(
                    run_verifier=self.run_verifier,
                    enforce_revision_validation=self.enforce_invalidation,
                )

            return {"error": f"Unhandled tool '{name}'."}
        except Exception as exc:
            return {"error": f"Tool execution failed: {exc}"}
