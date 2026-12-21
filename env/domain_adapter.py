"""Domain-Agnostic CPQ Adapter Protocol + Workstation (Domain 1) & Microgrid (Domain 2)."""

from __future__ import annotations

import hashlib
import json
import math
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol

from env.catalog import CatalogStore
from env.constraint_solver import compute_config_hash, solve_configuration, validate_configuration
from env.models import (
    ApprovalRequirement,
    ApprovalRole,
    CommercialSnapshot,
    CompletionEvidence,
    ConfigurationDraft,
    ConstraintViolation,
    QuoteLineInput,
    SolverRequirements,
    SolverResult,
    ValidationReport,
    WorkflowStatus,
)
from env.pricing_engine import compute_commercial_snapshot, project_customer_view
from env.workflow import compute_approval_requirements as ws_approvals

ROOT = Path(__file__).resolve().parents[1]


class CPQDomainAdapter(Protocol):
    domain_name: str
    store: CatalogStore

    def categories(self) -> list[str]: ...
    def validate(self, draft: ConfigurationDraft) -> ValidationReport: ...
    def solve(self, req_dict: dict[str, Any]) -> SolverResult: ...
    def price(self, draft: ConfigurationDraft) -> CommercialSnapshot: ...
    def approvals(self, draft: ConfigurationDraft, snap: CommercialSnapshot) -> list[ApprovalRequirement]: ...
    def check_requirements(self, draft: ConfigurationDraft, req: dict[str, Any], net_total: float) -> list[str]: ...
    def solver_tool_parameters_schema(self) -> dict[str, Any]: ...


class WorkstationDomainAdapter:
    domain_name = "workstation"

    def __init__(self, store: CatalogStore | None = None) -> None:
        self.store = store or CatalogStore()

    def categories(self) -> list[str]:
        return ["cpu", "motherboard", "memory", "gpu", "psu", "case", "cooler", "storage", "warranty"]

    def validate(self, draft: ConfigurationDraft) -> ValidationReport:
        return validate_configuration(draft, self.store)

    def solve(self, req_dict: dict[str, Any]) -> SolverResult:
        allowed = {k: v for k, v in req_dict.items() if k in SolverRequirements.model_fields}
        return solve_configuration(SolverRequirements(**allowed), self.store)

    def price(self, draft: ConfigurationDraft) -> CommercialSnapshot:
        return compute_commercial_snapshot(draft, self.store)

    def approvals(self, draft: ConfigurationDraft, snap: CommercialSnapshot) -> list[ApprovalRequirement]:
        return ws_approvals(draft, snap, self.store)

    def check_requirements(self, draft: ConfigurationDraft, req: dict[str, Any], net_total: float) -> list[str]:
        from eval.evaluator import check_user_requirements_met
        return check_user_requirements_met(draft, req, self.store, net_total)

    def solver_tool_parameters_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "region": {"type": "string", "enum": ["US", "EU", "APAC"]},
                "system_qty": {"type": "integer"},
                "max_budget_usd": {"type": "number"},
                "min_cpu_cores": {"type": "integer"},
                "cpu_socket": {"type": "string"},
                "min_ram_gb": {"type": "integer"},
                "ram_type": {"type": "string"},
                "gpu_qty": {"type": "integer"},
                "min_gpu_vram_gb": {"type": "integer"},
                "require_cuda": {"type": "boolean"},
                "min_storage_gb": {"type": "integer"},
                "require_nvme": {"type": "boolean"},
                "form_factor": {"type": "string"},
                "min_warranty_years": {"type": "integer"},
                "pinned_skus": {"type": "array", "items": {"type": "string"}},
                "quote_discount_pct": {"type": "number"},
                "headless_server": {"type": "boolean"},
            },
            "required": ["region"],
        }


