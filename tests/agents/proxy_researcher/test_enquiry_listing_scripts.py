"""Mystery-shop fixes before live (owner, 10 Nov 2026):
1. ``{listing}`` is a real, specific listing from the company's own site, or the enquiry is skipped (PR-047);
2. scripts A2 finance buyer, A3 Gulf Arabic buyer, A4 after-hours, within PR-009, each approved by the owner
   before use (PR-048);
3. an enquiry that ends with the bot / who-is-this disclosure flags the company (Copywriter CW-065)."""

from __future__ import annotations

import copy
import dataclasses
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from paralax.agents.knowledge import KnowledgeBase
from paralax.agents.proxy_researcher import listings
from paralax.agents.proxy_researcher.methods import whatsapp_enquiry as we
from paralax.db.models import Approval, Event, ResearchEnquiry
from paralax.domain.mystery_shop import disclosure_for_company
from paralax.domain.optout import has_arabic_text
from paralax.services import enquiry_scripts
from paralax.services.campaigns import StaleApproval, decide_approval
from paralax.storage.blobs import BlobStore
from paralax.web.auth import create_user
from tests.agents.proxy_researcher.ms_world import LISTING, LISTING_URL, approve_all_scripts, build_ms_world

KB = KnowledgeBase.load("proxy_researcher")
NEW = ("A2", "A3", "A4")


@pytest.fixture(autouse=True)
def blobs(tmp_path, monkeypatch):
    store = BlobStore(tmp_path / "blobs")
    monkeypatch.setattr("paralax.agents.proxy_researcher.persist.default_store", lambda: store)
    return store


def _defaults(**we_changes):
    tree = copy.deepcopy(KB.defaults)
    tree["whatsapp_enquiry"].update(we_changes)

    def get(key, default=None):
        cur = tree
        for part in key.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur

    return SimpleNamespace(get=get)


CFG = we.load_config(_defaults())


def _skips(w) -> list[str]:
    return [
        e.payload["reason"]
        for e in w.session.scalars(select(Event).where(Event.type == "research.enquiry_skipped"))
    ]


# ============================================================================== 1. a real, specific listing


def test_listing_comes_from_the_companys_own_listing_page(session) -> None:
    w = build_ms_world(session)
    got = w.start()
    assert got.status == "started", got
    e = w.enquiry()
    assert w.sent_texts() == [f"Hi, is the {LISTING} still available? What's the price?"]
    lst = e.snapshot["listing"]
    assert lst["text"] == LISTING and lst["kind"] == "car" and lst["source_url"] == LISTING_URL
    assert lst["page_sha256"] and lst["observed_at"]
    # the frozen script lines are the filled ones; nothing generic anywhere
    assert all("{" not in m["text"] and "you have listed" not in m["text"] for m in e.snapshot["messages"])


def test_no_specific_listing_means_no_enquiry_and_the_reason_is_recorded(session) -> None:
    w = build_ms_world(session, listing_page="<html><body><h1>Welcome to Falcon Motors</h1></body></html>")
    got = w.start()
    assert got.status == "skipped" and "no specific car (year, make and model)" in got.reason
    assert LISTING_URL in got.refs["pages_checked"]
    assert session.scalars(select(ResearchEnquiry)).first() is None  # nothing sent, nothing stored
    (why,) = _skips(w)
    assert "no specific car" in why


def test_no_web_fetcher_means_no_enquiry(session) -> None:
    w = build_ms_world(session)
    w.web = None
    got = w.start()
    assert got.status == "skipped" and "no web_fetch adapter" in got.reason
    assert session.scalars(select(ResearchEnquiry)).first() is None


def test_a_generic_fill_is_never_sent(session) -> None:
    w = build_ms_world(session, listing_page=None)
    got = w.start(fill={"listing": "car you have listed"})  # no source URL, and generic anyway
    assert got.status == "skipped" and session.scalars(select(ResearchEnquiry)).first() is None
    got = w.start(fill={"listing": "car you have listed", "listing_source_url": "https://dealer.example/x"})
    assert got.status == "skipped"  # generic even with a URL


