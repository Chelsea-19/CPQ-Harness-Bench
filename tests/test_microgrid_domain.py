"""Unit tests for Domain 2 (Industrial Microgrid CPQ) & domain-agnostic harness."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from env.domain_adapter import DomainWorkflowSession, MicrogridDomainAdapter
from env.models import ApprovalRole, ConfigurationDraft, QuoteLineInput, WorkflowStatus

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def mg() -> MicrogridDomainAdapter:
    return MicrogridDomainAdapter()


def test_microgrid_catalog_and_30_tasks_loaded(mg: MicrogridDomainAdapter):
    assert len(mg.store.all_components()) == 51
    tasks = json.loads((ROOT / "data" / "microgrid_tasks_30.json").read_text(encoding="utf-8"))
    assert tasks["task_count"] == 30
    assert all(v == 6 for v in tasks["bucket_counts"].values())


def test_microgrid_battery_bus_voltage_mismatch_rejected(mg: MicrogridDomainAdapter):
    res = mg.solve({"region": "US", "min_solar_kw": 8.0, "min_load_kw": 10.0, "min_backup_kwh": 10.0, "grid_phase": "1P"})
    assert res.feasible and res.draft is not None
    # Swap 48V battery for 400V HV battery
    for ln in res.draft.lines:
        if mg.store.get(ln.sku).category == "battery":  # type: ignore[union-attr]
            ln.sku = "MG-BAT-004"
    rep = mg.validate(res.draft)
    assert not rep.valid
    assert any(v.code == "BATTERY_BUS_VOLTAGE_MISMATCH" for v in rep.violations)


def test_microgrid_dc_overload_and_mounting_capacity_checked(mg: MicrogridDomainAdapter):
    res = mg.solve({"region": "US", "min_solar_kw": 8.0, "min_load_kw": 10.0, "grid_phase": "1P"})
    assert res.feasible and res.draft is not None
    for ln in res.draft.lines:
        if mg.store.get(ln.sku).category == "solar_panel":  # type: ignore[union-attr]
            ln.qty_per_system = 100  # Massive DC overload + exceeds mounting
    rep = mg.validate(res.draft)
    assert not rep.valid
    codes = {v.code for v in rep.violations}
    assert "INVERTER_DC_OVERLOAD" in codes
    assert "MOUNTING_CAPACITY_INSUFFICIENT" in codes


def test_microgrid_eu_grid_code_and_5y_sla_enforced(mg: MicrogridDomainAdapter):
    res = mg.solve({"region": "EU", "min_solar_kw": 10.0, "min_load_kw": 15.0, "grid_phase": "3P"})
    assert res.feasible and res.draft is not None
    assert mg.validate(res.draft).valid
    # Swap to UL-only inverter and 2Y warranty
    for ln in res.draft.lines:
        cat = mg.store.get(ln.sku).category  # type: ignore[union-attr]
        if cat == "inverter":
            ln.sku = "MG-INV-007"
        elif cat == "service_sla":
            ln.sku = "MG-SLA-001"
    rep = mg.validate(res.draft)
    codes = {v.code for v in rep.violations}
    assert "GRID_CODE_INCOMPATIBLE" in codes
    assert "REGIONAL_WARRANTY_INSUFFICIENT" in codes


def test_domain_agnostic_workflow_session_invalidation_on_microgrid(mg: MicrogridDomainAdapter):
    sess = DomainWorkflowSession(adapter=mg, session_id="mg-test")
    res = mg.solve({"region": "US", "min_solar_kw": 8.0, "min_load_kw": 10.0, "min_backup_kwh": 10.0, "grid_phase": "1P"})
    assert res.feasible and res.draft is not None
    sess.set_draft(res.draft)
    vp = sess.validate_and_price()
    assert vp["status"] == WorkflowStatus.VALIDATED.value
    assert sess.confirm_quote()["confirmed"] is True

    # Mutating inverter to qty=0 must invalidate confirmation and trigger REQUIRED_ZERO_QTY
    inv_sku = next(ln.sku for ln in res.draft.lines if mg.store.get(ln.sku).category == "inverter")  # type: ignore[union-attr]
    sess.update_line_quantity(inv_sku, 0)
    assert sess.status == WorkflowStatus.DRAFT
    vp2 = sess.validate_and_price()
    assert vp2["status"] == WorkflowStatus.BLOCKED.value
    assert any(v["code"] == "REQUIRED_ZERO_QTY" for v in vp2["validation"]["violations"])


def test_microgrid_hv_battery_triggers_technical_approval(mg: MicrogridDomainAdapter):
    res = mg.solve({"region": "US", "min_solar_kw": 20.0, "min_load_kw": 20.0, "min_backup_kwh": 30.0, "grid_phase": "3P"})
    assert res.feasible and res.draft is not None
    snap = mg.price(res.draft)
    roles = {a.role for a in mg.approvals(res.draft, snap)}
    assert ApprovalRole.TECHNICAL in roles
