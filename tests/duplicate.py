"""Проверка повторной доставки. Отдельная транзакция откатывает тестовые данные."""
import asyncio
from uuid import uuid4

import asyncpg

from worker.main import ShipmentEvent, settings, store


async def check():
    event = ShipmentEvent(event="shipment.status_changed", tracking_no="TEST",
                          client_id="test", status="created")
    event_id = str(uuid4())
    conn = await asyncpg.connect(settings.database_url)
    try:
        tx = conn.transaction()
        await tx.start()
        assert await store(conn, event_id, event)
        assert not await store(conn, event_id, event)
        print("Duplicate ignored")
        await tx.rollback()
    finally:
        await conn.close()


asyncio.run(check())
