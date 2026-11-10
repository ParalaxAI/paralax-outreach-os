"""Owner approval of every mystery-shop script before it is used (owner decision, 10 Nov 2026).

Each frozen ``whatsapp_enquiry`` script (defaults ``whatsapp_enquiry.scripts``) is shown to the owner on the
Approvals page (kind ``enquiry_script``) exactly as it would be sent: every line with its ``{listing}`` slot,
the closing line and the truthful answer to "are you a bot?" in the script's language. The approval is tied
to a hash of that content: change one word and the script needs approving again. ``whatsapp_enquiry.start``
refuses to send from a script without a current approval, and asks for one.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from paralax.core.clock import Clock
from paralax.db.events import record_event
from paralax.db.models import Approval, User
from paralax.services.campaigns import (
    canonical_json,
    register_approval_effect,
    register_subject_hasher,
    sha256_hex,
)

KIND = "enquiry_script"
AGENT = "proxy_researcher"


def subject_id(arch: Mapping[str, Any]) -> str:
    return f"{arch.get('script_id') or '?'}@{arch.get('version') or '?'}"[:36]


def script_content(arch_id: str, arch: Mapping[str, Any], cfg: Any) -> dict[str, Any]:
    """What the owner approves: everything the company could receive from this script."""
    language = str(arch.get("language") or "en")
    return {
        "archetype_id": arch_id,
        "script_id": arch.get("script_id"),
        "version": arch.get("version"),
        "type": arch.get("type"),
        "language": language,
        "band": arch.get("band"),
        "listing_kind": arch.get("listing_kind"),
        "story": dict(arch.get("story") or {}),
        "messages": [
            {"text": str(m.get("text") or ""), "asks": list(m.get("asks") or [])}
            for m in arch.get("messages") or []
            if isinstance(m, Mapping)
        ],
        "closing_line": cfg.closing_for(language),
        "bot_answer": cfg.bot_answer_for(language),
    }


def content_hash(content: Mapping[str, Any]) -> str:
    return sha256_hex(canonical_json(dict(content)))


def _global_cfg(session: Session) -> Any:
    from paralax.agents.defaults import effective_defaults
    from paralax.agents.proxy_researcher.methods.whatsapp_enquiry import load_config

    return load_config(effective_defaults(session, AGENT, campaign_id=None))


def global_scripts(session: Session) -> tuple[Any, dict[str, dict[str, Any]]]:
    cfg = _global_cfg(session)
    return cfg, {k: dict(v) for k, v in cfg.scripts.items() if isinstance(v, Mapping)}


def status(session: Session, arch: Mapping[str, Any], content: Mapping[str, Any]) -> str:
    """approved | pending | rejected | none, for this exact content."""
    h = content_hash(content)
    rows = session.scalars(
        select(Approval).where(Approval.kind == KIND, Approval.subject_id == subject_id(arch))
    ).all()
    mine = [r for r in rows if r.snapshot_hash == h]
    for want in ("approved", "pending", "rejected", "changes_requested"):
        if any(r.status == want for r in mine):
            return "rejected" if want == "changes_requested" else want
    return "none"


def request(
    session: Session, arch_id: str, arch: Mapping[str, Any], content: Mapping[str, Any], *, clock: Clock
) -> Approval | None:
    """A pending approval for this exact script content (idempotent). Older pending versions are
    superseded. Returns None when it is already approved or pending."""
    if status(session, arch, content) in ("approved", "pending"):
        return None
    sid = subject_id(arch)
    for old in session.scalars(
        select(Approval).where(
            Approval.kind == KIND, Approval.subject_id == sid, Approval.status == "pending"
        )
    ):
        old.status = "superseded"
    a = Approval(
        kind=KIND,
        campaign_id=None,
        subject_type=KIND,
        subject_id=sid,
        snapshot=dict(content),
        snapshot_hash=content_hash(content),
        status="pending",
        requested_by=AGENT,
    )
    session.add(a)
    session.flush()
    record_event(
        session,
        entity_type="approval",
        entity_id=a.id,
        type="approval.requested",
        actor_type="agent",
        actor_id=AGENT,
        payload={"kind": KIND, "script": sid, "archetype_id": arch_id},
        clock=clock,
    )
    return a


def request_all(session: Session, *, clock: Clock) -> list[dict[str, Any]]:
    """Ask for approval of every script in the global defaults that has no current approval."""
    cfg, scripts = global_scripts(session)
    out = []
    for arch_id, arch in sorted(scripts.items()):
        content = script_content(arch_id, arch, cfg)
        before = status(session, arch, content)
        request(session, arch_id, arch, content, clock=clock)
        out.append(
            {"archetype_id": arch_id, "script": subject_id(arch), "status": before, "content": content}
        )
    return out


def _hasher(session: Session, sid: str) -> str | None:
    cfg, scripts = global_scripts(session)
    for arch_id, arch in scripts.items():
        if subject_id(arch) == sid:
            return content_hash(script_content(arch_id, arch, cfg))
    return None


def _on_decided(session: Session, approval: Approval, decision: str, user: User, clock: Clock) -> None:
    record_event(
        session,
        entity_type="approval",
        entity_id=approval.id,
        type="enquiry_script.decided",
        actor_type="user",
        actor_id=user.id,
        payload={"script": approval.subject_id, "decision": decision},
        clock=clock,
    )


register_subject_hasher(KIND, _hasher)
register_approval_effect(KIND, _on_decided)
