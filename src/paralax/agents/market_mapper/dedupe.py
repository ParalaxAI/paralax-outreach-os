"""Listings -> companies: standardise (MM-022), dedupe (MM-023 to MM-027), build handover rows (MM-026 to
MM-032) and reject what cannot be handed over (MM-010, MM-020, MM-028, MM-029). Pure and deterministic.

Merge order (``dedupe.order`` in defaults.yaml):
1. same place_id -> same place;
2. same own-domain -> same company (several sites = branches; MM-026);
3. same E.164 phone -> same company only with a second signal (name similarity >= review threshold, or the
same
   site); conflicting own-domains or no second signal -> review, never a silent merge;
4. fuzzy names, only inside a block (emirate + primary type, or the 3-digit phone prefix), same script only.
Every merge is logged with its rule id and keys (MM-027); nothing is deleted.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import phonenumbers

from paralax.adapters.capabilities.places import LatLng, Place, haversine_m
from paralax.agents.market_mapper.geo import Location, parse_address
from paralax.agents.market_mapper.names import (
    NameRules,
    basic,
    common_leading_words,
    core_tokens,
    name_tokens,
    script,
    similarity,
)
from paralax.domain.normalize import normalize_domain, normalize_phone, phone_region

# ----------------------------------------------------------------------------------------- config


@dataclass(frozen=True)
class DedupeConfig:
    same_site_m: float
    cross_script_same_site_m: float
    auto_merge_threshold: float
    review_threshold: float
    platform_domains: tuple[str, ...]
    rules: NameRules
    generic_tokens: Mapping[str, tuple[str, ...]]
    type_to_industry: Mapping[str, str]
    default_region: str
    strict_type_filtering: bool
    drop_status: frozenset[str]
    flag_status: frozenset[str]

    @classmethod
    def from_defaults(cls, d: Any) -> DedupeConfig:
        def need(key: str) -> Any:
            v = d.get(key)
            if v is None:
                raise KeyError(f"market_mapper defaults.yaml is missing {key!r}")
            return v

        type_map = need("places.type_map")
        t2i: dict[str, str] = {}
        for industry, cfg in type_map.items():
            for t in [cfg.get("included_type"), *(cfg.get("also_types") or [])]:
                if t:
                    t2i.setdefault(str(t), str(industry))
        generic = {str(k): tuple(str(x) for x in v or []) for k, v in (need("dedupe.generic_tokens")).items()}
        return cls(
            same_site_m=float(need("dedupe.same_site_m")),
            cross_script_same_site_m=float(need("dedupe.cross_script_same_site_m")),
            auto_merge_threshold=float(need("dedupe.auto_merge_threshold")),
            review_threshold=float(need("dedupe.review_threshold")),
            platform_domains=tuple(str(x).lower() for x in need("dedupe.platform_domains")),
            rules=NameRules.from_lists(need("dedupe.legal_suffixes"), need("dedupe.articles")),
            generic_tokens=generic,
            type_to_industry=t2i,
            default_region=str(need("geography.default_phone_region")),
            strict_type_filtering=bool(need("places.strict_type_filtering")),
            drop_status=frozenset(str(x) for x in need("places.drop_business_status")),
            flag_status=frozenset(str(x) for x in need("places.flag_business_status")),
        )

    def is_platform(self, domain: str) -> bool:
        d = (domain or "").lower()
        return any(d == p or d.endswith("." + p) for p in self.platform_domains)


# ----------------------------------------------------------------------------------------- listings


@dataclass
class Listing:
    ref: str
    place_id: str
    name: str
    script: str
    address: str
    location: Location
    latlng: LatLng | None
    phones: list[str]
    invalid_phones: list[str]
    website: str | None
    domain: str
    profile_urls: list[str]
    primary_type: str
    types: list[str]
    business_status: str
    user_rating_count: int | None
    maps_uri: str
    query: str
    language: str
    industry_hint: str
    tokens: list[str]
    core: list[str]

    @property
    def place_url(self) -> str:
        return self.maps_uri or f"https://www.google.com/maps/place/?q=place_id:{self.place_id}"


def _site_parts(cfg: DedupeConfig, url: str | None) -> tuple[str | None, str, list[str]]:
    """(own website URL or None, own domain or "", platform profile URLs)."""
    if not url:
        return None, "", []
    dom = normalize_domain(url)
    if not dom:
        return None, "", []
    if cfg.is_platform(dom):
        return None, "", [url]
    return url, dom, []


def _phones(cfg: DedupeConfig, raw: Iterable[str | None]) -> tuple[list[str], list[str]]:
    good, bad = [], []
    for r in raw:
        if not r:
            continue
        e164 = normalize_phone(str(r), cfg.default_region)
        if e164:
            if e164 not in good:
                good.append(e164)
        else:
            bad.append(str(r))
    return good, bad


def _make(
    cfg: DedupeConfig,
    *,
    ref: str,
    place_id: str,
    name: str,
    address: str,
    latlng: LatLng | None,
    phones_raw: Iterable[str | None],
    website_raw: str | None,
    primary_type: str,
    types: list[str],
    business_status: str,
    user_rating_count: int | None,
    maps_uri: str,
    query: str,
    language: str,
) -> Listing:
    website, domain, profiles = _site_parts(cfg, website_raw)
    phones, invalid = _phones(cfg, phones_raw)
    ptype = primary_type or (types[0] if types else "")
    hint = cfg.type_to_industry.get(ptype) or next(
        (cfg.type_to_industry[t] for t in types if t in cfg.type_to_industry), ""
    )
    toks = name_tokens(name, cfg.rules)
    return Listing(
        ref=ref,
        place_id=place_id,
        name=name.strip(),
        script=script(name),
        address=address,
        location=parse_address(address),
        latlng=latlng,
        phones=phones,
        invalid_phones=invalid,
        website=website,
        domain=domain,
        profile_urls=profiles,
        primary_type=ptype,
        types=list(dict.fromkeys([*([ptype] if ptype else []), *types])),
        business_status=business_status or "",
        user_rating_count=user_rating_count,
        maps_uri=maps_uri,
        query=query,
        language=language,
        industry_hint=hint,
        tokens=toks,
        core=core_tokens(toks, cfg.generic_tokens.get(hint, ())),
    )


def listing_from_fixture(cfg: DedupeConfig, d: Mapping[str, Any]) -> Listing:
    """A Places API (New) shaped dict, as in the test cases (``displayName.text``, ``websiteUri`` ...)."""
    dn = d.get("displayName") or {}
    loc = d.get("location") or None
    q = d.get("query") or {}
    name = str(dn.get("text") if isinstance(dn, Mapping) else dn or d.get("name") or "")
    return _make(
        cfg,
        ref=str(d.get("fixture_id") or d.get("id")),
        place_id=str(d.get("id") or ""),
        name=name,
        address=str(d.get("formattedAddress") or ""),
        latlng=LatLng(latitude=float(loc["latitude"]), longitude=float(loc["longitude"])) if loc else None,
        phones_raw=[d.get("internationalPhoneNumber"), d.get("nationalPhoneNumber")],
        website_raw=d.get("websiteUri"),
        primary_type=str(d.get("primaryType") or ""),
        types=[str(t) for t in d.get("types") or []],
        business_status=str(d.get("businessStatus") or ""),
        user_rating_count=d.get("userRatingCount"),
        maps_uri=str(d.get("googleMapsUri") or ""),
        query=str(q.get("textQuery") or "") if isinstance(q, Mapping) else str(q),
        language=str(
            (q.get("languageCode") if isinstance(q, Mapping) else "") or dn.get("languageCode") or ""
        ),
    )


def listing_from_place(cfg: DedupeConfig, p: Place, *, query: str, language: str) -> Listing:
    return _make(
        cfg,
        ref=f"{p.id}#{language}",
        place_id=p.id,
        name=p.name,
        address=p.address,
        latlng=p.location,
        phones_raw=[p.phone],
        website_raw=p.website,
        primary_type=p.types[0] if p.types else "",
        types=list(p.types),
        business_status=p.business_status or "",
        user_rating_count=p.user_rating_count,
        maps_uri=p.google_maps_uri or "",
        query=query,
        language=language,
    )


# ----------------------------------------------------------------------------------------- pre-filters


def prefilter(
    listings: Sequence[Listing], cfg: DedupeConfig, *, allowed_emirates: Sequence[str]
) -> tuple[list[Listing], list[dict[str, Any]]]:
    """Drop permanently closed places (MM-020) and places outside the geography (MM-010) before dedupe."""
    keep, rejected = [], []
    allowed = {e.casefold() for e in allowed_emirates}
    for li in listings:
        if li.business_status in cfg.drop_status:
            rejected.append(
                {"fixture_id": li.ref, "place_id": li.place_id, "name": li.name, "reason": "closed"}
            )
            continue
        regions = {r for r in (phone_region(p) for p in li.phones) if r}
        if li.location.emirate:
            outside = li.location.emirate.casefold() not in allowed
        elif li.location.country == "AE":
            outside = False  # in the UAE, emirate unknown: kept, and the row shows the gap
        else:
            # an address that names no emirate and not the UAE, or a foreign phone, is outside
            outside = bool(li.address) or bool(regions - {"AE"})
        if outside:
            rejected.append(
                {
                    "fixture_id": li.ref,
                    "place_id": li.place_id,
                    "name": li.name,
                    "reason": "outside_geography",
                }
            )
            continue
        keep.append(li)
    return keep, rejected


# ----------------------------------------------------------------------------------------- dedupe


@dataclass
class DedupeResult:
    groups: list[list[Listing]]
    merges: list[dict[str, Any]] = field(default_factory=list)
    review: list[dict[str, Any]] = field(default_factory=list)

    def merged_groups(self) -> list[list[str]]:
        return [[li.ref for li in g] for g in self.groups if len(g) > 1]

    def review_pairs(self) -> list[list[str]]:
        return [list(r["pair"]) for r in self.review]


class _UF:
    def __init__(self, n: int) -> None:
        self.parent = list(range(n))

    def find(self, i: int) -> int:
        while self.parent[i] != i:
            self.parent[i] = self.parent[self.parent[i]]
            i = self.parent[i]
        return i

    def union(self, a: int, b: int) -> tuple[int, int] | None:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return None
        keep, gone = min(ra, rb), max(ra, rb)
        self.parent[gone] = keep
        return keep, gone


def _distance(a: Listing, b: Listing) -> float | None:
    if a.latlng is None or b.latlng is None:
        return None
    return haversine_m(a.latlng, b.latlng)


def _same_site(a: Listing, b: Listing, limit_m: float) -> bool | None:
    d = _distance(a, b)
    if d is not None:
        return d <= limit_m
    if a.address and b.address and basic(a.address) == basic(b.address):
        return True
    return None


def _phone_prefix(e164: str, digits: int = 3) -> str:
    try:
        num = phonenumbers.parse(e164, None)
    except phonenumbers.NumberParseException:
        return ""
    return f"{num.country_code}:{str(num.national_number)[:digits]}"


def _blocks(li: Listing) -> set[str]:
    keys = set()
    if li.location.emirate and li.primary_type:
        keys.add(f"et:{li.location.emirate}|{li.primary_type}")
    for p in li.phones:
        pre = _phone_prefix(p)
        if pre:
            keys.add(f"ph:{pre}")
    return keys


def dedupe(listings: Sequence[Listing], cfg: DedupeConfig) -> DedupeResult:
    n = len(listings)
    uf = _UF(n)
    members: dict[int, list[int]] = {i: [i] for i in range(n)}
    merges: list[dict[str, Any]] = []
    review: dict[frozenset[int], dict[str, Any]] = {}

    def domains(i: int) -> set[str]:
        return {listings[j].domain for j in members[uf.find(i)] if listings[j].domain}

    def union(a: int, b: int, rule: str, keys: list[str], sim: float | None = None) -> None:
        ra, rb = uf.find(a), uf.find(b)
        res = uf.union(a, b)
        if res is None:
            return
        keep, gone = res
        moved = members.pop(gone)
        if keep != ra and keep != rb:  # pragma: no cover - union keeps one of the two roots
            raise AssertionError
        # the kept record is the surviving group's earliest listing, chosen BEFORE the merge, so a listing
        # never appears to merge into itself
        kept_ref = listings[min(members[keep])].ref
        members[keep].extend(moved)
        merges.append(
            {
                "kept": kept_ref,
                "merged": [listings[j].ref for j in sorted(moved)],
                "pair": [listings[a].ref, listings[b].ref],
                "rule": rule,
                "keys": keys,
                "similarity": None if sim is None else round(sim, 4),
            }
        )

    def flag(a: int, b: int, rule: str, note: str, keys: list[str]) -> None:
        k = frozenset((a, b))
        review.setdefault(
            k,
            {
                "pair": [listings[min(a, b)].ref, listings[max(a, b)].ref],
                "rule": rule,
                "note": note,
                "keys": keys,
            },
        )

    # 1. place_id
    by_pid: dict[str, int] = {}
    for i, li in enumerate(listings):
        if not li.place_id:
            continue
        if li.place_id in by_pid:
            union(by_pid[li.place_id], i, "MM-016", [f"place_id:{li.place_id}"])
        else:
            by_pid[li.place_id] = i

    # 2. own domain
    by_dom: dict[str, int] = {}
    for i, li in enumerate(listings):
        if not li.domain:
            continue
        if li.domain in by_dom:
            j = by_dom[li.domain]
            if uf.find(i) != uf.find(j):
                same = _same_site(listings[j], li, cfg.same_site_m)
                union(j, i, "MM-023" if same else "MM-026", [f"domain:{li.domain}"])
        else:
            by_dom[li.domain] = i

    # 3. phone + a second signal
    by_phone: dict[str, list[int]] = {}
    for i, li in enumerate(listings):
        for p in li.phones:
            by_phone.setdefault(p, []).append(i)
    for phone, idx in by_phone.items():
        for x in range(len(idx)):
            for y in range(x + 1, len(idx)):
                a, b = idx[x], idx[y]
                if uf.find(a) == uf.find(b):
                    continue
                la, lb = listings[a], listings[b]
                cross = la.script != lb.script
                rule = "MM-025" if cross else "MM-023"
                da, db = domains(a), domains(b)
                key = [f"phone:{phone}"]
                if da and db and not (da & db):
                    flag(
                        a,
                        b,
                        "MM-023",
                        "same phone but different own websites: shared switchboard or one company?",
                        [*key, *(f"domain:{d}" for d in sorted(da | db))],
                    )
                    continue
                sim = None if cross else similarity(la.core, lb.core)
                if sim is not None and sim >= cfg.review_threshold:
                    union(a, b, rule, [*key, f"name_sim:{sim:.2f}"], sim)
                    continue
                site = _same_site(la, lb, cfg.same_site_m)
                if site:
                    d = _distance(la, lb)
                    union(a, b, rule, [*key, f"distance_m:{d:.0f}" if d is not None else "same_address"], sim)
                    continue
                flag(a, b, rule, "shared phone with no second signal (name, domain or site)", key)

    # 4. fuzzy names inside blocks
    blocks: dict[str, list[int]] = {}
    for i, li in enumerate(listings):
        for k in _blocks(li):
            blocks.setdefault(k, []).append(i)
    seen: set[frozenset[int]] = set()
    for idx in blocks.values():
        for x in range(len(idx)):
            for y in range(x + 1, len(idx)):
                a, b = idx[x], idx[y]
                pair = frozenset((a, b))
                if pair in seen:
                    continue
                seen.add(pair)
                if uf.find(a) == uf.find(b):
                    continue
                la, lb = listings[a], listings[b]
                da, db = domains(a), domains(b)
                if da and db and not (da & db):
                    continue  # two different own websites: distinct companies
                if la.script != lb.script:
                    d = _distance(la, lb)
                    if (
                        d is not None
                        and d <= cfg.cross_script_same_site_m
                        and la.primary_type
                        and la.primary_type == lb.primary_type
                    ):
                        flag(
                            a,
                            b,
                            "MM-025",
                            "Arabic and Latin names at the same site with no shared key",
                            [f"distance_m:{d:.0f}", f"type:{la.primary_type}"],
                        )
                    continue
                sim = similarity(la.core, lb.core)
                if sim < cfg.review_threshold:
                    continue
                site = _same_site(la, lb, cfg.same_site_m)
                d = _distance(la, lb)
                site_key = f"distance_m:{d:.0f}" if d is not None else "same_address"
                if site and sim >= cfg.auto_merge_threshold:
                    union(a, b, "MM-024", [f"name_sim:{sim:.2f}", site_key], sim)
                elif site:
                    flag(
                        a,
                        b,
                        "MM-024",
                        "similar names at the same site, below the auto-merge threshold",
                        [f"name_sim:{sim:.2f}", site_key],
                    )
                elif site is None and sim >= cfg.auto_merge_threshold:
                    flag(
                        a,
                        b,
                        "MM-024",
                        "near-identical names but no location to confirm the same site",
                        [f"name_sim:{sim:.2f}"],
                    )

    groups = [[listings[j] for j in sorted(members[r])] for r in sorted(members)]
    open_reviews = [r for k, r in review.items() if len({uf.find(i) for i in k}) == 2]
    return DedupeResult(groups=groups, merges=merges, review=open_reviews)


# ----------------------------------------------------------------------------------------- rows


def phone_type(e164: str) -> str:
    try:
        t = phonenumbers.number_type(phonenumbers.parse(e164, None))
    except phonenumbers.NumberParseException:
        return "unknown"
    return {
        phonenumbers.PhoneNumberType.FIXED_LINE: "fixed",
        phonenumbers.PhoneNumberType.MOBILE: "mobile",
        phonenumbers.PhoneNumberType.FIXED_LINE_OR_MOBILE: "fixed_or_mobile",
        phonenumbers.PhoneNumberType.TOLL_FREE: "toll_free",
    }.get(t, "other")


def _clusters(group: Sequence[Listing], same_site_m: float) -> list[list[Listing]]:
    out: list[list[Listing]] = []
    for li in group:
        for c in out:
            if any(m.place_id == li.place_id or _same_site(m, li, same_site_m) for m in c):
                c.append(li)
                break
        else:
            out.append([li])
    return out


def build_rows(result: DedupeResult, cfg: DedupeConfig, *, retrieved_at: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    review_refs: dict[str, list[str]] = {}
    for r in result.review:
        a, b = r["pair"]
        review_refs.setdefault(a, []).append(b)
        review_refs.setdefault(b, []).append(a)

    for g in result.groups:
        latin = [li for li in g if li.script == "latin"]
        arabic = [li for li in g if li.script == "ar"]
        doms = list(dict.fromkeys(li.domain for li in g if li.domain))
        clusters = _clusters(g, cfg.same_site_m)
        brand = ""
        if len(clusters) > 1 and len(doms) == 1:
            generic = {basic(x) for x in cfg.generic_tokens.get(g[0].industry_hint, ())}
            words = common_leading_words([li.name for li in latin]).split()
            while words and (basic(words[-1]) in generic or not basic(words[-1])):
                words.pop()  # "AutoNova Used" -> "AutoNova": the brand, not the product
            brand = " ".join(words) or doms[0].split(".")[0].title()
        name = brand or (latin[0].name if latin else g[0].name)
        loc_src = next((li for li in latin if li.location.emirate), None) or next(
            (li for li in g if li.location.emirate), g[0]
        )
        phones: list[dict[str, Any]] = []
        for li in g:
            for p in li.phones:
                if all(x["e164"] != p for x in phones):
                    phones.append(
                        {
                            "e164": p,
                            "type": phone_type(p),
                            "publicly_listed": True,
                            "seen_at_url": li.place_url,
                        }
                    )
        pids = list(dict.fromkeys(li.place_id for li in g if li.place_id))
        # The primary place (external_ids.google_place_id, read by the Proxy Researcher for the rating and
        # reviews) is the listing with the most Google ratings, not whichever listing the sweep met first:
        # a duplicate (e.g. the Arabic listing) usually has few or none. Stable for ties.
        rated = {li.place_id: li.user_rating_count or 0 for li in g if li.place_id}
        pids.sort(key=lambda pid: -rated.get(pid, 0))
        sources = []
        for pid in pids:
            li = next(x for x in g if x.place_id == pid)
            sources.append(
                {"kind": "places", "url": li.place_url, "place_id": pid, "retrieved_at": retrieved_at}
            )
        size_signal: list[dict[str, Any]] = []
        if len(clusters) > 1:
            size_signal.append(
                {
                    "kind": "branches",
                    "value": len(clusters),
                    "source_url": sources[0]["url"] if sources else "",
                    "observed_at": retrieved_at,
                }
            )
        counts = [li for li in g if li.user_rating_count]
        if counts:
            top = max(counts, key=lambda x: x.user_rating_count or 0)
            size_signal.append(
                {
                    "kind": "places_user_rating_count",
                    "value": top.user_rating_count,
                    "source_url": top.place_url,
                    "observed_at": retrieved_at,
                }
            )
        flags = []
        if any(li.business_status in cfg.flag_status for li in g):
            flags.append("closed_temporarily")
        refs = [li.ref for li in g]
        reviews = sorted({x for ref in refs for x in review_refs.get(ref, [])} - set(refs))
        if reviews:
            flags.append("dedupe_review")
        rows.append(
            {
                "ref": refs[0],
                "refs": refs,
                "name": name,
                "name_ar": arabic[0].name if arabic else None,
                "website": next((li.website for li in g if li.website), None),
                "website_domain": doms[0] if doms else None,
                "other_domains": doms[1:],
                "profile_urls": list(dict.fromkeys(u for li in g for u in li.profile_urls)),
                "phones": phones,
                "emirate": loc_src.location.emirate,
                "city": loc_src.location.city,
                "country": "AE" if loc_src.location.emirate or loc_src.location.country == "AE" else "",
                "address": (latin[0].address if latin else g[0].address),
                "branches": [
                    {
                        "place_id": c[0].place_id,
                        "emirate": c[0].location.emirate,
                        "address": c[0].address,
                        "phone": next((p for li in c for p in li.phones), None),
                    }
                    for c in clusters
                ],
                "group": brand or None,
                "is_group": bool(brand),
                "primary_type": next((li.primary_type for li in g if li.primary_type), ""),
                "types": list(dict.fromkeys(t for li in g for t in li.types)),
                "size_signal": size_signal or [{"kind": "none_found"}],
                "sources": sources,
                "external_ids": {"google_place_id": pids[0] if pids else None, "google_place_ids": pids},
                "flags": flags,
                "review_with": reviews,
                "industry_id": None,
                "also_fits": [],
                "contacts": [],
            }
        )

    # Franchisees on their own domain carry the group brand (MM-026).
    brands = [(r["group"], r["website_domain"]) for r in rows if r["is_group"] and r["group"]]
    for r in rows:
        if r["is_group"]:
            continue
        toks = name_tokens(r["name"], cfg.rules)
        for brand, dom in brands:
            b = name_tokens(brand, cfg.rules)
            if b and r["website_domain"] != dom and any(toks[i : i + len(b)] == b for i in range(len(toks))):
                r["group"] = brand
                break
    return rows


def reject_rows(
    rows: list[dict[str, Any]],
    *,
    do_not_target: Sequence[str],
    cfg: DedupeConfig | None = None,
    allowed_industries: Sequence[str] = (),
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Reject do-not-targets, explicit wrong business categories and unreachable rows.

    Places can return a nearby-but-wrong category even for a categorical query. With strict type filtering
    enabled, discard only a row whose *known* mapped types are outside the brief's selected industries.
    An unfamiliar Places type remains available for human review rather than being guessed at or silently
    lost.
    """
    dnt = [basic(x) for x in do_not_target if basic(x)]
    dnt_domains = {normalize_domain(x) for x in do_not_target if "." in str(x)}
    allowed = {str(x) for x in allowed_industries if str(x)}
    keep, rejected = [], []
    for r in rows:
        names = [basic(r["name"]), basic(r.get("name_ar") or "")]
        doms = {r.get("website_domain") or "", *r.get("other_domains", [])} - {""}
        if any(d and any(d in n for n in names) for d in dnt) or (doms & dnt_domains):
            rejected.append(
                {"fixture_id": r["ref"], "refs": r["refs"], "name": r["name"], "reason": "do_not_target"}
            )
            continue
        mapped = {cfg.type_to_industry[t] for t in r["types"] if cfg and t in cfg.type_to_industry}
        if cfg and cfg.strict_type_filtering and allowed and mapped and not (mapped & allowed):
            rejected.append(
                {
                    "fixture_id": r["ref"],
                    "refs": r["refs"],
                    "name": r["name"],
                    "reason": "irrelevant_to_brief",
                    "mapped_industries": sorted(mapped),
                }
            )
            continue
        if not r["website"] and not r["phones"]:
            reason = "platform_only" if r["profile_urls"] else "no_contact"
            rejected.append({"fixture_id": r["ref"], "refs": r["refs"], "name": r["name"], "reason": reason})
            continue
        keep.append(r)
    return keep, rejected


def assign_industries(
    rows: list[dict[str, Any]],
    cfg: DedupeConfig,
    *,
    mapped_industry: str | None = None,
    segments: Sequence[str] | None = None,
) -> dict[str, list[str]]:
    """Exactly one industry per company (MM-031); other fits go to ``also_fits``. Returns the segments."""
    out: dict[str, list[str]] = {}
    allowed = list(segments or [])
    for r in rows:
        fits = list(dict.fromkeys(cfg.type_to_industry[t] for t in r["types"] if t in cfg.type_to_industry))
        if mapped_industry:
            industry = mapped_industry
        elif allowed:
            industry = next((f for f in fits if f in allowed), allowed[0])
        else:
            industry = fits[0] if fits else "unassigned"
        r["industry_id"] = industry
        r["also_fits"] = [f for f in fits if f != industry and (not allowed or f in allowed)]
        out.setdefault(industry, []).append(r["ref"])
    return out
