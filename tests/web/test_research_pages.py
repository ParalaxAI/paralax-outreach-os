"""Research, pipeline and agents pages, and demo mode in the health strip."""

from __future__ import annotations

import html
import re
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

# The real Report Builder (peer sets) must be imported before the web fakes replace paralax.domain.evidence
# in sys.modules; the research page then finds it already loaded.
import paralax.agents.report_builder.agent  # noqa: F401
from paralax.agents.knowledge import AGENTS_ROOT
from paralax.core.config import Settings
from paralax.db.models import (
    Campaign,
    CampaignCompany,
    Company,
    EvalRun,
    Evidence,
    Finding,
    Heartbeat,
    Industry,
    Job,
    Lead,
    Message,
    Person,
    Report,
    Suppression,
)
from paralax.services import agent_catalog
from paralax.services import research_views as rv
from paralax.storage.blobs import BlobStore
from paralax.web.app import create_app
from paralax.web.render import is_demo
from tests.web.helpers import ADMIN_PW, login

UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
DEALERS = ["Al Noor Motors", "Desert Drive Cars", "Gulf Wheels Auto", "Oasis Auto Trading", "Marina Motors"]
RATES = [25.0, 35.0, 21.0, 33.0, 52.0]


def _settings(tmp_path: Path, **kw) -> Settings:  # type: ignore[no-untyped-def]
    return Settings(
        paralax_env="test",
        secret_key="test-secret-key-not-for-prod",  # noqa: S106
        heartbeat_stale_seconds=120,
        blob_dir=str(tmp_path / "blobs"),
        **kw,
    )


def _client(factory, clock, tmp_path, users, **kw):  # type: ignore[no-untyped-def]
    app = create_app(factory=factory, settings=_settings(tmp_path, **kw), clock=clock)
    client = TestClient(app)
    assert login(client, "admin@paralax.test", ADMIN_PW).status_code == 303
    return client


@pytest.fixture
def rclient(factory, clock, tmp_path, users, fakes):  # type: ignore[no-untyped-def]
    with _client(factory, clock, tmp_path, users) as c:
        yield c


def _visible_text(page: str) -> str:
    """Page text a person sees: no tags/attributes, no <details> bodies, no <style>/<script>."""
    page = re.sub(r"<details.*?</details>", " ", page, flags=re.S)
    page = re.sub(r"<(style|script)\b.*?</\1>", " ", page, flags=re.S)
    return html.unescape(re.sub(r"<[^>]+>", " ", page))


