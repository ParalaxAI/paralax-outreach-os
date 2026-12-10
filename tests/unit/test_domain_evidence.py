from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as NS

import pytest

from paralax.domain.evidence import (
    AllowItem,
    allowlist_from_brief,
    check_evidence,
    extract_numbers,
    number_matches,
)

NOW = datetime(2026, 11, 9, 8, 0, tzinfo=UTC)


def vals(text):
    return [(n.value, n.unit) for n in extract_numbers(text)]


@pytest.mark.parametrize(
    "text,expected",
    [
        ("took 126 minutes", [(126, "minutes")]),
        ("a 126-minute wait", [(126, "minutes")]),
        ("a 20-minute call", [(20, "minutes")]),
        ("under 2 minutes", [(2, "minutes")]),
        ("12.5 hours", [(12.5, "hours")]),
        ("1,200 dealers", [(1200, "dealers")]),
        ("58% of enquiries", [(58, "%")]),
        ("58 percent", [(58, "%")]),
        ("AED 500", [(500, "AED")]),
        ("$20", [(20, "USD")]),
        ("3x faster", [(3, "x")]),
        ("10k leads", [(10000, "")]),
        ("٣٥ دقيقة", [(35, "minutes")]),
        ("١٢٦ minutes", [(126, "minutes")]),
        ("two hours", [(2, "hours")]),
        ("twenty-five dealers", [(25, "dealers")]),
        ("three of your rivals", [(3, "")]),
        ("zero replies", [(0, "")]),
        ("one hour", [(1, "hours")]),
        ("no one replied, one-to-one, one quick question", []),
        ("B2B teams", []),
        ("Reply STOP to opt out.", []),
        ("under 2.", [(2, "")]),
    ],
)
def test_extract_numbers(text, expected):
    assert vals(text) == [(float(v), u) for v, u in expected]


def test_extract_numbers_spans_point_at_original_text():
    t = "took ١٢٦ minutes"
    (n,) = extract_numbers(t)
    assert t[n.span[0] : n.span[1]] == "١٢٦" and n.raw == "١٢٦"


def test_allowlist_from_brief_example():
    brief = NS(
        offer="instant first reply, under 2 minutes, 20-minute call",
        offer_price_hint="",
        direction="",
        goal_number=None,
        goal_metric="",
    )
    items = allowlist_from_brief(brief)
    assert [(i.value, i.unit, i.source_field) for i in items] == [
        (2, "minutes", "offer"),
        (20, "minutes", "offer"),
    ]


def test_allowlist_from_brief_all_fields_and_dicts():
    items = allowlist_from_brief(
        {
            "offer": "3x faster",
            "offer_price_hint": "AED 900 per month",
            "direction": "dealers wait 4 hours",
            "goal_number": 10,
            "goal_metric": "meetings",
        }
    )
    got = {(i.value, i.unit, i.source_field) for i in items}
    assert got == {
        (3, "x", "offer"),
        (900, "AED", "price"),
        (4, "hours", "direction"),
        (10, "meeting", "goal"),
    }


def test_number_matches_tolerance_units_and_conversion():
    n = extract_numbers("126 minutes")[0]
    assert number_matches(n, 126.4, "minutes")  # within 0.5%
    assert not number_matches(n, 128, "minutes")
    assert number_matches(n, 7560, "seconds")  # 126 min = 7560 s
    assert number_matches(n, 2.1, "hours")
    assert not number_matches(n, 126, "dealers")
    assert number_matches(extract_numbers("58%")[0], 0.58, "ratio")
    assert number_matches(extract_numbers("under 2")[0], 2, "minutes")  # unitless mention


def _finding(**kw):
    base = dict(
        id="f1",
        company_id="c1",
        person_id=None,
        kind="measured",
        method="mystery_shop",
        value_num=126,
        unit="minutes",
        source_url="",
        observed_at=NOW - timedelta(days=2),
        stale_after=NOW + timedelta(days=30),
    )
    base.update(kw)
    return NS(**base)


ALLOW = [
    AllowItem(2, "minutes", "offer", "under 2 minutes"),
    AllowItem(20, "minutes", "offer", "20-minute call"),
]
MSG = "Your team took 126 minutes to answer. We can get that under 2 minutes."
CLAIMS = [
    NS(claim_text="Your team took 126 minutes to answer", about="prospect", finding_id="f1"),
    NS(claim_text="We can get that under 2 minutes", about="offer", finding_id=None),
]


def check(msg=MSG, claims=CLAIMS, findings=None, allow=ALLOW, **kw):
    return check_evidence(
        msg,
        claims,
        {"f1": _finding()} if findings is None else findings,
        allow,
        company_id=kw.pop("company_id", "c1"),
        now=NOW,
        **kw,
    )


