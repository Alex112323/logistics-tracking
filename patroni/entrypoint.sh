#!/bin/sh
set -eu
install -d -m 700 -o postgres -g postgres /var/lib/postgresql/data
exec gosu postgres patroni /etc/patroni/patroni.yml
