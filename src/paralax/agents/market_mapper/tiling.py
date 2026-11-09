"""Tiling and request pricing for the Places sweep (MM-013, MM-014, MM-017, MM-018).

A query is run over each tile with ``locationRestriction`` = the tile rectangle, following ``nextPageToken``
for
at most ``places.max_pages_per_query`` pages. A tile that returns the per-query cap
(``places.saturation_results``)
is saturated: it is split into 4 (quadtree) while the children stay at or above
``places.tiling.min_tile_side_m``;
at the minimum size it is reported for a sub-query split instead (never reported as complete).

The Places adapter is used only through its ``search`` method (the capability's per-page contract); the cell
geometry comes from the capability module (``split_bbox``, ``quarter``).
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from paralax.adapters.capabilities.places import Place, Rect, quarter, split_bbox


@dataclass(frozen=True)
class TilingConfig:
    initial_side_m: float
    min_side_m: float
    max_pages: int
    saturation: int
    split: str

    @classmethod
    def from_defaults(cls, d: Any) -> TilingConfig:
        return cls(
            initial_side_m=float(d.get("places.tiling.initial_tile_side_m")),
            min_side_m=float(d.get("places.tiling.min_tile_side_m")),
            max_pages=int(d.get("places.max_pages_per_query")),
            saturation=int(d.get("places.saturation_results")),
            split=str(d.get("places.tiling.split")),
        )


def classify_tile(
    results: int, side_m: float, cfg: TilingConfig, *, last_page_full_with_token: bool = False
) -> dict:
    """Status of one tile from its result count (MM-013) and the action it needs (MM-014)."""
    if results < cfg.saturation and not last_page_full_with_token:
        return {"status": "complete", "action": "none"}
    child = side_m / 2
    if child >= cfg.min_side_m:
        return {"status": "saturated", "action": "split_quadtree", "children": 4, "child_side_m": child}
    return {"status": "saturated", "action": "split_by_subquery"}


class RequestBudget:
    """Caps paid requests. ``limit=None`` = unlimited (a free adapter)."""

    def __init__(self, limit: int | None) -> None:
        self.limit = limit
        self.used = 0

    def take(self) -> bool:
        if self.limit is not None and self.used >= self.limit:
            return False
        self.used += 1
        return True

    @property
    def exhausted(self) -> bool:
        return self.limit is not None and self.used >= self.limit


@dataclass
class TileRun:
    query: str
    language: str
    places: dict[str, Place] = field(default_factory=dict)
    tiles: list[dict[str, Any]] = field(default_factory=list)
    requests: int = 0
    stopped_by_budget: bool = False

    def summary(self) -> dict[str, Any]:
        sat_min = [t["id"] for t in self.tiles if t.get("action") == "split_by_subquery"]
        return {
            "query": self.query,
            "language": self.language,
            "tiles_searched": len(self.tiles),
            "tiles_split": sum(1 for t in self.tiles if t.get("action") == "split_quadtree"),
            "saturated_at_min_size": sat_min,
            "requests": self.requests,
            "places": len(self.places),
            "stopped_by_budget": self.stopped_by_budget,
        }


def tile_query(
    search: Callable[..., Any],
    query: str,
    *,
    language: str,
    area: Rect,
    area_id: str,
    cfg: TilingConfig,
    budget: RequestBudget,
) -> TileRun:
    run = TileRun(query=query, language=language)
    cells = split_bbox(area, cfg.initial_side_m / 1000)
    stack: list[tuple[Rect, float, str]] = [
        (c, cfg.initial_side_m, f"{area_id}:{i}") for i, c in reversed(list(enumerate(cells)))
    ]
    while stack:
        cell, side, tid = stack.pop()
        got, pages, token, full_with_token = 0, 0, None, False
        while pages < cfg.max_pages:
            if not budget.take():
                run.stopped_by_budget = True
                break
            page = search(query, location_restriction=cell, language=language, page_token=token)
            run.requests += 1
            pages += 1
            got += len(page.places)
            for p in page.places:
                run.places.setdefault(p.id, p)
            token = page.next_page_token
            if not token:
                break
            full_with_token = pages == cfg.max_pages
        if run.stopped_by_budget:
            run.tiles.append({"id": tid, "side_m": side, "results": got, "status": "not_finished_budget"})
            break
        verdict = classify_tile(got, side, cfg, last_page_full_with_token=full_with_token)
        run.tiles.append({"id": tid, "side_m": side, "results": got, "pages": pages, **verdict})
        if verdict["action"] == "split_quadtree":
            for k, child in reversed(list(enumerate(quarter(cell)))):
                stack.append((child, side / 2, f"{tid}.{k}"))
    return run


def initial_tile_count(area: Rect, side_m: float) -> int:
    return len(split_bbox(area, side_m / 1000))


# ----------------------------------------------------------------------------------------- pricing (MM-018)


SKU_TO_PRICING_KEY = {
    "ids_only": "text_search_ids_only",
    "pro": "text_search_pro",
    "enterprise": "text_search_enterprise",
}


def free_allowance(pricing: dict[str, Any], key: str) -> float:
    free = (pricing.get(key) or {}).get("free_per_month", 0)
    if isinstance(free, str) and free.strip().lower() == "unlimited":
        return math.inf
    return float(free or 0)


def projected_cost_usd(requests: int, *, pricing: dict[str, Any], key: str, free_remaining: float) -> float:
    per_1000 = float((pricing.get(key) or {}).get("usd_per_1000", 0) or 0)
    billable = max(0.0, requests - free_remaining)
    return round(billable * per_1000 / 1000, 2)
