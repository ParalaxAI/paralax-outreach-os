"""Market Mapper units: names, dedupe, rows and rejections, tiling and pricing, geography, coverage
statistics."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from paralax.adapters.capabilities.places import LatLng, Place, PlacesPage, Rect
from paralax.agents.defaults import EffectiveDefaults
from paralax.agents.knowledge import KnowledgeBase
from paralax.agents.market_mapper.dedupe import (
    DedupeConfig,
    assign_industries,
    build_rows,
    dedupe,
    listing_from_fixture,
    prefilter,
    reject_rows,
)
from paralax.agents.market_mapper.geo import emirates_in, parse_address
from paralax.agents.market_mapper.names import NameRules, core_tokens, jaro_winkler, name_tokens, similarity
from paralax.agents.market_mapper.stats import chao_lower_bound, chapman, size_estimates, wilson_interval
from paralax.agents.market_mapper.tiling import (
    RequestBudget,
    TilingConfig,
    classify_tile,
    free_allowance,
    projected_cost_usd,
    tile_query,
)

NOW = "2026-11-09T08:00:00+00:00"


@pytest.fixture(scope="module")
def defaults() -> EffectiveDefaults:
    kb = KnowledgeBase.load("market_mapper")
    return EffectiveDefaults(agent="market_mapper", base=dict(kb.defaults))


@pytest.fixture(scope="module")
def cfg(defaults) -> DedupeConfig:
    return DedupeConfig.from_defaults(defaults)


def fx(fid: str, name: str, **kw) -> dict:
    d = {
        "fixture_id": fid,
        "id": kw.pop("id", f"pid-{fid}"),
        "displayName": {"text": name},
        "formattedAddress": kw.pop("address", "Al Quoz, Dubai - United Arab Emirates"),
        "primaryType": kw.pop("type", "car_dealer"),
        "businessStatus": kw.pop("status", "OPERATIONAL"),
    }
    if "lat" in kw:
        d["location"] = {"latitude": kw.pop("lat"), "longitude": kw.pop("lng")}
    if "phone" in kw:
        d["nationalPhoneNumber"] = kw.pop("phone")
    if "web" in kw:
        d["websiteUri"] = kw.pop("web")
    d.update(kw)
    return d


def run(cfg, fixtures, *, dnt=(), emirates=None):
    ls = [listing_from_fixture(cfg, f) for f in fixtures]
    kept, rejected = prefilter(ls, cfg, allowed_emirates=emirates or ["Dubai", "Sharjah", "Abu Dhabi"])
    res = dedupe(kept, cfg)
    rows = build_rows(res, cfg, retrieved_at=NOW)
    rows, more = reject_rows(rows, do_not_target=list(dnt))
    return res, rows, rejected + more


# ----------------------------------------------------------------------------------------- names


def test_name_standardisation_strips_suffixes_articles_and_generic_tokens(cfg) -> None:
    rules: NameRules = cfg.rules
    assert name_tokens("Al-Saqr Motors L.L.C", rules) == ["saqr", "motors"]
    assert name_tokens("STAR MOTOR TRADING L.L.C.", rules) == ["star", "motor"]
    assert core_tokens(name_tokens("Star Motors", rules), cfg.generic_tokens["used_car_dealers"]) == ["star"]
    assert name_tokens("الصقر للسيارات ذ.م.م", rules)[0] == "صقر"


def test_similarity_takes_the_max_of_two_metrics() -> None:
    assert jaro_winkler("martha", "marhta") == pytest.approx(0.9611, abs=1e-4)
    assert similarity(["star"], ["star", "motor"]) == 1.0  # token subset
    assert similarity(["brightpath"], ["lumen"]) < 0.85


# ----------------------------------------------------------------------------------------- dedupe


def test_phone_merges_only_with_a_second_signal(cfg) -> None:
    res, rows, _ = run(
        cfg,
        [
            fx(
                "a",
                "Al Saqer Cars",
                phone="04-3217788",
                web="https://saqer.example",
                lat=25.1802,
                lng=55.3651,
            ),
            fx("b", "الصقر للسيارات", phone="+971 4 321 7788", lat=25.1803, lng=55.3650),
        ],
    )
    assert res.merged_groups() == [["a", "b"]]
    m = res.merges[0]
    assert m["rule"] == "MM-025" and "phone:+97143217788" in m["keys"]
    assert rows[0]["name"] == "Al Saqer Cars" and rows[0]["name_ar"] == "الصقر للسيارات"


def test_primary_place_is_the_most_rated_listing_not_the_first_met(cfg) -> None:
    # the Arabic duplicate is met first; the main listing (240 ratings) is still the primary place id
    _, rows, _ = run(
        cfg,
        [
            fx("b", "الصقر للسيارات", phone="+971 4 321 7788", lat=25.1803, lng=55.3650),
            fx(
                "a",
                "Al Saqer Cars",
                phone="04-3217788",
                web="https://saqer.example",
                lat=25.1802,
                lng=55.3651,
                userRatingCount=240,
            ),
        ],
    )
    (row,) = rows
    assert row["external_ids"]["google_place_id"] == "pid-a"
    assert row["external_ids"]["google_place_ids"] == ["pid-a", "pid-b"]


def test_shared_phone_with_conflicting_domains_goes_to_review(cfg) -> None:
    res, rows, _ = run(
        cfg,
        [
            fx(
                "s1",
                "BrightPath Physio",
                phone="04 339 1111",
                web="https://brightpath.example",
                lat=25.187,
                lng=55.279,
            ),
            fx(
                "s2",
                "Lumen Dermatology",
                phone="04 339 1111",
                web="https://lumen.example",
                lat=25.1871,
                lng=55.2791,
            ),
        ],
    )
    assert res.merged_groups() == [] and res.review_pairs() == [["s1", "s2"]]
    assert all("dedupe_review" in r["flags"] for r in rows)


def test_shared_phone_far_apart_without_a_name_match_is_review_not_merge(cfg) -> None:
    res, _, _ = run(
        cfg,
        [
            fx("x", "Desert Star Autos", phone="04 339 2222", lat=25.10, lng=55.20),
            fx("y", "Ocean Blue Motors", phone="04 339 2222", lat=25.25, lng=55.35),
        ],
    )
    assert res.merged_groups() == [] and res.review_pairs() == [["x", "y"]]


def test_place_id_and_franchise_domain(cfg) -> None:
    res, rows, _ = run(
        cfg,
        [
            fx("j1", "Noor Jewellers", id="same", phone="04 225 6600"),
            fx("j2", "مجوهرات نور", id="same", phone="04 225 6600"),
            fx(
                "g1",
                "AutoNova Used Al Quoz",
                web="https://autonova.example/a",
                phone="04 885 3300",
                address="Al Quoz 3, Dubai - United Arab Emirates",
            ),
            fx(
                "g2",
                "AutoNova Used Sharjah",
                web="https://www.autonova.example/",
                phone="06 555 4321",
                address="Industrial Area 4, Sharjah - United Arab Emirates",
            ),
            fx(
                "g3",
                "AutoNova Partner Gulf Wheels",
                web="https://gulfwheels.example",
                phone="07 233 4455",
                address="Al Nakheel, Sharjah - United Arab Emirates",
            ),
        ],
    )
    assert sorted(res.merged_groups()) == [["g1", "g2"], ["j1", "j2"]]
    group = next(r for r in rows if r["is_group"])
    assert group["name"] == "AutoNova" and len(group["branches"]) == 2
    assert {"kind": "branches", "value": 2} in [
        {k: s[k] for k in ("kind", "value")} for s in group["size_signal"]
    ]
    assert next(r for r in rows if r["ref"] == "g3")["group"] == "AutoNova"


def test_fuzzy_merge_only_inside_a_block_on_the_same_site(cfg) -> None:
    res, _, _ = run(
        cfg,
        [
            fx("a1", "Star Motors", phone="050 123 4567", lat=25.1745, lng=55.3790),
            fx("a2", "STAR MOTOR TRADING L.L.C.", web="https://starmotor.example", lat=25.1746, lng=55.3791),
            fx(
                "n1",
                "Al Noor Medical Centre",
                type="medical_clinic",
                phone="06 555 8800",
                address="Al Majaz, Sharjah - United Arab Emirates",
                lat=25.329,
                lng=55.39,
            ),
            fx(
                "n2",
                "Al Noor Polyclinic",
                type="medical_clinic",
                phone="02 444 9900",
                address="Khalidiya, Abu Dhabi - United Arab Emirates",
                lat=24.47,
                lng=54.35,
            ),
        ],
    )
    assert res.merged_groups() == [["a1", "a2"]]
    assert res.merges[0]["rule"] == "MM-024"


# ----------------------------------------------------------------------------------------- rows + rejections


def test_rejections_and_row_standards(cfg) -> None:
    _, rows, rejected = run(
        cfg,
        [
            fx("r1", "Marina Smile Dental", type="dental_clinic"),
            fx("r2", "Velvet Lash", type="beauty_salon", web="https://instagram.com/velvet.example"),
            fx(
                "r3",
                "Corniche Clinic",
                type="medical_clinic",
                web="https://facebook.com/corniche.example",
                phone="02 444 7788",
                address="Corniche, Abu Dhabi - United Arab Emirates",
            ),
            fx("r4", "Oasis Dental", type="dental_clinic", phone="12345"),
            fx(
                "k1",
                "Speedway Rent A Car",
                type="car_rental",
                phone="04 321 9900",
                status="CLOSED_PERMANENTLY",
            ),
            fx(
                "k2", "Coastline Rentals", type="car_rental", phone="04 222 3344", status="CLOSED_TEMPORARILY"
            ),
            fx("f1", "Falcons GT Motors", phone="04 321 6600", web="https://falconsgt.example"),
            fx(
                "o1",
                "Muscat Auto",
                internationalPhoneNumber="+968 2412 3456",
                address="Al Khuwair, Muscat, Oman",
            ),
        ],
        dnt=["Falcons GT"],
    )
    got = {(r["fixture_id"], r["reason"]) for r in rejected}
    assert got == {
        ("r1", "no_contact"),
        ("r2", "platform_only"),
        ("r4", "no_contact"),
        ("k1", "closed"),
        ("f1", "do_not_target"),
        ("o1", "outside_geography"),
    }
    r3 = next(r for r in rows if r["ref"] == "r3")
    assert r3["website"] is None and r3["profile_urls"] == ["https://facebook.com/corniche.example"]
    assert r3["phones"][0]["e164"] == "+97124447788" and r3["phones"][0]["type"] == "fixed"
    assert r3["emirate"] == "Abu Dhabi" and r3["sources"][0]["retrieved_at"] == NOW
    assert next(r for r in rows if r["ref"] == "k2")["flags"] == ["closed_temporarily"]


def test_one_industry_per_company_with_also_fits(cfg) -> None:
    _, rows, _ = run(
        cfg,
        [
            fx("d1", "Desert Rose Motors", types=["car_dealer", "car_rental"], phone="04 321 5500"),
            fx("d2", "Coastline Rentals", type="car_rental", phone="04 222 3344"),
        ],
    )
    seg = assign_industries(rows, cfg, segments=["used_car_dealers", "car_rental"])
    assert seg == {"used_car_dealers": ["d1"], "car_rental": ["d2"]}
    assert rows[0]["also_fits"] == ["car_rental"]
    seg2 = assign_industries(rows, cfg, mapped_industry="used_car_dealers")
    assert seg2 == {"used_car_dealers": ["d1", "d2"]}


def test_explicit_wrong_places_category_is_rejected_but_unknown_type_is_kept_for_review(cfg) -> None:
    listings = [
        listing_from_fixture(cfg, fx("dealer", "Desert Motors", phone="04 321 5500", type="car_dealer")),
        listing_from_fixture(cfg, fx("rental", "Coastline Rentals", phone="04 222 3344", type="car_rental")),
        listing_from_fixture(
            cfg,
            fx(
                "unknown",
                "Desert Services",
                phone="04 999 7788",
                web="https://desertservices.example",
                type="accounting",
            ),
        ),
    ]
    rows = build_rows(dedupe(listings, cfg), cfg, retrieved_at=NOW)
    kept, rejected = reject_rows(
        rows,
        do_not_target=[],
        cfg=cfg,
        allowed_industries=["used_car_dealers"],
    )
    assert {row["ref"] for row in kept} == {"dealer", "unknown"}
    assert [(row["fixture_id"], row["reason"]) for row in rejected] == [("rental", "irrelevant_to_brief")]


# ----------------------------------------------------------------------------------------- geography


def test_address_and_brief_geography() -> None:
    assert parse_address("Industrial Area 2, Sharjah - United Arab Emirates").emirate == "Sharjah"
    assert parse_address("سوق العوير للسيارات، دبي").emirate == "Dubai"
    assert parse_address("Ras Al Khor Auto Market, Dubai").emirate == "Dubai"
    assert parse_address("Al Khuwair, Muscat, Oman").country == ""
    assert parse_address("Main St, Al Ain - United Arab Emirates").city == "Al Ain"
    allx = ["Abu Dhabi", "Dubai", "Sharjah", "Ajman", "Umm Al Quwain", "Ras Al Khaimah", "Fujairah"]
    assert emirates_in("UAE", all_emirates=allx) == allx
    assert emirates_in("Dubai and Sharjah", all_emirates=allx) == ["Dubai", "Sharjah"]
    assert emirates_in("Riyadh", all_emirates=allx) == []


# ----------------------------------------------------------------------------------------- tiling + pricing


def test_tile_classification_follows_the_cap_and_min_size(defaults) -> None:
    t = TilingConfig.from_defaults(defaults)
    assert classify_tile(60, 10000, t) == {
        "status": "saturated",
        "action": "split_quadtree",
        "children": 4,
        "child_side_m": 5000,
    }
    assert classify_tile(37, 10000, t)["status"] == "complete"
    assert classify_tile(60, 500, t) == {"status": "saturated", "action": "split_by_subquery"}


class CappedSearch:
    """60 results anywhere in the north-west quarter, 5 elsewhere: the first tile saturates and splits."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self, query, *, location_restriction, language, page_token=None):
        self.calls += 1
        r: Rect = location_restriction
        dense = (
            r.high.latitude > 25.2 and r.low.longitude < 55.2 and (r.high.latitude - r.low.latitude) > 0.05
        )
        total = 60 if dense else 5
        start = int(page_token or 0)
        n = min(20, total - start)
        places = [
            Place(id=f"{r.low.latitude:.4f}:{r.low.longitude:.4f}:{start + i}", name="x") for i in range(n)
        ]
        nxt = start + n
        return PlacesPage(places=places, next_page_token=str(nxt) if nxt < total else None)


