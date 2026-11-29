"""P5 (owner, 30 Nov 2026): when our website check found exactly one way in, the card says so neutrally ("the
only way in we found"); never as a deficit, and a lone feature with nothing absent stays a plain line."""

from __future__ import annotations

from paralax.agents.person_profiler.agent import PersonProfiler
from paralax.db.models import Company, Finding


def _finding(session, co, clock, metric, value):  # type: ignore[no-untyped-def]
    session.add(
        Finding(
            company_id=co.id,
            kind="measured",
            method="website_check",
            metric_key=metric,
            value_num=value,
            source_url="https://dealer.example/",
            observed_at=clock.now(),
        )
    )


def test_the_only_way_in_is_one_neutral_line(session, clock) -> None:
    co = Company(name="Dealer")
    session.add(co)
    session.flush()
    _finding(session, co, clock, "whatsapp_click_to_chat", 1.0)
    _finding(session, co, clock, "contact_form", 0.0)
    _finding(session, co, clock, "live_chat_widget", 0.0)
    session.flush()
    (src,) = PersonProfiler._site_feature_sources(session, co)  # noqa: SLF001
    assert src.extra.get("only_option") is True
    assert "only way in" in src.excerpt and "no " not in src.excerpt.lower()


def test_without_an_absent_feature_it_stays_a_plain_line(session, clock) -> None:
    co = Company(name="Dealer")
    session.add(co)
    session.flush()
    _finding(session, co, clock, "whatsapp_click_to_chat", 1.0)
    session.flush()
    (src,) = PersonProfiler._site_feature_sources(session, co)  # noqa: SLF001
    assert not src.extra.get("only_option") and "offers" in src.excerpt
