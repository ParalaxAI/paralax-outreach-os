"""Read-through source buffer: agents read only; their orchestrator persists collected pages."""

from __future__ import annotations

import hashlib
import threading
from datetime import timedelta

from sqlalchemy import select

from paralax.adapters.capabilities.web_fetch import Page, RobotsDisallowed
from paralax.db.models import Company, SiteResource, SiteSnapshot
from paralax.domain.normalize import normalize_domain
from paralax.orchestrator.errors import Permanent
from paralax.services.site_snapshots import POLICY, cached_snapshot, canonical_url, lock_resource


class SnapshotBuffer:
    def __init__(self, factory, clock):
        self.factory, self.clock = factory, clock
        self.collected: dict[str, tuple[Page | None, str]] = {}
        self._locks: dict[str, threading.Lock] = {}
        self._lock = threading.Lock()

    def wrap(self, fetcher):
        buffer = self

        class Reader:
            def __getattr__(self, key):
                return getattr(fetcher, key)

            def fetch(self, url):
                current = canonical_url(url)
                with buffer._lock:
                    lock = buffer._locks.setdefault(current, threading.Lock())
                with lock:
                    if current in buffer.collected:
                        page, status = buffer.collected[current]
                        if page is not None:
                            return page
                        raise Permanent(f"Website unavailable: {status}")
                    with buffer.factory() as read_session:
                        resource = read_session.get(SiteResource, current)
                        if resource is not None and resource.erased_at is not None:
                            raise Permanent("Website source erased; automatic re-ingestion disabled.")
                        snapshot = cached_snapshot(read_session, current, buffer.clock)
                        if snapshot:
                            if snapshot.status != "ok":
                                raise Permanent(f"Website unavailable: {snapshot.status}")
                            return Page(
                                url=url,
                                final_url=snapshot.fetched_url,
                                status=200,
                                html=snapshot.html,
                                text=snapshot.text,
                                fetched_at=snapshot.fetched_at,
                                sha256=snapshot.content_hash,
                            )
                    try:
                        page = fetcher.fetch(url)
                    except Permanent as exc:
                        status = "robots_disallowed" if isinstance(exc, RobotsDisallowed) else "unavailable"
                        if type(exc).__name__ == "BotCheck":
                            status = "blocked"
                        buffer.collected[current] = (None, status)
                        raise
                    buffer.collected[current] = (page, "ok" if 200 <= page.status < 300 else "unavailable")
                    return page

        return Reader()

    def persist(self, session) -> None:
        """Called only by the job writer, after agent and domain persistence complete."""
        for url, (page, status) in self.collected.items():
            company_id = session.scalar(
                select(Company.id).where(Company.normalized_domain == normalize_domain(url)).limit(1)
            )
            resource = lock_resource(session, url, company_id)
            if resource.erased_at is not None:
                continue
            session.add(
                SiteSnapshot(
                    resource_url=url,
                    fetched_url=page.final_url if page else url,
                    status=status,
                    text=page.text[:100_000] if page and status == "ok" else "",
                    html=page.html[:200_000] if page and status == "ok" else "",
                    content_hash=hashlib.sha256((page.text if page else status).encode()).hexdigest(),
                    fetched_at=self.clock.now(),
                    expires_at=self.clock.now()
                    + timedelta(
                        days=30 if status == "ok" else 1,
                    ),
                    policy_version=POLICY,
                )
            )
