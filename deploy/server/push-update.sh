#!/bin/sh
# Deploy the committed `main` branch from a laptop to the server (no GitHub access needed on the server).
#
#   sh deploy/server/push-update.sh [user@host] [ssh-key]
#   defaults: paralax@189.72.151.145 and ~/.ssh/paralax_server
#
# Sends `git archive main` (committed code only; the server's .env is never touched), stamps the revision as
# PARALAX_GIT_SHA (shown on the dashboard and in heartbeats), then rebuilds and restarts. Migrations run on
# start (the `migrate` service); the outbox never resends a message after a restart.
set -eu

HOST="${1:-paralax@189.72.151.145}"
KEY="${2:-$HOME/.ssh/paralax_server}"
cd "$(git rev-parse --show-toplevel)"
REV="$(git rev-parse --short main)"
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "note: uncommitted changes are NOT deployed (only what is committed on main)"
fi

echo "== sending main ($REV) to $HOST"
git archive --format=tar main | ssh -i "$KEY" -o BatchMode=yes "$HOST" '
  set -e
  rm -rf app.new && mkdir app.new && tar -x -C app.new
  cp -p app/.env app.new/.env
  rm -rf app.old && mv app app.old && mv app.new app
'
echo "== building and restarting"
ssh -i "$KEY" -o BatchMode=yes "$HOST" "
  set -e
  cd app
  echo $REV > DEPLOYED_REVISION
  if grep -q '^PARALAX_GIT_SHA=' .env; then sed -i 's/^PARALAX_GIT_SHA=.*/PARALAX_GIT_SHA=$REV/' .env; else echo 'PARALAX_GIT_SHA=$REV' >> .env; fi
  docker compose --env-file .env -f deploy/server/docker-compose.yml up -d --build --remove-orphans 2>&1 | grep -E 'Started|Healthy|Exited|Error|error' || true
  sleep 15
  docker compose --env-file .env -f deploy/server/docker-compose.yml ps -a --format '{{.Service}}: {{.State}} {{.Status}}'
"
echo "== deployed $REV"
