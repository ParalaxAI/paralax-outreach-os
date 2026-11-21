# Running Paralax on a server (24/7)

**Live deployment (12 Nov 2026):** Hostinger VPS **KVM 2** (2 vCPU, 8 GB, 100 GB), India, **Ubuntu 26.04 LTS**,
IP `189.72.151.145`, dashboard **https://paralaxai.tech** (also www, and Hostinger's `srv2155148.hstgr.cloud` as a backup address; Let's Encrypt via Caddy; `PARALAX_DOMAIN` lists all three).
App user `paralax`, code in `/home/paralax/app` (sent with `git archive`, no GitHub access on the server), settings
in `/home/paralax/app/.env` (built from the laptop's .env with `make-env.sh`). SSH: keys only (`paralax-deploy`,
private key on the deploying laptop at `~/.ssh/paralax_server`). Started in testing mode (go-live hold engaged).
**Update it:** commit to `main`, then `sh deploy/server/push-update.sh` from the laptop.

One small server runs everything with Docker Compose (PROJECT_CONTEXT decision #3): the dashboard, the worker,
the scheduler, WhatsApp (WAHA), Postgres, HTTPS (Caddy) and nightly backups. Same code as the laptop.

Recommended (owner, 12 Nov 2026: monthly billing, nothing upfront): **Hetzner Cloud CX23** (2 vCPU, 4 GB RAM,
40 GB), Ubuntu 24.04, Nuremberg / Falkenstein / Helsinki; about €6 a month with IPv4 (plus ~20% if Hetzner
backups are on). If CX23 is sold out, CX33 (8 GB, about €9). No browser runs in the image, so 4 GB is enough; the
bootstrap adds a 2 GB swap file as a safety net. Resize later in the Hetzner console without losing data.
The team works from India; the dashboard shows India time (`DEFAULT_TIMEZONE=Asia/Kolkata`). Sending windows
are unchanged: they follow the recipient (UAE companies: Dubai time), and STOP works at any hour, which is why
the server stays on around the clock.

## 1. Server (once)

1. Hetzner console: project **Paralax** → Add server → location as above, image **Ubuntu 24.04**, type
   **Shared vCPU · x86 · CX23**, IPv4 on, **SSH key**: paste the deploy public key (`paralax-deploy`), backups
   optional, name `paralax-1` → Create. Note the IPv4 address.
2. Dashboard address: point a DNS **A record** (for example `os.yourdomain.com`) at the IPv4. No domain yet?
   Use `<ip-with-dashes>.sslip.io` (for example `203-0-113-7.sslip.io`): it resolves to the server and gets a
   real HTTPS certificate. Switch to your own domain later by changing `PARALAX_DOMAIN` and restarting Caddy.
3. Prepare the server (as root, one command; safe to repeat):

   ```bash
   curl -fsSL https://raw.githubusercontent.com/ParalaxAI/paralax-outreach-os/main/deploy/server/bootstrap.sh -o bootstrap.sh  # private repo: copy it with scp instead
   sh bootstrap.sh
   ```

   It installs updates, Docker, the firewall (SSH, 80, 443 only), a 2 GB swap file, automatic security
   updates, and a `paralax` user with your SSH key; password logins are turned off.

### 1b. The same on AWS (EC2) instead

The stack is identical; only the machine differs (owner, 20 Nov 2026: a new AWS account with credits).

1. Pick the region first (top right of the console; Mumbai `ap-south-1` is closest to the team).
2. EC2, **Launch instance**: name `paralax-1`, **Ubuntu Server 24.04**, a type marked "Free tier eligible" if the
   plan restricts sizes, otherwise **t3.medium** (2 vCPU, 4 GB; the system needs at least 4 GB), 30 GB gp3 disk.
   **Key pair:** import the `paralax-deploy` public key (EC2, Key Pairs, Actions, Import) or create a new one and
   keep the downloaded file safe.
3. **Security group:** SSH (22) from "My IP" only, HTTP (80) and HTTPS (443) from anywhere. WAHA's port stays closed.
4. EC2, **Elastic IPs**, Allocate, then Associate it with the instance (a plain public IP changes on every stop).
5. DNS: an A record for the dashboard domain to the Elastic IP (or `<ip-with-dashes>.sslip.io`).
6. Log in as `ubuntu` (`ssh -i <key> ubuntu@<elastic-ip>`), copy `bootstrap.sh` over, and run it as
   `sudo sh bootstrap.sh`. It gives the `paralax` user the same SSH key as `ubuntu`.
7. Continue with sections 2 to 3 as `paralax`. Later updates: `sh deploy/server/push-update.sh paralax@<elastic-ip> <key-file>`.
8. Set a billing alert (Billing, Budgets) before leaving it running.

**One WhatsApp session per number:** do not run this server and another one against the same WhatsApp number at
once (section 5). Move the DNS and the WhatsApp login together, and keep the go-live hold on until you have.

## 2. Code and settings

```bash
su - paralax
git clone git@github.com:ParalaxAI/paralax-outreach-os.git app && cd app   # private repo: add a read-only deploy key
sh deploy/server/make-env.sh <dashboard-domain> <your-admin-email> [laptop.env]   # optional: start from the laptop's .env
nano .env   # add OPENAI_API_KEY; optional: OWNER_TEST_WHATSAPP, PARALAX_NEVER_SEND_FROM, alert Gmail, other keys
```

`make-env.sh` copies `.env.example` and generates every internal secret (session key, suppression salt, database
password, WAHA keys, the first admin password) on the server; nothing is printed or sent anywhere. Read the admin
password yourself with `grep '^ADMIN_PASSWORD=' .env`. **Copying the laptop's data?** Put the laptop's
`SUPPRESSION_SALT` in `.env` before step 4, or the do-not-contact list stops matching. `DATABASE_URL` and
`WAHA_BASE_URL` are set by the compose file. Secrets live only in this file: never in git, logs or chat.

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
  into the `backups` volume, and `blobs-YYYYMMDD-HHMMSS.tar.gz` (checked, newest 3 kept): the stored files.
  The server's own disk backups cover the whole disk on top.
- Stored files (evidence snapshots, company reports, message videos) live in the shared `blobs` volume, mounted
  at `/app/var/blobs` in every app container (21 Nov 2026). Before that each container kept its own copy and a
  deploy lost them; reports and videos made before the first deploy with this volume must be made again.
- Off-site copy (recommended): copy the newest dump off the server daily, for example with `rclone` to a storage
  bucket, from a cron job on the host:
  `docker run --rm -v paralax_backups:/b alpine ls -1t /b | head -1` shows the newest file.
- Restore into a fresh database:

  ```bash
  pc stop web worker scheduler
  pc exec db dropdb -U paralax paralax && pc exec db createdb -U paralax paralax
  docker run --rm --network paralax_default -v paralax_backups:/b -e PGPASSWORD=... postgres:17 \
    pg_restore -h db -U paralax -d paralax /b/paralax-YYYYMMDD-HHMMSS.dump
  # the stored files from the same night
  docker run --rm -v paralax_backups:/b -v paralax_blobs:/blobs alpine     sh -c 'tar -xzf /b/blobs-YYYYMMDD-HHMMSS.tar.gz -C /blobs && chown -R 10001 /blobs'
  pc start web worker scheduler
  ```

## 7. Updates

From the laptop (deploys the committed `main`, stamps the version, rebuilds, restarts; `.env` untouched):

```bash
sh deploy/server/push-update.sh
```

Migrations run automatically; the outbox never resends after a restart. Services keep fixed hostnames, so the
worker and scheduler keep their heartbeat identity across deploys (no false worker-down alerts).

## 8. Watching it

- The dashboard's health line and System health (Control desk on Home) show the worker and scheduler heartbeats.
- Alert emails go out once the alert Gmail app password is set.
- A free external uptime check on `https://<PARALAX_DOMAIN>/login` emails you if the whole server is down.
- Logs: `pc logs -f web worker scheduler waha` (prompts and secrets are never logged).
