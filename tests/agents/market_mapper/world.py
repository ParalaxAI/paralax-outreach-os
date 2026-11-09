"""A small Dubai used-car market for the Market Mapper tests: fake Places, fake websites, fake verifier, a
FakeLLM."""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from paralax.adapters.capabilities.places import LatLng, Place
from paralax.adapters.impl.email_verifier_fake import FakeEmailVerifier
from paralax.adapters.impl.places_fake import FakePlaces
from paralax.adapters.impl.web_fetch_fake import FakeWebFetcher
from paralax.db.models import Brief, Campaign
from paralax.llm import FakeLLM

INDUSTRIES = {
    "problem_restatement": "Businesses whose sale starts with an inbound enquiry lose buyers when the first "
    "reply is slow.",
    "industries": [
        {
            "id": "used_car_dealers",
            "name": "Used-car dealers",
            "is_brief_industry": True,
            "reason": "Buyers message several dealers about one car; the first to reply wins the viewing.",
            "estimated_companies": 1223,
            "offer_value": 4,
            "reachability": 0.9,
            "rule_ids": ["MM-008"],
        },
        {
            "id": "car_rental",
            "name": "Car rental",
            "reason": "Quote requests go to the next agency when the reply is slow.",
            "estimated_companies": 600,
            "offer_value": 3,
            "reachability": 0.8,
        },
        {
            "id": "real_estate_brokers",
            "name": "Real estate brokers",
            "reason": "Portal leads call the next broker when the call-back takes hours.",
            "estimated_companies": 2000,
            "offer_value": 3,
            "reachability": 0.8,
        },
        {
            "id": "clinics",
            "name": "Clinics",
            "reason": "Patients book elsewhere when an appointment request waits.",
            "estimated_companies": 1500,
            "offer_value": 3,
            "reachability": 0.7,
        },
        {
            "id": "beauty_salons",
            "name": "Beauty salons",
            "reason": "Booking requests on Instagram and WhatsApp go cold within hours.",
            "estimated_companies": 3000,
            "offer_value": 1,
            "reachability": 0.6,
        },
    ],
}


def llm() -> FakeLLM:
    return FakeLLM({"market_mapper.industries": INDUSTRIES})


def _p(
    pid: str,
    name: str,
    lat: float,
    lng: float,
    *,
    phone: str | None = None,
    website: str | None = None,
    address: str = "Al Aweer, Dubai - United Arab Emirates",
    status: str = "OPERATIONAL",
    types: list[str] | None = None,
    ratings: int | None = None,
) -> Place:
    return Place(
        id=pid,
        name=name,
        address=address,
        phone=phone,
        website=website,
        types=types or ["car_dealer"],
        location=LatLng(latitude=lat, longitude=lng),
        business_status=status,
        user_rating_count=ratings,
        google_maps_uri=f"https://maps.google.com/?cid={pid}",
    )


def places() -> list[Place]:
    return [
        # one dealer, listed in English and Arabic with the phone in two formats, ~15 m apart
        _p(
            "pl-saqer",
            "Al Saqer Used Cars L.L.C",
            25.1802,
            55.3651,
            phone="04-3217788",
            website="https://www.saqercars.example/en",
            ratings=240,
        ),
        _p(
            "pl-saqer-ar",
            "الصقر للسيارات المستعملة",
            25.1803,
            55.3650,
            phone="+971 4 321 7788",
            address="سوق العوير للسيارات، دبي",
        ),
        # a franchise group: two showrooms on one domain
        _p(
            "pl-nova-1",
            "AutoNova Used Cars Al Quoz",
            25.1400,
            55.2300,
            phone="04 885 3300",
            website="https://autonova.example/used",
            address="Al Quoz 3, Dubai - United Arab Emirates",
        ),
        _p(
            "pl-nova-2",
            "AutoNova Used Cars Deira",
            25.2700,
            55.3200,
            phone="04 282 9000",
            website="https://autonova.example/",
            address="Deira, Dubai - United Arab Emirates",
        ),
        # do-not-target, closed, platform-only
        _p(
            "pl-falcons",
            "Falcons GT Motors",
            25.1500,
            55.2400,
            phone="04 321 6600",
            website="https://falconsgt.example",
            address="Al Quoz, Dubai - United Arab Emirates",
        ),
        _p(
            "pl-closed",
            "Old Town Used Cars",
            25.2000,
            55.3000,
            phone="04 321 9900",
            status="CLOSED_PERMANENTLY",
        ),
        _p("pl-insta", "Glow Used Cars", 25.2100, 55.3100, website="https://instagram.com/glowcars.example"),
    ]


SAQER_HOME = """<html><body><h1>Al Saqer Used Cars</h1>
<a href="/contact">Contact us</a> <a href="https://wa.me/971501234567">WhatsApp</a>
<p>Call 04 321 7788</p></body></html>"""
SAQER_CONTACT = """<html><body><p>Email <a href="mailto:info@saqercars.example">info@saqercars.example</a>
or our manager ahmed.k@saqercars.example</p><a href="tel:+97143217788">Call</a></body></html>"""
NOVA_HOME = """<html><body><p>Write to <a "
    "href="mailto:sales@catchall.test">sales@catchall.test</a></p></body></html>"""


def fetcher(clock: Any) -> FakeWebFetcher:
    return FakeWebFetcher(
        {
            "https://www.saqercars.example/en": SAQER_HOME,
            "https://www.saqercars.example/contact": SAQER_CONTACT,
            "https://autonova.example/used": NOVA_HOME,
        },
        clock=clock,
    )


def adapters(clock: Any, place_list: list[Place] | None = None) -> dict[str, Any]:
    return {
        "places": FakePlaces(places() if place_list is None else place_list),
        "web_fetch": fetcher(clock),
        "email_verifier": FakeEmailVerifier(clock=clock),
    }


def campaign(session: Session, *, geography: str = "Dubai", direction: str | None = None) -> Campaign:
    c = Campaign(name="Dealers speed-to-lead", status="active")
    session.add(c)
    session.flush()
    b = Brief(
        campaign_id=c.id,
        version=1,
        direction=direction or "Dealers lose buyers because WhatsApp enquiries wait hours for a first reply",
        offer="AI agent that answers every enquiry in seconds, in English and Arabic",
        geography=geography,
        goal_number=10,
        goal_metric="meetings booked",
        goal_date=date(2026, 12, 15),
        limits={
            "channels": ["email", "whatsapp"],
            "languages": ["en", "ar"],
            "do_not_target": ["Falcons GT"],
        },
    )
    session.add(b)
    session.flush()
    c.approved_brief_id = b.id
    session.flush()
    return c
