#!/bin/sh
# Create the server's .env (run from the repository root on the server, as the paralax user).
#
#   sh deploy/server/make-env.sh <dashboard-domain> <admin-email> [existing-env-file]
#
# Without an existing file: copies .env.example and generates every INTERNAL secret (session key, suppression
# salt, database password, WAHA keys, first admin password). With one (e.g. the laptop's .env): keeps its
# values (API keys, SECRET_KEY, SUPPRESSION_SALT, admin login, WAHA keys) and only fills what is missing.
# Server settings are always set: PARALAX_ENV=prod, the domain, India time; the database URL and the WAHA
# address come from the compose file. Nothing secret is printed.
#
# SUPPRESSION_SALT must stay the laptop's value if the laptop's data moves here, and never change afterwards.
set -eu

DOMAIN="${1:?usage: make-env.sh <dashboard-domain> <admin-email> [existing-env-file]}"
ADMIN="${2:?usage: make-env.sh <dashboard-domain> <admin-email> [existing-env-file]}"
SOURCE="${3:-.env.example}"
if [ -f .env ]; then echo ".env already exists: not touching it" >&2; exit 1; fi
[ -f .env.example ] || { echo "run from the repository root" >&2; exit 1; }
[ -f "$SOURCE" ] || { echo "no such file: $SOURCE" >&2; exit 1; }

rand() { head -c 48 /dev/urandom | base64 | tr -d '/+=\n' | head -c 40; }

cp "$SOURCE" .env
chmod 600 .env
sed -i 's/\r$//' .env  # a file saved on Windows

value() { grep "^$1=" .env | tail -n 1 | cut -d= -f2- | sed 's/^["'\'']//; s/["'\'']$//'; }
set_key() {  # KEY=VALUE, replacing an existing line or appending
  if grep -q "^$1=" .env; then
    sed -i "s|^$1=.*|$1=$2|" .env
  else
    echo "$1=$2" >> .env
  fi
}
keep_or() {  # keep a non-empty existing value, else set the given one
  if [ -z "$(value "$1")" ]; then set_key "$1" "$2"; fi
}

# always: this is the server
set_key PARALAX_ENV prod
set_key DATABASE_URL ""
set_key WAHA_BASE_URL ""
set_key WAHA_WEBHOOK_URL ""
set_key PARALAX_DOMAIN "$DOMAIN"
set_key DEFAULT_TIMEZONE Asia/Kolkata
set_key PARALAX_DEV_AUTOLOGIN ""
# secrets: keep existing ones, generate the missing ones
keep_or SECRET_KEY "$(rand)"
keep_or SUPPRESSION_SALT "$(rand)"
keep_or POSTGRES_PASSWORD "$(rand)"
keep_or ADMIN_EMAIL "$ADMIN"
keep_or ADMIN_PASSWORD "$(rand)"
keep_or WAHA_API_KEY "$(rand)"
keep_or WAHA_DASHBOARD_USERNAME paralax
keep_or WAHA_DASHBOARD_PASSWORD "$(rand)"
keep_or WAHA_WEBHOOK_SECRET "$(rand)"

echo "Created .env (readable by this user only). Nothing secret was printed."
echo "Admin login: $(value ADMIN_EMAIL). Read its password yourself on the server: grep '^ADMIN_PASSWORD=' .env"
for k in OPENAI_API_KEY PARALAX_NEVER_SEND_FROM ALERT_GMAIL_APP_PASSWORD OWNER_TEST_WHATSAPP; do
  if [ -z "$(value "$k")" ]; then echo "  still empty: $k"; fi
done
