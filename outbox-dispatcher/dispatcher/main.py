import asyncio
import json
import logging

import aio_pika
from prometheus_client import Counter, start_http_server

from . import db
from .config import settings

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("outbox-dispatcher")
sends = Counter("outbox_sends", "AMQP delivery attempts", ["result"])


async def dispatch(pool, exchange):
    async with db.batch(pool) as (rows, confirmed):
        for row in rows:
            message = aio_pika.Message(
                body=json.dumps(row["payload"]).encode(),
                message_id=str(row["id"]),
                content_type="application/json",
                delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
            )
            try:
                await exchange.publish(message, routing_key=row["event_type"], mandatory=True, timeout=5)
            except Exception:
                sends.labels("error").inc()
                log.exception("publish failed id=%s", row["id"])
                break
            confirmed.append(row["id"])
            sends.labels("confirmed").inc()
    if confirmed:
        log.info("published ids=%s", confirmed)
    if len(confirmed) < len(rows):
        await asyncio.sleep(2)
    elif not rows:
        await asyncio.sleep(settings.poll_interval_ms / 1000)


async def run():
    start_http_server(9101)
    async with await db.init_pool() as pool, await aio_pika.connect_robust(settings.rabbitmq_url) as conn:
        channel = await conn.channel(publisher_confirms=True, on_return_raises=True)
        exchange = await channel.declare_exchange(settings.exchange_name, aio_pika.ExchangeType.TOPIC, durable=True)
        # Создаём маршрут сами, чтобы первая публикация не зависела от запуска worker.
        queue = await channel.declare_queue("events.raw", durable=True, arguments={"x-queue-type": "quorum"})
        await queue.bind(exchange, routing_key="shipment.*")
        while True:
            try:
                await dispatch(pool, exchange)
            except Exception:
                log.exception("dispatch interrupted, retrying")
                await asyncio.sleep(2)


if __name__ == "__main__":
    asyncio.run(run())
