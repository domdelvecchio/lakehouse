#!/bin/sh
# Prepares Superset's metadata database and admin user, then starts the web server.
# Safe on every start: upgrades are idempotent, and the admin password is reset to .env.
set -eu
superset db upgrade
if superset fab list-users 2>/dev/null | grep -q 'username:admin '; then
  superset fab reset-password --username admin --password "$SUPERSET_ADMIN_PASSWORD"
else
  superset fab create-admin --username admin --firstname Lab --lastname Admin \
    --email admin@lakehouse.local --password "$SUPERSET_ADMIN_PASSWORD"
fi
superset init
exec /usr/bin/run-server.sh
