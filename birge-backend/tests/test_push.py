"""Tests for W3C Web Push (VAPID RFC 8292 + aes128gcm RFC 8291) and /push routes."""
from pathlib import Path

import json
import pytest
import struct
import socket
import sys

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi.testclient import TestClient
import httpx
import jwt

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import auth  # noqa: E402
import database  # noqa: E402
import main  # noqa: E402
import models  # noqa: E402
import push_service  # noqa: E402
from rate_limit import get_rate_limiter  # noqa: E402


def _vapid_env(monkeypatch):
    priv = ec.generate_private_key(ec.SECP256R1())
    scalar = priv.private_numbers().private_value.to_bytes(32, "big")
    pub_bytes = priv.public_key().public_bytes(
        serialization.Encoding.X962,
        serialization.PublicFormat.UncompressedPoint,
    )
    pub_b64 = push_service.b64url_encode(pub_bytes)
    priv_b64 = push_service.b64url_encode(scalar)
    monkeypatch.setenv("VAPID_PUBLIC_KEY", pub_b64)
    monkeypatch.setenv("VAPID_PRIVATE_KEY", priv_b64)
    monkeypatch.setenv("VAPID_SUBJECT", "mailto:ops@birge.kg")
    return priv, pub_b64


def _ua_keys():
    ua_priv = ec.generate_private_key(ec.SECP256R1())
    ua_pub_bytes = ua_priv.public_key().public_bytes(
        serialization.Encoding.X962,
        serialization.PublicFormat.UncompressedPoint,
    )
    auth_secret = b"0123456789abcdef"
    return (
        ua_priv,
        push_service.b64url_encode(ua_pub_bytes),
        push_service.b64url_encode(auth_secret),
        auth_secret,
    )


def _reset_db():
    database.Base.metadata.drop_all(bind=database.engine)
    database.Base.metadata.create_all(bind=database.engine)
    get_rate_limiter().reset_memory()


def test_rfc8291_aes128gcm_roundtrip_and_vapid_jwt(monkeypatch):
    priv, pub_b64 = _vapid_env(monkeypatch)
    ua_priv, p256dh, auth_b64, auth_secret = _ua_keys()
    ua_pub_bytes = push_service.b64url_decode(p256dh)

    plaintext = b'{"title":"Birge","message":"Hello"}'
    encrypted = push_service.encrypt_web_push_payload(plaintext, p256dh, auth_b64)

    # Parse 86-byte aes128gcm content-encoding header and decrypt with UA private key.
    salt = encrypted[:16]
    rs, key_id_len = struct.unpack(">IB", encrypted[16:21])
    assert rs == 4096
    assert key_id_len == 65
    as_pub_bytes = encrypted[21:86]
    ciphertext = encrypted[86:]

    as_pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_pub_bytes)
    shared = ua_priv.exchange(ec.ECDH(), as_pub)
    ikm = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=auth_secret,
        info=b"WebPush: info\x00" + ua_pub_bytes + as_pub_bytes,
    ).derive(shared)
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
    decrypted = AESGCM(cek).decrypt(nonce, ciphertext, None)
    assert decrypted == plaintext + b"\x02"

    headers = push_service.build_vapid_headers(
        "https://fcm.googleapis.com/fcm/send/abc", priv, pub_b64, "mailto:ops@birge.kg"
    )
    assert headers["Content-Encoding"] == "aes128gcm"
    assert headers["Authorization"].startswith("vapid t=")
    token = headers["Authorization"].split("t=")[1].split(",")[0]
    claims = jwt.decode(
        token,
        priv.public_key(),
        algorithms=["ES256"],
        audience="https://fcm.googleapis.com",
    )
    assert claims["sub"] == "mailto:ops@birge.kg"


