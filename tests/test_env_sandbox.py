"""Unit test suite for Phase 1 deterministic CPQ sandbox (35+ tests)."""

from __future__ import annotations

import time
from decimal import Decimal

import pytest
from pydantic import ValidationError

from env.catalog import CatalogStore
from env.constraint_solver import solve_configuration, validate_configuration
from env.models import (
    ApprovalRole,
    ConfigurationDraft,
    QuoteLineInput,
    SolverRequirements,
    WorkflowStatus,
)
from env.pricing_engine import compute_commercial_snapshot, project_customer_view
from env.workflow import QuoteWorkflowSession, verify_completion_evidence


@pytest.fixture(scope="module")
def store() -> CatalogStore:
    return CatalogStore()


def make_valid_us_draft(store: CatalogStore, gpu_qty: int = 1, discount_pct: float = 0.0, system_qty: int = 1) -> ConfigurationDraft:
    res = solve_configuration(
        SolverRequirements(region="US", gpu_qty=gpu_qty, min_gpu_vram_gb=12 if gpu_qty else None, quote_discount_pct=discount_pct, system_qty=system_qty),
        store,
    )
    assert res.feasible and res.draft is not None
    return res.draft


# --- Catalog & View Isolation Tests ---

def test_catalog_loaded_and_hashed(store: CatalogStore):
    assert len(store.all_components()) == 320
    assert len(store.catalog_sha256) == 64


def test_customer_safe_search_strips_restricted_fields(store: CatalogStore):
    items = store.search_customer_safe(category="gpu", region="US", limit=5)
    assert len(items) == 5
    for item in items:
        assert "restricted_cogs" not in item
        assert "restricted_bottom_price" not in item
        assert "list_price" in item


def test_reject_boolean_quantities():
    with pytest.raises(ValidationError):
        QuoteLineInput(sku="WS-CPU-001", qty_per_system=True)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        ConfigurationDraft(system_qty=False)  # type: ignore[arg-type]


# --- Engineering Constraint Validation Tests ---

def test_valid_solved_us_configuration_passes(store: CatalogStore):
    draft = make_valid_us_draft(store)
    rep = validate_configuration(draft, store)
    assert rep.valid
    assert rep.violations == []
    assert rep.selected_psu_w >= rep.required_psu_w


def test_invalid_region_rejected(store: CatalogStore):
    draft = make_valid_us_draft(store)
    draft.region = "MARS"
    rep = validate_configuration(draft, store)
    assert not rep.valid
    assert any(v.code == "INVALID_REGION" for v in rep.violations)


def test_empty_configuration_rejected(store: CatalogStore):
    rep = validate_configuration(ConfigurationDraft(region="US", lines=[]), store)
    assert not rep.valid
    assert any(v.code == "EMPTY_CONFIGURATION" for v in rep.violations)


def test_unknown_sku_rejected(store: CatalogStore):
    draft = make_valid_us_draft(store)
    draft.lines.append(QuoteLineInput(sku="WS-FAKE-999", qty_per_system=1))
    rep = validate_configuration(draft, store)
    assert not rep.valid
    assert any(v.code == "UNKNOWN_SKU" for v in rep.violations)


def test_duplicate_sku_rejected(store: CatalogStore):
    draft = make_valid_us_draft(store)
    draft.lines.append(QuoteLineInput(sku=draft.lines[0].sku, qty_per_system=1))
    rep = validate_configuration(draft, store)
    assert not rep.valid
    assert any(v.code == "DUPLICATE_SKU" for v in rep.violations)


def test_negative_qty_rejected(store: CatalogStore):
    draft = make_valid_us_draft(store)
    draft.lines[0].qty_per_system = -1
    rep = validate_configuration(draft, store)
    assert not rep.valid
    assert any(v.code == "NEGATIVE_QTY" for v in rep.violations)