def build_world(factory, clock, tmp_path) -> dict:  # type: ignore[no-untyped-def]
    """One campaign: 20 listings -> 7 companies (6 scored, 1 excluded), 5 researched, 2 reported, 4 leads,
    6 outbound messages (1 draft, 1 in sample, 1 approved, 2 sent, 1 delivered), 2 replies, 1 opt-out."""
    store = BlobStore(tmp_path / "blobs")
    now = clock.now()
    with factory() as s:
        camp = Campaign(name="Dubai dealers (test)", status="active")
        s.add(camp)
        s.flush()
        ind = Industry(campaign_id=camp.id, name="used_car_dealers")
        s.add(ind)
        s.flush()
        s.add(
            Job(
                kind="agent.market_mapper",
                idempotency_key=f"agent.market_mapper:{camp.id}",
                run_after=now,
                status="succeeded",
                campaign_id=camp.id,
                finished_at=now,
                result={"mode": "live", "output": {"stats": {"listings": 20, "companies": 7, "rejected": 0}}},
            )
        )
        ccs = []
        for i, name in enumerate([*DEALERS, "Small Lot Cars", "Closed Garage"]):
            comp = Company(name=name, country="AE", city="Dubai", website=f"https://d{i}.example/")
            s.add(comp)
            s.flush()
            excluded = name == "Closed Garage"
            cc = CampaignCompany(
                campaign_id=camp.id,
                company_id=comp.id,
                industry_id=ind.id,
                priority=None if excluded else (1 if i == 0 else (3 if name == "Small Lot Cars" else 2)),
                status="excluded" if excluded else "qualified",
                scores={"excluded": {"reason": "closed"}}
                if excluded
                else {
                    "size": {
                        "value": 2,
                        "evidence": ["X1"],
                        "finding_ids": [],
                        "how_judged": "X1 vs thresholds",
                    },
                    "hard_intent": {
                        "value": 3 if i == 0 else 0,
                        "evidence": [],
                        "finding_ids": [],
                        "how_judged": "",
                    },
                    "soft_intent": {
                        "value": 2,
                        "evidence": [],
                        "finding_ids": [],
                        "how_judged": "model dependence",
                    },
                    "derived": {"big": True, "hard": i == 0, "soft": True},
                    "rank": 1,
                },
            )
            s.add(cc)
            s.flush()
            ccs.append((cc, comp))
        # Proxy Researcher findings: one comparable owner-response rate for each of the 5 dealers.
        for (cc, comp), rate in zip(ccs[:5], RATES, strict=True):
            f = Finding(
                campaign_id=camp.id,
                company_id=comp.id,
                kind="measured",
                method="google_reviews",
                metric_key="owner_response_rate",
                value_num=rate,
                unit="percent",
                text=f"The owner replied publicly to {rate:g}% of {comp.name}'s Google reviews.",
                observed_at=now,
                source_url="https://maps.google.com/?cid=x",
                captured_by="proxy_researcher",
                extra={"comparable": True, "rankable": True, "campaign_company_id": cc.id},
            )
            s.add(f)
            s.flush()
            key, sha = store.put('{"reviews": 28}', "reviews")
            s.add(Evidence(finding_id=f.id, type="review", blob_key=key, sha256=sha, captured_at=now))
        # A qualifier finding with a javascript: URL must never become a link.
        s.add(
            Finding(
                campaign_id=camp.id,
                company_id=ccs[0][1].id,
                kind="public_fact",
                method="website_check",
                metric_key="qualifier.branch_count",
                value_num=3,
                unit="branch_count",
                text="We run 3 branches.",
                observed_at=now,
                source_url="javascript:alert(1)",
                captured_by="qualifier",
            )
        )
        reports = []
        for cc, comp in ccs[:2]:
            r = Report(
                campaign_company_id=cc.id,
                version=1,
                data_as_of=now,
                peers=5,
                headline=f"In our count of {comp.name}' Google reviews, the owner answered some.",
                body_html="<html><body><script>alert(1)</script><p>REPORT BODY</p></body></html>",
            )
            s.add(r)
            s.flush()
            reports.append(r.id)
        leads = []
        for cc, comp in ccs[:4]:
            p = Person(company_id=comp.id, full_name=f"Contact {comp.name}", is_company_contact=True)
            s.add(p)
            s.flush()
            lead = Lead(campaign_id=camp.id, person_id=p.id, campaign_company_id=cc.id)
            s.add(lead)
            s.flush()
            leads.append(lead)
        for lead, status in zip(
            [leads[0], leads[1], leads[2], leads[3], leads[0], leads[1]],
            ["draft", "in_sample", "approved", "sent", "sent", "delivered"],
            strict=True,
        ):
            s.add(Message(lead_id=lead.id, channel="email", direction="out", status=status))
        replies = []
        for lead, body in ((leads[0], "How much?"), (leads[1], "STOP")):
            m = Message(lead_id=lead.id, channel="email", direction="in", status="delivered", body=body)
            s.add(m)
            s.flush()
            replies.append(m.id)
        for t in ("email", "person"):  # one opt-out suppresses several values: still ONE lead
            s.add(
                Suppression(type=t, value_hash=f"{t}-hash", reason="opt_out", source=f"inbound:{replies[1]}")
            )
        s.add(Suppression(type="domain", value_hash="manual-hash", reason="manual", source="dashboard"))
        s.commit()
        return {
            "campaign_id": camp.id,
            "ccs": [cc.id for cc, _ in ccs],
            "reports": reports,
        }


# ------------------------------------------------------------------------------------------ pipeline


