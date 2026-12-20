#!/bin/sh
set -eu
# У стенда отдельные настройки kubectl. Остальные кластеры пользователя не затрагиваем.
export KUBECONFIG="$PWD/.exam/kubeconfig"
cluster() {
  kubectl --context logistics-exam -n tracking "$@"
}

# 1. Поднять локальный кластер, если он ещё не отвечает.
if ! cluster get nodes >/dev/null 2>&1; then
  minikube -p logistics-exam start --driver=docker --container-runtime=docker \
    --kubernetes-version=v1.33.1 --memory=3072 --cpus=2 --keep-context
fi

# 2. Узел Minikube сам является контейнером Docker. Подключить его к сетям стенда.
for network in api sql cache ingest; do
  name="logistics-exam_$network"
  if docker ps --filter "network=$name" --format '{{.Names}}' | grep -qx logistics-exam; then
    continue
  fi

  if [ "$network" = api ]; then
    # Этот адрес используют HAProxy и Prometheus в режиме pods.
    docker network connect --ip 172.29.85.20 "$name" logistics-exam
  else
    docker network connect "$name" logistics-exam
  fi
done

# 3. Передать образ с Mac в Docker внутри Minikube. Тег latest может остаться в кэше.
docker image save logistics-exam-shipment:latest | docker exec -i logistics-exam docker image load
digest=$(docker exec logistics-exam docker image inspect logistics-exam-shipment:latest --format '{{.Id}}')
image="logistics-exam-shipment:${digest#sha256:}"
docker exec logistics-exam docker image tag logistics-exam-shipment:latest "$image"
minikube -p logistics-exam image load fluent/fluent-bit:3.2.10

# 4. Передать только те параметры, которые нужны API. В подах нет DNS-имён Compose.
if ! cluster get namespace tracking >/dev/null 2>&1; then
  cluster create namespace tracking
fi
redis_id=$(./scripts/compose ps -q tracking-cache)
redis_ip=$(docker inspect "$redis_id" --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}')
db_password=$(grep '^SHIPMENT_DB_PASSWORD=' .exam/env | cut -d= -f2-)
redis_password=$(grep '^REDIS_PASSWORD=' .exam/env | cut -d= -f2-)

# Secret создаётся из потока строк ИМЯ=значение. Пароли не пишем в манифест.
api_settings() {
  grep -E '^(ACL_ALLOW_CIDRS|ACL_DENY_CIDRS)=' .exam/env
  echo "DATABASE_URL=postgresql://shipment_api:$db_password@172.29.82.2:5432/shipment_db"
  echo "AUTH_URL=http://172.29.85.2:8081"
  echo "REDIS_URL=redis://:$redis_password@$redis_ip:6379/0"
}
api_settings | cluster create secret generic shipment-api --from-env-file=/dev/stdin \
  --dry-run=client -o yaml | cluster apply -f -

cluster create configmap jwt-verifier --from-file=public.pem=.exam/jwt/public.pem \
  --dry-run=client -o yaml | cluster apply -f -

# 5. Подставить тег текущей сборки и дождаться готовности обоих подов и сборщика логов.
sed "s|logistics-exam-shipment:latest|$image|" k8s/api.yml | cluster apply -f -
cluster apply -f k8s/logs.yml
# При смене одного лишь Secret работающим подам тоже нужны новые переменные.
cluster rollout restart statefulset/tracking
cluster rollout status statefulset/tracking --timeout=150s
cluster rollout status daemonset/tracking-logs --timeout=90s
cluster get pods

# 6. Теперь можно передать запросы и сбор метрик подам.
sh scripts/targets.sh pods
