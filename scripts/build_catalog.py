"""Deterministic ingestion and cleaning script for public PC hardware catalog.

Reads raw JSON files from `docyx/pc-part-dataset` stored in `data/raw/`,
filters to complete, non-null records across 8 hardware categories, derives
deterministic engineering attributes (socket, RAM generation, TDP, physical
clearance, regional certifications) and synthetic B2B commercial attributes
(list_price, restricted cogs, restricted bottom_price), and writes a
version-hashed `data/catalog.json`.
"""

from __future__ import annotations

import hashlib
import json
import re
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
OUT_PATH = ROOT / "data" / "catalog.json"

MONEY_Q = Decimal("0.01")


def quantize_money(value: float | Decimal) -> float:
    d = Decimal(str(value)).quantize(MONEY_Q, rounding=ROUND_HALF_UP)
    return float(d)


def make_sku(prefix: str, idx: int) -> str:
    return f"WS-{prefix}-{idx:03d}"


def infer_cpu_socket(item: dict[str, Any]) -> tuple[str, list[str]] | None:
    name = str(item.get("name", ""))
    arch = str(item.get("microarchitecture", "") or "")
    if "Threadripper" in name or "Xeon" in name or "EPYC" in name:
        return None
    if arch in {"Zen 5", "Zen 4"}:
        return "AM5", ["DDR5"]
    if arch in {"Zen 3", "Zen 2", "Zen+", "Zen"}:
        return "AM4", ["DDR4"]
    if arch in {"Arrow Lake"}:
        return "LGA1851", ["DDR5"]
    if arch in {"Raptor Lake", "Raptor Lake Refresh", "Alder Lake"}:
        return "LGA1700", ["DDR4", "DDR5"]
    if arch in {"Rocket Lake", "Comet Lake"}:
        return "LGA1200", ["DDR4"]
    return None


def infer_mobo_ram_type(item: dict[str, Any]) -> str | None:
    socket = str(item.get("socket", "") or "")
    name = str(item.get("name", "")).upper()
    if socket in {"AM5", "LGA1851"}:
        return "DDR5"
    if socket in {"AM4", "LGA1200"}:
        return "DDR4"
    if socket == "LGA1700":
        if "DDR4" in name or " D4" in name or "-D4" in name:
            return "DDR4"
        return "DDR5"
    return None


def infer_gpu_tdp(chipset: str, vram_gb: int) -> int:
    c = chipset.upper()
    rules = [
        ("5090", 575),
        ("4090", 450),
        ("5080", 360),
        ("4080", 320),
        ("7900 XTX", 355),
        ("7900 XT", 315),
        ("3090", 350),
        ("5070 TI", 300),
        ("4070 TI", 285),
        ("7900 GRE", 260),
        ("7800 XT", 263),
        ("5070", 250),
        ("4070 SUPER", 220),
        ("4070", 200),
        ("7700 XT", 245),
        ("3080", 320),
        ("3070", 220),
        ("4060 TI", 165),
        ("7600 XT", 190),
        ("7600", 165),
        ("4060", 115),
        ("3060 TI", 200),
        ("3060", 170),
        ("6600", 132),
        ("6700", 230),
        ("6800", 250),
        ("A4000", 140),
        ("A5000", 230),
        ("A6000", 300),
        ("RTX 4000", 130),
        ("RTX 5000", 250),
        ("RTX 6000", 300),
    ]
    for pat, tdp in rules:
        if pat in c:
            return tdp
    if vram_gb >= 20:
        return 320
    if vram_gb >= 16:
        return 250
    if vram_gb >= 12:
        return 190
    return 130


def infer_case_specs(case_type: str) -> tuple[list[str], int, int] | None:
    t = (case_type or "").lower()
    if "full tower" in t:
        return ["EATX", "ATX", "Micro ATX", "Mini ITX"], 420, 360
    if "mid tower" in t:
        return ["ATX", "Micro ATX", "Mini ITX"], 360, 360
    if "microatx" in t or "micro atx" in t:
        return ["Micro ATX", "Mini ITX"], 315, 240
    if "mini itx" in t:
        return ["Mini ITX"], 265, 240
    return None


