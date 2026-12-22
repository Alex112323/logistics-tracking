#!/bin/sh
set -eu
umask 077

# Один каталог на запуск. Готовый комплект появляется только после трёх проверок.
mode=${1:-daily}
while true; do
  dir="/backups/services-$(date -u +%Y%m%dT%H%M%SZ)-$$"
  mkdir "$dir.part"
  for database in auth_db shipment_db notification_db; do
    file="$dir.part/$database.dump"
    pg_dump -Fc -d "$database" -f "$file"
    pg_restore -l "$file" >/dev/null
  done
  mv "$dir.part" "$dir"
  echo "$dir"
  find /backups -type f -path '/backups/services-*/?*.dump' -mtime +6 -delete
  find /backups -type d -name 'services-*' -empty -mmin +5 -delete
  if [ "$mode" = once ]; then
    exit 0
  fi
  sleep 86400
done
