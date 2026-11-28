# Campaign cost audit: where to cut AI and API spend (29 Nov 2026)

This is a read-only audit: nothing in the code was changed. Figures are marked as one of:
- **measured**: from the live Costs page, or from `adapter_calls` in the local databases;
- **price table**: from the prices written in the code, which are vendor claims re-checked on 8–9 Nov;
- **estimate**: my arithmetic, with the assumptions stated.

## 1. Summary

- **AI is not the biggest cost, but it is the one that grows with every campaign.** The live demo campaign (42 companies, part of the pipeline) has cost **$1.27 in AI so far** (measured, 136 calls).
  - The Qualifier is 68% of that: $0.86, 106 calls.
  - The Copywriter is 24%: $0.31 from only 16 calls.
- **The Copywriter will dominate once messages are written at volume.** About $0.02 per AI call (measured), and 1–3 calls per message (write, up to two rewrites, humanize). That makes it roughly **60% of a campaign's AI bill** (estimate).
- **Input dominates AI cost.**
  - 712.6k tokens cost $1.26 on gpt-5.4 (measured), an average of $1.77 per million tokens.
  - At $1.25 in / $10 out, that means about 94% of tokens are input and about two thirds of the cost is input.
  - Every call sends the agent's whole playbook: 3.4k–7.6k tokens (measured, see the table in §3).
- **Our cost figures may be too high.** OpenAI automatically discounts a repeated prompt prefix (cached input). Our metering never reads the cached-token count, so it charges every input token at full price.
- **Fixed monthly subscriptions will outweigh per-campaign spend:**
  - Unipile: from USD 55 a month.
  - A contact-data vendor: about USD 49–70 a month.
  - The inboxes, and the VPS.
  - Data services read **$0** so far because the demo used fixtures. Real numbers arrive with the first live campaign.

## 2. Estimated cost of one campaign today

Assumptions:
- 100 companies mapped, 40 researched (P1/P2), 3 people each;
- 120 first messages plus 120 follow-ups;
- 15 replies;
- all on OpenAI gpt-5.4, as configured.

| Item | Basis | Per campaign |
|---|---|---|
| Market Mapper AI | measured: 5 calls, $0.09 | ~$0.10 |
| Qualifier AI | measured: $0.02 per company | ~$2.00 |
| Proxy Researcher AI | plan (strong) + review coding (fast) | ~$0.15 |
| Buyer Mapper AI | fast tier, measured under $0.01 for 9 calls | ~$0.05 |
| Company summary AI | 1 strong call per researched company | ~$0.80 |
| **Copywriter AI** | $0.02 per call × 1.5–3 calls × 240 messages | **~$7–14** |
| Conversation Manager AI | about 2 strong calls per reply | ~$1 |
| Google Places | discovery is ID-only (free); details mask is Enterprise, 1,000 free a month, then $35 per 1,000 requests of up to 20 places | $0 inside the free tier, ~$0.20 past it |
| Place details (Proxy Researcher) | $0.025 per request estimate (code), free tier first | $0–1 |
| Google reviews | Apify $0.0005 per review, Outscraper $0.003 per review (price table), × reviews fetched × 40 | Apify ~$2 at 100 reviews each; Outscraper ~$12 |
| Email verification | NeverBounce $0.008 per check (price table) × ~150 | ~$1.20 |
| **Variable total** | | **~$15–30** |
| Fixed per month | Unipile USD 55+, contact vendor USD 49–70, Mailpool inboxes, VPS | **USD 150+ a month** whatever the volume |

The Copywriter range is wide because of rewrites. Every draft that fails its self-check costs another strong call.

## 3. Ranked cuts

Each cut lists:
- the expected saving;
- the risk to quality;
- **whether a re-test is needed.**

On re-tests:
- A pass is tied to the generation chain and models (`config_hash`), not to which tier a task uses or how hard the model thinks. A cut that changes behaviour without changing the hash would slip past the gate, so it needs a deliberate re-test.
- With `LLM_CHAIN=gemini` both tiers are `gemini-3.5-flash`. So **a Gemini re-test cannot show the effect of a tier or reasoning change made for OpenAI**. Those cuts need one OpenAI run per agent, about $1–2 each.

