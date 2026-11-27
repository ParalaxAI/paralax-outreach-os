"""One-click unsubscribe (no login, no CSRF token) and the email domains section on the Accounts page."""

from __future__ import annotations

from sqlalchemy import select

from paralax.db.models import (
    AccountPool,
    Campaign,
    CampaignCompany,
    Company,
    ContactPoint,
    Job,
    Lead,
    Message,
    Person,
    SendingDomain,
    Suppression,
)
from paralax.services import email_auth
from paralax.services.unsubscribe import make_token
from tests.web.helpers import post


def _sent_email(factory, clock) -> tuple[str, str]:  # type: ignore[no-untyped-def]
    with factory() as s:
        camp = Campaign(name="Dealers")
        co = Company(name="Acme Motors", country="AE")
        s.add_all([camp, co])
        s.flush()
        cc = CampaignCompany(campaign_id=camp.id, company_id=co.id)
        person = Person(company_id=co.id, full_name="Ali Hassan")
        s.add_all([cc, person])
        s.flush()
        lead = Lead(campaign_id=camp.id, person_id=person.id, campaign_company_id=cc.id, state="contacted")
        s.add(lead)
        s.flush()
        cp = ContactPoint(
            person_id=person.id, channel="email", value_normalized="ali@acme.ae", verification="verified"
        )
        s.add(cp)
        s.flush()
        msg = Message(
            lead_id=lead.id,
            channel="email",
            direction="out",
            status="sent",
            contact_point_id=cp.id,
            sent_at=clock.now(),
        )
        s.add(msg)
        s.add(Job(kind="message.send", idempotency_key="later", lead_id=lead.id, run_after=clock.now()))
        s.commit()
        return msg.id, lead.id


def _token(client, message_id: str) -> str:  # type: ignore[no-untyped-def]
    return make_token(client.app.state.settings.secret_key.get_secret_value(), message_id)


def test_page_asks_first_and_shows_a_masked_address(client, factory, clock) -> None:
    mid, lead_id = _sent_email(factory, clock)
    r = client.get(f"/u/{_token(client, mid)}")
    assert r.status_code == 200 and "a***@acme.ae" in r.text and "ali@acme.ae" not in r.text
    assert r.headers["X-Robots-Tag"].startswith("noindex")
    with factory() as s:
        assert s.get(Lead, lead_id).state == "contacted"  # type: ignore[union-attr]  # GET changes nothing


def test_one_click_post_stops_all_contact(client, factory, clock) -> None:
    mid, lead_id = _sent_email(factory, clock)
    r = client.post(f"/u/{_token(client, mid)}", data={"List-Unsubscribe": "One-Click"})  # no CSRF token
    assert r.status_code == 200 and "unsubscribed" in r.text
    with factory() as s:
        assert s.get(Lead, lead_id).state == "do_not_contact"  # type: ignore[union-attr]
        assert {x.type for x in s.scalars(select(Suppression))} >= {"person", "email"}
        assert s.scalars(select(Job).where(Job.lead_id == lead_id)).one().status == "cancelled"
    again = client.post(f"/u/{_token(client, mid)}", data={"List-Unsubscribe": "One-Click"})
    assert again.status_code == 200  # idempotent


def test_bad_tokens_are_not_found(client, factory, clock) -> None:
    mid, _ = _sent_email(factory, clock)
    assert client.get(f"/u/{mid}.0123456789abcdef0123456789abcdef").status_code == 404
    assert client.post(f"/u/{mid}.nope").status_code == 404
    assert client.get(f"/u/{_token(client, 'no-such-message')}").status_code == 404


def _domain(factory, **kw) -> str:  # type: ignore[no-untyped-def]
    with factory() as s:
        pool = AccountPool(channel="email", name="mail", status="active")
        s.add(pool)
        s.flush()
        d = SendingDomain(domain="paralax-mail.com", pool_id=pool.id, **kw)
        s.add(d)
        s.commit()
        return d.id


GOOD = {
    "paralax-mail.com": ["v=spf1 include:_spf.google.com ~all"],
    "_dmarc.paralax-mail.com": ["v=DMARC1; p=quarantine"],
    "s1._domainkey.paralax-mail.com": ["v=DKIM1; p=MIIB"],
}


def test_accounts_page_lists_domains_and_admin_checks_them(admin_client, factory, monkeypatch) -> None:
    did = _domain(factory)
    page = admin_client.get("/accounts").text
    assert "Email domains" in page and "paralax-mail.com" in page and "Check the records now" in page
    monkeypatch.setattr(email_auth, "dns_txt", lambda name: GOOD.get(name, []))
    r = post(admin_client, "/accounts/email-domains/check", page="/accounts")
    assert r.status_code == 303
    with factory() as s:
        d = s.get(SendingDomain, did)
        assert d.spf_ok and d.dkim_ok and d.dmarc_ok  # type: ignore[union-attr]  # found selector s1
    page = admin_client.get("/accounts").text
    assert "DMARC policy: quarantine" in page and "Found: s1" in page


def test_admin_sets_a_selector(admin_client, factory, monkeypatch) -> None:
    did = _domain(factory)
    monkeypatch.setattr(email_auth, "dns_txt", lambda name: GOOD.get(name, []))
    form = {"domain": "paralax-mail.com", "selector": "google"}
    r = post(admin_client, "/accounts/email-domains/selector", form, page="/accounts")
    assert r.status_code == 303
    with factory() as s:
        d = s.get(SendingDomain, did)
        assert d.dkim_selector == "google" and not d.dkim_ok  # type: ignore[union-attr]  # no key at google
    assert "No DKIM key for selector" in admin_client.get("/accounts").text


def test_member_cannot_run_the_check(member_client, factory) -> None:
    _domain(factory)
    assert "Check the records now" not in member_client.get("/accounts").text
    assert post(member_client, "/accounts/email-domains/check", page="/accounts").status_code == 403
