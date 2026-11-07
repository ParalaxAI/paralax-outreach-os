"""Gmail (app password) notifier for critical alerts. The alert account is never a sending account."""

from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage

from paralax.adapters.capabilities.notifier import NotifierNotConfigured
from paralax.core.config import Settings

log = logging.getLogger(__name__)

GMAIL_HOST = "smtp.gmail.com"
GMAIL_PORT = 465


def gmail_configured(settings: Settings) -> bool:
    return bool(
        settings.alert_gmail_user
        and settings.alert_gmail_app_password.get_secret_value()
        and settings.alert_recipient_list
    )


class GmailNotifier:
    def __init__(self, settings: Settings, *, timeout: float = 20.0) -> None:
        if not gmail_configured(settings):
            raise NotifierNotConfigured(
                "Gmail alert notifier needs ALERT_GMAIL_USER, ALERT_GMAIL_APP_PASSWORD and ALERT_RECIPIENTS"
            )
        self._user = settings.alert_gmail_user
        self._password = settings.alert_gmail_app_password  # SecretStr; unwrapped only at login
        self._recipients = list(settings.alert_recipient_list)
        self._timeout = timeout

    def send(self, subject: str, body: str) -> None:
        msg = EmailMessage()
        msg["From"] = self._user
        msg["To"] = ", ".join(self._recipients)
        msg["Subject"] = f"[Paralax] {subject}"
        msg.set_content(body)
        context = ssl.create_default_context()
        with smtplib.SMTP_SSL(GMAIL_HOST, GMAIL_PORT, timeout=self._timeout, context=context) as smtp:
            smtp.login(self._user, self._password.get_secret_value())
            smtp.send_message(msg, from_addr=self._user, to_addrs=self._recipients)
        log.info("alert email sent from %s to %d recipient(s)", self._user, len(self._recipients))
