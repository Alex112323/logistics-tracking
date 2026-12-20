#!/bin/sh
set -eu
id=$(./scripts/compose ps -q tracking-cache)
# Вернём Redis в работу и при успешном тесте, и при ошибке.
trap 'docker unpause "$id" >/dev/null' EXIT
docker pause "$id" >/dev/null
CACHE_DOWN=1 sh tests/scenario.sh
