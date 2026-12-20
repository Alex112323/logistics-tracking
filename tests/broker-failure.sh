#!/bin/sh
set -eu
id=$(./scripts/compose ps -q rabbitmq1)
# Узел вернётся в кластер при выходе из скрипта.
trap 'docker start "$id" >/dev/null' EXIT
docker stop "$id" >/dev/null
# Даём клиентам время переподключиться к оставшимся узлам.
sleep 12
sh tests/scenario.sh
