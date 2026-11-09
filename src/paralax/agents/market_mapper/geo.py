"""UAE geography for the Market Mapper: emirate names (English and Arabic), main cities, and the emirate
bounding boxes used to seed the tiling (MM-014).

The bounding boxes are reference geography, not tunables. ``defaults.yaml`` has no
``geography.emirate_bboxes``
key yet; when one is added (or approved as a policy), ``emirate_bboxes(defaults)`` uses it instead of the
values
here. The boxes are deliberately generous (they include exclaves and islands); a place's emirate always comes
from its address, never from the box it was found in.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from paralax.adapters.capabilities.places import LatLng, Rect


@dataclass(frozen=True)
class Emirate:
    name: str
    aliases_en: tuple[str, ...]
    aliases_ar: tuple[str, ...]
    bbox: tuple[float, float, float, float]  # south, west, north, east (approximate)


EMIRATES: tuple[Emirate, ...] = (
    Emirate(
        "Abu Dhabi",
        ("abu dhabi", "abudhabi"),
        ("أبوظبي", "أبو ظبي", "ابوظبي", "ابو ظبي"),
        (22.6, 51.5, 25.3, 56.1),
    ),
    Emirate("Dubai", ("dubai",), ("دبي",), (24.79, 54.89, 25.36, 55.65)),
    Emirate("Sharjah", ("sharjah",), ("الشارقة",), (24.95, 55.36, 25.45, 56.40)),
    Emirate("Ajman", ("ajman",), ("عجمان",), (25.33, 55.42, 25.47, 55.57)),
    Emirate(
        "Umm Al Quwain",
        ("umm al quwain", "umm al-quwain", "umm al qaiwain"),
        ("أم القيوين", "ام القيوين"),
        (25.38, 55.53, 25.62, 55.86),
    ),
    Emirate(
        "Ras Al Khaimah",
        ("ras al khaimah", "ras al-khaimah", "ras al khaima"),
        ("رأس الخيمة", "راس الخيمة"),
        (25.48, 55.75, 26.08, 56.20),
    ),
    Emirate("Fujairah", ("fujairah", "fujeirah"), ("الفجيرة",), (25.08, 56.08, 25.65, 56.40)),
)

# Cities that are not named after their emirate: lower-case alias -> (display name, emirate).
CITIES: dict[str, tuple[str, str]] = {
    "al ain": ("Al Ain", "Abu Dhabi"),
    "ruwais": ("Ruwais", "Abu Dhabi"),
    "madinat zayed": ("Madinat Zayed", "Abu Dhabi"),
    "khor fakkan": ("Khor Fakkan", "Sharjah"),
    "kalba": ("Kalba", "Sharjah"),
    "hatta": ("Hatta", "Dubai"),
    "dibba": ("Dibba", "Fujairah"),
}

COUNTRY_WORDS = ("united arab emirates", "uae", "u.a.e", "الإمارات", "الامارات")
_WHOLE_COUNTRY = re.compile(
    r"\b(uae|u\.a\.e|united arab emirates|emirates)\b|الإمارات|الامارات", re.IGNORECASE
)


def _emirate_by_name(name: str) -> Emirate | None:
    return next((e for e in EMIRATES if e.name.casefold() == name.casefold()), None)


def _alias_hits(text: str) -> list[tuple[int, str]]:
    """(position, emirate name) for every alias occurrence (English case-insensitive, Arabic exact)."""
    low = text.casefold()
    hits: list[tuple[int, str]] = []
    for e in EMIRATES:
        for a in e.aliases_en:
            for m in re.finditer(rf"(?<![a-z]){re.escape(a)}(?![a-z])", low):
                hits.append((m.start(), e.name))
        for a in e.aliases_ar:
            for m in re.finditer(re.escape(a), text):
                hits.append((m.start(), e.name))
    return sorted(hits)


@dataclass(frozen=True)
class Location:
    emirate: str
    city: str
    country: str  # "AE" or "" when the address does not place it in the UAE


def parse_address(address: str | None) -> Location:
    """Emirate, city and country from a formatted address. The emirate is the alias that occurs LAST (the
    emirate comes after the street and district in both Google and Arabic address formats)."""
    text = address or ""
    hits = _alias_hits(text)
    low = text.casefold()
    city = ""
    for c, (display, emirate_name) in CITIES.items():
        if re.search(rf"(?<![a-z]){re.escape(c)}(?![a-z])", low):
            city = display
            if not hits:
                hits = [(0, emirate_name)]
            break
    if hits:
        emirate = hits[-1][1]
        return Location(emirate=emirate, city=city or emirate, country="AE")
    if any(w in low for w in COUNTRY_WORDS):
        return Location(emirate="", city="", country="AE")
    return Location(emirate="", city="", country="")


def emirates_in(geography: str | None, *, all_emirates: Iterable[str]) -> list[str]:
    """The emirates a brief's geography names. "UAE" (or the country in Arabic) means every emirate."""
    text = geography or ""
    names = list(dict.fromkeys(name for _, name in _alias_hits(text)))
    if not names and _WHOLE_COUNTRY.search(text):
        return list(all_emirates)
    return names


def emirate_bboxes(defaults: Any) -> tuple[dict[str, Rect], str]:
    """Emirate -> Rect, and where the boxes came from (``defaults`` or ``reference``)."""
    configured = defaults.get("geography.emirate_bboxes") if defaults is not None else None
    source = "reference"
    raw: dict[str, tuple[float, float, float, float]] = {e.name: e.bbox for e in EMIRATES}
    if isinstance(configured, Mapping) and configured:
        source = "defaults"
        raw = {}
        for name, box in configured.items():
            if isinstance(box, Mapping):
                raw[str(name)] = (
                    float(box["south"]),
                    float(box["west"]),
                    float(box["north"]),
                    float(box["east"]),
                )
            else:
                s, w, n, e = (float(x) for x in box)
                raw[str(name)] = (s, w, n, e)
    out = {
        name: Rect(low=LatLng(latitude=s, longitude=w), high=LatLng(latitude=n, longitude=e))
        for name, (s, w, n, e) in raw.items()
    }
    return out, source


def is_uae_emirate(name: str) -> bool:
    return _emirate_by_name(name) is not None
