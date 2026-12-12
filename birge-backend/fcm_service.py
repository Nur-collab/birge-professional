"""Firebase Cloud Messaging (FCM HTTP v1) delivery helper using Google OAuth2 service accounts."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import os
import re
import time
from typing import Optional

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
import httpx
import jwt

logger = logging.getLogger("birge.fcm")

_FCM_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
_DEFAULT_TOKEN_URI = "https://oauth2.googleapis.com/token"
_SAFE_PROJECT_RE = re.compile(r"^[a-z0-9-]{4,64}$")

_token_lock: Optional[asyncio.Lock] = None
_token_lock_loop: Optional[asyncio.AbstractEventLoop] = None
# (cache_fingerprint, access_token, monotonic_expires_at)
_cached_oauth_token: Optional[tuple[str, str, float]] = None
_cached_fcm_creds: Optional[tuple[str, Optional[tuple[str, str, str, str]]]] = None


def _get_token_lock() -> asyncio.Lock:
    global _token_lock, _token_lock_loop
    loop = asyncio.get_running_loop()
    if _token_lock is None or _token_lock_loop is not loop:
        _token_lock = asyncio.Lock()
        _token_lock_loop = loop
    return _token_lock


def reset_fcm_token_cache() -> None:
    """Clear the cached Google OAuth2 access token and parsed credential cache."""
    global _cached_oauth_token, _cached_fcm_creds, _token_lock, _token_lock_loop
    _cached_oauth_token = None
    _cached_fcm_creds = None
    _token_lock = None
    _token_lock_loop = None


def device_token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def validate_device_token(token: str) -> str:
    """Ensure a native push token is non-empty, printable, and has no whitespace."""
    clean = (token or "").strip()
    if len(clean) < 32 or len(clean) > 4096:
        raise ValueError("Invalid native push token length")
    if any(ch.isspace() or ord(ch) < 32 for ch in clean):
        raise ValueError("Malformed native push token characters")
    return clean


def _load_fcm_credentials() -> Optional[tuple[str, str, str, str]]:
    """Parse and cache FIREBASE_SERVICE_ACCOUNT_JSON (raw JSON or base64) from env."""
    global _cached_fcm_creds
    raw_env = os.environ.get("FIREBASE_SERVICE_ACCOUNT_JSON", "").strip()
    project_override = os.environ.get("FIREBASE_PROJECT_ID", "").strip()
    if not raw_env:
        _cached_fcm_creds = None
        return None

    env_digest = hashlib.sha256(f"{project_override}:{raw_env}".encode("utf-8")).hexdigest()
    if _cached_fcm_creds is not None and _cached_fcm_creds[0] == env_digest:
        return _cached_fcm_creds[1]

    raw = raw_env
    try:
        if not raw.startswith("{"):
            padding = "=" * ((4 - len(raw) % 4) % 4)
            decoded = base64.b64decode((raw + padding).encode("ascii"))
            raw = decoded.decode("utf-8")
        data = json.loads(raw)
        if not isinstance(data, dict):
            return None
        project_id = project_override or str(data.get("project_id") or "").strip()
        client_email = str(data.get("client_email") or "").strip()
        private_key_pem = str(data.get("private_key") or "").replace("\\n", "\n").strip()
        token_uri = str(data.get("token_uri") or _DEFAULT_TOKEN_URI).strip() or _DEFAULT_TOKEN_URI
        if not project_id or not client_email or "BEGIN " not in private_key_pem:
            return None
        if not _SAFE_PROJECT_RE.match(project_id):
            logger.warning("[FCM] Ignoring invalid Firebase project_id format")
            return None
        if not token_uri.startswith("https://"):
            return None
        parsed_key = serialization.load_pem_private_key(
            private_key_pem.encode("utf-8"),
            password=None,
        )
        if not isinstance(parsed_key, rsa.RSAPrivateKey):
            logger.warning("[FCM] Service account private key must be RSA")
            return None
        creds = (project_id, client_email, private_key_pem, token_uri)
        _cached_fcm_creds = (env_digest, creds)
        return creds
    except Exception as exc:
        logger.warning("[FCM] Invalid FIREBASE_SERVICE_ACCOUNT_JSON: %s", type(exc).__name__)
        return None


def is_fcm_configured() -> bool:
    return _load_fcm_credentials() is not None


async def _get_access_token(
    client: httpx.AsyncClient,
    creds: tuple[str, str, str, str],
    *,
    failed_token: Optional[str] = None,
) -> Optional[str]:
    global _cached_oauth_token
    project_id, client_email, private_key_pem, token_uri = creds
    fingerprint = hashlib.sha256(f"{project_id}:{client_email}:{token_uri}".encode("utf-8")).hexdigest()

    async with _get_token_lock():
        now_mono = time.monotonic()
        if (
            _cached_oauth_token is not None
            and _cached_oauth_token[0] == fingerprint
            and now_mono < _cached_oauth_token[2]
            and (failed_token is None or _cached_oauth_token[1] != failed_token)
        ):
            return _cached_oauth_token[1]

        now_epoch = int(time.time())
        try:
            assertion = jwt.encode(
                {
                    "iss": client_email,
                    "scope": _FCM_SCOPE,
                    "aud": token_uri,
                    "iat": now_epoch,
                    "exp": now_epoch + 3600,
                },
                private_key_pem,
                algorithm="RS256",
            )
            resp = await client.post(
                token_uri,
                data={
                    "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                    "assertion": assertion,
                },
            )
            if resp.status_code != 200:
                logger.warning("[FCM] OAuth2 token exchange failed with HTTP %s", resp.status_code)
                return None
            payload = resp.json()
            access_token = str(payload.get("access_token") or "").strip()
            expires_in = int(payload.get("expires_in") or 3600)
            if not access_token:
                return None
            ttl = max(60, expires_in - 300)
            _cached_oauth_token = (fingerprint, access_token, time.monotonic() + ttl)
            return access_token
        except Exception as exc:
            logger.warning("[FCM] OAuth2 token request error: %s", type(exc).__name__)
            return None


def _is_stale_fcm_response(resp: httpx.Response) -> bool:
    if resp.status_code == 410:
        return True
    if resp.status_code not in (400, 404):
        return False
    try:
        err = resp.json().get("error") or {}
        for detail in err.get("details") or []:
            if detail.get("errorCode") == "UNREGISTERED":
                return True
        if resp.status_code == 400 and err.get("status") == "INVALID_ARGUMENT":
            msg = str(err.get("message") or "").lower()
            if "registration token" in msg:
                return True
    except Exception:
        return False
    return False


async def _deliver_one_fcm_token(
    client: httpx.AsyncClient,
    creds: tuple[str, str, str, str],
    row_id: int,
    device_token: str,
    title: str,
    message: str,
    url: str,
) -> tuple[bool, Optional[int]]:
    project_id = creds[0]
    endpoint = f"https://fcm.googleapis.com/v1/projects/{project_id}/messages:send"
    body = {
        "message": {
            "token": device_token,
            "notification": {
                "title": title,
                "body": message,
            },
            "data": {
                "url": url,
                "title": title,
                "body": message,
            },
            "android": {
                "priority": "high",
                "notification": {
                    "channel_id": "birge_trips",
                },
            },
            "apns": {
                "payload": {
                    "aps": {
                        "sound": "default",
                    }
                }
            },
        }
    }

    failed_token: Optional[str] = None
    for attempt in range(2):
        access_token = await _get_access_token(client, creds, failed_token=failed_token)
        if not access_token:
            return False, None
        try:
            resp = await client.post(
                endpoint,
                json=body,
                headers={"Authorization": f"Bearer {access_token}"},
            )
            if 200 <= resp.status_code < 300:
                return True, None
            if resp.status_code == 401 and attempt == 0:
                failed_token = access_token
                continue
            if _is_stale_fcm_response(resp):
                return False, row_id
            logger.warning("[FCM] Delivery returned HTTP %s for token_id=%s", resp.status_code, row_id)
            return False, None
        except Exception as exc:
            logger.warning("[FCM] Failed sending to token_id=%s: %s", row_id, type(exc).__name__)
            return False, None
    return False, None


async def send_fcm_to_tokens(
    client: httpx.AsyncClient,
    tokens: list[tuple[int, str]],
    *,
    title: str,
    message: str,
    url: str = "/",
) -> tuple[int, list[int]]:
    """Send FCM v1 notifications concurrently, returning ``(delivered_count, stale_row_ids)``."""
    creds = _load_fcm_credentials()
    if creds is None or not tokens:
        return 0, []

    outcomes = await asyncio.gather(
        *(
            _deliver_one_fcm_token(client, creds, row_id, token, title, message, url)
            for row_id, token in tokens
        ),
        return_exceptions=False,
    )
    delivered = sum(1 for ok, _ in outcomes if ok)
    stale_ids = [row_id for _, row_id in outcomes if row_id is not None]
    return delivered, stale_ids
