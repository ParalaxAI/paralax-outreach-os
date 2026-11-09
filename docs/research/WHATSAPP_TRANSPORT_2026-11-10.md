# WhatsApp transport options (researched 10 Nov 2026)

Owner asked (10 Nov) to compare transports for WhatsApp only (LinkedIn stays on Unipile) before building. Decision pending with the owner. Whatever is chosen sits behind the existing WhatsApp adapter interface (`adapters/capabilities/chat.py`), with the in-memory fake for tests.

| | Unipile | WAHA (self-hosted) | Evolution API (self-hosted) | Meta WhatsApp Cloud API |
|---|---|---|---|---|
| Cost | €49/month minimum covers up to 10 linked accounts across channels; €5/account/month for accounts 11–50. No per-message fee. | Free (Apache-2.0); every former "Plus" feature, unlimited sessions included, is free from v2026.6.1. Cost is our server. | Free; cost is our server + Postgres/MySQL (+ Redis). | No platform fee; per delivered message. UAE: marketing ≈ $0.0576, utility/service ≈ $0.0157 (unverified: third-party figures). |
| Hosting | None (SaaS) | Docker on our server (Day 7 VPS) | Docker on our server + database | Meta-hosted; needs a Business portfolio, verification, public HTTPS webhook |
| Several numbers | Yes, one linked account per number | Yes, unlimited sessions | Yes, one instance each | New portfolios start capped at 2 numbers; the cap rises to 20 after business verification |
| Replies in | Webhooks (`message_received`) + REST lists (polling works) | Webhooks (`message`, `session.status`, …) + REST | Webhooks (`MESSAGES_UPSERT`, `CONNECTION_UPDATE`, …) or queues | Webhooks only; no inbox list, we store history |
| Logged out / QR | Account status `CREDENTIALS` (needs reconnect), etc.; QR or pairing code via API | `SCAN_QR_CODE`, `FAILED`; since 2026.7 a `reachoutTimelock` signal when WhatsApp quietly restricts new contacts | `CONNECTION_UPDATE` (open/connecting/close), `QRCODE_UPDATED` | No QR; number quality `CONNECTED`/`FLAGGED`, error 131048 spam-restricted |
| Fits our adapter | Very well (existing client) | Very well (pin one engine) | Good (instance-based, Baileys payloads) | Poor: a first message must be an approved **template**; free text only inside 24 h after the customer writes |
| Licence | Proprietary SaaS | Apache-2.0, no feature gates | Apache-2.0 + attribution conditions; from 2.4.0 each instance must be activated against their licence server (phones home with usage and server IP) | Meta Business terms |
| Upkeep | None for us | We pull monthly image updates | Slower releases, open reconnection bugs (higher breakage risk) | Stable, versioned |
| Ban risk for cold first messages | High (unofficial linked device; Unipile itself warns fresh numbers can be blocked after 2–3 new chats) | Same; the timelock signal helps us back off | Same | No ToS problem with the API itself, but Meta's policy requires **prior opt-in**; cold messages drive blocks/reports → number flagged, templates paused, portfolio at risk |

**Recommendation:**
- **Not the Cloud API for cold first messages:** it needs opt-in and approved templates. Keep it for opted-in or inbound flows later.
- **Start on Unipile:** the adapter already fits, there's nothing to host, and 3–5 numbers may fit in the existing €49 plan.
- **Keep WAHA as the self-hosted switch** if cost, data control or vendor lock-in matters; it's now free.
- **Avoid Evolution API:** licence activation, phoning home and reconnection bugs.
- **The ban risk is the same for all three unofficial options:** warmed numbers, a slow ramp, spacing, and auto-pause on reconnect/fail/timelock.

**Not verified from a primary source:**
- UAE Cloud API rates
- Unipile data region and its WhatsApp attendee-ID format
- WAHA memory per session
- whether browser engines reduce blocks
- Evolution 2.4 licensing details

**Sources** (accessed 10 Nov 2026):
- unipile.com/pricing-api
- developer.unipile.com (account-lifecycle, provider-limits, new-messages-webhook, whatsapp)
- github.com/devlikeapro/waha
- waha.devlike.pro (waha-plus, engines, events, blog 2026-6/2026-7)
- github.com/EvolutionAPI/evolution-api (+ releases, LICENSE)
- docs.evolutionfoundation.com.br/licensing
- developers.facebook.com/docs/whatsapp (pricing, messaging-limits, cloud-api/phone-numbers)
- whatsappbusiness.com/policy
- whatsapp.com/legal/terms-of-service