| # | Cut | Saving | Quality risk | Re-test |
|---|---|---|---|---|
| 1 | **Meter cached tokens and help the cache hit.** Read `usage.input_tokens_details.cached_tokens` in `llm/providers/openai_provider.py` and price it at OpenAI's cached rate. Add a per-agent `prompt_cache_key`. Keep the playbook first and per-call text last, which `instructions=system` already does. | Shows the true bill. Raises the share of input billed at the cached rate, and input is about two thirds of AI cost. Measure before claiming a number. | None: same prompt, same answer | **No** |
| 2 | **Fewer Copywriter rewrites.** Fix the top first-pass self-check failures (`services/copywriter_failures.py` already counts them) as part of the Copywriter retraining (project 4). | Each avoided rewrite saves one strong call, about $0.02. Up to half of Copywriter spend if most drafts now need a rewrite. | Lower: better first drafts | Folded into the project 4 re-test |
| 3 | **Send only the rules a task needs**, not the whole playbook. `prompt_context(max_rules)` exists, but it would need selection by task. | 2–6k input tokens per call | Medium: a missing rule could be broken. The send gates still enforce locked rules in code. | **Yes, OpenAI** |
| 4 | **Qualifier extraction on the fast tier** (`extract_signals`, `judge_signals`, `classify_offer`). gpt-5.4-mini is 5× cheaper (price table). Buyer Mapper extraction already runs on fast. | Up to about 80% of those calls; the Qualifier is 68% of AI spend so far | Medium: weaker reading of signals. The verbatim-excerpt check (agent.py:304-345) still drops anything not on the page. | **Yes, OpenAI** |
| 5 | **Lower the reasoning effort for extraction and classification tasks.** The code sets none, so the model's default applies, and reasoning tokens are billed as output. | Part of the output third of AI cost | Low to medium | **Yes, OpenAI** |
| 6 | **Reviews: stay on Apify** (6× cheaper than Outscraper) **and cap reviews per company.** `reviews.window_months: 12` limits by date, not count. | About $10 per campaign against Outscraper | Low: a reply rate is stable after a few dozen reviews | No (defaults change, owner decision) |
| 7 | **Keep Google Places inside the free tier.** Discovery is already ID-only (free). The details mask is Enterprise only because it needs phone, website and rating count. Watch the 1,000 free Enterprise requests a month. | $0 for normal campaigns | None | No |
| 8 | **Fixed subscriptions only while a campaign needs them.** Buy the contact-data vendor month only when the Contact Finder has named people to look up; review Unipile seats monthly. | The largest absolute saving: USD 50–100 a month | None | No |
| 9 | **Set the AI budget cap to the real need.** `LLM_MONTHLY_BUDGET_USD` is $50; set it per month from the forecast on the Costs page. | Stops runaway spend | A campaign stalls when the cap is reached | No |

## 4. Metering gaps found

- **Cached input tokens are not read**, so the AI cost shown is an upper bound (cut 1).
- **Data services show $0 on the live site** because the demo used fixtures. Places, reviews and the verifier have meters (`places_google.py:211/248`, `reviews_apify.py:128`, `email_verifier_neverbounce.py:105`). Their first real numbers arrive with the first live campaign.
- **Fixed subscriptions are not on the Costs page.** The Analyst's cost KPI has an `unverified_cost_items` list but no entry for monthly subscriptions.

## 5. Owner decisions

1. **Cuts 3, 4 and 5 each need one OpenAI re-test**, about $1–2 per agent, because Gemini cannot show their effect. Worth it for the Qualifier and Copywriter, which are about 90% of AI spend.
2. A **cap on reviews per company** (cut 6). This is a `defaults.yaml` change, so it becomes a new Proxy Researcher playbook version.
3. **When to buy the contact-data vendor**, and which one (cut 8). Prices are in `agents/contact_finder/defaults.yaml`.
4. Whether to **add fixed monthly subscriptions to the Costs page**.

**Recommended order:**
1. Cut 1: free, no re-test, and it tells us the real bill.
2. Cut 2: inside project 4.
3. Cuts 6 and 8: no AI change.
4. Then 4 → 5 → 3, measured one at a time against the real bill from cut 1.
