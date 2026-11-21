# Video maker (integrated 16 Nov 2026)

The "Instant Video" tool from the owner's artifact now lives inside the dashboard. It makes a 60-second 9:16 MP4
per company (name and logo painted over pre-rendered base videos or 3D scenes) entirely in the browser.

## How it is used
1. The Copywriter draft is saved; the system picks the video kind from the company's category
   (`services/message_video.py`: dealerships -> `car`, real estate -> `re`; unclear -> no suggestion).
2. In the **message sample approval** each WhatsApp message has a **"Send the video"** tick and a
   **"Make the video"** button (`/video?message=<id>`). The maker opens with the company name and kind filled in.
3. Export (about 25 s for the 2D videos, about a minute for the 3D worlds), then **Attach to the message**. The MP4
   is stored on the message (blob store, SHA-256 checked).
4. At send time the gates see the video as the one attachment a first message may carry, but only if it is
   ticked AND made. Unticked: text only, as before. Ticked but not made (owner decision, 21 Nov 2026): the text
   goes out on its own and `message.sent_without_video` is recorded.
5. The video goes out as a **video message** (never a link) with the message text as its caption: WAHA
   `/api/sendVideo`, or the Meta Cloud API (upload media, then send by media id).

## Rules
- WhatsApp only for now (`content:video_channel_unsupported` on any other channel). Maximum 16 MB (WhatsApp's limit).
- Every other attachment is still blocked in a first message.
- A sent message's video cannot be changed.

## Files
- Code, fonts and vendored libraries (committed): `src/paralax/web/static/video/`.
- **Large assets are NOT in git** (about 163 MB): the two base videos and 18 3D scenes, in `var/video_assets/`
  (`settings.video_assets_dir`). Copy that folder to the server on deploy, e.g. with `deploy/server/push-update.sh`
  or `scp -r var/video_assets <server>:<app>/var/`. Without it the maker shows "Could not load this video".
- The maker has its own Content-Security-Policy (same-origin only, scripts may be inline); the rest of the
  dashboard keeps the strict one.

## Not done yet
- Video on email or LinkedIn.
- The Copywriter does not yet decide per message whether a video is useful: the owner ticks it.
- 3D world kinds are chosen by hand in the maker (the system only suggests `car` or `re`).
