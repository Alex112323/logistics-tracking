from typing import Annotated

from fastapi import Depends, HTTPException, Path, Query

from common.api import create_app
from common.security import Identity, require_role

app = create_app("Notification Service", "/notifications")
client = Depends(require_role("client"))


@app.get("/notifications")
async def inbox(user: Identity = client, limit: Annotated[int, Query(ge=1, le=100)] = 50,
                before: Annotated[int | None, Query(gt=0)] = None):
    rows = await app.state.pool.fetch(
        """SELECT id, tracking_no, message, created_at, read_at FROM notifications
           WHERE client_id=$1 AND ($2::bigint IS NULL OR id<$2)
           ORDER BY id DESC LIMIT $3""", user.username, before, limit)
    return [dict(row) for row in rows]


@app.patch("/notifications/{notification_id}/read")
async def mark_read(notification_id: Annotated[int, Path(gt=0, le=2**63-1)], user: Identity = client):
    row = await app.state.pool.fetchrow(
        """UPDATE notifications SET read_at=COALESCE(read_at,now())
           WHERE id=$1 AND client_id=$2 RETURNING id, read_at""", notification_id, user.username)
    if not row:
        raise HTTPException(404, "notification not found")
    return dict(row)
