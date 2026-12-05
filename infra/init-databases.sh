#!/bin/sh
set -eu
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres --set=access_password="$ACCESS_DB_PASSWORD" --set=placement_password="$PLACEMENT_DB_PASSWORD" <<'SQL'
SELECT format('CREATE ROLE access_app LOGIN PASSWORD %L', :'access_password') \gexec
SELECT format('CREATE ROLE placement_app LOGIN PASSWORD %L', :'placement_password') \gexec
CREATE DATABASE access_db OWNER access_app;
CREATE DATABASE placement_db OWNER placement_app;
REVOKE CONNECT ON DATABASE access_db FROM PUBLIC;
REVOKE CONNECT ON DATABASE placement_db FROM PUBLIC;
GRANT CONNECT ON DATABASE access_db TO access_app;
GRANT CONNECT ON DATABASE placement_db TO placement_app;
SQL
