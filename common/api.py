import logging
from contextlib import asynccontextmanager
from ipaddress import ip_address
from time import perf_counter

import asyncpg
import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from . import metrics
from .config import allowed, denied, settings

# Адреса двух реплик Shipment и Notification в сети api.
SESSION_CLIENTS = {"172.29.85.31", "172.29.85.32", "172.29.85.35", "172.29.85.36"}
log = logging.getLogger("uvicorn.error")


@asynccontextmanager
async def resources(app: FastAPI):
    async with asyncpg.create_pool(settings.database_url, min_size=2, max_size=10,
                                   timeout=3, command_timeout=5) as pool:
        app.state.pool = pool
        async with httpx.AsyncClient(base_url=settings.auth_url, timeout=3, trust_env=False) as auth:
            app.state.auth = auth
            yield


def permitted(address: str) -> bool:
    try:
        ip = ip_address(address)
    except ValueError:
        return False
    return any(ip in net for net in allowed) and not any(ip in net for net in denied)


def create_app(title: str, prefix: str = "", lifespan=resources) -> FastAPI:
    app = FastAPI(title=title, lifespan=lifespan, docs_url=prefix + "/docs",
                  openapi_url=prefix + "/openapi.json", redoc_url=None,
                  swagger_ui_oauth2_redirect_url=None, redirect_slashes=False)

    @app.middleware("http")
    async def access(request: Request, call_next):
        peer = request.client.host
        # Uvicorn сохраняет адрес прямого соединения. Заголовку с IP клиента
        # доверяем только тогда, когда запрос пришёл от нашего HAProxy.
        proxied = peer == settings.trusted_proxy
        address = request.headers.get("x-real-ip", "") if proxied else peer
        probe = request.url.path in ("/healthz", "/readyz") and (not proxied or not address)
        if request.url.path == "/metrics":
            authorized = peer == settings.prometheus_ip
        elif request.url.path == "/internal/session":
            # На внутреннем порту HAProxy записывает адрес вызывающего сервиса.
            authorized = proxied and address in SESSION_CLIENTS
        else:
            authorized = probe or (proxied and permitted(address))
        if not authorized:
            log.warning("acl_denied ip=%r", address)
            return JSONResponse({"detail": "IP forbidden"}, status_code=403)
        start = perf_counter()
        code = 500
        try:
            response = await call_next(request)
            code = response.status_code
            return response
        finally:
            route = getattr(request.scope.get("route"), "path", "unknown")
            if route not in ("/metrics", "/healthz", "/readyz"):
                metrics.requests.labels(route, request.method, str(code)).inc()
                metrics.latency.labels(route).observe(perf_counter() - start)
                log.info("request ip=%s route=%s method=%s status=%s", address, route, request.method, code)

    @app.get("/healthz")
    async def healthz():
        return {"status": "ok"}

    @app.get("/readyz")
    async def readyz(request: Request):
        try:
            if await request.app.state.pool.fetchval("SELECT pg_is_in_recovery()", timeout=2):
                raise HTTPException(503, "database read-only")
        except (asyncpg.PostgresError, OSError, TimeoutError):
            raise HTTPException(503, "database unavailable")
        return {"status": "ready"}

    @app.get("/metrics", include_in_schema=False)
    async def export():
        return Response(generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST})

    return app
