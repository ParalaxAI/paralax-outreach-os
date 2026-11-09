"""Live path end to end on fakes: an approved dealer's published numbers become VERIFIED company-level
WhatsApp contacts with source, collected_at, publicly_listed and the verification detail; the pipeline runs
the Contact Finder after Gate 2 and before the Copywriter; hard bounces and the paid-vendor step."""

from __future__ import annotations

from sqlalchemy import select

from paralax.adapters.impl.contact_vendor_fake import FakeContactVendor
from paralax.agents.contact_finder.acceptance import check_contact_handover, contact_handover_failures
from paralax.agents.contact_finder.kpis import primary_verified_share, verified_by
from paralax.agents.contact_finder.persist import persist, record_hard_bounce
from paralax.db.models import ContactPoint, Event, HandoverCheck, Job, Policy
from tests.agents.contact_finder import world


def _cps(session, person_id: str) -> dict[tuple[str, str], ContactPoint]:  # noqa: ANN001
    rows = session.scalars(select(ContactPoint).where(ContactPoint.person_id == person_id))
    return {(c.channel, c.value_normalized): c for c in rows}


def test_company_numbers_become_verified_whatsapp_contacts(session, clock) -> None:
    w = world.build(session)
    adapters = world.fakes(
        clock, wa={world.WA_SITE: {"result": "found", "name": "Dune Line Motors", "is_business": True}}
    )
    res = world.run(session, clock, w, adapters)
    out = res.output
    assert out["decision"] == "found"
    recs = {r["value_normalized"]: r for r in out["contact_points"].values() if r["value_normalized"]}
    site, listed = recs[world.WA_SITE], recs[world.MOBILE_LISTED]
    assert (site["channel"], site["verification"], site["confidence"]) == ("whatsapp", "verified", 0.9)
    assert (listed["channel"], listed["verification"], listed["confidence"]) == ("whatsapp", "verified", 0.75)
    assert recs[world.LANDLINE]["reason"] == "switchboard" and recs[world.LANDLINE]["channel"] == "phone"
    assert recs[world.ROLE_EMAIL]["verification"] == "verified"  # role address: company contact only (A5)
    assert adapters["whatsapp_check"].calls == [world.WA_SITE, world.MOBILE_LISTED]  # never the landline

    ret = persist(session, res, campaign_id=w["campaign"].id, clock=clock)
    assert ret["created"] == 1 and ret["verified"] == 3  # the listed mobile gets its own WhatsApp row
    cps = _cps(session, w["person"].id)
    wa = cps[("whatsapp", world.WA_SITE)]
    assert wa.verification == "verified" and wa.verifier == "fake_wa" and wa.verified_at is not None
    assert wa.source.endswith("/contact") and wa.collected_at is not None and wa.publicly_listed
    assert set(wa.details) <= {
        "reason",
        "confidence",
        "activity",
        "made_public_by_subject",
        "verifier_status_fields",
    }
    assert wa.details["confidence"] == 0.9 and wa.details["made_public_by_subject"] is True
    new = cps[("whatsapp", world.MOBILE_LISTED)]
    assert new.source == world.PLACES and new.publicly_listed and new.verification == "verified"
    assert cps[("phone", world.LANDLINE)].verification == "unverified"
    assert contact_handover_failures(session, wa.id) == []
    assert check_contact_handover(session, wa.id, clock=clock) is True
    assert session.scalars(select(HandoverCheck)).one().passed

    # idempotent: a second run reuses the verification (no new lookups) and writes nothing new
    res2 = world.run(session, clock, w, adapters)
    again = persist(session, res2, campaign_id=w["campaign"].id, clock=clock)
    assert again["created"] == 0 and adapters["whatsapp_check"].calls == [world.WA_SITE, world.MOBILE_LISTED]
    assert primary_verified_share(session, w["campaign"].id)["share"] == 1.0
    assert verified_by(session, w["campaign"].id)["by_channel"]["whatsapp"] == 2


def test_not_on_whatsapp_and_lookup_errors_fail_closed(session, clock) -> None:
    w = world.build(session)
    adapters = world.fakes(
        clock, wa={world.WA_SITE: {"result": "not_found"}, world.MOBILE_LISTED: {"result": "error"}}
    )
    out = world.run(session, clock, w, adapters).output
    recs = {r["value_normalized"]: r for r in out["contact_points"].values()}
    assert (recs[world.WA_SITE]["verification"], recs[world.WA_SITE]["reason"]) == (
        "failed",
        "not_on_whatsapp",
    )
    assert (recs[world.MOBILE_LISTED]["verification"], recs[world.MOBILE_LISTED]["reason"]) == (
        "risky",
        "wa_lookup_error",
    )
    assert not any(
        r["channel"] == "whatsapp" for r in out["contact_points"].values() if r["id"] in out["handed_over"]
    )


def test_only_the_approved_target_list_is_worked(session, clock) -> None:
    w = world.build(session, approved=False)
    adapters = world.fakes(clock)
    out = world.run(session, clock, w, adapters).output
    assert out["decision"] == "not_on_approved_target_list" and adapters["whatsapp_check"].calls == []


