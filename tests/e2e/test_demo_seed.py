"""`paralax demo-seed` (Day 1) and `paralax demo-seed --day2` build their demo databases, and the dashboard
renders the Day-2 one: approvals waiting to be clicked, sent mail, a reply and a STOP."""

from __future__ import annotations

from collections import Counter

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from paralax import cli
from paralax.adapters.impl import email_seed
from paralax.core.config import Settings
from paralax.db.models import Approval, Campaign, Lead, Message
from paralax.db.session import make_engine
from paralax.storage.blobs import BlobStore
from paralax.web.app import create_app
from tests.web.helpers import login


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    """Seed mail and blobs under tmp_path (the CLI otherwise writes them under var/)."""
    root = tmp_path / "seed_mail"
    monkeypatch.setattr(email_seed, "DEFAULT_ROOT", root)
    store = BlobStore(tmp_path / "blobs")
    monkeypatch.setattr("paralax.agents.proxy_researcher.persist.default_store", lambda: store)
    monkeypatch.setattr("paralax.agents.report_builder.persist.default_store", lambda: store)
    return root


def test_day1_demo_seed_still_works(tmp_path, isolated, capsys) -> None:
    db = tmp_path / "demo1.db"
    assert cli.main(["demo-seed", "--db", str(db)]) == 0
    assert "Demo database written" in capsys.readouterr().out
    engine = make_engine(f"sqlite:///{db}")
    with sessionmaker(bind=engine)() as s:
        assert {lead.state for lead in s.scalars(select(Lead))} == {"won", "lost", "do_not_contact"}
    engine.dispose()


def test_day2_demo_seed_leaves_approvals_to_click(tmp_path, isolated, capsys) -> None:
    db = tmp_path / "demo2.db"
    assert cli.main(["demo-seed", "--day2", "--db", str(db)]) == 0
    printed = capsys.readouterr()
    assert "6 emails sent" in printed.out and "warning" not in printed.err

    engine = make_engine(f"sqlite:///{db}")
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as s:
        camps = {c.name.split(":")[0]: c.id for c in s.scalars(select(Campaign))}
        pending = Counter(
            (a.kind, a.campaign_id) for a in s.scalars(select(Approval).where(Approval.status == "pending"))
        )
        assert pending[("target_list", camps["Ras Al Khaimah dealers"])] == 1
        assert pending[("message_sample", camps["Ajman dealers"])] == 1
        assert sum(n for (kind, _), n in pending.items() if kind == "decision") >= 2
        uae = camps["UAE dealers"]
        states = Counter(lead.state for lead in s.scalars(select(Lead).where(Lead.campaign_id == uae)))
        assert states["replied"] == 1 and states["do_not_contact"] == 1 and states["contacted"] == 4
        sent = s.scalars(select(Message).where(Message.status == "sent")).all()
        assert len(sent) == 6
        lead_ids = [m.lead_id for m in s.scalars(select(Message).where(Message.direction == "in"))]
    assert len(list(isolated.joinpath("sent").rglob("*.eml"))) == 6
    assert len(list(isolated.joinpath("inbox").rglob("*.eml"))) == 3  # reply, STOP, a stranger (ignored)

    settings = Settings(paralax_env="test", secret_key="test-secret-key-not-for-prod")  # noqa: S106
    with TestClient(create_app(factory=factory, settings=settings)) as client:
        assert login(client, "demo@paralax.local", "demo-password").status_code == 303
        for kind, name in [
            ("target_list", "Ras Al Khaimah dealers"),
            ("message_sample", "Ajman dealers"),
            ("decision", "UAE dealers"),
        ]:
            page = client.get(f"/approvals?kind={kind}")
            assert page.status_code == 200 and name in page.text, kind
        for path in ["/", "/campaigns", f"/campaigns/{uae}", "/leads", *[f"/leads/{i}" for i in lead_ids]]:
            assert client.get(path).status_code == 200, path
    engine.dispose()