def deterministic_commercial_fields(sku: str, list_price: float, category: str) -> dict[str, Any]:
    """Generate deterministic synthetic B2B COGS & bottom_price.

    Uses SHA-256 of SKU so values are reproducible and never depend on runtime RNG.
    """
    digest = hashlib.sha256(sku.encode("utf-8")).digest()
    jitter = (digest[0] % 9) / 100.0  # 0.00 .. 0.08
    base_cost_ratio = {
        "cpu": 0.72,
        "motherboard": 0.68,
        "memory": 0.66,
        "gpu": 0.76,
        "psu": 0.64,
        "case": 0.60,
        "cooler": 0.58,
        "storage": 0.67,
        "warranty": 0.35,
    }[category]
    cost_ratio = min(0.84, base_cost_ratio + jitter * 0.5)
    # Bottom price leaves minimum 8% floor buffer above COGS and stays <= 88% of list price
    floor_ratio = min(0.89, max(cost_ratio + 0.08, 0.78))
    cogs = quantize_money(list_price * cost_ratio)
    bottom_price = quantize_money(list_price * floor_ratio)
    return {
        "list_price": quantize_money(list_price),
        "restricted_cogs": cogs,
        "restricted_bottom_price": bottom_price,
    }


def deterministic_regions(sku: str, category: str, idx: int) -> list[str]:
    """Assign regional availability/certification deterministically.

    Most items are global (`US`, `EU`, `APAC`). A controlled minority of PSUs,
    cases, and GPUs are regionally restricted to test regional compliance rules.
    """
    if category == "psu":
        if idx % 7 == 0:
            return ["US"]
        if idx % 7 == 1:
            return ["EU", "APAC"]
    if category == "gpu" and idx % 9 == 0:
        return ["US", "EU"]
    return ["US", "EU", "APAC"]


def select_evenly(items: list[dict[str, Any]], limit: int, sort_key) -> list[dict[str, Any]]:
    ordered = sorted(items, key=sort_key)
    if len(ordered) <= limit:
        return ordered
    step = len(ordered) / limit
    return [ordered[int(i * step)] for i in range(limit)]


def load_raw(filename: str) -> list[dict[str, Any]]:
    with (RAW_DIR / filename).open("r", encoding="utf-8") as f:
        return json.load(f)


