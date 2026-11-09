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


def test_zerobounce_role_based_catch_all_is_never_verified() -> None:
    from paralax.adapters.impl.email_verifier_zerobounce import map_status

    status = map_status("do_not_mail", "role_based_catch_all")
    assert status == "catch_all"
    assert contact_verification("info@acme.ae", status, is_company_contact=True) == "risky"
    assert map_status("do_not_mail", "role_based") == "role"


def test_whatsapp_verified_without_a_name_match() -> None:
    from paralax.domain.contacts import whatsapp_verification

    assert (
        whatsapp_verification(live_on_whatsapp=True, source_kind="company_website", name_matches=None)[0]
        == "verified"
    )
    assert (
        whatsapp_verification(live_on_whatsapp=True, source_kind="google_listing", name_matches=False)[0]
        == "verified"
    )
    hi = whatsapp_verification(live_on_whatsapp=True, source_kind="contact_vendor", name_matches=True)
    lo = whatsapp_verification(live_on_whatsapp=True, source_kind="contact_vendor", name_matches=False)
    assert hi[0] == lo[0] == "verified" and hi[1] > lo[1]  # a name match only raises confidence


def test_whatsapp_needs_live_account_and_tied_source() -> None:
    from paralax.domain.contacts import whatsapp_verification

    assert whatsapp_verification(live_on_whatsapp=False, source_kind="company_website")[0] == "failed"
    assert whatsapp_verification(live_on_whatsapp=None, source_kind="company_website")[0] == "unverified"
    assert whatsapp_verification(live_on_whatsapp=True, source_kind="")[0] != "verified"
    assert whatsapp_verification(live_on_whatsapp=True, source_kind="random_forum")[0] != "verified"


def test_linkedin_unknown_activity_is_not_a_failure() -> None:
    from paralax.domain.contacts import linkedin_verification

    assert linkedin_verification(company_matches=True, last_active_days=None) == ("verified", "unknown")
    assert linkedin_verification(company_matches=True, last_active_days=30) == ("verified", "active")
    assert linkedin_verification(company_matches=True, last_active_days=200)[0] == "risky"
    assert linkedin_verification(company_matches=False, last_active_days=None)[0] == "failed"


def test_a_number_the_person_published_themselves_is_a_tied_source() -> None:
    from paralax.domain.contacts import whatsapp_verification

    assert whatsapp_verification(live_on_whatsapp=True, source_kind="person_published")[0] == "verified"