def test_deferred_check_is_requeued_by_the_pipeline_hook(session, clock) -> None:
    from paralax.orchestrator.pipeline import _after_contact_finder
    from paralax.orchestrator.whatsapp_checks import WhatsAppCheckDeferred

    w = world.build(session)
    adapters = world.fakes(clock)
    retry = clock.now().replace(minute=5)

    class Waiting:
        name = "waha"

        def check(self, number, *, account=None):  # noqa: ANN001, ANN201
            raise WhatsAppCheckDeferred("cap_reached", retry)

    adapters["whatsapp_check"] = Waiting()
    res = world.run(session, clock, w, adapters)
    assert {r["reason"] for r in res.output["contact_points"].values() if r["channel"] == "whatsapp"} == {
        "wa_check_deferred:cap_reached"
    }

    class J:
        pass

    jctx, job = J(), J()
    jctx.session, jctx.clock = session, clock
    job.campaign_id, job.payload = w["campaign"].id, {"input": {"campaign_company_id": w["cc"].id}}
    hook = _after_contact_finder(jctx, job, res, {})
    assert hook["follow_up"] == ["whatsapp_check_deferred"]
    follow = session.scalars(select(Job).where(Job.kind == "agent.contact_finder")).one()
    assert follow.run_after.replace(tzinfo=retry.tzinfo) == retry


def test_paid_vendor_step_needs_a_budget_and_never_repeats(session, clock) -> None:
    w = world.build(session)
    session.query(ContactPoint).delete()  # no free sources at all
    w["company"].phones = []
    vendor = FakeContactVendor(
        {"dunelinemotors.example": [{"channel": "whatsapp", "value": "+971505550000"}]}, clock=clock
    )
    adapters = {**world.fakes(clock), "contact_vendor": vendor}
    out = world.run(session, clock, w, adapters).output
    assert vendor.calls == [] and any(x.get("reason") == "no_approved_budget" for x in out["run_log"])

    session.add(Policy(default_key="credits.approved_budget_usd", value=5.0, campaign_id=w["campaign"].id))
    session.flush()
    res = world.run(session, clock, w, adapters)
    assert vendor.calls == [("dunelinemotors.example", "basic")]
    rec = next(r for r in res.output["contact_points"].values() if r["value_normalized"] == "+971505550000")
    assert rec["verification"] == "verified" and rec["source"].startswith("vendor:fake_vendor:")
    assert rec["made_public_by_subject"] is False
    persist(session, res, campaign_id=w["campaign"].id, clock=clock)
    assert session.scalars(select(Event).where(Event.type == "contact_finder.vendor_reveal")).one()
    world.run(session, clock, w, adapters)
    assert len(vendor.calls) == 1  # the same reveal is never bought twice (CF-037)


def test_hard_bounce_fails_counts_and_requeues(session, clock) -> None:
    w = world.build(session)
    cp = session.scalars(select(ContactPoint).where(ContactPoint.channel == "email")).one()
    cp.verification = "verified"
    record_hard_bounce(session, cp, clock=clock, smtp="550 5.1.1")
    assert cp.verification == "failed" and cp.details["reason"] == "hard_bounce"
    assert session.scalars(select(Event).where(Event.type == "contact_finder.hard_bounce")).one()
    job = session.scalars(select(Job).where(Job.kind == "agent.contact_finder")).one()
    assert job.payload["input"] == {"campaign_company_id": w["cc"].id}


def test_pipeline_runs_contact_finder_before_drafting(session, clock) -> None:
    from paralax.orchestrator import pipeline

    w = world.build(session)

    class J:
        pass

    jctx, job = J(), J()
    jctx.session, jctx.clock, jctx.settings = session, clock, None
    job.id, job.payload = "j1", {"campaign_id": w["campaign"].id, "approval_id": "ap1"}
    assert pipeline.find_contacts(jctx, job) == {"contact_finder_jobs": 1}
    kinds = sorted(j.kind for j in session.scalars(select(Job)))
    assert kinds == ["agent.contact_finder", "pipeline.contacts_check"]
    assert pipeline.contacts_check(jctx, job) == {"waiting_for_contact_finder": 1}
    for j in session.scalars(select(Job).where(Job.kind == "agent.contact_finder")):
        j.status = "done"
    session.flush()
    assert pipeline.contacts_check(jctx, job) == {"next": "pipeline.draft_first_touches"}
    assert session.scalars(select(Job).where(Job.kind == "pipeline.draft_first_touches")).one()

    # a WhatsApp first-touch batch drafts only leads with a verified WhatsApp contact
    job.payload = {"campaign_id": w["campaign"].id, "channel": "whatsapp"}
    w["cc"].in_approved_target_list = True
    assert pipeline.draft_first_touches(jctx, job)["copywriter_jobs"] == 0
    session.scalars(
        select(ContactPoint).where(ContactPoint.channel == "whatsapp")
    ).one().verification = "verified"
    session.flush()
    assert pipeline.draft_first_touches(jctx, job)["copywriter_jobs"] == 1
