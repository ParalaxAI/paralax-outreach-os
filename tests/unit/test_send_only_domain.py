"""Send-only campaigns, pure parts (owner, 10 Dec 2026): settings, list headers, links, names, the template
and the finish-date projection."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from paralax.domain import send_only as so

MON = datetime(2026, 11, 9, 5, 0, tzinfo=UTC)  # Mon 9 Nov 2026 09:00 Dubai


def test_settings_defaults_and_round_trip() -> None:
    s, errors = so.check_settings({})
    assert not errors
    assert (s.per_day, s.days, s.start, s.end, s.gap_min, s.gap_max) == (
        15,
        ("mon", "tue", "wed", "thu", "fri"),
        "09:00",
        "18:00",
        20,
        40,
    )
    assert s.note_max == 200
    again, errors = so.check_settings(s.as_dict())
    assert again == s and not errors
    _s, errors = so.check_settings({"note_max": "301", "finish_by": "next week", "days": []})
    assert {"note_max", "finish_by", "days"} <= set(errors)


def test_headers_are_matched_loosely() -> None:
    cols = so.map_headers(
        ["LinkedIn", "Full_Name", "COMPANY NAME", "Position", "Message", "Rank", "Sent", "Date"]
    )
    assert cols == {
        "url": 0,
        "name": 1,
        "company": 2,
        "title": 3,
        "note": 4,
        "order": 5,
        "status": 6,
        "sent_at": 7,
    }
    assert so.map_headers(["profile", "person", "business"]) == {"url": 0, "name": 1, "company": 2}


def test_profile_links_are_normalised() -> None:
    for raw in (
        "https://www.linkedin.com/in/Omar-Zaki/?utm_source=x",
        "http://linkedin.com/in/omar-zaki",
        "linkedin.com/in/omar-zaki/",
        "https://ae.linkedin.com/in/omar-zaki#top",
    ):
        assert so.profile_key(raw) == "linkedin.com/in/omar-zaki", raw
    assert so.profile_key("https://www.linkedin.com/company/dune-motors") == ""
    assert so.profile_key("omar-zaki") == ""


def test_status_words() -> None:
    assert [so.status_of(x) for x in ("", "Pending", "sent", "Sent ✓", "skipped", "accepted", "??")] == [
        "send",
        "send",
        "sent",
        "sent",
        "skipped",
        "connected",
        None,
    ]


def test_sent_at_cells() -> None:
    now = datetime(2026, 12, 10, 8, 0, tzinfo=UTC)
    assert so.parse_sent_at("2026-12-08", now=now).astimezone(so.DUBAI).hour == 12
    assert so.parse_sent_at("08/12/2026 14:30", now=now).astimezone(so.DUBAI).day == 8
    serial = so.parse_sent_at("46364", now=now).astimezone(so.DUBAI)  # an Excel date cell
    assert (serial.date(), serial.hour) == (date(2026, 12, 8), 12)
    assert so.parse_sent_at("2030-01-01", now=now) == now  # never in the future
    assert so.parse_sent_at("soon", now=now) is None


def test_first_name_and_company_accounts() -> None:
    assert so.first_name("Omar Zaki", "Sand Cars") == "Omar"
    assert so.first_name("Omar Zaki", "Sand Cars", "Omi") == "Omi"
    for name, company in (
        ("Sand Cars", "Sand Cars"),
        ("Al Noor Trading", "Al Noor"),
        ("Gulf Motors FZE", "Gulf"),
        ("Dune LLC", "Dune"),
        ("Sales account", "Dune"),
    ):
        assert so.first_name(name, company) is None, name


def test_render_template() -> None:
    t = "Hi {First}, I follow {Company}. Harman, Paralax."
    assert so.render(t, "Omar", "Sand Cars") == "Hi Omar, I follow Sand Cars. Harman, Paralax."
    assert so.render(t, None, "Sand Cars") == "Hey there, I follow Sand Cars. Harman, Paralax."
    assert so.render("Hello {first name} at {company name}", "Omar", "Sand") == "Hello Omar at Sand"


def test_note_checks_in_plain_words() -> None:
    ok = "Hi Omar, I follow Sand Cars and the UAE car trade. Harman here, from Paralax."
    assert so.note_problems(ok, first="Omar", company="Sand Cars") == []
    # owner, 10 Dec 2026: a connection note need not name the sender (LinkedIn shows who sends it)
    assert "compliance:sender_not_identified" not in so.note_problems(
        "Hi Omar, I follow Sand Cars.", first="Omar", company="Sand Cars"
    )
    assert (
        so.note_problems(
            "Hi Omar, I follow Sand Cars. Harman.", first="Omar", company="Sand Cars", sender_names=["Harman"]
        )
        == []
    )
    long = ok + " " + "More words here." * 20
    assert "compliance:linkedin_note_too_long" in so.note_problems(long, first="Omar", company="Sand Cars")
    assert "content:company_name_missing" in so.note_problems(
        "Hi Omar, Harman from Paralax here.", first="Omar", company="Sand Cars"
    )
    assert so.plain("compliance:linkedin_note_link") == "it has a link"


def test_projection_counts_days_hours_and_caps() -> None:
    s, _ = so.check_settings({"per_day": 10, "gap_min": 20, "gap_max": 40})
    p = so.project(s, remaining=25, now=MON)
    assert p.finish == date(2026, 11, 11)  # Mon 10, Tue 10, Wed 5
    # 80 in 7 days: 100 at 25 a day, every day, takes the week cap into account
    s25, _ = so.check_settings({"per_day": 25, "days": list(so.DAY_NAMES), "gap_min": 3, "gap_max": 4})
    p = so.project(s25, remaining=100, now=MON)
    assert p.finish is not None and p.finish >= date(2026, 11, 16)  # not before the 7-day window rolls
    # finish-by: unreachable at 10 a day, says what would be needed
    s_by, _ = so.check_settings({"per_day": 5, "finish_by": "2026-11-11"})
    p = so.project(s_by, remaining=25, now=MON)
    assert p.finish_by_reachable is False and p.per_day_needed == 9
    s_far, _ = so.check_settings({"per_day": 5, "finish_by": "2026-11-09"})
    p = so.project(s_far, remaining=200, now=MON)
    assert p.finish_by_reachable is False and p.per_day_needed is None


def test_projection_respects_friday_and_earlier_sends() -> None:
    fri = MON + timedelta(days=4)  # Friday 09:00 Dubai: only until 11:30
    s, _ = so.check_settings({"per_day": 25, "gap_min": 10, "gap_max": 10, "days": ["fri"]})
    p = so.project(s, remaining=20, now=fri)
    assert p.finish == date(2026, 11, 20)  # 2.5 h at 10 min = 16 on the first Friday
    sent = [date(2026, 11, 9)] * 80  # the account's week is full
    s2, _ = so.check_settings({"per_day": 10})
    p = so.project(s2, remaining=1, now=MON, sent_days=sent)
    assert p.finish == date(2026, 11, 16)