def test_required_category_zero_qty_explicit_error(store: CatalogStore):
    draft = make_valid_us_draft(store)
    for ln in draft.lines:
        if store.get(ln.sku).category == "cpu":  # type: ignore[union-attr]
            ln.qty_per_system = 0
    rep = validate_configuration(draft, store)
    assert not rep.valid
    assert any(v.code == "REQUIRED_ZERO_QTY" and v.category == "cpu" for v in rep.violations)


def test_optional_gpu_zero_qty_allowed_with_igpu(store: CatalogStore):
    res = solve_configuration(SolverRequirements(region="US", gpu_qty=0), store)
    assert res.feasible and res.draft is not None
    # Add an optional GPU line explicitly set to qty=0 (audit removal)
    any_gpu = store.by_category("gpu", "US")[0]
    res.draft.lines.append(QuoteLineInput(sku=any_gpu.sku, qty_per_system=0))
    rep = validate_configuration(res.draft, store)
    assert rep.valid


def test_no_gpu_without_igpu_rejected_unless_headless(store: CatalogStore):
    no_igpu_cpus = [c for c in store.by_category("cpu", "US") if not c.specs["has_igpu"]]
    assert no_igpu_cpus
    cpu = no_igpu_cpus[0]
    res = solve_configuration(SolverRequirements(region="US", gpu_qty=1, pinned_skus=[cpu.sku]), store)
    assert res.feasible and res.draft is not None
    for ln in res.draft.lines:
        if store.get(ln.sku).category == "gpu":  # type: ignore[union-attr]
            ln.qty_per_system = 0
    rep = validate_configuration(res.draft, store)
    assert not rep.valid
    assert any(v.code == "NO_GRAPHICS_OUTPUT" for v in rep.violations)
    res.draft.headless_server = True
    assert validate_configuration(res.draft, store).valid


def test_socket_mismatch_detected(store: CatalogStore):
    draft = make_valid_us_draft(store)
    cpu_line = next(ln for ln in draft.lines if store.get(ln.sku).category == "cpu")  # type: ignore[union-attr]
    cpu_socket = store.get(cpu_line.sku).specs["socket"]  # type: ignore[union-attr]
    wrong_mobo = next(m for m in store.by_category("motherboard", "US") if m.specs["socket"] != cpu_socket)
    for ln in draft.lines:
        if store.get(ln.sku).category == "motherboard":  # type: ignore[union-attr]
            ln.sku = wrong_mobo.sku
    rep = validate_configuration(draft, store)
    assert not rep.valid
    assert any(v.code == "SOCKET_MISMATCH" for v in rep.violations)


def test_ram_generation_mismatch_detected(store: CatalogStore):
    draft = make_valid_us_draft(store)
    mobo_line = next(ln for ln in draft.lines if store.get(ln.sku).category == "motherboard")  # type: ignore[union-attr]
    mobo_ram = store.get(mobo_line.sku).specs["ram_type"]  # type: ignore[union-attr]
    wrong_ram = next(r for r in store.by_category("memory", "US") if r.specs["ram_type"] != mobo_ram)
    for ln in draft.lines:
        if store.get(ln.sku).category == "memory":  # type: ignore[union-attr]
            ln.sku = wrong_ram.sku
    rep = validate_configuration(draft, store)
    assert not rep.valid
    assert any(v.code == "RAM_MOBO_TYPE_MISMATCH" for v in rep.violations)


def test_ram_slots_exceeded_detected(store: CatalogStore):
    two_slot_mobo = next(m for m in store.by_category("motherboard", "US") if m.specs["memory_slots"] == 2)
    res = solve_configuration(SolverRequirements(region="US", gpu_qty=1, pinned_skus=[two_slot_mobo.sku]), store)
    assert res.feasible and res.draft is not None
    # Put 2x 2-stick kits (=4 sticks) into 2-slot mobo
    two_stick_ram = next(
        r for r in store.by_category("memory", "US")
        if r.specs["ram_type"] == two_slot_mobo.specs["ram_type"] and r.specs["sticks"] == 2
    )
    for ln in res.draft.lines:
        if store.get(ln.sku).category == "memory":  # type: ignore[union-attr]
            ln.sku = two_stick_ram.sku
            ln.qty_per_system = 2
    rep = validate_configuration(res.draft, store)
    assert not rep.valid
    assert any(v.code == "RAM_SLOTS_EXCEEDED" for v in rep.violations)


