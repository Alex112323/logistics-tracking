"""Проверка подписи одинакова для всех API. Закрытого ключа здесь нет."""
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

import httpx
import jwt
from cryptography.hazmat.primitives.serialization import load_pem_public_key
from fastapi import Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordBearer
from pydantic import BaseModel, Field, ValidationError

# кто выдал токен и для кого он предназначен
ISSUER = "logistics-auth"
AUDIENCE = "logistics-api"

PUBLIC_KEY = load_pem_public_key(Path("/keys/public.pem").read_bytes())
bearer = OAuth2PasswordBearer(tokenUrl="/auth/token")
Username = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_.-]{1,64}$")]


class Identity(BaseModel):
    username: Username
    role: Literal["client", "courier", "admin"]
    sid: UUID


def unauthorized():
    return HTTPException(401, "Invalid or expired session", headers={"WWW-Authenticate": "Bearer"})

# Проверяем подпись JWT и все обязательные поля, а затем превращает содержимое токена в объект Identity
def verify(token: str = Depends(bearer)) -> Identity:
    try:
        payload = jwt.decode(
            token, PUBLIC_KEY, algorithms=["RS256"], issuer=ISSUER, audience=AUDIENCE,
            options={"require": ["sub", "role", "sid", "exp", "iat", "jti"]},
        )
        return Identity(username=payload["sub"], role=payload["role"], sid=payload["sid"])
    except (jwt.PyJWTError, ValidationError):
        raise unauthorized()


async def check_session(request: Request, token: str, client_id: str | None = None):
    # Проверка отзыва сессии и, при создании посылки, существования клиента.
    try:
        response = await request.app.state.auth.post(
            "/internal/session", headers={"Authorization": "Bearer " + token},
            json={"client_id": client_id},
        )
    except httpx.HTTPError:
        raise HTTPException(503, "Auth unavailable")
    if response.status_code == 401:
        raise unauthorized()
    if response.status_code == 422:
        raise HTTPException(422, "Unknown or inactive client")
    if response.status_code != 204:
        raise HTTPException(503, "Auth unavailable")

# фабрика функций-проверок для FastAPI
def require_role(role: str):
    async def authorize(request: Request, user: Identity = Depends(verify), token: str = Depends(bearer)):
        if user.role != role:
            raise HTTPException(403, f"Requires role {role}")
        await check_session(request, token)
        return user
    return authorize
