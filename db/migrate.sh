#!/bin/sh
set -eu
umask 077

until psql -Atc "SELECT NOT pg_is_in_recovery()" | grep -qx t; do
  sleep 2
done
psql -v ON_ERROR_STOP=1 -f /db/init.sql

# Старые данные переносим один раз, отдельно для каждой БД.
# CSV лежат на tmpfs мигратора. Исходная база logistics остаётся без изменений.
cd /tmp
legacy=$(psql -Atc "SELECT EXISTS(SELECT FROM pg_database WHERE datname='logistics')")
for service in auth shipment notification; do
  database="${service}_db"
  imported=$(psql -d "$database" -Atc "SELECT to_regclass('public.split_completed') IS NOT NULL")
  copy=false
  if [ "$legacy" = t ] && [ "$imported" = f ]; then
    copy=true
    case "$service" in
      auth)
        psql -v ON_ERROR_STOP=1 -d logistics <<'SQL'
\copy (SELECT id,username,hashed_password,role,is_active,created_at FROM users) TO 'users.csv' CSV
SQL
        ;;
      shipment)
        psql -v ON_ERROR_STOP=1 -d logistics <<'SQL'
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
\copy (SELECT tracking_no,status,client_id,updated_at,COALESCE((to_jsonb(s)->>'revision')::bigint,row_number() OVER ()) FROM shipments s) TO 'shipments.csv' CSV
\copy (SELECT id,event_type,payload,created_at,published,published_at,COALESCE((to_jsonb(o)->>'available_at')::timestamptz,created_at) FROM outbox o) TO 'outbox.csv' CSV
COMMIT;
SQL
        ;;
    esac
  fi
  psql -v ON_ERROR_STOP=1 -d "$database" --single-transaction -v import_legacy="$copy" \
    -f "/db/$service.sql" -c 'CREATE TABLE IF NOT EXISTS split_completed (created_at timestamptz DEFAULT now())' \
    -f /db/grants.sql
done
