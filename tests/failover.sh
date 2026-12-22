#!/bin/sh
set -eu
dc=./scripts/compose
since=$(date -u +%Y-%m-%dT%H:%M:%SZ)

# Даже при ошибке теста возвращаем вторую реплику.
trap '"$dc" up -d --no-deps --no-recreate --wait shipment-service-2' EXIT
"$dc" stop shipment-service-2

# Даём HAProxy исключить вторую реплику. Все три ответа должны прийти с api1.
sleep 8
for i in 1 2 3; do
  curl -fsSi --cacert .exam/ca/ca.crt https://localhost:8443/ | grep -i 'x-backend: api1'
done

# Уведомление проходит через Prometheus и Alertmanager. Берём только новые логи.
sleep 60
$dc logs --since "$since" notifier | grep 'TrackingReplicaDown' | grep firing
