# Команды запускаются из корня проекта. DC всегда выбирает стенд logistics-exam.
DC := ./scripts/compose
.DEFAULT_GOAL := up

.PHONY: init upgrade frontend build start up exam pods containers stop-pods down status monitoring
.PHONY: check test scenario isolation firewall restore waf load load-shipments backup
.PHONY: failover patroni redis-failure broker-failure cert revoke reload-tls

# 1. Создать настройки, собрать образы, запустить контейнеры.
init:
	sh scripts/init.sh

build: init
	$(DC) build frontend-service auth-service shipment-service notification-service patroni1 haproxy event-worker outbox-dispatcher

# Обновление интерфейса на работающем стенде без пересборки API.
frontend: init
	$(DC) up -d --no-deps --build --wait frontend-service

upgrade: build
	sh scripts/upgrade.sh
	python3 scripts/monitoring.py

start: build
	$(DC) up -d --no-build fluent-bit
	$(DC) up -d --no-build
	# Перечитать изменённые правила и адреса экспортёров в уже работающем Prometheus.
	$(DC) exec -T prometheus sh -c "kill -HUP 1"

up: start
	python3 scripts/monitoring.py

# 2. Проверяем мониторинг только после запуска выбранных реплик.
# Иначе при повторном запуске пришлось бы ждать метрики ещё остановленных подов.
exam: start
	$(MAKE) pods

pods:
	sh scripts/pods.sh
	python3 scripts/monitoring.py

containers:
	sh scripts/targets.sh compose
	python3 scripts/monitoring.py

stop-pods:
	sh scripts/targets.sh compose
	sh scripts/stop-pods.sh

# Сначала отсоединить Minikube, иначе Docker не сможет удалить сети.
down:
	sh scripts/stop-pods.sh
	sh scripts/targets.sh init
	$(DC) --profile test down

status:
	$(DC) ps -a
	$(DC) exec -T patroni1 patronictl -c /etc/patroni/patroni.yml list
	$(DC) exec -T rabbitmq1 rabbitmq-queues quorum_status events.raw

# 3. Обычные проверки. Аварийные сценарии ниже запускаются отдельно.
test: check firewall isolation scenario restore waf monitoring

check: init
	$(DC) --profile test config -q
	python3 -m compileall -q scripts common auth-service shipment-service notification-service outbox-dispatcher ops tests
	$(DC) exec -T haproxy haproxy -c -f /usr/local/etc/haproxy/haproxy.cfg
	$(DC) exec -T frontend-service nginx -t
	$(DC) exec -T waf openresty -t
	$(DC) exec -T ops-ui openresty -t
	$(DC) exec -T prometheus promtool check config /etc/prometheus/prometheus.yml
	$(DC) exec -T alertmanager amtool check-config /etc/alertmanager/alertmanager.yml

firewall:
	sh tests/firewall.sh

isolation:
	$(DC) exec -T auth-service python - auth_db < tests/isolation.py
	$(DC) exec -T shipment-service python - shipment_db < tests/isolation.py
	$(DC) exec -T notification-service python - notification_db < tests/isolation.py
	$(DC) exec -T event-worker python - notification_db < tests/isolation.py
	$(DC) exec -T outbox-dispatcher python - shipment_db < tests/isolation.py
	$(DC) exec -T event-worker python - < tests/duplicate.py

scenario:
	sh tests/scenario.sh

restore:
	sh tests/restore.sh

waf:
	$(DC) up --no-deps --force-recreate --exit-code-from acl-test acl-test
	$(DC) up --no-deps --force-recreate --exit-code-from waf-test waf-test

monitoring:
	python3 scripts/monitoring.py

load:
	$(DC) run --rm --no-deps load

load-shipments:
	$(DC) run --rm --no-deps load-shipments

# 4. Отключаем по одному компоненту, затем возвращаем его в строй.
failover:
	sh tests/failover.sh

patroni:
	sh tests/patroni.sh

redis-failure:
	sh tests/redis-failure.sh

broker-failure:
	sh tests/broker-failure.sh

# 5. Обслуживание стенда.
backup:
	$(DC) exec -T backup-scheduler sh /backup.sh once

cert:
	sh scripts/cert.sh issue
	$(MAKE) reload-tls

revoke:
	sh scripts/cert.sh revoke
	$(MAKE) reload-tls

reload-tls:
	$(DC) exec -T waf openresty -t
	$(DC) exec -T ops-ui openresty -t
	$(DC) restart waf ops-ui
