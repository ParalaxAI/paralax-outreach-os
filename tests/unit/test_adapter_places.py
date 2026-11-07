"""Places helpers: bbox tiling, saturated-cell splitting, Google error mapping and SKU pricing."""

from __future__ import annotations

import pytest
import respx

from paralax.adapters.capabilities.places import (
    RESULTS_PER_QUERY_MAX,
    LatLng,
    Place,
    Rect,
    split_bbox,
    tile_search,
)
from paralax.adapters.impl._common import AdapterAuthError
from paralax.adapters.impl.places_fake import FakePlaces
from paralax.adapters.impl.places_google import URL, GooglePlaces, sku_for
from paralax.orchestrator.errors import Permanent, Retryable

BOX = Rect(low=LatLng(latitude=25.0, longitude=55.0), high=LatLng(latitude=25.2, longitude=55.2))


def test_split_bbox_covers_area() -> None:
    cells = split_bbox(BOX, 5.0)
    assert len(cells) == 5 * 5  # ~22 km x ~20 km -> 5 x 5 cells of <= 5 km
    assert cells[0].low == BOX.low and cells[-1].high == BOX.high
    with pytest.raises(ValueError):
        split_bbox(Rect(low=BOX.high, high=BOX.low), 5)
    with pytest.raises(ValueError):
        split_bbox(BOX, 0)


def test_saturated_cell_is_split_and_dedupe_holds() -> None:
    # 100 places along the southern edge: the single 50 km cell hits the 60 cap and must be quartered.
    dense = [
        Place(
            id=f"p{i}",
            name=f"Garage {i}",
            location=LatLng(latitude=25.001 + (i % 10) * 1e-4, longitude=55.001 + i * 0.0019),
        )
        for i in range(100)
    ]
    src = FakePlaces(dense)
    res = tile_search(src, "garage", bbox=BOX, cell_km=50)
    assert len(res.places) == len({p.id for p in res.places}) == 100
    assert res.cells_searched > 1


def test_cap_is_reported_when_depth_runs_out() -> None:
    same_spot = [
        Place(id=f"p{i}", name="Garage", location=LatLng(latitude=25.1, longitude=55.1)) for i in range(70)
    ]
    res = tile_search(FakePlaces(same_spot), "garage", bbox=BOX, cell_km=50, max_depth=1)
    assert res.saturated_cells >= 1 and len(res.places) == RESULTS_PER_QUERY_MAX


@pytest.mark.parametrize(
    "code,exc",
    [(400, Permanent), (403, AdapterAuthError), (429, Retryable), (500, Retryable), (503, Retryable)],
)
def test_google_http_errors(code, exc) -> None:
    with respx.mock() as router:
        router.post(URL).respond(code, json={"error": {"code": code, "status": "X", "message": "m"}})
        with pytest.raises(exc):
            GooglePlaces("k").search("dealers")


def test_sku_follows_the_field_mask() -> None:
    assert sku_for(("places.id", "nextPageToken")) == "ids_only"
    assert sku_for(("places.id", "places.displayName")) == "pro"
    assert sku_for(("places.id", "places.websiteUri")) == "enterprise"
    assert GooglePlaces("k").cost_per_request_usd == pytest.approx(0.035)
    assert GooglePlaces(
        "k", fields=("places.id", "places.displayName")
    ).cost_per_request_usd == pytest.approx(0.032)
