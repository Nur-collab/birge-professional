"""Third-party identity verification for Google and Sign in with Apple.

The client only ever sends the provider's signed ID token. The server verifies
its signature against the provider JWKS and checks ``iss``/``aud``/``exp``, so a
forged user id or email from the browser is never trusted.
"""
from __future__ import annotations

import functools
import logging
import os
from typing import Any

import jwt

logger = logging.getLogger("birge")

GOOGLE_ISSUERS = ("https://accounts.google.com", "accounts.google.com")
APPLE_ISSUER = "https://appleid.apple.com"
GOOGLE_JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
APPLE_JWKS_URL = "https://appleid.apple.com/auth/keys"

PROVIDERS = ("google", "apple")


class OAuthConfigError(RuntimeError):
    """The provider is not configured, so the route must stay disabled."""


class OAuthUnavailableError(RuntimeError):
    """The provider's JWKS could not be reached; the token cannot be checked."""


@functools.lru_cache(maxsize=2)
def _jwk_client(url: str) -> jwt.PyJWKClient:
    # PyJWKClient caches keys in-process; the JWKS is fetched lazily on the
    # first login and refreshed after ``lifespan`` seconds or a rotation.
    return jwt.PyJWKClient(url, cache_keys=True, lifespan=3600, timeout=8.0)


def _audiences(provider: str) -> list[str]:
    if provider == "google":
        raw = os.environ.get("GOOGLE_CLIENT_ID", "")
    elif provider == "apple":
        raw = os.environ.get("APPLE_CLIENT_ID", "")
    else:
        raw = ""
    return [part.strip() for part in raw.split(",") if part.strip()]


def provider_configured(provider: str) -> bool:
    return bool(_audiences(provider))


def verify_provider_token(provider: str, id_token: str) -> dict[str, Any]:
    """Return the verified identity claims for ``provider`` or raise ValueError.

    Raises OAuthConfigError when the provider's client id is not configured, so
    the route can answer 503 instead of pretending the login exists.
    """
    audiences = _audiences(provider)
    if not audiences:
        raise OAuthConfigError(f"{provider} login is not configured")

    if provider == "google":
        issuers: Any = GOOGLE_ISSUERS
        jwks_url = GOOGLE_JWKS_URL
    elif provider == "apple":
        issuers = APPLE_ISSUER
        jwks_url = APPLE_JWKS_URL
    else:
        raise ValueError("Unknown identity provider")

    try:
        signing_key = _jwk_client(jwks_url).get_signing_key_from_jwt(id_token)
        claims = jwt.decode(
            id_token,
            signing_key.key,
            algorithms=["RS256"],
            audience=audiences if len(audiences) > 1 else audiences[0],
            issuer=issuers,
            options={"require": ["exp", "iss", "aud", "sub"]},
            leeway=60,
        )
    except jwt.PyJWKClientConnectionError as exc:
        # Provider outage is not the caller's fault: answer 503, not 401.
        logger.warning("[OAuth] %s JWKS is unreachable: %s", provider, type(exc).__name__)
        raise OAuthUnavailableError("Identity provider is unavailable") from exc
    except jwt.PyJWTError as exc:
        logger.warning("[OAuth] %s identity token rejected: %s", provider, type(exc).__name__)
        raise ValueError("Invalid identity token") from exc

    subject = str(claims.get("sub") or "").strip()
    if not subject:
        raise ValueError("Identity token has no subject")

    email = str(claims.get("email") or "").strip().lower()[:255]
    raw_verified = claims.get("email_verified")
    if isinstance(raw_verified, str):
        raw_verified = raw_verified.strip().lower() == "true"

    return {
        "provider": provider,
        "subject": subject[:255],
        "name": str(claims.get("name") or "").strip()[:80],
        "email": email,
        # Only a provider-verified email may be used for account linking.
        "email_verified": bool(raw_verified) and bool(email),
    }