def test_pipeline_counts_on_small_world(rclient, factory, clock, tmp_path) -> None:
    w = build_world(factory, clock, tmp_path)
    with factory() as s:
        steps = {st.key: st for st in rv.pipeline(s, s.get(Campaign, w["campaign_id"]))}
    counts = {k: st.count for k, st in steps.items()}
    assert counts == {
        "found": 20,
        "merged": 7,
        "scored": 6,
        "researched": 5,
        "reported": 2,
        "written": 6,
        "approved": 4,
        "sent": 3,
        "replied": 2,
        "stop": 1,
    }
    assert steps["scored"].detail == "P1: 1 · P2: 4 · P3: 1 · excluded: 1"
    assert "2 still waiting" in steps["approved"].note

    page = rclient.get(f"/campaigns/{w['campaign_id']}/pipeline")
    assert page.status_code == 200
    assert f'href="/campaigns/{w["campaign_id"]}/research?step=reported">2</a>' in page.text
    assert ">20</span>" in page.text  # found: no page behind it, so not a link
    overview = rclient.get("/pipeline")
    assert overview.status_code == 200 and "Dubai dealers (test)" in overview.text


def test_pipeline_step_without_data_shows_dash(rclient, factory) -> None:
    with factory() as s:
        camp = Campaign(name="Empty campaign")
        s.add(camp)
        s.commit()
        cid = camp.id
    page = rclient.get(f"/campaigns/{cid}/pipeline").text
    assert 'class="step-count none"' in page and "Not recorded" in page


# ------------------------------------------------------------------------------------------ research


def test_research_index_lists_companies_with_priority_and_reports(rclient, factory, clock, tmp_path) -> None:
    w = build_world(factory, clock, tmp_path)
    hub = rclient.get("/research")
    assert hub.status_code == 200 and "Dubai dealers (test)" in hub.text

    page = rclient.get(f"/campaigns/{w['campaign_id']}/research")
    assert page.status_code == 200
    text = _visible_text(page.text)
    for name in [*DEALERS, "Small Lot Cars", "Closed Garage"]:
        assert name in text
    assert "P1" in text and "excluded" in text
    assert not UUID.search(text)

    reported = _visible_text(rclient.get(f"/campaigns/{w['campaign_id']}/research?step=reported").text)
    assert "Al Noor Motors" in reported and "Desert Drive Cars" in reported
    assert "Gulf Wheels Auto" not in reported
    assert rclient.get("/campaigns/nope/research").status_code == 404


def test_company_page_shows_findings_scores_report_and_peers(rclient, factory, clock, tmp_path) -> None:
    w = build_world(factory, clock, tmp_path)
    cid, cc_id = w["campaign_id"], w["ccs"][0]
    page = rclient.get(f"/campaigns/{cid}/research/{cc_id}")
    assert page.status_code == 200
    text = _visible_text(page.text)
    assert "Priority 1" in text and "Hard intent" in text
    assert "The owner replied publicly to 25% of Al Noor Motors" in text
    assert f'src="/reports/{w["reports"][0]}/page"' in page.text and 'sandbox=""' in page.text
    # peers: the 5 dealers measured the same way, best first (higher is better), this company marked
    assert "Share of Google reviews answered by the owner" in text
    order = [text.index(n) for n in ("Marina Motors", "Desert Drive Cars", "Oasis Auto Trading")]
    assert order == sorted(order)
    assert "(this company)" in text
    # a javascript: source URL is never a link
    assert "javascript:" not in page.text
    assert not UUID.search(text)
    # another campaign's company id -> 404
    assert rclient.get(f"/campaigns/{cid}/research/nope").status_code == 404

    with factory() as s:
        peers = rv.peer_view(s, s.get(CampaignCompany, cc_id))
    assert peers.metric == "owner_response_rate" and len(peers.rows) == 5
    assert [p.is_self for p in peers.rows].count(True) == 1


def test_report_and_evidence_are_served_sandboxed(rclient, factory, clock, tmp_path) -> None:
    w = build_world(factory, clock, tmp_path)
    r = rclient.get(f"/reports/{w['reports'][0]}/page")
    assert r.status_code == 200 and "REPORT BODY" in r.text
    csp = r.headers["content-security-policy"]
    assert csp.startswith("sandbox") and "default-src 'none'" in csp and "frame-ancestors 'self'" in csp
    assert r.headers["x-frame-options"] == "SAMEORIGIN"
    assert rclient.get("/reports/nope/page").status_code == 404

    page = rclient.get(f"/campaigns/{w['campaign_id']}/research/{w['ccs'][0]}").text
    ev_id = re.search(r'href="/evidence/([0-9a-f-]{36})"', page).group(1)
    ev = rclient.get(f"/evidence/{ev_id}")
    assert ev.status_code == 200 and ev.headers["content-type"].startswith("text/plain")
    assert ev.headers["content-security-policy"].startswith("sandbox") and '"reviews": 28' in ev.text


