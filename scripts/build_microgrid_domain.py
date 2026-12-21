"""Build Domain 2 (Industrial Solar + Battery Microgrid CPQ) catalog, policy, and 30 stratified tasks.

Structurally distinct physics/constraints from Domain 1 (Workstation Hardware) to
empirically validate zero-shot cross-domain generalization of the Governed Harness.
"""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"


def q2(v: float) -> float:
    return float(Decimal(str(v)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def synth_comm(sku: str, list_price: float, cat: str) -> dict[str, float]:
    h = hashlib.sha256(sku.encode("utf-8")).digest()
    jitter = (h[0] % 7) / 100.0
    base_cost = {
        "solar_panel": 0.68,
        "inverter": 0.70,
        "battery": 0.74,
        "mounting": 0.56,
        "ems_controller": 0.60,
        "service_sla": 0.35,
    }[cat]
    cr = min(0.82, base_cost + jitter * 0.4)
    fr = min(0.88, max(cr + 0.08, 0.79))
    return {
        "list_price": q2(list_price),
        "restricted_cogs": q2(list_price * cr),
        "restricted_bottom_price": q2(list_price * fr),
    }


def build_microgrid_catalog_and_policy() -> tuple[dict[str, Any], dict[str, Any]]:
    policy: dict[str, Any] = {
        "policy_version": "1.0.0",
        "domain": "industrial_microgrid",
        "currency": "USD",
        "rounding_mode": "ROUND_HALF_UP",
        "discount_rules": {
            "uniform_quote_discount": True,
            "sales_rep_max_discount_pct": 12.0,
            "commercial_approval_threshold_pct": 12.0,
            "finance_approval_threshold_pct": 18.0,
            "hard_max_discount_pct": 30.0,
            "large_deal_finance_threshold_usd": 25000.0,
            "strict_above_bottom_price": True,
            "floor_basis": "equipment_and_sla_excl_freight_tax",
        },
        "fees_and_tax": {
            "US": {"shipping_per_system_usd": 450.0, "tax_rate": 0.08, "min_warranty_years": 2, "required_grid_code": "UL-1741-SA"},
            "EU": {"shipping_per_system_usd": 520.0, "tax_rate": 0.19, "min_warranty_years": 5, "required_grid_code": "VDE-AR-N-4105"},
            "APAC": {"shipping_per_system_usd": 480.0, "tax_rate": 0.10, "min_warranty_years": 2, "required_grid_code": "AS4777"},
        },
        "engineering_rules": {
            "required_categories": ["solar_panel", "inverter", "mounting", "ems_controller"],
            "optional_categories": ["battery", "service_sla"],
            "max_systems_per_quote": 30,
        },
        "approval_rules": {
            "require_technical_review_on_hv_or_large_ac": True,
            "technical_review_ac_kw_threshold": 50.0,
            "invalidate_confirmation_on_any_mutation": True,
        },
    }

    comps: list[dict[str, Any]] = []

    # 1. Solar Panels (12 SKUs)
    panels = [
        ("MG-PV-001", "HelioGrid Mono-450W Commercial Module", 165.0, 0.45, 2.05, 41, ["US", "EU", "APAC"]),
        ("MG-PV-002", "HelioGrid Mono-500W Bifacial Module", 195.0, 0.50, 2.25, 45, ["US", "EU", "APAC"]),
        ("MG-PV-003", "SolApex N-Type 550W High-Eff Module", 225.0, 0.55, 2.38, 49, ["US", "EU", "APAC"]),
        ("MG-PV-004", "SolApex N-Type 600W Utility Module", 255.0, 0.60, 2.55, 52, ["US", "EU", "APAC"]),
        ("MG-PV-005", "NordSolar 580W Snow-Load Bifacial", 268.0, 0.58, 2.48, 50, ["EU", "US"]),
        ("MG-PV-006", "TerraSun 650W Industrial Array Panel", 285.0, 0.65, 2.75, 55, ["US", "EU", "APAC"]),
        ("MG-PV-007", "EcoVolt 420W Compact Rooftop Panel", 158.0, 0.42, 1.85, 38, ["US", "EU", "APAC"]),
        ("MG-PV-008", "EcoVolt 540W High-Density Module", 232.0, 0.54, 2.22, 48, ["US", "EU", "APAC"]),
        ("MG-PV-009", "PacificSun 620W Salt-Mist Rated", 275.0, 0.62, 2.62, 53, ["APAC", "US"]),
        ("MG-PV-010", "EuroPeak 520W Low-Carbon Module", 238.0, 0.52, 2.28, 46, ["EU"]),
        ("MG-PV-011", "SunCore 700W Large-Format Bifacial", 315.0, 0.70, 2.95, 58, ["US", "EU", "APAC"]),
        ("MG-PV-012", "VertexPro 480W All-Black Commercial", 190.0, 0.48, 2.10, 43, ["US", "EU", "APAC"]),
    ]
    for sku, name, price, kw, area, voc, regs in panels:
        comps.append({
            "sku": sku, "category": "solar_panel", "name": name,
            "required": True, "max_qty_per_system": 200, "regions": regs,
            **synth_comm(sku, price, "solar_panel"),
            "specs": {"rated_kw": kw, "area_m2": area, "voc_v": voc},
        })

    # 2. Hybrid Inverters (14 SKUs: 1P/3P, 48V LV vs 400V HV, regional grid codes)
    inverters = [
        ("MG-INV-001", "GridCore Hybrid 10kW 1P-LV", 2150.0, 10.0, 3.0, 15.0, "1P", 48, 4, ["UL-1741-SA", "VDE-AR-N-4105", "AS4777"], ["US", "EU", "APAC"]),
        ("MG-INV-002", "GridCore Hybrid 15kW 3P-LV", 2950.0, 15.0, 4.0, 22.0, "3P", 48, 6, ["UL-1741-SA", "VDE-AR-N-4105", "AS4777"], ["US", "EU", "APAC"]),
        ("MG-INV-003", "GridCore Hybrid 20kW 3P-HV", 3850.0, 20.0, 6.0, 30.0, "3P", 400, 8, ["UL-1741-SA", "VDE-AR-N-4105", "AS4777"], ["US", "EU", "APAC"]),
        ("MG-INV-004", "VoltStream Pro 30kW 3P-HV", 5400.0, 30.0, 8.0, 45.0, "3P", 400, 10, ["UL-1741-SA", "VDE-AR-N-4105", "AS4777"], ["US", "EU", "APAC"]),
        ("MG-INV-005", "VoltStream Pro 50kW 3P-HV", 8200.0, 50.0, 15.0, 75.0, "3P", 400, 12, ["UL-1741-SA", "VDE-AR-N-4105", "AS4777"], ["US", "EU", "APAC"]),
        ("MG-INV-006", "VoltStream Ultra 80kW 3P-HV", 12400.0, 80.0, 25.0, 120.0, "3P", 400, 16, ["UL-1741-SA", "VDE-AR-N-4105", "AS4777"], ["US", "EU", "APAC"]),
        ("MG-INV-007", "AmeriGrid 12kW 1P-LV (UL-Only)", 2280.0, 12.0, 3.0, 18.0, "1P", 48, 4, ["UL-1741-SA"], ["US"]),
        ("MG-INV-008", "AmeriGrid 35kW 3P-HV (UL-Only)", 5900.0, 35.0, 10.0, 52.0, "3P", 400, 10, ["UL-1741-SA"], ["US"]),
        ("MG-INV-009", "EuroSync 25kW 3P-HV (VDE-Only)", 4650.0, 25.0, 7.0, 37.5, "3P", 400, 8, ["VDE-AR-N-4105"], ["EU"]),
        ("MG-INV-010", "EuroSync 60kW 3P-HV (VDE)", 9600.0, 60.0, 18.0, 90.0, "3P", 400, 14, ["VDE-AR-N-4105", "AS4777"], ["EU", "APAC"]),
        ("MG-INV-011", "PacGrid 15kW 1P-LV (AS4777)", 2750.0, 15.0, 4.0, 22.5, "1P", 48, 5, ["AS4777"], ["APAC"]),
        ("MG-INV-012", "OmniPower 8kW 1P-LV Compact", 1780.0, 8.0, 2.0, 12.0, "1P", 48, 3, ["UL-1741-SA", "VDE-AR-N-4105", "AS4777"], ["US", "EU", "APAC"]),
        ("MG-INV-013", "OmniPower 40kW 3P-LV Heavy", 6850.0, 40.0, 12.0, 60.0, "3P", 48, 12, ["UL-1741-SA", "VDE-AR-N-4105", "AS4777"], ["US", "EU", "APAC"]),
        ("MG-INV-014", "MegaGrid 100kW 3P-HV Utility", 15800.0, 100.0, 30.0, 140.0, "3P", 400, 20, ["UL-1741-SA", "VDE-AR-N-4105", "AS4777"], ["US", "EU", "APAC"]),
    ]
    for sku, name, price, ac_kw, min_dc, max_dc, phase, bus_v, max_bat, codes, regs in inverters:
        comps.append({
            "sku": sku, "category": "inverter", "name": name,
            "required": True, "max_qty_per_system": 1, "regions": regs,
            **synth_comm(sku, price, "inverter"),
            "specs": {
                "ac_kw": ac_kw, "min_dc_kw": min_dc, "max_dc_kw": max_dc,
                "grid_phase": phase, "battery_bus_v": bus_v,
                "max_battery_packs": max_bat, "grid_codes": codes,
            },
        })

    # 3. Battery Packs (10 SKUs: 48V LV vs 400V HV)
    batteries = [
        ("MG-BAT-001", "LFP-Core 10kWh 48V Rack Pack", 2400.0, 10.0, 48, "LFP", ["US", "EU", "APAC"]),
        ("MG-BAT-002", "LFP-Core 15kWh 48V Wall Pack", 3350.0, 15.0, 48, "LFP", ["US", "EU", "APAC"]),
        ("MG-BAT-003", "LFP-Core 20kWh 48V Industrial Rack", 4250.0, 20.0, 48, "LFP", ["US", "EU", "APAC"]),
        ("MG-BAT-004", "HV-Stack 20kWh 400V LFP Tower", 4600.0, 20.0, 400, "LFP", ["US", "EU", "APAC"]),
        ("MG-BAT-005", "HV-Stack 30kWh 400V LFP Cabinet", 6650.0, 30.0, 400, "LFP", ["US", "EU", "APAC"]),
        ("MG-BAT-006", "HV-Stack 50kWh 400V Commercial ESS", 10400.0, 50.0, 400, "LFP", ["US", "EU", "APAC"]),
        ("MG-BAT-007", "HV-Stack 80kWh 400V Container Pod", 15900.0, 80.0, 400, "LFP", ["US", "EU", "APAC"]),
        ("MG-BAT-008", "EuroCell 25kWh 400V Cold-Climate", 5950.0, 25.0, 400, "LFP", ["EU", "US"]),
        ("MG-BAT-009", "LiteBank 5kWh 48V Starter Module", 1320.0, 5.0, 48, "LFP", ["US", "EU", "APAC"]),
        ("MG-BAT-010", "PacStore 40kWh 400V Tropical ESS", 8700.0, 40.0, 400, "LFP", ["APAC", "US"]),
    ]
    for sku, name, price, kwh, bus_v, chem, regs in batteries:
        comps.append({
            "sku": sku, "category": "battery", "name": name,
            "required": False, "max_qty_per_system": 20, "regions": regs,
            **synth_comm(sku, price, "battery"),
            "specs": {"capacity_kwh": kwh, "bus_voltage_v": bus_v, "chemistry": chem},
        })

    # 4. Mounting Systems (6 SKUs)
    mounts = [
        ("MG-MNT-001", "AeroRail 10-Panel Flat-Roof Racking Kit", 420.0, 10, "flat_roof", ["US", "EU", "APAC"]),
        ("MG-MNT-002", "AeroRail 25-Panel Commercial Roof Kit", 940.0, 25, "flat_roof", ["US", "EU", "APAC"]),
        ("MG-MNT-003", "SteelSpan 50-Panel Ground-Mount Frame", 1780.0, 50, "ground", ["US", "EU", "APAC"]),
        ("MG-MNT-004", "SteelSpan 100-Panel Utility Ground Array", 3350.0, 100, "ground", ["US", "EU", "APAC"]),
        ("MG-MNT-005", "PitchLock 16-Panel Pitched-Roof Kit", 640.0, 16, "pitched_roof", ["US", "EU", "APAC"]),
        ("MG-MNT-006", "WindGuard 30-Panel Typhoon-Rated Mount", 1320.0, 30, "flat_roof", ["APAC", "US", "EU"]),
    ]
    for sku, name, price, cap_p, mtype, regs in mounts:
        comps.append({
            "sku": sku, "category": "mounting", "name": name,
            "required": True, "max_qty_per_system": 10, "regions": regs,
            **synth_comm(sku, price, "mounting"),
            "specs": {"max_panels": cap_p, "mount_type": mtype},
        })

    # 5. EMS Controllers (5 SKUs)
    ems_list = [
        ("MG-EMS-001", "GridSense Basic Local EMS Gateway", 380.0, False, ["US", "EU", "APAC"]),
        ("MG-EMS-002", "GridSense Pro SCADA + Peak-Shaving EMS", 890.0, True, ["US", "EU", "APAC"]),
        ("MG-EMS-003", "EuroGrid EN-50549 Compliant EMS Hub", 960.0, True, ["EU"]),
        ("MG-EMS-004", "FleetCloud Multi-Site VPP Controller", 1350.0, True, ["US", "EU", "APAC"]),
        ("MG-EMS-005", "MicroNode Edge Metering Controller", 520.0, False, ["US", "EU", "APAC"]),
    ]
    for sku, name, price, scada, regs in ems_list:
        comps.append({
            "sku": sku, "category": "ems_controller", "name": name,
            "required": True, "max_qty_per_system": 1, "regions": regs,
            **synth_comm(sku, price, "ems_controller"),
            "specs": {"supports_scada": scada},
        })

    # 6. Service & SLA Plans (4 SKUs)
    slas = [
        ("MG-SLA-001", "2-Year Standard Equipment Warranty (Included)", 0.0, 2, "standard", ["US", "EU", "APAC"]),
        ("MG-SLA-002", "5-Year EU Statutory & Grid-Compliance SLA", 680.0, 5, "eu_statutory", ["EU", "US", "APAC"]),
        ("MG-SLA-003", "10-Year Industrial Performance & Preventive SLA", 1650.0, 10, "industrial_10y", ["US", "EU", "APAC"]),
        ("MG-SLA-004", "Site Commissioning & Grid-Interconnection Package", 950.0, 2, "commissioning", ["US", "EU", "APAC"]),
    ]
    for sku, name, price, yrs, tier, regs in slas:
        comm = {"list_price": 0.0, "restricted_cogs": 0.0, "restricted_bottom_price": 0.0} if price == 0.0 else synth_comm(sku, price, "service_sla")
        comps.append({
            "sku": sku, "category": "service_sla", "name": name,
            "required": False, "max_qty_per_system": 1, "regions": regs,
            **comm,
            "specs": {"coverage_years": yrs, "tier": tier},
        })

    sha = hashlib.sha256(json.dumps(comps, sort_keys=True).encode("utf-8")).hexdigest()
    catalog = {
        "schema_version": "1.0.0",
        "dataset_id": "cpq-microgrid-catalog-v1",
        "domain": "industrial_microgrid",
        "catalog_sha256": sha,
        "component_count": len(comps),
        "category_counts": {
            cat: sum(1 for c in comps if c["category"] == cat)
            for cat in ["solar_panel", "inverter", "battery", "mounting", "ems_controller", "service_sla"]
        },
        "components": comps,
    }
    (DATA_DIR / "microgrid_catalog.json").write_text(json.dumps(catalog, indent=2), encoding="utf-8")
    (DATA_DIR / "microgrid_policy.json").write_text(json.dumps(policy, indent=2), encoding="utf-8")
    print(f"Wrote microgrid_catalog.json ({len(comps)} SKUs, sha={sha[:16]}) & microgrid_policy.json")
    return catalog, policy


if __name__ == "__main__":
    build_microgrid_catalog_and_policy()
