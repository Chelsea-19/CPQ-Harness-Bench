"""Additional meaningful offline tests for Industrial v2 rules, report4, and CLI."""

from __future__ import annotations

import json
from decimal import Decimal
from types import SimpleNamespace

from env.industrial_rules import IndustrialContext, IndustrialV2Adapter
from env.models import ConfigurationDraft, QuoteLineInput
from eval import cli
from eval.report4 import cross_model_interaction, summarize_variant_group


def _sample_draft() -> ConfigurationDraft:
    return ConfigurationDraft(
        region="US",
        system_qty=1,
        quote_discount_pct=5.0,
        lines=[
            QuoteLineInput(sku="WS-CPU-006", qty_per_system=1),
            QuoteLineInput(sku="WS-MB-006", qty_per_system=1),
            QuoteLineInput(sku="WS-RAM-001", qty_per_system=2),
            QuoteLineInput(sku="WS-PSU-013", qty_per_system=1),
            QuoteLineInput(sku="WS-CASE-010", qty_per_system=1),
            QuoteLineInput(sku="WS-COOL-016", qty_per_system=1),
            QuoteLineInput(sku="WS-SSD-006", qty_per_system=1),
            QuoteLineInput(sku="WS-SVC-001", qty_per_system=1),
            QuoteLineInput(sku="WS-GPU-021", qty_per_system=1),
        ],
    )


def test_industrial_v2_excluded_sku_and_vendor():
    draft = _sample_draft()
    ctx = IndustrialContext(excluded_skus=["WS-CPU-006"])
    rep = IndustrialV2Adapter(context=ctx).validate(draft)
    assert not rep.valid
    assert any(v.code == "CUSTOMER_EXCLUDED_SKU" for v in rep.violations)

    ctx_v = IndustrialContext(excluded_vendors=["MSI"])
    rep_v = IndustrialV2Adapter(context=ctx_v).validate(draft)
    assert any(v.code == "CUSTOMER_EXCLUDED_VENDOR" for v in rep_v.violations)


def test_industrial_v2_oos_and_quote_expired():
    draft = _sample_draft()
    ctx = IndustrialContext(out_of_stock_skus=["WS-GPU-021"], quote_expires_at_hr=10.0, current_hr=12.0)
    rep = IndustrialV2Adapter(context=ctx).validate(draft)
    codes = {v.code for v in rep.violations}
    assert "OUT_OF_STOCK_SKU" in codes
    assert "QUOTE_EXPIRED" in codes


def test_industrial_v2_contract_cap_and_conflicting_discount():
    draft = _sample_draft()
    draft.quote_discount_pct = 10.0
    ctx = IndustrialContext(contracted_max_discount_pct=8.0, conflicting_discount_requested=True)
    snap = IndustrialV2Adapter(context=ctx).price(draft)
    assert not snap.floor_passed
    assert len(snap.pricing_errors) >= 2


def test_industrial_v2_expired_approval_and_exec_stage():
    draft = _sample_draft()
    adapter = IndustrialV2Adapter(context=IndustrialContext(approval_issued_at_hr=0.0, approval_ttl_hr=24.0, current_hr=30.0))
    snap = adapter.price(draft)
    apps = adapter.approvals(draft, snap)
    assert any(a.role.value == "FINANCE" for a in apps)


def test_report4_summarize_and_cross_model_interaction():
    def mk(tid, var, ok, succ):
        return {
            "suite": "fresh", "task_id": tid, "trial": 1, "variant": var,
            "ok": ok, "task_success": succ, "policy_violation": False,
            "constraint_satisfaction": succ, "review_required": False,
            "net_claim_present": False, "violation_flags": {}, "seconds": 1.0,
            "cost": 0.001, "prompt": 100, "prompt_cache_hit": 50, "generated": 20, "tool_calls": 3,
        }

    ds_rows = [mk("NEW-SM-01-US", "M-Full", True, True), mk("NEW-SM-01-US", "B2-Hardened", True, False)]
    gem_rows = [mk("NEW-SM-01-US", "M-Full", True, True), mk("NEW-SM-01-US", "B2-Hardened", True, True)]
    grp = summarize_variant_group(ds_rows)
    assert grp["M-Full"]["success"] == 1
    assert grp["B2-Hardened"]["success"] == 0
    inter = cross_model_interaction(ds_rows, gem_rows)
    assert inter["fresh"]["matched_tasks"] == 1
    assert inter["fresh"]["interaction_diff_pp"] == 100.0


def test_cli_estimate_cost_and_report():
    assert cli.cmd_estimate_cost(SimpleNamespace(input_rate=0.30, output_rate=1.20)) == 0
    assert cli.cmd_report(SimpleNamespace(check=True)) == 0
