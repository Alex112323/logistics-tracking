#!/bin/sh
set -eu
export KUBECONFIG="$PWD/.exam/kubeconfig"

# Установка только с Docker Compose обходится без Minikube.
if [ ! -f "$KUBECONFIG" ]; then
  exit 0
fi

# Уже остановленный профиль повторно останавливать не нужно.
if ! docker ps --format '{{.Names}}' | grep -qx logistics-exam; then
  exit 0
fi

# Контейнер узла Kubernetes подключали к этим четырём сетям в pods.sh.
for network in api sql cache ingest; do
  if docker ps --filter "network=logistics-exam_$network" --format '{{.Names}}' | grep -qx logistics-exam; then
    docker network disconnect "logistics-exam_$network" logistics-exam
  fi
done
minikube -p logistics-exam stop
