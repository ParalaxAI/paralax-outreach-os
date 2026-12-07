"""Free company discovery from OpenStreetMap (Overpass API): the no-key, no-cost ``places`` implementation.

Owner decision 10 Nov 2026: Google Places is paid, so company lists come from OpenStreetMap by default.
- Source: https://overpass-api.de (and a mirror). Data © OpenStreetMap contributors, ODbL. We send a
  descriptive User-Agent, query each tag group once for the whole UAE and cache it on disk for 24 hours
  (be polite: one request per tag group per day, not one per map cell).
- The industry text of a query ("used car dealers", "dental clinics") is mapped to OSM tags; anything unmapped
  falls back to a name match on the query's words.
- Only businesses with a name AND a way to reach them (a phone or a website) are returned: the rest cannot be
  contacted, so they are not companies we can work with.
- Coverage is thinner than Google's (many UAE shops have no phone or website in OSM). The Market Mapper
  reports how many it found; the Contact Finder then reads each company's own website for its public
  WhatsApp number.
- Not billed (no ``sku``), no reviews (``details`` returns the place without them).
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from paralax.adapters.capabilities.places import (
    Circle,
    LatLng,
    Place,
    PlacesPage,
    Rect,
    TileSearchResult,
    haversine_m,
)
from paralax.orchestrator.errors import Permanent, Retryable

USER_AGENT = "ParalaxResearchBot/0.1 (UAE business discovery; contact via website)"
ENDPOINTS = ("https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter")
UAE_BBOX = (22.4, 51.4, 26.2, 56.6)  # south, west, north, east
CACHE_DIR = Path("var") / "osm_cache"
CACHE_TTL_S = 24 * 3600

# industry words -> OSM tag filters ("key=value|value2"); every group that matches the query is unioned
TAG_GROUPS: list[tuple[re.Pattern[str], list[str]]] = [
    (
        re.compile(r"\b(car|cars|auto|automotive|vehicle|motor|motors|dealer|dealers|showroom)\b", re.I),
        ["shop=car", "amenity=car_dealer"],
    ),
    (
        re.compile(
            r"\b(clinic|clinics|dental|dentist|dentists|doctor|doctors|medical|physio\w*|polyclinic)\b", re.I
        ),
        ["amenity=clinic|dentist|doctors", "healthcare=clinic|dentist|doctor"],
    ),
    (
        re.compile(
            r"\b(real estate|realty|broker|brokers|brokerage|property|properties|estate agent\w*)\b", re.I
        ),
        ["office=estate_agent"],
    ),
    (re.compile(r"\b(account\w*|audit\w*|bookkeep\w*|tax)\b", re.I), ["office=accountant|tax_advisor"]),
    (re.compile(r"\b(law|lawyer|lawyers|legal|advocate\w*)\b", re.I), ["office=lawyer"]),
    (re.compile(r"\b(restaurant|restaurants|cafe|cafes|cafés?)\b", re.I), ["amenity=restaurant|cafe"]),
    (
        re.compile(r"\b(salon|salons|beauty|barber\w*|spa|spas)\b", re.I),
        ["shop=hairdresser|beauty", "amenity=spa"],
    ),
    (re.compile(r"\b(gym|gyms|fitness)\b", re.I), ["leisure=fitness_centre"]),
    # hotels (owner, 21 Nov 2026: guest-chatbot campaign): hotels, hotel apartments, resorts, guest houses
    (
        re.compile(r"\b(hotel|hotels|resort|resorts|motel|motels|hostel|hostels|guest ?house\w*)\b", re.I),
        ["tourism=hotel|apartment|motel|guest_house|hostel"],
    ),
    # interior designers (owner, 21 Nov 2026); taginfo counts on 21 Nov: shop=interior_decoration ~28k,
    # office=interior_design ~400, craft=interior_decorator ~200
    (
        re.compile(r"\b(interior\w*|fit[- ]?outs?|decorat\w*)\b", re.I),
        ["office=interior_design", "craft=interior_decorator", "shop=interior_decoration"],
    ),
    (re.compile(r"\b(jewel\w*|gold)\b", re.I), ["shop=jewelry"]),
    (
        re.compile(r"\b(school|schools|academy|academies|nursery|nurseries|training)\b", re.I),
        ["amenity=school|kindergarten|language_school|college"],
    ),
    (
        re.compile(r"\b(travel|tour|tours|agency|agencies)\b", re.I),
        ["shop=travel_agency", "office=travel_agent"],
    ),
    (re.compile(r"\b(insurance)\b", re.I), ["office=insurance"]),
    (re.compile(r"\b(furniture)\b", re.I), ["shop=furniture"]),
    (re.compile(r"\b(supermarket|grocery|groceries)\b", re.I), ["shop=supermarket|convenience"]),
]
# not a dealer / broker / clinic even though OSM tags it close by: rental brands, parts, repair, tyres, wash
NOT_DEALERS = re.compile(
    r"\b(rent|rental|rent a car|leasing|spare|spares|parts|garage|workshop|repair|service cent(?:er|re)|"
    r"tyre|tyres|tire|tires|car wash|accessories|insurance|towing|recovery|driving school|scrap|"
    # rental brands whose names carry no "rent" (dry run 13 Nov 2026: Europcar was mapped as a dealer)
    r"europcar|hertz|avis|sixt|thrifty|enterprise rent|dollar rent|national car|ekar|udrive)\b",
    re.I,
)
STOP = {
    "in",
    "the",
    "and",
    "for",
    "uae",
    "dubai",
    "sharjah",
    "abu",
    "dhabi",
    "ajman",
    "best",
    "near",
    "companies",
}

# nearest emirate capital decides the emirate shown in the address (the Market Mapper reads it from there)
CAPITALS = {
    "Dubai": (25.20, 55.27),
    "Sharjah": (25.35, 55.40),
    "Ajman": (25.41, 55.50),
    "Umm Al Quwain": (25.56, 55.55),
    "Ras Al Khaimah": (25.79, 55.95),
    "Fujairah": (25.12, 56.33),
    "Abu Dhabi": (24.45, 54.38),
}
PHONE_KEYS = ("phone", "contact:phone", "contact:mobile", "mobile")
SITE_KEYS = ("website", "contact:website", "url")


def filters_for(query: str) -> list[str]:
    """OSM tag filters for an industry query; a name-regex filter (``~name=...``) when no group matches."""
    out: list[str] = []
    for pat, tags in TAG_GROUPS:
        if pat.search(query or ""):
            out += [t for t in tags if t not in out]
    if out:
        return out
    words = [w for w in re.findall(r"[A-Za-z]{4,}", query or "") if w.lower() not in STOP]
    return [f"~name={'|'.join(sorted({w.lower() for w in words}))}"] if words else []


def _statement(flt: str) -> str:
    box = f"({UAE_BBOX[0]},{UAE_BBOX[1]},{UAE_BBOX[2]},{UAE_BBOX[3]})"
    if flt.startswith("~name="):
        return f'nwr["name"~"{flt[6:]}",i]{box};'
    key, _, val = flt.partition("=")
    op = f'["{key}"~"^({val})$"]' if "|" in val else f'["{key}"="{val}"]'
    return f'nwr{op}["name"]{box};'


def overpass_query(filters: list[str]) -> str:
    return "[out:json][timeout:90];(" + "".join(_statement(f) for f in filters) + ");out center tags;"


def _first(tags: dict[str, str], keys: tuple[str, ...]) -> str | None:
    for k in keys:
        v = (tags.get(k) or "").split(";")[0].strip()
        if v:
            return v
    return None


def _website(raw: str | None) -> str | None:
    if not raw:
        return None
    raw = raw.strip()
    return raw if raw.startswith(("http://", "https://")) else f"https://{raw}"


def emirate_for(lat: float, lng: float, tags: dict[str, str] | None = None) -> str:
    text = " ".join((tags or {}).get(k, "") for k in ("addr:city", "addr:state", "addr:province")).casefold()
    for name in CAPITALS:
        if name.casefold() in text:
            return name
    return min(CAPITALS, key=lambda n: (CAPITALS[n][0] - lat) ** 2 + (CAPITALS[n][1] - lng) ** 2)


def to_place(el: dict[str, Any]) -> Place | None:
    tags = dict(el.get("tags") or {})
    name = (tags.get("name:en") or tags.get("name") or "").strip()
    c = el.get("center") or ({"lat": el.get("lat"), "lon": el.get("lon")} if "lat" in el else None)
    phone, site = _first(tags, PHONE_KEYS), _website(_first(tags, SITE_KEYS))
    if not name or not c or c.get("lat") is None or not (phone or site):
        return None  # no way to reach it: not a company we can work with
    street = " ".join(x for x in (tags.get("addr:housenumber"), tags.get("addr:street")) if x)
    emirate = emirate_for(float(c["lat"]), float(c["lon"]), tags)
    address = ", ".join(
        x
        for x in (
            street,
            tags.get("addr:suburb") or tags.get("addr:district"),
            emirate,
            "United Arab Emirates",
        )
        if x
    )
    kind = el.get("type", "node")
    types = [
        f"{k}={tags[k]}"
        for k in ("shop", "amenity", "office", "healthcare", "leisure", "tourism", "craft")
        if k in tags
    ]
    return Place(
        id=f"osm:{kind}/{el['id']}",
        name=name,
        address=address,
        phone=phone,
        website=site,
        types=types,
        location=LatLng(latitude=float(c["lat"]), longitude=float(c["lon"])),
        google_maps_uri=f"https://www.openstreetmap.org/{kind}/{el['id']}",
        business_status="OPERATIONAL",
    )


class OsmPlaces:
    name = "osm"  # no ``sku``: not billed

    def __init__(
        self,
        *,
        transport: httpx.BaseTransport | None = None,
        cache_dir: Path | None = CACHE_DIR,
        endpoints: tuple[str, ...] = ENDPOINTS,
        timeout: float = 100.0,
        now: Any = None,
        retry_pause_s: float = 5.0,
    ) -> None:
        self._client = httpx.Client(
            timeout=timeout,
            transport=transport,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        )
        self.cache_dir = cache_dir
        self.endpoints = endpoints
        self.retry_pause_s = retry_pause_s
        self._mem: dict[str, tuple[float, list[Place]]] = {}
        self._now = now or time.time

    # ---------------------------------------------------------------- fetch (once per tag group per day)

    def _all(self, query: str) -> list[Place]:
        flts = filters_for(query)
        if not flts:
            return []
        key = hashlib.sha256("|".join(sorted(flts)).encode()).hexdigest()[:16]
        hit = self._mem.get(key)
        if hit and self._now() - hit[0] < CACHE_TTL_S:
            return hit[1]
        places = self._from_disk(key)
        if places is None:
            places = self._fetch(flts)
            self._to_disk(key, places)
        self._mem[key] = (self._now(), places)
        return places

    def _fetch(self, flts: list[str]) -> list[Place]:
        last: Exception | None = None
        for url in (*self.endpoints, *self.endpoints):  # two rounds: the public servers are sometimes busy
            if last is not None:
                time.sleep(self.retry_pause_s)
            try:
                r = self._client.post(url, data={"data": overpass_query(flts)})
            except httpx.HTTPError as exc:
                last = exc
                continue
            if r.status_code == 200:
                try:  # a busy server can answer 200 with an empty or HTML body: try the next one
                    els = r.json().get("elements") or []
                except ValueError:
                    last = Retryable("overpass 200 without JSON")
                    continue
                seen: dict[str, Place] = {}
                dealers = any(f.startswith(("shop=car", "amenity=car_dealer")) for f in flts)
                for el in els:
                    p = to_place(el)
                    if p is None or (dealers and NOT_DEALERS.search(p.name)):
                        continue
                    seen.setdefault(p.id, p)
                return list(seen.values())
            last = (
                Retryable(f"overpass {r.status_code}")
                if r.status_code in (429, 502, 503, 504)
                else Permanent(f"overpass {r.status_code}: {r.text[:120]}")
            )
        if isinstance(last, Permanent):
            raise last
        raise Retryable(f"openstreetmap unreachable: {type(last).__name__}")

    def _from_disk(self, key: str) -> list[Place] | None:
        if self.cache_dir is None:
            return None
        f = self.cache_dir / f"{key}.json"
        try:
            blob = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if self._now() - float(blob.get("at", 0)) > CACHE_TTL_S:
            return None
        return [Place(**p) for p in blob.get("places") or []]

    def _to_disk(self, key: str, places: list[Place]) -> None:
        if self.cache_dir is None:
            return
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            (self.cache_dir / f"{key}.json").write_text(
                json.dumps(
                    {
                        "at": self._now(),
                        "fetched": datetime.now(UTC).isoformat(),
                        "places": [p.model_dump(mode="json") for p in places],
                    }
                ),
                encoding="utf-8",
            )
        except OSError:  # a read-only disk only costs a refetch
            pass

    # ---------------------------------------------------------------- PlacesSearch

    def search(
        self,
        query: str,
        *,
        location_restriction: Circle | Rect | None = None,
        language: str = "en",
        page_token: str | None = None,
    ) -> PlacesPage:
        if page_token:
            return PlacesPage()
        out = []
        for p in self._all(query):
            if p.location is None:
                continue
            if isinstance(location_restriction, Rect) and not location_restriction.contains(p.location):
                continue
            if (
                isinstance(location_restriction, Circle)
                and haversine_m(location_restriction.center, p.location) > location_restriction.radius_m
            ):
                continue
            out.append(p)
        return PlacesPage(places=out)

    def tile_search(self, query: str, *, bbox: Rect, cell_km: float = 5.0) -> TileSearchResult:
        page = self.search(query, location_restriction=bbox)
        return TileSearchResult(places=page.places, cells_searched=1, requests=0)

    def details(self, place_id: str) -> Place:
        """OSM has no ratings or reviews: the place as listed (reviews: the ``reviews`` capability)."""
        for _ts, places in self._mem.values():
            for p in places:
                if p.id == place_id:
                    return p
        raise Permanent(f"unknown OpenStreetMap place {place_id}")

    def close(self) -> None:
        self._client.close()


def _factory(ctx: Any) -> OsmPlaces:
    return OsmPlaces()


from paralax.adapters.registry import register_impl  # noqa: E402

register_impl("places", "osm", _factory)
