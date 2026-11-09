"""Adapter registry: binding order (campaign, global, primary, fallback, priority), defaults."""

from __future__ import annotations

import pytest

from paralax.adapters import registry
from paralax.adapters.impl._common import AdapterNotConfigured
from paralax.adapters.impl.email_verifier_fake import FakeEmailVerifier
from paralax.adapters.impl.places_fake import FakePlaces
from paralax.adapters.impl.places_google import GooglePlaces
from paralax.db.models import AdapterBinding

# capabilities whose real implementation lands later: Unipile Sales Navigator profile reads (Day 4), and the
# paid contact-data vendor (Explee, after the WhatsApp work; owner note 10 Nov 2026)
REAL_IMPL_PENDING = {"linkedin_profile", "contact_vendor"}


def test_every_capability_has_a_fake_and_a_real_impl() -> None:
    for cap in registry.CAPABILITIES:
        impls = registry.implementations(cap)
        assert "fake" in impls, cap
        assert len(impls) >= 2 or cap in REAL_IMPL_PENDING, cap


def test_default_in_test_env_is_fake() -> None:
    assert isinstance(registry.get_adapter("places"), FakePlaces)


def test_explicit_implementation(monkeypatch) -> None:
    monkeypatch.setenv("GOOGLE_PLACES_API_KEY", "k")
    assert isinstance(registry.get_adapter("places", "google"), GooglePlaces)


def test_missing_key_is_not_configured(monkeypatch) -> None:
    monkeypatch.setenv("GOOGLE_PLACES_API_KEY", "")
    with pytest.raises(AdapterNotConfigured):
        registry.get_adapter("places", "google")


def test_binding_order_campaign_then_global_primary_then_fallback(session, monkeypatch) -> None:
    monkeypatch.setenv("NEVERBOUNCE_API_KEY", "")  # not configured -> skipped
    monkeypatch.setenv("ZEROBOUNCE_API_KEY", "zb")
    session.add_all(
        [
            AdapterBinding(capability="email_verifier", implementation="fake", mode="fallback", priority=1),
            AdapterBinding(
                capability="email_verifier", implementation="zerobounce", mode="primary", priority=50
            ),
            AdapterBinding(
                campaign_id="c1", capability="email_verifier", implementation="neverbounce", mode="primary"
            ),
            AdapterBinding(capability="email_verifier", implementation="fake", mode="booster", priority=0),
        ]
    )
    session.flush()
    chain = [n for n, _ in registry.candidates("email_verifier", campaign_id="c1", session=session)]
    assert chain == ["neverbounce", "zerobounce", "fake"]
    v = registry.get_adapter("email_verifier", campaign_id="c1", session=session)
    assert type(v).__name__ == "ZeroBounceVerifier"  # neverbounce has no key


def test_inactive_and_other_campaign_bindings_ignored(session) -> None:
    session.add_all(
        [
            AdapterBinding(capability="places", implementation="google", active=False),
            AdapterBinding(campaign_id="other", capability="places", implementation="google"),
        ]
    )
    session.flush()
    assert [n for n, _ in registry.candidates("places", campaign_id="c1", session=session)] == ["fake"]


def test_binding_config_reaches_the_factory(session) -> None:
    session.add(
        AdapterBinding(
            capability="email_verifier", implementation="fake", config={"results": {"a@b.ae": "invalid"}}
        )
    )
    session.flush()
    v = registry.get_adapter("email_verifier", session=session)
    assert isinstance(v, FakeEmailVerifier) and v.verify("a@b.ae").status == "invalid"


def test_metering_through_registry(session, clock, monkeypatch) -> None:
    import respx

    from paralax.adapters.impl.places_google import URL
    from paralax.db.models import AdapterCall

    monkeypatch.setenv("GOOGLE_PLACES_API_KEY", "k")
    g = registry.get_adapter("places", "google", session=session, campaign_id="c1", clock=clock)
    with respx.mock() as router:
        router.post(URL).respond(200, json={})
        g.search("dealers in dubai")
    session.flush()
    row = session.query(AdapterCall).one()
    assert (row.capability, row.implementation, row.campaign_id, row.ok) == ("places", "google", "c1", True)
    assert row.cost_usd == pytest.approx(0.035) and row.units == 1


def test_unknown_capability_and_impl() -> None:
    with pytest.raises(AdapterNotConfigured):
        registry.get_adapter("teleport")
    with pytest.raises(AdapterNotConfigured):
        registry.get_adapter("places", "nope")


def test_production_defaults_when_not_test(monkeypatch) -> None:
    monkeypatch.setenv("PARALAX_ENV", "prod")
    assert registry.candidates("reviews") == [("apify", {})]
    assert registry.candidates("email_sender") == [("smtp", {})]
