import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import jwt
from cryptography.hazmat.primitives.serialization import load_pem_private_key
from fastapi import Depends, HTTPException, Request
from passlib.context import CryptContext

from common.security import AUDIENCE, ISSUER, PUBLIC_KEY, Identity, unauthorized, verify

ACCESS_SECONDS = 900
PRIVATE_KEY = load_pem_private_key(Path("/keys/private.pem").read_bytes(), password=None)
if PRIVATE_KEY.public_key().public_numbers() != PUBLIC_KEY.public_numbers():
    raise RuntimeError("JWT key pair does not match")

passwords = CryptContext(schemes=["pbkdf2_sha256"], pbkdf2_sha256__default_rounds=600000)


def digest(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


async def issue(conn, user, sid):
    # Сырой refresh видит только клиент. В базе остаётся его хеш.
    refresh = secrets.token_urlsafe(48)
    await conn.execute("INSERT INTO refresh_tokens(token_hash, session_id) VALUES ($1,$2)",
                       digest(refresh), sid)
    now = datetime.now(timezone.utc)
    claims = {
        "sub": user["username"], "role": user["role"], "sid": str(sid), "jti": str(uuid4()),
        "iss": ISSUER, "aud": AUDIENCE, "iat": now, "exp": now + timedelta(seconds=ACCESS_SECONDS),
    }
    access = jwt.encode(claims, PRIVATE_KEY, algorithm="RS256")
    return {"access_token": access, "refresh_token": refresh, "token_type": "bearer",
            "expires_in": ACCESS_SECONDS}


async def new_session(pool, user):
    async with pool.acquire() as conn, conn.transaction():
        # Пока проверялся пароль, администратор мог заблокировать пользователя.
        active = await conn.fetchval(
            "SELECT 1 FROM users WHERE id=$1 AND role=$2 AND is_active FOR SHARE",
            user["id"], user["role"])
        if not active:
            raise unauthorized()
        sid = uuid4()
        await conn.execute("INSERT INTO sessions(id,user_id) VALUES ($1,$2)", sid, user["id"])
        return await issue(conn, user, sid)


async def rotate(pool, refresh: str):
    token_hash = digest(refresh)
    async with pool.acquire() as conn, conn.transaction():
        # Сначала блокируем всю сессию. Второй запрос увидит уже использованный токен.
        row = await conn.fetchrow(
            """SELECT s.id, u.username, u.role FROM sessions s
               JOIN users u ON u.id=s.user_id
               JOIN refresh_tokens t ON t.session_id=s.id
               WHERE t.token_hash=$1 AND s.revoked_at IS NULL AND s.expires_at>now()
                 AND u.is_active FOR UPDATE OF s""", token_hash)
        if not row:
            raise unauthorized()
        used = await conn.fetchval(
            """UPDATE refresh_tokens SET used_at=now()
               WHERE token_hash=$1 AND used_at IS NULL RETURNING true""", token_hash)
        if used:
            return await issue(conn, row, row["id"])
        await conn.execute("UPDATE sessions SET revoked_at=now() WHERE id=$1", row["id"])
    # Ошибка после commit, иначе отзыв откатится вместе с транзакцией.
    raise unauthorized()


async def current_user(request: Request, user: Identity = Depends(verify)):
    valid = await request.app.state.pool.fetchval(
        """SELECT 1 FROM sessions s JOIN users u ON u.id=s.user_id
           WHERE s.id=$1 AND u.username=$2 AND u.role=$3 AND u.is_active
           AND s.revoked_at IS NULL AND s.expires_at>now()""", user.sid, user.username, user.role)
    if not valid:
        raise unauthorized()
    return user


async def require_admin(user: Identity = Depends(current_user)):
    if user.role != "admin":
        raise HTTPException(403, "Requires role admin")
    return user