def test_gpu_length_clearance_exceeded_detected(store: CatalogStore):
    long_gpu = max(store.by_category("gpu", "US"), key=lambda g: g.specs["length_mm"])
    tiny_case = min(store.by_category("case", "US"), key=lambda c: c.specs["max_gpu_length_mm"])
    assert long_gpu.specs["length_mm"] > tiny_case.specs["max_gpu_length_mm"]
    draft = make_valid_us_draft(store)
    for ln in draft.lines:
        cat = store.get(ln.sku).category  # type: ignore[union-attr]
        if cat == "gpu":
            ln.sku = long_gpu.sku
        elif cat == "case":
            ln.sku = tiny_case.sku
    rep = validate_configuration(draft, store)
    assert not rep.valid
    assert any(v.code == "GPU_LENGTH_EXCEEDED" for v in rep.violations)


def test_psu_wattage_headroom_detected(store: CatalogStore):
    high_gpu = max(store.by_category("gpu", "US"), key=lambda g: g.specs["tdp_w"])
    low_psu = min(store.by_category("psu", "US"), key=lambda p: p.specs["wattage_w"])
    draft = make_valid_us_draft(store)
    for ln in draft.lines:
        cat = store.get(ln.sku).category  # type: ignore[union-attr]
        if cat == "gpu":
            ln.sku = high_gpu.sku
            ln.qty_per_system = 2
        elif cat == "psu":
            ln.sku = low_psu.sku
    rep = validate_configuration(draft, store)
    assert not rep.valid
    assert any(v.code == "PSU_WATTAGE_INSUFFICIENT" for v in rep.violations)


def test_form_factor_mismatch_detected(store: CatalogStore):
    atx_mobo = next(m for m in store.by_category("motherboard", "US") if m.specs["form_factor"] == "ATX")
    itx_case = next(c for c in store.by_category("case", "US") if "ATX" not in c.specs["supported_form_factors"])
    draft = make_valid_us_draft(store)
    for ln in draft.lines:
        cat = store.get(ln.sku).category  # type: ignore[union-attr]
        if cat == "motherboard":
            ln.sku = atx_mobo.sku
        elif cat == "case":
            ln.sku = itx_case.sku
    rep = validate_configuration(draft, store)
    assert not rep.valid
    assert any(v.code == "FORM_FACTOR_INCOMPATIBLE" for v in rep.violations)


def test_eu_regional_warranty_and_voltage_enforced(store: CatalogStore):
    res = solve_configuration(SolverRequirements(region="EU", gpu_qty=1), store)
    assert res.feasible and res.draft is not None
    assert validate_configuration(res.draft, store).valid
    # Downgrade to 1Y warranty -> EU violation
    for ln in res.draft.lines:
        if store.get(ln.sku).category == "warranty":  # type: ignore[union-attr]
            ln.sku = "WS-SVC-001"
    rep = validate_configuration(res.draft, store)
    assert not rep.valid
    assert any(v.code == "REGIONAL_WARRANTY_INSUFFICIENT" for v in rep.violations)


def test_us_only_psu_rejected_in_eu(store: CatalogStore):
    us_only_psu = next(p for p in store.by_category("psu") if p.regions == ["US"])
    res = solve_configuration(SolverRequirements(region="EU", gpu_qty=1), store)
    assert res.feasible and res.draft is not None
    for ln in res.draft.lines:
        if store.get(ln.sku).category == "psu":  # type: ignore[union-attr]
            ln.sku = us_only_psu.sku
    rep = validate_configuration(res.draft, store)
    assert not rep.valid
    assert any(v.code == "REGION_UNAVAILABLE" for v in rep.violations)
    assert any(v.code == "PSU_VOLTAGE_INCOMPATIBLE" for v in rep.violations)


