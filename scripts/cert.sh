#!/bin/sh
set -eu
umask 077
mode=$1
ca=.exam/ca
tls=.exam/tls

# Первый запуск. Создаём локальный центр сертификации и его журнал.
if [ ! -e "$ca/ca.key" ]; then
  openssl req -x509 -newkey rsa:3072 -nodes -days 1825 -sha256 -subj '/CN=Logistics Lab CA' \
    -addext 'basicConstraints=critical,CA:TRUE' -addext 'keyUsage=critical,keyCertSign,cRLSign' \
    -keyout "$ca/ca.key" -out "$ca/ca.crt" 2>/dev/null
  touch "$ca/index.txt"
  echo 1000 > "$ca/serial"
fi

# При компрометации сначала отзываем старый сертификат.
case "$mode" in
  revoke)
    openssl ca -config waf/ca.cnf -revoke "$tls/server.crt" -crl_reason keyCompromise ;;
  issue|crl) ;;
  *) exit 2 ;;
esac
openssl ca -config waf/ca.cnf -gencrl -out "$ca/ca.crl"
if [ "$mode" = crl ]; then
  exit 0
fi

# Выпускаем новую пару файлов. Рабочие файлы заменяем после проверки.
openssl req -new -newkey rsa:2048 -nodes -subj '/CN=localhost' \
  -keyout "$tls/server.key.new" -out "$ca/server.csr" 2>/dev/null
openssl ca -batch -config waf/ca.cnf -in "$ca/server.csr" -notext -out "$tls/server.crt.new"
openssl verify -CAfile "$ca/ca.crt" -crl_check -CRLfile "$ca/ca.crl" "$tls/server.crt.new"
mv "$tls/server.key.new" "$tls/server.key"
mv "$tls/server.crt.new" "$tls/server.crt"
