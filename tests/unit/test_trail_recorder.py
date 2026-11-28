"""Agent trail, task 3: the recorder and the adapter wrapper."""

from __future__ import annotations

from pydantic import BaseModel

from paralax.agents.ai_reasons import reasons_for, reply_text
from paralax.services import trail
from paralax.services.trail import TrailAdapters, TrailRecorder


class _LinkedIn:
    def read_profile(self, url: str) -> dict:
        return {"name": "x"}


class _Checker:
    def check(self, number_e164: str) -> bool:
        return True


def test_because_nests_and_off_records_nothing(clock) -> None:
    rec = TrailRecorder(agent="a", clock=clock)
    with rec.because(trail.rule("A-1")):
        with rec.because(trail.setting("k", 1)):
            rec.step("read", "u")
        rec.step("read", "v")
    assert [[c.ref for c in s.causes] for s in rec.steps] == [["A-1", "k"], ["A-1"]]
    off = TrailRecorder.off()
    off.step("read", "u")
    off.output("score", "x", intent="i")
    assert off.steps == [] and off.outputs == []


def test_people_and_numbers_are_masked_and_isinstance_still_works(clock) -> None:
    rec = TrailRecorder(agent="a", clock=clock)
    li, wa = _LinkedIn(), _Checker()
    ad = TrailAdapters({"linkedin_profile": li, "whatsapp_check": wa}, rec)
    ad["linkedin_profile"].read_profile("https://linkedin.com/in/jane-doe")
    ad["whatsapp_check"].check("+971501234567")
    assert isinstance(ad["linkedin_profile"], _LinkedIn)
    assert rec.steps[0].target == "a LinkedIn profile"
    assert "1234567" not in rec.steps[1].target and rec.steps[1].target.endswith("(…567)")


class _Fit(BaseModel):
    class Item(BaseModel):
        criterion: str
        why: str

    items: list[Item]


def test_ai_reasons_are_verbatim_parts_of_the_reply() -> None:
    reply = _Fit(items=[_Fit.Item(criterion="size", why='lists "40" cars'), _Fit.Item(criterion="x", why="")])
    assert reasons_for("qualifier.judge_fit", reply) == ['lists "40" cars']
    assert 'lists "40" cars' in reply_text(reply)
    assert reasons_for("copywriter.write", reply) == []  # not a reason-bearing task (cost decision)