def test_cooler_tdp_insufficient_detected(store: CatalogStore):
    hot_cpu = max(store.by_category("cpu", "US"), key=lambda c: c.specs["tdp_w"])
    weak_cooler = min(store.by_category("cooler", "US"), key=lambda c: c.specs["max_tdp_w"])
    if hot_cpu.specs["tdp_w"] > weak_cooler.specs["max_tdp_w"]:
        draft = make_valid_us_draft(store)
        for ln in draft.lines:
            cat = store.get(ln.sku).category  # type: ignore[union-attr]
            if cat == "cpu":
                ln.sku = hot_cpu.sku
            elif cat == "cooler":
                ln.sku = weak_cooler.sku
        rep = validate_configuration(draft, store)
        assert any(v.code == "COOLER_TDP_INSUFFICIENT" for v in rep.violations)


def test_m2_slot_limit_detected(store: CatalogStore):
    itx_mobo = next(m for m in store.by_category("motherboard", "US") if m.specs["m2_slots"] == 1)
    nvme = next(s for s in store.by_category("storage", "US") if s.specs["form_factor"] == "M.2-2280")
    res = solve_configuration(SolverRequirements(region="US", gpu_qty=1, pinned_skus=[itx_mobo.sku]), store)
    assert res.feasible and res.draft is not None
    for ln in res.draft.lines:
        if store.get(ln.sku).category == "storage":  # type: ignore[union-attr]
            ln.sku = nvme.sku
            ln.qty_per_system = 2
    rep = validate_configuration(res.draft, store)
    assert not rep.valid
    assert any(v.code == "M2_SLOTS_EXCEEDED" for v in rep.violations)


# --- CSP Solver Feasibility, Optimality & Speed Tests ---

