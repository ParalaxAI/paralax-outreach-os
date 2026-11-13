"""Lead finding in waves (owner, 13 Nov 2026: "each one of them should keep working"): with a wave size and a
total on the campaign, the Market Mapper maps the NEXT companies as soon as a wave's research is done, never
the same company twice, and stops at the total. While testing mode is on and the campaign's switch is on, each
wave's target list approves itself; every target list holds only that wave's new companies, and contacts are
searched only for them."""

from __future__ import annotations

from sqlalchemy import select

import paralax.training  # noqa: F401  (real modules first)
from paralax.core.clock import FrozenClock
from paralax.db.models import Approval, Campaign, CampaignCompany, Event, Job
from paralax.services.campaign_options import set_auto_target_list, set_map_cap, set_map_total
from tests.e2e.test_whatsapp_campaign import (  # noqa: F401  (the fixture is used by name)
    _drain,
    _failed,
    _start,
    _worker,
    demo_day2,
    fakes,
)


def _waves(factory, clock, admin_id: str, cid: str, *, size: int, total: int, auto: bool) -> None:
    with factory() as s:
        camp = s.get(Campaign, cid)
        set_map_cap(s, camp, size, user_id=admin_id, clock=clock)
        set_map_total(s, camp, total, user_id=admin_id, clock=clock)
        set_auto_target_list(s, camp, auto, user_id=admin_id, clock=clock)
        s.commit()


def test_waves_map_new_companies_until_the_total_and_targets_approve_themselves_in_testing(
    factory,
    fakes,  # noqa: F811
) -> None:
    clock = FrozenClock(demo_day2.START)
    admin_id, cid = _start(factory, clock, held=True)
    _waves(factory, clock, admin_id, cid, size=2, total=4, auto=True)
    worker = _worker(factory, clock)
    _drain(factory, clock, worker)
    assert _failed(factory) == []
    with factory() as s:
        ccs = s.scalars(select(CampaignCompany).where(CampaignCompany.campaign_id == cid)).all()
        assert len(ccs) == 4 and len({cc.company_id for cc in ccs}) == 4  # the total, no company twice
        mapped = s.scalars(
            select(Job).where(Job.kind == "agent.market_mapper", Job.status == "succeeded")
        ).all()
        assert len(mapped) == 2  # two waves of 2, then the total stopped it
        lists = s.scalars(select(Approval).where(Approval.kind == "target_list")).all()
        assert lists and all(a.status == "approved" for a in lists)
        seen: set[str] = set()
        for a in lists:  # each list holds only its own wave's new companies
            mine = {c["campaign_company_id"] for c in (a.snapshot or {}).get("companies", [])}
            assert mine and not (mine & seen)
            seen |= mine
        auto = s.scalars(select(Event).where(Event.type == "target_list.auto_approved")).all()
        assert len(auto) == len(lists)
        assert all("Approved automatically" in (a.notes or "") for a in lists)
        # people and contacts were searched once per company, not again for every later wave
        for kind in ("agent.buyer_mapper", "agent.contact_finder"):
            ids = [
                j.payload["input"]["campaign_company_id"]
                for j in s.scalars(select(Job).where(Job.kind == kind))
            ]
            assert len(ids) == len(set(ids)), kind


def test_without_the_switch_each_wave_waits_for_a_person(factory, fakes) -> None:  # noqa: F811
    clock = FrozenClock(demo_day2.START)
    admin_id, cid = _start(factory, clock, held=True)
    _waves(factory, clock, admin_id, cid, size=2, total=4, auto=False)
    _drain(factory, clock, _worker(factory, clock))
    with factory() as s:
        lists = s.scalars(select(Approval).where(Approval.kind == "target_list")).all()
        assert lists and all(a.status == "pending" for a in lists)
        assert not s.scalars(select(Event).where(Event.type == "target_list.auto_approved")).all()


def test_live_campaigns_never_auto_approve(factory, fakes) -> None:  # noqa: F811
    clock = FrozenClock(demo_day2.START)
    admin_id, cid = _start(factory, clock, held=False)  # live: no go-live hold
    _waves(factory, clock, admin_id, cid, size=2, total=4, auto=True)
    _drain(factory, clock, _worker(factory, clock))
    with factory() as s:
        lists = s.scalars(select(Approval).where(Approval.kind == "target_list")).all()
        assert lists and all(a.status == "pending" for a in lists)
