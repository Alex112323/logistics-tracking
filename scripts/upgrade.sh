#!/bin/sh
set -eu
umask 077
dc=./scripts/compose

# На чистом или уже обновлённом стенде не останавливаем работающие сервисы.
ready=$("$dc" exec -T backup-scheduler psql -d postgres -Atc "
  SELECT EXISTS (SELECT FROM pg_database WHERE datname='logistics')
     AND NOT EXISTS (SELECT FROM pg_database WHERE datname='auth_db')")
if [ "$ready" != t ]; then
  echo "Перенос уже начат или исходной базы нет. Используйте make exam." >&2
  exit 1
fi

# Один переход со старой версии logistics-exam. Останавливаем вход и писателей.
"$dc" stop waf outbox-dispatcher event-worker
for service in tracking-service tracking-service-2; do
  id=$(docker ps -q --filter label=com.docker.compose.project=logistics-exam \
    --filter "label=com.docker.compose.service=$service")
  if [ -n "$id" ]; then
    docker stop "$id"
  fi
done

# Прежние поды больше не получат трафик. Новые можно включить через make pods.
sh scripts/targets.sh init
file=".exam/logistics-$(date -u +%Y%m%dT%H%M%SZ).dump"
"$dc" exec -T backup-scheduler pg_dump -Fc -d logistics > "$file"
"$dc" exec -T backup-scheduler pg_restore -l < "$file" >/dev/null
echo "Сохранена копия $file"
"$dc" stop prometheus backup-scheduler
"$dc" up -d --no-build
