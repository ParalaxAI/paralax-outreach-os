"""The prospect-facing report link: signed, public, sandboxed, and only when a public address is set."""

from __future__ import annotations

from datetime import UTC, datetime

from paralax.core.config import Settings
from paralax.db.models import Campaign, CampaignCompany, Company, Report
from paralax.services.report_links import report_token, report_url, token_ok

SECRET = "test-secret-key-not-for-prod"  # noqa: S105


def _report(factory, *, status: str = "qualified") -> str:
    with factory() as s:
        camp = Campaign(name="t")
        s.add(camp)
        s.flush()
        co = Company(name="Dune Line Motors", country="AE")
        s.add(co)
        s.flush()
        cc = CampaignCompany(campaign_id=camp.id, company_id=co.id, status=status)
        s.add(cc)
        s.flush()
        row = Report(
            campaign_company_id=cc.id,
            version=1,
            data_as_of=datetime(2026, 11, 14, tzinfo=UTC),
            headline="Our enquiry got a reply.",
            body_html="<html><body><h1>Dune Line Motors report</h1><script>alert(1)</script></body></html>",
            blob_key="blob:abc",
        )
        s.add(row)
        s.commit()
        return row.id


def test_token_is_tied_to_the_report_and_the_secret() -> None:
    t = report_token(SECRET, "r1")
    assert token_ok(SECRET, "r1", t)
    assert not token_ok(SECRET, "r2", t) and not token_ok("another-secret", "r1", t)
    flipped = t[:-1] + ("0" if t[-1] != "0" else "1")
    assert not token_ok(SECRET, "r1", "") and not token_ok(SECRET, "r1", flipped)


def test_no_link_without_a_public_address_and_a_signed_one_with_it() -> None:
    off = Settings(_env_file=None, secret_key=SECRET)
    on = Settings(_env_file=None, secret_key=SECRET, public_base_url="https://reports.example.test/")
    assert report_url(off, "r1") == ""
    assert report_url(Settings(_env_file=None, secret_key=SECRET, public_base_url="not a url"), "r1") == ""
    assert report_url(on, "r1") == f"https://reports.example.test/r/r1/{report_token(SECRET, 'r1')}"


def test_the_public_page_needs_no_login_but_needs_the_right_token(client, factory) -> None:
    rid = _report(factory)
    good = client.get(f"/r/{rid}/{report_token(SECRET, rid)}")
    assert good.status_code == 200 and "Dune Line Motors report" in good.text
    csp = good.headers["content-security-policy"]
    assert csp.startswith("sandbox") and "default-src 'none'" in csp  # the script in the page can never run
    assert "noindex" in good.headers["x-robots-tag"] and good.headers["referrer-policy"] == "no-referrer"
    assert client.get(f"/r/{rid}/{'0' * 32}").status_code == 404
    assert client.get(f"/r/{rid}/wrong").status_code == 404
    assert client.get(f"/r/unknown/{report_token(SECRET, 'unknown')}").status_code == 404


def test_an_excluded_company_is_not_served(client, factory) -> None:
    rid = _report(factory, status="excluded")
    assert client.get(f"/r/{rid}/{report_token(SECRET, rid)}").status_code == 404
