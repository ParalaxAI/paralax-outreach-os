"""SPF, DKIM and DMARC for each sending domain, read from public DNS (playbook rule CO-022).

Gmail, Yahoo and Outlook put unauthenticated mail in spam or reject it. Before a domain sends its first cold
email it must publish all three, and they must keep resolving: a record removed by a DNS change later sends
every email from that domain to spam. This module looks them up and sets ``spf_ok``, ``dkim_ok`` and
``dmarc_ok`` on ``sending_domains``; the health gate (Gate 4) blocks any real SMTP send from a domain that is
not passing all three. It runs daily from the scheduler and on demand (``paralax email-auth-check``).

What counts as passing:
- SPF: exactly one TXT record starting ``v=spf1`` on the domain, and it does not end in ``+all`` (which would
  let anyone send as us). Two SPF records is an SPF error in every checker.
- DMARC: a TXT record starting ``v=DMARC1`` at ``_dmarc.<domain>``. ``p=none`` passes (it is what the big
  providers require); the policy is recorded.
- DKIM: a key (``p=`` not empty) at ``<selector>._domainkey.<domain>``, for the domain's configured selector,
  or else for any of the common selectors providers use.

Checks only what is published; whether a given message's signature verifies is up to the provider's signing.
The details of every lookup are kept in ``reputation["dns_auth"]`` for the Accounts page.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock
from paralax.db.events import record_event
from paralax.db.models import SendingDomain

# Selectors common providers sign with (Google Workspace, Microsoft 365, Zoho, cPanel/generic, Mailgun...).
COMMON_SELECTORS: tuple[str, ...] = (
    "google",
    "selector1",
    "selector2",
    "default",
    "dkim",
    "mail",
    "s1",
    "s2",
    "k1",
    "k2",
    "zoho",
    "mx",
    "smtp",
    "pic",
)

TxtLookup = Callable[[str], list[str]]


class DnsUnavailable(Exception):
    """DNS could not be asked (no network, server failure). Never treated as a failing record."""


def dns_txt(name: str) -> list[str]:
    """TXT records at ``name`` from public DNS. [] when the name has none."""
    import dns.exception
    import dns.resolver

    try:
        answer = dns.resolver.resolve(name, "TXT", lifetime=8.0)
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
        return []
    except (dns.resolver.NoNameservers, dns.exception.Timeout, dns.resolver.LifetimeTimeout) as exc:
        raise DnsUnavailable(f"{name}: {type(exc).__name__}") from exc
    out = []
    for rdata in answer:
        out.append(b"".join(rdata.strings).decode("utf-8", "replace"))
    return out


@dataclass
class AuthResult:
    domain: str
    spf_ok: bool = False
    dkim_ok: bool = False
    dmarc_ok: bool = False
    spf: str = ""
    dmarc: str = ""
    dmarc_policy: str = ""
    dkim_selector: str = ""
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.spf_ok and self.dkim_ok and self.dmarc_ok

    def as_dict(self) -> dict[str, Any]:
        return {**asdict(self), "ok": self.ok}


def _tag(record: str, key: str) -> str:
    for part in record.split(";"):
        k, _, v = part.strip().partition("=")
        if k.strip().lower() == key:
            return v.strip()
    return ""


def check_domain(domain: str, *, selector: str = "", lookup: TxtLookup | None = None) -> AuthResult:
    """Look up SPF, DMARC and DKIM for one domain. Raises DnsUnavailable if DNS cannot be asked."""
    lookup = lookup or dns_txt
    domain = domain.strip().lower().rstrip(".")
    r = AuthResult(domain=domain)

    spf = [t for t in lookup(domain) if t.strip().lower().startswith("v=spf1")]
    if not spf:
        r.problems.append("spf:missing")
    elif len(spf) > 1:
        r.problems.append("spf:more_than_one_record")
    elif spf[0].strip().lower().endswith("+all"):
        r.spf = spf[0]
        r.problems.append("spf:allows_anyone")
    else:
        r.spf, r.spf_ok = spf[0], True

    dmarc = [t for t in lookup(f"_dmarc.{domain}") if t.strip().lower().startswith("v=dmarc1")]
    if not dmarc:
        r.problems.append("dmarc:missing")
    elif len(dmarc) > 1:
        r.problems.append("dmarc:more_than_one_record")
    else:
        r.dmarc, r.dmarc_ok = dmarc[0], True
        r.dmarc_policy = _tag(dmarc[0], "p").lower()

    selectors: Sequence[str] = [selector] if selector.strip() else COMMON_SELECTORS
    for sel in selectors:
        sel = sel.strip()
        keys = [t for t in lookup(f"{sel}._domainkey.{domain}") if _tag(t, "p")]
        if keys:
            r.dkim_ok, r.dkim_selector = True, sel
            break
    if not r.dkim_ok:
        r.problems.append(f"dkim:no_key_for_selector:{selector}" if selector.strip() else "dkim:no_key_found")
    return r


def refresh_domains(
    session: Session,
    *,
    clock: Clock,
    lookup: TxtLookup | None = None,
    domain_ids: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Check every sending domain (or the given ones), store the flags and details, and record a change."""
    q = select(SendingDomain)
    if domain_ids is not None:
        q = q.where(SendingDomain.id.in_(list(domain_ids)))
    checked, failing, unavailable = 0, [], []
    for dom in session.scalars(q):
        try:
            res = check_domain(dom.domain, selector=dom.dkim_selector or "", lookup=lookup)
        except DnsUnavailable as exc:
            unavailable.append(dom.domain)
            rep = dict(dom.reputation or {})
            prev = dict(rep.get("dns_auth") or {})
            rep["dns_auth"] = {**prev, "last_error": str(exc), "last_attempt_at": clock.now().isoformat()}
            dom.reputation = rep
            continue  # keep the last known flags: a DNS outage is not a failing record
        checked += 1
        before = (dom.spf_ok, dom.dkim_ok, dom.dmarc_ok)
        dom.spf_ok, dom.dkim_ok, dom.dmarc_ok = res.spf_ok, res.dkim_ok, res.dmarc_ok
        rep = dict(dom.reputation or {})
        rep["dns_auth"] = {**res.as_dict(), "checked_at": clock.now().isoformat()}
        dom.reputation = rep
        if not res.ok:
            failing.append(dom.domain)
        if before != (dom.spf_ok, dom.dkim_ok, dom.dmarc_ok):
            record_event(
                session,
                entity_type="sending_domain",
                entity_id=dom.id,
                type="sending_domain.auth_changed",
                actor_type="system",
                actor_id="email_auth",
                payload={"domain": dom.domain, **res.as_dict()},
                clock=clock,
            )
    session.flush()
    return {"checked": checked, "failing": failing, "dns_unavailable": unavailable}


PROBLEM_WORDS = {
    "spf:missing": "No SPF record",
    "spf:more_than_one_record": "More than one SPF record (merge them into one)",
    "spf:allows_anyone": "SPF ends in +all, which lets anyone send as this domain",
    "dmarc:missing": "No DMARC record at _dmarc",
    "dmarc:more_than_one_record": "More than one DMARC record",
    "dkim:no_key_found": "No DKIM key found (set the selector your mail provider signs with)",
}


def problem_words(code: str) -> str:
    if code.startswith("dkim:no_key_for_selector:"):
        return f"No DKIM key for selector '{code.rsplit(':', 1)[-1]}'"
    return PROBLEM_WORDS.get(code, code)
