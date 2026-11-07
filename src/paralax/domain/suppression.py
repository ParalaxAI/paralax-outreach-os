"""Do-not-contact (guardrails 6 and 7). Values are stored as salted (keyed) SHA-256 hashes, never deleted.

Types: email | phone | linkedin | domain | company | person. WhatsApp numbers are phones, so a phone
suppression also blocks WhatsApp and vice versa. For `person` and `company` the value is the row id.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from collections.abc import Iterable

from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from paralax.core.clock import Clock, SystemClock
from paralax.core.config import get_settings
from paralax.db.events import record_event
from paralax.db.models import ContactPoint, Person, Suppression
from paralax.domain.normalize import (
    email_domain,
    normalize_domain,
    normalize_email,
    normalize_linkedin,
    normalize_phone,
)

SUPPRESSION_TYPES = frozenset({"email", "phone", "linkedin", "domain", "company", "person"})

# contact-point channel -> suppression type
CHANNEL_TO_TYPE: dict[str, str] = {
    "email": "email",
    "phone": "phone",
    "whatsapp": "phone",
    "sms": "phone",
    "linkedin": "linkedin",
}


def suppression_type_for(type_or_channel: str) -> str:
    t = (type_or_channel or "").strip().lower()
    t = CHANNEL_TO_TYPE.get(t, t)
    if t not in SUPPRESSION_TYPES:
        raise ValueError(f"unknown suppression type: {type_or_channel!r}")
    return t


def normalize_for_type(type_: str, value: str) -> str:
    t = suppression_type_for(type_)
    v = (value or "").strip()
    match t:
        case "email":
            return normalize_email(v)
        case "phone":
            e164 = normalize_phone(v)
            if e164:
                return e164
            digits = re.sub(r"\D", "", v)
            return "+" + digits if digits else ""
        case "linkedin":
            return normalize_linkedin(v)
        case "domain":
            return normalize_domain(v)
        case _:  # company / person ids
            return v.lower()


def hash_value(type: str, value: str) -> str:  # noqa: A002 - mirrors the column name
    """Keyed SHA-256 (HMAC) of the normalised value, salted with settings.suppression_salt."""
    t = suppression_type_for(type)
    norm = normalize_for_type(t, value)
    salt = get_settings().suppression_salt.get_secret_value().encode("utf-8")
    return hmac.new(salt, f"{t}:{norm}".encode(), hashlib.sha256).hexdigest()


def suppress(
    session: Session,
    *,
    type: str,  # noqa: A002
    value: str,
    reason: str,
    source: str = "",
    created_by: str = "",
    clock: Clock | None = None,
    campaign_id: str | None = None,
) -> Suppression:
    """Add a suppression (idempotent: an existing (type, hash) row is returned unchanged)."""
    clock = clock or SystemClock()
    t = suppression_type_for(type)
    norm = normalize_for_type(t, value)
    if not norm:
        raise ValueError(f"cannot suppress an empty {t} value")
    h = hash_value(t, value)
    existing = session.scalars(
        select(Suppression).where(Suppression.type == t, Suppression.value_hash == h)
    ).first()
    if existing is not None:
        return existing
    sup = Suppression(
        type=t,
        value_hash=h,
        value_display=norm[:300],
        reason=(reason or "manual")[:64],
        source=(source or "")[:200],
        created_by=(created_by or "")[:64],
    )
    try:
        with session.begin_nested():
            session.add(sup)
            session.flush()
    except IntegrityError:  # concurrent insert of the same value
        existing = session.scalars(
            select(Suppression).where(Suppression.type == t, Suppression.value_hash == h)
        ).first()
        if existing is None:
            raise
        return existing
    record_event(
        session,
        entity_type="suppression",
        entity_id=sup.id,
        type="suppression.added",
        actor_type="user" if created_by.startswith("user:") else "system",
        actor_id=created_by,
        campaign_id=campaign_id,
        payload={"type": t, "reason": sup.reason, "source": sup.source},  # never the raw value
        clock=clock,
    )
    return sup


def is_suppressed(
    session: Session,
    *,
    person_id: str | None = None,
    company_id: str | None = None,
    contact_values: Iterable[tuple[str, str]] = (),
    email_domains: Iterable[str] = (),
) -> list[str]:
    """Reasons matched, as 'suppressed:<type>:<reason>'. Empty list = clear.

    Email contact values also check their domain. Unknown contact types raise (callers fail closed).
    """
    wanted: list[tuple[str, str]] = []
    if person_id:
        wanted.append(("person", hash_value("person", person_id)))
    if company_id:
        wanted.append(("company", hash_value("company", company_id)))
    domains = {normalize_domain(d) for d in email_domains if d}
    for ctype, val in contact_values:
        if not val:
            continue
        t = suppression_type_for(ctype)
        wanted.append((t, hash_value(t, val)))
        if t == "email" and email_domain(val):
            domains.add(email_domain(val))
    for d in domains:
        if d:
            wanted.append(("domain", hash_value("domain", d)))
    if not wanted:
        return []
    cond = or_(*[and_(Suppression.type == t, Suppression.value_hash == h) for t, h in wanted])
    rows = session.scalars(select(Suppression).where(cond)).all()
    return sorted({f"suppressed:{r.type}:{r.reason}" for r in rows})


def suppress_person_everywhere(
    session: Session,
    person_id: str,
    reason: str,
    *,
    source: str = "",
    created_by: str = "",
    clock: Clock | None = None,
    campaign_id: str | None = None,
) -> list[Suppression]:
    """A block/report/opt-out from a person: suppress the person id AND every contact point they have,
    plus their LinkedIn profile URL, so no channel can reach them again."""
    out = [
        suppress(
            session,
            type="person",
            value=person_id,
            reason=reason,
            source=source,
            created_by=created_by,
            clock=clock,
            campaign_id=campaign_id,
        )
    ]
    cps = session.scalars(select(ContactPoint).where(ContactPoint.person_id == person_id)).all()
    for cp in cps:
        if not cp.value_normalized:
            continue
        try:
            t = suppression_type_for(cp.channel)
        except ValueError:
            continue
        if not normalize_for_type(t, cp.value_normalized):
            continue
        out.append(
            suppress(
                session,
                type=t,
                value=cp.value_normalized,
                reason=reason,
                source=source,
                created_by=created_by,
                clock=clock,
                campaign_id=campaign_id,
            )
        )
    person = session.get(Person, person_id)
    if person is not None and person.profile_url and "linkedin" in person.profile_url.lower():
        out.append(
            suppress(
                session,
                type="linkedin",
                value=person.profile_url,
                reason=reason,
                source=source,
                created_by=created_by,
                clock=clock,
                campaign_id=campaign_id,
            )
        )
    return out
