from __future__ import annotations

import logging

import pytest
from pydantic import SecretStr
from sqlalchemy import select

from paralax.adapters.capabilities.notifier import NotifierNotConfigured
from paralax.adapters.impl.notifier_fake import FakeNotifier, LogOnlyNotifier
from paralax.adapters.impl.notifier_gmail import GmailNotifier
from paralax.adapters.notifier_factory import get_notifier
from paralax.alerts.service import acknowledge_alert, open_alerts, raise_alert, resolve_alert
from paralax.core.config import Settings
from paralax.db.models import Alert

PASSWORD = "app-pass-abcd-efgh-1234"  # noqa: S105 - fake test value


def _gmail_settings(**kw) -> Settings:
    base = dict(
        _env_file=None,
        paralax_env="dev",
        alert_gmail_user="alerts@paralax.test",
        alert_gmail_app_password=SecretStr(PASSWORD),
        alert_recipients="ops1@paralax.test, ops2@paralax.test",
    )
    base.update(kw)
    return Settings(**base)


def test_dedupe_increments_and_emails_once(session, clock) -> None:
    n = FakeNotifier()
    a1 = raise_alert(
        session,
        severity="critical",
        kind="worker_down",
        dedupe_key="worker_down:w1",
        subject="Worker down",
        message="first",
        clock=clock,
        notifier=n,
    )
    clock.advance(seconds=30)
    a2 = raise_alert(
        session,
        severity="critical",
        kind="worker_down",
        dedupe_key="worker_down:w1",
        subject="Worker down",
        message="second",
        clock=clock,
        notifier=n,
    )
    assert a1.id == a2.id
    assert a2.occurrences == 2 and a2.last_seen_at == clock.now() and a2.message == "second"
    assert len(n.sent) == 1 and n.sent[0][0] == "Worker down"
    assert a1.emailed_at is not None and a1.email_error == ""
    assert len(session.scalars(select(Alert)).all()) == 1


def test_resolved_alert_starts_a_new_group(session, clock) -> None:
    n = FakeNotifier()
    a1 = raise_alert(
        session, severity="critical", kind="k", dedupe_key="k1", subject="s", clock=clock, notifier=n
    )
    resolve_alert(session, a1, clock=clock)
    a2 = raise_alert(
        session, severity="critical", kind="k", dedupe_key="k1", subject="s", clock=clock, notifier=n
    )
    assert a1.id != a2.id and len(n.sent) == 2


def test_non_critical_not_emailed(session, clock) -> None:
    n = FakeNotifier()
    a = raise_alert(
        session, severity="warning", kind="k", dedupe_key="w1", subject="s", clock=clock, notifier=n
    )
    assert n.sent == [] and a.emailed_at is None


def test_notifier_failure_recorded_not_raised(session, clock) -> None:
    a = raise_alert(
        session,
        severity="critical",
        kind="k",
        dedupe_key="f1",
        subject="s",
        clock=clock,
        notifier=FakeNotifier(fail=True),
    )
    assert a.emailed_at is None
    assert "RuntimeError" in a.email_error and "fake notifier failure" in a.email_error


def test_bad_severity_rejected(session, clock) -> None:
    with pytest.raises(ValueError):
        raise_alert(session, severity="urgent", kind="k", dedupe_key="x", subject="s", clock=clock)


def test_ack_resolve_and_open_alerts(session, clock) -> None:
    n = FakeNotifier()
    info = raise_alert(session, severity="info", kind="k", dedupe_key="i", subject="i", clock=clock)
    warn = raise_alert(session, severity="warning", kind="k", dedupe_key="w", subject="w", clock=clock)
    crit = raise_alert(
        session, severity="critical", kind="k", dedupe_key="c", subject="c", clock=clock, notifier=n
    )
    assert [a.id for a in open_alerts(session)] == [crit.id, warn.id]
    assert [a.id for a in open_alerts(session, min_severity="info")] == [crit.id, warn.id, info.id]
    acknowledge_alert(session, crit.id, user_id="u1", clock=clock)
    assert crit.acknowledged_by == "u1" and crit.acknowledged_at == clock.now()
    resolve_alert(session, crit, clock=clock)
    assert [a.id for a in open_alerts(session)] == [warn.id]


