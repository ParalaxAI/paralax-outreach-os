# Owner decisions, 29 Nov 2026: email at the weekend, emails a week per campaign

## E1. Email may go out on Saturday and Sunday

- **Decision.** Email may go out on Saturday and Sunday, 09:00-18:00 Dubai time. Weekend replies by email are also allowed (09:00-21:00).
- **Unchanged.**
  - WhatsApp and LinkedIn keep the weekend ban (G6/G8).
  - The Friday-before-11:30 rule for first messages stays on every channel.
- **Why.** The owner wants about 200 emails a week from one inbox. With weekends that is about 29 a day instead of 40.
- **Risk accepted.** Cabinet Resolution 56/2024 sets hours (09:00-18:00), not days. One commentary reads it as "on weekdays" (UAE pack, open question Q3).
- **Where it is enforced.**
  - The UAE pack's `weekend_channels: ["email"]` (`compliance/uae.py`), used by send gate 8.
  - The send planner (`allowed_predicate`).
  - The Channel Operator's email window (`defaults.yaml`).
- **Not changed.** The agents' own planning still rolls planned dates off the weekend (the Channel Strategist, the Copywriter's waves, the Buyer Mapper's W3 day). Email held back by the weekly number can still go out at the weekend.

## E2. "Emails a week" per campaign replaces per-inbox volumes

- **When it is asked.** The campaign brief asks "Emails a week" only when Email is ticked. The dashboard requires it.
- **How it is used.**
  - The campaign sends at most weekly / 7 emails a day, rounded up, counted in the campaign's time zone. That covers first messages and follow-ups.
  - The rest wait until tomorrow 09:00. Nothing is dropped.
  - Replies to a lead who wrote to us never wait.
  - Code: `orchestrator/sends.py` `_campaign_email_cap` and `orchestrator/pools.py`.
- **Inboxes.**
  - The inbox form no longer asks for a start or maximum. A new inbox sits at the 50-a-day ceiling.
  - The domain's cap grows by 50 per inbox.
  - There is no start-at-5 ramp (overrides CO-025, a default rule). The deliverability risk is accepted by the owner.
  - Health throttling (resting, complaint pauses) still applies.