def test_tile_query_splits_saturated_tiles_and_respects_the_budget(defaults) -> None:
    t = TilingConfig.from_defaults(defaults)
    area = Rect(low=LatLng(latitude=25.15, longitude=55.10), high=LatLng(latitude=25.30, longitude=55.25))
    search = CappedSearch()
    out = tile_query(
        search, "used cars", language="en", area=area, area_id="Dubai", cfg=t, budget=RequestBudget(None)
    )
    split = [x for x in out.tiles if x["action"] == "split_quadtree"]
    assert split and all(x["pages"] == t.max_pages for x in split)
    assert any(x["side_m"] == t.initial_side_m / 2 for x in out.tiles)
    assert out.requests == search.calls
    capped = tile_query(
        CappedSearch(), "used cars", language="en", area=area, area_id="Dubai", cfg=t, budget=RequestBudget(2)
    )
    assert capped.requests == 2 and capped.stopped_by_budget


def test_pricing_projection(defaults) -> None:
    pricing = defaults.get("places.pricing")
    assert free_allowance(pricing, "text_search_ids_only") == float("inf")
    assert (
        projected_cost_usd(2400, pricing=pricing, key="text_search_enterprise", free_remaining=1000) == 49.0
    )
    assert projected_cost_usd(64, pricing=pricing, key="text_search_enterprise", free_remaining=1000) == 0.0


