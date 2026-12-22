DC := ./scripts/compose
.DEFAULT_GOAL := up

.PHONY: init build up down status
.PHONY: test firewall waf monitoring load failover
.PHONY: backup cert revoke reload-tls

init:
	sh scripts/init.sh

# При повторной локальной сборке метаданные не должны менять ID того же образа.
build: init
	BUILDX_NO_DEFAULT_ATTESTATIONS=1 $(DC) build

up: build
	$(DC) up -d --no-build fluent-bit
	$(DC) up -d --no-build --wait --wait-timeout 240
	python3 scripts/monitoring.py

down:
	$(DC) --profile '*' down

status:
	$(DC) ps -a
	$(DC) exec -T patroni1 patronictl -c /etc/patroni/patroni.yml list
	$(DC) exec -T rabbitmq1 rabbitmq-queues quorum_status events.raw

# Нагрузку и остановку реплики запускаем отдельно.
test: firewall waf monitoring

firewall:
	sh tests/firewall.sh

waf:
	$(DC) up --no-deps --force-recreate --exit-code-from acl-test acl-test
	$(DC) up --no-deps --force-recreate --exit-code-from waf-test waf-test

monitoring:
	python3 scripts/monitoring.py

load:
	$(DC) run --rm --no-deps load

failover:
	sh tests/failover.sh

# Обслуживание стенда.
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
