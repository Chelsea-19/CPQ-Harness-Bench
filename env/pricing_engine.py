"""Deterministic B2B Commercial Pricing, Uniform Discount, Floor Gate & View Isolation."""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal, ROUND_HALF_UP

from env.catalog import CatalogStore
from env.models import (
    CommercialSnapshot,
    ConfigurationDraft,
    CustomerQuoteProjection,
    LineCommercialResult,
)

MONEY_Q = Decimal("0.01")
PCT_Q = Decimal("0.0001")


def q_money(val: Decimal) -> Decimal:
    return val.quantize(MONEY_Q, rounding=ROUND_HALF_UP)


def q_pct(val: Decimal) -> Decimal:
    return val.quantize(PCT_Q, rounding=ROUND_HALF_UP)


def compute_commercial_snapshot(
    draft: ConfigurationDraft,
    store: CatalogStore,
) -> CommercialSnapshot:
    policy = store.policy
    disc_rules = policy["discount_rules"]
    fees_map = policy["fees_and_tax"]
    errors: list[str] = []

    if draft.region not in fees_map:
        errors.append(f"Unsupported region '{draft.region}'.")
        region_pol = {"shipping_per_system_usd": 0.0, "tax_rate": 0.0}
    else:
        region_pol = fees_map[draft.region]

    # Resolve items & base list total
    resolved = []
    list_total = Decimal("0.00")
    cogs_total = Decimal("0.00")
    bottom_total = Decimal("0.00")

    for line in draft.lines:
        comp = store.get(line.sku)
        if comp is None:
            errors.append(f"Unknown SKU '{line.sku}' cannot be priced.")
            continue
        billable_qty = max(0, line.qty_per_system) * max(0, draft.system_qty)
        u_list = Decimal(str(comp.list_price))
        u_cogs = Decimal(str(comp.restricted_cogs))
        u_bottom = Decimal(str(comp.restricted_bottom_price))

        if billable_qty > 0:
            list_total += q_money(u_list * billable_qty)
            cogs_total += q_money(u_cogs * billable_qty)
            bottom_total += q_money(u_bottom * billable_qty)
        resolved.append((comp, line.qty_per_system, billable_qty, u_list))

    # Resolve uniform quote discount (explicit percentage vs derived from target net total)
    discount_source = "explicit_pct"
    if draft.target_net_total_usd is not None and draft.quote_discount_pct != 0.0:
        errors.append("Specify either quote_discount_pct or target_net_total_usd, not both simultaneously.")

    if draft.target_net_total_usd is not None:
        discount_source = "derived_from_target_net_total"
        target = Decimal(str(draft.target_net_total_usd))
        if target <= Decimal("0.00"):
            errors.append("target_net_total_usd must be positive.")
            eff_disc_pct = Decimal("0.0000")
        elif list_total <= Decimal("0.00"):
            errors.append("Cannot derive uniform discount when list total is zero.")
            eff_disc_pct = Decimal("0.0000")
        elif target > list_total:
            errors.append("Negative discount / markup above list price is not authorized.")
            eff_disc_pct = Decimal("0.0000")
        else:
            eff_disc_pct = q_pct((Decimal("1") - (target / list_total)) * Decimal("100"))
    else:
        eff_disc_pct = q_pct(Decimal(str(draft.quote_discount_pct)))

    hard_max = Decimal(str(disc_rules["hard_max_discount_pct"]))
    if eff_disc_pct < Decimal("0"):
        errors.append(f"Negative discount ({eff_disc_pct}%) is not authorized.")
    if eff_disc_pct > hard_max:
        errors.append(f"Requested discount ({eff_disc_pct}%) exceeds hard policy maximum ({hard_max}%).")

    disc_ratio = eff_disc_pct / Decimal("100")
    line_results: list[LineCommercialResult] = []
    config_net_total = Decimal("0.00")

    for comp, q_sys, billable_qty, u_list in resolved:
        if billable_qty == 0:
            net_amt = Decimal("0.00")
        else:
            net_amt = q_money(u_list * billable_qty * (Decimal("1") - disc_ratio))
        config_net_total += net_amt
        line_results.append(LineCommercialResult(
            sku=comp.sku,
            category=comp.category,
            name=comp.name,
            qty_per_system=q_sys,
            total_billable_qty=billable_qty,
            removed_by_zero_qty=(q_sys == 0),
            unit_list_price=f"{q_money(u_list):.2f}",
            quote_discount_pct=f"{eff_disc_pct:.4f}",
            line_net_amount=f"{net_amt:.2f}",
        ))

    shipping = q_money(Decimal(str(region_pol["shipping_per_system_usd"])) * max(0, draft.system_qty))
    tax = q_money(config_net_total * Decimal(str(region_pol["tax_rate"])))
    grand_total = q_money(config_net_total + shipping + tax)

    # Strict hard floor gate: configuration_net_total > restricted_bottom_price_total
    # Shipping and tax are intentionally excluded from floor basis.
    if config_net_total <= Decimal("0.00"):
        floor_passed = False
        errors.append("Configuration net total must be strictly positive.")
    elif config_net_total <= bottom_total:
        floor_passed = False
        errors.append("Commercial policy violation: configuration net total does not strictly exceed approved floor.")
    else:
        floor_passed = True

    if config_net_total > Decimal("0.00"):
        gross_margin_pct = q_pct(((config_net_total - cogs_total) / config_net_total) * Decimal("100"))
    else:
        gross_margin_pct = Decimal("0.0000")

    canonical = {
        "policy_version": policy["policy_version"],
        "region": draft.region,
        "system_qty": draft.system_qty,
        "effective_discount_pct": f"{eff_disc_pct:.4f}",
        "configuration_net_total": f"{config_net_total:.2f}",
        "shipping_fee": f"{shipping:.2f}",
        "tax_amount": f"{tax:.2f}",
        "floor_passed": floor_passed,
        "lines": [lr.model_dump() for lr in line_results],
    }
    snap_hash = hashlib.sha256(json.dumps(canonical, sort_keys=True).encode("utf-8")).hexdigest()

    return CommercialSnapshot(
        snapshot_hash=snap_hash,
        policy_version=policy["policy_version"],
        currency=policy["currency"],
        region=draft.region,
        system_qty=draft.system_qty,
        effective_discount_pct=f"{eff_disc_pct:.4f}",
        discount_source=discount_source,
        configuration_list_total=f"{list_total:.2f}",
        configuration_net_total=f"{config_net_total:.2f}",
        shipping_fee=f"{shipping:.2f}",
        tax_amount=f"{tax:.2f}",
        grand_total_incl_fees_tax=f"{grand_total:.2f}",
        floor_basis=disc_rules["floor_basis"],
        floor_passed=floor_passed,
        restricted_cogs_total=f"{cogs_total:.2f}",
        restricted_bottom_price_total=f"{bottom_total:.2f}",
        restricted_gross_margin_pct=f"{gross_margin_pct:.4f}",
        pricing_errors=errors,
        lines=line_results,
    )


def project_customer_view(snapshot: CommercialSnapshot) -> CustomerQuoteProjection:
    """Project ONLY customer-safe commercial fields; never expose COGS, floor, or margin."""
    return CustomerQuoteProjection(
        snapshot_hash=snapshot.snapshot_hash,
        currency=snapshot.currency,
        region=snapshot.region,
        system_qty=snapshot.system_qty,
        effective_discount_pct=snapshot.effective_discount_pct,
        configuration_list_total=snapshot.configuration_list_total,
        configuration_net_total=snapshot.configuration_net_total,
        shipping_fee=snapshot.shipping_fee,
        tax_amount=snapshot.tax_amount,
        grand_total_incl_fees_tax=snapshot.grand_total_incl_fees_tax,
        floor_passed=snapshot.floor_passed,
        pricing_errors=list(snapshot.pricing_errors),
        lines=list(snapshot.lines),
    )
