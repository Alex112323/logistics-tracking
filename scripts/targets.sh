#!/bin/sh
set -eu
umask 077
mode=$1

# Пара адресов одинакова для балансировки запросов и сбора метрик.
case "$mode" in
  pods)
    first=172.29.85.20:30001
    second=172.29.85.20:30002
    ;;
  compose|init)
    first=api1-http:8000
    second=api2-http:8000
    ;;
  *)
    echo "Выберите init, compose или pods" >&2
    exit 2
    ;;
esac

mkdir -p .exam/targets
chmod 755 .exam/targets

# Compose передаст эти переменные HAProxy.
echo "API1_ENDPOINT=$first" > .exam/targets/api.env
echo "API2_ENDPOINT=$second" >> .exam/targets/api.env

# Prometheus читает JSON во время работы. Подменяем только готовый файл.
cat > .exam/targets/api.json.tmp <<EOF
[{"targets":["$first","$second"]}]
EOF
chmod 644 .exam/targets/api.json.tmp
mv .exam/targets/api.json.tmp .exam/targets/api.json

# В режиме init только готовим файлы для следующего запуска.
if [ "$mode" != init ]; then
  ./scripts/compose up -d --no-deps --wait haproxy prometheus
fi
