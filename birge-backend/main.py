from contextlib import asynccontextmanager
import asyncio
import logging
import os
import re
import sys
import time
from uuid import uuid4

import httpx
import redis
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

import database
from config import (
    ALLOWED_ORIGIN_REGEX,
    ALLOWED_ORIGINS,
    IS_PRODUCTION,
    REDIS_URL,
    check_allowed_origins,
    require_auth_proxy_secret,
)
from dependencies import get_current_admin
from auth import close_telegram_client
from geo import close_geo_clients
from logging_config import bind_request_id, configure_logging, reset_request_id
from push_service import close_push_clients, drain_inflight_pushes
from rate_limit import (
    RATE_LIMIT_UNAVAILABLE_DETAIL,
    RateLimitUnavailableError,
    close_rate_limiter,
)
from realtime import start_realtime, stop_realtime
from routers.admin import router as admin_router
from routers.auth import router as auth_router
from routers.oauth import router as oauth_router
from routers.bot import TELEGRAM_WEBHOOK_SECRET, router as bot_router, telegram_webhook
from routers.chat import router as chat_router
from routers.places import router as places_router
from routers.push import router as push_router
from routers.reports import router as reports_router
from routers.reviews import create_review, router as reviews_router
from routers.trip_requests import router as trip_requests_router
from routers.trips import router as trips_router
from routers.trips_realtime import router as trips_realtime_router
from routers.users import router as users_router
from routers.users_privacy import router as users_privacy_router
from sentry_config import init_sentry
from slo import record_request
from time_utils import get_bishkek_today_str
from trip_maintenance import (
    cleanup_stale_trips,
    reminder_loop,
    retention_enabled,
    retention_loop,
    run_cleanup_if_leader,
    stale_cleanup_loop,
)

# Ensure UTF-8 console output on Windows and Linux alike.
for _stream in (sys.stdout, sys.stderr):
    if _stream is not None and hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass

configure_logging()
logger = logging.getLogger("birge")
init_sentry()

# Fail at import time (before uvicorn serves) instead of silently collapsing
# every visitor into one shared auth rate-limit bucket. A missing CORS list
# uses a safe canonical fallback and only logs a warning.
try:
    require_auth_proxy_secret()
except RuntimeError as exc:
    logger.critical("[Config] %s", exc)
    raise

check_allowed_origins()

__all__ = [
    "ALLOWED_ORIGINS",
    "app",
    "cleanup_stale_trips",
    "create_review",
    "get_bishkek_today_str",
    "get_current_admin",
    "telegram_webhook",
]


async def _register_telegram_webhook() -> None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    render_url = os.environ.get("RENDER_EXTERNAL_URL", "").strip()
    if not token or not render_url:
        logger.info("[Telegram] Bot token or RENDER_EXTERNAL_URL missing; webhook skipped")
        return

    webhook_url = f"{render_url}/bot/webhook"
    webhook_payload = {"url": webhook_url}
    if TELEGRAM_WEBHOOK_SECRET:
        webhook_payload["secret_token"] = TELEGRAM_WEBHOOK_SECRET

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"https://api.telegram.org/bot{token}/setWebhook",
                json=webhook_payload,
            )
        result = resp.json()
        if result.get("ok"):
            logger.info("[Telegram] Webhook registered: %s", webhook_url)
        else:
            logger.warning("[Telegram] Webhook registration failed: %s", result.get("description"))
    except Exception as exc:
        logger.warning("[Telegram] Webhook registration error: %s", type(exc).__name__)


def web_background_loops_enabled() -> bool:
    """Allow offloading maintenance loops to ``python -m worker`` when disabled on web."""
    raw = os.environ.get("WEB_BACKGROUND_LOOPS_ENABLED", "true").strip().lower()
    return raw not in {"0", "false", "no", "off"}