def test_paid_places_adapter_triggers_a_proposal_before_any_request(defaults) -> None:
    from paralax.agents.base import AgentContext
    from paralax.agents.market_mapper.agent import SPEND_KEY, _Run
    from paralax.agents.market_mapper.geo import emirate_bboxes
    from paralax.core.clock import FrozenClock

    class PaidPlaces:
        name, sku, fields = "google", "enterprise", ("places.id",)

        def search(self, *a, **k):  # pragma: no cover - must not be called
            raise AssertionError("no paid request before approval")

    ctx = AgentContext(
        session=None,
        clock=FrozenClock(datetime(2026, 11, 9, tzinfo=UTC)),
        settings=None,
        campaign_id="c1",
        job_id=None,
        adapters={},
        llm=None,
        knowledge=None,
        defaults=defaults,
    )
    r = _Run(ctx)
    boxes, _ = emirate_bboxes(defaults)
    budget, report = r.plan_budget(
        PaidPlaces(), {"Abu Dhabi": boxes["Abu Dhabi"]}, 6, campaign_id="c1", budget_usd=0
    )
    assert budget is None and report["proposal_required"] and r.wait
    assert (
        r.proposals[0].default_key == SPEND_KEY
        and r.proposals[0].proposed_value == report["projected_cost_usd"]
    )
    free, report2 = r.plan_budget(
        SimpleNamespace(name="fake"), {"Dubai": boxes["Dubai"]}, 6, campaign_id="c1", budget_usd=0
    )
    assert free is not None and free.limit is None and report2["projected_cost_usd"] == 0.0


# ----------------------------------------------------------------------------------------- statistics


def test_wilson_chapman_and_chao() -> None:
    lo, hi = wilson_interval(34, 40, 0.95)
    assert (round(lo, 3), round(hi, 3)) == (0.709, 0.929)
    ch = chapman(200, 60, 51, level=0.95)
    assert ch["n_hat"] == pytest.approx(234.8, abs=0.05)
    assert [round(x, 1) for x in ch["ci95"]] == [213.8, 255.8]
    assert chao_lower_bound(200, 60, 51) == pytest.approx(331.4, abs=0.05)
    est = size_estimates(200, 60, 51, level=0.95, min_overlap=7)
    assert "dependence_suspected" in est["flags"]
    assert size_estimates(200, 60, 3, level=0.95, min_overlap=7)["flags"] == ["overlap_too_small"]
