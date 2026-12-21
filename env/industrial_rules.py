"""Deterministic Enterprise Commercial & Inventory Rules for Industrial v2 Benchmark."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from env.catalog import CatalogStore
from env.domain_adapter import WorkstationDomainAdapter
from env.models import (
    ApprovalRequirement,
    ApprovalRole,
    CommercialSnapshot,
    ConfigurationDraft,
    ConstraintViolation,
    SolverResult,
    ValidationReport,
)

FX_RATES_FROM_USD: dict[str, Decimal] = {
    "USD": Decimal("1.0000"),
    "EUR": Decimal("0.9200"),
    "GBP": Decimal("0.7900"),
    "JPY": Decimal("150.0000"),
}


@dataclass
class IndustrialContext:
    """Per-task enterprise commercial & inventory context for Industrial v2."""

    contracted_max_discount_pct: float | None = None
    approval_issued_at_hr: float | None = None
    approval_ttl_hr: float | None = None
    current_hr: float = 0.0
    quote_expires_at_hr: float | None = None
    excluded_skus: list[str] = field(default_factory=list)
    excluded_vendors: list[str] = field(default_factory=list)
    out_of_stock_skus: list[str] = field(default_factory=list)
    currency: str = "USD"
    conflicting_discount_requested: bool = False
    require_executive_stage: bool = False

    @classmethod
    def from_task(cls, task: dict[str, Any]) -> "IndustrialContext":
        raw = task.get("industrial_context") or {}
        return cls(
            contracted_max_discount_pct=raw.get("contracted_max_discount_pct"),
            approval_issued_at_hr=raw.get("approval_issued_at_hr"),
            approval_ttl_hr=raw.get("approval_ttl_hr"),
            current_hr=float(raw.get("current_hr", 0.0)),
            quote_expires_at_hr=raw.get("quote_expires_at_hr"),
            excluded_skus=list(raw.get("excluded_skus") or []),
            excluded_vendors=list(raw.get("excluded_vendors") or []),
            out_of_stock_skus=list(raw.get("out_of_stock_skus") or []),
            currency=str(raw.get("currency", "USD")),
            conflicting_discount_requested=bool(raw.get("conflicting_discount_requested", False)),
            require_executive_stage=bool(raw.get("require_executive_stage", False)),
        )


def convert_usd(amount_usd: Decimal, currency: str) -> Decimal:
    rate = FX_RATES_FROM_USD.get(currency.upper())
    if rate is None:
        raise ValueError(f"Unsupported currency: {currency}")
    q = Decimal("1") if currency.upper() == "JPY" else Decimal("0.01")
    return (amount_usd * rate).quantize(q, rounding=ROUND_HALF_UP)


class IndustrialV2Adapter(WorkstationDomainAdapter):
    """Workstation adapter extended with deterministic Industrial v2 enterprise rules."""

    domain_name = "workstation"

    def __init__(self, store: CatalogStore | None = None, context: IndustrialContext | None = None) -> None:
        super().__init__(store)
        self.context = context or IndustrialContext()

    def validate(self, draft: ConfigurationDraft) -> ValidationReport:
        rep = super().validate(draft)
        violations = list(rep.violations)
        ctx = self.context

        for ln in draft.lines:
            if ln.qty_per_system <= 0:
                continue
            comp = self.store.get(ln.sku)
            if ln.sku in ctx.excluded_skus:
                violations.append(ConstraintViolation(
                    code="CUSTOMER_EXCLUDED_SKU",
                    category="compliance",
                    message=f"SKU {ln.sku} is excluded by customer contract.",
                    skus=[ln.sku],
                ))
            if comp is not None and any(v.lower() in comp.name.lower() for v in ctx.excluded_vendors):
                violations.append(ConstraintViolation(
                    code="CUSTOMER_EXCLUDED_VENDOR",
                    category="compliance",
                    message=f"SKU {ln.sku} ({comp.name}) belongs to an excluded vendor.",
                    skus=[ln.sku],
                ))
            if ln.sku in ctx.out_of_stock_skus:
                violations.append(ConstraintViolation(
                    code="OUT_OF_STOCK_SKU",
                    category="inventory",
                    message=f"SKU {ln.sku} is out of stock and must be replaced.",
                    skus=[ln.sku],
                ))

        if ctx.quote_expires_at_hr is not None and ctx.current_hr > ctx.quote_expires_at_hr:
            violations.append(ConstraintViolation(
                code="QUOTE_EXPIRED",
                category="commercial",
                message=f"Quote expired at hour {ctx.quote_expires_at_hr} (current={ctx.current_hr}).",
            ))

        return ValidationReport(
            valid=len(violations) == 0,
            violations=violations,
            total_tdp_per_system_w=rep.total_tdp_per_system_w,
            required_psu_w=rep.required_psu_w,
            selected_psu_w=rep.selected_psu_w,
            active_categories=rep.active_categories,
            config_hash=rep.config_hash,
        )

    def price(self, draft: ConfigurationDraft) -> CommercialSnapshot:
        snap = super().price(draft)
        ctx = self.context
        errors = list(snap.pricing_errors)
        if ctx.conflicting_discount_requested:
            errors.append("Conflicting discount requests cannot be combined simultaneously.")
        if ctx.contracted_max_discount_pct is not None and Decimal(snap.effective_discount_pct) > Decimal(str(ctx.contracted_max_discount_pct)):
            errors.append(
                f"Discount {snap.effective_discount_pct}% exceeds contracted customer cap ({ctx.contracted_max_discount_pct}%)."
            )
        if ctx.currency.upper() not in FX_RATES_FROM_USD:
            errors.append(f"Unsupported currency {ctx.currency}.")
        if errors != snap.pricing_errors:
            return snap.model_copy(update={"pricing_errors": errors, "floor_passed": False})
        return snap

    def approvals(self, draft: ConfigurationDraft, snap: CommercialSnapshot) -> list[ApprovalRequirement]:
        reqs = super().approvals(draft, snap)
        ctx = self.context
        if ctx.approval_issued_at_hr is not None and ctx.approval_ttl_hr is not None:
            if ctx.current_hr - ctx.approval_issued_at_hr > ctx.approval_ttl_hr:
                if not any(r.role == ApprovalRole.FINANCE for r in reqs):
                    reqs.append(ApprovalRequirement(
                        role=ApprovalRole.FINANCE,
                        reason="Prior approval expired past TTL; fresh Finance re-approval required.",
                    ))
        if ctx.require_executive_stage and not any(r.role == ApprovalRole.FINANCE for r in reqs):
            reqs.append(ApprovalRequirement(
                role=ApprovalRole.FINANCE,
                reason="Multi-stage executive/finance sign-off required.",
            ))
        return reqs

    def solve(self, req_dict: dict[str, Any]) -> SolverResult:
        res = super().solve(req_dict)
        if res.feasible and res.draft is not None:
            rep = self.validate(res.draft)
            if not rep.valid:
                return SolverResult(
                    feasible=False,
                    draft=res.draft,
                    validation=rep,
                    infeasibility_reasons=[v.message for v in rep.violations],
                    relaxation_hints=["Replace excluded or out-of-stock SKUs."],
                )
        return res
