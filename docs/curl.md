# От регистрации до уведомления через HTTPS

Запускай из корня проекта в одном окне zsh или bash. Нужны запущенный стенд, `jq`, `curl` с поддержкой `--json` и `openssl`. Если ты уже открывал интерфейс или делал запросы с этого IP, подожди минуту перед первым блоком. Лимит WAF общий для всех трёх API.

## 1. Создать участников и выдать права

Здесь шесть запросов. Логины и номер каждый раз новые. `logistics_api` добавляет адрес шлюза и проверку сертификата. `logistics_login` отправляет форму, остальные POST используют JSON. Секреты остаются в переменных текущего терминала.

```sh
BASE=https://localhost:8443
DEMO=$(openssl rand -hex 4)
CLIENT="alice_$DEMO"
COURIER="bob_$DEMO"
NUMBER="TRK-$DEMO"
PASSWORD=$(openssl rand -hex 16)
ADMIN_NAME=$(sed -n 's/^ADMIN_USERNAME=//p' .exam/env)
ADMIN_PASS=$(sed -n 's/^ADMIN_PASSWORD=//p' .exam/env)

logistics_api() {
  local route="$1"
  shift
  curl -sS --cacert .exam/ca/ca.crt "$BASE$route" "$@"
}
logistics_login() {
  logistics_api /auth/token --data-urlencode "username=$1" --data-urlencode "password=$2"
}

logistics_api /auth/register --json "{\"username\":\"$CLIENT\",\"password\":\"$PASSWORD\",\"role\":\"client\"}" | jq
logistics_api /auth/register --json "{\"username\":\"$COURIER\",\"password\":\"$PASSWORD\",\"role\":\"courier\"}" | jq
ADMIN=$(logistics_login "$ADMIN_NAME" "$ADMIN_PASS" | jq -er .access_token)
logistics_api "/admin/approve/$COURIER" -H "Authorization: Bearer $ADMIN" --json '{}' | jq
WRITER=$(logistics_login "$COURIER" "$PASSWORD" | jq -er .access_token)
PAIR=$(logistics_login "$CLIENT" "$PASSWORD")
READER=$(echo "$PAIR" | jq -er .access_token)
echo "$PAIR" | jq '{token_type,expires_in}'
```

У курьера сначала `is_active=false`, затем `true`. Для клиента ожидается `expires_in=900`. Поле `refresh_token` лежит в `PAIR`. Логин клиента служит идентификатором владельца.

## 2. Создать посылку, изменить и прочитать

Ещё четыре запроса. Для первого POST обязателен `client_id`. Второй POST меняет статус существующей посылки. `-i` показывает код и заголовок `X-Backend`.

```sh
logistics_api "/shipments/$NUMBER" -i -H "Authorization: Bearer $WRITER" \
  --json "{\"status\":\"created\",\"client_id\":\"$CLIENT\"}"
logistics_api "/shipments/$NUMBER" -i -H "Authorization: Bearer $WRITER" --json '{"status":"in_transit"}'
logistics_api "/shipments/$NUMBER" -H "Authorization: Bearer $READER" | jq
logistics_api "/shipments/$NUMBER/history" -H "Authorization: Bearer $READER" | jq
```

Два ответа `202` означают, что PostgreSQL зафиксировал изменения. Ожидается `source=cache` при быстром чтении и две записи истории. События уходят в RabbitMQ асинхронно.

## 3. Прочитать уведомление, обновить сессию и выйти

Пауза освобождает окно WAF, а заодно даёт истечь 60-секундному TTL кэша. В ответе следующего GET ожидается `source=db`. При повторном чтении без задержки будет `cache`.

```sh
sleep 61
logistics_api "/shipments/$NUMBER" -H "Authorization: Bearer $READER" | jq
INBOX=$(logistics_api /notifications -H "Authorization: Bearer $READER")
echo "$INBOX" | jq
ID=$(echo "$INBOX" | jq -er '.[0].id')
logistics_api "/notifications/$ID/read" -X PATCH -H "Authorization: Bearer $READER" | jq

PAIR=$(logistics_api /auth/refresh --json "$(echo "$PAIR" | jq -c '{refresh_token}')")
READER=$(echo "$PAIR" | jq -er .access_token)
logistics_api /users/me -H "Authorization: Bearer $READER" | jq
logistics_api /auth/logout -i -H "Authorization: Bearer $READER" --json '{}'
logistics_api /notifications -i -H "Authorization: Bearer $READER"
logistics_api "/shipments/$NUMBER" -i -X DELETE -H "Authorization: Bearer $WRITER"
```

После отметки появится `read_at`. Выход вернёт `204`, повторный запрос клиента получит `401`. Курьер вошёл в отдельную сессию, поэтому удаление пройдёт с `202`. Если шлюз отвечает `429`, проверь `Retry-After` и дождись свободного окна. Повторно отправлять использованный refresh нельзя, при этом Auth отзовёт всю связанную с ним сессию.

## 4. Сопоставить строки в трёх базах

Эти команды идут по внутренней сети, лимит WAF на них не расходуется. Выполняй после первых трёх блоков.

```sh
./scripts/compose exec -T backup-scheduler psql -d auth_db -c \
  "SELECT username, role, is_active FROM users WHERE username IN ('$COURIER','$CLIENT')"
./scripts/compose exec -T backup-scheduler psql -d shipment_db -c \
  "SELECT id, event_type, published FROM outbox WHERE payload->>'tracking_no'='$NUMBER' ORDER BY id"
./scripts/compose exec -T backup-scheduler psql -d notification_db -c \
  "SELECT event_id, message, read_at FROM notifications WHERE tracking_no='$NUMBER' ORDER BY id"
./scripts/compose logs --tail=100 event-worker | grep "$NUMBER"
```

Сравни `outbox.id` с `notifications.event_id`. После удаления посылки её текущая история исчезает, а полученные уведомления остаются в ящике клиента.
