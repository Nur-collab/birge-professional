"""W3C Web Push (VAPID RFC 8292 + aes128gcm RFC 8291) delivery service."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import ipaddress
import json
import logging
import os
import socket
import struct
import time
from typing import Optional
from urllib.parse import urlsplit
import weakref

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
import httpcore
import httpx
import jwt

from sqlalchemy import or_

from config import IS_PRODUCTION
import database
from fcm_service import is_fcm_configured, send_fcm_to_tokens
import models

logger = logging.getLogger("birge.push")

_MAX_ENDPOINT_LEN = 1024
_DEFAULT_VAPID_SUBJECT = "mailto:support@birge.kg"


def b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64url_decode(value: str) -> bytes:
    cleaned = (value or "").strip()
    if not cleaned:
        raise ValueError("Empty base64url string")
    padding = "=" * ((4 - len(cleaned) % 4) % 4)
    return base64.urlsafe_b64decode(cleaned + padding)


def endpoint_hash(endpoint: str) -> str:
    return hashlib.sha256(endpoint.encode("utf-8")).hexdigest()


_NAT64_WELL_KNOWN = ipaddress.ip_network("64:ff9b::/96")
_NAT64_LOCAL_USE = ipaddress.ip_network("64:ff9b:1::/48")
_MAX_PUSH_RESPONSE_BYTES = 8192


def _is_disallowed_ip(addr: ipaddress._BaseAddress, *, allow_loopback: bool = False) -> bool:
    if isinstance(addr, ipaddress.IPv6Address):
        if addr.ipv4_mapped is not None:
            addr = addr.ipv4_mapped
        elif addr in _NAT64_WELL_KNOWN or addr in _NAT64_LOCAL_USE:
            return True
    if allow_loopback and addr.is_loopback:
        return False
    return not addr.is_global


def _resolve_public_push_ips(host: str, port: int) -> list[str]:
    """Resolve ``host`` and verify every address is globally routable."""
    if port != 443:
        raise ValueError("Push endpoint must use port 443")
    try:
        addr = ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        addr = None
    if addr is not None:
        if _is_disallowed_ip(addr):
            raise ValueError("Private IP push endpoints are not allowed")
        return [str(addr)]

    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ValueError("Push endpoint host cannot be resolved") from exc
    if not infos:
        raise ValueError("Push endpoint host cannot be resolved")

    resolved_ips: list[str] = []
    for info in infos:
        raw_ip = str(info[4][0]).split("%", 1)[0]
        resolved = ipaddress.ip_address(raw_ip)
        if _is_disallowed_ip(resolved):
            raise ValueError("Private IP push endpoints are not allowed")
        normalized = str(resolved)
        if normalized not in resolved_ips:
            resolved_ips.append(normalized)
    return resolved_ips


def validate_push_endpoint(endpoint: str) -> str:
    """Validate Web Push subscription URL and block local/private SSRF targets in prod."""
    cleaned = (endpoint or "").strip()
    if not cleaned or len(cleaned) > _MAX_ENDPOINT_LEN or any(c.isspace() for c in cleaned):
        raise ValueError("Invalid push endpoint URL")
    parsed = urlsplit(cleaned)
    host = (parsed.hostname or "").lower()
    if not host or not parsed.netloc:
        raise ValueError("Push endpoint must include hostname")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Push endpoint must not include credentials")

    is_local = host in {"localhost", "127.0.0.1", "::1"}
    if parsed.scheme == "https":
        pass
    elif parsed.scheme == "http" and not IS_PRODUCTION and is_local:
        pass
    else:
        raise ValueError("Push endpoint must use https")

    if is_local and not IS_PRODUCTION:
        return cleaned
    if IS_PRODUCTION:
        if parsed.port not in (None, 443):
            raise ValueError("Push endpoint must use port 443")
        if (
            is_local
            or host.endswith(".local")
            or host.endswith(".localdomain")
            or host.endswith(".internal")
            or host.endswith(".localhost")
            or host.endswith(".arpa")
        ):
            raise ValueError("Private push endpoints are not allowed")
        _resolve_public_push_ips(host, parsed.port or 443)
    else:
        _resolve_public_push_ips(host, parsed.port or 443)
    return cleaned


class _SafePushNetworkBackend(httpcore.AsyncNetworkBackend):
    """Pin TCP connections to validated public IPs to prevent DNS rebinding."""

    def __init__(self) -> None:
        self._inner = httpcore._backends.auto.AutoBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: Optional[float] = None,
        local_address: Optional[str] = None,
        socket_options=None,
    ) -> httpcore.AsyncNetworkStream:
        if not IS_PRODUCTION:
            return await self._inner.connect_tcp(
                host,
                port,
                timeout=timeout,
                local_address=local_address,
                socket_options=socket_options,
            )
        ips = await asyncio.to_thread(_resolve_public_push_ips, host, port)
        # Prefer IPv4 addresses first so IPv4-only containers do not stall on IPv6.
        ordered_ips = sorted(ips, key=lambda ip: ":" in ip)
        last_exc: Optional[Exception] = None
        for target_host in ordered_ips:
            try:
                return await self._inner.connect_tcp(
                    target_host,
                    port,
                    timeout=timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except Exception as exc:
                last_exc = exc
        raise last_exc if last_exc is not None else RuntimeError("No reachable push IPs")

    async def connect_unix_socket(
        self,
        path: str,
        timeout: Optional[float] = None,
        socket_options=None,
    ) -> httpcore.AsyncNetworkStream:
        raise ValueError("Unix sockets are not allowed for Web Push")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


def _build_push_transport() -> httpx.AsyncHTTPTransport:
    transport = httpx.AsyncHTTPTransport()
    transport._pool._network_backend = _SafePushNetworkBackend()
    return transport


def validate_subscription_keys(p256dh: str, auth_secret: str) -> tuple[str, str]:
    """Validate subscriber P-256 ECDH public key (65 bytes) and 16-byte auth secret."""
    try:
        pub_raw = b64url_decode(p256dh)
        auth_raw = b64url_decode(auth_secret)
    except Exception as exc:
        raise ValueError("Malformed Web Push subscription key encoding") from exc

    if len(pub_raw) != 65 or pub_raw[0] != 0x04:
        raise ValueError("Invalid p256dh public key format")
    try:
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), pub_raw)
    except Exception as exc:
        raise ValueError("Invalid P-256 point in p256dh key") from exc
    if len(auth_raw) != 16:
        raise ValueError("Invalid Web Push auth secret length")
    return b64url_encode(pub_raw), b64url_encode(auth_raw)


_cached_vapid: Optional[tuple[str, Optional[tuple[ec.EllipticCurvePrivateKey, str, str]]]] = None


def _load_vapid_keys() -> Optional[tuple[ec.EllipticCurvePrivateKey, str, str]]:
    """Parse and cache VAPID_PRIVATE_KEY & VAPID_PUBLIC_KEY from environment safely."""
    global _cached_vapid
    priv_raw = os.environ.get("VAPID_PRIVATE_KEY", "").strip()
    pub_raw = os.environ.get("VAPID_PUBLIC_KEY", "").strip()
    if not priv_raw or not pub_raw:
        _cached_vapid = None
        return None
    subject = os.environ.get("VAPID_SUBJECT", "").strip() or _DEFAULT_VAPID_SUBJECT
    digest = hashlib.sha256(f"{priv_raw}:{pub_raw}:{subject}".encode("utf-8")).hexdigest()
    if _cached_vapid is not None and _cached_vapid[0] == digest:
        return _cached_vapid[1]
    try:
        if "BEGIN " in priv_raw:
            priv_key = serialization.load_pem_private_key(
                priv_raw.replace("\\n", "\n").encode("utf-8"),
                password=None,
            )
            if not isinstance(priv_key, ec.EllipticCurvePrivateKey):
                return None
        else:
            scalar = b64url_decode(priv_raw)
            if len(scalar) != 32:
                return None
            priv_key = ec.derive_private_key(
                int.from_bytes(scalar, "big"), ec.SECP256R1()
            )

        derived_pub = priv_key.public_key().public_bytes(
            serialization.Encoding.X962,
            serialization.PublicFormat.UncompressedPoint,
        )
        configured_pub = b64url_decode(pub_raw)
        if derived_pub != configured_pub:
            logger.warning("[Push] VAPID public key does not match VAPID private key")
            return None
        loaded = (priv_key, b64url_encode(derived_pub), subject)
        _cached_vapid = (digest, loaded)
        return loaded
    except Exception as exc:
        logger.warning("[Push] Invalid VAPID key configuration: %s", type(exc).__name__)
        return None


def get_vapid_public_key() -> Optional[str]:
    loaded = _load_vapid_keys()
    return loaded[1] if loaded is not None else None


def is_web_push_configured() -> bool:
    return _load_vapid_keys() is not None


def encrypt_web_push_payload(plaintext: bytes, p256dh_b64: str, auth_b64: str) -> bytes:
    """Encrypt push payload using RFC 8291 (aes128gcm content-encoding)."""
    ua_pub_bytes = b64url_decode(p256dh_b64)
    auth_secret = b64url_decode(auth_b64)
    ua_pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_pub_bytes)

    as_priv = ec.generate_private_key(ec.SECP256R1())
    as_pub_bytes = as_priv.public_key().public_bytes(
        serialization.Encoding.X962,
        serialization.PublicFormat.UncompressedPoint,
    )
    shared_secret = as_priv.exchange(ec.ECDH(), ua_pub)

    ikm = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=auth_secret,
        info=b"WebPush: info\x00" + ua_pub_bytes + as_pub_bytes,
    ).derive(shared_secret)

    salt = os.urandom(16)
    cek = HKDF(
        algorithm=hashes.SHA256(),
        length=16,
        salt=salt,
        info=b"Content-Encoding: aes128gcm\x00",
    ).derive(ikm)
    nonce = HKDF(
        algorithm=hashes.SHA256(),
        length=12,
        salt=salt,
        info=b"Content-Encoding: nonce\x00",
    ).derive(ikm)

    ciphertext = AESGCM(cek).encrypt(nonce, plaintext + b"\x02", None)
    header = salt + struct.pack(">IB", 4096, len(as_pub_bytes)) + as_pub_bytes
    return header + ciphertext


def build_vapid_headers(
    endpoint: str,
    private_key: ec.EllipticCurvePrivateKey,
    public_key_b64: str,
    subject: str,
) -> dict[str, str]:
    parsed = urlsplit(endpoint)
    host = parsed.hostname or ""
    aud_host = f"[{host}]" if ":" in host else host
    port_suffix = f":{parsed.port}" if parsed.port and parsed.port != 443 else ""
    aud = f"{parsed.scheme}://{aud_host}{port_suffix}"
    claims = {
        "aud": aud,
        "exp": int(time.time()) + 12 * 3600,
        "sub": subject,
    }
    token = jwt.encode(claims, private_key, algorithm="ES256")
    return {
        "Authorization": f"vapid t={token}, k={public_key_b64}",
        "TTL": "3600",
        "Content-Encoding": "aes128gcm",
        "Content-Type": "application/octet-stream",
    }


def _load_push_targets(
    user_id: int,
    *,
    load_web: bool,
    load_fcm: bool,
) -> tuple[list[tuple[int, str, str, str, object]], list[tuple[int, str, object]]]:
    with database.SessionLocal() as db:
        web_subs: list[tuple[int, str, str, str, object]] = []
        fcm_tokens: list[tuple[int, str, object]] = []
        if load_web:
            rows = (
                db.query(
                    models.PushSubscription.id,
                    models.PushSubscription.endpoint,
                    models.PushSubscription.p256dh,
                    models.PushSubscription.auth,
                    models.PushSubscription.updated_at,
                )
                .join(models.User, models.User.id == models.PushSubscription.user_id)
                .filter(
                    models.PushSubscription.user_id == user_id,
                    models.User.is_blocked.is_(False),
                    or_(models.User.phone.is_(None), ~models.User.phone.like("deleted_%")),
                )
                .all()
            )
            web_subs = [(r[0], r[1], r[2], r[3], r[4]) for r in rows]
        if load_fcm:
            rows = (
                db.query(
                    models.PushDeviceToken.id,
                    models.PushDeviceToken.token,
                    models.PushDeviceToken.updated_at,
                )
                .join(models.User, models.User.id == models.PushDeviceToken.user_id)
                .filter(
                    models.PushDeviceToken.user_id == user_id,
                    models.User.is_blocked.is_(False),
                    or_(models.User.phone.is_(None), ~models.User.phone.like("deleted_%")),
                )
                .all()
            )
            fcm_tokens = [(r[0], r[1], r[2]) for r in rows]
        return web_subs, fcm_tokens


def _delete_stale_subscriptions(stale_rows: list[tuple[int, object]]) -> None:
    if not stale_rows:
        return
    with database.SessionLocal() as db:
        for sub_id, seen_updated_at in stale_rows:
            query = db.query(models.PushSubscription).filter(
                models.PushSubscription.id == sub_id
            )
            if seen_updated_at is not None:
                query = query.filter(models.PushSubscription.updated_at == seen_updated_at)
            query.delete(synchronize_session=False)
        db.commit()


def _delete_stale_device_tokens(stale_rows: list[tuple[int, object]]) -> None:
    if not stale_rows:
        return
    with database.SessionLocal() as db:
        for token_id, seen_updated_at in stale_rows:
            query = db.query(models.PushDeviceToken).filter(
                models.PushDeviceToken.id == token_id
            )
            if seen_updated_at is not None:
                query = query.filter(models.PushDeviceToken.updated_at == seen_updated_at)
            query.delete(synchronize_session=False)
        db.commit()


_inflight_push_tasks: set[asyncio.Task[object]] = set()
_web_push_clients: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, httpx.AsyncClient] = (
    weakref.WeakKeyDictionary()
)
_fcm_clients: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, httpx.AsyncClient] = (
    weakref.WeakKeyDictionary()
)
_PUSH_HTTP_LIMITS = httpx.Limits(max_connections=40, max_keepalive_connections=20)


def _get_web_push_client() -> httpx.AsyncClient:
    loop = asyncio.get_running_loop()
    client = _web_push_clients.get(loop)
    if client is None or client.is_closed:
        client = httpx.AsyncClient(
            timeout=4.0,
            follow_redirects=False,
            limits=_PUSH_HTTP_LIMITS,
            transport=_build_push_transport(),
        )
        _web_push_clients[loop] = client
    return client


def _get_fcm_client() -> httpx.AsyncClient:
    loop = asyncio.get_running_loop()
    client = _fcm_clients.get(loop)
    if client is None or client.is_closed:
        client = httpx.AsyncClient(
            timeout=5.0,
            follow_redirects=False,
            limits=_PUSH_HTTP_LIMITS,
        )
        _fcm_clients[loop] = client
    return client


async def close_push_clients() -> None:
    """Close shared AsyncClient pools bound to the current event loop."""
    loop = asyncio.get_running_loop()
    for pool in (_web_push_clients, _fcm_clients):
        client = pool.pop(loop, None)
        if client is not None and not client.is_closed:
            await client.aclose()


async def _deliver_one_subscription(
    client: httpx.AsyncClient,
    sub_id: int,
    endpoint: str,
    p256dh: str,
    auth_secret: str,
    updated_at: object,
    payload_bytes: bytes,
    priv_key: ec.EllipticCurvePrivateKey,
    pub_b64: str,
    subject: str,
) -> tuple[bool, Optional[tuple[int, object]]]:
    try:
        def _prepare() -> tuple[bytes, dict[str, str]]:
            # Re-check at send time and offload P-256 ECDH/AES-GCM/ES256 off event loop.
            validate_push_endpoint(endpoint)
            enc_body = encrypt_web_push_payload(payload_bytes, p256dh, auth_secret)
            vapid_headers = build_vapid_headers(endpoint, priv_key, pub_b64, subject)
            return enc_body, vapid_headers

        body, headers = await asyncio.to_thread(_prepare)
        async with client.stream("POST", endpoint, content=body, headers=headers) as resp:
            status_code = resp.status_code
            bytes_read = 0
            async for chunk in resp.aiter_bytes():
                bytes_read += len(chunk)
                if bytes_read > _MAX_PUSH_RESPONSE_BYTES:
                    break
        if 200 <= status_code < 300:
            return True, None
        if status_code in (404, 410):
            return False, (sub_id, updated_at)
        logger.warning(
            "[Push] Push service returned HTTP %s for sub_id=%s",
            status_code,
            sub_id,
        )
    except Exception as exc:
        logger.warning(
            "[Push] Failed sending push to sub_id=%s: %s",
            sub_id,
            type(exc).__name__,
        )
    return False, None


async def send_push_to_user(
    user_id: int,
    *,
    title: str,
    message: str,
    url: str = "/",
) -> int:
    """Deliver a push notification via Web Push (VAPID) and native FCM HTTP v1.

    Runs sync DB lookups via ``asyncio.to_thread`` and dispatches HTTP requests
    concurrently so the FastAPI event loop never blocks. Expired subscriptions/tokens
    are pruned automatically.
    """
    if not user_id:
        return 0
    loaded_vapid = _load_vapid_keys()
    fcm_enabled = is_fcm_configured()
    if loaded_vapid is None and not fcm_enabled:
        return 0

    subs, fcm_tokens = await asyncio.to_thread(
        _load_push_targets,
        user_id,
        load_web=loaded_vapid is not None,
        load_fcm=fcm_enabled,
    )
    if not subs and not fcm_tokens:
        return 0

    delivered = 0
    if subs and loaded_vapid is not None:
        priv_key, pub_b64, subject = loaded_vapid
        payload_bytes = json.dumps(
            {"title": title, "message": message, "url": url},
            ensure_ascii=False,
        ).encode("utf-8")

        client = _get_web_push_client()
        outcomes = await asyncio.gather(
            *(
                _deliver_one_subscription(
                    client,
                    sub_id,
                    endpoint,
                    p256dh,
                    auth_secret,
                    updated_at,
                    payload_bytes,
                    priv_key,
                    pub_b64,
                    subject,
                )
                for sub_id, endpoint, p256dh, auth_secret, updated_at in subs
            ),
            return_exceptions=False,
        )

        delivered += sum(1 for ok, _ in outcomes if ok)
        stale_subs = [stale for _, stale in outcomes if stale is not None]
        if stale_subs:
            await asyncio.to_thread(_delete_stale_subscriptions, stale_subs)

    if fcm_tokens and fcm_enabled:
        fcm_client = _get_fcm_client()
        fcm_pairs = [(tid, tok) for tid, tok, _upd in fcm_tokens]
        fcm_updated_by_id = {tid: upd for tid, _tok, upd in fcm_tokens}
        fcm_delivered, stale_token_ids = await send_fcm_to_tokens(
            fcm_client,
            fcm_pairs,
            title=title,
            message=message,
            url=url,
        )
        delivered += fcm_delivered
        if stale_token_ids:
            stale_rows = [
                (tid, fcm_updated_by_id.get(tid)) for tid in stale_token_ids
            ]
            await asyncio.to_thread(_delete_stale_device_tokens, stale_rows)

    return delivered


_PUSH_MAX_CONCURRENCY = 20
_PUSH_MAX_INFLIGHT = 200
_push_semaphores: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = (
    weakref.WeakKeyDictionary()
)


def _get_push_semaphore() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    sem = _push_semaphores.get(loop)
    if sem is None:
        sem = asyncio.Semaphore(_PUSH_MAX_CONCURRENCY)
        _push_semaphores[loop] = sem
    return sem


async def _run_push_task(user_id: int, title: str, message: str, url: str) -> None:
    try:
        async with _get_push_semaphore():
            await send_push_to_user(user_id, title=title, message=message, url=url)
    except Exception as exc:
        logger.warning(
            "[Push] Background send failed for user_id=%s: %s",
            user_id,
            type(exc).__name__,
        )


def schedule_push_to_user(
    user_id: int,
    *,
    title: str,
    message: str,
    url: str = "/",
) -> Optional[asyncio.Task[object]]:
    """Fire-and-forget async push scheduling bounded against task storms."""
    if not user_id or (not is_web_push_configured() and not is_fcm_configured()):
        return None
    if len(_inflight_push_tasks) >= _PUSH_MAX_INFLIGHT:
        logger.warning("[Push] Dropping background push for user_id=%s: queue full", user_id)
        return None
    try:
        task = asyncio.create_task(
            _run_push_task(user_id, title, message, url),
            name=f"birge-push-{user_id}",
        )
    except RuntimeError as exc:
        logger.warning("[Push] Could not schedule task for user_id=%s: %s", user_id, type(exc).__name__)
        return None
    _inflight_push_tasks.add(task)
    task.add_done_callback(_inflight_push_tasks.discard)
    return task


async def drain_inflight_pushes(timeout: float = 2.5) -> None:
    """Wait briefly during app shutdown so in-flight push notifications are not dropped."""
    if not _inflight_push_tasks:
        return
    pending = list(_inflight_push_tasks)
    try:
        await asyncio.wait_for(
            asyncio.gather(*pending, return_exceptions=True),
            timeout=timeout,
        )
    except asyncio.TimeoutError:
        for task in pending:
            if not task.done():
                task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
