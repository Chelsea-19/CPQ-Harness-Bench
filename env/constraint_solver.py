"""Deterministic Mixed Discrete-Numeric CSP Constraint Validator & Solver."""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any

from env.catalog import CatalogStore
from env.models import (
    Component,
    ConfigurationDraft,
    ConstraintViolation,
    QuoteLineInput,
    SolverRequirements,
    SolverResult,
    ValidationReport,
)


def compute_config_hash(draft: ConfigurationDraft) -> str:
    canonical = {
        "region": draft.region,
        "system_qty": draft.system_qty,
        "quote_discount_pct": round(float(draft.quote_discount_pct), 4),
        "target_net_total_usd": None if draft.target_net_total_usd is None else round(float(draft.target_net_total_usd), 2),
        "headless_server": draft.headless_server,
        "lines": sorted(
            [{"sku": ln.sku, "qty_per_system": ln.qty_per_system} for ln in draft.lines],
            key=lambda x: x["sku"],
        ),
    }
    return hashlib.sha256(json.dumps(canonical, sort_keys=True).encode("utf-8")).hexdigest()


def validate_configuration(draft: ConfigurationDraft, store: CatalogStore) -> ValidationReport:
    policy = store.policy
    eng = policy["engineering_rules"]
    fees = policy["fees_and_tax"]
    violations: list[ConstraintViolation] = []

    if draft.region not in fees:
        violations.append(ConstraintViolation(
            code="INVALID_REGION",
            category="region",
            message=f"Unsupported region '{draft.region}'. Allowed: {sorted(fees.keys())}.",
        ))
        return ValidationReport(valid=False, violations=violations, config_hash=compute_config_hash(draft))

    region_policy = fees[draft.region]

    if draft.system_qty < 1 or draft.system_qty > eng["max_systems_per_quote"]:
        violations.append(ConstraintViolation(
            code="INVALID_SYSTEM_QTY",
            category="scope",
            message=f"system_qty must be between 1 and {eng['max_systems_per_quote']}, got {draft.system_qty}.",
        ))

    if not draft.lines:
        violations.append(ConstraintViolation(
            code="EMPTY_CONFIGURATION",
            category="scope",
            message="Configuration has no component lines.",
        ))
        return ValidationReport(valid=False, violations=violations, config_hash=compute_config_hash(draft))

    # Deduplicate / inspect lines
    seen_skus: set[str] = set()
    active_by_cat: dict[str, list[tuple[Component, int]]] = {}
    zero_by_cat: dict[str, list[Component]] = {}

    for line in draft.lines:
        if line.sku in seen_skus:
            violations.append(ConstraintViolation(
                code="DUPLICATE_SKU",
                category="scope",
                message=f"Duplicate SKU line '{line.sku}'. Merge into a single line with combined quantity.",
                skus=[line.sku],
            ))
            continue
        seen_skus.add(line.sku)

        comp = store.get(line.sku)
        if comp is None:
            violations.append(ConstraintViolation(
                code="UNKNOWN_SKU",
                category="catalog",
                message=f"SKU '{line.sku}' does not exist in the governed catalog.",
                skus=[line.sku],
            ))
            continue

        if line.qty_per_system < 0:
            violations.append(ConstraintViolation(
                code="NEGATIVE_QTY",
                category=comp.category,
                message=f"Negative quantity ({line.qty_per_system}) not allowed for '{comp.sku}'.",
                skus=[comp.sku],
            ))
            continue

        if line.qty_per_system == 0:
            zero_by_cat.setdefault(comp.category, []).append(comp)
            continue

        if line.qty_per_system > comp.max_qty_per_system:
            violations.append(ConstraintViolation(
                code="QTY_EXCEEDS_MAX",
                category=comp.category,
                message=f"SKU '{comp.sku}' qty_per_system={line.qty_per_system} exceeds max {comp.max_qty_per_system}.",
                skus=[comp.sku],
            ))

        if draft.region not in comp.regions:
            violations.append(ConstraintViolation(
                code="REGION_UNAVAILABLE",
                category=comp.category,
                message=f"SKU '{comp.sku}' ({comp.name}) is not certified/available in region '{draft.region}'.",
                skus=[comp.sku],
            ))

        active_by_cat.setdefault(comp.category, []).append((comp, line.qty_per_system))

    # Required categories & explicit zero-qty semantics
    for req_cat in eng["required_categories"]:
        active_items = active_by_cat.get(req_cat, [])
        if not active_items:
            if req_cat in zero_by_cat:
                violations.append(ConstraintViolation(
                    code="REQUIRED_ZERO_QTY",
                    category=req_cat,
                    message=f"Required category '{req_cat}' was explicitly set to qty=0 without an active replacement.",
                    skus=[c.sku for c in zero_by_cat[req_cat]],
                ))
            else:
                violations.append(ConstraintViolation(
                    code="MISSING_REQUIRED_CATEGORY",
                    category=req_cat,
                    message=f"Required category '{req_cat}' is missing from configuration.",
                ))

    # Cardinality caps for singleton categories
    for single_cat in ["cpu", "motherboard", "psu", "case", "cooler"]:
        items = active_by_cat.get(single_cat, [])
        total_q = sum(q for _, q in items)
        if total_q > 1:
            violations.append(ConstraintViolation(
                code="SINGLETON_CATEGORY_EXCEEDED",
                category=single_cat,
                message=f"Category '{single_cat}' allows at most 1 unit per system, got {total_q}.",
                skus=[c.sku for c, _ in items],
            ))

    # Extract singletons for cross-component checks
    cpu = active_by_cat["cpu"][0][0] if active_by_cat.get("cpu") else None
    mobo = active_by_cat["motherboard"][0][0] if active_by_cat.get("motherboard") else None
    psu = active_by_cat["psu"][0][0] if active_by_cat.get("psu") else None
    case = active_by_cat["case"][0][0] if active_by_cat.get("case") else None
    cooler = active_by_cat["cooler"][0][0] if active_by_cat.get("cooler") else None
    rams = active_by_cat.get("memory", [])
    gpus = active_by_cat.get("gpu", [])
    storages = active_by_cat.get("storage", [])
    warranties = active_by_cat.get("warranty", [])

    # Socket compatibility
    if cpu and mobo:
        if cpu.specs["socket"] != mobo.specs["socket"]:
            violations.append(ConstraintViolation(
                code="SOCKET_MISMATCH",
                category="compatibility",
                message=f"CPU socket '{cpu.specs['socket']}' != Motherboard socket '{mobo.specs['socket']}'.",
                skus=[cpu.sku, mobo.sku],
            ))

    # Memory compatibility (generation, slots, capacity)
    if rams:
        ram_types = {c.specs["ram_type"] for c, _ in rams}
        if len(ram_types) > 1:
            violations.append(ConstraintViolation(
                code="MIXED_RAM_GENERATION",
                category="memory",
                message=f"Cannot mix RAM generations {sorted(ram_types)} in the same system.",
                skus=[c.sku for c, _ in rams],
            ))
        ram_type = next(iter(ram_types))
        total_sticks = sum(c.specs["sticks"] * q for c, q in rams)
        total_gb = sum(c.specs["total_gb"] * q for c, q in rams)

        if mobo:
            if ram_type != mobo.specs["ram_type"]:
                violations.append(ConstraintViolation(
                    code="RAM_MOBO_TYPE_MISMATCH",
                    category="memory",
                    message=f"RAM generation '{ram_type}' incompatible with Motherboard '{mobo.specs['ram_type']}'.",
                    skus=[mobo.sku] + [c.sku for c, _ in rams],
                ))
            if total_sticks > mobo.specs["memory_slots"]:
                violations.append(ConstraintViolation(
                    code="RAM_SLOTS_EXCEEDED",
                    category="memory",
                    message=f"Total RAM sticks ({total_sticks}) exceeds Motherboard slots ({mobo.specs['memory_slots']}).",
                    skus=[mobo.sku] + [c.sku for c, _ in rams],
                ))
            if total_gb > mobo.specs["max_memory_gb"]:
                violations.append(ConstraintViolation(
                    code="RAM_CAPACITY_EXCEEDED",
                    category="memory",
                    message=f"Total RAM ({total_gb}GB) exceeds Motherboard max ({mobo.specs['max_memory_gb']}GB).",
                    skus=[mobo.sku] + [c.sku for c, _ in rams],
                ))
        if cpu and ram_type not in cpu.specs["supported_ram_types"]:
            violations.append(ConstraintViolation(
                code="RAM_CPU_TYPE_MISMATCH",
                category="memory",
                message=f"RAM generation '{ram_type}' not supported by CPU ({cpu.specs['supported_ram_types']}).",
                skus=[cpu.sku] + [c.sku for c, _ in rams],
            ))

    # Motherboard <-> Case form factor
    if mobo and case:
        if mobo.specs["form_factor"] not in case.specs["supported_form_factors"]:
            violations.append(ConstraintViolation(
                code="FORM_FACTOR_INCOMPATIBLE",
                category="case",
                message=f"Motherboard form factor '{mobo.specs['form_factor']}' does not fit Case '{case.specs['case_type']}' ({case.specs['supported_form_factors']}).",
                skus=[mobo.sku, case.sku],
            ))

    # Cooler <-> CPU TDP and Case radiator clearance
    if cooler and cpu:
        if cooler.specs["max_tdp_w"] < cpu.specs["tdp_w"]:
            violations.append(ConstraintViolation(
                code="COOLER_TDP_INSUFFICIENT",
                category="cooler",
                message=f"Cooler max TDP ({cooler.specs['max_tdp_w']}W) < CPU TDP ({cpu.specs['tdp_w']}W).",
                skus=[cooler.sku, cpu.sku],
            ))
    if cooler and case and cooler.specs["cooler_type"] == "AIO":
        if cooler.specs["radiator_mm"] > case.specs["max_radiator_mm"]:
            violations.append(ConstraintViolation(
                code="RADIATOR_CLEARANCE_EXCEEDED",
                category="cooler",
                message=f"AIO radiator ({cooler.specs['radiator_mm']}mm) exceeds Case limit ({case.specs['max_radiator_mm']}mm).",
                skus=[cooler.sku, case.sku],
            ))

    # GPU count, physical length clearance, and no-iGPU guard
    total_gpu_qty = sum(q for _, q in gpus)
    if total_gpu_qty == 0 and cpu and not cpu.specs["has_igpu"] and not draft.headless_server:
        violations.append(ConstraintViolation(
            code="NO_GRAPHICS_OUTPUT",
            category="gpu",
            message=f"CPU '{cpu.name}' has no integrated graphics and no discrete GPU is configured (headless_server=False).",
            skus=[cpu.sku],
        ))
    if mobo and total_gpu_qty > mobo.specs["max_gpus"]:
        violations.append(ConstraintViolation(
            code="GPU_SLOTS_EXCEEDED",
            category="gpu",
            message=f"GPU count ({total_gpu_qty}) exceeds Motherboard max GPUs ({mobo.specs['max_gpus']}).",
            skus=[mobo.sku] + [c.sku for c, _ in gpus],
        ))
    if case and gpus:
        for g, _ in gpus:
            if g.specs["length_mm"] > case.specs["max_gpu_length_mm"]:
                violations.append(ConstraintViolation(
                    code="GPU_LENGTH_EXCEEDED",
                    category="gpu",
                    message=f"GPU '{g.sku}' length ({g.specs['length_mm']}mm) exceeds Case clearance ({case.specs['max_gpu_length_mm']}mm).",
                    skus=[g.sku, case.sku],
                ))

    # Storage M.2 slots
    if mobo and storages:
        m2_qty = sum(q for s, q in storages if s.specs["form_factor"] == "M.2-2280")
        if m2_qty > mobo.specs["m2_slots"]:
            violations.append(ConstraintViolation(
                code="M2_SLOTS_EXCEEDED",
                category="storage",
                message=f"M.2 NVMe count ({m2_qty}) exceeds Motherboard M.2 slots ({mobo.specs['m2_slots']}).",
                skus=[mobo.sku] + [s.sku for s, _ in storages if s.specs["form_factor"] == "M.2-2280"],
            ))

    # PSU voltage & power headroom
    total_tdp = eng["base_platform_tdp_w"]
    if cpu:
        total_tdp += cpu.specs["tdp_w"]
    if cooler:
        total_tdp += cooler.specs["tdp_w"]
    for r, q in rams:
        total_tdp += r.specs["tdp_w"] * q
    for g, q in gpus:
        total_tdp += g.specs["tdp_w"] * q
    for s, q in storages:
        total_tdp += s.specs["tdp_w"] * q

    required_psu_w = int(math.ceil(total_tdp * eng["psu_headroom_multiplier"]))
    selected_psu_w = psu.specs["wattage_w"] if psu else 0

    if psu:
        if psu.specs["voltage_rating"] not in region_policy["required_voltage"]:
            violations.append(ConstraintViolation(
                code="PSU_VOLTAGE_INCOMPATIBLE",
                category="psu",
                message=f"PSU '{psu.sku}' voltage ({psu.specs['voltage_rating']}) not compliant for region '{draft.region}' ({region_policy['required_voltage']}).",
                skus=[psu.sku],
            ))
        if selected_psu_w < required_psu_w:
            violations.append(ConstraintViolation(
                code="PSU_WATTAGE_INSUFFICIENT",
                category="psu",
                message=f"PSU wattage ({selected_psu_w}W) < required 1.25x headroom ({required_psu_w}W for {total_tdp}W load).",
                skus=[psu.sku],
            ))

    # Regional minimum warranty years
    min_war = region_policy["min_warranty_years"]
    max_war_years = max((w.specs["coverage_years"] for w, _ in warranties), default=1)
    if max_war_years < min_war:
        violations.append(ConstraintViolation(
            code="REGIONAL_WARRANTY_INSUFFICIENT",
            category="warranty",
            message=f"Region '{draft.region}' requires at least {min_war}-year warranty coverage; configured max is {max_war_years} year(s).",
            skus=[w.sku for w, _ in warranties],
        ))

    return ValidationReport(
        valid=len(violations) == 0,
        violations=violations,
        total_tdp_per_system_w=total_tdp,
        required_psu_w=required_psu_w,
        selected_psu_w=selected_psu_w,
        active_categories=sorted(active_by_cat.keys()),
        config_hash=compute_config_hash(draft),
    )


