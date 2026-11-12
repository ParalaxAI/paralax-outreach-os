#!/bin/sh
# Create the server's .env (run from the repository root on the server, as the paralax user).
# Copies .env.example and fills every INTERNAL secret with a fresh random value, so no password ever passes
# through chat. You then add your own keys (OpenAI, alert Gmail, ...) by editing .env.
#
#   sh deploy/server/make-env.sh os.example.com you@example.com
#
# SUPPRESSION_SALT: if you will copy the laptop's database to this server, put the LAPTOP's value in .env
# instead of the generated one, or the do-not-contact list stops matching. It must never change afterwards.
set -eu

DOMAIN="${1:?usage: make-env.sh <dashboard-domain> <admin-email>}"
ADMIN="${2:?usage: make-env.sh <dashboard-domain> <admin-email>}"
if [ -f .env ]; then echo ".env already exists: not touching it" >&2; exit 1; fi
[ -f .env.example ] || { echo "run from the repository root" >&2; exit 1; }

rand() { head -c 48 /dev/urandom | base64 | tr -d '/+=\n' | head -c 40; }

cp .env.example .env
chmod 600 .env
set_key() {  # set KEY=VALUE, replacing the example line (or appending it)
  if grep -q "^$1=" .env; then
    sed -i "s|^$1=.*|$1=$2|" .env
  else
    echo "$1=$2" >> .env
  fi
}
set_key PARALAX_ENV prod
set_key DATABASE_URL ""
set_key SECRET_KEY "$(rand)"
set_key SUPPRESSION_SALT "$(rand)"
set_key POSTGRES_PASSWORD "$(rand)"
set_key PARALAX_DOMAIN "$DOMAIN"
set_key DEFAULT_TIMEZONE Asia/Kolkata
set_key PARALAX_DEV_AUTOLOGIN ""
set_key ADMIN_EMAIL "$ADMIN"
set_key ADMIN_PASSWORD "$(rand)"
set_key WAHA_API_KEY "$(rand)"
set_key WAHA_DASHBOARD_USERNAME paralax
set_key WAHA_DASHBOARD_PASSWORD "$(rand)"
set_key WAHA_WEBHOOK_SECRET "$(rand)"

echo "Created .env (readable by this user only). Secrets were generated and are NOT printed."
echo "First admin login: $ADMIN. To see its password, run this yourself on the server (never paste it in chat):"
echo "  grep '^ADMIN_PASSWORD=' .env"
echo "Then add your own keys: nano .env  (OPENAI_API_KEY at least; OWNER_TEST_WHATSAPP, alert Gmail if wanted)"
