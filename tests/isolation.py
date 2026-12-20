"""Выполняется внутри каждого контейнера с его собственной ролью PostgreSQL."""
import asyncio
import os
import sys
from pathlib import Path

import asyncpg


async def check():
    own = sys.argv[1]
    dsn = os.environ["DATABASE_URL"]
    assert Path("/keys/private.pem").is_file() == (own == "auth_db")
    for database in ("auth_db", "shipment_db", "notification_db"):
        try:
            conn = await asyncpg.connect(dsn, database=database, timeout=5)
        except asyncpg.InsufficientPrivilegeError:
            assert database != own
            print(own, "->", database, "denied")
        else:
            await conn.close()
            assert database == own, f"Unexpected connection to {database}"
            print(own, "->", database, "allowed")


asyncio.run(check())