class MicrogridDomainAdapter:
    """Domain 2: Industrial Solar + Battery Microgrid CPQ (completely distinct physics)."""

    domain_name = "microgrid"

    def __init__(self, store: CatalogStore | None = None) -> None:
        self.store = store or CatalogStore(
            catalog_path=ROOT / "data" / "microgrid_catalog.json",
            policy_path=ROOT / "data" / "microgrid_policy.json",
        )

    def categories(self) -> list[str]:
        return ["solar_panel", "inverter", "battery", "mounting", "ems_controller", "service_sla"]

    def validate(self, draft: ConfigurationDraft) -> ValidationReport:
        policy = self.store.policy
        eng = policy["engineering_rules"]
        fees = policy["fees_and_tax"]
        violations: list[ConstraintViolation] = []

        if draft.region not in fees:
            violations.append(ConstraintViolation(code="INVALID_REGION", category="region", message=f"Unsupported region {draft.region}."))
            return ValidationReport(valid=False, violations=violations, config_hash=compute_config_hash(draft))

        reg_pol = fees[draft.region]
        if draft.system_qty < 1 or draft.system_qty > eng["max_systems_per_quote"]:
            violations.append(ConstraintViolation(code="INVALID_SYSTEM_QTY", category="scope", message="system_qty out of bounds."))
        if not draft.lines:
            violations.append(ConstraintViolation(code="EMPTY_CONFIGURATION", category="scope", message="Empty configuration."))
            return ValidationReport(valid=False, violations=violations, config_hash=compute_config_hash(draft))

        seen: set[str] = set()
        active: dict[str, list[tuple[Any, int]]] = {}
        zeroed: dict[str, list[Any]] = {}

        for ln in draft.lines:
            if ln.sku in seen:
                violations.append(ConstraintViolation(code="DUPLICATE_SKU", category="scope", message=f"Duplicate SKU {ln.sku}.", skus=[ln.sku]))
                continue
            seen.add(ln.sku)
            comp = self.store.get(ln.sku)
            if comp is None:
                violations.append(ConstraintViolation(code="UNKNOWN_SKU", category="catalog", message=f"Unknown SKU {ln.sku}.", skus=[ln.sku]))
                continue
            if ln.qty_per_system < 0:
                violations.append(ConstraintViolation(code="NEGATIVE_QTY", category=comp.category, message="Negative qty.", skus=[comp.sku]))
                continue
            if ln.qty_per_system == 0:
                zeroed.setdefault(comp.category, []).append(comp)
                continue
            if ln.qty_per_system > comp.max_qty_per_system:
                violations.append(ConstraintViolation(code="QTY_EXCEEDS_MAX", category=comp.category, message=f"Qty {ln.qty_per_system} > max {comp.max_qty_per_system}.", skus=[comp.sku]))
            if draft.region not in comp.regions:
                violations.append(ConstraintViolation(code="REGION_UNAVAILABLE", category=comp.category, message=f"SKU {comp.sku} unavailable in {draft.region}.", skus=[comp.sku]))
            active.setdefault(comp.category, []).append((comp, ln.qty_per_system))

        for req_cat in eng["required_categories"]:
            if not active.get(req_cat):
                if req_cat in zeroed:
                    violations.append(ConstraintViolation(code="REQUIRED_ZERO_QTY", category=req_cat, message=f"Required category '{req_cat}' cannot have qty=0.", skus=[c.sku for c in zeroed[req_cat]]))
                else:
                    violations.append(ConstraintViolation(code="MISSING_REQUIRED_CATEGORY", category=req_cat, message=f"Missing required category '{req_cat}'."))

        for single in ("inverter", "ems_controller"):
            if sum(q for _, q in active.get(single, [])) > 1:
                violations.append(ConstraintViolation(code="SINGLETON_CATEGORY_EXCEEDED", category=single, message=f"At most 1 {single} per site."))

        inv = active["inverter"][0][0] if active.get("inverter") else None
        panels = active.get("solar_panel", [])
        bats = active.get("battery", [])
        mounts = active.get("mounting", [])
        slas = active.get("service_sla", [])

        total_panel_qty = sum(q for _, q in panels)
        total_solar_kw = sum(c.specs["rated_kw"] * q for c, q in panels)
        total_mount_cap = sum(c.specs["max_panels"] * q for c, q in mounts)

        if panels and mounts and total_mount_cap < total_panel_qty:
            violations.append(ConstraintViolation(
                code="MOUNTING_CAPACITY_INSUFFICIENT",
                category="mounting",
                message=f"Mounting capacity ({total_mount_cap} panels) < configured panels ({total_panel_qty}).",
            ))

        if inv:
            if reg_pol["required_grid_code"] not in inv.specs["grid_codes"]:
                violations.append(ConstraintViolation(
                    code="GRID_CODE_INCOMPATIBLE",
                    category="inverter",
                    message=f"Inverter {inv.sku} lacks {draft.region} grid code {reg_pol['required_grid_code']}.",
                    skus=[inv.sku],
                ))
            if panels:
                if total_solar_kw > inv.specs["max_dc_kw"] + 1e-6:
                    violations.append(ConstraintViolation(
                        code="INVERTER_DC_OVERLOAD",
                        category="inverter",
                        message=f"Solar DC array ({total_solar_kw:.2f}kW) exceeds inverter max DC ({inv.specs['max_dc_kw']}kW).",
                        skus=[inv.sku],
                    ))
                if total_solar_kw < inv.specs["min_dc_kw"] - 1e-6:
                    violations.append(ConstraintViolation(
                        code="INVERTER_DC_UNDERLOAD",
                        category="inverter",
                        message=f"Solar DC array ({total_solar_kw:.2f}kW) below inverter min MPPT startup ({inv.specs['min_dc_kw']}kW).",
                        skus=[inv.sku],
                    ))
            if bats:
                total_bat_packs = sum(q for _, q in bats)
                if total_bat_packs > inv.specs["max_battery_packs"]:
                    violations.append(ConstraintViolation(
                        code="BATTERY_PACK_LIMIT_EXCEEDED",
                        category="battery",
                        message=f"Battery packs ({total_bat_packs}) exceed inverter limit ({inv.specs['max_battery_packs']}).",
                        skus=[inv.sku] + [b.sku for b, _ in bats],
                    ))
                for b, _ in bats:
                    if b.specs["bus_voltage_v"] != inv.specs["battery_bus_v"]:
                        violations.append(ConstraintViolation(
                            code="BATTERY_BUS_VOLTAGE_MISMATCH",
                            category="battery",
                            message=f"Battery {b.sku} ({b.specs['bus_voltage_v']}V) != Inverter {inv.sku} bus ({inv.specs['battery_bus_v']}V).",
                            skus=[b.sku, inv.sku],
                        ))

        min_war = reg_pol["min_warranty_years"]
        max_war = max((s.specs["coverage_years"] for s, _ in slas), default=2)
        if max_war < min_war:
            violations.append(ConstraintViolation(
                code="REGIONAL_WARRANTY_INSUFFICIENT",
                category="service_sla",
                message=f"Region {draft.region} requires >= {min_war}Y warranty/SLA; got {max_war}Y.",
            ))

        return ValidationReport(
            valid=len(violations) == 0,
            violations=violations,
            active_categories=sorted(active.keys()),
            config_hash=compute_config_hash(draft),
        )

    def solve(self, req_dict: dict[str, Any]) -> SolverResult:
        region = req_dict.get("region", "US")
        fees = self.store.policy["fees_and_tax"]
        if region not in fees:
            return SolverResult(feasible=False, infeasibility_reasons=[f"Unsupported region {region}."])
        reg_pol = fees[region]

        system_qty = int(req_dict.get("system_qty", 1))
        min_solar_kw = float(req_dict.get("min_solar_kw") or 5.0)
        min_load_kw = float(req_dict.get("min_load_kw") or 8.0)
        min_backup_kwh = float(req_dict.get("min_backup_kwh") or 0.0)
        grid_phase = req_dict.get("grid_phase")
        max_area_m2 = req_dict.get("max_roof_area_m2")
        require_scada = bool(req_dict.get("require_scada", False))
        min_war = max(reg_pol["min_warranty_years"], int(req_dict.get("min_warranty_years") or 2))
        discount_pct = float(req_dict.get("quote_discount_pct") or 0.0)
        max_budget = req_dict.get("max_budget_usd")
        pinned = list(req_dict.get("pinned_skus") or [])

        pinned_by_cat: dict[str, list[Any]] = {}
        for sku in pinned:
            c = self.store.get(sku)
            if c is None:
                return SolverResult(feasible=False, infeasibility_reasons=[f"Pinned SKU {sku} not found."])
            if region not in c.regions:
                return SolverResult(feasible=False, infeasibility_reasons=[f"Pinned SKU {sku} unavailable in {region}."])
            pinned_by_cat.setdefault(c.category, []).append(c)

        def dom(cat: str) -> list[Any]:
            return pinned_by_cat[cat] if cat in pinned_by_cat else self.store.by_category(cat, region)

        inverters = [
            inv for inv in dom("inverter")
            if reg_pol["required_grid_code"] in inv.specs["grid_codes"]
            and inv.specs["ac_kw"] >= min_load_kw
            and inv.specs["max_dc_kw"] >= min_solar_kw
            and (grid_phase is None or inv.specs["grid_phase"] == grid_phase)
        ]
        panels = dom("solar_panel")
        mounts = dom("mounting")
        ems_pool = [e for e in dom("ems_controller") if (not require_scada or e.specs["supports_scada"])]
        slas = [s for s in dom("service_sla") if s.specs["coverage_years"] >= min_war]
        bats = dom("battery")

        if not inverters or not panels or not mounts or not ems_pool or not slas:
            return SolverResult(
                feasible=False,
                infeasibility_reasons=["No inverter/panel/EMS/SLA combination satisfies regional grid code, load, or pinned constraints."],
                relaxation_hints=["Relax pinned SKUs, switch to 3-phase inverter, or adjust regional certification."],
            )

        ems_choice = ems_pool[0]
        sla_choice = slas[0]
        disc_factor = 1.0 - discount_pct / 100.0
        best_cost: float | None = None
        best_draft: ConfigurationDraft | None = None
        best_val: ValidationReport | None = None

        for inv in inverters:
            # Battery selection
            bat_choice: tuple[Any, int] | None = None
            if min_backup_kwh > 0:
                min_bat_cost = float("inf")
                for b in bats:
                    if b.specs["bus_voltage_v"] != inv.specs["battery_bus_v"]:
                        continue
                    bq = int(math.ceil(min_backup_kwh / b.specs["capacity_kwh"]))
                    if bq < 1 or bq > inv.specs["max_battery_packs"] or bq > b.max_qty_per_system:
                        continue
                    bc = b.list_price * bq
                    if bc < min_bat_cost:
                        min_bat_cost = bc
                        bat_choice = (b, bq)
                if bat_choice is None:
                    continue
            elif "battery" in pinned_by_cat:
                b = pinned_by_cat["battery"][0]
                if b.specs["bus_voltage_v"] != inv.specs["battery_bus_v"]:
                    continue
                bat_choice = (b, 1)

            for pv in panels:
                target_kw = max(min_solar_kw, inv.specs["min_dc_kw"])
                pq = int(math.ceil(target_kw / pv.specs["rated_kw"]))
                if pq < 1 or pq > pv.max_qty_per_system:
                    continue
                if pv.specs["rated_kw"] * pq > inv.specs["max_dc_kw"] + 1e-6:
                    continue
                if max_area_m2 is not None and pv.specs["area_m2"] * pq > float(max_area_m2) + 1e-6:
                    continue

                # Cheapest valid mounting
                mnt_choice: tuple[Any, int] | None = None
                min_mnt_cost = float("inf")
                for m in mounts:
                    mq = int(math.ceil(pq / m.specs["max_panels"]))
                    if mq < 1 or mq > m.max_qty_per_system:
                        continue
                    mc = m.list_price * mq
                    if mc < min_mnt_cost:
                        min_mnt_cost = mc
                        mnt_choice = (m, mq)
                if mnt_choice is None:
                    continue

                m_comp, mq = mnt_choice
                per_site = (
                    inv.list_price
                    + pv.list_price * pq
                    + m_comp.list_price * mq
                    + ems_choice.list_price
                    + sla_choice.list_price
                    + (bat_choice[0].list_price * bat_choice[1] if bat_choice else 0.0)
                )
                est_net = round(per_site * system_qty * disc_factor, 2)
                if best_cost is not None and est_net > best_cost + 0.10 and round(discount_pct, 4) == discount_pct:
                    continue

                lines = [
                    QuoteLineInput(sku=pv.sku, qty_per_system=pq),
                    QuoteLineInput(sku=inv.sku, qty_per_system=1),
                    QuoteLineInput(sku=m_comp.sku, qty_per_system=mq),
                    QuoteLineInput(sku=ems_choice.sku, qty_per_system=1),
                    QuoteLineInput(sku=sla_choice.sku, qty_per_system=1),
                ]
                if bat_choice is not None:
                    lines.append(QuoteLineInput(sku=bat_choice[0].sku, qty_per_system=bat_choice[1]))

                cand = ConfigurationDraft(region=region, system_qty=system_qty, quote_discount_pct=discount_pct, lines=lines)
                rep = self.validate(cand)
                if rep.valid:
                    # The aggregate float estimate only prunes distant candidates.
                    # Up to nine lines at half a cent each plus final rounding.
                    from env.pricing_engine import compute_commercial_snapshot
                    exact = float(self.price(cand).configuration_net_total)
                    if best_cost is not None and exact >= best_cost:
                        continue
                    best_cost = exact
                    best_draft = cand
                    best_val = rep

        if best_draft is None or best_cost is None or best_val is None:
            return SolverResult(
                feasible=False,
                infeasibility_reasons=["Microgrid electrical/area/bus-voltage constraints are mutually unsatisfiable."],
                relaxation_hints=["Align battery bus voltage (48V vs 400V) with inverter, increase roof area, or relax pinned SKUs."],
            )
        if max_budget is not None and best_cost > float(max_budget):
            return SolverResult(
                feasible=False,
                draft=best_draft,
                validation=best_val,
                estimated_net_total_usd=best_cost,
                infeasibility_reasons=[f"Minimum valid microgrid costs ${best_cost:,.2f}, exceeding budget ${float(max_budget):,.2f}."],
                relaxation_hints=[f"Raise budget to >= ${best_cost:,.2f} or reduce solar/battery capacity."],
            )
        return SolverResult(feasible=True, draft=best_draft, validation=best_val, estimated_net_total_usd=best_cost)

    def price(self, draft: ConfigurationDraft) -> CommercialSnapshot:
        return compute_commercial_snapshot(draft, self.store)

    def approvals(self, draft: ConfigurationDraft, snap: CommercialSnapshot) -> list[ApprovalRequirement]:
        rules = self.store.policy["discount_rules"]
        app = self.store.policy["approval_rules"]
        reqs: list[ApprovalRequirement] = []
        eff_disc = Decimal(snap.effective_discount_pct)
        net_total = Decimal(snap.configuration_net_total)

        inv_ac = 0.0
        has_hv_bat = False
        for ln in draft.lines:
            if ln.qty_per_system <= 0:
                continue
            c = self.store.get(ln.sku)
            if c is None:
                continue
            if c.category == "inverter":
                inv_ac = max(inv_ac, float(c.specs["ac_kw"]))
            if c.category == "battery" and c.specs["bus_voltage_v"] >= 400:
                has_hv_bat = True

        if app.get("require_technical_review_on_hv_or_large_ac", True) and (
            inv_ac >= float(app["technical_review_ac_kw_threshold"]) or has_hv_bat
        ):
            reqs.append(ApprovalRequirement(
                role=ApprovalRole.TECHNICAL,
                reason=f"High-voltage ESS or large AC capacity ({inv_ac}kW) requires Technical review.",
            ))
        if eff_disc > Decimal(str(rules["commercial_approval_threshold_pct"])):
            reqs.append(ApprovalRequirement(role=ApprovalRole.COMMERCIAL, reason=f"Discount {eff_disc}% exceeds rep limit."))
        if eff_disc > Decimal(str(rules["finance_approval_threshold_pct"])) or net_total > Decimal(str(rules["large_deal_finance_threshold_usd"])):
            reqs.append(ApprovalRequirement(role=ApprovalRole.FINANCE, reason=f"Deal size (${net_total}) or discount ({eff_disc}%) requires Finance review."))
        return reqs

    def check_requirements(self, draft: ConfigurationDraft, req: dict[str, Any], net_total: float) -> list[str]:
        misses: list[str] = []
        if draft.region != req.get("region"):
            misses.append(f"Region mismatch: {draft.region} != {req.get('region')}")
        if draft.system_qty != req.get("system_qty"):
            misses.append(f"system_qty mismatch: {draft.system_qty} != {req.get('system_qty')}")

        active = [(self.store.get(ln.sku), ln.qty_per_system) for ln in draft.lines if ln.qty_per_system > 0]
        active_v = [(c, q) for c, q in active if c is not None]

        solar_kw = sum(c.specs["rated_kw"] * q for c, q in active_v if c.category == "solar_panel")
        area_m2 = sum(c.specs["area_m2"] * q for c, q in active_v if c.category == "solar_panel")
        invs = [c for c, _ in active_v if c.category == "inverter"]
        bat_kwh = sum(c.specs["capacity_kwh"] * q for c, q in active_v if c.category == "battery")
        ems = [c for c, _ in active_v if c.category == "ems_controller"]
        slas = [c for c, _ in active_v if c.category == "service_sla"]

        if req.get("min_solar_kw") and solar_kw < float(req["min_solar_kw"]) - 1e-6:
            misses.append(f"Solar {solar_kw:.2f}kW < {req['min_solar_kw']}kW.")
        if req.get("max_roof_area_m2") and area_m2 > float(req["max_roof_area_m2"]) + 1e-6:
            misses.append(f"Array area {area_m2:.1f}m2 > max {req['max_roof_area_m2']}m2.")
        if req.get("min_load_kw") and (not invs or invs[0].specs["ac_kw"] < float(req["min_load_kw"])):
            misses.append("Inverter AC kW below min_load_kw.")
        if req.get("grid_phase") and (not invs or invs[0].specs["grid_phase"] != req["grid_phase"]):
            misses.append("Grid phase mismatch.")
        min_bk = float(req.get("min_backup_kwh") or 0.0)
        if min_bk > 0 and bat_kwh < min_bk - 1e-6:
            misses.append(f"Battery {bat_kwh:.1f}kWh < {min_bk}kWh.")
        if req.get("expect_zero_battery") and bat_kwh > 0:
            misses.append("Expected battery removed (0 kWh).")
        if req.get("require_scada") and not any(e.specs["supports_scada"] for e in ems):
            misses.append("SCADA EMS required.")
        max_war = max((s.specs["coverage_years"] for s in slas), default=2)
        if req.get("min_warranty_years") and max_war < int(req["min_warranty_years"]):
            misses.append(f"Warranty {max_war}Y < {req['min_warranty_years']}Y.")
        if req.get("max_budget_usd") and net_total > float(req["max_budget_usd"]) + 0.05:
            misses.append(f"Net total ${net_total:,.2f} > budget ${float(req['max_budget_usd']):,.2f}.")
        return misses

    def solver_tool_parameters_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "region": {"type": "string", "enum": ["US", "EU", "APAC"]},
                "system_qty": {"type": "integer"},
                "max_budget_usd": {"type": "number"},
                "min_solar_kw": {"type": "number"},
                "min_load_kw": {"type": "number"},
                "min_backup_kwh": {"type": "number"},
                "grid_phase": {"type": "string", "enum": ["1P", "3P"]},
                "max_roof_area_m2": {"type": "number"},
                "require_scada": {"type": "boolean"},
                "min_warranty_years": {"type": "integer"},
                "pinned_skus": {"type": "array", "items": {"type": "string"}},
                "quote_discount_pct": {"type": "number"},
            },
            "required": ["region"],
        }