class FakeSMTP:
    instances: list[FakeSMTP] = []

    def __init__(self, host, port, timeout=None, context=None) -> None:
        self.host, self.port = host, port
        self.logins: list[tuple[str, str]] = []
        self.sent: list = []
        FakeSMTP.instances.append(self)

    def __enter__(self) -> FakeSMTP:
        return self

    def __exit__(self, *exc) -> None:
        return None

    def login(self, user: str, password: str) -> None:
        self.logins.append((user, password))

    def send_message(self, msg, from_addr=None, to_addrs=None) -> None:
        self.sent.append((msg, from_addr, to_addrs))


def test_gmail_notifier_uses_smtp_ssl(monkeypatch, caplog) -> None:
    import smtplib

    FakeSMTP.instances = []
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTP)
    caplog.set_level(logging.DEBUG)
    GmailNotifier(_gmail_settings()).send("Worker down", "No heartbeat from worker:a:1")
    smtp = FakeSMTP.instances[0]
    assert (smtp.host, smtp.port) == ("smtp.gmail.com", 465)
    assert smtp.logins == [("alerts@paralax.test", PASSWORD)]
    msg, from_addr, to_addrs = smtp.sent[0]
    assert from_addr == "alerts@paralax.test"
    assert to_addrs == ["ops1@paralax.test", "ops2@paralax.test"]
    assert msg["To"] == "ops1@paralax.test, ops2@paralax.test"
    assert "Worker down" in msg["Subject"]
    assert "No heartbeat from worker:a:1" in msg.get_content()
    assert PASSWORD not in caplog.text
    assert PASSWORD not in repr(GmailNotifier(_gmail_settings()).__dict__)


def test_gmail_alert_end_to_end_without_password_in_logs(session, clock, monkeypatch, caplog) -> None:
    import smtplib

    FakeSMTP.instances = []
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTP)
    caplog.set_level(logging.DEBUG)
    a = raise_alert(
        session,
        severity="critical",
        kind="worker_down",
        dedupe_key="e2e",
        subject="Worker down",
        clock=clock,
        notifier=GmailNotifier(_gmail_settings()),
    )
    assert a.emailed_at == clock.now()
    assert len(FakeSMTP.instances[0].sent) == 1
    assert PASSWORD not in caplog.text


def test_gmail_not_configured() -> None:
    with pytest.raises(NotifierNotConfigured, match="ALERT_GMAIL_USER"):
        GmailNotifier(_gmail_settings(alert_gmail_app_password=SecretStr("")))
    with pytest.raises(NotifierNotConfigured):
        GmailNotifier(_gmail_settings(alert_recipients=""))


def test_notifier_factory() -> None:
    assert isinstance(get_notifier(_gmail_settings()), GmailNotifier)
    assert isinstance(get_notifier(_gmail_settings(alert_gmail_user="")), LogOnlyNotifier)
    assert isinstance(get_notifier(_gmail_settings(paralax_env="test")), LogOnlyNotifier)


def test_log_only_notifier_warns(caplog) -> None:
    caplog.set_level(logging.WARNING)
    LogOnlyNotifier().send("Worker down", "body")
    assert "NOT emailed" in caplog.text and "Worker down" in caplog.text


def test_a_warning_that_becomes_critical_is_emailed_once(session, clock) -> None:
    """12 Nov alignment audit: an alert raised as a warning and later escalated to critical used to stay
    un-emailed."""
    n = FakeNotifier()
    raise_alert(
        session,
        severity="warning",
        kind="k",
        dedupe_key="esc",
        subject="Pool slowing",
        clock=clock,
        notifier=n,
    )
    assert n.sent == []
    a = raise_alert(
        session,
        severity="critical",
        kind="k",
        dedupe_key="esc",
        subject="Pool slowing",
        clock=clock,
        notifier=n,
    )
    assert a.severity == "critical" and a.emailed_at == clock.now() and len(n.sent) == 1
    raise_alert(
        session,
        severity="critical",
        kind="k",
        dedupe_key="esc",
        subject="Pool slowing",
        clock=clock,
        notifier=n,
    )
    assert len(n.sent) == 1  # grouped: not emailed again


def test_log_only_alerts_say_they_were_not_emailed(session, clock) -> None:

    a = raise_alert(
        session,
        severity="critical",
        kind="k",
        dedupe_key="lo",
        subject="x",
        clock=clock,
        notifier=LogOnlyNotifier(),
    )
    assert "not configured" in a.email_error
