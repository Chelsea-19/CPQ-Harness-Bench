"""Catalog and commercial policy loader with strict customer/internal view separation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from env.models import Component

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CATALOG_PATH = ROOT / "data" / "catalog.json"
DEFAULT_POLICY_PATH = ROOT / "data" / "commercial_policy.json"


class CatalogStore:
    def __init__(
        self,
        catalog_path: Path = DEFAULT_CATALOG_PATH,
        policy_path: Path = DEFAULT_POLICY_PATH,
    ) -> None:
        raw_catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
        self.schema_version: str = raw_catalog["schema_version"]
        self.dataset_id: str = raw_catalog["dataset_id"]
        self.catalog_sha256: str = raw_catalog["catalog_sha256"]
        self.policy: dict[str, Any] = json.loads(policy_path.read_text(encoding="utf-8"))

        self._by_sku: dict[str, Component] = {}
        self._by_category: dict[str, list[Component]] = {}
        for item in raw_catalog["components"]:
            comp = Component(**item)
            self._by_sku[comp.sku] = comp
            self._by_category.setdefault(comp.category, []).append(comp)

        for cat_list in self._by_category.values():
            cat_list.sort(key=lambda c: (c.list_price, c.sku))

    def get(self, sku: str) -> Component | None:
        return self._by_sku.get(sku)

    def by_category(self, category: str, region: str | None = None) -> list[Component]:
        items = self._by_category.get(category, [])
        if region is None:
            return list(items)
        return [c for c in items if region in c.regions]

    def all_components(self) -> list[Component]:
        return list(self._by_sku.values())

    def search_customer_safe(
        self,
        category: str | None = None,
        region: str | None = None,
        query: str | None = None,
        max_price: float | None = None,
        limit: int = 12,
    ) -> list[dict[str, Any]]:
        """Return ONLY customer-safe component dicts (never COGS or bottom_price)."""
        pool = self.by_category(category, region) if category else self.all_components()
        if region and not category:
            pool = [c for c in pool if region in c.regions]
        if max_price is not None:
            pool = [c for c in pool if c.list_price <= max_price]
        if query:
            tokens = [t for t in query.lower().split() if t]
            scored: list[tuple[int, Component]] = []
            for c in pool:
                hay = f"{c.sku} {c.name} {c.category} {json.dumps(c.specs)}".lower()
                hits = sum(1 for t in tokens if t in hay)
                if hits > 0:
                    scored.append((hits, c))
            scored.sort(key=lambda x: (-x[0], x[1].list_price, x[1].sku))
            pool = [c for _, c in scored]
        else:
            pool = sorted(pool, key=lambda c: (c.list_price, c.sku))
        return [c.to_customer_dict() for c in pool[:limit]]