async def startup_tasks() -> list[asyncio.Task]:
    """Run startup cleanup, start background loops, and register webhook."""
    tasks: list[asyncio.Task] = []
    if web_background_loops_enabled():
        try:
            startup_stats = await asyncio.to_thread(run_cleanup_if_leader)
            if startup_stats:
                logger.info("[Startup] Stale trip cleanup completed: %s", startup_stats)
            else:
                logger.info(
                    "[Startup] Stale trip cleanup skipped: another worker holds the lease"
                )
        except Exception:
            logger.exception("[Startup] Stale trip cleanup failed")

        tasks = [
            asyncio.create_task(stale_cleanup_loop(), name="birge-stale-cleanup"),
            asyncio.create_task(reminder_loop(), name="birge-trip-reminders"),
        ]
        # Retention is opt-in: without an explicit RETENTION_ENABLED flag a deploy
        # must not delete data, so the loop is not even started.
        if retention_enabled():
            tasks.append(
                asyncio.create_task(retention_loop(), name="birge-data-retention")
            )
        else:
            logger.info("[Retention] Disabled; set RETENTION_ENABLED=true to enable")
    else:
        logger.info(
            "[Startup] Web background loops disabled (WEB_BACKGROUND_LOOPS_ENABLED=false)"
        )
    await _register_telegram_webhook()
    return tasks


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifecycle: startup -> yield -> shutdown."""
    await start_realtime()
    bg_tasks: list[asyncio.Task] = []
    try:
        bg_tasks = await startup_tasks()
        yield
    finally:
        for task in bg_tasks:
            task.cancel()
        if bg_tasks:
            await asyncio.gather(*bg_tasks, return_exceptions=True)
        await drain_inflight_pushes()
        await close_push_clients()
        await close_geo_clients()
        await close_telegram_client()
        await stop_realtime()
        await close_rate_limiter()


app = FastAPI(
    title="Birge API - MVP Backend",
    lifespan=lifespan,
    # Public API docs are useful in development but unnecessary attack surface
    # in production. The schema is exported at build time for frontend types.
    docs_url=None if IS_PRODUCTION else "/docs",
    redoc_url=None if IS_PRODUCTION else "/redoc",
    openapi_url=None if IS_PRODUCTION else "/openapi.json",
)


@app.exception_handler(RateLimitUnavailableError)
async def rate_limit_unavailable_handler(_request, _exc):
    """Fail closed when a sensitive limit cannot use its shared Redis store."""
    return JSONResponse(
        status_code=503,
        content={"detail": RATE_LIMIT_UNAVAILABLE_DETAIL},
    )


_CORS_EXPOSE_HEADERS = ["X-Request-ID", "X-Has-More"]


def _apply_cors_headers(request, response) -> None:
    origin = request.headers.get("origin")
    response.headers["Vary"] = "Origin"
    if origin is None:
        return
    response.headers["Access-Control-Allow-Credentials"] = "true"
    response.headers["Access-Control-Expose-Headers"] = ", ".join(
        _CORS_EXPOSE_HEADERS
    )
    if (
        "*" in ALLOWED_ORIGINS
        or origin in ALLOWED_ORIGINS
        or (ALLOWED_ORIGIN_REGEX and re.fullmatch(ALLOWED_ORIGIN_REGEX, origin))
    ):
        response.headers["Access-Control-Allow-Origin"] = origin


def _apply_security_headers(request, response) -> None:
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = (
        "geolocation=(self), camera=(), microphone=(), payment=()"
    )
    response.headers["Content-Security-Policy"] = (
        "frame-ancestors 'none'; base-uri 'self'; object-src 'none'"
    )
    is_authenticated = "authorization" in request.headers
    existing_cc = response.headers.get("cache-control", "").lower()
    if (
        is_authenticated
        or request.url.path == "/users"
        or request.url.path.startswith(("/auth/", "/users/", "/internal/"))
    ):
        # Allow explicit private client caching on the read-only place catalog.
        if not (request.url.path == "/geo/places" and existing_cc.startswith("private")):
            response.headers["Cache-Control"] = "no-store"
            response.headers["Pragma"] = "no-cache"
    if IS_PRODUCTION:
        response.headers["Strict-Transport-Security"] = (
            "max-age=31536000; includeSubDomains"
        )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request, _exc):
    """Keep baseline headers on the 500 response built outside middleware."""
    request_id = getattr(request.state, "request_id", None) or uuid4().hex
    response = JSONResponse(
        status_code=500,
        content={"detail": "Internal Server Error"},
    )
    response.headers["X-Request-ID"] = request_id
    _apply_security_headers(request, response)
    _apply_cors_headers(request, response)
    return response


_DEFAULT_MAX_BODY_BYTES = 1 * 1024 * 1024
_UPLOAD_MAX_BODY_BYTES = 6 * 1024 * 1024
_UPLOAD_BODY_PATHS = frozenset({"/users/me/photo", "/users/me/car-photo"})


class BodySizeLimitMiddleware:
    """Pure ASGI body-size guard enforcing limits without buffering SSE/WS streams."""

    def __init__(self, app) -> None:
        self.app = app

    @staticmethod
    def _limit_for_path(path: str) -> int:
        if path in _UPLOAD_BODY_PATHS:
            return _UPLOAD_MAX_BODY_BYTES
        return _DEFAULT_MAX_BODY_BYTES

    @staticmethod
    async def _send_error(scope, receive, send, status_code: int, detail: str) -> None:
        response = JSONResponse(
            status_code=status_code,
            content={"detail": detail},
        )
        await response(scope, receive, send)

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or scope.get("method") in {"GET", "HEAD", "OPTIONS"}:
            await self.app(scope, receive, send)
            return

        limit = self._limit_for_path(scope.get("path", ""))
        content_lengths: list[bytes] = []
        has_transfer_encoding = False
        has_bearer_auth = False
        for header_name, header_val in scope.get("headers") or ():
            lowered = header_name.lower()
            if lowered == b"content-length":
                content_lengths.append(header_val)
            elif lowered == b"transfer-encoding":
                has_transfer_encoding = True
            elif lowered == b"authorization" and header_val.startswith(b"Bearer "):
                has_bearer_auth = True

        if content_lengths and has_transfer_encoding:
            await self._send_error(
                scope, receive, send, 400, "Conflicting Content-Length and Transfer-Encoding"
            )
            return

        if content_lengths:
            parsed_lengths: set[int] = set()
            for raw_cl in content_lengths:
                try:
                    decoded = raw_cl.decode("ascii").strip()
                except UnicodeDecodeError:
                    await self._send_error(
                        scope, receive, send, 400, "Invalid Content-Length header"
                    )
                    return
                if not re.fullmatch(r"[0-9]+", decoded):
                    await self._send_error(
                        scope, receive, send, 400, "Invalid Content-Length header"
                    )
                    return
                parsed_lengths.add(int(decoded))
            if len(parsed_lengths) != 1:
                await self._send_error(
                    scope, receive, send, 400, "Conflicting Content-Length headers"
                )
                return
            content_length = next(iter(parsed_lengths))
            if content_length > limit:
                await self._send_error(
                    scope, receive, send, 413, "Request body is too large"
                )
                return
            await self.app(scope, receive, send)
            return

        # Reject unauthenticated chunked photo uploads before buffering up to 6 MB.
        if scope.get("path", "") in _UPLOAD_BODY_PATHS and not has_bearer_auth:
            await self._send_error(scope, receive, send, 401, "Not authenticated")
            return

        # Chunked / length-less bodies are capped before FastAPI parses them
        # because FastAPI wraps body-read errors into HTTP 400.
        chunks: list[bytes] = []
        bytes_seen = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            if message["type"] != "http.request":
                continue
            chunk = message.get("body", b"")
            if chunk:
                bytes_seen += len(chunk)
                if bytes_seen > limit:
                    await self._send_error(
                        scope, receive, send, 413, "Request body is too large"
                    )
                    return
                chunks.append(chunk)
            if not message.get("more_body", False):
                break

        buffered_body = b"".join(chunks)
        body_sent = False

        async def _replay_receive():
            nonlocal body_sent
            if not body_sent:
                body_sent = True
                return {"type": "http.request", "body": buffered_body, "more_body": False}
            return await receive()

        await self.app(scope, _replay_receive, send)


# Add the body guard before the HTTP middleware decorators so request-id and
# security headers wrap its 400/413 responses.
app.add_middleware(BodySizeLimitMiddleware)


def _route_label(request) -> str:
    route = request.scope.get("route")
    return getattr(route, "path", None) or (
        request.url.path if request.url.path in {"/health", "/ready"} else "<unmatched>"
    )


@app.middleware("http")
async def request_id_middleware(request, call_next):
    """Attach a stable request id to every response and log record."""
    incoming = request.headers.get("X-Request-ID", "").strip()
    request_id = incoming[:128] if incoming else uuid4().hex
    request.state.request_id = request_id
    token = bind_request_id(request_id)
    started = time.perf_counter()
    try:
        response = await call_next(request)
        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        record_request(_route_label(request), response.status_code, duration_ms)
        response.headers["X-Request-ID"] = request_id
        logger.info(
            "request.complete",
            extra={
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": duration_ms,
            },
        )
        return response
    except Exception:
        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        record_request(_route_label(request), 500, duration_ms)
        logger.exception(
            "request.failed",
            extra={
                "method": request.method,
                "path": request.url.path,
                "status_code": 500,
                "duration_ms": duration_ms,
            },
        )
        raise
    finally:
        reset_request_id(token)


@app.middleware("http")
async def security_headers_middleware(request, call_next):
    """Add baseline browser protections to every API response."""
    response = await call_next(request)
    _apply_security_headers(request, response)
    return response


app.include_router(auth_router)
app.include_router(oauth_router)
app.include_router(trips_router)
app.include_router(trips_realtime_router)
app.include_router(users_privacy_router)
app.include_router(users_router)
app.include_router(trip_requests_router)
app.include_router(chat_router)
app.include_router(places_router)
app.include_router(reviews_router)
app.include_router(reports_router)
app.include_router(bot_router)
app.include_router(admin_router)
app.include_router(push_router)


@app.get("/health")
def health_check():
    """Public liveness probe for uptime monitoring."""
    return {"status": "ok"}


@app.get("/ready")
def readiness_check():
    """Readiness: database is reachable and optional Redis is configured."""
    try:
        with database.engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception as exc:
        logger.exception("[Readiness] Database check failed")
        raise HTTPException(status_code=503, detail="Database is not ready") from exc

    if REDIS_URL:
        client = None
        try:
            client = redis.Redis.from_url(
                REDIS_URL,
                protocol=2,
                socket_connect_timeout=2,
                socket_timeout=2,
            )
            client.ping()
        except Exception as exc:
            logger.warning("[Readiness] Redis check failed: %s", type(exc).__name__)
            raise HTTPException(status_code=503, detail="Redis is not ready") from exc
        finally:
            if client is not None:
                client.close()

    return {"status": "ready"}


app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_origin_regex=ALLOWED_ORIGIN_REGEX,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=_CORS_EXPOSE_HEADERS,
)
