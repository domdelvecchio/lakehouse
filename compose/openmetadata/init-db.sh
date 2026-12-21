#!/bin/sh
# Creates OpenMetadata's database and user, with the password from .env.
# Runs once, when the om-db volume is first initialised.
set -eu
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" <<EOF
CREATE USER openmetadata_user WITH PASSWORD '${OM_DB_PASSWORD}';
CREATE DATABASE openmetadata_db OWNER openmetadata_user;
EOF
