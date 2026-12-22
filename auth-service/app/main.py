import logging
import os
from asyncio import to_thread
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Response
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, Field

from common import metrics
from common.api import create_app, resources
from common.security import Identity, Username
from . import db
from .auth import current_user, new_session, passwords, require_admin, rotate

log = logging.getLogger("uvicorn.error")


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with resources(app):
        name = os.environ["ADMIN_USERNAME"]
        if not await db.get_user_by_username(app.state.pool, name):
            password = await to_thread(passwords.hash, os.environ["ADMIN_PASSWORD"])
            await db.create_user(app.state.pool, name, password, "admin")
        yield


app = create_app("Auth Service", "/auth", lifespan)


class UserIn(BaseModel):
    username: Username
    password: str = Field(min_length=8, max_length=128)
    role: Literal["courier", "client"]


class AccessIn(BaseModel):
    role: Literal["admin", "courier", "client"]
    is_active: bool


class RefreshIn(BaseModel):
    refresh_token: str = Field(min_length=1, max_length=256)


class SessionIn(BaseModel):
    client_id: Username | None = None


@app.post("/users/register", status_code=201, include_in_schema=False)
@app.post("/auth/register", status_code=201)
async def register(body: UserIn):
    hashed = await to_thread(passwords.hash, body.password)
    user = await db.create_user(app.state.pool, body.username, hashed, body.role, body.role == "client")
    if not user:
        raise HTTPException(409, "username already exists")
    return user


@app.post("/token", include_in_schema=False)
@app.post("/auth/token")
async def login(response: Response, form: OAuth2PasswordRequestForm = Depends()):
    user = await db.get_user_by_username(app.state.pool, form.username)
    if not user or not await to_thread(passwords.verify, form.password, user["hashed_password"]):
        metrics.auth.labels("failure").inc()
        raise HTTPException(401, "Bad credentials")
    if not user["is_active"]:
        metrics.auth.labels("disabled").inc()
        raise HTTPException(403, "Account inactive")
    pair = await new_session(app.state.pool, user)
    metrics.auth.labels("success").inc()
    response.headers["Cache-Control"] = "no-store"
    return pair


@app.post("/auth/refresh")
async def refresh(body: RefreshIn, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await rotate(app.state.pool, body.refresh_token)


@app.post("/auth/logout", status_code=204)
async def logout(user: Identity = Depends(current_user)):
    await app.state.pool.execute("UPDATE sessions SET revoked_at=now() WHERE id=$1", user.sid)


@app.get("/users/me")
async def me(user: Identity = Depends(current_user)):
    return {"username": user.username, "role": user.role}


@app.post("/internal/session", status_code=204, include_in_schema=False)
async def validate(body: SessionIn, user: Identity = Depends(current_user)):
    if body.client_id is not None:
        if user.role != "courier":
            raise HTTPException(403, "Requires role courier")
        exists = await app.state.pool.fetchval(
            "SELECT 1 FROM users WHERE username=$1 AND role='client' AND is_active", body.client_id)
        if not exists:
            raise HTTPException(422, "Unknown or inactive client")


@app.post("/admin/approve/{username}")
async def approve(username: str, admin: Identity = Depends(require_admin)):
    user = await db.approve_user(app.state.pool, username)
    if not user:
        raise HTTPException(404, "user not found")
    log.info("approved actor=%r user=%r", admin.username, username)
    return {"approved": True, **user}


@app.put("/admin/users/{username}/access")
async def grant(username: str, body: AccessIn, admin: Identity = Depends(require_admin)):
    if username == admin.username:
        raise HTTPException(409, "Cannot change own access")
    user = await db.set_access(app.state.pool, username, body.role, body.is_active)
    if not user:
        raise HTTPException(404, "user not found")
    log.info("access_changed actor=%r user=%r role=%s active=%s", admin.username,
             username, body.role, body.is_active)
    return user
