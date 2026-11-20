"""Report Builder units: ranks and minimum peers, censored medians, estimates, headlines, HTML."""

from __future__ import annotations

import html as html_lib
import re
from datetime import UTC, datetime

import pytest

from paralax.agents.knowledge import KnowledgeBase
from paralax.agents.report_builder.pages import BuildInput, build_page, one_sentence, validate_page
from paralax.agents.report_builder.render import render_page
from paralax.domain.evidence import extract_numbers

CFG = KnowledgeBase.load("report_builder").defaults
DATE = datetime(2026, 11, 6, tzinfo=UTC)


def lat(values: list, *, target_value=None, behaviours=None) -> list[dict]:
    out = []
    for i, v in enumerate(values):
        cens = isinstance(v, str)
        f = {
            "company_id": f"c{i}",
            "finding_id": f"f{i}",
            "metric": "first_human_reply_working_minutes",
            "value": v,
            "censored": cens,
            "kind": "measured",
            "comparable": True,
            "script": "s v1",
            "archetype_id": "A1",
            "channel": "whatsapp",
            "observed_at": DATE,
        }
        if behaviours:
            f["price_in_first_reply"] = behaviours[i]
        out.append(f)
    if target_value is not None:
        out.append(
            {
                **out[0],
                "company_id": "t",
                "finding_id": "ft",
                "value": target_value,
                "censored": isinstance(target_value, str),
            }
        )
    return out


def page_for(findings: list[dict], **kw) -> dict:
    inp = BuildInput(
        findings=findings,
        names={"t": "Falcons GT Motors"},
        industry="used_car_dealers",
        cfg=CFG,
        data_date=DATE,
        **kw,
    )
    return build_page(inp, "t")


def test_no_rank_below_minimum_peers() -> None:
    res = page_for(lat([4, 9], target_value=750))
    assert res["status"] == "insufficient_peers" and res["report_status"] == "blocked"
    assert res["returned_to"] == "agent_4" and res["reason"] == "fewer than 5 comparable peers"
    rd = res["rank_display"]
    assert rd["mode"] == "none" and rd["rank"] is None and rd["n"] == 3
    assert "No rank yet" in res["page"]["where_you_rank"]["text"]  # says so, explicitly
    assert "too few to rank" in res["page"]["headline"]["text"]


def test_count_display_then_ordinal_then_percentile() -> None:
    count = page_for(lat([10, 25, 40, 70, 180, 400], target_value=95))["rank_display"]
    assert (count["mode"], count["better_count"], count["others"], count["percentile"]) == (
        "count",
        4,
        6,
        None,
    )
    assert count["text"] == "4 of the other 6 dealers replied faster"
    ordinal = page_for(lat([4, 9, 15, 22, 38, 55, 75, 126, 180, 410, ">3600"], target_value=750))[
        "rank_display"
    ]
    assert (ordinal["rank"], ordinal["n"], ordinal["band"], ordinal["percentile"]) == (
        11,
        12,
        "slowest quarter",
        None,
    )
    vals = [3, 6, 8, 11, 17, 19, 22, 31, 45, 52, 66, 80, 95, 140, 175, 225, 420, 610, ">3600"]
    big = page_for(lat(vals, target_value=14))["rank_display"]
    assert (big["rank"], big["n"], big["percentile"]) == (5, 20, 78)  # floor(100 * 15 / 19)


def test_censored_median_is_more_than_window() -> None:
    res = page_for(lat([30, 90, 200, 400, ">2700", ">2700", ">2700", ">2700", ">2700"], target_value=">2700"))
    view = res["industry_view"]
    assert view["median"] is None and view["median_display"] == "more than 45 working hours"
    assert view["non_replies"] == 6 and view["n_replied"] == 4 and view["iqr"] == [250.0, None]
    assert res["rank_display"]["joint"] is True  # non-replies tie for last


def test_estimate_is_labelled_with_range_and_origins() -> None:
    f = lat([4, 9, 15, 22, 38, 55, 75, 126, 180, 410], target_value=750)
    listings = {"t": {"finding_id": "f_listings", "value": 395}}
    assumption = [{"id": "a_enq", "range": [1, 2], "unit": "buyer enquiries per listed car per month"}]
    cost = page_for(f, volume_findings=listings, assumptions_allowed=assumption)["cost_section"]
    assert cost["mode"] == "estimate" and cost["text"].startswith("Estimate:")
    assert cost["range"] == [395, 790] and cost["formula"]
    assert cost["inputs"] == [
        {"value": 395, "origin": "finding_id:f_listings"},
        {"value": "1-2", "origin": "assumption:a_enq"},
    ]
    assert "replace the assumption" in cost["text"] and not re.search(r"\d+x\b|AED", cost["text"])
    omitted = page_for(f)["cost_section"]
    assert omitted["mode"] == "omitted" and omitted["estimate_present"] is False
    ahead = page_for(lat([40, 50, 60, 70, 80], target_value=5))["cost_section"]
    assert ahead["mode"] == "no_gap"


