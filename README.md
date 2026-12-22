# Logistics Tracking

- Курьер создаёт посылку и меняет её статус. 
- Клиент видит свои отправления, историю и уведомления. 
- Администратор одобряет курьеров и управляет правами.

**Весь стенд запускает Docker Compose.** В проекте `logistics-exam` работают по две реплики интерфейса и каждого из трёх HTTP API, два фоновых обработчика, шлюз, хранилища и мониторинг. HAProxy распределяет запросы между репликами.

## Запуск

Нужны Docker с Compose v2, Make, Python 3 и OpenSSL. 
```sh
make up
```

| Что открыть | Адрес | Что проверить |
|---|---|---|
| Интерфейс | [localhost:8443/ui/](https://localhost:8443/ui/) | Регистрация, вход, действия по роли |
| API Gateway | [localhost:8443/](https://localhost:8443/) | Ответ `{"message":"Hello, world!"}` и заголовок `X-Backend` |
| Grafana | [localhost:3000/d/logistics](https://localhost:3000/d/logistics) | Доступность компонентов, нагрузка по репликам, p95, кэш и события |
| Kibana | [localhost:5601](https://localhost:5601/) | В Discover выбрать `logistics-*`, искать по `service`, `container_name` или номеру посылки |

Сертификаты подписывает локальный центр сертификации. Для curl используйте `--cacert .exam/ca/ca.crt`. Браузер без доверия к этому центру покажет предупреждение.

В `.exam/env` находятся `ADMIN_USERNAME` и `ADMIN_PASSWORD` для приложения. Вход в Grafana и Kibana — `admin` и `OPS_PASSWORD`.

`make status` показывает контейнеры, лидера PostgreSQL и участников очереди RabbitMQ. Завершение `migrate` с кодом 0 означает успешную миграцию. `make down` удаляет контейнеры и сети проекта. Тома с данными, ключи и пароли сохраняются для следующего `make up`.

## Архитектура

```mermaid
flowchart TB
    client["Браузер или curl"] -->|HTTPS 8443| waf
    subgraph compose["Docker Compose · logistics-exam"]
        waf["OpenResty · TLS и WAF"] -->|HTTP 8080| ha["HAProxy · маршрутизация и балансировка"]
        pg[("PostgreSQL × 3 · Patroni + etcd")]
        redis[("Redis")]
        mq["RabbitMQ × 3"]
        ui["Frontend × 2"]
        auth["Auth × 2"]
        shipment["Shipment × 2"]
        notification["Notification × 2"]
        dispatch["Outbox Dispatcher × 1"]
        worker["Event Worker × 1"]
        shipment -->|проверка сессии| sessions["HAProxy · 8081"]
        notification -->|проверка сессии| sessions
        sessions --> auth
    end
    ha -->|/ui/| ui
    ha -->|/auth, /users, /admin| auth
    ha -->|/ и /shipments| shipment
    ha -->|/notifications| notification
    auth -->|auth_db| pg
    shipment -->|shipment_db| pg
    shipment --> redis
    pg -->|outbox| dispatch
    dispatch -->|shipment.*| mq
    mq -->|events.raw| worker
    worker -->|уведомление| pg
    notification -->|notification_db| pg
```

На схеме `8080` и `8081` — два входа одного HAProxy. Стрелки к PostgreSQL и RabbitMQ на схеме показывают логический поток данных. Физически приложения соединяются с HAProxy по TCP. Порт `5432` ведёт к текущему лидеру PostgreSQL, `5672` к доступному узлу RabbitMQ. Отдельно работают сбор метрик и доставка журналов.

### Сервисы и базы данных

В одном кластере PostgreSQL находятся **три отдельные базы**. У каждого API своя база. Фоновые обработчики работают с базой своего сервиса под отдельными учётными записями. Обе реплики одного API используют одну и ту же базу и роль PostgreSQL.

Стрелка показывает, к какому хранилищу обращается сервис. Все подключения приложений к PostgreSQL идут через HAProxy (`pg-router:5432`), а к Redis сервис Shipment подключается напрямую.

```mermaid
flowchart LR
    auth["auth-service"] -->|пользователи и сессии| adb[("auth_db")]
    shipment["shipment-service"] -->|посылки, история и события| sdb[("shipment_db")]
    shipment -->|кэш статусов на 60 секунд| cache[("Redis")]
    dispatcher["outbox-dispatcher"] -->|чтение и отметка отправки| sdb
    worker["event-worker"] -->|создание уведомлений| ndb[("notification_db")]
    notification["notification-service"] -->|чтение и отметка о прочтении| ndb
```

| Сервис в Compose | База и роль PostgreSQL | Что читает и меняет | Где смотреть |
|---|---|---|---|
| `frontend-service` | Нет доступа к БД | Nginx отдаёт файлы интерфейса. JavaScript в браузере запрашивает данные через API Gateway | [HTML](frontend-service/index.html), [CSS](frontend-service/styles.css), [JS](frontend-service/app.js), [ACL](frontend-service/start.sh), [Nginx](frontend-service/nginx.conf) |
| `auth-service` | [`auth_db`](db/auth.sql) · `auth_api` | В `users` регистрирует пользователей, проверяет хеш пароля, меняет роль и активность. В `sessions` создаёт, проверяет и отзывает сессии. В `refresh_tokens` хранит хеши токенов и отмечает их использование | [Маршруты](auth-service/app/main.py), [токены](auth-service/app/auth.py), [пользователи](auth-service/app/db.py) |
| `shipment-service` | [`shipment_db`](db/shipment.sql) · `shipment_api` | Создаёт, читает, обновляет и удаляет посылки в `shipments`. Записывает и читает историю в `status_history`, добавляет события в `outbox`. В Redis ищет и обновляет статус по номеру посылки | [Маршруты](shipment-service/app/main.py), [транзакции](shipment-service/app/db.py), [Redis](shipment-service/app/cache.py) |
| `outbox-dispatcher` | [`shipment_db`](db/shipment.sql) · `shipment_dispatcher` | Читает из `outbox` события, готовые к отправке. После подтверждения RabbitMQ обновляет только флаг `published` и время `published_at` | [SQL](outbox-dispatcher/dispatcher/db.py), [публикация](outbox-dispatcher/dispatcher/main.py) |
| `event-worker` | [`notification_db`](db/notification.sql) · `notification_worker` | Получает событие из RabbitMQ. В одной транзакции добавляет его ID в `processed_events` и текст в `notifications`. Если ID уже есть, повторное уведомление не создаёт | [Обработка событий](notification-service/worker/main.py) |
| `notification-service` | [`notification_db`](db/notification.sql) · `notification_api` | Читает из `notifications` уведомления текущего клиента. Когда клиент отмечает сообщение прочитанным, заполняет поле `read_at` | [Маршруты и запросы](notification-service/app/main.py) |

**Как Shipment работает без доступа к чужим базам?**

- При создании посылки Shipment передаёт `client_id` в Auth через [внутренний запрос](common/security.py) `POST /internal/session`. Auth сам [проверяет](auth-service/app/main.py) сессию курьера и наличие активного клиента в `auth_db`.
- При смене статуса Shipment сохраняет событие в `shipment_db`. Диспетчер отправляет его в RabbitMQ, а `event-worker` создаёт уведомление в `notification_db`.

**Служебные подключения к PostgreSQL**

- [`migrate`](db/migrate.sh) при запуске создаёт базы, таблицы и [роли](db/init.sql) под учётной записью `postgres`. При первом переносе старого стенда читает данные из базы `logistics`.
- [`backup-scheduler`](db/backup.sh) под ролью `backup` [читает данные](db/grants.sql) всех трёх баз и создаёт отдельный дамп каждой базы.
- Каждый из трёх экспортёров (`pg-exporter1`, `pg-exporter2`, `pg-exporter3`) подключается напрямую к `shipment_db` на своём узле Patroni. Роль `metrics` с правами `pg_monitor` позволяет собирать статистику PostgreSQL для Prometheus.

### Где реализованы приложения

В [docker-compose.yml](docker-compose.yml) раздел `services` перечисляет контейнеры. Блоки `x-…` в начале файла содержат общие настройки. Например, `&shipment` даёт имя набору настроек, а `<<: *shipment` подставляет их в обе реплики. Сборка указана у первой реплики, обе запускаются из одного образа. Суффикс `-2` обозначает вторую реплику.

В [common/](common/) собран общий код трёх FastAPI-приложений. [api.py](common/api.py) открывает пул соединений, проверяет IP и обслуживает `/healthz`, `/readyz`, `/metrics`. [security.py](common/security.py) проверяет JWT и сессию. [metrics.py](common/metrics.py) определяет счётчики и время ответа. [config.py](common/config.py) читает настройки из переменных окружения. Общий [Dockerfile](Dockerfile) собирает каждое API в отдельный образ с аргументом `SERVICE`.

### Где реализована инфраструктура

| Компонент | Что делает и где смотреть |
|---|---|
| Состав стенда | [docker-compose.yml](docker-compose.yml) задаёт контейнеры, сети, тома, проверки готовности и одноразовые тестовые клиенты |
| API Gateway | [waf/](waf/) принимает HTTPS и фильтрует запросы. [haproxy/haproxy.cfg](haproxy/haproxy.cfg) выбирает сервис по пути и готовую реплику по кругу. [firewall.sh](haproxy/firewall.sh) задаёт правила iptables |
| PostgreSQL | [patroni/](patroni/) управляет лидером и двумя репликами с помощью трёх узлов etcd. [db/](db/) содержит миграции, таблицы трёх баз, права и скрипт резервного копирования |
| Redis | `tracking-cache` в [Compose](docker-compose.yml) хранит статусы до 60 секунд. При недоступности кэша Shipment продолжает читать из БД |
| RabbitMQ | [rabbitmq/](rabbitmq/) задаёт кластер из трёх узлов. Dispatcher и Worker объявляют обменник `tracking` и кворумную очередь `events.raw` |
| Метрики | [Prometheus](ops/prometheus.yml) опрашивает каждую реплику отдельно. [Источник данных Grafana](ops/grafana/provisioning/datasources/prometheus.yml) подключает Prometheus, [провайдер](ops/grafana/provisioning/dashboards/provider.yml) загружает [дашборд](ops/grafana/dashboards/logistics.json). Дашборд показывает пять панелей, остальные метрики можно запросить в Grafana через Explore |
| Журналы | Драйвер `fluentd` в Compose передаёт stdout и stderr в [Fluent Bit](ops/fluent-bit.conf). [Logstash](ops/logstash/logstash.conf) переносит имя сервиса в поле `service` и разбирает JSON от WAF и получателя оповещений. Elasticsearch хранит записи, Kibana показывает их |
| Вход в панели | [ops/ui.conf](ops/ui.conf) завершает TLS для Grafana и Kibana, проверяет пароль перед входом в Kibana |
| Оповещения | [ops/alerts/](ops/alerts/) содержит правила Prometheus, конфигурацию Alertmanager и получатель уведомлений. `TrackingReplicaDown` срабатывает после 30 секунд недоступности реплики Shipment. `WafRejections` предупреждает о трёх и более блокировках за две минуты |
| Проверки | [tests/](tests/) содержит проверки сетей, WAF и ACL, сценарий отказа одной реплики Shipment и нагрузочный тест k6 |

## Что происходит с одной посылкой

1. **Вход.** Клиент регистрируется через `POST /auth/register`. Курьеру требуется одобрение администратора. `POST /auth/token` принимает форму с логином и паролем. Auth подписывает JWT алгоритмом RS256 на 15 минут. Случайный refresh-токен одноразовый, сессия живёт до семи суток. В БД хранится хеш refresh-токена.
2. **Запись.** Курьер вызывает `POST /shipments/TRK-42` с `{"client_id":"alice","status":"created"}`. Shipment проверяет подпись, роль и сессию. В одной транзакции записывает посылку, историю статуса и событие в `outbox`. При обновлении достаточно поля `status`. Владелец остаётся прежним.
3. **Кэш и публикация.** После фиксации транзакции Shipment обновляет Redis и разрешает публикацию события. Если процесс остановится до этого шага, Dispatcher увидит запись через пять секунд. Клиент получает `202` после сохранения данных. Уведомление может появиться позже.
4. **Очередь.** Dispatcher публикует событие и после подтверждения RabbitMQ помечает запись отправленной. Worker сохраняет идентификатор события в `processed_events` и само уведомление в одной транзакции. Только затем отправляет ACK. Повторная доставка того же события не создаёт второе уведомление.
5. **Чтение.** `GET /shipments/TRK-42` сначала ищет статус в Redis. При промахе Shipment читает PostgreSQL и заполняет кэш. В обоих случаях проверяет владельца. Поле `source` показывает `cache` или `db`. История доступна по `/shipments/TRK-42/history`, уведомления по `/notifications`.

## Как устроены сети и балансировка

С компьютера доступны только три HTTPS-порта на `127.0.0.1`. Запрос к `8443` принимает WAF и передаёт на `haproxy:8080`. HAProxy выбирает сервис по пути и по кругу отправляет запросы на его здоровые реплики. Для API он проверяет `/readyz` с запросом в БД, для Frontend — `/healthz`. В ответе заголовок `X-Backend` показывает имя выбранной реплики.

| Сеть Compose | Какой трафик проходит |
|---|---|
| `public`, `edge` | Внешний вход, затем HTTP от WAF к HAProxy на `8080`. Нагрузочный тест k6 обращается к HAProxy из `edge` |
| `frontend` | HAProxy обращается к двум Nginx на `8080`. Только два экспортёра читают их `/stub_status` на `8081`. У фронтенда нет сети БД, Redis или брокера |
| `api` | HAProxy вызывает API на `8000`. Имена `api1-http` и `api2-http` указывают на реплики Shipment именно в этой сети. Prometheus читает `/metrics` каждой реплики |
| `sql`, `pg`, `dcs` | Приложения идут на `pg-router:5432`. HAProxy выбирает лидера Patroni в `pg`. Patroni координирует выбор лидера через etcd в `dcs` |
| `cache` | Shipment читает и обновляет Redis. Экспортёр Redis собирает метрики |
| `amqp`, `mq` | Dispatcher и Worker подключаются к `mq-router:5672`. HAProxy выбирает узел RabbitMQ в `mq` |
| `monitoring`, `worker_metrics` | Сбор метрик и оповещения. Prometheus читает метрики двух обработчиков на `9101` через отдельную сеть |
| `ingest`, `logs`, `dashboards` | Приём журналов, хранение и доступ к панелям через `ops-ui` |

Имена `pg-router`, `mq-router` и `identity-router` принадлежат одному HAProxy в разных сетях. Shipment и Notification вызывают `POST http://identity-router:8081/internal/session`. HAProxy направляет запрос в Auth. Так выход из аккаунта или блокировка отзывают доступ до истечения JWT. Закрытый ключ подписи есть только у Auth. На внешнем входе путь `/internal` заблокирован.

Разделение сетей исключает маршруты между изолированными контейнерами. Внутри общего сегмента контейнеры могут соединяться напрямую. Дополнительно [iptables в HAProxy](haproxy/firewall.sh) разрешает только нужные сочетания адреса и порта. Например, из `sql` разрешён `5432` и явно отклонён `5672`. Порт проверки сессии `8081` доступен только четырём адресам Shipment и Notification. В сетях со смешанной адресацией фиксированные IP находятся в нижней половине подсети, автоматические выдаются из верхней.

[WAF](waf/rules.lua) учитывает до 10 запросов с IP за скользящие 60 секунд, включая HTML, CSS и JS. При превышении возвращает `429` и `Retry-After`. Дополнительно проверяет HTTP-метод, тип тела и закрытые пути. ACL в приложении и Nginx использует `ACL_ALLOW_CIDRS` и `ACL_DENY_CIDRS` из `.exam/env`. Приложения доверяют заголовку `X-Real-IP` только от HAProxy.

## Что выполняет make up

1. [Makefile](Makefile) запускает [init.sh](scripts/init.sh). На первом старте скрипт создаёт `.exam/env` по [.env.example](.env.example), ключи подписи в `.exam/jwt/`, локальный центр сертификации в `.exam/ca/`, сертификат и ключ сервера в `.exam/tls/`, файл пароля для входа в Kibana `.exam/ops.htpasswd`.
2. [scripts/compose](scripts/compose) передаёт Docker Compose имя проекта `logistics-exam` и файл `.exam/env`. Этап `make build` собирает восемь образов без запуска сервисов. Для этой локальной сборки `BUILDX_NO_DEFAULT_ATTESTATIONS=1` отключает добавление отчёта о происхождении образа. Иначе на проверенном Docker Desktop при каждом запуске менялся идентификатор образа и Compose пересоздавал даже неизменившиеся контейнеры, включая все три узла PostgreSQL.
3. Сначала запускается Fluent Bit, чтобы принять первые логи. Затем Compose запускает остальные сервисы согласно `depends_on`. [Миграции](db/migrate.sh) готовят базы, таблицы и права. API ждут успешного завершения миграций, обработчики дополнительно ждут RabbitMQ. HAProxy находит реплики по DNS Docker и включает их после успешной проверки.
4. Compose ждёт готовности контейнеров. [monitoring.py](scripts/monitoring.py) проверяет метрики, дашборд Grafana и представление данных Kibana. Профиль `test` включает только одноразовых клиентов, которых запускают команды проверок.

## Что показать на работающем стенде

```sh
make status
./scripts/compose ps
./scripts/compose exec shipment-service sh   # оболочка первой реплики, выйти командой exit
./scripts/compose exec haproxy iptables -vnL TRACKING

# При отсутствии другого трафика два запроса покажут разные X-Backend.
curl -i --cacert .exam/ca/ca.crt https://localhost:8443/
curl -i --cacert .exam/ca/ca.crt https://localhost:8443/
./scripts/compose logs --tail=10 event-worker
./scripts/compose logs --tail=10 notifier
```

### От регистрации до уведомления

Выполняйте блоки по порядку в одном терминале. До паузы будет восемь запросов. Вместе с двумя запросами к `/` выше это весь лимит WAF на минуту. Если недавно открывали интерфейс, подождите минуту до начала показа. При ответе `429` время ожидания указано в `Retry-After`.

**1. Зарегистрируйте клиента и курьера.** Клиент сразу активен. Курьера сначала должен одобрить администратор. Функция `logistics_token` принимает имя и пароль и извлекает JWT из ответа. Токены сохраняются в переменных терминала.

```sh
base=https://localhost:8443
ca=.exam/ca/ca.crt
id=$(openssl rand -hex 4)
client="client-$id"
courier="courier-$id"
number="TRK-$id"
password=$(openssl rand -hex 16)

curl -fsS --cacert "$ca" "$base/auth/register" \
  --json "{\"username\":\"$client\",\"password\":\"$password\",\"role\":\"client\"}"
curl -fsS --cacert "$ca" "$base/auth/register" \
  --json "{\"username\":\"$courier\",\"password\":\"$password\",\"role\":\"courier\"}"

logistics_token() {
  curl -fsS --cacert "$ca" "$base/auth/token" \
    --data-urlencode "username=$1" --data-urlencode "password=$2" |
    python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])'
}

admin=$(logistics_token "$(sed -n 's/^ADMIN_USERNAME=//p' .exam/env)" \
  "$(sed -n 's/^ADMIN_PASSWORD=//p' .exam/env)")
curl -fsS --cacert "$ca" "$base/admin/approve/$courier" \
  -H "Authorization: Bearer $admin" --json '{}'
reader=$(logistics_token "$client" "$password")
writer=$(logistics_token "$courier" "$password")
unset admin password
```

**2. Создайте посылку от имени курьера и прочитайте её от имени клиента.** Запись вернёт `202` и `source: db`. Следующий запрос покажет `source: cache`, поскольку Shipment уже обновил Redis.

```sh
shipment="$base/shipments/$number"
curl -fsSi --cacert "$ca" "$shipment" -H "Authorization: Bearer $writer" \
  --json "{\"client_id\":\"$client\",\"status\":\"created\"}"
curl -fsS --cacert "$ca" "$shipment" -H "Authorization: Bearer $reader"
```

**3. Покажите промах кэша и доставку события.** Через 61 секунду запись в Redis истечёт. Первый GET возьмёт данные из PostgreSQL и заполнит кэш, второй прочитает их из Redis. Сверьте номер посылки в уведомлении клиента и логе обработчика RabbitMQ.

```sh
sleep 61
curl -fsS --cacert "$ca" "$shipment" -H "Authorization: Bearer $reader"
curl -fsS --cacert "$ca" "$shipment" -H "Authorization: Bearer $reader"
curl -fsS --cacert "$ca" "$base/notifications" -H "Authorization: Bearer $reader"
./scripts/compose logs --tail=100 event-worker | grep "$number"
```

Чтобы сверить публикацию с обработкой, запросите события этой посылки через учётную запись резервного копирования с правом чтения. После подтверждения RabbitMQ у события будет `published = t`. Сравните его `id` с журналами Dispatcher и Worker.

```sh
./scripts/compose exec -T backup-scheduler psql -d shipment_db -v number="$number" <<'SQL'
SELECT id, event_type, published FROM outbox
WHERE payload->>'tracking_no' = :'number' ORDER BY id DESC;
SQL
./scripts/compose logs --tail=20 outbox-dispatcher
```

**Дополнительно можно проверить отказ одного узла RabbitMQ.** Выполните этот блок до выхода из аккаунта, когда все три узла доступны. После остановки `rabbitmq3` проверьте кворум и обновите статус от имени курьера. Обработка идёт в фоне, поэтому при необходимости повторите команду чтения журнала через несколько секунд. При прерывании проверки верните узел последней командой.

```sh
./scripts/compose exec -T rabbitmq1 rabbitmqctl cluster_status
./scripts/compose stop rabbitmq3
./scripts/compose exec -T rabbitmq1 rabbitmq-queues quorum_status events.raw
curl -fsSi --cacert "$ca" "$shipment" -H "Authorization: Bearer $writer" \
  --json '{"status":"in_transit"}'
./scripts/compose logs --tail=100 event-worker | grep "$number"
./scripts/compose start rabbitmq3
```

**4. Проверьте права и отзыв JWT.** Клиент получит `403` при попытке изменить статус. После выхода с кодом `204` тот же токен даст `401`.

```sh
curl -si --cacert "$ca" "$shipment" -H "Authorization: Bearer $reader" \
  --json '{"status":"in_transit"}'
curl -fsSi --cacert "$ca" "$base/auth/logout" -H "Authorization: Bearer $reader" --json '{}'
curl -si --cacert "$ca" "$base/users/me" -H "Authorization: Bearer $reader"
unset reader writer
```

### Автоматические проверки

| Команда | Что демонстрирует |
|---|---|
| `make firewall` | [Список соединений](tests/firewall.sh) и [проверка TCP](tests/firewall.py). `allow` означает успешное подключение, `reject` — явный отказ HAProxy, `isolated` — изоляцию сетей Docker. В контейнерах Nginx используется `nc` |
| `make waf` | [Проверка ACL и WAF](tests/waf.py) с двух IP. Запрещённый метод даёт `405`, неподходящий тип тела — `415`, закрытый путь — `403`. Одиннадцатый запрос даёт `429`, через 61 секунду доступ возвращается |
| `make monitoring` | [Проверка мониторинга](scripts/monitoring.py) опрашивает Grafana, Kibana, цели Prometheus и экспортёры фронтенда |
| `make test` | Последовательно выполняет `firewall`, `waf` и `monitoring` |
| `make load` | [k6](tests/load.js) отправляет `GET /` через внутренний вход HAProxy из сети `edge`. Так лимит WAF не влияет на замер. Счётчики `api1_requests` и `api2_requests` показывают распределение запросов |
| `make failover` | [Сценарий отказа](tests/failover.sh) останавливает `shipment-service-2`, проверяет три ответа `api1` и оповещение `TrackingReplicaDown`, затем возвращает реплику |

Запускайте `make load` и `make failover` по отдельности. Для `make failover` оставьте три запроса в минутном лимите WAF. После проверки WAF и отказа реплики оповещения `WafRejections` и `TrackingReplicaDown` видны в `./scripts/compose logs --tail=20 notifier`.

В контрольном запуске на локальном стенде 12 виртуальных пользователей за 30 секунд отправили 6 743 запроса. Реплика `api1` обработала 3 371 запрос, `api2` — 3 372. Ошибок HTTP не было. Для 95% запросов время ответа составило до 5,79 мс.

### Резервные копии и смена лидера PostgreSQL

`make backup` выводит путь к новому комплекту. В нём должны быть три файла — `auth_db.dump`, `shipment_db.dump` и `notification_db.dump`.

```sh
make backup
./scripts/compose exec -T backup-scheduler ls -lhR /backups
```

Выполните `make status` и найдите строку `Leader`. В примере лидер — `patroni1`, наблюдаем через `patroni2`. Подставьте текущего лидера и любую действующую реплику. Если в выводе `patronictl` ещё нет нового `Leader`, повторите вторую команду через несколько секунд.

```sh
./scripts/compose stop patroni1
./scripts/compose exec -T patroni2 patronictl -c /etc/patroni/patroni.yml list
```

Верните прежний узел в работу. Когда он догонит нового лидера, у него появится состояние `streaming`.

```sh
./scripts/compose start patroni1
sleep 10
make status
```

## Надёжность и обслуживание

- Цель доступности по времени (SLO) составляет 99,9%, что допускает около 43 минут простоя за 30 дней. При MTBF 180 часов и MTTR 5 минут расчётная доступность по формуле `MTBF / (MTBF + MTTR)` равна `180 / (180 + 5/60) ≈ 99,95%`. Фактическую доступность можно оценить по истории работы стенда.
- Целевые показатели стенда — MTBF от 180 часов между сбоями и MTTR до 5 минут на восстановление. Под CLI в задании здесь принята доля успешных контрольных операций входа и чтения за месяц с целью 99,9%. Это проектные ориентиры, для фактической оценки нужна история эксплуатации.
- [backup.sh](db/backup.sh) раз в сутки делает `pg_dump` трёх баз и хранит комплекты около семи дней. `make backup` создаёт внеплановый комплект. Скрипт проверяет оглавление каждого дампа через `pg_restore -l`. Для проверки полного восстановления нужна отдельная БД. Целевой RPO до 24 часов, RTO до 60 минут при наличии доступной копии. Для защиты от потери компьютера копии нужно выносить с него.
- [scripts/cert.sh](scripts/cert.sh) передаёт настройки OpenSSL при запуске. Функция `openssl_ca` передаёт через `/dev/stdin` блок до `EOF`. В нём `[local]` указывает, где хранить журнал и серийные номера, `[names]` требует имя сертификата, а `[server]` задаёт назначение и допустимые адреса сервера.
- `make cert` выпускает новую пару ключа и сертификата на 90 дней. При компрометации ключа используйте `make revoke`. Команда сначала отзывает текущий сертификат и обновляет список отзыва (CRL), затем выпускает замену. Обе команды перезапускают `waf` и `ops-ui`. Для обновления только списка отзыва выполните `sh scripts/cert.sh crl`. Список действует 30 дней. Передайте обновлённый `.exam/ca/ca.crl` клиентам, проверяющим отзыв.
- Все компоненты работают на одном компьютере. Реплики позволяют показать отказ отдельного контейнера или участника кластера. HAProxy, WAF и сам компьютер остаются единичными точками отказа. Compose перезапускает завершившиеся сервисы по политике `unless-stopped`. Сам по себе статус `unhealthy` не перезапускает контейнер. TLS завершается на внешнем входе, внутри изолированных сетей используется обычный HTTP и TCP.
