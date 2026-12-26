#!/bin/sh
# Loads the Polaris credentials of the engineer, analyst, bi and ai principals (saved by polaris-setup) into the
# environment the catalog files read, then starts Trino.
set -eu
load() { # load PRINCIPAL PREFIX
  . "/run/polaris-creds/$1.env"
  export "$2_CLIENT_ID=$POLARIS_CLIENT_ID" "$2_CLIENT_SECRET=$POLARIS_CLIENT_SECRET"
}
load engineer ENGINEER
load analyst ANALYST
load bi BI
load ai AI
unset POLARIS_CLIENT_ID POLARIS_CLIENT_SECRET
exec /usr/lib/trino/bin/launcher run --etc-dir /etc/trino
