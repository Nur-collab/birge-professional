"""Shared runtime configuration flags.

Environment values are loaded here first so every module sees the same
production flag regardless of import order.
"""
import logging
import os

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger("birge")

IS_PRODUCTION = bool(os.environ.get("RENDER")) or os.environ.get("ENVIRONMENT", "").lower() == "production"

# Shared rate limits and SSE/WebSocket Pub/Sub. Empty means in-process mode.
REDIS_URL = os.environ.get("REDIS_URL", "").strip()

# Exact browser origins allowed by CORS and cookie CSRF checks. The local
# defaults are for development only; production uses the canonical origin
# below unless ALLOWED_ORIGINS is set explicitly.
_DEFAULT_ALLOWED_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:4173",
]
# A missing ALLOWED_ORIGINS must not block a deploy. Keep one known-good
# production origin instead of the old Vercel/Firebase domain list.
_PRODUCTION_FALLBACK_ALLOWED_ORIGINS = [
    "https://birge-professional.vercel.app",
]
# Native Capacitor/Ionic WebView origins running packaged mobile apps on device.
NATIVE_WEBVIEW_ORIGINS = (
    "capacitor://localhost",
    "ionic://localhost",
    "https://localhost",
)


def _fallback_allowed_origins(production: bool) -> list[str]:
    """Return the built-in origins for development or production."""
    if production:
        return list(_PRODUCTION_FALLBACK_ALLOWED_ORIGINS)
    return list(_DEFAULT_ALLOWED_ORIGINS)


_env_allowed_origins = [
    origin.strip().rstrip("/")
    for origin in os.environ.get("ALLOWED_ORIGINS", "").split(",")
    if origin.strip()
]
_USES_DEFAULT_ALLOWED_ORIGINS = not _env_allowed_origins
ALLOWED_ORIGINS = list(
    dict.fromkeys(
        [
            *(
                _env_allowed_origins
                or _fallback_allowed_origins(IS_PRODUCTION)
            ),
            *NATIVE_WEBVIEW_ORIGINS,
        ]
    )
)
ALLOWED_ORIGIN_REGEX = os.environ.get("CORS_ORIGIN_REGEX", "").strip() or None

# The frontend always calls the same-origin /api/auth proxy: Vite forwards it
# to the API in development, vercel.json forwards it in production. The refresh
# cookie is therefore first-party everywhere and can use SameSite=Lax.
AUTH_COOKIE_PATH = os.environ.get("AUTH_COOKIE_PATH", "/api/auth").strip() or "/api/auth"

# Shared secret that the Vercel rewrite injects into /api/auth requests. Only a
# request carrying it may trust the middleware's x-auth-client-ip header;
# without it the backend falls back to Cloudflare's CF-Connecting-IP, which is
# not spoofable but is shared by every visitor behind the Vercel edge.
AUTH_PROXY_SECRET = os.environ.get("AUTH_PROXY_SECRET", "").strip()
if not AUTH_COOKIE_PATH.startswith("/"):
    AUTH_COOKIE_PATH = f"/{AUTH_COOKIE_PATH}"


def check_allowed_origins() -> None:
    """Warn when production uses the built-in fallback origin.

    A missing environment variable is a configuration mistake, but it
    must not block a deploy: the fallback is one known production
    origin, not the old domain list.
    """
    if (
        IS_PRODUCTION
        and _USES_DEFAULT_ALLOWED_ORIGINS
        and not ALLOWED_ORIGIN_REGEX
    ):
        logger.warning(
            "[Config] ALLOWED_ORIGINS is not set; allowing only %s. "
            "Set ALLOWED_ORIGINS explicitly if the frontend origin changes.",
            ", ".join(_PRODUCTION_FALLBACK_ALLOWED_ORIGINS),
        )


def require_auth_proxy_secret() -> None:
    """Refuse to start production without the Vercel proxy secret.

    An unset secret silently places every visitor in one shared Cloudflare
    rate-limit bucket, so per-IP limits stop protecting individual users. That
    is a deployment mistake: a failed deploy with a clear log is safer than a
    quiet degradation nobody notices.
    """
    if IS_PRODUCTION and not AUTH_PROXY_SECRET:
        raise RuntimeError(
            "AUTH_PROXY_SECRET is required when IS_PRODUCTION is true. Set it "
            "on Render to the same value as ORIGIN_SECRET in the Vercel "
            "project; otherwise every /api/auth request falls back to one "
            "shared Cloudflare IP bucket."
        )
