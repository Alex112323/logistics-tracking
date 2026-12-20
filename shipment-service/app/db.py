import json

import asyncpg


async def fetch_shipment(pool: asyncpg.Pool, tracking_no: str) -> dict | None:
    row = await pool.fetchrow(
        "SELECT tracking_no, status, client_id, updated_at, revision FROM shipments WHERE tracking_no=$1",
        tracking_no,
    )
    return dict(row) if row else None


class OwnerConflict(Exception):
    pass


async def change_shipment(pool: asyncpg.Pool, tracking_no: str, status: str | None, client_id: str | None = None):
    async with pool.acquire() as conn, conn.transaction():
        if status is None:
            event = "shipment.deleted"
            row = await conn.fetchrow(
                """DELETE FROM shipments WHERE tracking_no=$1
                   RETURNING tracking_no, status, client_id, clock_timestamp() AS updated_at,
                             nextval('shipment_revision') AS revision""",
                tracking_no,
            )
            if row is None:
                return None
        else:
            event = "shipment.status_changed"
            if client_id is None:
                row = await conn.fetchrow(
                    """UPDATE shipments SET status=$2, updated_at=clock_timestamp(),
                              revision=nextval('shipment_revision') WHERE tracking_no=$1
                       RETURNING tracking_no, status, client_id, updated_at, revision""",
                    tracking_no, status)
            else:
                row = await conn.fetchrow(
                    """INSERT INTO shipments (tracking_no, status, client_id)
                       VALUES ($1,$2,$3)
                       ON CONFLICT (tracking_no) DO UPDATE
                       SET status=EXCLUDED.status, updated_at=clock_timestamp(),
                           revision=nextval('shipment_revision')
                       WHERE shipments.client_id=EXCLUDED.client_id
                       RETURNING tracking_no, status, client_id, updated_at, revision""",
                    tracking_no, status, client_id)
            if not row or not row["client_id"]:
                raise OwnerConflict
            await conn.execute(
                """INSERT INTO status_history(tracking_no, revision, status, updated_at)
                   VALUES ($1,$2,$3,$4)""", tracking_no, row["revision"], row["status"], row["updated_at"])

        # После commit API обновит кэш и вызовет release_event. Если процесс
        # завершится раньше, dispatcher сам увидит событие через 5 секунд.
        event_id = await conn.fetchval(
            """INSERT INTO outbox (event_type, payload, available_at)
               VALUES ($1, $2::jsonb, clock_timestamp() + interval '5 seconds') RETURNING id""",
            event, json.dumps({"event": event, **row}, default=str),
        )
        return dict(row), event_id


async def release_event(pool: asyncpg.Pool, event_id: int) -> None:
    await pool.execute("UPDATE outbox SET available_at=now() WHERE id=$1", event_id)


async def history(pool: asyncpg.Pool, tracking_no: str, owner: str):
    return await pool.fetch(
        """SELECT h.status, h.updated_at, h.revision FROM status_history h
           JOIN shipments s USING (tracking_no)
           WHERE s.tracking_no=$1 AND s.client_id=$2 ORDER BY h.revision""", tracking_no, owner)
