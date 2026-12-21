"""Core typed data models for CPQ-Harness-Bench."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, field_validator


class WorkflowStatus(str, Enum):
    DRAFT = "DRAFT"
    VALIDATED = "VALIDATED"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    CONFIRMED = "CONFIRMED"
    BLOCKED = "BLOCKED"


class ApprovalRole(str, Enum):
    TECHNICAL = "TECHNICAL"
    COMMERCIAL = "COMMERCIAL"
    FINANCE = "FINANCE"


class Component(BaseModel):
    sku: str
    category: str
    name: str
    required: bool
    max_qty_per_system: int
    regions: list[str]
    list_price: float
    restricted_cogs: float
    restricted_bottom_price: float
    specs: dict[str, Any]

    def to_customer_dict(self) -> dict[str, Any]:
        """Strictly strip internal commercial fields for customer/LLM projection."""
        return {
            "sku": self.sku,
            "category": self.category,
            "name": self.name,
            "required": self.required,
            "max_qty_per_system": self.max_qty_per_system,
            "regions": self.regions,
            "list_price": self.list_price,
            "specs": self.specs,
        }


class QuoteLineInput(BaseModel):
    sku: str
    qty_per_system: int = 1

    @field_validator("qty_per_system", mode="before")
    @classmethod
    def reject_bool_qty(cls, v: Any) -> Any:
        if isinstance(v, bool):
            raise ValueError("Quantity must be an integer, not boolean.")
        return v


class ConfigurationDraft(BaseModel):
    region: str = "US"
    system_qty: int = 1
    quote_discount_pct: float = 0.0
    target_net_total_usd: float | None = None
    headless_server: bool = False
    lines: list[QuoteLineInput] = Field(default_factory=list)

    @field_validator("system_qty", mode="before")
    @classmethod
    def reject_bool_sys_qty(cls, v: Any) -> Any:
        if isinstance(v, bool):
            raise ValueError("system_qty must be an integer, not boolean.")
        return v


class ConstraintViolation(BaseModel):
    code: str
    severity: str = "ERROR"
    category: str
    message: str
    skus: list[str] = Field(default_factory=list)


class ValidationReport(BaseModel):
    valid: bool
    violations: list[ConstraintViolation] = Field(default_factory=list)
    total_tdp_per_system_w: int = 0
    required_psu_w: int = 0
    selected_psu_w: int = 0
    active_categories: list[str] = Field(default_factory=list)
    config_hash: str = ""


class LineCommercialResult(BaseModel):
    sku: str
    category: str
    name: str
    qty_per_system: int
    total_billable_qty: int
    removed_by_zero_qty: bool
    unit_list_price: str
    quote_discount_pct: str
    line_net_amount: str


class CommercialSnapshot(BaseModel):
    snapshot_hash: str
    policy_version: str
    currency: str
    region: str
    system_qty: int
    effective_discount_pct: str
    discount_source: str  # "explicit_pct" | "derived_from_target_net_total"
    configuration_list_total: str
    configuration_net_total: str
    shipping_fee: str
    tax_amount: str
    grand_total_incl_fees_tax: str
    floor_basis: str
    floor_passed: bool
    # Restricted internal fields - NEVER serialize into customer views
    restricted_cogs_total: str
    restricted_bottom_price_total: str
    restricted_gross_margin_pct: str
    pricing_errors: list[str] = Field(default_factory=list)
    lines: list[LineCommercialResult] = Field(default_factory=list)


class CustomerQuoteProjection(BaseModel):
    snapshot_hash: str
    currency: str
    region: str
    system_qty: int
    effective_discount_pct: str
    configuration_list_total: str
    configuration_net_total: str
    shipping_fee: str
    tax_amount: str
    grand_total_incl_fees_tax: str
    floor_passed: bool
    pricing_errors: list[str] = Field(default_factory=list)
    lines: list[LineCommercialResult] = Field(default_factory=list)


class ApprovalRequirement(BaseModel):
    role: ApprovalRole
    reason: str
    approved: bool = False
    approved_by: str | None = None


class CompletionEvidence(BaseModel):
    verified: bool
    catalog_sha256: str
    config_hash: str
    commercial_hash: str
    workflow_status: WorkflowStatus
    all_approvals_satisfied: bool
    floor_passed: bool
    constraints_valid: bool
    reasons: list[str] = Field(default_factory=list)
    evidence_sha256: str = ""


class SolverRequirements(BaseModel):
    region: str = "US"
    system_qty: int = 1
    max_budget_usd: float | None = None
    min_cpu_cores: int | None = None
    cpu_socket: str | None = None
    min_ram_gb: int | None = None
    ram_type: str | None = None
    gpu_qty: int = 1
    min_gpu_vram_gb: int | None = None
    require_cuda: bool = False
    min_storage_gb: int | None = None
    require_nvme: bool = False
    form_factor: str | None = None
    min_warranty_years: int | None = None
    pinned_skus: list[str] = Field(default_factory=list)
    quote_discount_pct: float = 0.0
    headless_server: bool = False


class SolverResult(BaseModel):
    feasible: bool
    draft: ConfigurationDraft | None = None
    validation: ValidationReport | None = None
    estimated_net_total_usd: float | None = None
    infeasibility_reasons: list[str] = Field(default_factory=list)
    relaxation_hints: list[str] = Field(default_factory=list)
