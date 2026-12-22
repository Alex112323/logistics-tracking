import asyncpg


async def create_user(pool: asyncpg.Pool, username: str, hashed_password: str, role: str, is_active: bool = True) -> dict | None:
    row = await pool.fetchrow(
        """
        INSERT INTO users (username, hashed_password, role, is_active)
        VALUES ($1, $2, $3, $4)
        ON CONFLICT (username) DO NOTHING
        RETURNING id, username, role, is_active
        """,
        username, hashed_password, role, is_active,
    )
    return dict(row) if row else None


async def get_user_by_username(pool: asyncpg.Pool, username: str) -> dict | None:
    row = await pool.fetchrow(
        "SELECT id, username, hashed_password, role, is_active FROM users WHERE username = $1",
        username,
    )
    return dict(row) if row else None


async def approve_user(pool: asyncpg.Pool, username: str) -> dict | None:
    row = await pool.fetchrow(
        "UPDATE users SET is_active = true WHERE username = $1 RETURNING id, username, role, is_active",
        username,
    )
    return dict(row) if row else None



async def set_access(pool: asyncpg.Pool, username: str, role: str, active: bool):
    async with pool.acquire() as conn, conn.transaction():
        previous = await conn.fetchrow("SELECT id, role FROM users WHERE username=$1 FOR UPDATE", username)
        if not previous:
            return None
        row = await conn.fetchrow(
            """UPDATE users SET role=$2, is_active=$3 WHERE username=$1
               RETURNING username, role, is_active""", username, role, active)
        if not active or previous["role"] != role:
            await conn.execute(
                "UPDATE sessions SET revoked_at=now() WHERE user_id=$1 AND revoked_at IS NULL",
                previous["id"])
        return dict(row)
