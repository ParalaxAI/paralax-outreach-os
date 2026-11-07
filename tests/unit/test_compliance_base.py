from __future__ import annotations

from types import SimpleNamespace as NS

import pytest

from paralax.compliance.base import CompliancePack, get_pack, resolve_country
from paralax.compliance.uae import UAEPack


def cp(channel, value):
    return NS(channel=channel, value_normalized=value)


def test_company_country_comes_first():
    assert resolve_country(NS(country="ae"), cp("whatsapp", "+442079460958")) == "AE"


@pytest.mark.parametrize(
    "contact,expected",
    [
        (cp("whatsapp", "+971501234567"), "AE"),
        (cp("phone", "+966501234567"), "SA"),
        (cp("email", "feras@acme.ae"), "AE"),
        (cp("email", "x@acme.co.uk"), "GB"),
        (cp("email", "x@acme.com"), None),
        (cp("email", "x@acme.io"), None),  # generic ccTLD, not a country signal
        (cp("linkedin", "linkedin.com/in/x"), None),
        (cp("whatsapp", "not-a-number"), None),
        (None, None),
    ],
)
def test_fallbacks_when_company_has_no_country(contact, expected):
    assert resolve_country(NS(country=""), contact) == expected


def test_no_company_uses_contact():
    assert resolve_country(None, cp("email", "a@b.ae")) == "AE"


def test_registry():
    pack = get_pack("ae")
    assert isinstance(pack, UAEPack) and isinstance(pack, CompliancePack)
    assert get_pack("AE") is pack
    assert get_pack("FR") is None
    assert get_pack(None) is None
    assert get_pack("") is None
