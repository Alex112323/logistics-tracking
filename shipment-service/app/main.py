import logging
from contextlib import asynccontextmanager
from typing import Annotated, Literal

import asyncpg
from fastapi import Depends, FastAPI, HTTPException, Path as Param, Request
from pydantic import BaseModel

from common.api import create_app, resources
from common.security import Identity, Username, bearer, check_session, require_role, verify
from . import cache, db

log = logging.getLogger("uvicorn.error")
TrackingNo = Annotated[str, Param(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with resources(app):
        try:
            yield
        finally:
            await cache.client.aclose()


app = create_app("Shipment Service", lifespan=lifespan)


class ShipmentIn(BaseModel):
    status: Literal["created", "in_transit", "out_for_delivery", "delivered", "failed"]
    client_id: Username | None = None


@app.get("/")
async def hello():
    return {"message": "Hello, world!"}


async def change(tracking_no: str, body: ShipmentIn | None):
    try:
        change_result = await db.change_shipment(
            app.state.pool, tracking_no, body.status if body else None, body.client_id if body else None,
        )
    except db.OwnerConflict:
        raise HTTPException(409, "Specify client_id on creation. Owner cannot be changed")
    if not change_result:
        raise HTTPException(404, "shipment not found")
    # Транзакция с посылкой и событием уже завершилась. Дальше обновляем Redis.
    row, event_id = change_result
    await cache.set_status(tracking_no, row if body else None, row["revision"])
    try:
        await db.release_event(app.state.pool, event_id)
    except (asyncpg.PostgresError, OSError, TimeoutError):
        log.warning("deferred outbox release id=%s", event_id)
    return row


@app.post("/shipments/{tracking_no}", status_code=202)
async def upsert(request: Request, tracking_no: TrackingNo, body: ShipmentIn,
                 user: Identity = Depends(verify), token: str = Depends(bearer)):
    if user.role != "courier":
        raise HTTPException(403, "Requires role courier")
    await check_session(request, token, body.client_id)
    return {"source": "db", **await change(tracking_no, body)}


@app.get("/shipments/{tracking_no}")
async def get(tracking_no: TrackingNo, user: Identity = Depends(require_role("client"))):
    row = await cache.get_status(tracking_no)
    source = "cache" if row else "db"
    if not row:
        row = await db.fetch_shipment(app.state.pool, tracking_no)
    if not row:
        raise HTTPException(404, "shipment not found")
    if row["client_id"] != user.username:
        raise HTTPException(403, "Not your shipment")
    if source == "db":
        await cache.set_status(tracking_no, row, row["revision"])
    return {"source": source, **row}


@app.delete("/shipments/{tracking_no}", status_code=202)
async def delete(tracking_no: TrackingNo, user=Depends(require_role("courier"))):
    await change(tracking_no, None)
    return {"deleted": True, "tracking_no": tracking_no}


@app.get("/shipments/{tracking_no}/history")
async def history(tracking_no: TrackingNo, user: Identity = Depends(require_role("client"))):
    rows = await db.history(app.state.pool, tracking_no, user.username)
    if not rows:
        raise HTTPException(404, "shipment not found")
    return [dict(row) for row in rows]
