#!/bin/sh
set -eu
dc=./scripts/compose
# HTTP 200 на /primary возвращает только текущий лидер.
primary() {
  "$dc" exec -T "$1" curl -sf http://localhost:8008/primary >/dev/null
}

nodes="patroni1 patroni2 patroni3"
old=
for service in $nodes; do
  "$dc" exec -T "$service" curl -sf http://localhost:8008/health >/dev/null
  if primary "$service"; then
    old=$service
  fi
done
if [ -z "$old" ]; then
  echo "В кластере нет лидера, тест остановлен" >&2
  exit 1
fi

# Запоминаем контейнер, чтобы поднять именно его даже при ошибке теста.
id=$("$dc" ps -q "$old")
trap 'docker start "$id" >/dev/null' EXIT
echo "Stopping $old"
start=$(date +%s)
docker stop -t 45 "$id" >/dev/null

# Проверяем все оставшиеся узлы, затем пробуем реальную запись через API.
for attempt in $(seq 1 36); do
  for candidate in $nodes; do
    if [ "$candidate" != "$old" ] && primary "$candidate"; then
      finish=$(date +%s)
      echo "Новый лидер $candidate через $((finish - start)) с"
      sleep 8
      sh tests/scenario.sh
      exit 0
    fi
  done
  sleep 3
done
exit 1