def test_clean_message_passes():
    assert check() == []


def test_untraced_claim():
    claims = [NS(claim_text="Your team took 126 minutes to answer", about="prospect", finding_id=None)]
    r = check(claims=claims)
    assert "evidence:untraced_claim" in r and "evidence:unsupported_number:126" in r


def test_claim_with_unknown_about_is_treated_as_prospect():
    claims = [NS(claim_text="Your team took 126 minutes to answer", about="", finding_id=None)]
    assert "evidence:untraced_claim" in check(claims=claims)


def test_finding_rules():
    assert "evidence:finding_other_company" in check(company_id="c2")
    assert "evidence:finding_stale" in check(
        findings={"f1": _finding(stale_after=NOW - timedelta(seconds=1))}
    )
    assert "evidence:finding_no_observed_at" in check(findings={"f1": _finding(observed_at=None)})
    assert "evidence:finding_future_dated" in check(
        findings={"f1": _finding(observed_at=NOW + timedelta(days=1))}
    )
    assert "evidence:finding_unsourced" in check(findings={"f1": _finding(method="llm")})
    assert check(findings={"f1": _finding(method="llm", source_url="https://g.co/x")}) == []
    assert "evidence:finding_other_person" in check(findings={"f1": _finding(person_id="p9")}, person_id="p1")
    assert "evidence:finding_missing" in check(findings={})


def test_estimate_must_be_labelled():
    f = {"f1": _finding(kind="estimate")}
    assert "evidence:estimate_unlabelled" in check(findings=f)
    msg = "Your team took an estimated 126 minutes to answer. We can get that under 2 minutes."
    claims = [
        NS(claim_text="Your team took an estimated 126 minutes to answer", about="prospect", finding_id="f1"),
        CLAIMS[1],
    ]
    assert check(msg=msg, claims=claims, findings=f) == []


def test_invented_number_and_number_word():
    assert "evidence:unsupported_number:40" in check(msg=MSG + " You lost 40 leads.")
    assert "evidence:unsupported_number:three" in check(msg=MSG + " We beat three rivals.")


def test_prospect_claim_using_allowlisted_number_needs_a_finding():
    msg = "Your team replies in 2 minutes. We can get that under 2 minutes."
    claims = [NS(claim_text="Your team replies in 2 minutes", about="prospect", finding_id=None), CLAIMS[1]]
    r = check(msg=msg, claims=claims)
    assert "evidence:prospect_number_from_allowlist:2" in r


def test_undeclared_prospect_clause_with_allowlisted_number_blocks():
    r = check(msg="I tested your WhatsApp: you replied in 2 minutes. We can get that under 2 minutes.")
    assert "evidence:prospect_number_from_allowlist:2" in r


def test_prospect_clause_naming_the_company_blocks():
    r = check(msg="Acme Motors answers in 20 minutes.", claims=[], prospect_names=["Acme Motors"])
    assert r == ["evidence:prospect_number_from_allowlist:20"]


def test_offer_clause_about_you_with_allowlisted_number_passes():
    assert check(msg="We can get your reply time under 2 minutes.", claims=[]) == []


def test_claim_text_must_be_in_message():
    claims = [
        NS(claim_text="Your team took 126 minutes to reply on Sundays", about="prospect", finding_id="f1")
    ]
    assert "evidence:claim_not_in_message" in check(claims=claims)


def test_arabic_digits_match_finding():
    msg = "Your team took ١٢٦ minutes to answer. We can get that under 2 minutes."
    claims = [
        NS(claim_text="Your team took ١٢٦ minutes to answer", about="prospect", finding_id="f1"),
        CLAIMS[1],
    ]
    assert check(msg=msg, claims=claims) == []


@pytest.mark.guardrail
def test_a_number_inside_the_prospects_own_name_is_not_a_claim():
    from paralax.domain.evidence import check_evidence

    def reasons(text: str, company: str) -> list[str]:
        return check_evidence(text, [], {}, [], company_id="c1", now=NOW, prospect_names=[company])

    note = "Hey Amir, we built a lead management platform for one of AK7 Motors' competitors on DubiCars."
    assert reasons(note, "AK7 Motors") == []
    assert reasons("Hi Sofian, one of 777 Cars Trading's rivals.", "777 Cars Trading") == []
    # a number outside the name is still a claim that needs a finding
    assert reasons("Hi Sofian, 777 Cars Trading misses 40% of leads.", "777 Cars Trading") == [
        "evidence:unsupported_number:40"
    ]
    # and the name only counts for the prospect itself
    assert reasons(note, "Other Motors") != []
