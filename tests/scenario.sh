#!/bin/sh
set -eu

# Один номер для запроса в API и для поиска трёх событий у worker.
suffix=$(openssl rand -hex 5)
number="TRK-$suffix"
./scripts/compose run --rm --no-deps \
  -e TEST_SUFFIX="$suffix" -e CACHE_DOWN="${CACHE_DOWN:-}" scenario

# Публикация асинхронная. Даём worker до десяти секунд на обработку.
for attempt in 1 2 3 4 5; do
  sleep 2
  logs=$(./scripts/compose logs --tail=100 event-worker)
  if echo "$logs" | grep -q "shipment.status_changed tracking_no=$number status=created" &&
     echo "$logs" | grep -q "shipment.status_changed tracking_no=$number status=in_transit" &&
     echo "$logs" | grep -q "shipment.deleted tracking_no=$number"; then
    echo "$logs" | grep "tracking_no=$number"
    exit 0
  fi
done

echo "За 10 секунд не найдены все три события для $number" >&2
exit 1