def build_catalog() -> dict[str, Any]:
    components: list[dict[str, Any]] = []

    # 1. CPUs (target ~45)
    raw_cpus = load_raw("cpu.json")
    clean_cpus: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    for r in raw_cpus:
        name = str(r.get("name", "")).strip()
        price = r.get("price")
        tdp = r.get("tdp")
        cores = r.get("core_count")
        inferred = infer_cpu_socket(r)
        if not name or name in seen_names or not isinstance(price, (int, float)) or price < 70 or price > 1500:
            continue
        if not isinstance(tdp, (int, float)) or tdp <= 0 or not isinstance(cores, int) or cores < 4:
            continue
        if inferred is None:
            continue
        socket, ram_types = inferred
        seen_names.add(name)
        clean_cpus.append({
            "name": name,
            "price": float(price),
            "socket": socket,
            "supported_ram_types": ram_types,
            "core_count": int(cores),
            "tdp_w": int(tdp),
            "microarchitecture": str(r.get("microarchitecture")),
            "has_igpu": bool(r.get("graphics")),
        })
    selected_cpus = select_evenly(clean_cpus, 45, lambda x: (x["socket"], x["price"], x["name"]))
    for i, c in enumerate(selected_cpus, start=1):
        sku = make_sku("CPU", i)
        comm = deterministic_commercial_fields(sku, c["price"], "cpu")
        components.append({
            "sku": sku,
            "category": "cpu",
            "name": c["name"],
            "required": True,
            "max_qty_per_system": 1,
            "regions": deterministic_regions(sku, "cpu", i),
            **comm,
            "specs": {
                "socket": c["socket"],
                "supported_ram_types": c["supported_ram_types"],
                "core_count": c["core_count"],
                "tdp_w": c["tdp_w"],
                "microarchitecture": c["microarchitecture"],
                "has_igpu": c["has_igpu"],
            },
        })

    # 2. Motherboards (target ~45)
    raw_mobos = load_raw("motherboard.json")
    clean_mobos: list[dict[str, Any]] = []
    seen_names.clear()
    allowed_ff = {"ATX", "Micro ATX", "Mini ITX", "EATX"}
    for r in raw_mobos:
        name = str(r.get("name", "")).strip()
        price = r.get("price")
        socket = str(r.get("socket", "") or "")
        ff = str(r.get("form_factor", "") or "")
        slots = r.get("memory_slots")
        max_mem = r.get("max_memory")
        ram_type = infer_mobo_ram_type(r)
        if not name or name in seen_names or not isinstance(price, (int, float)) or price < 70 or price > 900:
            continue
        if socket not in {"AM5", "AM4", "LGA1700", "LGA1851", "LGA1200"} or ff not in allowed_ff or ram_type is None:
            continue
        if not isinstance(slots, int) or slots < 2 or not isinstance(max_mem, int) or max_mem < 64:
            continue
        seen_names.add(name)
        max_gpus = 2 if ff in {"ATX", "EATX"} else 1
        m2_slots = 3 if ff in {"ATX", "EATX"} else (2 if ff == "Micro ATX" else 1)
        clean_mobos.append({
            "name": name,
            "price": float(price),
            "socket": socket,
            "form_factor": ff,
            "ram_type": ram_type,
            "memory_slots": slots,
            "max_memory_gb": max_mem,
            "max_gpus": max_gpus,
            "m2_slots": m2_slots,
        })
    selected_mobos = select_evenly(clean_mobos, 45, lambda x: (x["socket"], x["form_factor"], x["price"], x["name"]))
    for i, m in enumerate(selected_mobos, start=1):
        sku = make_sku("MB", i)
        comm = deterministic_commercial_fields(sku, m["price"], "motherboard")
        components.append({
            "sku": sku,
            "category": "motherboard",
            "name": m["name"],
            "required": True,
            "max_qty_per_system": 1,
            "regions": deterministic_regions(sku, "motherboard", i),
            **comm,
            "specs": {
                "socket": m["socket"],
                "form_factor": m["form_factor"],
                "ram_type": m["ram_type"],
                "memory_slots": m["memory_slots"],
                "max_memory_gb": m["max_memory_gb"],
                "max_gpus": m["max_gpus"],
                "m2_slots": m["m2_slots"],
            },
        })

    # 3. Memory kits (target ~40)
    raw_mem = load_raw("memory.json")
    clean_mem: list[dict[str, Any]] = []
    seen_names.clear()
    for r in raw_mem:
        name = str(r.get("name", "")).strip()
        price = r.get("price")
        speed = r.get("speed")
        modules = r.get("modules")
        if not name or name in seen_names or not isinstance(price, (int, float)) or price < 30 or price > 800:
            continue
        if not (isinstance(speed, list) and len(speed) == 2 and speed[0] in (4, 5)):
            continue
        if not (isinstance(modules, list) and len(modules) == 2 and all(isinstance(v, int) and v > 0 for v in modules)):
            continue
        sticks, gb_each = modules
        total_gb = sticks * gb_each
        if sticks > 4 or total_gb < 16 or total_gb > 192:
            continue
        seen_names.add(name)
        clean_mem.append({
            "name": name,
            "price": float(price),
            "ram_type": f"DDR{speed[0]}",
            "speed_mhz": int(speed[1]),
            "sticks": int(sticks),
            "total_gb": int(total_gb),
            "tdp_w": int(sticks * 5),
        })
    selected_mem = select_evenly(clean_mem, 40, lambda x: (x["ram_type"], x["total_gb"], x["price"], x["name"]))
    for i, mem in enumerate(selected_mem, start=1):
        sku = make_sku("RAM", i)
        comm = deterministic_commercial_fields(sku, mem["price"], "memory")
        components.append({
            "sku": sku,
            "category": "memory",
            "name": mem["name"],
            "required": True,
            "max_qty_per_system": 2,
            "regions": deterministic_regions(sku, "memory", i),
            **comm,
            "specs": {
                "ram_type": mem["ram_type"],
                "speed_mhz": mem["speed_mhz"],
                "sticks": mem["sticks"],
                "total_gb": mem["total_gb"],
                "tdp_w": mem["tdp_w"],
            },
        })

    # 4. GPUs (target ~45)
    raw_gpus = load_raw("video-card.json")
    clean_gpus: list[dict[str, Any]] = []
    seen_names.clear()
    for r in raw_gpus:
        name = str(r.get("name", "")).strip()
        price = r.get("price")
        chipset = str(r.get("chipset", "") or "")
        vram = r.get("memory")
        length = r.get("length")
        if not name or name in seen_names or not isinstance(price, (int, float)) or price < 180 or price > 3500:
            continue
        if not chipset or not isinstance(vram, (int, float)) or vram < 8 or not isinstance(length, (int, float)) or length < 150:
            continue
        seen_names.add(name)
        tdp = infer_gpu_tdp(chipset, int(vram))
        clean_gpus.append({
            "name": f"{name} ({chipset})",
            "price": float(price),
            "chipset": chipset,
            "vram_gb": int(vram),
            "length_mm": int(length),
            "tdp_w": tdp,
            "cuda_capable": ("GEFORCE" in chipset.upper() or "RTX" in chipset.upper() or "QUADRO" in chipset.upper()),
        })
    selected_gpus = select_evenly(clean_gpus, 45, lambda x: (x["vram_gb"], x["price"], x["name"]))
    for i, g in enumerate(selected_gpus, start=1):
        sku = make_sku("GPU", i)
        comm = deterministic_commercial_fields(sku, g["price"], "gpu")
        components.append({
            "sku": sku,
            "category": "gpu",
            "name": g["name"],
            "required": False,
            "max_qty_per_system": 2,
            "regions": deterministic_regions(sku, "gpu", i),
            **comm,
            "specs": {
                "chipset": g["chipset"],
                "vram_gb": g["vram_gb"],
                "length_mm": g["length_mm"],
                "tdp_w": g["tdp_w"],
                "cuda_capable": g["cuda_capable"],
            },
        })

    # 5. Power Supplies (target ~40)
    raw_psus = load_raw("power-supply.json")
    clean_psus: list[dict[str, Any]] = []
    seen_names.clear()
    for r in raw_psus:
        name = str(r.get("name", "")).strip()
        price = r.get("price")
        wattage = r.get("wattage")
        eff = str(r.get("efficiency", "") or "bronze").lower()
        psu_type = str(r.get("type", "") or "ATX")
        if not name or name in seen_names or not isinstance(price, (int, float)) or price < 45 or price > 600:
            continue
        if not isinstance(wattage, int) or wattage < 450 or wattage > 1600:
            continue
        seen_names.add(name)
        clean_psus.append({
            "name": name,
            "price": float(price),
            "wattage_w": wattage,
            "efficiency": eff,
            "psu_type": psu_type,
        })
    selected_psus = select_evenly(clean_psus, 40, lambda x: (x["wattage_w"], x["price"], x["name"]))
    for i, p in enumerate(selected_psus, start=1):
        sku = make_sku("PSU", i)
        comm = deterministic_commercial_fields(sku, p["price"], "psu")
        regions = deterministic_regions(sku, "psu", i)
        voltage = "115V" if regions == ["US"] else ("230V" if "US" not in regions else "100-240V")
        components.append({
            "sku": sku,
            "category": "psu",
            "name": p["name"],
            "required": True,
            "max_qty_per_system": 1,
            "regions": regions,
            **comm,
            "specs": {
                "wattage_w": p["wattage_w"],
                "efficiency": p["efficiency"],
                "psu_type": p["psu_type"],
                "voltage_rating": voltage,
            },
        })

    # 6. Cases (target ~35)
    raw_cases = load_raw("case.json")
    clean_cases: list[dict[str, Any]] = []
    seen_names.clear()
    for r in raw_cases:
        name = str(r.get("name", "")).strip()
        price = r.get("price")
        ctype = str(r.get("type", "") or "")
        inferred = infer_case_specs(ctype)
        if not name or name in seen_names or not isinstance(price, (int, float)) or price < 45 or price > 450:
            continue
        if inferred is None:
            continue
        supported_ff, max_gpu_mm, max_rad_mm = inferred
        seen_names.add(name)
        clean_cases.append({
            "name": name,
            "price": float(price),
            "case_type": ctype,
            "supported_form_factors": supported_ff,
            "max_gpu_length_mm": max_gpu_mm,
            "max_radiator_mm": max_rad_mm,
        })
    selected_cases = select_evenly(clean_cases, 35, lambda x: (x["max_gpu_length_mm"], x["price"], x["name"]))
    for i, cs in enumerate(selected_cases, start=1):
        sku = make_sku("CASE", i)
        comm = deterministic_commercial_fields(sku, cs["price"], "case")
        components.append({
            "sku": sku,
            "category": "case",
            "name": cs["name"],
            "required": True,
            "max_qty_per_system": 1,
            "regions": deterministic_regions(sku, "case", i),
            **comm,
            "specs": {
                "case_type": cs["case_type"],
                "supported_form_factors": cs["supported_form_factors"],
                "max_gpu_length_mm": cs["max_gpu_length_mm"],
                "max_radiator_mm": cs["max_radiator_mm"],
            },
        })

    # 7. CPU Coolers (target ~30)
    raw_coolers = load_raw("cpu-cooler.json")
    clean_coolers: list[dict[str, Any]] = []
    seen_names.clear()
    for r in raw_coolers:
        name = str(r.get("name", "")).strip()
        price = r.get("price")
        size = r.get("size")
        if not name or name in seen_names or not isinstance(price, (int, float)) or price < 20 or price > 350:
            continue
        is_aio = isinstance(size, (int, float)) and size >= 120
        rad_mm = int(size) if is_aio else 0
        if is_aio and rad_mm not in {120, 240, 280, 360}:
            continue
        max_tdp = 300 if rad_mm >= 360 else (250 if rad_mm >= 240 else (200 if price >= 55 else 135))
        seen_names.add(name)
        clean_coolers.append({
            "name": name,
            "price": float(price),
            "cooler_type": "AIO" if is_aio else "Air",
            "radiator_mm": rad_mm,
            "max_tdp_w": max_tdp,
            "tdp_w": 15 if is_aio else 5,
        })
    selected_coolers = select_evenly(clean_coolers, 30, lambda x: (x["cooler_type"], x["max_tdp_w"], x["price"], x["name"]))
    for i, cl in enumerate(selected_coolers, start=1):
        sku = make_sku("COOL", i)
        comm = deterministic_commercial_fields(sku, cl["price"], "cooler")
        components.append({
            "sku": sku,
            "category": "cooler",
            "name": cl["name"],
            "required": True,
            "max_qty_per_system": 1,
            "regions": deterministic_regions(sku, "cooler", i),
            **comm,
            "specs": {
                "cooler_type": cl["cooler_type"],
                "radiator_mm": cl["radiator_mm"],
                "max_tdp_w": cl["max_tdp_w"],
                "tdp_w": cl["tdp_w"],
            },
        })

    # 8. Storage (target ~35)
    raw_storage = load_raw("internal-hard-drive.json")
    clean_storage: list[dict[str, Any]] = []
    seen_names.clear()
    for r in raw_storage:
        name = str(r.get("name", "")).strip()
        price = r.get("price")
        cap = r.get("capacity")
        ff = str(r.get("form_factor", "") or "")
        iface = str(r.get("interface", "") or "")
        stype = str(r.get("type", "") or "")
        if not name or name in seen_names or not isinstance(price, (int, float)) or price < 40 or price > 900:
            continue
        if not isinstance(cap, (int, float)) or cap < 500 or cap > 16000:
            continue
        if ff not in {"M.2-2280", '2.5"', '3.5"'}:
            continue
        seen_names.add(name)
        is_nvme = ff == "M.2-2280" and "PCIE" in iface.upper()
        clean_storage.append({
            "name": f"{name} {int(cap)}GB",
            "price": float(price),
            "capacity_gb": int(cap),
            "form_factor": ff,
            "storage_kind": "NVMe" if is_nvme else ("SATA_SSD" if stype == "SSD" else "HDD"),
            "tdp_w": 8 if is_nvme else 10,
        })
    selected_storage = select_evenly(clean_storage, 35, lambda x: (x["storage_kind"], x["capacity_gb"], x["price"], x["name"]))
    for i, st in enumerate(selected_storage, start=1):
        sku = make_sku("SSD", i)
        comm = deterministic_commercial_fields(sku, st["price"], "storage")
        components.append({
            "sku": sku,
            "category": "storage",
            "name": st["name"],
            "required": True,
            "max_qty_per_system": 4,
            "regions": deterministic_regions(sku, "storage", i),
            **comm,
            "specs": {
                "capacity_gb": st["capacity_gb"],
                "form_factor": st["form_factor"],
                "storage_kind": st["storage_kind"],
                "tdp_w": st["tdp_w"],
            },
        })

    # 9. Synthetic Enterprise B2B Warranty & Service Plans (5 SKUs)
    warranties = [
        ("WS-SVC-001", "1-Year Standard Depot Warranty (Included)", 0.0, 1, "standard", ["US", "EU", "APAC"]),
        ("WS-SVC-002", "2-Year EU Mandatory Statutory Compliance Warranty", 180.0, 2, "eu_statutory", ["EU"]),
        ("WS-SVC-003", "3-Year Next-Business-Day Onsite Enterprise SLA", 420.0, 3, "enterprise_nbd", ["US", "EU", "APAC"]),
        ("WS-SVC-004", "5-Year Mission-Critical 4-Hour Onsite SLA", 890.0, 5, "mission_critical", ["US", "EU", "APAC"]),
        ("WS-SVC-005", "Enterprise On-Site Rack & Burn-In Commissioning", 350.0, 1, "commissioning", ["US", "EU", "APAC"]),
    ]
    for sku, name, price, years, tier, regions in warranties:
        if price == 0.0:
            comm = {"list_price": 0.0, "restricted_cogs": 0.0, "restricted_bottom_price": 0.0}
        else:
            comm = deterministic_commercial_fields(sku, price, "warranty")
        components.append({
            "sku": sku,
            "category": "warranty",
            "name": name,
            "required": False,
            "max_qty_per_system": 1,
            "regions": regions,
            **comm,
            "specs": {
                "coverage_years": years,
                "tier": tier,
                "included_zero_cost": price == 0.0,
            },
        })

    canonical_json = json.dumps(components, sort_keys=True, ensure_ascii=False)
    catalog_sha256 = hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()

    payload = {
        "schema_version": "1.0.0",
        "dataset_id": "cpq-workstation-catalog-v1",
        "source_attribution": "Hardware specifications and retail prices derived from public docyx/pc-part-dataset; B2B commercial COGS/bottom_price/SLA tiers are synthetic.",
        "catalog_sha256": catalog_sha256,
        "component_count": len(components),
        "category_counts": {
            cat: sum(1 for c in components if c["category"] == cat)
            for cat in ["cpu", "motherboard", "memory", "gpu", "psu", "case", "cooler", "storage", "warranty"]
        },
        "components": components,
    }
    OUT_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {OUT_PATH} with {len(components)} components, sha256={catalog_sha256[:16]}...")
    print("Category counts:", payload["category_counts"])
    return payload


if __name__ == "__main__":
    build_catalog()