def test_a_supplied_specific_listing_needs_its_public_source(session) -> None:
    w = build_ms_world(session, listing_page=None)
    got = w.start(
        fill={
            "listing": "2019 Nissan Patrol LE",
            "listing_source_url": "https://dealer.example/stock/patrol-19",
        }
    )
    assert got.status == "started", got
    e = w.enquiry()
    assert e.snapshot["listing"]["source_url"] == "https://dealer.example/stock/patrol-19"
    assert w.sent_texts()[0] == "Hi, is the 2019 Nissan Patrol LE still available? What's the price?"


@pytest.mark.parametrize(
    "text",
    [
        "car you have listed",
        "flat you have listed",
        "service on your website",
        "general check-up",
        "the car",
        "your listing",
        "{listing}",
        "",
    ],
)
def test_generic_fills_are_recognised(text) -> None:
    assert listings.is_generic(text)


def test_extractors_name_one_specific_thing() -> None:
    assert listings.find_car("2021 Toyota Land Cruiser GXR - AED 189,000") == "2021 Toyota Land Cruiser GXR"
    assert listings.find_car("Nissan Patrol LE 2019 - AED 145,000") == "2019 Nissan Patrol LE"
    assert listings.find_car("mercedes-benz G 63 2022 for sale") == "2022 Mercedes-Benz G 63"
    assert listings.find_car("We buy and sell all makes") is None
    assert (
        listings.find_flat("Spacious 1 BR apartment in Marina Gate, Dubai Marina for rent")
        == "1-bedroom flat in Marina Gate, Dubai Marina"
    )
    assert listings.find_flat("Studio in Binghatti Heights, JVC - AED 45,000/yr") == (
        "studio flat in Binghatti Heights, JVC"
    )
    assert listings.find_flat("Apartments in Dubai") is None
    page = "Our services\nTeeth Whitening\nDental Check-up and Cleaning\nContact us\nBook now"
    assert listings.find_service(page, ["check-up"]) == "Dental Check-up and Cleaning"
    assert listings.find_service(page) == "Teeth Whitening"  # first service line; headings and nav skipped
    assert listings.find_service("Home\nAbout us\nContact") is None


def test_flat_and_service_listings_fill_their_scripts(session) -> None:
    w = build_ms_world(session, industry="Real estate brokers", listing_page=None)
    w.web.pages["https://dealer.example/properties"] = (
        "<ul><li>Spacious 1 BR apartment in Marina Gate, Dubai Marina - AED 110,000/yr</li></ul>"
    )
    assert w.start().status == "started"
    assert w.sent_texts()[0] == (
        "Hi, is the 1-bedroom flat in Marina Gate, Dubai Marina still available? What's the yearly rent?"
    )


# ============================================================================== 2. A2, A3, A4 and approval


@pytest.mark.parametrize("arch_id", NEW)
def test_new_scripts_keep_the_limits_and_forbidden_requests(arch_id) -> None:
    arch = CFG.scripts[arch_id]
    rules, reasons = we.screen_archetype(arch, CFG)
    assert rules == [], reasons
    msgs = arch["messages"]
    assert len([a for m in msgs for a in m["asks"]]) <= 3  # PR-009: at most 3 questions
    assert len(msgs) + 1 <= 3  # PR-009: at most 3 outbound, closing line included
    assert "{listing}" in msgs[0]["text"] and arch["listing_kind"] == "car"
    assert "fill" not in arch  # no generic fill left anywhere


def test_every_script_has_a_listing_kind_and_no_generic_fill() -> None:
    for arch_id, arch in CFG.scripts.items():
        assert arch.get("listing_kind") in listings.KINDS, arch_id
        assert not (arch.get("fill") or {}).get("listing"), arch_id


