#!/bin/sh
set -eu
# Frontend подключён только к своей сети. Нет интерфейсов SQL, AMQP, API и Redis.
id=$(./scripts/compose ps -q frontend-service)
networks=$(docker inspect --format '{{range $name, $_ := .NetworkSettings.Networks}}{{$name}}{{end}}' "$id")
echo "frontend-service: $networks"
test "$networks" = logistics-exam_frontend

# Python читает проверку со стандартного ввода и открывает TCP-соединение
# из того контейнера, в котором запущена команда.
./scripts/compose exec -T shipment-service python - pg-router 5432 allow < tests/firewall.py
./scripts/compose exec -T shipment-service python - pg-router 5672 reject < tests/firewall.py

./scripts/compose exec -T event-worker python - mq-router 5672 allow < tests/firewall.py
./scripts/compose exec -T event-worker python - mq-router 5432 reject < tests/firewall.py

./scripts/compose exec -T outbox-dispatcher python - pg-router 5432 allow < tests/firewall.py
./scripts/compose exec -T outbox-dispatcher python - mq-router 5672 allow < tests/firewall.py

./scripts/compose exec -T shipment-service python - identity-router 8081 allow < tests/firewall.py
./scripts/compose exec -T notification-service python - identity-router 8081 allow < tests/firewall.py
./scripts/compose exec -T auth-service python - identity-router 8081 reject < tests/firewall.py
./scripts/compose exec -T event-worker python - pg-router 5432 allow < tests/firewall.py

# В столбце pkts видно, сколько пакетов попало под каждое правило.
./scripts/compose exec -T haproxy iptables -vnL TRACKING
