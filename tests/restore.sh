#!/bin/sh
set -eu
umask 077

# Проверяем все три дампа именно из текущего запуска.
dir=$(./scripts/compose exec -T backup-scheduler sh /backup.sh once)
mkdir -p .exam/restore
for database in auth_db shipment_db notification_db; do
  ./scripts/compose exec -T backup-scheduler cat "$dir/$database.dump" > ".exam/restore/$database.dump"
  test -s ".exam/restore/$database.dump"
done

# PostgreSQL временный, без сети. Дампы передаём архивом через stdin.
tar -C .exam/restore -cf - auth_db.dump shipment_db.dump notification_db.dump |
docker run -i --rm --network none --tmpfs /var/lib/postgresql/data:uid=999,gid=999,mode=0700 \
  --user postgres postgres:16-bookworm sh -ec '
  cd /tmp
  tar -xf -
  initdb -D "$PGDATA" >/dev/null
  pg_ctl -D "$PGDATA" -o "-c listen_addresses=" -w start >/dev/null
  for database in auth_db shipment_db notification_db; do
    createdb "$database"
    pg_restore --exit-on-error --no-owner --no-acl -d "$database" "$database.dump"
  done
  psql -v ON_ERROR_STOP=1 -d auth_db -c "SELECT count(*) AS users FROM users"
  psql -v ON_ERROR_STOP=1 -d shipment_db -c "SELECT count(*) AS shipments FROM shipments; SELECT count(*) AS history FROM status_history; SELECT count(*) AS events FROM outbox"
  psql -v ON_ERROR_STOP=1 -d notification_db -c "SELECT count(*) AS notifications FROM notifications; SELECT count(*) AS processed FROM processed_events"
  pg_ctl -D "$PGDATA" -w stop >/dev/null
'
