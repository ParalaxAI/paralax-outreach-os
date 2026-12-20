"""Orchestrator-owned public snapshots. Agents consume immutable snapshot data."""

from __future__ import annotations

import hashlib
import ipaddress
import socket
import time
from datetime import timedelta
from urllib.parse import urlsplit, urlunsplit

import httpx
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from paralax.adapters.capabilities.web_fetch import Page, RobotsDisallowed, extract_links
from paralax.adapters.impl.web_fetch_httpx import PoliteFetcher
from paralax.adapters.impl.web_fetch_scrapling import BotCheck
from paralax.core.clock import Clock
from paralax.db.models import SiteResource, SiteSnapshot, SnapshotHostPace
from paralax.orchestrator.errors import Permanent, Retryable

POLICY = "public-v1"


def canonical_url(raw: str) -> str:
    value = raw.strip()
    if not value or len(value) > 1000:
        raise ValueError("Enter a public website, such as example.com.")
    parsed = urlsplit(value if "://" in value else "https://" + value)
    host = (parsed.hostname or "").lower().rstrip(".")
    try:
        host = host.encode("idna").decode("ascii")
        port = parsed.port
    except (UnicodeError, ValueError) as exc:
        raise ValueError("Invalid website address.") from exc
    if (
        parsed.scheme not in ("http", "https")
        or not host
        or "." not in host
        or parsed.username
        or parsed.password
        or port not in (None, 80, 443)
        or host.endswith((".local", ".internal", ".localhost"))
    ):
        raise ValueError("Use a public HTTP(S) website without a password or custom port.")
    try:
        if not ipaddress.ip_address(host).is_global:
            raise ValueError("Private network addresses are not allowed.")
    except ValueError as exc:
        if "Private network" in str(exc):
            raise
    return urlunsplit((parsed.scheme, host, parsed.path or "/", parsed.query, ""))


def check_public_url(url: str) -> None:
    normalized = canonical_url(url)
    host = urlsplit(normalized).hostname
    try:
        addresses = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise Retryable("Website DNS is unavailable.") from exc
    if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):
        raise Permanent("Website resolves to a private or reserved network.")


def _guard_request(request: httpx.Request) -> None:
    check_public_url(str(request.url))


class PublicFetcher(PoliteFetcher):
    """Public-only reader, validating redirects including robots requests before dispatch."""

    def __init__(self, *, session=None, **kwargs):
        super().__init__(**kwargs)
        self.session = session
        self._client.event_hooks["request"] = [_guard_request]

    def _pace(self, host: str, interval: float) -> None:
        if self.session is None:
            return super()._pace(host, interval)
        if self.session.get_bind().dialect.name == "postgresql":
            self.session.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                {"key": "snapshot-host:" + host},
            )
        row = self.session.get(SnapshotHostPace, host, with_for_update=True)
        now = self.clock.now()
        if row is None:
            row = SnapshotHostPace(host=host, next_request_at=now)
            self.session.add(row)
            self.session.flush()
        delay = max(0.0, (row.next_request_at - now).total_seconds())
        if delay:
            time.sleep(delay)
        row.next_request_at = self.clock.now() + timedelta(seconds=max(2.0, interval))
        self.session.flush()


def lock_resource(session, url: str, company_id: str | None = None) -> SiteResource:
    if session.get_bind().dialect.name == "postgresql":
        session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": "snapshot:" + url}
        )
    resource = session.get(SiteResource, url, with_for_update=True)
    if resource is None:
        resource = SiteResource(url=url, company_id=company_id)
        session.add(resource)
        session.flush()
    elif resource.company_id is None and company_id:
        resource.company_id = company_id
    return resource


def cached_snapshot(session: Session, url: str, clock: Clock) -> SiteSnapshot | None:
    resource = session.get(SiteResource, url)
    if resource is not None and resource.erased_at is not None:
        return None
    return session.scalar(
        select(SiteSnapshot)
        .where(
            SiteSnapshot.resource_url == url,
            SiteSnapshot.expires_at > clock.now(),
            SiteSnapshot.policy_version == POLICY,
        )
        .order_by(SiteSnapshot.fetched_at.desc())
        .limit(1)
    )


