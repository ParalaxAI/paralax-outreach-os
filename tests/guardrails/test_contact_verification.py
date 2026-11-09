"""Owner decision A5: role addresses only for company-level contacts, never for named people."""

from __future__ import annotations

import pytest

from paralax.domain.contacts import contact_verification, is_role_address

pytestmark = pytest.mark.guardrail


@pytest.mark.parametrize(
    "email", ["info@acme.ae", "sales@acme.ae", "Enquiries@acme.ae", "customer-service@x.ae"]
)
def test_role_addresses_detected(email: str) -> None:
    assert is_role_address(email)


def test_named_address_is_not_role() -> None:
    assert not is_role_address("feras@acme.ae")


def test_role_address_verified_for_company_contact() -> None:
    assert contact_verification("info@acme.ae", "valid", is_company_contact=True) == "verified"
    assert contact_verification("info@acme.ae", "role", is_company_contact=True) == "verified"


def test_role_address_never_verified_for_named_person() -> None:
    assert contact_verification("info@acme.ae", "valid", is_company_contact=False) == "risky"
    assert contact_verification("sales@acme.ae", "role", is_company_contact=False) == "risky"


def test_named_valid_address_verified() -> None:
    assert contact_verification("feras@acme.ae", "valid", is_company_contact=False) == "verified"


@pytest.mark.parametrize("status", ["invalid", "disposable"])
def test_bad_addresses_fail(status: str) -> None:
    assert contact_verification("feras@acme.ae", status, is_company_contact=False) == "failed"


def test_catch_all_not_verified_by_default() -> None:
    assert contact_verification("feras@acme.ae", "catch_all", is_company_contact=False) == "risky"
    assert contact_verification("unknown@acme.ae", "unknown", is_company_contact=True) == "risky"
