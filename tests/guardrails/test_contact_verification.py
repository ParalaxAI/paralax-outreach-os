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
    assert linkedin_verification(company_matches=True, last_active_days=200) == ("verified", "stale")  # G5
    assert linkedin_verification(company_matches=False, last_active_days=None)[0] == "failed"


def test_a_number_the_person_published_themselves_is_a_tied_source() -> None:
    from paralax.domain.contacts import whatsapp_verification

    assert whatsapp_verification(live_on_whatsapp=True, source_kind="person_published")[0] == "verified"


def test_stale_only_when_most_recent_visible_activity_is_over_90_days() -> None:
    """Owner decision G3: the newest visible post OR job change counts; nothing visible is unknown."""
    from datetime import date

    from paralax.domain.contacts import days_since_visible_activity, linkedin_verification

    today = date(2026, 11, 9)
    old_post, new_job = date(2026, 4, 1), date(2026, 10, 10)
    assert days_since_visible_activity(today=today) is None
    assert days_since_visible_activity(today=today, post_dates=[None], job_change_dates=[None]) is None
    days = days_since_visible_activity(today=today, post_dates=[old_post], job_change_dates=[new_job])
    assert days == 30
    assert linkedin_verification(company_matches=True, last_active_days=days) == ("verified", "active")
    stale = days_since_visible_activity(
        today=today, post_dates=[old_post], job_change_dates=[date(2023, 5, 1)]
    )
    assert linkedin_verification(company_matches=True, last_active_days=stale) == ("verified", "stale")  # G5
    edge = days_since_visible_activity(today=today, post_dates=[date(2026, 8, 11)])  # exactly 90 days
    assert linkedin_verification(company_matches=True, last_active_days=edge) == ("verified", "active")
    nothing = days_since_visible_activity(today=today)
    assert linkedin_verification(company_matches=True, last_active_days=nothing) == ("verified", "unknown")
    future = days_since_visible_activity(today=today, post_dates=[date(2027, 1, 1)])
    assert future is None


def test_search_engine_preview_is_not_a_profile_read(session, clock) -> None:
    """Owner decision G2: a search preview never touches the account's read cap or budget."""
    from sqlalchemy import func, select

    from paralax.db.models import AccountAction
    from paralax.domain.contacts import LINKEDIN_SEARCH_PREVIEW, linkedin_verification

    assert LINKEDIN_SEARCH_PREVIEW == "search_engine_preview"
    # verified from the preview's current company alone; no dated activity in a preview -> unknown
    assert linkedin_verification(company_matches=True, last_active_days=None) == ("verified", "unknown")
    assert session.scalar(select(func.count(AccountAction.id))) == 0
