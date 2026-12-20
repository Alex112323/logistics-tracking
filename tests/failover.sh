#!/bin/sh
set -eu
dc=./scripts/compose
since=$(date -u +%Y-%m-%dT%H:%M:%SZ)

# Смотрим, куда сейчас направляет трафик HAProxy.
if grep -qF 172.29.85.20 .exam/targets/api.env; then
  export KUBECONFIG="$PWD/.exam/kubeconfig"
  scale() { kubectl --context logistics-exam -n tracking scale statefulset/tracking --replicas="$1"; }
  trap 'scale 2' EXIT
  scale 1
else
  id=$("$dc" ps -q shipment-service-2)
  trap 'docker start "$id"' EXIT
  docker stop "$id"
fi

# Даём HAProxy исключить вторую реплику. Все три ответа должны прийти с api1.
sleep 8
for i in 1 2 3; do
  curl -fsSi --cacert .exam/ca/ca.crt https://localhost:8443/ | grep -i 'x-backend: api1'
done

# Уведомление проходит через Prometheus и Alertmanager. Берём только новые логи.
sleep 60
$dc logs --since "$since" notifier | grep 'TrackingReplicaDown' | grep firing
