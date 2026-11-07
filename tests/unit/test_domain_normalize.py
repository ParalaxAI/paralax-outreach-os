from __future__ import annotations

import pytest

from paralax.domain.normalize import (
    email_domain,
    normalize_domain,
    normalize_email,
    normalize_linkedin,
    normalize_phone,
    phone_region,
)


def test_normalize_email():
    assert normalize_email("  Feras@AcmeMotors.AE ") == "feras@acmemotors.ae"
    assert normalize_email(None) == ""


def test_email_domain():
    assert email_domain("Feras@Sales.AcmeMotors.ae") == "sales.acmemotors.ae"
    assert email_domain("not-an-email") == ""


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("050 123 4567", "+971501234567"),
        ("+971 50 123 4567", "+971501234567"),
        ("00971501234567", "+971501234567"),
        ("+44 20 7946 0958", "+442079460958"),
        ("12345", None),
        ("", None),
        ("hello", None),
    ],
)
def test_normalize_phone(raw, expected):
    assert normalize_phone(raw) == expected


def test_phone_region():
    assert phone_region("+971501234567") == "AE"
    assert phone_region("+966501234567") == "SA"
    assert phone_region("+442079460958") == "GB"
    assert phone_region("garbage") is None
    assert phone_region(None) is None


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("https://www.Acme.ae/contact?x=1", "acme.ae"),
        ("acme.ae", "acme.ae"),
        ("WWW.ACME.AE.", "acme.ae"),
        ("info@acme.ae", "acme.ae"),
        ("http://acme.ae:8080/x", "acme.ae"),
        ("", ""),
    ],
)
def test_normalize_domain(raw, expected):
    assert normalize_domain(raw) == expected


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("https://www.linkedin.com/in/FerasHaddad/?trk=x", "linkedin.com/in/ferashaddad"),
        ("ae.linkedin.com/in/ferashaddad", "linkedin.com/in/ferashaddad"),
        ("linkedin.com/company/acme-motors/", "linkedin.com/company/acme-motors"),
        ("ferashaddad", "linkedin.com/in/ferashaddad"),
        ("", ""),
    ],
)
def test_normalize_linkedin(raw, expected):
    assert normalize_linkedin(raw) == expected
