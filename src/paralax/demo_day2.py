"""The Day-2 world on fakes: UAE used-car dealers, their websites and Google reviews, a fake email verifier,
and a ``FakeLLM`` that answers every LLM task the five research/copy agents use. Nothing touches the network.

Used by the Day-2 end-to-end test (``tests/e2e/test_day2_email_campaign.py``) and ``paralax demo-seed --day2``
(``demo.seed_day2``), so both tell the same story:

    brief → Market Mapper (Places + websites, English/Arabic duplicates merged) → Qualifier (P1/P2/P3)
    → Proxy Researcher (Google reviews + website check) → Report Builder → target list → Copywriter
    → sample → seed mailbox (.eml) → replies (one normal reply, one STOP).

``install_fakes(world)`` binds the fakes to the agents' job handlers (``agent_job_handler`` factories);
``restore_handlers()`` puts the default factories back. ``qualify_agents`` seeds TEST QUALIFICATION eval runs
for the FakeLLM's model config (the live gate needs a passing EvalRun; these are not real evals).
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from paralax.adapters.capabilities.places import LatLng, Place
from paralax.adapters.capabilities.reviews import Review
from paralax.adapters.impl.email_verifier_fake import FakeEmailVerifier
from paralax.adapters.impl.places_fake import FakePlaces
from paralax.adapters.impl.reviews_fake import FakeReviews
from paralax.adapters.impl.web_fetch_fake import FakeWebFetcher
from paralax.adapters.impl.whatsapp_check_fake import FakeWhatsAppChecker
from paralax.core.clock import Clock
from paralax.llm import FakeLLM

AGENTS = ("market_mapper", "qualifier", "proxy_researcher", "report_builder", "contact_finder", "copywriter")
START = datetime(2026, 11, 9, 6, 0, tzinfo=UTC)  # Monday 10:00 Dubai, inside the UAE allowed hours
LLM_LABEL = "day2-fakes"

DIRECTION = "Dealers lose buyers because WhatsApp enquiries wait hours for a first reply"
OFFER = (
    "WhatsApp lead handling for dealers: first reply in under 2 minutes, in English and Arabic, "
    "plus a 20-minute walkthrough call"
)
GOAL_DATE = date(2026, 12, 15)
SEED_ADDRESS = "ali@seed.paralax.local"


# ------------------------------------------------------------------------------------------- dealers


@dataclass(frozen=True)
class Dealer:
    key: str
    name: str
    emirate: str
    area: str
    lat: float
    lng: float
    phone: str  # local format, as Google shows it
    rating: float
    rating_count: int
    domain: str | None = None
    email: str | None = None  # a role address on the contact page (info@ / sales@)
    whatsapp: str | None = None  # wa.me number on the home page
    size: str | None = None  # a sentence on the home page that states a size number
    size_type: str = ""
    size_value: float = 0
    enquiry: str = ""  # how the home page says enquiries are handled
    careers: bool = False  # a careers page with a sales-coordinator post (hard intent)
    reviews: int = 0  # Google reviews in the last 12 months (fake reviews adapter)
    answered_every: int = 2  # the owner answers every n-th review
    name_ar: str | None = None  # an Arabic duplicate listing (same phone, ~15 m away)

    @property
    def place_id(self) -> str:
        return f"pl-{self.key}"

    @property
    def site(self) -> str:
        return f"https://{self.domain}/" if self.domain else ""


WHATSAPP_ONLY = "Every listing has a WhatsApp button: message us or call the showroom."
CALL_US = "Enquiries: call the showroom or send us a WhatsApp, and a salesman will get back to you."
LIVE_CHAT = "Chat with us instantly: our live chat answers every enquiry."

# Dubai + Sharjah: the Day-2 test campaign (8 dealers, 10 Places listings: two Arabic duplicates).
DUBAI_SHARJAH: tuple[Dealer, ...] = (
    Dealer(
        "saqer",
        "Al Saqer Used Cars",
        "Dubai",
        "Al Aweer",
        25.1802,
        55.3651,
        "04 321 7788",
        4.4,
        240,
        domain="saqercars.example",
        email="info@saqercars.example",
        whatsapp="971501234567",
        size="We run 3 branches across Dubai and Sharjah.",
        size_type="branch_count",
        size_value=3,
        enquiry=WHATSAPP_ONLY,
        careers=True,
        reviews=28,
        answered_every=4,
        name_ar="الصقر للسيارات المستعملة",
    ),
    Dealer(
        "autonova",
        "AutoNova Motors",
        "Dubai",
        "Al Quoz 3",
        25.1400,
        55.2300,
        "04 885 3300",
        4.1,
        310,
        domain="autonova.example",
        email="sales@autonova.example",
        whatsapp="971502223300",
        size="Over 250 used cars in stock, every one inspected.",
        size_type="listings_count",
        size_value=250,
        enquiry=WHATSAPP_ONLY,
        reviews=30,
        answered_every=2,
        name_ar="أوتو نوفا للسيارات",
    ),
    Dealer(
        "desertdrive",
        "Desert Drive Cars",
        "Dubai",
        "Ras Al Khor",
        25.1900,
        55.3500,
        "04 333 1200",
        4.6,
        410,
        domain="desertdrive.example",
        email="info@desertdrive.example",
        whatsapp="971503331200",
        size="We run 4 branches in Dubai.",
        size_type="branch_count",
        size_value=4,
        enquiry=CALL_US,
        reviews=26,
        answered_every=3,
    ),
    Dealer(
        "gulfwheels",
        "Gulf Wheels Auto",
        "Dubai",
        "Al Qusais",
        25.2800,
        55.3800,
        "04 264 5500",
        3.9,
        180,
        domain="gulfwheels.example",
        email="sales@gulfwheels.example",
        whatsapp="971504445500",
        size="180 cars in stock, from city cars to 4x4s.",
        size_type="listings_count",
        size_value=180,
        enquiry=WHATSAPP_ONLY,
        reviews=24,
        answered_every=5,
    ),
    Dealer(
        "marinamotors",
        "Marina Motors Trading",
        "Dubai",
        "Sheikh Zayed Road",
        25.0800,
        55.1400,
        "04 399 8800",
        4.3,
        150,
        domain="marinamotors.example",
        email="info@marinamotors.example",
        whatsapp="971505558800",
        size="We have 2 branches on Sheikh Zayed Road.",
        size_type="branch_count",
        size_value=2,
        enquiry=CALL_US,
        reviews=25,
        answered_every=2,
    ),
    Dealer(
        "oasisauto",
        "Oasis Auto Trading",
        "Sharjah",
        "Industrial Area 5",
        25.3200,
        55.4100,
        "06 533 2100",
        4.0,
        130,
        domain="oasisauto.example",
        email="sales@oasisauto.example",
        whatsapp="971506662100",
        size="More than 120 cars in stock at our Sharjah showroom.",
        size_type="listings_count",
        size_value=120,
        enquiry=WHATSAPP_ONLY,
        reviews=27,
        answered_every=3,
    ),
    Dealer(
        "cornercars",
        "Corner Cars",
        "Sharjah",
        "Al Nahda",
        25.3000,
        55.3800,
        "06 544 7000",
        4.7,
        40,
        domain="cornercars.example",
        email="info@cornercars.example",
        enquiry=LIVE_CHAT,
    ),
    Dealer(
        "quickdeal", "Quick Deal Motors", "Sharjah", "Abu Shagara", 25.3400, 55.3900, "06 555 0101", 3.6, 12
    ),
)

# Ajman: a second campaign stopped at the sample approval (demo only).
AJMAN: tuple[Dealer, ...] = (
    Dealer(
        "ajman-crown",
        "Crown Cars Ajman",
        "Ajman",
        "Al Jurf",
        25.4000,
        55.4800,
        "06 744 1100",
        4.2,
        200,
        domain="crowncars.example",
        email="info@crowncars.example",
        whatsapp="971507441100",
        size="We have 2 branches in Ajman.",
        size_type="branch_count",
        size_value=2,
        enquiry=WHATSAPP_ONLY,
        reviews=24,
        answered_every=2,
    ),
    Dealer(
        "ajman-falcon",
        "Falcon Wheels",
        "Ajman",
        "Al Rashidiya",
        25.4100,
        55.4400,
        "06 745 2200",
        4.0,
        160,
        domain="falconwheels.example",
        email="sales@falconwheels.example",
        whatsapp="971507452200",
        size="Over 140 used cars in stock.",
        size_type="listings_count",
        size_value=140,
        enquiry=CALL_US,
        reviews=25,
        answered_every=3,
    ),
    Dealer(
        "ajman-pearl",
        "Pearl Auto",
        "Ajman",
        "Al Nuaimiya",
        25.3900,
        55.4600,
        "06 746 3300",
        4.5,
        220,
        domain="pearlauto.example",
        email="info@pearlauto.example",
        whatsapp="971507463300",
        size="We run 3 branches in Ajman and Sharjah.",
        size_type="branch_count",
        size_value=3,
        enquiry=WHATSAPP_ONLY,
        reviews=26,
        answered_every=4,
    ),
    Dealer(
        "ajman-star",
        "Star Motors Ajman",
        "Ajman",
        "Al Mowaihat",
        25.3800,
        55.5000,
        "06 747 4400",
        3.8,
        110,
        domain="starmotors.example",
        email="sales@starmotors.example",
        whatsapp="971507474400",
        size="110 cars in stock and more arriving weekly.",
        size_type="listings_count",
        size_value=110,
        enquiry=WHATSAPP_ONLY,
        reviews=24,
        answered_every=5,
    ),
    Dealer(
        "ajman-royal",
        "Royal Drive Cars",
        "Ajman",
        "Al Hamidiya",
        25.4200,
        55.5100,
        "06 748 5500",
        4.1,
        140,
        domain="royaldrive.example",
        email="info@royaldrive.example",
        whatsapp="971507485500",
        size="We have 2 branches on Sheikh Khalifa Street.",
        size_type="branch_count",
        size_value=2,
        enquiry=CALL_US,
        reviews=25,
        answered_every=2,
    ),
)

# Ras Al Khaimah: a third campaign stopped at the target-list approval (demo only).
RAK: tuple[Dealer, ...] = (
    Dealer(
        "rak-summit",
        "Summit Auto RAK",
        "Ras Al Khaimah",
        "Al Nakheel",
        25.7900,
        55.9500,
        "07 228 1100",
        4.2,
        150,
        domain="summitauto.example",
        email="info@summitauto.example",
        whatsapp="971508281100",
        size="We have 2 branches in Ras Al Khaimah.",
        size_type="branch_count",
        size_value=2,
        enquiry=WHATSAPP_ONLY,
        reviews=24,
        answered_every=2,
    ),
    Dealer(
        "rak-coast",
        "Coastline Cars",
        "Ras Al Khaimah",
        "Al Qusaidat",
        25.8000,
        55.9700,
        "07 229 2200",
        4.0,
        120,
        domain="coastlinecars.example",
        email="sales@coastlinecars.example",
        whatsapp="971508292200",
        size="Over 130 used cars in stock.",
        size_type="listings_count",
        size_value=130,
        enquiry=CALL_US,
        reviews=25,
        answered_every=3,
    ),
    Dealer(
        "rak-mountain",
        "Mountain View Motors",
        "Ras Al Khaimah",
        "Khuzam",
        25.7700,
        55.9600,
        "07 230 3300",
        4.4,
        190,
        domain="mountainview.example",
        email="info@mountainview.example",
        whatsapp="971508303300",
        size="We run 3 branches across the northern emirates.",
        size_type="branch_count",
        size_value=3,
        enquiry=WHATSAPP_ONLY,
        reviews=26,
        answered_every=4,
    ),
    Dealer(
        "rak-falaj",
        "Al Falaj Cars",
        "Ras Al Khaimah",
        "Al Dhait",
        25.7600,
        55.9800,
        "07 231 4400",
        3.9,
        100,
        domain="alfalajcars.example",
        email="sales@alfalajcars.example",
        whatsapp="971508314400",
        size="105 cars in stock, finance on every car.",
        size_type="listings_count",
        size_value=105,
        enquiry=WHATSAPP_ONLY,
        reviews=24,
        answered_every=5,
    ),
    Dealer(
        "rak-jazira",
        "Jazira Auto",
        "Ras Al Khaimah",
        "Al Mamourah",
        25.7800,
        55.9400,
        "07 232 5500",
        4.1,
        130,
        domain="jaziraauto.example",
        email="info@jaziraauto.example",
        whatsapp="971508325500",
        size="We have 2 branches in Ras Al Khaimah.",
        size_type="branch_count",
        size_value=2,
        enquiry=CALL_US,
        reviews=25,
        answered_every=2,
    ),
)

CAREERS_POST = (
    "Sales Coordinator to answer online enquiries: respond to online enquiries, reply to WhatsApp leads "
    "and follow up leads daily."
)
CAREERS_DATE = "2026-11-02"

COMPLAINTS = (
    "Sent a WhatsApp about a car and waited two days for a reply",
    "Nobody answered my calls about the listing",
    "Asked for the price online and never heard back",
    "Took hours to reply to my enquiry",
)
PRAISE = (
    "Smooth purchase and a fair price",
    "Clean car and the paperwork was done the same day",
    "Helpful team at the showroom",
)


# ------------------------------------------------------------------------------------------- the world


def _place(d: Dealer, *, arabic: bool = False) -> Place:
    if arabic:
        return Place(
            id=f"{d.place_id}-ar",
            name=str(d.name_ar),
            address=f"{d.area}، {d.emirate}",
            phone="+971 " + d.phone.lstrip("0"),
            types=["car_dealer"],
            location=LatLng(latitude=d.lat + 0.0001, longitude=d.lng - 0.0001),
            business_status="OPERATIONAL",
            google_maps_uri=f"https://maps.google.com/?cid={d.place_id}-ar",
        )
    return Place(
        id=d.place_id,
        name=d.name,
        address=f"{d.area}, {d.emirate} - United Arab Emirates",
        phone=d.phone,
        website=d.site or None,
        types=["car_dealer"],
        rating=d.rating,
        user_rating_count=d.rating_count,
        location=LatLng(latitude=d.lat, longitude=d.lng),
        business_status="OPERATIONAL",
        google_maps_uri=f"https://maps.google.com/?cid={d.place_id}",
    )


def _home(d: Dealer) -> str:
    links = ['<a href="/contact">Contact us</a>']
    if d.careers:
        links.append('<a href="/careers">Careers</a>')
    if d.whatsapp:
        links.append(f'<a href="https://wa.me/{d.whatsapp}">WhatsApp us</a>')
    paras = [p for p in (d.size, d.enquiry) if p]
    return (
        f"<html><body><h1>{d.name}</h1><nav>{' '.join(links)}</nav>"
        + "".join(f"<p>{p}</p>" for p in paras)
        + f"<p>Call {d.phone}</p></body></html>"
    )


def _contact(d: Dealer) -> str:
    email = f'<p>Email <a href="mailto:{d.email}">{d.email}</a></p>' if d.email else ""
    return f"<html><body><h1>Contact {d.name}</h1>{email}<p>Showroom: {d.area}, {d.emirate}</p></body></html>"


CAREERS_HTML = (
    f"<html><body><h2>Sales Coordinator</h2><p>{CAREERS_POST}</p><p>Posted {CAREERS_DATE}</p></body></html>"
)


def _reviews(d: Dealer, now: datetime) -> list[Review]:
    out = []
    for i in range(d.reviews):
        negative = i % 4 == 0
        published = now - timedelta(days=6 + i * 11)
        answered = i % d.answered_every == 0
        out.append(
            Review(
                review_id=f"{d.key}-r{i:02d}",
                place_id=d.place_id,
                rating=1 if negative else 5,
                text=COMPLAINTS[i % len(COMPLAINTS)] if negative else PRAISE[i % len(PRAISE)],
                published_at=published,
                owner_response_text="Thank you for your feedback" if answered else None,
                owner_response_at=published + timedelta(days=2) if answered else None,
            )
        )
    return out


class World:
    """The dealers plus everything the fake adapters and the FakeLLM need."""

    def __init__(self, dealers: Sequence[Dealer], now: datetime = START) -> None:
        self.dealers = list(dealers)
        self.now = now

    def places(self) -> list[Place]:
        out = []
        for d in self.dealers:
            out.append(_place(d))
            if d.name_ar:
                out.append(_place(d, arabic=True))
        return out

    def pages(self) -> dict[str, str]:
        pages: dict[str, str] = {}
        for d in self.dealers:
            if not d.domain:
                continue
            base = f"https://{d.domain}"
            pages[base] = pages[base + "/"] = _home(d)
            pages[base + "/contact"] = _contact(d)
            if d.careers:
                pages[base + "/careers"] = CAREERS_HTML
        return pages

    def reviews(self) -> dict[str, list[Review]]:
        out: dict[str, list[Review]] = {}
        for d in self.dealers:
            if d.reviews:  # on the main listing only; the Arabic duplicate listing has none
                out[d.place_id] = _reviews(d, self.now)
        return out

    def adapters(self, clock: Clock) -> dict[str, Any]:
        return {
            "places": FakePlaces(self.places()),
            "web_fetch": FakeWebFetcher(self.pages(), clock=clock),
            "reviews": FakeReviews(self.reviews()),
            "email_verifier": FakeEmailVerifier(clock=clock),  # valid for every role address here
            "whatsapp_check": FakeWhatsAppChecker(clock=clock),  # every published dealer mobile is live
        }

    # --------------------------------------------------------------------------- the FakeLLM

    def _extraction(self) -> dict[str, dict[str, list[dict[str, Any]]]]:
        """Per page URL (no trailing slash): what a careful reader would extract, quoted from the page."""
        out: dict[str, dict[str, list[dict[str, Any]]]] = {}
        for d in self.dealers:
            if not d.domain:
                continue
            home = {"size_signals": [], "job_posts": [], "observations": []}
            if d.size:
                home["size_signals"].append(
                    {"signal_type": d.size_type, "value": d.size_value, "excerpt": d.size}
                )
            if d.enquiry:
                home["observations"].append({"excerpt": d.enquiry})
            out[f"https://{d.domain}"] = home
            if d.careers:
                out[f"https://{d.domain}/careers"] = {
                    "size_signals": [],
                    "job_posts": [
                        {
                            "title": "Sales Coordinator",
                            "excerpt": CAREERS_POST,
                            "published_at": CAREERS_DATE,
                            "language": "en",
                        }
                    ],
                    "observations": [],
                }
        return out

    def llm(self) -> FakeLLM:
        table = self._extraction()

        def extract(*, system: str, user: str, schema: Any) -> dict[str, Any]:
            res: dict[str, list[dict[str, Any]]] = {"size_signals": [], "job_posts": [], "observations": []}
            for url in re.findall(r"^=== \w+ page: (\S+)$", user, flags=re.MULTILINE):
                for k, items in (table.get(url.rstrip("/")) or {}).items():
                    res[k] += [{**x, "source_url": url} for x in items]
            return res

        return FakeLLM(
            {
                "market_mapper.industries": INDUSTRIES,
                "qualifier.classify_offer": {
                    "offer_type": "speed_to_lead",
                    "problem": "slow_reply",
                    "how_judged": "the offer answers buyer enquiries in minutes",
                },
                "qualifier.extract_signals": extract,
                "qualifier.judge_signals": judge_signals,
                "copywriter.write": first_touch,
                "copywriter.rewrite": first_touch,
            },
            label=LLM_LABEL,
        )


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


def judge_signals(*, system: str, user: str, schema: Any) -> dict[str, Any]:
    """Soft intent (QL-020): instant chat = problem already solved; WhatsApp/phone-only = model dependence."""
    items = []
    for line in user.splitlines():
        m = re.match(r"- (\S+) \[(\w+)\] (.*)", line)
        if not m:
            continue
        sid, _, text = m.groups()
        low = text.lower()
        if "instant" in low and "chat" in low:
            items.append({"id": sid, "problem_not_visible": True, "how_judged": f"{sid}: instant chat"})
        elif "whatsapp link: yes" in low or any(w in low for w in ("whatsapp button", "send us a whatsapp")):
            items.append(
                {
                    "id": sid,
                    "model_dependence": True,
                    "how_judged": f"{sid}: enquiries go to WhatsApp/phone with no instant reply (QL-020)",
                }
            )
        else:
            items.append({"id": sid, "how_judged": f"{sid}: no company-specific sign"})
    return {"items": items}


def _measured_what(text: str) -> str:
    """What the headline finding measured, in words, WITHOUT its result (CW jab-1 rule: tease, don't tell)."""
    low = text.lower()
    if "complain" in low or "slow or no response" in low:
        return "how many of their Google reviews mention slow or missing replies"
    if "last 3 months" in low or "recent" in low:
        return "how often the owner has answered Google reviews lately"
    if "1-2 star" in low:
        return "whether the owner answers the unhappy 1 and 2 star reviews"
    if "replied publicly" in low:
        return "how often the owner replies to Google reviews"
    return "how quickly buyers get an answer"


_SITE_CHECKS = (
    ("live-chat widget", "live chat"),
    ("whatsapp click-to-chat", "a WhatsApp button"),
    ("contact form", "a contact form"),
    ("online booking", "online booking"),
)


def _site_observation(facts: list[dict[str, Any]], company: str) -> tuple[str, str] | None:
    """One NON-numeric, company-specific observation from our own website check, with its fact id."""
    have: list[tuple[str, str]] = []
    missing: list[tuple[str, str]] = []
    for f in facts:
        low = str(f.get("text") or "").lower()
        if not low.startswith("our check of"):
            continue
        for key, label in _SITE_CHECKS:
            if key in low:
                (missing if "did not find" in low else have).append((label, str(f["id"])))
    poss = f"{company}'" if company.endswith("s") else f"{company}'s"
    if have and missing:
        (h, hid), (m, _) = have[0], missing[0]
        return f"On {poss} website, buyers find {h} but no {m}.", hid
    if have:
        h, hid = have[0]
        return f"On {poss} website, buyers can reach you through {h}.", hid
    if missing:
        m, mid = missing[0]
        return f"We couldn't find {m} on {poss} website.", mid
    return None


_QUESTIONS = (
    "Could you pass this to whoever looks after online enquiries, in case they'd like to see where {c} "
    "stands?",
    "Would it help if I sent the person who handles enquiries a one-page view of where {c} sits?",
    "Who at {c} would want to see how the showroom compares?",
)


def first_touch(*, system: str, user: str, schema: Any) -> dict[str, Any]:
    """Email jab 1 to a company inbox (CW-008), written from THIS company's findings: what we measured for
    them (their headline finding, without its result, per the jab-1 curiosity-gap rule), among how many
    peers, and one non-numeric observation from our check of their own website. No link; one question."""
    p = json.loads(user)
    company = p["company"]["name"]
    sender = (p.get("sender") or {}).get("name") or DEMO_SENDER_NAME
    signature = (p.get("sender") or {}).get("signature") or f"{sender}, Paralax"
    facts = list(p.get("facts") or [])
    by_id = {str(f.get("id")): f for f in facts}
    fact_id = p.get("headline_fact_id") or p.get("proof_fact_id") or (facts[0]["id"] if facts else None)
    headline = by_id.get(str(fact_id), {})
    peers = next((f for f in facts if f.get("kind") == "peer_count"), None)
    among = (
        f"{int(peers['value'])} UAE used-car dealers"
        if peers and peers.get("value")
        else "UAE used-car dealers"
    )
    claim = f"We compared {among} on {_measured_what(str(headline.get('text') or ''))}, {company} included."
    claims = [{"claim_text": claim, "about": "prospect", "fact_id": fact_id}]
    obs = _site_observation(facts, company)
    para = claim
    if obs is not None:
        para = f"{claim} {obs[0]}"
        claims.append({"claim_text": obs[0], "about": "prospect", "fact_id": obs[1]})
    question = _QUESTIONS[sum(map(ord, company)) % len(_QUESTIONS)].format(c=company)
    if p.get("channel") == "whatsapp":  # a chat message: short, no signature block, no website observation
        return {
            "subject": "",
            "body": f"Hi {company} team, {sender} from Paralax here. {claim} {question}",
            "language": "en",
            "claims": claims[:1],
            "rule_ids": ["CW-008", "CW-011"],
            "hook_used": None,
            "angle": "rank",
            "framing": "neutral",
        }
    body = f"Hello {company} team,\n\nThis is {sender} from Paralax. {para}\n\n{question}\n\n{signature}"
    return {
        "subject": f"{company} vs other UAE dealers",
        "body": body,
        "language": "en",
        "claims": claims,
        "rule_ids": ["CW-008", "CW-011"],
        "hook_used": None,
        "angle": "rank",
        "framing": "neutral",
    }


# ------------------------------------------------------------------------------------------- wiring


def install_fakes(world_for: Callable[[Any], World] | World) -> None:
    """Bind the fake adapters and the FakeLLM to the five agents' job handlers. ``world_for`` is a World or
    a function of the job (so one worker can serve several campaigns with different worlds)."""
    from paralax.agents.registry import agent_job_handler

    def pick(job: Any) -> World:
        return world_for if isinstance(world_for, World) else world_for(job)

    for name in AGENTS:
        agent_job_handler(
            name,
            llm_factory=lambda jctx, job: pick(job).llm(),
            adapters_factory=lambda jctx, job: pick(job).adapters(jctx.clock),
        )


def restore_handlers() -> None:
    from paralax.agents.registry import agent_job_handler

    for name in AGENTS:
        agent_job_handler(name)


def qualify_agents(session: Session, clock: Clock) -> None:
    """TEST QUALIFICATION, not a real eval: a passing EvalRun for each agent's current playbook version and
    the FakeLLM's model config, so the live qualification gate lets the fake-driven agents run."""
    from paralax.agents.knowledge import KnowledgeBase, register_version
    from paralax.db.models import EvalRun

    model_hash = FakeLLM(label=LLM_LABEL).model_config_hash()
    for name in AGENTS:
        pv = register_version(session, KnowledgeBase.load(name), clock)
        session.add(
            EvalRun(
                agent=name,
                playbook_version_id=pv.id,
                model_config_hash=model_hash,
                score=1.0,
                passed=True,
                results={"test_qualification": True, "note": "fakes only; not a real eval"},
                run_at=clock.now(),
            )
        )
    session.flush()


def seed_account(session: Session, *, address: str = SEED_ADDRESS) -> Any:
    """One active seed email account (local mailbox, no keys) in an active pool."""
    from paralax.db.models import AccountPool, SendingAccount

    pool = AccountPool(channel="email", name="Seed pool (local)", status="active")
    session.add(pool)
    session.flush()
    account = SendingAccount(
        pool_id=pool.id,
        channel="email",
        provider="seed",
        address=address,
        display_name="Paralax AI test inbox",
        status="active",
        prewarmed=True,
        current_daily_volume=25,
        timezone="Asia/Dubai",
    )
    session.add(account)
    session.flush()
    return account


# The brief says who writes (owner note 2026-11-09); the seed account's display name matches.
DEMO_SENDER_NAME = "Ali"
DEMO_SIGNATURE = "Ali\nParalax | UAE customer-response research"


def submit_and_approve_brief(session: Session, *, name: str, geography: str, admin: Any, clock: Clock) -> Any:
    """Create a campaign, submit the dealers brief (allow-listed offer numbers) and approve it."""
    from sqlalchemy import select

    from paralax.db.models import Approval
    from paralax.services.campaigns import create_campaign, decide_approval, submit_brief

    camp = create_campaign(session, name=name, owner_user_id=admin.id, clock=clock)
    submit_brief(
        session,
        camp,
        direction=DIRECTION,
        offer=OFFER,
        geography=geography,
        goal_number=10,
        goal_metric="meetings",
        goal_date=GOAL_DATE,
        limits={"channels_allowed": ["email"], "languages": ["en", "ar"], "do_not_target": []},
        sender_name=DEMO_SENDER_NAME,
        sender_company="Paralax",
        sender_signature=DEMO_SIGNATURE,
        user_id=admin.id,
        clock=clock,
    )
    session.flush()
    ap = session.scalars(
        select(Approval).where(
            Approval.kind == "brief", Approval.campaign_id == camp.id, Approval.status == "pending"
        )
    ).one()
    decide_approval(session, ap.id, user=admin, decision="approved", notes="Brief approved", clock=clock)
    return camp
