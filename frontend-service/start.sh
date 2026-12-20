#!/bin/sh
set -eu

# Nginx применяет первое совпавшее правило. Запреты идут перед разрешениями.
{
  for cidr in $(echo "$ACL_DENY_CIDRS" | tr ',' ' '); do
    echo "deny $cidr;"
  done
  for cidr in $(echo "$ACL_ALLOW_CIDRS" | tr ',' ' '); do
    echo "allow $cidr;"
  done
  echo "deny all;"
} > /tmp/acl.conf

exec nginx -g 'daemon off;'
