#!/bin/sh
# Строгий режим выполнения: ошибки и unset-переменные прерывают скрипт
set -eu
# Новые файлы с секретами может читать только владелец.
umask 077
mkdir -p .exam
chmod 700 .exam

# В шаблоне пустое значение после = означает, что нужен случайный секрет.
# Повторный запуск сохраняет пароли, с которыми уже созданы БД и брокер.
touch .exam/env
chmod 600 .exam/env
# -r - предотвращает интерпретацию обратных слэшей
while IFS= read -r line; do
  case "$line" in
    "" | "#"* )
      continue
    ;;
  esac

  name=${line%%=*}
  if grep -q "^$name=" .exam/env; then
    continue
  fi
  case "$line" in
    *=)
      line="$line$(openssl rand -hex 32)"
    ;;
  esac
  echo "$line" >> .exam/env
done < .env.example

# Подписывает только Auth. Каталог ключа доступен лишь владельцу.
mkdir -p .exam/jwt/private
if [ ! -s .exam/jwt/private/key.pem ]; then
  openssl genrsa -out .exam/jwt/private/new.pem 3072
  mv .exam/jwt/private/new.pem .exam/jwt/private/key.pem
fi

# На хосте каталог закрыт. В Auth монтируем один файл для чтения пользователем 10001.
chmod 700 .exam/jwt/private
chmod 444 .exam/jwt/private/key.pem

if [ ! -s .exam/jwt/public.pem ] || [ .exam/jwt/private/key.pem -nt .exam/jwt/public.pem ]; then
  openssl rsa -in .exam/jwt/private/key.pem -pubout -out .exam/jwt/public.pem 2>/dev/null
  chmod 644 .exam/jwt/public.pem # владелец может читать и менять, все остальные — только читать
fi

if [ ! -s .exam/tls/server.crt ]; then
  sh scripts/cert.sh issue
fi

# Вход в Kibana проверяет nginx. Ему нужен файл из одной строки admin:хеш.
password=$(grep '^OPS_PASSWORD=' .exam/env | cut -d= -f2-)
hash=$(printf '%s\n' "$password" | openssl passwd -apr1 -stdin)
echo "admin:$hash" > .exam/ops.htpasswd
chmod 644 .exam/ops.htpasswd