def snapshot_site(
    session: Session,
    domain: str,
    *,
    clock: Clock,
    fetcher=None,
    company_id: str | None = None,
    max_pages: int = 4,
    max_age_days: int = 30,
    force_refresh: bool = False,
) -> list[SiteSnapshot]:
    """Called by a job's writer, never by an agent. No commit: snapshot and job finish atomically.

    Database row locks serialize refreshes on Postgres; SQLite's single writer serializes them.
    A previously erased resource is never fetched again automatically.
    """
    url = canonical_url(domain)
    own_fetcher = fetcher is None
    fetcher = fetcher or PublicFetcher(session=session, clock=clock)
    pending = [(url, "home")]
    seen: set[str] = set()
    snapshots: list[SiteSnapshot] = []
    try:
        while pending and len(snapshots) < min(6, max(1, max_pages)):
            current, kind = pending.pop(0)
            if current in seen:
                continue
            seen.add(current)
            resource = lock_resource(session, current, company_id)
            if resource.erased_at is not None:
                continue
            cached = cached_snapshot(session, current, clock)
            if cached and (not force_refresh or cached.status != "ok"):
                snapshots.append(cached)
                page = (
                    Page(
                        url=current,
                        final_url=cached.fetched_url,
                        status=200,
                        html=cached.html,
                        text=cached.text,
                        fetched_at=cached.fetched_at,
                    )
                    if cached.status == "ok"
                    else None
                )
            else:
                page = None
                state = "unavailable"
                try:
                    candidate = fetcher.fetch(current)
                    body = (candidate.html[:5000] + candidate.text[:2000]).lower()
                    if any(
                        x in body
                        for x in (
                            "cf-chl-",
                            "verify you are human",
                            "performing security verification",
                            "<title>just a moment",
                            "attention required! | cloudflare",
                        )
                    ):
                        state = "blocked"
                    elif 200 <= candidate.status < 300:
                        canonical_url(candidate.final_url)
                        page, state = candidate, "ok"
                except RobotsDisallowed:
                    state = "robots_disallowed"
                except BotCheck:
                    state = "blocked"
                except (Permanent, Retryable, httpx.HTTPError):
                    state = "unavailable"
                cached = SiteSnapshot(
                    resource_url=current,
                    fetched_url=page.final_url if page else current,
                    page_kind=kind,
                    status=state,
                    text=page.text[:100_000] if page else "",
                    html=page.html[:200_000] if page else "",
                    fetched_at=clock.now(),
                    expires_at=clock.now() + timedelta(days=max_age_days if state == "ok" else 1),
                    content_hash=hashlib.sha256((page.text if page else state).encode()).hexdigest(),
                    policy_version=POLICY,
                )
                session.add(cached)
                session.flush()
                snapshots.append(cached)
            if page and kind == "home":
                for link in extract_links(page):
                    path = urlsplit(link.url).path.lower()
                    if link.internal and any(x in path for x in ("about", "contact", "team")):
                        pending.append((canonical_url(link.url), "contact" if "contact" in path else "about"))
            elif kind == "home" and cached.status in ("blocked", "robots_disallowed"):
                break
        return snapshots
    finally:
        if own_fetcher:
            fetcher.close()


def erase_company_snapshots(session: Session, company_id: str, *, clock: Clock) -> None:
    from paralax.db.models import CompanyEmbedding

    for embedding in session.scalars(
        select(CompanyEmbedding).where(CompanyEmbedding.company_id == company_id)
    ):
        embedding.embedding = []
    for resource in session.scalars(select(SiteResource).where(SiteResource.company_id == company_id)):
        resource.erased_at = clock.now()
        query = select(SiteSnapshot).where(SiteSnapshot.resource_url == resource.url)
        for snapshot in session.scalars(query):
            snapshot.text = snapshot.html = ""
            snapshot.status = "erased"


def archive_old_snapshot_payloads(session, cutoff) -> int:
    """Preserve provenance metadata while expiring unstructured source content under retention."""
    from sqlalchemy import or_, update

    from paralax.db.models import CompanyEmbedding

    result = session.execute(
        update(SiteSnapshot)
        .where(
            SiteSnapshot.fetched_at <= cutoff,
            or_(SiteSnapshot.text != "", SiteSnapshot.html != ""),
        )
        .values(text="", html="", status="archived")
    )
    session.execute(
        update(CompanyEmbedding)
        .where(
            CompanyEmbedding.fetched_at <= cutoff,
        )
        .values(embedding=[])
    )
    return result.rowcount
