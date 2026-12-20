import asyncio
import logging
from typing import Literal

import aio_pika
import asyncpg
from prometheus_client import Counter, start_http_server
from pydantic import BaseModel, Field

from .config import settings

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("event-worker")
received = Counter("worker_received", "Consumed shipment messages")
outcome = Counter("notification_events", "Processing result", ["result"])

STATUS = {
    "created": "зарегистрирована",
    "in_transit": "в пути",
    "out_for_delivery": "передана курьеру",
    "delivered": "доставлена",
    "failed": "не доставлена",
}


class ShipmentEvent(BaseModel):
    event: Literal["shipment.status_changed", "shipment.deleted"]
    tracking_no: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    client_id: str = Field(min_length=1, max_length=64)
    status: Literal["created", "in_transit", "out_for_delivery", "delivered", "failed"]


async def store(conn, event_id, event):
    description = "удалена" if event.event == "shipment.deleted" else STATUS[event.status]
    text = f"Посылка {event.tracking_no} {description}"
    async with conn.transaction():
        first = await conn.fetchval(
            """INSERT INTO processed_events(event_id) VALUES ($1)
               ON CONFLICT DO NOTHING RETURNING true""", event_id)
        if first:
            await conn.execute(
                """INSERT INTO notifications(event_id,client_id,tracking_no,message)
                   VALUES ($1,$2,$3,$4)""", event_id, event.client_id, event.tracking_no, text)
        return bool(first)


async def handle_message(pool, message):
    received.inc()
    try:
        if not message.message_id:
            raise ValueError("Missing message_id")
        event = ShipmentEvent.model_validate_json(message.body)
    except ValueError:
        outcome.labels("invalid").inc()
        log.error("invalid shipment event id=%s", message.message_id)
        await message.reject(requeue=False)
        return

    try:
        async with pool.acquire() as conn:
            first = await store(conn, message.message_id, event)
    except (asyncpg.PostgresError, asyncpg.InterfaceError, OSError, TimeoutError):
        outcome.labels("retry").inc()
        log.exception("storage unavailable, retrying event id=%s", message.message_id)
        await asyncio.sleep(2)
        await message.nack(requeue=True)
        return
    # ACK только после commit. Сбой перед ACK приведёт к безопасной повторной доставке.
    await message.ack()
    outcome.labels("created" if first else "duplicate").inc()
    log.info("id=%s event=%s tracking_no=%s status=%s", message.message_id,
             event.event, event.tracking_no, event.status)


async def run():
    start_http_server(9101)
    async with asyncpg.create_pool(settings.database_url, min_size=1, max_size=4,
                                   timeout=3, command_timeout=5) as pool:
        async with await aio_pika.connect_robust(settings.rabbitmq_url) as connection:
            channel = await connection.channel()
            await channel.set_qos(prefetch_count=1)
            exchange = await channel.declare_exchange(settings.exchange_name, aio_pika.ExchangeType.TOPIC,
                                                       durable=True)
            queue = await channel.declare_queue(settings.queue_name, durable=True,
                                                arguments={"x-queue-type": "quorum"})
            await queue.bind(exchange, routing_key="shipment.*")
            log.info("worker started, queue=%s", settings.queue_name)

            async def consume(message):
                await handle_message(pool, message)

            await queue.consume(consume)
            await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(run())
