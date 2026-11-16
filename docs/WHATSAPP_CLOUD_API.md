# WhatsApp Cloud API (Meta): set-up and what is built

Owner decision, 16 Nov 2026: build the official route, for Paralax's own outreach and for clients (we are a Meta
Tech Provider). WAHA stays the default for the existing number; this is a second provider, `cloud`.

## What is built
- `adapters/impl/whatsapp_cloud.py`: the sender (text, templates, health, messaging tier) and the Graph API client.
- `web/routes/whatsapp_cloud.py`: `GET` handshake and signed `POST` at `/webhooks/whatsapp-cloud`.
- `orchestrator/cloud_events.py`: inbound replies and delivery statuses, through the same locked path as WAHA
  (only chats we started are kept, STOP suppresses everywhere, redeliveries are stored once).
- Tests: `tests/integration/test_whatsapp_cloud.py` (against a mock transport, never Meta).

## Not exercised against live Meta yet
Every path and error code comes from Meta's documentation. Run one real template send to your own phone before
relying on it.

## Meta's rules the adapter does not hide
- Free text only inside the 24-hour window after the person writes. Outside it, `send_template` with an approved
  template. A closed window raises `Permanent("... template required")`.
- Business-started chats need the person's opt-in (Meta policy). The compliance pack's first-touch rules still apply.
- No chat list exists: replies arrive only by webhook.

## Set-up
1. In Meta Business, create the app, add the WhatsApp product, and a number (phone number id).
2. `.env`: `WHATSAPP_CLOUD_ACCESS_TOKEN` (system user), `WHATSAPP_CLOUD_APP_SECRET`,
   `WHATSAPP_CLOUD_VERIFY_TOKEN`; for a client's own WABA, `WHATSAPP_CLOUD_ACCOUNT_TOKENS` as
   `{"<phone_number_id>": "<token>"}`.
3. Webhook in Meta: `https://<domain>/webhooks/whatsapp-cloud`, the same verify token, subscribe to `messages`.
4. Add a `SendingAccount` with `provider = "cloud"` and `provider_account_ref` = the phone number id.

## Still to build
- Embedded Signup (the Tech Provider flow that lets a client connect their own number), which needs a front-end step.
- Template management (create, submit, track approval) and a choice of template per first message.
- A dashboard form to add a Cloud API number (today it is a database row).