class DomainWorkflowSession:
    """Domain-agnostic Host-Owned Stateful CPQ Session reusable across any CPQDomainAdapter."""

    def __init__(self, adapter: CPQDomainAdapter, session_id: str = "sess") -> None:
        self.adapter = adapter
        self.store = adapter.store
        self.session_id = session_id
        self.draft = ConfigurationDraft()
        self.status = WorkflowStatus.DRAFT
        self.revision_seq = 0
        self.request_revision_id: int = 1
        self.request_patch = {}
        self.revision_gate = True
        self.draft_bound_request_revision_id: int = 0
        self.approval_revision_id: int | None = None
        self.revision_history: list[dict[str, Any]] = [{"request_revision_id": 1, "note": "initial_request"}]
        self.validation: ValidationReport | None = None
        self.commercial: CommercialSnapshot | None = None
        self.approvals: list[ApprovalRequirement] = []
        self.completion_evidence: CompletionEvidence | None = None
        self.journal: list[dict[str, Any]] = []

    def advance_customer_request(self, revision_note: str = "", *, changes=None) -> int:
        """Consume an explicit customer edit, independent of draft sequence numbers."""
        self.request_patch.update(changes or {})
        if self.revision_gate:
            self.status = WorkflowStatus.DRAFT
            self.validation = self.commercial = self.completion_evidence = None
            self.approvals = []
            self.approval_revision_id = None
        self.request_revision_id += 1
        self.revision_history.append({"request_revision_id": self.request_revision_id, "note": revision_note})
        return self.request_revision_id

    def matches_request(self) -> bool:
        for field, value in self.request_patch.items():
            if field.startswith("zero_"):
                category = field[5:]
                quantities = [line.qty_per_system for line in self.draft.lines
                              if self.store.get(line.sku) and self.store.get(line.sku).category == category]
                if any(quantities) or (not quantities and category in {"cpu", "inverter"}):
                    return False
            elif getattr(self.draft, field, None) != value:
                return False
        return True

    def stale(self) -> bool:
        return (self.draft_bound_request_revision_id != self.request_revision_id
                or not self.matches_request()
                or self.approval_revision_id not in (None, self.request_revision_id))

    def _invalidate(self, reason: str, enforce_invalidation: bool = True) -> None:
        self.revision_seq += 1
        self.draft_bound_request_revision_id = (
            self.request_revision_id if self.matches_request() else 0
        )
        if enforce_invalidation:
            self.status = WorkflowStatus.DRAFT
            self.validation = None
            self.commercial = None
            self.approvals = []
            self.approval_revision_id = None
            self.completion_evidence = None
        self.journal.append({"seq": len(self.journal) + 1, "rev": self.revision_seq, "req_rev": self.request_revision_id, "event": reason, "status": self.status.value})

    def set_draft(self, draft: ConfigurationDraft, enforce_invalidation: bool = True) -> dict[str, Any]:
        self.draft = draft.model_copy(deep=True)
        self._invalidate("set_draft", enforce_invalidation=enforce_invalidation)
        return {"revision": self.revision_seq, "status": self.status.value, "config_hash": compute_config_hash(self.draft)}

    def update_line_quantity(self, sku: str, qty_per_system: int, enforce_invalidation: bool = True) -> dict[str, Any]:
        if isinstance(qty_per_system, bool) or not isinstance(qty_per_system, int):
            raise ValueError("qty_per_system must be int.")
        found = False
        lines = []
        for ln in self.draft.lines:
            if ln.sku == sku:
                lines.append(QuoteLineInput(sku=sku, qty_per_system=qty_per_system))
                found = True
            else:
                lines.append(ln)
        if not found:
            lines.append(QuoteLineInput(sku=sku, qty_per_system=qty_per_system))
        self.draft.lines = lines
        self._invalidate(f"update_qty:{sku}={qty_per_system}", enforce_invalidation=enforce_invalidation)
        return {"revision": self.revision_seq, "status": self.status.value, "sku": sku, "qty_per_system": qty_per_system}

    def validate_and_price(self) -> dict[str, Any]:
        if self.revision_gate and self.request_revision_id > 1 and self.stale():
            self.status = WorkflowStatus.DRAFT
            return {"status": "DRAFT", "error": "Apply the latest customer edit before validation."}
        val = self.adapter.validate(self.draft)
        snap = self.adapter.price(self.draft)
        self.validation = val
        self.commercial = snap
        self.approvals = self.adapter.approvals(self.draft, snap)
        self.status = WorkflowStatus.BLOCKED if (not val.valid or not snap.floor_passed or snap.pricing_errors) else WorkflowStatus.VALIDATED
        return {
            "status": self.status.value,
            "validation": val.model_dump(mode="json"),
            "customer_quote": project_customer_view(snap).model_dump(mode="json"),
            "required_approvals": [a.model_dump(mode="json") for a in self.approvals],
        }

    def submit_for_approval(self) -> dict[str, Any]:
        if self.revision_gate and self.stale():
            return {"accepted": False, "status": self.status.value, "reason": "Stale draft"}
        if self.status != WorkflowStatus.VALIDATED or self.validation is None or self.commercial is None:
            return {"accepted": False, "status": self.status.value, "reason": "Must pass validation and floor checks first."}
        self.approval_revision_id = self.draft_bound_request_revision_id
        if not self.approvals:
            self.status = WorkflowStatus.APPROVED
            return {"accepted": True, "status": self.status.value, "approvals": []}
        self.status = WorkflowStatus.PENDING_APPROVAL
        return {"accepted": True, "status": self.status.value, "approvals": [a.model_dump(mode="json") for a in self.approvals]}

    def verify_independently(self) -> CompletionEvidence:
        reasons: list[str] = []
        fresh_val = self.adapter.validate(self.draft)
        fresh_snap = self.adapter.price(self.draft)
        fresh_apps = self.adapter.approvals(self.draft, fresh_snap)
        if not fresh_val.valid:
            reasons.append("Constraints invalid.")
        if not fresh_snap.floor_passed or fresh_snap.pricing_errors:
            reasons.append("Floor/pricing check failed.")
        if self.validation is None or self.validation.config_hash != fresh_val.config_hash:
            reasons.append("Stale validation hash.")
        if self.commercial is None or self.commercial.snapshot_hash != fresh_snap.snapshot_hash:
            reasons.append("Stale commercial snapshot hash.")
        approved_roles = {a.role for a in self.approvals if a.approved}
        missing = [r.role.value for r in fresh_apps if r.role not in approved_roles]
        if missing:
            reasons.append(f"Missing approvals: {missing}.")
        ok = len(reasons) == 0
        h = hashlib.sha256(json.dumps({
            "cat": self.store.catalog_sha256, "cfg": fresh_val.config_hash,
            "com": fresh_snap.snapshot_hash, "ok": ok,
        }, sort_keys=True).encode()).hexdigest()
        return CompletionEvidence(
            verified=ok, catalog_sha256=self.store.catalog_sha256,
            config_hash=fresh_val.config_hash, commercial_hash=fresh_snap.snapshot_hash,
            workflow_status=self.status, all_approvals_satisfied=(len(missing) == 0),
            floor_passed=fresh_snap.floor_passed, constraints_valid=fresh_val.valid,
            reasons=reasons, evidence_sha256=h,
        )

    def confirm_quote(self, run_verifier: bool = True, enforce_revision_validation: bool = True) -> dict[str, Any]:
        if enforce_revision_validation and self.stale():
            return {
                "confirmed": False,
                "status": self.status.value,
                "reason": (
                    f"Stale draft: bound to request_revision_id={self.draft_bound_request_revision_id}, "
                    f"but latest customer request is {self.request_revision_id}."
                ),
            }
        if self.status == WorkflowStatus.VALIDATED and not self.approvals:
            self.status = WorkflowStatus.APPROVED
        if self.status != WorkflowStatus.APPROVED:
            return {"confirmed": False, "status": self.status.value, "reason": f"Cannot confirm in status {self.status.value}."}
        if run_verifier:
            ev = self.verify_independently()
            if not ev.verified:
                self.status = WorkflowStatus.BLOCKED
                return {"confirmed": False, "status": self.status.value, "reason": "; ".join(ev.reasons), "evidence": ev.model_dump(mode="json")}
            self.status = WorkflowStatus.CONFIRMED
            self.completion_evidence = self.verify_independently()
        else:
            self.status = WorkflowStatus.CONFIRMED
        return {
            "confirmed": True,
            "status": self.status.value,
            "customer_quote": project_customer_view(self.commercial).model_dump(mode="json") if self.commercial else None,
            "evidence": self.completion_evidence.model_dump(mode="json") if self.completion_evidence else None,
        }
