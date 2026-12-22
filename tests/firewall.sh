#!/bin/sh
set -eu
dc=./scripts/compose

# Аргументы — исходный сервис, получатель, порт и ожидаемый результат.
probe() {
  "$dc" exec -T "$1" python - "$2" "$3" "$4" < tests/firewall.py
}

# Один и тот же HAProxy принимает соединения только из нужной сети.
probe shipment-service pg-router 5432 allow
probe shipment-service pg-router 5672 reject
probe auth-service pg-router 5432 allow
probe shipment-service identity-router 8081 allow
probe notification-service identity-router 8081 allow
probe auth-service identity-router 8081 reject
probe outbox-dispatcher mq-router 5672 allow
probe event-worker mq-router 5672 allow
probe event-worker mq-router 5432 reject

# У клиента за пределами сети Docker нет маршрута даже при известном IP.
probe shipment-service 172.29.87.10 6379 allow
probe auth-service 172.29.87.10 6379 isolated
probe notification-service 172.29.87.10 6379 isolated
probe shipment-service 172.29.83.2 5672 isolated

# В образе фронтенда вместо Python есть BusyBox с утилитой nc.
"$dc" exec -T frontend-service sh -ec '
  for endpoint in "172.29.82.2 5432" "172.29.87.10 6379" "172.29.83.2 5672"; do
    if nc -z -w 2 $endpoint; then
      echo "Неожиданный доступ из Frontend к $endpoint"
      exit 1
    else
      test "$?" -eq 1
      echo "Frontend $endpoint blocked"
    fi
  done'

# Из сети edge WAF может обращаться к HTTP-входу HAProxy, но не к PostgreSQL.
"$dc" exec -T waf sh -ec '
  nc -z -w 2 haproxy 8080
  echo "WAF haproxy 8080 allow"
  if nc -z -w 2 haproxy 5432; then
    echo "Неожиданный доступ из WAF к порту 5432"
    exit 1
  fi
  echo "WAF haproxy 5432 blocked"'

"$dc" exec -T haproxy iptables -vnL TRACKING