def test_push_subscribe_rebind_delivery_and_410_cleanup(monkeypatch):
    _reset_db()
    _vapid_env(monkeypatch)
    _, p256dh, auth_b64, _ = _ua_keys()
    endpoint = "https://fcm.googleapis.com/fcm/send/test-sub-1"

    with database.SessionLocal() as db:
        u1 = models.User(phone="+996555990101", name="User1")
        u2 = models.User(phone="+996555990102", name="User2")
        db.add_all([u1, u2])
        db.commit()
        db.refresh(u1)
        db.refresh(u2)
        u1_id, u2_id = u1.id, u2.id
        t1 = auth.create_access_token({"sub": str(u1_id), "ver": 0})
        t2 = auth.create_access_token({"sub": str(u2_id), "ver": 0})

    client = TestClient(main.app)
    try:
        key_res = client.get("/push/vapid-public-key")
        assert key_res.status_code == 200
        assert key_res.json()["enabled"] is True

        # Reject private/insecure endpoints.
        bad_ep = client.post(
            "/push/subscribe",
            headers={"Authorization": f"Bearer {t1}"},
            json={"endpoint": "http://169.254.169.254/latest", "keys": {"p256dh": p256dh, "auth": auth_b64}},
        )
        assert bad_ep.status_code == 400

        sub1 = client.post(
            "/push/subscribe",
            headers={"Authorization": f"Bearer {t1}"},
            json={"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth_b64}},
        )
        assert sub1.status_code == 200

        # Same browser switches account -> subscription must rebind cleanly to User2.
        sub2 = client.post(
            "/push/subscribe",
            headers={"Authorization": f"Bearer {t2}"},
            json={"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth_b64}},
        )
        assert sub2.status_code == 200
        with database.SessionLocal() as db:
            assert db.query(models.PushSubscription).filter_by(user_id=u1_id).count() == 0
            assert db.query(models.PushSubscription).filter_by(user_id=u2_id).count() == 1

        # Explicit DELETE /push/subscribe removes subscription immediately.
        unsub = client.request(
            "DELETE",
            "/push/subscribe",
            headers={"Authorization": f"Bearer {t2}"},
            json={"endpoint": endpoint},
        )
        assert unsub.status_code == 200
        assert unsub.json()["subscribed"] is False
        with database.SessionLocal() as db:
            assert db.query(models.PushSubscription).filter_by(user_id=u2_id).count() == 0

        # Re-subscribe, then simulate remote 410 Gone during push delivery -> row must be auto-pruned.
        assert (
            client.post(
                "/push/subscribe",
                headers={"Authorization": f"Bearer {t2}"},
                json={"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth_b64}},
            ).status_code
            == 200
        )
        import contextlib

        @contextlib.asynccontextmanager
        async def fake_stream(self, method, url, content=None, headers=None):
            yield httpx.Response(410, request=httpx.Request(method, url))

        monkeypatch.setattr(httpx.AsyncClient, "stream", fake_stream)
        import asyncio

        delivered = asyncio.run(
            push_service.send_push_to_user(u2_id, title="Test", message="Body", url="/")
        )
        assert delivered == 0
        with database.SessionLocal() as db:
            assert db.query(models.PushSubscription).filter_by(user_id=u2_id).count() == 0
    finally:
        client.close()


def test_push_endpoint_rejects_hostname_resolving_to_private_ip(monkeypatch):
    monkeypatch.setattr(push_service, "IS_PRODUCTION", True)
    monkeypatch.setattr(
        push_service.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", 443))
        ],
    )

    with pytest.raises(ValueError, match="Private IP"):
        push_service.validate_push_endpoint("https://push.example/x")


def test_push_endpoint_accepts_public_resolution(monkeypatch):
    monkeypatch.setattr(push_service, "IS_PRODUCTION", True)
    monkeypatch.setattr(
        push_service.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
        ],
    )

    assert (
        push_service.validate_push_endpoint("https://push.example/x")
        == "https://push.example/x"
    )


def test_push_endpoint_rejects_non_443_port_in_prod(monkeypatch):
    monkeypatch.setattr(push_service, "IS_PRODUCTION", True)
    with pytest.raises(ValueError, match="port 443"):
        push_service.validate_push_endpoint("https://push.example:8443/x")


def test_safe_push_network_backend_pins_ip_and_blocks_rebinding(monkeypatch):
    import asyncio

    monkeypatch.setattr(push_service, "IS_PRODUCTION", True)
    monkeypatch.setattr(
        push_service.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))
        ],
    )
    backend = push_service._SafePushNetworkBackend()
    with pytest.raises(ValueError, match="Private IP"):
        asyncio.run(backend.connect_tcp("rebind.example", 443))

    connected_hosts = []

    async def fake_connect_tcp(host, port, **kwargs):
        connected_hosts.append((host, port))
        return "fake-stream"

    monkeypatch.setattr(
        push_service.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
        ],
    )
    monkeypatch.setattr(backend._inner, "connect_tcp", fake_connect_tcp)
    assert asyncio.run(backend.connect_tcp("push.example", 443)) == "fake-stream"
    assert connected_hosts == [("93.184.216.34", 443)]


def _fcm_env(monkeypatch):
    from cryptography.hazmat.primitives.asymmetric import rsa

    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    sa_json = json.dumps(
        {
            "type": "service_account",
            "project_id": "kgbirgeapp",
            "private_key": pem,
            "client_email": "fcm-sender@kgbirgeapp.iam.gserviceaccount.com",
            "token_uri": "https://oauth2.googleapis.com/token",
        }
    )
    monkeypatch.setenv("FIREBASE_SERVICE_ACCOUNT_JSON", sa_json)
    import fcm_service

    fcm_service.reset_fcm_token_cache()
    return fcm_service