def test_research_pages_need_login(client, factory, clock, tmp_path) -> None:
    w = build_world(factory, clock, tmp_path)
    for path in (
        "/research",
        "/pipeline",
        "/agents",
        f"/campaigns/{w['campaign_id']}/research",
        f"/reports/{w['reports'][0]}/page",
    ):
        r = client.get(path, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].startswith("/login")


# ------------------------------------------------------------------------------------------ agents


def test_agents_page_lists_agents_with_source_counts(rclient, factory, clock) -> None:
    with factory() as s:
        s.add(
            EvalRun(
                agent="qualifier",
                score=4.5,
                passed=True,
                run_at=clock.now(),
                results={"summary": {"cases": 10, "cases_passed": 9, "hard_pass_rate": 1.0}},
            )
        )
        s.commit()
    page = rclient.get("/agents")
    assert page.status_code == 200
    text = _visible_text(page.text)
    names = agent_catalog.agent_names()
    assert {"market_mapper", "qualifier", "copywriter", "buyer_mapper"} <= set(names)
    for name in names:
        assert agent_catalog.DISPLAY_NAMES.get(name, name) in text
        counts = agent_catalog.count_sources(
            agent_catalog.parse_sources((AGENTS_ROOT / name / "playbook" / "SOURCES.md").read_text("utf-8"))
        )
        assert counts["total"] > 0
        row = re.search(rf'href="/agents/{name}/playbook"(.*?)</tr>', page.text, re.S).group(1)
        cells = re.findall(r'<td class="num src-[a-z-]+">(\d+)</td>', row)
        assert [int(x) for x in cells] == [counts[s] for s in agent_catalog.STATUSES]
    assert "9/10 cases (90%)" in text
    assert "research only" in text and "built" in text

    pb = rclient.get("/agents/qualifier/playbook?file=SOURCES.md")
    assert pb.status_code == 200 and "<pre" in pb.text
    assert rclient.get("/agents/qualifier/playbook?file=../agent.py").status_code == 404
    assert rclient.get("/agents/nope/playbook").status_code == 404


def test_source_status_parsing_maps_labels_to_four_levels() -> None:
    md = "\n".join(
        [
            "# Sources",
            "## Internal",
            "**[S1] SOP.** *Status: primary.*",
            "**[S2] A paper.** *Status: verified (primary, partial: the abstract).*",
            "### [S3] A blog",
            "- Status: **secondary** (third-party blog; numbers unverified).",
            "**[S4] Gated report.** *Status: cited, not read.*",
            "**[S5] Index.** - Status: Abstract-verified.",
            "**[S6] Two statuses.** *Status: secondary* (x); **not verified** (y).",
            "**[S7] Underlying.** *Status: primary (the underlying report is not verified).*",
            "**[S8] Press.** *Status: verified (press source, read).*",
            "**[S9] No status at all.**",
            "## Not found",
            "- Status: primary  (not a source entry)",
        ]
    )
    got = {e.id: e.status for e in agent_catalog.parse_sources(md)}
    assert got == {
        "S1": "primary",
        "S2": "partial",
        "S3": "secondary",
        "S4": "not verified",
        "S5": "partial",
        "S6": "not verified",
        "S7": "primary",
        "S8": "secondary",
        "S9": "no status",
    }


def test_built_or_research_only_and_last_eval(tmp_path, factory, clock) -> None:
    for name, code in (
        ("alpha_agent", '@register_agent("alpha_agent")\nclass A: ...\n'),
        ("beta_agent", None),
    ):
        pb = tmp_path / name / "playbook"
        pb.mkdir(parents=True)
        (pb / "PLAYBOOK.md").write_text(f"# {name} playbook\n", encoding="utf-8")
        (pb / "CHANGELOG.md").write_text("## v1.2\n- x\n## v1.10\n- y\n", encoding="utf-8")
        (pb / "SOURCES.md").write_text("**[S1] x.** *Status: primary.*\n", encoding="utf-8")
        if code:
            (tmp_path / name / "agent.py").write_text(code, encoding="utf-8")
    (tmp_path / "no_playbook").mkdir()
    with factory() as s:
        s.add(EvalRun(agent="beta_agent", passed=False, run_at=clock.now(), results={"partial": True}))
        s.commit()
        cards = {c.name: c for c in agent_catalog.agent_cards(s, root=tmp_path)}
    assert set(cards) == {"alpha_agent", "beta_agent"}
    assert cards["alpha_agent"].built and not cards["beta_agent"].built
    assert cards["alpha_agent"].version == "v1.10" and cards["alpha_agent"].title == "alpha_agent playbook"
    assert cards["alpha_agent"].last_eval is None
    assert cards["beta_agent"].last_eval["passed"] is False and cards["beta_agent"].last_eval["partial"]


