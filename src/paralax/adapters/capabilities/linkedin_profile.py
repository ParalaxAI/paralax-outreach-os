"""LinkedIn profile reading (capability ``linkedin_profile``) and the budget wrapper.

Implementations read one profile. They are never handed out bare: ``get_adapter`` wraps every
account-based reader (Unipile, fake) in ``BudgetedProfileReader``, whose ``read_profile`` first calls
``linkedin_budget.reserve_profile_read`` (50-a-day cap per account, one shared activity budget, Sales
Navigator first, approved targets only) and reads through the account it returns. The Apify fallback reads
outside our account; the registry refuses it unless the campaign has an approved
``linkedin_profile.apify_fallback`` decision, and it still only reads approved targets.
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

ACCOUNT_FREE_READERS = frozenset({"apify"})


@runtime_checkable
class LinkedInProfileReader(Protocol):
    def read_profile(self, account_id: str, profile_ref: str) -> dict[str, Any]: ...


class BudgetedProfileReader:
    """The only way callers get a profile reader."""

    def __init__(
        self, inner: Any, *, implementation: str, session: Any, campaign_id: str | None, clock: Any
    ) -> None:
        self.inner = inner
        self.implementation = implementation
        self.session = session
        self.campaign_id = campaign_id
        self.clock = clock

    def read_profile(
        self, profile_ref: str, *, agent: str, lead_id: str, sn_gap: str, job_id: str | None = None
    ) -> dict[str, Any]:
        from paralax.core.clock import SystemClock
        from paralax.orchestrator.linkedin_budget import (
            READING_AGENTS,
            ProfileReadRefused,
            _check_lead,
            reserve_profile_read,
        )

        if self.session is None or not self.campaign_id:
            raise ProfileReadRefused("no_campaign_context", "profile reads need a session and a campaign")
        clock = self.clock or SystemClock()
        if self.implementation in ACCOUNT_FREE_READERS:
            if agent not in READING_AGENTS:
                raise ProfileReadRefused("agent_may_not_read_profiles", agent)
            if not (sn_gap or "").strip():
                raise ProfileReadRefused("sales_navigator_first")
            _check_lead(self.session, campaign_id=self.campaign_id, lead_id=lead_id)
            return self.inner.read_profile("", profile_ref)
        account = reserve_profile_read(
            self.session,
            agent=agent,
            campaign_id=self.campaign_id,
            lead_id=lead_id,
            sn_gap=sn_gap,
            clock=clock,
            job_id=job_id,
        )
        from paralax.orchestrator.errors import ChannelProblem

        try:
            return self.inner.read_profile(account.provider_account_ref or account.id, profile_ref)
        except ChannelProblem as exc:
            # LinkedIn warned, limited or disconnected the account: stop using it NOW (owner, 2 Dec 2026).
            # The callers move on to the next person; the next reserve sees a paused account and refuses.
            from paralax.services.account_controls import pause_for_platform_problem

            pause_for_platform_problem(
                self.session, account, reason=str(exc), clock=clock, actor_id=f"linkedin_read:{agent}"
            )
            raise
