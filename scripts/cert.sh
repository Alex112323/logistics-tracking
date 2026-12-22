#!/bin/sh

set -eu
# Новые файлы с секретами может читать только владелец.
umask 077
case "${1:-}" in
  issue|revoke|crl) mode=$1 ;;
  *)
    echo "Использование: sh scripts/cert.sh issue|revoke|crl" >&2
    exit 2
    ;;
esac

ca=.exam/ca
tls=.exam/tls
mkdir -p "$ca/newcerts" "$tls"

# "$@" передаёт аргументы команды, а блок до EOF — настройки через стандартный ввод.
# unique_subject = no позволяет перевыпускать сертификат для того же localhost.
openssl_ca() {
  openssl ca -config /dev/stdin -name local -md sha256 \
    -cert "$ca/ca.crt" -keyfile "$ca/ca.key" "$@" <<EOF
[local]
database = $ca/index.txt
serial = $ca/serial
new_certs_dir = $ca/newcerts
unique_subject = no

[names]
commonName = supplied

[server]
basicConstraints = critical,CA:false
keyUsage = critical,digitalSignature,keyEncipherment
extendedKeyUsage = serverAuth
subjectAltName = DNS:localhost,DNS:waf,IP:127.0.0.1,IP:::1
EOF
}

# Первый запуск. Создаём локальный центр сертификации и его журнал.
if [ ! -e "$ca/ca.key" ]; then
  openssl req -x509 -newkey rsa:3072 -nodes -days 1825 -sha256 -subj '/CN=Logistics Lab CA' \
    -addext 'basicConstraints=critical,CA:TRUE' -addext 'keyUsage=critical,keyCertSign,cRLSign' \
    -keyout "$ca/ca.key" -out "$ca/ca.crt" 2>/dev/null
  touch "$ca/index.txt"
  echo 1000 > "$ca/serial"
fi

# При компрометации сначала отзываем старый сертификат.
if [ "$mode" = revoke ]; then
  openssl_ca -revoke "$tls/server.crt" -crl_reason keyCompromise
fi

# Список отозванных сертификатов (CRL) действует 30 дней.
openssl_ca -gencrl -crldays 30 -out "$ca/ca.crl"
if [ "$mode" = crl ]; then
  exit 0
fi

# Выпускаем новую пару файлов. Рабочие файлы заменяем после проверки.
openssl req -new -newkey rsa:2048 -nodes -subj '/CN=localhost' \
  -keyout "$tls/server.key.new" -out "$ca/server.csr" 2>/dev/null

# Подписываем запрос локальным центром сертификации.
openssl_ca -batch -notext -days 90 -policy names -extensions server \
  -in "$ca/server.csr" -out "$tls/server.crt.new"

# Проверяем подпись и отсутствие нового номера в списке отзыва.
openssl verify -CAfile "$ca/ca.crt" -crl_check -CRLfile "$ca/ca.crl" "$tls/server.crt.new"
mv "$tls/server.key.new" "$tls/server.key"
mv "$tls/server.crt.new" "$tls/server.crt"