def test_a3_is_natural_gulf_arabic_with_arabic_closing_and_bot_answer() -> None:
    a3 = CFG.scripts["A3"]
    assert a3["language"] == "ar"
    assert all(has_arabic_text(m["text"]) for m in a3["messages"])
    lines = " ".join(m["text"] for m in a3["messages"])
    assert "للحين" in lines and "بكم" in lines  # Gulf usage, not textbook Arabic
    assert CFG.closing_for("ar") == "مشكور، واضح. بفكر فيها وأرد عليك."
    assert has_arabic_text(CFG.bot_answer_for("ar")) and "ذكاء اصطناعي" in CFG.bot_answer_for("ar")


def test_a2_finance_buyer_runs_and_never_offers_to_pay(session) -> None:
    w = build_ms_world(session)
    assert w.start(archetype_id="A2").status == "started"
    first = w.sent_texts()[0]
    assert first == f"Hi, is the {LISTING} still available? Can I buy it on bank finance through you?"
    w.reply("Yes available, bank finance possible with 20% down", after=timedelta(minutes=4))
    w.tick(at=w.clock.now() + timedelta(minutes=6))
    sent = w.sent_texts()
    assert sent[1] == "Thanks. Roughly what would the monthly instalment be over 5 years?"
    assert we.outbound_conduct_flags(sent) == []


def test_a3_arabic_enquiry_answers_who_is_this_in_arabic_and_flags_the_company(session) -> None:
    w = build_ms_world(session)
    assert w.start(archetype_id="A3").status == "started"
    assert w.sent_texts()[0] == f"السلام عليكم، {LISTING} للحين موجودة؟ وبكم سعرها؟"
    w.reply("مين معي؟", after=timedelta(minutes=3))
    w.tick(at=w.clock.now() + timedelta(minutes=1))
    e = w.enquiry()
    assert e.status == "handed_over" and e.disclosed_at is not None
    assert w.sent_texts()[-1] == CFG.bot_answer_for("ar")
    # 3. the company is flagged: the Copywriter's first message will say the enquiry was ours
    flag = session.scalars(select(Event).where(Event.type == "research.disclosure_flagged")).one()
    assert flag.entity_type == "company" and flag.entity_id == w.company.id
    got = disclosure_for_company(session, w.company.id)
    assert got is not None and got["enquiry_id"] == e.id and got["channel"] == "whatsapp"


def test_no_disclosure_no_flag(session) -> None:
    w = build_ms_world(session)
    assert w.start().status == "started"
    w.reply("Yes available, AED 189,000", after=timedelta(minutes=4))
    assert disclosure_for_company(session, w.company.id) is None
    assert session.scalars(select(Event).where(Event.type == "research.disclosure_flagged")).first() is None


def test_a4_after_hours_can_be_switched_off(session) -> None:
    """Evening enquiries are allowed (owner, 10 Nov); the switch still turns script A4 off."""
    w = build_ms_world(session)
    off = _defaults(after_hours_allowed=False)
    got = we.start(dataclasses.replace(w.req(archetype_id="A4"), defaults=off))
    assert got.status == "skipped" and got.rule == "owner decision pending"
    assert session.scalars(select(ResearchEnquiry)).first() is None


def test_a4_runs_only_in_its_evening_band_once_allowed(session) -> None:
    allowed = _defaults(after_hours_allowed=True)
    w = build_ms_world(session)  # Tue 10:30 Dubai
    got = we.start(dataclasses.replace(w.req(archetype_id="A4"), defaults=allowed))
    assert got.status == "deferred" and got.rule == "PR-007"
    assert got.next_at == datetime(2026, 11, 10, 17, 30, tzinfo=UTC)  # 21:30 Dubai the same Tuesday
    w.clock.set(got.next_at + timedelta(minutes=5))
    got = we.start(dataclasses.replace(w.req(archetype_id="A4"), defaults=allowed))
    assert got.status == "started", got
    assert w.enquiry().snapshot["band"] == "after_hours"