def test_headline_and_draft_validation() -> None:
    res = page_for(lat([4, 9, 15, 22, 38, 55, 75, 126, 180, 410, ">3600"], target_value=750))
    head = res["page"]["headline"]["text"]
    assert one_sentence(head) and len(head.split()) <= 30
    assert "12.5 working hours" in head and "12" in head and "65 working minutes" in head
    assert head.startswith("Our enquiry") and "average" not in head
    assert validate_page(res["page"], target_name="Falcons GT Motors")["verdict"] == "accept"
    bad = validate_page(
        {
            "headline": {"text": "Falcons GT replied late. Others were faster!"},
            "data_date": None,
            "cost_estimate": {"text": "You are 21x less likely to win the buyer."},
        }
    )
    assert {"RB-016", "RB-014", "RB-019", "RB-018", "RB-021"} <= set(bad["failed_rules"])


def test_review_rank_excludes_small_samples_and_labels_indicative() -> None:
    f = [
        {
            "company_id": f"c{i}",
            "finding_id": f"f{i}",
            "metric": "owner_response_rate",
            "value": v,
            "n": n,
            "kind": "measured",
            "rankable": n >= 20,
            "observed_at": DATE,
        }
        for i, (v, n) in enumerate([(80, 120), (55, 40), (10, 30), (62, 210), (45, 22), (90, 12), (20, 50)])
    ]
    f.append(
        {
            "company_id": "t",
            "finding_id": "ft",
            "metric": "owner_response_rate",
            "value": 34,
            "n": 64,
            "kind": "measured",
            "rankable": True,
            "observed_at": DATE,
        }
    )
    res = page_for(f)
    assert res["excluded_from_rank"] == ["c5"] and res["n"] == 7
    assert res["label"] == "indicative" and res["rate_text"] == "34% (22 of 64)"
    assert res["rank_display"]["text"] == "4 of the other 6 dealers answered a larger share of their reviews"


def _visible_numbers(html: str) -> list[float]:
    body = re.sub(
        r"<style.*?</style>|<svg.*?</svg>|<title>.*?</title>|<ul class=\"evidence\">.*?</ul>",
        " ",
        html,
        flags=re.S,
    )
    text = html_lib.unescape(re.sub(r"<[^>]+>", " ", body))
    text = re.sub(
        r"\b\d{1,2} [A-Z][a-z]{2} \d{4}\b|\b\d{1,2}:\d{2}\b|\bv\d+\b|\b(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun) "
        r"\d{1,2} [A-Z][a-z]{2}\b",
        " ",
        text,
    )
    return [n.value for n in extract_numbers(text)]


def test_html_has_data_date_and_no_unmeasured_numbers() -> None:
    f = lat(
        [4, 9, 15, 22, 38, 55, 75, 126, 180, 410, ">3600"],
        target_value=750,
        behaviours=[True, True, True, False, False, True, False, False, True, False, False, False],
    )
    res = page_for(f)
    page = res["page"]
    html = render_page(page)
    assert "Data as of 6 Nov 2026" in html and page["footer"] in html.replace("&#39;", "'")
    traced = {round(float(i["value"]), 4) for i in page["numbers"]}
    for v in _visible_numbers(html):
        assert round(v, 4) in traced, v
    assert "<script" not in html and "http" not in html.split("</style>")[0]  # self-contained
    assert 'dir="auto"' in html


def test_html_escapes_names_and_is_rtl_safe() -> None:
    f = lat([4, 9, 15, 22, 38], target_value=750)
    inp = BuildInput(
        findings=f, names={"t": "معرض <b>الصقر</b>"}, industry="used_car_dealers", cfg=CFG, data_date=DATE
    )
    html = render_page(build_page(inp, "t")["page"])
    assert "<b>الصقر</b>" not in html and "&lt;b&gt;" in html
    assert "معرض" in html


@pytest.mark.parametrize("n,mode", [(4, "none"), (5, "count"), (9, "count"), (10, "ordinal")])
def test_rank_mode_boundaries(n: int, mode: str) -> None:
    res = page_for(lat(list(range(1, n)), target_value=n))
    assert res["rank_display"]["mode"] == mode


def _site(metric: str, text: str, fid: str) -> dict:
    return {
        "company_id": "t",
        "finding_id": fid,
        "metric": metric,
        "value": 0,
        "kind": "measured",
        "method": "website_check",
        "observed_at": DATE,
        "source_url": "https://falcons.example/",
        "text": text,
        "rankable": False,
        "comparable": False,
        "evidence": [{"type": "page_snapshot", "ref": "blob-1", "sha256": "x"}],
    }