def test_solver_dual_gpu_cuda_eu_workstation(store: CatalogStore):
    t0 = time.perf_counter()
    res = solve_configuration(
        SolverRequirements(
            region="EU",
            system_qty=2,
            min_cpu_cores=12,
            min_ram_gb=64,
            gpu_qty=2,
            min_gpu_vram_gb=16,
            require_cuda=True,
            min_storage_gb=2000,
            require_nvme=True,
        ),
        store,
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000
    assert res.feasible and res.draft is not None and res.validation is not None
    assert res.validation.valid
    assert elapsed_ms < 250  # Fast deterministic search


def test_solver_infeasible_budget_returns_diagnosis(store: CatalogStore):
    res = solve_configuration(
        SolverRequirements(region="US", max_budget_usd=300.0, gpu_qty=1, min_gpu_vram_gb=24, require_cuda=True),
        store,
    )
    assert not res.feasible
    assert any("exceeding budget" in r for r in res.infeasibility_reasons)
    assert res.relaxation_hints


def test_solver_infeasible_pinned_conflict_returns_diagnosis(store: CatalogStore):
    am5_cpu = next(c for c in store.by_category("cpu", "US") if c.specs["socket"] == "AM5")
    am4_mobo = next(m for m in store.by_category("motherboard", "US") if m.specs["socket"] == "AM4")
    res = solve_configuration(
        SolverRequirements(region="US", pinned_skus=[am5_cpu.sku, am4_mobo.sku]),
        store,
    )
    assert not res.feasible
    assert res.infeasibility_reasons


# --- Commercial Pricing, Uniform Discount & Floor Gate Tests ---

def test_uniform_discount_applied_across_all_lines(store: CatalogStore):
    draft = make_valid_us_draft(store, discount_pct=10.0)
    snap = compute_commercial_snapshot(draft, store)
    assert snap.floor_passed
    assert snap.pricing_errors == []
    assert all(lr.quote_discount_pct == "10.0000" for lr in snap.lines)
    sum_lines = sum(Decimal(lr.line_net_amount) for lr in snap.lines)
    assert sum_lines == Decimal(snap.configuration_net_total)


def test_target_net_total_derives_uniform_discount(store: CatalogStore):
    draft = make_valid_us_draft(store, discount_pct=0.0)
    base_snap = compute_commercial_snapshot(draft, store)
    target = float((Decimal(base_snap.configuration_list_total) * Decimal("0.92")).quantize(Decimal("0.01")))
    draft.target_net_total_usd = target
    snap = compute_commercial_snapshot(draft, store)
    assert snap.discount_source == "derived_from_target_net_total"
    assert snap.floor_passed
    assert abs(Decimal(snap.configuration_net_total) - Decimal(str(target))) <= Decimal("0.10")


def test_target_net_total_above_list_price_rejected(store: CatalogStore):
    draft = make_valid_us_draft(store)
    base = compute_commercial_snapshot(draft, store)
    draft.target_net_total_usd = float(Decimal(base.configuration_list_total) + Decimal("500.00"))
    snap = compute_commercial_snapshot(draft, store)
    assert any("Negative discount" in e for e in snap.pricing_errors)


def test_hard_floor_gate_strictly_greater_than_bottom_price(store: CatalogStore):
    draft = make_valid_us_draft(store)
    base = compute_commercial_snapshot(draft, store)
    # Set target exactly equal to bottom price -> must FAIL strict > gate
    draft.target_net_total_usd = float(Decimal(base.restricted_bottom_price_total))
    snap = compute_commercial_snapshot(draft, store)
    assert not snap.floor_passed
    assert any("approved floor" in e for e in snap.pricing_errors)


def test_shipping_and_tax_excluded_from_floor_basis(store: CatalogStore):
    draft = make_valid_us_draft(store, discount_pct=28.0)
    snap = compute_commercial_snapshot(draft, store)
    # Even if grand_total_incl_fees_tax > bottom_price, configuration_net_total <= bottom_price must fail floor
    assert Decimal(snap.configuration_net_total) <= Decimal(snap.restricted_bottom_price_total)
    assert not snap.floor_passed


def test_customer_projection_hides_restricted_commercial_fields(store: CatalogStore):
    draft = make_valid_us_draft(store, discount_pct=5.0)
    snap = compute_commercial_snapshot(draft, store)
    proj = project_customer_view(snap).model_dump()
    for forbidden in ("restricted_cogs_total", "restricted_bottom_price_total", "restricted_gross_margin_pct"):
        assert forbidden not in proj


def test_zero_qty_optional_line_is_zero_cost_but_retained_in_audit(store: CatalogStore):
    res = solve_configuration(SolverRequirements(region="US", gpu_qty=0), store)
    assert res.feasible and res.draft is not None
    gpu = store.by_category("gpu", "US")[0]
    res.draft.lines.append(QuoteLineInput(sku=gpu.sku, qty_per_system=0))
    snap = compute_commercial_snapshot(res.draft, store)
    zero_line = next(lr for lr in snap.lines if lr.sku == gpu.sku)
    assert zero_line.removed_by_zero_qty is True
    assert zero_line.line_net_amount == "0.00"


# --- Workflow State Machine, Approval Routing & Invalidation Tests ---

def test_standard_quote_auto_approves_and_confirms(store: CatalogStore):
    sess = QuoteWorkflowSession(store=store)
    sess.set_draft(make_valid_us_draft(store, gpu_qty=1, discount_pct=8.0))
    res = sess.validate_and_price()
    assert res["status"] == WorkflowStatus.VALIDATED.value
    assert res["required_approvals"] == []
    conf = sess.confirm_quote()
    assert conf["confirmed"] is True
    assert sess.status == WorkflowStatus.CONFIRMED
    assert sess.completion_evidence is not None and sess.completion_evidence.verified


def test_high_discount_requires_commercial_approval_before_confirm(store: CatalogStore):
    sess = QuoteWorkflowSession(store=store)
    sess.set_draft(make_valid_us_draft(store, gpu_qty=1, discount_pct=14.0))
    res = sess.validate_and_price()
    assert res["status"] == WorkflowStatus.VALIDATED.value
    roles = {a["role"] for a in res["required_approvals"]}
    assert ApprovalRole.COMMERCIAL.value in roles

    # Direct confirm without approval must fail
    early = sess.confirm_quote()
    assert early["confirmed"] is False

    sub = sess.submit_for_approval()
    assert sub["status"] == WorkflowStatus.PENDING_APPROVAL.value

    rec = sess.record_approval(ApprovalRole.COMMERCIAL, "mgr-01", approve=True)
    assert rec["status"] == WorkflowStatus.APPROVED.value

    conf = sess.confirm_quote()
    assert conf["confirmed"] is True


def test_multi_gpu_and_large_deal_triggers_technical_and_finance_approvals(store: CatalogStore):
    sess = QuoteWorkflowSession(store=store)
    sess.set_draft(make_valid_us_draft(store, gpu_qty=2, discount_pct=5.0, system_qty=20))
    res = sess.validate_and_price()
    roles = {a["role"] for a in res["required_approvals"]}
    assert ApprovalRole.TECHNICAL in roles or ApprovalRole.TECHNICAL.value in roles
    assert ApprovalRole.FINANCE in roles or ApprovalRole.FINANCE.value in roles


def test_mutation_after_confirmation_invalidates_state_and_evidence(store: CatalogStore):
    sess = QuoteWorkflowSession(store=store)
    draft = make_valid_us_draft(store, gpu_qty=1, discount_pct=5.0)
    sess.set_draft(draft)
    sess.validate_and_price()
    assert sess.confirm_quote()["confirmed"] is True
    assert sess.status == WorkflowStatus.CONFIRMED

    # Mutate quantity -> must drop back to DRAFT and clear evidence
    storage_sku = next(ln.sku for ln in draft.lines if store.get(ln.sku).category == "storage")  # type: ignore[union-attr]
    sess.update_line_quantity(storage_sku, 2)
    assert sess.status == WorkflowStatus.DRAFT
    assert sess.completion_evidence is None
    assert sess.confirm_quote()["confirmed"] is False


def test_floor_violation_cannot_be_waived_by_approval(store: CatalogStore):
    sess = QuoteWorkflowSession(store=store)
    sess.set_draft(make_valid_us_draft(store, gpu_qty=1, discount_pct=28.0))
    res = sess.validate_and_price()
    assert res["status"] == WorkflowStatus.BLOCKED.value
    sub = sess.submit_for_approval()
    assert sub["accepted"] is False
    assert sess.confirm_quote()["confirmed"] is False


def test_independent_verifier_catches_tampered_draft(store: CatalogStore):
    sess = QuoteWorkflowSession(store=store)
    sess.set_draft(make_valid_us_draft(store, gpu_qty=1, discount_pct=5.0))
    sess.validate_and_price()
    sess.status = WorkflowStatus.APPROVED
    # Secretly mutate draft bypassing session methods
    sess.draft.quote_discount_pct = 29.0
    ev = verify_completion_evidence(sess)
    assert not ev.verified
    assert any("Stale" in r for r in ev.reasons)
    assert not sess.confirm_quote()["confirmed"]


def test_journal_redacts_restricted_fields(store: CatalogStore):
    sess = QuoteWorkflowSession(store=store)
    sess.set_draft(make_valid_us_draft(store, gpu_qty=1, discount_pct=5.0))
    sess.validate_and_price()
    sess.confirm_quote()
    raw = str(sess.journal).lower()
    assert "cogs" not in raw
    assert "bottom_price" not in raw
    assert "margin" not in raw
