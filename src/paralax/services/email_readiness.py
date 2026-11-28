"""What the email playbook asks for, and what the code actually does about it today.

The Channel Operator's playbook has 20 email rules (CO-020 to CO-039). Email is not in the WhatsApp pilot, so
this has not mattered yet, but turning email on would assume protections that are not all built. This is the
plain list, checked against the code on 14-16 Nov 2026 (CO-022/023/028 updated 23 Nov), so nobody turns email
on thinking they are. Status:
``built`` (enforced in code), ``partly`` (something exists but it does not fully do the job), ``not_built``.
Update it when the code changes; ``tests/unit/test_email_readiness.py`` fails if a rule id is missing."""

from __future__ import annotations

from typing import Any

BUILT, PARTLY, NOT_BUILT = "built", "partly", "not_built"

EMAIL_READINESS: list[dict[str, str]] = [
    {
        "rule": "CO-020",
        "needs": "Never send cold email from the main domain",
        "status": BUILT,
        "detail": "An inbox on a main domain (EMAIL_NEVER_SEND_DOMAINS, default paralaxai.com and "
        "paralaxai.tech) is refused when connected, gets no sending capacity, and is blocked at send time.",
    },
    {
        "rule": "CO-021",
        "needs": "Lookalike domains: our own brand only, honest identity",
        "status": NOT_BUILT,
        "detail": "A convention, not checked by code.",
    },
    {
        "rule": "CO-022",
        "needs": "SPF, DKIM and DMARC pass before the first send",
        "status": BUILT,
        "detail": "The records are looked up in DNS every day (and on demand on the Accounts page or with "
        "paralax email-auth-check). The send gate blocks any real email from a domain missing one.",
    },
    {
        "rule": "CO-023",
        "needs": "List-Unsubscribe header on every cold email; act on any opt-out at once",
        "status": BUILT,
        "detail": "Every email carries List-Unsubscribe; with an HTTPS PUBLIC_BASE_URL it is the "
        "one-click form (RFC 8058, List-Unsubscribe-Post) and pressing it suppresses the person on every "
        "channel at once. A reply that opts out is acted on at once too.",
    },
    {
        "rule": "CO-024",
        "needs": "A new inbox warms 14-21 days and passes a placement test first",
        "status": PARTLY,
        "detail": "A connected inbox sends nothing before its warm-up date (default 14 days), then ramps "
        "from 5 a day by approved steps. In testing mode emails go only to OWNER_TEST_EMAIL. There is no "
        "placement test in Paralax (use the warm-up service's).",
    },
    {
        "rule": "CO-025",
        "needs": "Pre-warmed inboxes still ramp from 5 a day",
        "status": BUILT,
        "detail": "The ramp and clean-day rules apply to every email account.",
    },
    {
        "rule": "CO-026",
        "needs": "Starting volumes: 25 per domain, 30 per inbox",
        "status": PARTLY,
        "detail": "Daily volumes per account and per domain are enforced by the account pools. New domains "
        "and new inboxes both start at 25; the playbook says 30 per inbox.",
    },
    {
        "rule": "CO-027",
        "needs": "Ramp in steps of 5 after 3 clean days",
        "status": BUILT,
        "detail": "Clean days are counted; a raise is only ever a proposal you approve.",
    },
    {
        "rule": "CO-028",
        "needs": "Plain text, no tracking pixel, open tracking off, honest headers",
        "status": BUILT,
        "detail": "The SMTP sender sends plain text with no tracking and no links added by us; non-ASCII "
        "text is quoted-printable. The content check blocks spam signals (shouting, selling phrases, link "
        "shorteners, hidden characters, a fake 'Re:') and the Copywriter rewrites any draft that has them.",
    },
    {
        "rule": "CO-029",
        "needs": "Classify every bounce; suppress hard bounces at once",
        "status": BUILT,
        "detail": "A permanent (5.x.x) bounce marks the contact failed and records a hard bounce; a "
        "temporary (4.x.x) one does not. Both count against the account and show on Analytics.",
    },
    {
        "rule": "CO-030",
        "needs": "Bounce triggers: throttle at 2%, pause at 5%",
        "status": BUILT,
        "detail": "Measured over a rolling 7 days with a minimum sample, in account_health.",
    },
    {
        "rule": "CO-031",
        "needs": "Complaint triggers: one throttles the domain, two rest it",
        "status": BUILT,
        "detail": "In account_health; three complaints in 7 days pause the whole pool.",
    },
    {
        "rule": "CO-032",
        "needs": "Never let a domain approach a 0.3% complaint rate",
        "status": BUILT,
        "detail": "A measurable rate of 0.3% pauses the pool for review.",
    },
    {
        "rule": "CO-033",
        "needs": "Deferrals and rate limits mean slow down, not bounce",
        "status": PARTLY,
        "detail": "The sender recognises policy and rate-limit replies; how each one slows the account is "
        "basic.",
    },
    {
        "rule": "CO-034",
        "needs": "Policy rejections stop the domain until the cause is fixed",
        "status": PARTLY,
        "detail": "A policy rejection is recognised by the sender; stopping the whole domain is not "
        "automatic.",
    },
    {
        "rule": "CO-035",
        "needs": "Check blocklists daily; a listing pauses the domain",
        "status": NOT_BUILT,
        "detail": "Only a stored flag (health.blocklisted) is read when raising volume. Nothing checks "
        "blocklists or sets it.",
    },
    {
        "rule": "CO-036",
        "needs": "Placement test with a seed list before launch and weekly",
        "status": NOT_BUILT,
        "detail": "A stored result (health.placement) is read when raising volume. Nothing runs a test or "
        "sets it. The seed mailbox is for local testing only.",
    },
    {
        "rule": "CO-037",
        "needs": "Stay inside the mailbox provider's own sending limits",
        "status": PARTLY,
        "detail": "The platform-reported limit is respected when the provider reports one; the written "
        "provider limits are not checked.",
    },
    {
        "rule": "CO-038",
        "needs": "Register each domain with Postmaster Tools and feedback loops",
        "status": NOT_BUILT,
        "detail": "A manual step with no check.",
    },
    {
        "rule": "CO-039",
        "needs": "Keep a durable domain pool; do not churn domains",
        "status": NOT_BUILT,
        "detail": "A practice, not enforced.",
    },
]


def email_readiness() -> dict[str, Any]:
    counts = {BUILT: 0, PARTLY: 0, NOT_BUILT: 0}
    for row in EMAIL_READINESS:
        counts[row["status"]] += 1
    return {
        "rules": EMAIL_READINESS,
        "counts": counts,
        "ready_for_live_email": counts[NOT_BUILT] == 0 and counts[PARTLY] == 0,
        "text": (
            f"Of {len(EMAIL_READINESS)} email rules: {counts[BUILT]} are enforced in code, "
            f"{counts[PARTLY]} partly, {counts[NOT_BUILT]} not built. Email is not ready for live sending."
        ),
    }
