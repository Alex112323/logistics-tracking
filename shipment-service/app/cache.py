import json
import logging

import redis.asyncio as redis
from redis.exceptions import RedisError

from common import metrics
from .config import settings

log = logging.getLogger("tracking.cache")
client = redis.from_url(
    settings.redis_url, decode_responses=True,
    socket_connect_timeout=0.25, socket_timeout=0.25,
)

# Первые 20 символов — версия с ведущими нулями. Строки одной длины можно
# сравнить без округления больших чисел. Redis выполняет весь блок Lua атомарно.
# При удалении сохраняем новую версию с JSON null, чтобы старый GET её не затёр.
UPDATE = """
local current = redis.call('GET', KEYS[1])
if not current or string.sub(current, 1, 20) <= ARGV[1] then
    redis.call('SET', KEYS[1], ARGV[1] .. ARGV[2], 'EX', ARGV[3])
    return 1
end
return 0
"""


def status_key(tracking_no: str) -> str:
    return f"shipment:v3:{tracking_no}"


async def get_status(tracking_no: str) -> dict | None:
    try:
        raw = await client.get(status_key(tracking_no))
        value = json.loads(raw[20:]) if raw else None
        metrics.cache.labels("hit" if value else "miss").inc()
        return value
    except (RedisError, ValueError):
        log.warning("cache read failed")
        metrics.cache.labels("read_error").inc()
        return None


async def set_status(tracking_no: str, payload: dict | None, revision: int) -> None:
    try:
        written = await client.eval(
            UPDATE, 1, status_key(tracking_no), f"{revision:020d}",
            json.dumps(payload, default=str), settings.status_ttl_sec,
        )
        metrics.cache.labels("write" if written else "stale").inc()
    except RedisError:
        log.warning("cache write failed")
        metrics.cache.labels("write_error").inc()