def test_website_only_page_when_no_comparable_measured_result() -> None:
    """Owner, 13 Nov 2026: no review data and no mystery-shop yet -> a labelled website-only page, no rank."""
    from paralax.agents.report_builder.acceptance import entry_reason
    from paralax.agents.report_builder.pages import validate_page

    findings = [
        _site("phone_shown", "Our check of falcons.example on 9 Nov 2026 found a phone number on /.", "f2"),
        _site(
            "whatsapp_click_to_chat",
            "Our check of falcons.example on 9 Nov 2026 did not find a WhatsApp click-to-chat link on the "
            "pages checked (/, /contact).",
            "f1",
        ),
    ]
    res = page_for(findings)
    assert res["status"] == "website_only" and res["page"]["website_only"] is True
    page = res["page"]
    assert page["headline"]["finding_id"] == "f1"  # WhatsApp first: it is what the offer is about
    assert page["where_you_rank"]["mode"] == "none" and "No rank yet" in page["where_you_rank"]["text"]
    assert validate_page(page, target_name="Falcons GT Motors")["verdict"] == "accept"
    assert (
        entry_reason(
            rank=None,
            rank_mode="none",
            rank_text=res["rank_display"]["text"],
            headline=page["headline"]["text"],
        )
        is None
    )
    html = render_page(page)
    assert "website check only" in html and "WhatsApp click-to-chat" in html


def test_no_website_check_still_blocks() -> None:
    res = page_for([])
    assert res["status"] == "blocked" and res["page"] is None


def _presence(metric: str, present: bool, fid: str) -> dict:
    return {**_site(metric, "raw finding text", fid), "value": "present" if present else "absent"}


def test_website_only_headline_is_a_readable_sentence_about_what_was_found() -> None:
    absent = page_for(
        [
            _presence("whatsapp_click_to_chat", False, "f1"),
            _presence("live_chat_widget", False, "f2"),
            _presence("online_booking", False, "f3"),
            _presence("phone_shown", True, "f4"),
        ]
    )
    text = absent["page"]["headline"]["text"]
    assert text == (
        "Our check of Falcons GT Motors' website on 6 Nov 2026 found no WhatsApp click-to-chat link, "
        "live-chat widget or online booking option."
    )
    assert "raw finding text" not in text and one_sentence(text)
    assert validate_page(absent["page"], target_name="Falcons GT Motors")["verdict"] == "accept"
    assert absent["page"]["headline"]["finding_id"] == "f1"  # still traced to a stored finding

    present = page_for([_presence("phone_shown", True, "f4"), _presence("contact_form", True, "f5")])
    assert "found a contact form and a phone number" in present["page"]["headline"]["text"]


def test_peer_progress_says_what_the_next_rank_step_needs() -> None:
    from paralax.agents.report_builder.pages import peer_progress

    assert peer_progress(3, CFG) == {
        "n": 3,
        "stage": "none",
        "more_needed": 2,
        "text": "3 comparable peers: no rank yet; 2 more are needed before any is shown.",
    }
    assert peer_progress(5, CFG)["stage"] == "count" and peer_progress(5, CFG)["more_needed"] == 5
    assert peer_progress(9, CFG)["more_needed"] == 1
    assert peer_progress(10, CFG) == {
        "n": 10,
        "stage": "ranked",
        "more_needed": 0,
        "text": "10 comparable peers: a full rank is shown.",
    }


# ----------------------------------------------------------------- credibility fixes (20 Nov 2026)


def test_chart_title_compares_with_the_other_peers() -> None:
    # 3 of the other 5 replied faster: the target came after most of them, not "ahead of most"
    def title(values: list) -> str:
        return page_for(lat(values, target_value=600))["page"]["chart"]["title"]

    assert "after most" in title([4, 9, 15, 900, 1000])
    assert "ahead of most" in title([4, 900, 1000, 1100, 1200])


def test_method_note_names_the_script_and_the_date() -> None:
    page = page_for(lat([4, 9, 15, 22, 38, 55, 75, 126, 180, 410], target_value=750))["page"]
    note = page["how_we_measured"]
    assert "script s v1" in note and "6 Nov 2026" in note and "not recorded" in note
    assert len(note.splitlines()) == 2  # RB-025: two lines


def test_chart_points_and_thresholds_carry_their_own_origin() -> None:
    page = page_for(lat([4, 9, 15, 22, 38, 55, 75, 126, 180, 410], target_value=750))["page"]
    chart = [n for n in page["numbers"] if n.get("where") == "chart"]
    assert {n["ref"] for n in chart} >= {"ft", "f0"} and all(n["origin"] == "finding_id" for n in chart)
    assert all(p["finding_id"] for p in page["chart"]["points"])
    small = page_for(lat([4, 9], target_value=750))["page"]
    need = [n for n in small["numbers"] if n["origin"] == "context_source"]
    assert [n["text"] for n in need] == ["5"]  # the RB-010 minimum is a rule, not a finding


def test_best_peers_says_so_when_no_behaviour_was_recorded() -> None:
    page = page_for(lat([4, 9, 15, 22, 38, 55, 75, 126, 180, 410], target_value=750))["page"]
    text = page["best_peers"]["text"]
    assert "did not record" in text and "20 points" not in text  # no comparison was possible


def test_method_note_takes_the_role_from_a_rental_script() -> None:
    f = lat([4, 9, 15, 22, 38, 55, 75, 126, 180, 410], target_value=750)
    for x in f:
        x["script"] = "broker_rent_en v1"  # archetype code still A1 ("cash buyer")
    assert "as a tenant" in page_for(f)["page"]["how_we_measured"]