def solve_configuration(req: SolverRequirements, store: CatalogStore) -> SolverResult:
    """Deterministic CSP solver finding the minimum-cost valid configuration meeting requirements."""
    policy = store.policy
    eng = policy["engineering_rules"]
    fees = policy["fees_and_tax"]

    if req.region not in fees:
        return SolverResult(
            feasible=False,
            infeasibility_reasons=[f"Unsupported region '{req.region}'."],
            relaxation_hints=["Use one of US, EU, APAC."],
        )

    region_pol = fees[req.region]
    reasons: list[str] = []
    hints: list[str] = []

    # Map pinned SKUs by category
    pinned_by_cat: dict[str, list[Component]] = {}
    for sku in req.pinned_skus:
        comp = store.get(sku)
        if comp is None:
            return SolverResult(
                feasible=False,
                infeasibility_reasons=[f"Pinned SKU '{sku}' not found in catalog."],
                relaxation_hints=["Verify SKU identifier against catalog search."],
            )
        if req.region not in comp.regions:
            return SolverResult(
                feasible=False,
                infeasibility_reasons=[f"Pinned SKU '{sku}' ({comp.name}) is unavailable in region '{req.region}'."],
                relaxation_hints=[f"Remove pinned SKU '{sku}' or change target region."],
            )
        pinned_by_cat.setdefault(comp.category, []).append(comp)

    # Candidate domains filtered by explicit requirements and pins
    def domain(cat: str) -> list[Component]:
        if cat in pinned_by_cat:
            return pinned_by_cat[cat]
        return store.by_category(cat, req.region)

    cpus = [
        c for c in domain("cpu")
        if (req.min_cpu_cores is None or c.specs["core_count"] >= req.min_cpu_cores)
        and (req.cpu_socket is None or c.specs["socket"] == req.cpu_socket)
        and (req.ram_type is None or req.ram_type in c.specs["supported_ram_types"])
        and (req.gpu_qty > 0 or req.headless_server or c.specs["has_igpu"])
    ]
    if not cpus:
        reasons.append("No CPU matches requested core count / socket / RAM / iGPU constraints.")
        hints.append("Lower min_cpu_cores, remove socket pin, or include a discrete GPU.")

    mobos = [
        m for m in domain("motherboard")
        if (req.cpu_socket is None or m.specs["socket"] == req.cpu_socket)
        and (req.ram_type is None or m.specs["ram_type"] == req.ram_type)
        and (req.form_factor is None or m.specs["form_factor"] == req.form_factor)
        and (m.specs["max_gpus"] >= req.gpu_qty)
    ]
    if not mobos:
        reasons.append("No motherboard matches requested socket / form factor / multi-GPU slot constraints.")
        hints.append("Use ATX/EATX form factor for dual-GPU setups or relax socket/RAM pins.")

    gpus: list[Component | None]
    if req.gpu_qty == 0:
        gpus = [None]
    else:
        gpu_pool = [
            g for g in domain("gpu")
            if (req.min_gpu_vram_gb is None or g.specs["vram_gb"] >= req.min_gpu_vram_gb)
            and (not req.require_cuda or g.specs["cuda_capable"])
        ]
        if not gpu_pool:
            reasons.append("No GPU satisfies requested VRAM / CUDA / region constraints.")
            hints.append("Lower min_gpu_vram_gb or relax CUDA requirement.")
        gpus = gpu_pool

    storages = [
        s for s in domain("storage")
        if (req.min_storage_gb is None or s.specs["capacity_gb"] >= req.min_storage_gb)
        and (not req.require_nvme or s.specs["storage_kind"] == "NVMe")
    ]
    if not storages:
        reasons.append("No storage SKU satisfies requested capacity / NVMe constraints.")
        hints.append("Lower min_storage_gb or allow SATA SSD.")

    min_war = max(region_pol["min_warranty_years"], req.min_warranty_years or 1)
    warranties = [w for w in domain("warranty") if w.specs["coverage_years"] >= min_war]
    if not warranties:
        reasons.append(f"No warranty plan satisfies minimum {min_war}-year coverage for region {req.region}.")
        hints.append("Use 2-year EU statutory or 3-year Enterprise SLA.")

    psus = [p for p in domain("psu") if p.specs["voltage_rating"] in region_pol["required_voltage"]]
    if not psus:
        reasons.append(f"No PSU complies with voltage rating for region '{req.region}'.")

    cases = [
        cs for cs in domain("case")
        if (req.form_factor is None or req.form_factor in cs.specs["supported_form_factors"])
    ]
    if not cases:
        reasons.append("No chassis supports the requested form factor.")

    coolers = domain("cooler")
    rams = [
        r for r in domain("memory")
        if (req.ram_type is None or r.specs["ram_type"] == req.ram_type)
    ]

    if reasons:
        return SolverResult(feasible=False, infeasibility_reasons=reasons, relaxation_hints=hints)

    # Sort all domains by ascending list_price for fast cost-optimal search
    best_cost: float | None = None
    best_draft: ConfigurationDraft | None = None
    best_report: ValidationReport | None = None

    # Pre-select cheapest valid storage and warranty (independent of socket/RAM)
    storage_choice = storages[0]
    warranty_choice = warranties[0]
    discount_factor = 1.0 - (req.quote_discount_pct / 100.0)

    # Limit outer search cleanly while remaining exact over cheapest viable candidates
    for cpu in cpus[:15]:
        compat_mobos = [
            m for m in mobos
            if m.specs["socket"] == cpu.specs["socket"]
            and m.specs["ram_type"] in cpu.specs["supported_ram_types"]
        ]
        if not compat_mobos:
            continue
        compat_coolers = [cl for cl in coolers if cl.specs["max_tdp_w"] >= cpu.specs["tdp_w"]]
        if not compat_coolers:
            continue

        for mobo in compat_mobos[:10]:
            # Find cheapest valid RAM (1 or 2 kits)
            ram_choice: tuple[Component, int] | None = None
            min_ram_cost = float("inf")
            for r in rams:
                if r.specs["ram_type"] != mobo.specs["ram_type"]:
                    continue
                for rq in (1, 2):
                    if r.specs["sticks"] * rq > mobo.specs["memory_slots"]:
                        continue
                    if r.specs["total_gb"] * rq > mobo.specs["max_memory_gb"]:
                        continue
                    if req.min_ram_gb is not None and r.specs["total_gb"] * rq < req.min_ram_gb:
                        continue
                    rc = r.list_price * rq
                    if rc < min_ram_cost:
                        min_ram_cost = rc
                        ram_choice = (r, rq)
            if ram_choice is None:
                continue

            compat_cases = [cs for cs in cases if mobo.specs["form_factor"] in cs.specs["supported_form_factors"]]
            if not compat_cases:
                continue

            for gpu in gpus[:15]:
                gpu_len = gpu.specs["length_mm"] if gpu else 0
                valid_cases = [cs for cs in compat_cases if cs.specs["max_gpu_length_mm"] >= gpu_len]
                if not valid_cases:
                    continue

                # Cheapest compatible (case, cooler) pair
                pair_choice: tuple[Component, Component] | None = None
                pair_cost = float("inf")
                for cs in valid_cases[:8]:
                    for cl in compat_coolers[:8]:
                        if cl.specs["cooler_type"] == "AIO" and cl.specs["radiator_mm"] > cs.specs["max_radiator_mm"]:
                            continue
                        pc = cs.list_price + cl.list_price
                        if pc < pair_cost:
                            pair_cost = pc
                            pair_choice = (cs, cl)
                if pair_choice is None:
                    continue

                case_choice, cooler_choice = pair_choice
                ram_comp, ram_qty = ram_choice

                total_tdp = (
                    eng["base_platform_tdp_w"]
                    + cpu.specs["tdp_w"]
                    + cooler_choice.specs["tdp_w"]
                    + ram_comp.specs["tdp_w"] * ram_qty
                    + (gpu.specs["tdp_w"] * req.gpu_qty if gpu else 0)
                    + storage_choice.specs["tdp_w"]
                )
                req_psu_w = int(math.ceil(total_tdp * eng["psu_headroom_multiplier"]))
                valid_psus = [p for p in psus if p.specs["wattage_w"] >= req_psu_w]
                if not valid_psus:
                    continue
                psu_choice = valid_psus[0]

                per_sys_list = (
                    cpu.list_price
                    + mobo.list_price
                    + ram_comp.list_price * ram_qty
                    + (gpu.list_price * req.gpu_qty if gpu else 0.0)
                    + psu_choice.list_price
                    + case_choice.list_price
                    + cooler_choice.list_price
                    + storage_choice.list_price
                    + warranty_choice.list_price
                )
                est_net_total = round(per_sys_list * req.system_qty * discount_factor, 2)

                if best_cost is not None and est_net_total > best_cost + 0.10 and round(req.quote_discount_pct, 4) == req.quote_discount_pct:
                    continue

                lines = [
                    QuoteLineInput(sku=cpu.sku, qty_per_system=1),
                    QuoteLineInput(sku=mobo.sku, qty_per_system=1),
                    QuoteLineInput(sku=ram_comp.sku, qty_per_system=ram_qty),
                    QuoteLineInput(sku=psu_choice.sku, qty_per_system=1),
                    QuoteLineInput(sku=case_choice.sku, qty_per_system=1),
                    QuoteLineInput(sku=cooler_choice.sku, qty_per_system=1),
                    QuoteLineInput(sku=storage_choice.sku, qty_per_system=1),
                    QuoteLineInput(sku=warranty_choice.sku, qty_per_system=1),
                ]
                if gpu is not None and req.gpu_qty > 0:
                    lines.append(QuoteLineInput(sku=gpu.sku, qty_per_system=req.gpu_qty))

                cand = ConfigurationDraft(
                    region=req.region,
                    system_qty=req.system_qty,
                    quote_discount_pct=req.quote_discount_pct,
                    headless_server=req.headless_server,
                    lines=lines,
                )
                rep = validate_configuration(cand, store)
                if rep.valid:
                    # The aggregate float estimate only prunes distant candidates.
                    # Up to nine lines at half a cent each plus final rounding.
                    from env.pricing_engine import compute_commercial_snapshot
                    exact = float(compute_commercial_snapshot(cand, store).configuration_net_total)
                    if best_cost is not None and exact >= best_cost:
                        continue
                    best_cost = exact
                    best_draft = cand
                    best_report = rep

    if best_draft is None or best_cost is None or best_report is None:
        return SolverResult(
            feasible=False,
            infeasibility_reasons=[
                "Cross-component constraints are mutually unsatisfiable (e.g., pinned socket/RAM/chassis clearance or PSU wattage)."
            ],
            relaxation_hints=[
                "Relax pinned component conflicts, switch to a larger ATX chassis, or reduce dual-GPU wattage load."
            ],
        )

    if req.max_budget_usd is not None and best_cost > req.max_budget_usd:
        return SolverResult(
            feasible=False,
            draft=best_draft,
            validation=best_report,
            estimated_net_total_usd=best_cost,
            infeasibility_reasons=[
                f"Minimum valid configuration costs ${best_cost:,.2f}, exceeding budget ${req.max_budget_usd:,.2f}."
            ],
            relaxation_hints=[
                f"Increase budget to at least ${best_cost:,.2f}, reduce GPU VRAM/count, or apply an approved discount."
            ],
        )

    return SolverResult(
        feasible=True,
        draft=best_draft,
        validation=best_report,
        estimated_net_total_usd=best_cost,
    )
