# Running Paralax on a server (24/7)

One small server runs everything with Docker Compose (PROJECT_CONTEXT decision #3): the dashboard, the worker,
the scheduler, WhatsApp (WAHA), Postgres, HTTPS (Caddy) and nightly backups. Same code as the laptop.

Recommended: **Hetzner Cloud CX33** (4 vCPU, 8 GB RAM), Ubuntu 24.04, Germany or Finland, with Hetzner backups
on. About €9 a month plus 20% for backups (prices checked 12 Nov 2026; they rose twice in 2026, check before
ordering). The team works from India; the dashboard shows India time (`DEFAULT_TIMEZONE=Asia/Kolkata`). Sending
windows are unchanged: they follow the recipient (UAE companies: Dubai time), and STOP works at any hour, which is
why the server stays on around the clock.

## 1. Server and domain (once)

1. Create the server with your SSH key (no password login). Turn on Hetzner backups.
2. Point a DNS **A record** for the dashboard name (for example `os.yourdomain.com`) at the server's IPv4.
3. On the server, as root:

   ```bash
   apt-get update && apt-get -y upgrade
   curl -fsSL https://get.docker.com | sh            # Docker Engine + the compose plugin
   ufw allow OpenSSH && ufw allow 80/tcp && ufw allow 443/tcp && ufw --force enable
   adduser --disabled-password paralax && usermod -aG docker paralax
   ```

   Docker publishes only ports 80 and 443 (Caddy). Postgres, WAHA and the app are on the private network.

## 2. Code and settings

```bash
su - paralax
git clone https://github.com/ParalaxAI/paralax-outreach-os.git app && cd app   # private: use a deploy key
cp .env.example .env && chmod 600 .env && nano .env
```

In `.env` set at least: `PARALAX_ENV=prod` (the compose file also forces it), `SECRET_KEY`, `SUPPRESSION_SALT`
(**the same value as on the laptop**, or the do-not-contact list stops matching), `ADMIN_EMAIL`, `ADMIN_PASSWORD`,
`POSTGRES_PASSWORD`, `PARALAX_DOMAIN`, `DEFAULT_TIMEZONE=Asia/Kolkata`, `OPENAI_API_KEY`, the WAHA block
(`WAHA_API_KEY`, `WAHA_DASHBOARD_PASSWORD`, `WAHA_WEBHOOK_SECRET`), `OWNER_TEST_WHATSAPP`,
`PARALAX_NEVER_SEND_FROM`, and the alert Gmail settings. `DATABASE_URL` and `WAHA_BASE_URL` are set by the compose
file; leave them out. Generate random values with `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`.
Secrets live only in this file: never in git, logs or chat.

## 3. Start

```bash
docker compose --env-file .env -f deploy/server/docker-compose.yml up -d --build
docker compose --env-file .env -f deploy/server/docker-compose.yml ps        # all "running"/"healthy"
docker compose --env-file .env -f deploy/server/docker-compose.yml run --rm web paralax seed-admin
```

`migrate` runs on every start and exits. Open `https://<PARALAX_DOMAIN>` and sign in. The site starts in testing
mode (go-live hold); nothing reaches a company until an admin types GO LIVE on Home.

Tip: `alias pc='docker compose --env-file .env -f deploy/server/docker-compose.yml'` (then `pc ps`, `pc logs -f worker`).

## 4. Move the laptop's data (once, optional)

1. On the laptop: stop the worker and scheduler, then copy `var/paralax.db` to the server
   (`scp var/paralax.db paralax@SERVER:app/var/`).
2. On the server, with the stack running (so the database exists and is migrated) but before anyone uses it:

   ```bash
   pc stop web worker scheduler
   pc run --rm -v "$PWD/var:/app/var" -v "$PWD/scripts:/app/scripts" web \
     python scripts/copy_sqlite_to_postgres.py sqlite:///var/paralax.db \
     "postgresql+psycopg://paralax:$(grep ^POSTGRES_PASSWORD= .env | cut -d= -f2-)@db:5432/paralax"   # dry run
   # the same command with --yes at the end copies; it refuses if the target already has data
   pc start web worker scheduler
   ```

   Seed the admin **after** the copy (or skip it if the laptop's users came across).

## 5. WhatsApp

Link the number again on the server: dashboard, Accounts, "Connect a number", scan the QR. The laptop's session
does not move. WhatsApp sees a data-centre connection; pacing and warm-up rules apply as before.

## 6. Backups and restore

- Nightly at 03:00 India time the `backup` service writes `paralax-YYYYMMDD-HHMMSS.dump` (checked, newest 14 kept)
  into the `backups` volume. Hetzner's server backups cover the whole disk on top.
- Off-site copy (recommended): copy the newest dump off the server daily, for example with `rclone` to a storage
  bucket, from a cron job on the host:
  `docker run --rm -v paralax_backups:/b alpine ls -1t /b | head -1` shows the newest file.
- Restore into a fresh database:

  ```bash
  pc stop web worker scheduler
  pc exec db dropdb -U paralax paralax && pc exec db createdb -U paralax paralax
  docker run --rm --network paralax_default -v paralax_backups:/b -e PGPASSWORD=... postgres:17 \
    pg_restore -h db -U paralax -d paralax /b/paralax-YYYYMMDD-HHMMSS.dump
  pc start web worker scheduler
  ```

## 7. Updates

```bash
git pull && pc up -d --build      # migrations run automatically; the outbox never resends after a restart
```

## 8. Watching it

- The dashboard's health line and System health (Control desk on Home) show the worker and scheduler heartbeats.
- Alert emails go out once the alert Gmail app password is set.
- A free external uptime check on `https://<PARALAX_DOMAIN>/login` emails you if the whole server is down.
- Logs: `pc logs -f web worker scheduler waha` (prompts and secrets are never logged).
