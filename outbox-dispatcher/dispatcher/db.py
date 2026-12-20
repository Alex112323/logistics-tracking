import json
from contextlib import asynccontextmanager

import asyncpg

from .config import settings


async def init_pool() -> asyncpg.Pool:
    return await asyncpg.create_pool(
        dsn=settings.database_url,
        min_size=1,
        max_size=3,
        timeout=5,
        command_timeout=5,
        init=lambda conn: conn.set_type_codec(
            "jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog",
        ),
    )


@asynccontextmanager
async def batch(pool: asyncpg.Pool):
    # До выхода из транзакции другие диспетчеры пропускают занятые строки.
    async with pool.acquire() as conn, conn.transaction():
        rows = await conn.fetch(
            """SELECT id, event_type, payload FROM outbox
               WHERE NOT published AND available_at <= now()
               ORDER BY id LIMIT $1 FOR UPDATE SKIP LOCKED""",
            settings.batch_size,
        )
        confirmed = []
        # dispatch заполняет список confirmed, пока мы ждём внутри yield.
        yield rows, confirmed
        if confirmed:
            await conn.execute(
                """UPDATE outbox SET published=true, published_at=now()
                   WHERE id=ANY($1::bigint[])""",
                confirmed,
            )