def test_device_push_register_rebind_logout_and_fcm_delivery(monkeypatch):
    import asyncio

    monkeypatch.delenv("VAPID_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("VAPID_PRIVATE_KEY", raising=False)
    fcm_service = _fcm_env(monkeypatch)
    _reset_db()

    with database.SessionLocal() as db:
        u1 = models.User(phone="+996555990201", name="Mob1")
        u2 = models.User(phone="+996555990202", name="Mob2")
        db.add_all([u1, u2])
        db.commit()
        db.refresh(u1)
        db.refresh(u2)
        u1_id, u2_id = u1.id, u2.id
        t1 = auth.create_access_token({"sub": str(u1_id), "ver": 0})
        t2 = auth.create_access_token({"sub": str(u2_id), "ver": 0})

    fcm_token = "fcm_device_token_" + ("a" * 32)
    bad_token = "short token with spaces"

    client = TestClient(main.app)
    try:
        bad_resp = client.post(
            "/push/device",
            headers={"Authorization": f"Bearer {t1}"},
            json={"token": bad_token, "platform": "android"},
        )
        assert bad_resp.status_code == 422

        reg1 = client.post(
            "/push/device",
            headers={"Authorization": f"Bearer {t1}"},
            json={"token": fcm_token, "platform": "android"},
        )
        assert reg1.status_code == 200
        assert reg1.json()["subscribed"] is True

        # Shared phone signs into another account -> token rebinds cleanly.
        reg2 = client.post(
            "/push/device",
            headers={"Authorization": f"Bearer {t2}"},
            json={"token": fcm_token, "platform": "android"},
        )
        assert reg2.status_code == 200
        with database.SessionLocal() as db:
            assert db.query(models.PushDeviceToken).filter_by(user_id=u1_id).count() == 0
            assert db.query(models.PushDeviceToken).filter_by(user_id=u2_id).count() == 1

        oauth_calls = []
        sent_messages = []

        async def fake_post(self, url, **kwargs):
            if url == "https://oauth2.googleapis.com/token":
                oauth_calls.append(kwargs.get("data"))
                return httpx.Response(
                    200,
                    json={"access_token": "ya29.test-fcm-token", "expires_in": 3600},
                    request=httpx.Request("POST", url),
                )
            sent_messages.append((url, kwargs.get("json"), kwargs.get("headers")))
            return httpx.Response(
                200,
                json={"name": "projects/kgbirgeapp/messages/1"},
                request=httpx.Request("POST", url),
            )

        monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
        delivered = asyncio.run(
            push_service.send_push_to_user(
                u2_id,
                title="Новая заявка",
                message="Айбек хочет поехать",
                url="/scheduled",
            )
        )
        assert delivered == 1
        assert len(oauth_calls) == 1
        assert len(sent_messages) == 1
        assert sent_messages[0][0] == "https://fcm.googleapis.com/v1/projects/kgbirgeapp/messages:send"
        assert sent_messages[0][1]["message"]["token"] == fcm_token
        assert sent_messages[0][1]["message"]["data"]["url"] == "/scheduled"

        # Second send reuses cached OAuth token (no redundant oauth2 call).
        delivered_2 = asyncio.run(
            push_service.send_push_to_user(u2_id, title="2", message="Msg", url="/")
        )
        assert delivered_2 == 1
        assert len(oauth_calls) == 1

        # Simulate stale UNREGISTERED response -> device token auto-pruned.
        async def fake_unregistered(self, url, **kwargs):
            if url == "https://oauth2.googleapis.com/token":
                return httpx.Response(200, json={"access_token": "ya29.test", "expires_in": 3600}, request=httpx.Request("POST", url))
            return httpx.Response(
                404,
                json={"error": {"status": "NOT_FOUND", "details": [{"errorCode": "UNREGISTERED"}]}},
                request=httpx.Request("POST", url),
            )

        monkeypatch.setattr(httpx.AsyncClient, "post", fake_unregistered)
        assert asyncio.run(push_service.send_push_to_user(u2_id, title="3", message="Stale")) == 0
        with database.SessionLocal() as db:
            assert db.query(models.PushDeviceToken).filter_by(user_id=u2_id).count() == 0

        # Non-token 400 INVALID_ARGUMENT (e.g., payload >4KB) must not prune valid token.
        assert (
            client.post(
                "/push/device",
                headers={"Authorization": f"Bearer {t2}"},
                json={"token": fcm_token, "platform": "android"},
            ).status_code
            == 200
        )

        async def fake_payload_400(self, url, **kwargs):
            if url == "https://oauth2.googleapis.com/token":
                return httpx.Response(200, json={"access_token": "ya29.test-2", "expires_in": 3600}, request=httpx.Request("POST", url))
            return httpx.Response(
                400,
                json={"error": {"status": "INVALID_ARGUMENT", "message": "Message payload size exceeds limit"}},
                request=httpx.Request("POST", url),
            )

        monkeypatch.setattr(httpx.AsyncClient, "post", fake_payload_400)
        assert asyncio.run(push_service.send_push_to_user(u2_id, title="4", message="PayloadTooLarge")) == 0
        with database.SessionLocal() as db:
            assert db.query(models.PushDeviceToken).filter_by(user_id=u2_id).count() == 1

        # Re-verify /auth/logout clears PushDeviceToken rows too.
        logout_resp = client.post("/auth/logout", headers={"Authorization": f"Bearer {t2}"})
        assert logout_resp.status_code == 200
        with database.SessionLocal() as db:
            assert db.query(models.PushDeviceToken).filter_by(user_id=u2_id).count() == 0
    finally:
        fcm_service.reset_fcm_token_cache()
        client.close()


def test_push_loads_subscriptions_and_tokens_for_oauth_user_without_phone(monkeypatch):
    _reset_db()
    _vapid_env(monkeypatch)
    _, p256dh, auth_b64, _ = _ua_keys()
    endpoint = "https://fcm.googleapis.com/fcm/send/oauth-sub-1"

    with database.SessionLocal() as db:
        oauth_user = models.User(phone=None, name="OAuth User", token_version=0)
        deleted_user = models.User(phone="deleted_999", name="Deleted", token_version=0)
        db.add_all([oauth_user, deleted_user])
        db.commit()
        db.refresh(oauth_user)
        db.refresh(deleted_user)
        oauth_id, deleted_id = oauth_user.id, deleted_user.id
        db.add_all([
            models.PushSubscription(user_id=oauth_id, endpoint=endpoint, endpoint_hash=push_service.endpoint_hash(endpoint), p256dh=p256dh, auth=auth_b64),
            models.PushDeviceToken(user_id=oauth_id, token="f" * 40, token_hash=push_service.endpoint_hash("f" * 40), platform="android"),
            models.PushSubscription(user_id=deleted_id, endpoint=endpoint + "-del", endpoint_hash=push_service.endpoint_hash(endpoint + "-del"), p256dh=p256dh, auth=auth_b64),
            models.PushDeviceToken(user_id=deleted_id, token="d" * 40, token_hash=push_service.endpoint_hash("d" * 40), platform="android"),
        ])
        db.commit()

    oauth_subs, oauth_tokens = push_service._load_push_targets(oauth_id, load_web=True, load_fcm=True)
    deleted_subs, deleted_tokens = push_service._load_push_targets(deleted_id, load_web=True, load_fcm=True)
    assert len(oauth_subs) == 1
    assert len(oauth_tokens) == 1
    assert deleted_subs == []
    assert deleted_tokens == []

    # Revoked token_version must be rejected during /push/subscribe.
    with database.SessionLocal() as db:
        user = db.query(models.User).filter_by(id=oauth_id).first()
        user.token_version = 2
        db.commit()
    stale_token = auth.create_access_token({"sub": str(oauth_id), "ver": 0})
    client = TestClient(main.app)
    try:
        res = client.post(
            "/push/subscribe",
            headers={"Authorization": f"Bearer {stale_token}"},
            json={"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth_b64}},
        )
        assert res.status_code == 401

        res_dev = client.post(
            "/push/device",
            headers={"Authorization": f"Bearer {stale_token}"},
            json={"token": "g" * 40, "platform": "android"},
        )
        assert res_dev.status_code == 401
    finally:
        client.close()

    # Blocked user must also fail lock_user_by_version check on POST /push/device.
    with database.SessionLocal() as db:
        user = db.query(models.User).filter_by(id=oauth_id).first()
        user.token_version = 3
        user.is_blocked = True
        db.commit()
    blocked_token = auth.create_access_token({"sub": str(oauth_id), "ver": 3})
    client = TestClient(main.app)
    try:
        res_blocked = client.post(
            "/push/device",
            headers={"Authorization": f"Bearer {blocked_token}"},
            json={"token": "h" * 40, "platform": "android"},
        )
        assert res_blocked.status_code in (401, 403)
    finally:
        client.close()