def test_agent_catalog_ignores_fake_qualification_runs(factory, clock) -> None:
    with factory() as s:
        s.add(EvalRun(agent="copywriter", passed=False, run_at=clock.now() - timedelta(days=1)))
        s.add(
            EvalRun(
                agent="copywriter",
                passed=True,
                run_at=clock.now(),
                results={"test_qualification": True, "note": "fakes only; not a real eval"},
            )
        )
        s.add(
            EvalRun(
                agent="qualifier", passed=True, run_at=clock.now(), results={"test_qualification": True})
        )
        s.commit()
        assert agent_catalog._last_eval(s, "copywriter")["passed"] is False
        assert agent_catalog._last_eval(s, "qualifier") is None


def test_agent_catalog_marks_historical_provider_outage_incomplete(factory, clock) -> None:
    with factory() as s:
        s.add(
            EvalRun(
                agent="qualifier",
                passed=False,
                run_at=clock.now(),
                results={
                    "summary": {"cases": 10, "cases_passed": 9},
                    "cases": [{"id": "c10", "errors": ["judge failed: LLMUnavailable: quota reached"]}],
                },
            )
        )
        s.commit()
        assert agent_catalog._last_eval(s, "qualifier")["incomplete"] is True


def test_agents_page_calls_provider_outage_incomplete(rclient, factory, clock) -> None:
    with factory() as s:
        s.add(
            EvalRun(
                agent="qualifier",
                passed=False,
                run_at=clock.now(),
                results={
                    "summary": {"cases": 10, "cases_passed": 9, "incomplete_cases": ["c10"]},
                    "cases": [{"id": "c10", "errors": ["judge failed: LLMUnavailable: quota reached"]}],
                },
            )
        )
        s.commit()
    page = rclient.get("/agents")
    assert page.status_code == 200
    row = re.search(r'href="/agents/qualifier/playbook"(.*?)</tr>', page.text, re.S).group(1)
    assert ">incomplete</span>" in row
    assert "model or judge unavailable; this run cannot qualify the agent" in row


# ------------------------------------------------------------------------------------------ demo mode


def _stale_heartbeat(factory, clock) -> None:  # type: ignore[no-untyped-def]
    with factory() as s:
        s.add(
            Heartbeat(
                process="worker:demo-laptop:1",
                role="worker",
                version="0.1.0+demo",
                started_at=clock.now() - timedelta(hours=3),
                last_beat_at=clock.now() - timedelta(hours=3),
            )
        )
        s.commit()


def test_demo_mode_hides_stale(factory, clock, tmp_path, users, fakes) -> None:
    _stale_heartbeat(factory, clock)
    with _client(factory, clock, tmp_path, users, demo_mode=True) as c:
        page = c.get("/").text
    assert "Not responding" not in page and "not responding" not in page
    assert "Not running (demo)" in page and "hl-demo" in page


def test_outside_demo_mode_stale_is_still_shown(factory, clock, tmp_path, users, fakes) -> None:
    _stale_heartbeat(factory, clock)
    with _client(factory, clock, tmp_path, users) as c:
        page = c.get("/").text
    assert "Not responding" in page and "Not running (demo)" not in page


def test_demo_mode_detected_from_demo_database_file() -> None:
    assert is_demo(Settings(database_url="sqlite:///var/demo.db"))
    assert is_demo(Settings(database_url=r"sqlite:///C:\x\var\demo.db"))
    assert is_demo(Settings(demo_mode=True))
    assert not is_demo(Settings(database_url="sqlite:///var/paralax.db"))
    assert not is_demo(Settings(database_url="postgresql://u@h/demo.db"))