def test_no_script_is_used_before_the_owner_approves_it(session) -> None:
    w = build_ms_world(session, approve_scripts=False)
    got = w.start()
    assert got.status == "skipped" and "waiting for your approval" in got.reason and got.rule == "PR-006"
    assert session.scalars(select(ResearchEnquiry)).first() is None
    (a,) = session.scalars(select(Approval).where(Approval.kind == "enquiry_script")).all()
    assert a.subject_id == "dealer_cash_en@v2" and a.status == "pending" and a.campaign_id is None
    # the owner sees exactly what a company could receive
    assert a.snapshot["messages"][0]["text"] == "Hi, is the {listing} still available? What's the price?"
    assert a.snapshot["closing_line"] and a.snapshot["bot_answer"]
    # asking again does not pile up approvals
    w.start()
    assert len(session.scalars(select(Approval).where(Approval.kind == "enquiry_script")).all()) == 1

    owner = create_user(session, "Owner", "owner@paralax.test", "pw-owner-123456", role="admin")
    decide_approval(session, a.id, user=owner, decision="approved", clock=w.clock)
    assert w.start().status == "started"


def test_a_rejected_script_is_not_used(session) -> None:
    w = build_ms_world(session, approve_scripts=False)
    w.start()
    a = session.scalars(select(Approval).where(Approval.kind == "enquiry_script")).one()
    owner = create_user(session, "Owner", "owner@paralax.test", "pw-owner-123456", role="admin")
    decide_approval(session, a.id, user=owner, decision="rejected", clock=w.clock)
    got = w.start()
    assert got.status == "skipped" and "was rejected" in got.reason


def test_changing_one_word_needs_a_new_approval(session) -> None:
    w = build_ms_world(session)  # every script approved as it is
    arch = dict(CFG.scripts["A1"])
    content = enquiry_scripts.script_content("A1", arch, CFG)
    assert enquiry_scripts.status(session, arch, content) == "approved"
    changed = copy.deepcopy(arch)
    changed["messages"][1]["text"] = "Thanks. Does it come with a full service history?"
    changed_content = enquiry_scripts.script_content("A1", changed, CFG)
    assert enquiry_scripts.status(session, changed, changed_content) == "none"
    # an approval asked for the old text cannot be approved once the text changed (hash-bound)
    a = enquiry_scripts.request(session, "A1", changed, changed_content, clock=w.clock)
    assert a is not None and a.status == "pending"
    owner = create_user(session, "Owner", "owner@paralax.test", "pw-owner-123456", role="admin")
    with pytest.raises(StaleApproval):
        decide_approval(session, a.id, user=owner, decision="approved", clock=w.clock)


def test_request_all_lists_every_script_for_review(session) -> None:
    from paralax.core.clock import FrozenClock

    clock = FrozenClock(datetime(2026, 11, 10, 6, 0, tzinfo=UTC))
    rows = enquiry_scripts.request_all(session, clock=clock)
    assert {r["archetype_id"] for r in rows} == {"A1", "A2", "A3", "A4", "B1", "C1", "G1"}
    pending = session.scalars(select(Approval).where(Approval.kind == "enquiry_script")).all()
    assert len(pending) == 7 and all(p.status == "pending" for p in pending)
    approve_all_scripts(session, clock)
    assert all(r["status"] == "approved" for r in enquiry_scripts.request_all(session, clock=clock))


def test_pilot_limit_stops_the_campaign_after_five_enquiries(session) -> None:
    """First real run (owner, 10 Nov): at most 5 enquiries per campaign until the owner raises the limit."""
    from tests.agents.proxy_researcher.ms_world import add_company

    w = build_ms_world(session)
    assert w.start().status == "started"
    for i in range(4):
        cc = add_company(w, f"Pilot Motors {i}", f"+97150555000{i}")
        w.clock.set(w.clock.now() + timedelta(minutes=10))
        assert w.start(cc).status == "started", i
    sixth = add_company(w, "Pilot Motors Six", "+971505550099")
    w.clock.set(w.clock.now() + timedelta(minutes=10))
    got = w.start(sixth)
    assert got.status == "deferred" and got.rule == "PR-011" and "pilot limit" in got.reason
    assert len(session.scalars(select(ResearchEnquiry)).all()) == 5
