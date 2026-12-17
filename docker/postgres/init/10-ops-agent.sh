#!/bin/sh
# Runs once, on first start with an empty data volume.
# Creates a non-superuser application role that owns the demo and test databases.
set -eu

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
    --set=app_password="$OPS_AGENT_DB_PASSWORD" <<'SQL'
CREATE ROLE ops_agent LOGIN PASSWORD :'app_password' NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE DATABASE ops_agent OWNER ops_agent;
CREATE DATABASE ops_agent_test OWNER ops_agent;
REVOKE ALL ON DATABASE ops_agent FROM PUBLIC;
REVOKE ALL ON DATABASE ops_agent_test FROM PUBLIC;
SQL
