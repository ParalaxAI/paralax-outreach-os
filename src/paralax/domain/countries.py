"""Countries for the campaign form: names on screen, ISO 3166 alpha-2 codes stored.

Names and each country's time zones come from the IANA time-zone database shipped in ``tzdata``
(``iso3166.tab`` and ``zone1970.tab``), so every country is covered without a hand-kept list. The UAE is
listed first, then the other Gulf states, then everyone else alphabetically. People never type codes:
``to_iso`` accepts a code or a name (any case) and returns the code, or ``None``.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from importlib import resources

PINNED = ("AE", "SA", "QA", "KW", "BH", "OM")
# zone1970.tab lists a country's main zone under another country when they share it; these get it back
_DEFAULT_TZ = {
    "AE": "Asia/Dubai",
    "OM": "Asia/Muscat",
    "KW": "Asia/Kuwait",
    "BH": "Asia/Bahrain",
    "QA": "Asia/Qatar",
    "SA": "Asia/Riyadh",
}
# friendlier names than the tz database's short forms
_NAME_FIX = {"GB": "United Kingdom", "US": "United States", "KR": "South Korea", "KP": "North Korea"}
_ALIASES = {
    "uae": "AE",
    "u.a.e.": "AE",
    "emirates": "AE",
    "ksa": "SA",
    "uk": "GB",
    "usa": "US",
    "america": "US",
}


@dataclass(frozen=True)
class Country:
    code: str
    name: str
    timezones: tuple[str, ...]

    @property
    def default_timezone(self) -> str:
        return self.timezones[0] if self.timezones else "UTC"


def _read(name: str) -> list[list[str]]:
    text = resources.files("tzdata").joinpath("zoneinfo", name).read_text(encoding="utf-8")
    return [line.split("\t") for line in text.splitlines() if line and not line.startswith("#")]


@cache
def all_countries() -> tuple[Country, ...]:
    names = {row[0]: _NAME_FIX.get(row[0], row[1].strip()) for row in _read("iso3166.tab") if len(row) > 1}
    zones: dict[str, list[str]] = {}
    for row in _read("zone.tab"):  # one row per country/zone (zone1970 merges countries)
        if len(row) > 2:
            zones.setdefault(row[0], []).append(row[2].strip())
    out = []
    for code, name in names.items():
        tzs = list(zones.get(code, []))
        if code in _DEFAULT_TZ:
            tzs = [_DEFAULT_TZ[code], *[t for t in tzs if t != _DEFAULT_TZ[code]]]
        out.append(Country(code, name, tuple(tzs)))
    pinned = [c for code in PINNED for c in out if c.code == code]
    rest = sorted((c for c in out if c.code not in PINNED), key=lambda c: c.name)
    return tuple(pinned + rest)


@cache
def _index() -> dict[str, str]:
    idx: dict[str, str] = {}
    for c in all_countries():
        idx[c.code.lower()] = c.code
        idx[c.name.lower()] = c.code
    idx.update(_ALIASES)
    return idx


def to_iso(value: str) -> str | None:
    """'AE', 'ae', 'United Arab Emirates', 'UNITED ARAB EMIRATES' or 'UAE' -> 'AE'; unknown -> None."""
    v = " ".join((value or "").split()).lower()
    return _index().get(v) if v else None


def get(code: str) -> Country | None:
    code = (code or "").upper()
    return next((c for c in all_countries() if c.code == code), None)


def name_of(code: str) -> str:
    c = get(code)
    return c.name if c else code


def default_timezone(codes: list[str]) -> str:
    for code in codes:
        c = get(code)
        if c and c.timezones:
            return c.default_timezone
    return "Asia/Dubai"
