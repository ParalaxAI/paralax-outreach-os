# Home as an office: agents as employees (design, 12 Nov 2026)

Owner request (12 Nov): one Home page that shows every agent as an employee at a desk in an office, grouped into
teams. Clicking an employee opens that agent's own dashboard over half of the page: what it is doing, what it has
done, how it performs. Look and feel of the owner's isometric-office reference screenshots (our own art, not a copy).
3D (three.js), but lightweight.

## Decisions (owner, 12 Nov)

- **Home becomes the office.** Today's Home content is built into the office: approvals show as bubbles over
  the employee whose work needs signing off; a wall screen shows the funnel; a "Lead Vault" shows stored
  companies/leads; a wall board shows replies to take over. GO LIVE, the emergency stop, system health and the
  attention lists live in a **Control desk** drawer on Home (GO LIVE stays on Home, admin only, typed GO LIVE).
- **Teams (3):**
  - Manager: Analyst.
  - Lead generation (7): Market Mapper, Qualifier, Proxy Researcher, Report Builder, Buyer Mapper, Contact
    Finder, Person Profiler.
  - Outreach (4): Channel Strategist, Copywriter, Channel Operator, Conversation Manager.
- **Approach B: three.js 3D, kept light.** Vendored core three.js 0.170.0 (CSP is `'self'` only). Orthographic
  isometric camera, primitive low-poly shapes with shared materials and geometries, no shadow maps or
  post-processing, render on demand (no continuous loop), animations only for working employees at ~24 fps,
  everything paused when the tab is hidden, pixel ratio capped at 1.5. Labels and bubbles are HTML overlays.
- **Fallback:** without WebGL, or on a phone-width screen (700 px or less, where a 3D room is too small to tap),
  the same page shows a 2D grid of team desks with the same statuses and links. It is server-rendered and is
  what the tests check. With reduced motion requested, the 3D office stays but nothing moves (no typing, no
  camera glide, no pulsing dots).

Budget: under 250 KB of JS over the network (three.js is ~172 KB gzipped; static files are gzip-compressed),
~0% CPU when idle, under 60 MB of tab memory, office visible within 1 s locally, state refresh every 10 s as one
small JSON request (paused when hidden).

## Employees

Each agent has a first name (one dict in `services/office.py`, renameable) and shows "Name · Role". The Channel
Operator has no AI code yet; its desk shows the sending work that runs on fixed rules (message sends, account
health) and is marked "rules only, no AI yet".

Status (dot colour): problem (dead job, or a failure in the last 24 h) > waiting on you (pending approval or
decision) > working (running job, or queued and due) > idle.

Work is attributed to a desk by job kind (`agent.<name>`; `message.send`/`accounts.health` → Channel Operator;
`inbox.poll`/`chat.poll`/`conversation.*` → Conversation Manager; `analyst.review`, `pipeline.*`,
`research.start` → Manager) and by event actor id the same way. Approvals: brief → Manager, research_plan →
Proxy Researcher, target_list → Report Builder, message_sample → Copywriter, escalation → Conversation Manager,
decision → the agent that proposed it (`Decision.agent`). Open human tasks → Conversation Manager.

## Employee dashboard (half-page panel)

Opened by clicking an employee or name tag; also a link (`/?agent=<name>`) that renders server-side, so it works
without JS. Sections: **Now** (status and what it is doing in plain words), **Needs you** (approvals and decisions
with links), **Work done** (today / 7 days / all: done, failed, waiting, queued; recent jobs with plain errors),
**Recent activity** (its events), **Performance** (its KPI cards from the Analyst for the active campaign, as the
Results page shows them, and its last real-model test), **Knowledge** (playbook version, sources by strength,
test cases, links to the playbook files).

## Pieces

- `services/office.py`: teams, names, attribution, `office_state()` (all desks + office counters) and
  `agent_dashboard()` (one panel). Read-only.
- `web/routes/home.py`: `/` (office), `/office/state.json`, `/office/agent/{name}` (panel fragment).
- `templates/home.html` (office + control desk), `templates/office_panel.html`.
- `static/office/office.js` (scene + overlays + polling), `static/office/office.css`.
- Static files served with gzip (static mount only, so no compression of pages that carry CSRF tokens).

## Not changed

Approvals, GO LIVE, kill switches, gates and sending behave exactly as before; the office only reads and links.
The Agents page stays (the panel links to it and to the playbooks).
