import asyncio
import contextlib
import json
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from starlette.requests import Request
from starlette.websockets import WebSocketDisconnect

import auth
import database
import main
import models
from rate_limit import get_rate_limiter
from routers.auth import _client_ip


@pytest.fixture()
def client():
    database.Base.metadata.drop_all(bind=database.engine)
    database.Base.metadata.create_all(bind=database.engine)
    # Rate counters are process-local in tests; isolate them per test case.
    get_rate_limiter().reset_memory()
    # Do not enter the lifespan: these tests exercise routes, not startup jobs.
    test_client = TestClient(main.app)
    try:
        yield test_client
    finally:
        test_client.close()


@pytest.fixture()
def db():
    session = database.SessionLocal()
    try:
        yield session
    finally:
        session.close()


def _user(db, phone: str, name: str):
    user = models.User(
        name=name,
        phone=phone,
        payment_bank="MBank",
        payment_details=phone,
        is_verified=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _headers(user):
    return {"Authorization": f"Bearer {auth.create_access_token({'sub': str(user.id)})}"}


def _scheduled_driver_trip(client, driver):
    response = client.post(
        "/trips/",
        headers=_headers(driver),
        json={
            "role": "driver",
            "origin": "Ала-Арча",
            "destination": "ЦУМ",
            "time": "09:00",
            "date": "2099-01-01",
            "seats": 3,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["id"]


def _driver_trip(db, user):
    trip = models.Trip(
        user_id=user.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="08:15",
        date=main.get_bishkek_today_str(),
        status="matched",
        seats=1,
        seats_taken=1,
    )
    db.add(trip)
    db.commit()
    db.refresh(trip)
    return trip


def _passenger_trip(db, user, status="active", seats=1):
    trip = models.Trip(
        user_id=user.id,
        role="passenger",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="08:15",
        date=main.get_bishkek_today_str(),
        status=status,
        seats=seats,
        seats_taken=0,
    )
    db.add(trip)
    db.commit()
    db.refresh(trip)
    return trip


def _age_consumed_sessions(db, user):
    """Move consumed tokens past the reuse grace window."""
    db.query(models.RefreshSession).filter(
        models.RefreshSession.user_id == user.id,
        models.RefreshSession.used_at.isnot(None),
    ).update(
        {
            models.RefreshSession.used_at: datetime.now(timezone.utc)
            - timedelta(minutes=1)
        },
        synchronize_session=False,
    )
    db.commit()


_TEST_CSRF = "test-csrf-token"


def _set_auth_cookies(client, refresh_token, csrf_token=_TEST_CSRF):
    # The public cookie path is /api/auth; tests post to the internal /auth
    # router, so pin the simulated cookies to that route and drop stale ones.
    client.cookies.clear()
    client.cookies.clear()
    client.cookies.set(
        "birge_refresh", refresh_token, domain="testserver.local", path="/auth"
    )
    client.cookies.set(
        "birge_csrf", csrf_token, domain="testserver.local", path="/auth"
    )


def _refresh(client, refresh_token, csrf_token=_TEST_CSRF, headers=None):
    _set_auth_cookies(client, refresh_token, csrf_token)
    request_headers = {"X-CSRF-Token": csrf_token}
    request_headers.update(headers or {})
    return client.post("/auth/refresh", headers=request_headers)


def _refresh_cookie(client):
    return client.cookies.get("birge_refresh", path="/api/auth")


def _set_cookie_headers(response):
    return "; ".join(response.headers.get_list("set-cookie")).lower()


def _accepted_request(db, trip, passenger, requester_trip_id=None):
    req = models.TripRequest(
        trip_id=trip.id,
        requester_id=passenger.id,
        requester_trip_id=requester_trip_id,
        driver_id=trip.user_id,
        status="accepted",
    )
    db.add(req)
    db.commit()
    db.refresh(req)
    return req


def test_openapi_includes_user_routes(client):
    paths = client.get("/openapi.json").json()["paths"]
    expected = {
        "/users/me",
        "/users/{user_id}",
        "/users/me/photo",
        "/users/me/trips",
        "/users/me/active-trip",
        "/users/me/verify",
        "/users/me/scheduled-trips",
    }
    assert expected <= set(paths)
    assert {"get", "patch"} <= set(paths["/users/me"])


def test_openapi_includes_trip_routes(client):
    paths = client.get("/openapi.json").json()["paths"]
    expected = {
        "/trips/": {"post"},
        "/trips/matches": {"get"},
        "/trips/{trip_id}/ws-ticket": {"post"},
        "/trips/{trip_id}/messages": {"get", "post"},
        "/trips/{trip_id}/status": {"patch"},
        "/trips/{trip_id}": {"get", "delete"},
        "/trips/{trip_id}/panic": {"post"},
        "/trips/{trip_id}/passengers": {"get"},
        "/trips/{trip_id}/payment": {"get"},
        "/trip-requests/": {"post"},
        "/trip-requests/incoming/": {"get"},
        "/trip-requests/{request_id}": {"patch"},
        "/trip-requests/status/{trip_id}": {"get"},
        "/trip-requests/driver-events/{driver_id}": {"get"},
        "/trip-requests/events/{requester_id}": {"get"},
    }
    for path, methods in expected.items():
        assert methods <= set(paths.get(path, {})), path


def test_websocket_chat_route_is_registered(client):
    from fastapi.routing import iter_route_contexts

    paths = {context.path for context in iter_route_contexts(main.app.routes)}
    assert "/ws/chat/{trip_id}/{user_id}" in paths


def test_trip_request_http_flow(client, db):
    driver = _user(db, "+996555000031", "Водитель")
    passenger = _user(db, "+996555000032", "Пассажир")
    today = main.get_bishkek_today_str()

    driver_trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="09:00",
        date=today,
        status="active",
        seats=2,
        seats_taken=0,
    )
    passenger_trip = models.Trip(
        user_id=passenger.id,
        role="passenger",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="09:00",
        date=today,
        status="active",
    )
    db.add_all([driver_trip, passenger_trip])
    db.commit()
    db.refresh(driver_trip)
    db.refresh(passenger_trip)

    sent = client.post(
        "/trip-requests/",
        headers=_headers(passenger),
        json={"trip_id": driver_trip.id, "requester_trip_id": passenger_trip.id},
    )
    assert sent.status_code == 200
    assert sent.json()["status"] == "pending"
    request_id = sent.json()["id"]

    duplicate = client.post(
        "/trip-requests/",
        headers=_headers(passenger),
        json={"trip_id": driver_trip.id, "requester_trip_id": passenger_trip.id},
    )
    assert duplicate.status_code == 200
    assert duplicate.json()["id"] == request_id
    assert duplicate.json()["status"] == "pending"

    incoming = client.get("/trip-requests/incoming/", headers=_headers(driver))
    assert incoming.status_code == 200
    assert [item["id"] for item in incoming.json()] == [request_id]

    accepted = client.patch(
        f"/trip-requests/{request_id}",
        headers=_headers(driver),
        json={"status": "accepted"},
    )
    assert accepted.status_code == 200
    assert accepted.json()["status"] == "accepted"
    request_audit = db.query(models.AuditLog).filter_by(
        action="trip_request.status_changed", entity_id=request_id, actor_id=driver.id
    ).all()
    assert len(request_audit) == 1

    status = client.get(f"/trip-requests/status/{driver_trip.id}", headers=_headers(passenger))
    assert status.status_code == 200
    assert status.json()["status"] == "accepted"
    assert status.json()["driver_id"] == driver.id


def test_current_user_and_refresh_token_flow(client, db):
    user = _user(db, "+996555000001", "Водитель")
    access = auth.create_access_token({"sub": str(user.id)})
    refresh = auth.issue_refresh_token(user, db)
    db.commit()

    response = client.get("/users/me", headers={"Authorization": f"Bearer {access}"})
    assert response.status_code == 200
    assert response.json()["payment_details"] == user.payment_details

    refresh_response = _refresh(client, refresh)
    assert refresh_response.status_code == 200
    assert refresh_response.json()["access_token"]
    assert "refresh_token" not in refresh_response.json()

    failed = _refresh(client, access)
    assert failed.status_code == 401


def test_verify_code_issues_a_rotatable_refresh_token(client, db):
    phone = "+996555000008"
    assert auth.save_sms_code(phone, "123456", db)[0] is True

    response = client.post(
        "/auth/verify-code",
        json={"phone": phone, "code": "123456", "name": "Новый"},
    )
    assert response.status_code == 200
    assert "refresh_token" not in response.json()
    issued = _refresh_cookie(client)
    assert issued
    csrf = response.json()["csrf_token"]

    # The real cookie path is /api/auth; the test client posts to the internal
    # /auth router, so pin the jar path to the internal route.
    _set_auth_cookies(client, issued, csrf)
    rotated = client.post("/auth/refresh", headers={"X-CSRF-Token": csrf})
    assert rotated.status_code == 200
    assert "refresh_token" not in rotated.json()
    assert _refresh_cookie(client) != issued

    cookie_headers = _set_cookie_headers(response)
    assert "birge_refresh" in cookie_headers
    assert "httponly" in cookie_headers
    assert "path=/api/auth" in cookie_headers
    assert "samesite=lax" in cookie_headers


def test_refresh_requires_matching_csrf_and_checks_origin(client, db):
    user = _user(db, "+996555000090", "CSRF")
    refresh = auth.issue_refresh_token(user, db)
    db.commit()

    _set_auth_cookies(client, refresh)
    assert client.post("/auth/refresh").status_code == 403
    assert client.post(
        "/auth/refresh", headers={"X-CSRF-Token": "wrong"}
    ).status_code == 403

    client.cookies.delete("birge_csrf", domain="testserver.local", path="/auth")
    assert client.post(
        "/auth/refresh", headers={"X-CSRF-Token": _TEST_CSRF}
    ).status_code == 403

    _set_auth_cookies(client, refresh)
    assert client.post(
        "/auth/refresh",
        headers={"X-CSRF-Token": _TEST_CSRF, "Origin": "https://evil.example"},
    ).status_code == 403

    _set_auth_cookies(client, refresh)
    allowed = client.post(
        "/auth/refresh",
        headers={"X-CSRF-Token": _TEST_CSRF, "Origin": main.ALLOWED_ORIGINS[0]},
    )
    assert allowed.status_code == 200


def test_csrf_accepts_the_forwarded_preview_origin(client, db):
    user = _user(db, "+996555000099", "Preview")
    refresh = auth.issue_refresh_token(user, db)
    db.commit()
    _set_auth_cookies(client, refresh)

    response = client.post(
        "/auth/refresh",
        headers={
            "X-CSRF-Token": _TEST_CSRF,
            "Origin": "https://birge-professional-abc123.vercel.app",
            "X-Forwarded-Host": "birge-professional-abc123.vercel.app",
            "X-Forwarded-Proto": "https",
        },
    )
    assert response.status_code == 200


def test_production_auth_cookies_are_secure(client, db, monkeypatch):
    monkeypatch.setattr("routers.auth.IS_PRODUCTION", True)
    phone = "+996555000091"
    assert auth.save_sms_code(phone, "123456", db)[0] is True

    response = client.post(
        "/auth/verify-code",
        json={"phone": phone, "code": "123456"},
    )
    assert response.status_code == 200
    cookie_headers = _set_cookie_headers(response)
    assert "secure" in cookie_headers
    assert "httponly" in cookie_headers
    assert "samesite=lax" in cookie_headers


def test_refresh_token_replay_revokes_every_session_and_access_token(client, db):
    user = _user(db, "+996555000005", "Ротация")
    access = auth.create_access_token(
        {"sub": str(user.id), "ver": user.token_version or 0}
    )
    refresh = auth.issue_refresh_token(user, db)
    db.commit()
    headers = {"Authorization": f"Bearer {access}"}
    assert client.get("/users/me", headers=headers).status_code == 200

    first = _refresh(client, refresh)
    assert first.status_code == 200
    rotated = _refresh_cookie(client)
    assert rotated != refresh

    _age_consumed_sessions(db, user)
    replay = _refresh(client, refresh)
    assert replay.status_code == 401

    # The stolen successor must not survive the replay either.
    second = _refresh(client, rotated)
    assert second.status_code == 401

    # Detected theft bumps the user-wide version: the stolen access token
    # dies immediately and every refresh session is dropped.
    db.expire_all()
    db.refresh(user)
    assert user.token_version == 1
    assert db.query(models.RefreshSession).filter_by(user_id=user.id).count() == 0
    assert client.get("/users/me", headers=headers).status_code == 401

    fresh_access = auth.create_access_token({"sub": str(user.id), "ver": 1})
    assert client.get(
        "/users/me", headers={"Authorization": f"Bearer {fresh_access}"}
    ).status_code == 200


def test_refresh_replay_signs_every_device_out(client, db):
    user = _user(db, "+996555000011", "Семейство")
    first_login = auth.issue_refresh_token(user, db)
    second_login = auth.issue_refresh_token(user, db)
    db.commit()

    rotated = _refresh(client, first_login)
    assert rotated.status_code == 200
    successor = _refresh_cookie(client)

    _age_consumed_sessions(db, user)
    assert _refresh(client, first_login).status_code == 401
    assert _refresh(client, successor).status_code == 401
    # Minimal user-wide revocation: other device families die too.
    assert _refresh(client, second_login).status_code == 401

    db.expire_all()
    db.refresh(user)
    assert user.token_version == 1


def test_immediate_refresh_reuse_is_a_benign_retry(client, db):
    user = _user(db, "+996555000013", "Повтор")
    refresh = auth.issue_refresh_token(user, db)
    db.commit()

    first = _refresh(client, refresh)
    assert first.status_code == 200
    successor = _refresh_cookie(client)

    retry = _refresh(client, refresh)
    assert retry.status_code == 200
    branch = _refresh_cookie(client)
    assert branch not in (refresh, successor)

    # Only one extra branch is minted; further duplicates are ignored.
    assert _refresh(client, refresh).status_code == 401

    db.refresh(user)
    assert user.token_version == 0
    # Both branches stay usable: the parallel request was not punished.
    assert _refresh(client, successor).status_code == 200
    assert _refresh(client, branch).status_code == 200


def test_refresh_rate_limit_returns_429(client, db, monkeypatch):
    monkeypatch.setattr("routers.auth._REFRESH_MAX_PER_WINDOW", 2)
    user = _user(db, "+996555000070", "Refresh limit")
    token = auth.issue_refresh_token(user, db)
    db.commit()
    # Changing a client-supplied header must not reset the account limit.
    forged_headers = [
        {"X-Forwarded-For": "203.0.113.70"},
        {"X-Forwarded-For": "198.51.100.9"},
        {"X-Forwarded-For": "192.0.2.44"},
    ]

    first = _refresh(client, token, headers=forged_headers[0])
    assert first.status_code == 200
    second = _refresh(client, _refresh_cookie(client), headers=forged_headers[1])
    assert second.status_code == 200

    blocked = _refresh(client, _refresh_cookie(client), headers=forged_headers[2])
    assert blocked.status_code == 429
    assert blocked.headers["Cache-Control"] == "no-store"


def _request(headers, client=("10.0.0.5", 1234)):
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "client": client,
            "headers": headers,
        }
    )


def test_client_ip_trusts_edge_header_only_behind_the_signed_proxy(monkeypatch):
    monkeypatch.setattr("routers.auth.AUTH_PROXY_SECRET", "proxy-secret")

    proxied = _request([
        (b"x-auth-proxy-secret", b"proxy-secret"),
        (b"cf-connecting-ip", b"1.1.1.1"),
        (b"x-auth-client-ip", b"8.8.8.8"),
    ])
    assert _client_ip(proxied) == "8.8.8.8"

    # X-Forwarded-For is caller-controlled even behind the signed proxy.
    forwarded_spoof = _request([
        (b"x-auth-proxy-secret", b"proxy-secret"),
        (b"cf-connecting-ip", b"1.1.1.1"),
        (b"x-forwarded-for", b"8.8.8.8"),
    ])
    assert _client_ip(forwarded_spoof) == "1.1.1.1"

    # A direct caller cannot make the backend trust its own edge header.
    spoofed = _request([
        (b"cf-connecting-ip", b"1.1.1.1"),
        (b"x-auth-client-ip", b"6.6.6.6"),
    ])
    assert _client_ip(spoofed) == "1.1.1.1"

    wrong_secret = _request([
        (b"x-auth-proxy-secret", b"not-the-secret"),
        (b"cf-connecting-ip", b"1.1.1.1"),
        (b"x-auth-client-ip", b"8.8.8.8"),
    ])
    assert _client_ip(wrong_secret) == "1.1.1.1"

    # Private ranges stay spoofable, even with the proxy secret.
    private_hop = _request([
        (b"x-auth-proxy-secret", b"proxy-secret"),
        (b"cf-connecting-ip", b"1.1.1.1"),
        (b"x-auth-client-ip", b"10.0.0.9"),
    ])
    assert _client_ip(private_hop) == "1.1.1.1"

    socket_only = _request([])
    assert _client_ip(socket_only) == "10.0.0.5"


def test_cgnat_mobile_addresses_keep_their_own_bucket(monkeypatch):
    monkeypatch.setattr("routers.auth.AUTH_PROXY_SECRET", "proxy-secret")
    proxied = _request([
        (b"x-auth-proxy-secret", b"proxy-secret"),
        (b"cf-connecting-ip", b"1.1.1.1"),
        (b"x-auth-client-ip", b"100.64.12.34"),
    ])
    assert _client_ip(proxied) == "100.64.12.34"


def test_exchange_code_limit_is_per_forwarded_visitor(client, monkeypatch):
    monkeypatch.setattr("routers.auth._EXCHANGE_CODE_MAX_PER_WINDOW", 2)
    monkeypatch.setattr("routers.auth.AUTH_PROXY_SECRET", "proxy-secret")
    headers = {
        "x-auth-proxy-secret": "proxy-secret",
        "x-auth-client-ip": "8.8.8.8",
    }
    statuses = [
        client.post(
            "/auth/exchange-code",
            json={"code": char * 32},
            headers=headers,
        ).status_code
        for char in ("a", "b", "c")
    ]
    assert statuses == [401, 401, 429]

    # A different visitor behind the same shared Vercel edge is not blocked.
    other = client.post(
        "/auth/exchange-code",
        json={"code": "d" * 32},
        headers={
            "x-auth-proxy-secret": "proxy-secret",
            "x-auth-client-ip": "9.9.9.9",
        },
    )
    assert other.status_code == 401


def test_auth_code_limits_are_per_forwarded_visitor(client, monkeypatch):
    monkeypatch.setattr("routers.auth._SEND_CODE_MAX_PER_WINDOW", 2)
    monkeypatch.setattr("routers.auth.AUTH_PROXY_SECRET", "proxy-secret")
    visitor = "8.8.4.4"
    headers = {
        "x-auth-proxy-secret": "proxy-secret",
        "x-auth-client-ip": visitor,
    }
    for phone in (84, 85):
        assert client.post(
            "/auth/send-code",
            json={"phone": f"+9965550000{phone}"},
            headers=headers,
        ).status_code == 200
    assert client.post(
        "/auth/send-code",
        json={"phone": "+996555000086"},
        headers=headers,
    ).status_code == 429
    assert client.post(
        "/auth/send-code",
        json={"phone": "+996555000087"},
        headers={
            "x-auth-proxy-secret": "proxy-secret",
            "x-auth-client-ip": "9.9.9.9",
        },
    ).status_code == 200

    monkeypatch.setattr("routers.auth._VERIFY_CODE_MAX_PER_WINDOW", 2)
    verify_headers = {
        "x-auth-proxy-secret": "proxy-secret",
        "x-auth-client-ip": "8.8.4.4",
    }
    statuses = [
        client.post(
            "/auth/verify-code",
            json={"phone": f"+9965550000{phone}", "code": "123456"},
            headers=verify_headers,
        ).status_code
        for phone in (81, 82, 83)
    ]
    assert statuses == [400, 400, 429]


def test_spoofed_forwarded_for_cannot_reset_a_limit(client, monkeypatch):
    monkeypatch.setattr("routers.auth._SEND_CODE_MAX_PER_WINDOW", 2)
    monkeypatch.setattr("routers.auth.AUTH_PROXY_SECRET", "proxy-secret")

    for spoof, phone in zip(("6.6.6.1", "6.6.6.2", "6.6.6.3"), (91, 92, 93), strict=True):
        response = client.post(
            "/auth/send-code",
            json={"phone": f"+9965550000{phone}"},
            headers={
                "cf-connecting-ip": "1.1.1.1",
                "X-Forwarded-For": f"{spoof}, 1.1.1.1",
            },
        )
        expected = 200 if phone < 93 else 429
        assert response.status_code == expected


def test_send_code_response_does_not_reveal_telegram_binding(client, monkeypatch):
    def chat_id_for(phone, db):
        return 900000087 if phone.endswith("87") else None

    async def delivered(chat_id, code):
        assert chat_id == 900000087
        return True

    monkeypatch.setattr(auth, "get_telegram_chat_id", chat_id_for)
    monkeypatch.setattr(auth, "send_telegram_code", delivered)

    linked = client.post(
        "/auth/send-code",
        json={"phone": "+996555000087"},
    )
    unlinked = client.post(
        "/auth/send-code",
        json={"phone": "+996555000088"},
    )

    assert linked.status_code == 200
    assert unlinked.status_code == 200
    assert linked.json() == unlinked.json()
    assert linked.json() == {"message": "Запрос на отправку кода принят"}
    assert "tg_linked" not in linked.json()
    assert "telegram" not in linked.text.lower()
    assert "console" not in linked.text.lower()


def test_send_code_hides_delivery_failure_and_discards_code(client, db, monkeypatch):
    monkeypatch.setattr("routers.auth.IS_PRODUCTION", True)
    monkeypatch.setattr(auth, "get_telegram_chat_id", lambda phone, db: None)
    phone = "+996555000089"

    response = client.post("/auth/send-code", json={"phone": phone})

    assert response.status_code == 200
    assert response.json() == {"message": "Запрос на отправку кода принят"}
    assert db.query(models.SmsCode).filter(models.SmsCode.phone == phone).count() == 0


def test_send_code_db_work_runs_off_event_loop(client, monkeypatch):
    import threading

    seen = {}
    original_save = auth.save_sms_code

    def save_sms_code(phone, code, db):
        seen["thread"] = threading.current_thread()
        return original_save(phone, code, db)

    monkeypatch.setattr(auth, "save_sms_code", save_sms_code)
    monkeypatch.setattr(auth, "get_telegram_chat_id", lambda phone, db: None)

    response = client.post("/auth/send-code", json={"phone": "+996555000094"})

    assert response.status_code == 200
    assert seen["thread"] is not threading.main_thread()


def test_login_exchange_code_is_single_use(client, db):
    user = _user(db, "+996555000071", "Обмен")
    code = auth.issue_login_code(user, db)
    db.commit()

    exchanged = client.post("/auth/exchange-code", json={"code": code})
    assert exchanged.status_code == 200
    tokens = exchanged.json()
    assert "refresh_token" not in tokens
    assert tokens["csrf_token"]
    me = client.get(
        "/users/me",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert me.status_code == 200

    replay = client.post("/auth/exchange-code", json={"code": code})
    assert replay.status_code == 401


def test_login_code_endpoint_issues_and_rejects_expired(client, db):
    user = _user(db, "+996555000072", "Код входа")

    assert client.post("/auth/login-code").status_code == 401

    issued = client.post("/auth/login-code", headers=_headers(user))
    assert issued.status_code == 200
    assert issued.json()["expires_in"] == auth.LOGIN_CODE_TTL_SECONDS

    db.query(models.LoginCode).update(
        {
            models.LoginCode.expires_at: datetime.now(timezone.utc)
            - timedelta(seconds=1)
        }
    )
    db.commit()

    expired = client.post(
        "/auth/exchange-code", json={"code": issued.json()["code"]}
    )
    assert expired.status_code == 401


def test_telegram_login_command_issues_one_time_link(client, db, monkeypatch):
    _user(db, "+996555000073", "Бот")
    db.add(
        models.TelegramBinding(
            phone="+996 555 000 073",
            phone_normalized="996555000073",
            chat_id=900000073,
        )
    )
    db.commit()

    sent: dict = {}

    async def fake_send(chat_id, text, reply_markup=None):
        sent.update(
            chat_id=chat_id,
            text=text,
            reply_markup=reply_markup,
        )
        return True

    monkeypatch.setattr(auth, "send_telegram_message", fake_send)

    response = client.post(
        "/bot/webhook",
        json={
            "message": {
                "chat": {"id": 900000073},
                "from": {"id": 900000073, "first_name": "Бот"},
                "text": "/login",
            }
        },
    )
    assert response.status_code == 200
    assert sent["chat_id"] == 900000073
    assert "один раз" in sent["text"]

    login_url = sent["reply_markup"]["inline_keyboard"][0][0]["url"]
    parsed = urlparse(login_url)
    assert parsed.scheme == "https"
    assert parsed.path == "/"
    code = parse_qs(parsed.query)["code"][0]

    exchanged = client.post("/auth/exchange-code", json={"code": code})
    assert exchanged.status_code == 200
    assert exchanged.json()["access_token"]

    replay = client.post("/auth/exchange-code", json={"code": code})
    assert replay.status_code == 401


def test_telegram_webhook_db_work_runs_off_event_loop(client, db, monkeypatch):
    import threading

    user = _user(db, "+996555000095", "Бот")
    db.add(
        models.TelegramBinding(
            phone=user.phone,
            phone_normalized="996555000095",
            chat_id=900000095,
        )
    )
    db.commit()
    seen = {}
    original_find = auth.find_user_by_phone

    def find_user_by_phone(*args, **kwargs):
        seen["thread"] = threading.current_thread()
        return original_find(*args, **kwargs)

    async def fake_send(chat_id, text, reply_markup=None):
        return True

    monkeypatch.setattr(auth, "find_user_by_phone", find_user_by_phone)
    monkeypatch.setattr(auth, "send_telegram_message", fake_send)

    response = client.post(
        "/bot/webhook",
        json={
            "message": {
                "chat": {"id": 900000095},
                "from": {"id": 900000095, "first_name": "Бот"},
                "text": "/login",
            }
        },
    )

    assert response.status_code == 200
    assert seen["thread"] is not threading.main_thread()


def test_refresh_cleanup_removes_only_expired_sessions(client, db):
    user = _user(db, "+996555000009", "Cleanup")
    active = auth.issue_refresh_token(user, db)
    db.commit()
    assert active

    now = datetime.now(timezone.utc)
    revoked = models.RefreshSession(
        user_id=user.id,
        jti_hash="a" * 64,
        expires_at=now + timedelta(days=1),
        revoked_at=now,
        used_at=now,
    )
    expired = models.RefreshSession(
        user_id=user.id,
        jti_hash="b" * 64,
        expires_at=now - timedelta(seconds=1),
    )
    db.add_all([revoked, expired])
    db.commit()

    # Rotated rows stay until expiry so their replay can still be detected.
    assert auth.purge_refresh_sessions(db, user_id=user.id) == 1
    db.commit()
    remaining = {
        session.jti_hash
        for session in db.query(models.RefreshSession).filter_by(user_id=user.id)
    }
    assert len(remaining) == 2
    assert "a" * 64 in remaining


def test_refresh_rotation_keeps_consumed_session_for_reuse_detection(client, db):
    user = _user(db, "+996555000010", "Rotation cleanup")
    original = auth.issue_refresh_token(user, db)
    db.commit()

    rotated = auth.rotate_refresh_token(original, user, db)
    assert rotated
    db.commit()

    sessions = db.query(models.RefreshSession).filter_by(user_id=user.id).all()
    assert len(sessions) == 2
    assert sum(1 for session in sessions if session.used_at is not None) == 1

    # Replaying the consumed token after the grace window returns None, drops
    # every session and invalidates access tokens through the version.
    _age_consumed_sessions(db, user)
    assert auth.rotate_refresh_token(original, user, db) is None
    db.commit()
    assert db.query(models.RefreshSession).filter_by(user_id=user.id).count() == 0
    db.refresh(user)
    assert user.token_version == 1


def test_consumed_refresh_session_survives_next_issue(client, db):
    user = _user(db, "+996555000012", "Повтор")
    original = auth.issue_refresh_token(user, db)
    db.commit()

    rotated = auth.rotate_refresh_token(original, user, db)
    assert rotated
    # Issuing the replacement purges only expired rows, not the consumed one.
    db.commit()

    consumed = (
        db.query(models.RefreshSession)
        .filter(models.RefreshSession.user_id == user.id)
        .all()
    )
    assert len(consumed) == 2
    # Immediate reuse is a concurrent retry, not theft.
    assert auth.rotate_refresh_token(original, user, db) is not None


def test_payment_pii_is_encrypted_at_rest_but_readable_through_api(client, db):
    user = _user(db, "+996555000006", "PII")
    user.payment_details = "Bakai account 123456"
    db.commit()

    from sqlalchemy import text

    raw = db.execute(
        text("SELECT payment_bank, payment_details FROM users WHERE id = :user_id"),
        {"user_id": user.id},
    ).one()
    assert raw[0] == "MBank"
    assert raw[1].startswith("enc:v1:")
    assert raw[1] != "Bakai account 123456"

    db.refresh(user)
    response = client.get("/users/me", headers=_headers(user))
    assert response.status_code == 200
    assert response.json()["payment_bank"] == "MBank"
    assert response.json()["payment_details"] == "Bakai account 123456"


def test_otp_codes_are_hashed_at_rest(client, db):
    user = _user(db, "+996555000007", "OTP")
    phone = "+996555000007"
    assert auth.save_sms_code(phone, "123456", db)[0] is True

    stored = db.query(models.SmsCode).filter(models.SmsCode.phone == phone).one()
    assert stored.code != "123456"
    assert len(stored.code) == 64
    assert stored.code == auth.hash_sms_code(phone, "123456")
    assert auth.verify_sms_code(phone, "123456", db) is True

    # A fresh code must be hashed too, and the old hash must not authenticate it.
    assert auth.save_sms_code(phone, "654321", db)[0] is False
    assert db.query(models.SmsCode).filter(models.SmsCode.phone == phone).count() == 1
    db.query(models.SmsCode).filter(models.SmsCode.phone == phone).delete()
    db.commit()
    assert auth.save_sms_code(phone, "654321", db)[0] is True
    assert auth.verify_sms_code(phone, "123456", db) is False
    assert auth.verify_sms_code(phone, "654321", db) is True
    assert client.get("/users/me", headers=_headers(user)).status_code == 200


def test_logout_revokes_access_and_refresh_tokens(client, db):
    user = _user(db, "+996555000003", "Сессия")
    access = auth.create_access_token({"sub": str(user.id)})
    refresh = auth.issue_refresh_token(user, db)
    db.commit()
    headers = {"Authorization": f"Bearer {access}"}
    _set_auth_cookies(client, refresh)

    assert client.get("/users/me", headers=headers).status_code == 200

    logout = client.post("/auth/logout", headers=headers)
    assert logout.status_code == 200
    db.refresh(user)
    assert user.token_version == 1
    assert db.query(models.RefreshSession).filter_by(user_id=user.id).count() == 0

    assert client.get("/users/me", headers=headers).status_code == 401
    assert _refresh(client, refresh).status_code == 401

    fresh_access = auth.create_access_token({"sub": str(user.id), "ver": 1})
    assert client.get(
        "/users/me", headers={"Authorization": f"Bearer {fresh_access}"}
    ).status_code == 200


def test_logout_with_expired_access_revokes_refresh_session(client, db):
    user = _user(db, "+996555000031", "Истёкший выход")
    refresh = auth.issue_refresh_token(user, db)
    db.commit()
    expired_access = auth._create_token(
        {"sub": str(user.id), "ver": 0}, "access", timedelta(seconds=-5)
    )
    headers = {
        "Authorization": f"Bearer {expired_access}",
        "X-CSRF-Token": _TEST_CSRF,
    }
    _set_auth_cookies(client, refresh)

    assert client.get(
        "/users/me", headers={"Authorization": f"Bearer {expired_access}"}
    ).status_code == 401
    logout = client.post("/auth/logout", headers=headers)

    assert logout.status_code == 200
    assert logout.json() == {"ok": True}
    assert "max-age=0" in _set_cookie_headers(logout)
    db.expire_all()
    assert db.get(models.User, user.id).token_version == 1
    assert (
        db.query(models.RefreshSession).filter_by(user_id=user.id).count() == 0
    )
    assert _refresh(client, refresh).status_code == 401


def test_logout_with_refresh_cookie_requires_csrf(client, db):
    user = _user(db, "+996555000032", "CSRF выход")
    refresh = auth.issue_refresh_token(user, db)
    db.commit()
    expired_access = auth._create_token(
        {"sub": str(user.id), "ver": 0}, "access", timedelta(seconds=-5)
    )
    _set_auth_cookies(client, refresh)

    rejected = client.post(
        "/auth/logout",
        headers={"Authorization": f"Bearer {expired_access}"},
    )

    assert rejected.status_code == 403
    db.expire_all()
    assert db.get(models.User, user.id).token_version == 0
    assert db.query(models.RefreshSession).filter_by(user_id=user.id).count() == 1


def test_native_logout_with_expired_access_uses_refresh_body(client, db):
    user = _user(db, "+996555000033", "Native выход")
    refresh = auth.issue_refresh_token(user, db)
    db.commit()
    expired_access = auth._create_token(
        {"sub": str(user.id), "ver": 0}, "access", timedelta(seconds=-5)
    )

    logout = client.post(
        "/auth/logout",
        json={"refresh_token": refresh},
        headers={
            "Authorization": f"Bearer {expired_access}",
            "Origin": "capacitor://localhost",
        },
    )

    assert logout.status_code == 200
    db.expire_all()
    assert db.get(models.User, user.id).token_version == 1
    assert _refresh(client, refresh).status_code == 401


def test_logout_without_valid_session_is_idempotent(client):
    # The frontend always sends JSON content type, even with an empty body.
    response = client.post(
        "/auth/logout",
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 200
    assert response.json() == {"ok": True}


def test_sse_ticket_is_bound_to_stream_and_user(client, db):
    user = _user(db, "+996555000004", "SSE")
    _passenger_trip(db, user)
    headers = _headers(user)

    response = client.post(
        "/trip-requests/sse-ticket?stream=requester", headers=headers
    )
    assert response.status_code == 200
    ticket = response.json()["ticket"]
    assert response.json()["expires_in"] == 60

    assert auth.verify_sse_ticket(ticket, "requester", user.id) == user.id
    assert auth.verify_sse_ticket(ticket, "driver", user.id) is None
    assert auth.verify_sse_ticket(ticket, "requester", user.id + 1) is None

    access = auth.create_access_token({"sub": str(user.id)})
    legacy_token = client.get(
        f"/trip-requests/events/{user.id}?token={access}"
    )
    assert legacy_token.status_code == 401

    assert client.post("/auth/logout", headers=headers).status_code == 200
    revoked = client.get(
        f"/trip-requests/events/{user.id}?ticket={ticket}"
    )
    assert revoked.status_code == 401


def test_sse_ticket_requires_matching_active_role(client, db):
    user = _user(db, "+996555000070", "SSE роль")
    headers = _headers(user)

    assert client.post(
        "/trip-requests/sse-ticket?stream=driver", headers=headers
    ).status_code == 403
    assert client.post(
        "/trip-requests/sse-ticket?stream=requester", headers=headers
    ).status_code == 403

    _passenger_trip(db, user)
    assert client.post(
        "/trip-requests/sse-ticket?stream=requester", headers=headers
    ).status_code == 200
    assert client.post(
        "/trip-requests/sse-ticket?stream=driver", headers=headers
    ).status_code == 403

    driver = _user(db, "+996555000071", "SSE водитель")
    driver_headers = _headers(driver)
    _driver_trip(db, driver)
    assert client.post(
        "/trip-requests/sse-ticket?stream=driver", headers=driver_headers
    ).status_code == 200
    assert client.post(
        "/trip-requests/sse-ticket?stream=requester", headers=driver_headers
    ).status_code == 403


def test_sse_stream_limiter_caps_per_user():
    from realtime import SSEStreamLimiter

    limiter = SSEStreamLimiter(max_per_user=2)
    assert limiter.try_acquire(999_001) is True
    assert limiter.try_acquire(999_001) is True
    assert limiter.try_acquire(999_001) is False
    assert limiter.active_count(999_001) == 2
    limiter.release(999_001)
    assert limiter.active_count(999_001) == 1
    limiter.release(999_001)
    assert limiter.active_count(999_001) == 0
    assert limiter.try_acquire(999_001) is True
    limiter.release(999_001)


def test_sse_stream_closes_after_session_revocation(client, db, monkeypatch):
    """A real open SSE connection must end once token_version changes."""
    import socket
    import threading
    import time

    import httpx
    import uvicorn

    user = _user(db, "+996555000069", "SSE отзыв")
    _passenger_trip(db, user)
    ticket = auth.create_sse_ticket(
        user.id, "requester", user.id, user.token_version or 0
    )

    # Keepalive is the wake-up that re-checks the session in the generator.
    monkeypatch.setattr("routers.trip_requests.SSE_KEEPALIVE_SECONDS", 0.05)

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    config = uvicorn.Config(
        main.app,
        host="127.0.0.1",
        port=port,
        log_level="warning",
        lifespan="off",
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.time() + 10
        while not server.started and time.time() < deadline:
            time.sleep(0.05)
        assert server.started, "uvicorn did not start"

        url = f"http://127.0.0.1:{port}/trip-requests/events/{user.id}?ticket={ticket}"
        with httpx.stream("GET", url, timeout=5.0) as response:
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("text/event-stream")

            lines = response.iter_lines()
            # Wait for the first keepalive while the session is still valid.
            first = next(lines)
            while first == "":
                first = next(lines)
            assert first == ": keepalive"

            db.query(models.User).filter(models.User.id == user.id).update(
                {models.User.token_version: 1}
            )
            db.commit()

            # After revocation the generator ends instead of keeping the
            # stream alive; consume any already-buffered blank line.
            for _ in range(20):
                try:
                    line = next(lines)
                except StopIteration:
                    break
                assert line in ("", ": keepalive") or line.startswith("event:")
            else:
                pytest.fail("SSE stream stayed open after token_version change")
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def test_token_version_check_rejects_revoked_streams(db):
    user = _user(db, "+996555000014", "Стрим")
    assert auth.is_token_version_current(db, user.id, 0)

    user.token_version = 1
    db.commit()

    assert not auth.is_token_version_current(db, user.id, 0)
    assert auth.is_token_version_current(db, user.id, 1)
    assert not auth.is_token_version_current(db, user.id, None)


def test_admin_endpoint_requires_admin_allowlist(client, db):
    admin = _user(db, "+996555000001", "Админ")
    regular = _user(db, "+996555000002", "Пассажир")

    denied = client.post("/admin/cleanup-trips", headers=_headers(regular))
    assert denied.status_code == 403

    allowed = client.post("/admin/cleanup-trips", headers=_headers(admin))
    assert allowed.status_code == 200


def test_payment_and_ws_ticket_are_participant_only(client, db):
    driver = _user(db, "+996555000001", "Водитель")
    passenger = _user(db, "+996555000002", "Пассажир")
    outsider = _user(db, "+996555000003", "Чужой")
    trip = _driver_trip(db, driver)
    _accepted_request(db, trip, passenger)

    payment = client.get(f"/trips/{trip.id}/payment", headers=_headers(passenger))
    assert payment.status_code == 200
    payment_body = payment.json()
    assert payment_body["payment_bank"] == driver.payment_bank
    assert payment_body["payment_details"] == driver.payment_details
    assert "phone" not in payment_body
    assert "mbank_phone" not in payment_body
    assert "elkart_number" not in payment_body
    audit = db.query(models.AuditLog).filter_by(
        action="payment.view", entity_id=trip.id, actor_id=passenger.id
    ).all()
    assert len(audit) == 1

    denied_payment = client.get(f"/trips/{trip.id}/payment", headers=_headers(outsider))
    assert denied_payment.status_code == 403

    ticket = client.post(f"/trips/{trip.id}/ws-ticket", headers=_headers(passenger))
    assert ticket.status_code == 200
    assert auth.verify_ws_ticket(ticket.json()["ticket"], trip.id) == passenger.id

    denied_ticket = client.post(f"/trips/{trip.id}/ws-ticket", headers=_headers(outsider))
    assert denied_ticket.status_code == 403


def test_payment_endpoint_rejects_driver_of_passenger_trip(client, db):
    from realtime import is_trip_participant

    driver = _user(db, "+996555000074", "Водитель оплаты")
    passenger = _user(db, "+996555000075", "Пассажир оплаты")
    passenger.payment_bank = "Bakai"
    passenger.payment_details = "+996555999999"
    db.commit()

    driver_trip = _driver_trip(db, driver)
    passenger_trip = _passenger_trip(db, passenger)
    _accepted_request(
        db, driver_trip, passenger, requester_trip_id=passenger_trip.id
    )

    # The generic participant check treats the driver as a participant of the
    # passenger trip; the payment endpoint must still refuse this direction.
    assert is_trip_participant(db, passenger_trip.id, driver.id) is True

    response = client.get(
        f"/trips/{passenger_trip.id}/payment", headers=_headers(driver)
    )
    assert response.status_code == 403
    assert "+996555999999" not in response.text


def test_photo_upload_requires_server_side_configuration(client, db, monkeypatch):
    monkeypatch.delenv("IMGBB_API_KEY", raising=False)
    user = _user(db, "+996555000001", "Водитель")
    response = client.post(
        "/users/me/photo",
        headers=_headers(user),
        files={"file": ("avatar.png", b"\x89PNG\r\n\x1a\nfake", "image/png")},
    )
    assert response.status_code == 503


def test_trip_create_matches_status_and_delete_flow(client, db):
    driver = _user(db, "+996555000021", "Водитель")
    driver.car_plate = "A123BC"
    db.commit()
    passenger = _user(db, "+996555000022", "Пассажир")
    today = main.get_bishkek_today_str()

    created = client.post(
        "/trips/",
        headers=_headers(driver),
        json={
            "role": "driver",
            "origin": "Ала-Арча",
            "destination": "ЦУМ",
            "time": "08:15",
            "date": today,
            "seats": 2,
            "price_per_seat": 100,
        },
    )
    assert created.status_code == 200
    trip_id = created.json()["id"]
    assert created.json()["status"] == "active"

    matches = client.get(
        "/trips/matches",
        headers=_headers(passenger),
        params={
            "role": "passenger",
            "origin": "Ала-Арча",
            "destination": "ЦУМ",
            "time": "08:15",
            "date": today,
        },
    )
    assert matches.status_code == 200
    match = next(item for item in matches.json() if item["id"] == trip_id)
    assert match["user"]["car_plate"] is None
    assert match["location_hidden"] is True

    updated = client.patch(
        f"/trips/{trip_id}/status",
        headers=_headers(driver),
        json={"status": "in_progress"},
    )
    assert updated.status_code == 200
    assert updated.json()["status"] == "in_progress"
    audit = db.query(models.AuditLog).filter_by(
        action="trip.status_changed", entity_id=trip_id, actor_id=driver.id
    ).all()
    assert len(audit) == 1
    assert audit[0].details is not None

    blocked = client.delete(f"/trips/{trip_id}", headers=_headers(driver))
    assert blocked.status_code == 409
    db.expire_all()
    assert db.get(models.Trip, trip_id) is not None


def test_hard_delete_rejects_active_and_completed_driver_trips(client, db):
    driver = _user(db, "+996555000023", "Водитель")
    today = main.get_bishkek_today_str()

    created = client.post(
        "/trips/",
        headers=_headers(driver),
        json={
            "role": "driver",
            "origin": "Ала-Арча",
            "destination": "ЦУМ",
            "time": "09:00",
            "date": today,
            "seats": 3,
        },
    )
    assert created.status_code == 200, created.text
    trip_id = created.json()["id"]

    active_delete = client.delete(f"/trips/{trip_id}", headers=_headers(driver))
    assert active_delete.status_code == 409
    assert db.get(models.Trip, trip_id) is not None

    completed = client.patch(
        f"/trips/{trip_id}/status",
        headers=_headers(driver),
        json={"status": "completed"},
    )
    assert completed.status_code == 200, completed.text

    completed_delete = client.delete(f"/trips/{trip_id}", headers=_headers(driver))
    assert completed_delete.status_code == 409
    db.expire_all()
    assert db.get(models.Trip, trip_id).status == "completed"


def test_hard_delete_rejects_scheduled_driver_with_accepted_passenger(client, db):
    driver = _user(db, "+996555000026", "Водитель scheduled")
    passenger = _user(db, "+996555000027", "Принятый пассажир")
    trip_id = _scheduled_driver_trip(client, driver)
    trip = db.get(models.Trip, trip_id)
    assert trip is not None
    request_row = _accepted_request(db, trip, passenger)

    blocked = client.delete(f"/trips/{trip_id}", headers=_headers(driver))

    assert blocked.status_code == 409
    db.expire_all()
    trip_row = db.get(models.Trip, trip_id)
    request_row = db.get(models.TripRequest, request_row.id)
    assert trip_row is not None
    assert trip_row.status == "scheduled"
    assert request_row is not None
    assert request_row.status == "accepted"


def test_soft_delete_allows_scheduled_driver_without_accepted_passengers(client, db):
    driver = _user(db, "+996555000028", "Водитель без пассажиров")
    passenger = _user(db, "+996555000029", "Ожидающий пассажир")
    trip_id = _scheduled_driver_trip(client, driver)
    trip = db.get(models.Trip, trip_id)
    assert trip is not None
    request_row = models.TripRequest(
        trip_id=trip_id,
        requester_id=passenger.id,
        driver_id=driver.id,
        status="pending",
    )
    message = models.ChatMessage(
        trip_id=trip_id,
        sender_id=driver.id,
        text="Сохранить для истории",
        timestamp="2026-12-03T09:00:00",
    )
    db.add_all([request_row, message])
    db.commit()
    db.refresh(request_row)

    deleted = client.delete(f"/trips/{trip_id}", headers=_headers(driver))

    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["soft_deleted"] is True
    db.expire_all()
    assert db.get(models.Trip, trip_id).status == "cancelled"
    assert db.get(models.TripRequest, request_row.id).status == "cancelled"
    assert db.query(models.ChatMessage).filter_by(trip_id=trip_id).count() == 1

    reactivated = client.patch(
        f"/trips/{trip_id}/status",
        headers=_headers(driver),
        json={"status": "active"},
    )
    assert reactivated.status_code == 409


def test_trip_messages_use_cursor_pagination(client, db):
    driver = _user(db, "+996555000030", "Водитель чата")
    passenger = _user(db, "+996555000031", "Пассажир чата")
    trip = _driver_trip(db, driver)
    _accepted_request(db, trip, passenger)
    for text in ("first", "second", "third"):
        db.add(models.ChatMessage(
            trip_id=trip.id,
            sender_id=driver.id,
            text=text,
            timestamp="09:00",
        ))
    db.commit()

    first_page = client.get(
        f"/trips/{trip.id}/messages",
        headers=_headers(driver),
        params={"limit": 2},
    )
    assert first_page.status_code == 200
    first_items = first_page.json()
    assert [item["text"] for item in first_items] == ["second", "third"]

    older_page = client.get(
        f"/trips/{trip.id}/messages",
        headers=_headers(driver),
        params={"limit": 2, "before_id": first_items[0]["id"]},
    )
    assert older_page.status_code == 200
    assert [item["text"] for item in older_page.json()] == ["first"]


def test_incoming_requests_support_limit_and_offset(client, db):
    driver = _user(db, "+996555000036", "Водитель входящих")
    passengers = [
        _user(db, f"+99655500003{index + 7}", f"Пассажир {index}")
        for index in range(3)
    ]
    trip_id = _scheduled_driver_trip(client, driver)
    requests = [
        models.TripRequest(
            trip_id=trip_id,
            requester_id=passenger.id,
            driver_id=driver.id,
            status="pending",
        )
        for passenger in passengers
    ]
    db.add_all(requests)
    db.commit()
    for request in requests:
        db.refresh(request)

    first_page = client.get(
        "/trip-requests/incoming/",
        headers=_headers(driver),
        params={"limit": 2},
    )
    assert first_page.status_code == 200
    assert [item["id"] for item in first_page.json()] == [
        requests[2].id,
        requests[1].id,
    ]

    second_page = client.get(
        "/trip-requests/incoming/",
        headers=_headers(driver),
        params={"limit": 2, "offset": 2},
    )
    assert second_page.status_code == 200
    assert [item["id"] for item in second_page.json()] == [requests[0].id]


def test_my_trips_support_status_filter_and_pagination(client, db):
    user = _user(db, "+996555000033", "История")
    today = main.get_bishkek_today_str()
    trips = [
        models.Trip(
            user_id=user.id,
            role="driver",
            origin=f"Origin {index}",
            destination="ЦУМ",
            time="09:00",
            date=today,
            status=status,
            seats=3,
        )
        for index, status in enumerate(("completed", "matched", "active"))
    ]
    db.add_all(trips)
    db.commit()
    for trip in trips:
        db.refresh(trip)

    page = client.get(
        "/users/me/trips",
        headers=_headers(user),
        params={"limit": 1, "offset": 0, "statuses": "completed,matched"},
    )
    assert page.status_code == 200
    assert [item["id"] for item in page.json()] == [trips[1].id]

    next_page = client.get(
        "/users/me/trips",
        headers=_headers(user),
        params={"limit": 1, "offset": 1, "statuses": "completed,matched"},
    )
    assert next_page.status_code == 200
    assert [item["id"] for item in next_page.json()] == [trips[0].id]


def test_cancelled_status_closes_pending_requests(client, db):
    driver = _user(db, "+996555000034", "Водитель отмены")
    passenger = _user(db, "+996555000035", "Ожидающий")
    trip = _driver_trip(db, driver)
    request_row = models.TripRequest(
        trip_id=trip.id,
        requester_id=passenger.id,
        driver_id=driver.id,
        status="pending",
    )
    db.add(request_row)
    db.commit()
    db.refresh(request_row)

    response = client.patch(
        f"/trips/{trip.id}/status",
        headers=_headers(driver),
        json={"status": "cancelled"},
    )
    assert response.status_code == 200, response.text
    db.expire_all()
    assert db.get(models.Trip, trip.id).status == "cancelled"
    assert db.get(models.TripRequest, request_row.id).status == "cancelled"


def test_matches_masks_exact_driver_locations(client, db):
    driver = _user(db, "+996555000024", "Водитель с точным адресом")
    driver.car_plate = "A123BC"
    passenger = _user(db, "+996555000025", "Пассажир")
    db.commit()

    today = main.get_bishkek_today_str()
    exact_origin = (42.8746, 74.5698)
    exact_destination = (42.8760, 74.5710)
    trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Тестовый адрес 123",
        destination="Секретный адрес 456",
        origin_lat=exact_origin[0],
        origin_lng=exact_origin[1],
        dest_lat=exact_destination[0],
        dest_lng=exact_destination[1],
        time="08:15",
        date=today,
        status="active",
        seats=3,
        seats_taken=0,
    )
    db.add(trip)
    db.commit()
    db.refresh(trip)

    response = client.get(
        "/trips/matches",
        headers=_headers(passenger),
        params={
            "role": "passenger",
            "origin": "Тестовый адрес 123",
            "destination": "Секретный адрес 456",
            "time": "08:15",
            "date": today,
            "origin_lat": exact_origin[0],
            "origin_lng": exact_origin[1],
            "dest_lat": exact_destination[0],
            "dest_lng": exact_destination[1],
        },
    )

    assert response.status_code == 200, response.text
    item = next(row for row in response.json() if row["id"] == trip.id)
    assert item["location_hidden"] is True
    assert item["origin"] != "Тестовый адрес 123"
    assert item["destination"] != "Секретный адрес 456"
    assert (item["origin_lat"], item["origin_lng"]) != exact_origin
    assert (item["dest_lat"], item["dest_lng"]) != exact_destination
    assert item["user"]["car_plate"] is None


def test_auth_rate_limit_returns_429(client, monkeypatch):
    class DeniedLimiter:
        async def hit(
            self, key: str, limit: int, window_seconds: int, *, fail_closed: bool = False
        ) -> bool:
            return False

    monkeypatch.setattr("routers.auth.get_rate_limiter", lambda: DeniedLimiter())
    response = client.post(
        "/auth/verify-code",
        json={"phone": "+996555000077", "code": "123456"},
    )
    assert response.status_code == 429


def test_readiness_and_request_id(client):
    health = client.get("/health")
    assert health.status_code == 200
    assert health.headers.get("X-Request-ID")

    explicit = client.get("/health", headers={"X-Request-ID": "client-request-1"})
    assert explicit.headers["X-Request-ID"] == "client-request-1"

    ready = client.get("/ready")
    assert ready.status_code == 200
    assert ready.json() == {"status": "ready"}
    assert "/ready" in client.get("/openapi.json").json()["paths"]


def test_security_headers_and_current_cors_origin(client):
    response = client.get("/health")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert "geolocation=(self)" in response.headers["Permissions-Policy"]
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]

    # Локальный .env может переопределять production-список, поэтому
    # проверяем preflight для фактически разрешённого origin.
    allowed_origin = main.ALLOWED_ORIGINS[0]
    preflight = client.options(
        "/health",
        headers={
            "Origin": allowed_origin,
            "Access-Control-Request-Method": "GET",
        },
    )
    assert preflight.headers["access-control-allow-origin"] == allowed_origin


def test_auth_and_profile_responses_are_not_cached(client, db):
    user = _user(db, "+996555000066", "Кеш")

    profile = client.get("/users/me", headers=_headers(user))
    assert profile.status_code == 200
    assert profile.headers["Cache-Control"] == "no-store"

    public_profile = client.get(f"/users/{user.id}", headers=_headers(user))
    assert public_profile.status_code == 200
    assert public_profile.headers["Cache-Control"] == "no-store"
    assert public_profile.headers["Pragma"] == "no-cache"

    trip = _driver_trip(db, user)
    trip_detail = client.get(f"/trips/{trip.id}", headers=_headers(user))
    assert trip_detail.status_code == 200
    assert trip_detail.headers["Cache-Control"] == "no-store"

    auth_failure = client.post("/auth/refresh")
    assert auth_failure.status_code == 401
    assert auth_failure.headers["Cache-Control"] == "no-store"

    health = client.get("/health")
    assert "Cache-Control" not in health.headers


def test_connection_manager_caps_sockets_per_user():
    from realtime import ConnectionManager, MAX_WS_CONNECTIONS_PER_USER

    class FakeWebSocket:
        def __init__(self):
            self.closed_code = None

        async def accept(self):
            return None

        async def close(self, code=None, reason=None):
            self.closed_code = code

    async def scenario():
        manager = ConnectionManager()
        sockets = [FakeWebSocket() for _ in range(MAX_WS_CONNECTIONS_PER_USER)]
        for socket in sockets:
            assert await manager.connect(socket, "trip-1", 7) is True

        rejected = FakeWebSocket()
        assert await manager.connect(rejected, "trip-1", 7) is False
        assert rejected.closed_code == 1013

        await manager.disconnect(sockets[0], "trip-1")
        replacement = FakeWebSocket()
        assert await manager.connect(replacement, "trip-1", 7) is True

    asyncio.run(scenario())


def test_websocket_chat_rate_limit(client, db, monkeypatch):
    driver = _user(db, "+996555000067", "Водитель")
    trip = _driver_trip(db, driver)
    ticket = auth.create_ws_ticket(driver.id, trip.id, driver.token_version or 0)

    class DeniedLimiter:
        async def hit(self, key: str, limit: int, window_seconds: int) -> bool:
            return False

    monkeypatch.setattr("routers.chat.get_rate_limiter", lambda: DeniedLimiter())

    with client.websocket_connect(
        f"/ws/chat/{trip.id}/{driver.id}?ticket={ticket}"
    ) as websocket:
        websocket.send_text(json.dumps({"text": "hello"}))
        assert websocket.receive_json() == {"error": "rate_limited"}


def test_websocket_closes_after_session_revocation(client, db):
    driver = _user(db, "+996555000068", "Отзыв")
    trip = _driver_trip(db, driver)
    ticket = auth.create_ws_ticket(driver.id, trip.id, driver.token_version or 0)

    with client.websocket_connect(
        f"/ws/chat/{trip.id}/{driver.id}?ticket={ticket}"
    ) as websocket:
        db.query(models.User).filter(models.User.id == driver.id).update(
            {models.User.token_version: 1}
        )
        db.commit()

        with pytest.raises(WebSocketDisconnect):
            websocket.send_text(json.dumps({"text": "after revocation"}))
            websocket.receive_json()


def test_write_rate_limit_returns_429(client, db, monkeypatch):
    user = _user(db, "+996555000078", "Лимит")

    def deny(*args, **kwargs):
        raise HTTPException(status_code=429, detail="Too many writes")

    monkeypatch.setattr("routers.trips.enforce_user_limit_sync", deny)
    response = client.post(
        "/trips/",
        headers=_headers(user),
        json={
            "role": "passenger",
            "origin": "Ала-Арча",
            "destination": "ЦУМ",
            "time": "08:15",
            "date": main.get_bishkek_today_str(),
            "seats": 1,
            "price_per_seat": 100,
        },
    )
    assert response.status_code == 429


def test_trip_detail_is_participant_only(client, db):
    driver = _user(db, "+996555000070", "Водитель")
    passenger = _user(db, "+996555000071", "Пассажир")
    outsider = _user(db, "+996555000072", "Чужой")
    trip = _driver_trip(db, driver)
    _accepted_request(db, trip, passenger)

    driver_view = client.get(f"/trips/{trip.id}", headers=_headers(driver))
    assert driver_view.status_code == 200
    assert driver_view.json()["id"] == trip.id
    assert driver_view.json()["origin"] == "Ала-Арча"
    assert "phone" not in driver_view.json().get("user", {})

    passenger_view = client.get(f"/trips/{trip.id}", headers=_headers(passenger))
    assert passenger_view.status_code == 200

    denied = client.get(f"/trips/{trip.id}", headers=_headers(outsider))
    assert denied.status_code == 404

    missing = client.get("/trips/999999", headers=_headers(outsider))
    assert missing.status_code == 404


def test_trip_check_constraints_reject_invalid_values(client, db):
    user = _user(db, "+996555000079", "Проверка")
    trip = models.Trip(
        user_id=user.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="08:15",
        seats=0,
    )
    db.add(trip)
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_active_trip_request_is_unique(client, db):
    driver = _user(db, "+996555000080", "Водитель")
    passenger = _user(db, "+996555000081", "Пассажир")
    trip = _driver_trip(db, driver)
    first = models.TripRequest(
        trip_id=trip.id,
        requester_id=passenger.id,
        driver_id=driver.id,
        status="pending",
    )
    db.add(first)
    db.commit()
    second = models.TripRequest(
        trip_id=trip.id,
        requester_id=passenger.id,
        driver_id=driver.id,
        status="pending",
    )
    db.add(second)
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_panic_cooldown_uses_shared_limiter_and_returns_429(client, db, monkeypatch):
    driver = _user(db, "+996555000082", "Водитель")
    trip = _driver_trip(db, driver)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "bot-token")
    monkeypatch.setenv("TELEGRAM_ADMIN_CHAT_ID", "12345")

    class _FakeResponse:
        status_code = 200

        def json(self):
            return {"ok": True}

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, *args, **kwargs):
            return _FakeResponse()

    monkeypatch.setattr("routers.trips.httpx.AsyncClient", _FakeClient)

    first = client.post(f"/trips/{trip.id}/panic", headers=_headers(driver))
    assert first.status_code == 200
    assert first.json() == {"sent": True}

    second = client.post(f"/trips/{trip.id}/panic", headers=_headers(driver))
    assert second.status_code == 429


def test_panic_alert_snapshots_user_before_db_close_and_lookup_commit(
    client, db, monkeypatch
):
    driver = _user(db, "+996555000086", "Паника")
    trip = _driver_trip(db, driver)
    # A legacy binding makes get_telegram_chat_id() normalize and commit,
    # expiring ORM objects in the request session before db.close().
    db.add(models.TelegramBinding(
        phone="996 555 000 086",
        phone_normalized=None,
        chat_id=555000086,
    ))
    db.commit()
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "bot-token")
    monkeypatch.setenv("TELEGRAM_ADMIN_CHAT_ID", "999000111")

    sent: dict[str, object] = {}

    class _FakeResponse:
        status_code = 200

        def json(self):
            return {"ok": True}

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, json=None, headers=None):
            sent["chat_id"] = json["chat_id"]
            sent["text"] = json["text"]
            return _FakeResponse()

    monkeypatch.setattr("routers.trips.httpx.AsyncClient", _FakeClient)

    response = client.post(f"/trips/{trip.id}/panic", headers=_headers(driver))

    assert response.status_code == 200, response.text
    assert response.json() == {"sent": True}
    assert sent["chat_id"] == "999000111"
    assert "Паника" in sent["text"]
    assert "+996555000086" in sent["text"]


def test_redis_rate_limiter_does_not_extend_ttl_when_blocked():
    from rate_limit import RateLimiter

    class _FakeRedis:
        def __init__(self):
            self.counts = {}
            self.expire_calls = 0
            self.eval_calls = 0

        def eval(self, _script, _numkeys, key, limit, _window):
            self.eval_calls += 1
            self.counts[key] = self.counts.get(key, 0) + 1
            if self.counts[key] <= limit:
                self.expire_calls += 1
            return self.counts[key]

    fake = _FakeRedis()
    assert RateLimiter._redis_hit(fake, "k", 2, 60) is True
    assert RateLimiter._redis_hit(fake, "k", 2, 60) is True
    assert RateLimiter._redis_hit(fake, "k", 2, 60) is False
    assert fake.eval_calls == 3
    assert fake.expire_calls == 2


def test_telegram_challenge_new_user_via_bot_contact(client, db, monkeypatch):
    async def fake_send(chat_id, text, reply_markup=None):
        return True

    monkeypatch.setattr(auth, "send_telegram_message", fake_send)

    created = client.post("/auth/telegram-challenge")
    assert created.status_code == 200
    payload = created.json()
    challenge_id = payload["challenge_id"]
    verifier = payload["verifier"]
    assert payload["telegram_url"] == f"https://t.me/{auth.TELEGRAM_BOT_USERNAME}?start=auth_{challenge_id}"

    # Wrong verifier must not leak challenge state.
    bad_status = client.post(
        "/auth/telegram-challenge/status",
        json={"challenge_id": challenge_id, "verifier": "wrong_" + verifier},
    )
    assert bad_status.status_code == 404

    initial = client.post(
        "/auth/telegram-challenge/status",
        json={"challenge_id": challenge_id, "verifier": verifier},
    )
    assert initial.status_code == 200
    assert initial.json()["status"] == "pending"

    # User taps Start in Telegram with the deep link payload.
    start_resp = client.post(
        "/bot/webhook",
        json={
            "message": {
                "chat": {"id": 900000101},
                "from": {"id": 900000101, "first_name": "Айбек"},
                "text": f"/start auth_{challenge_id}",
            }
        },
    )
    assert start_resp.status_code == 200

    started = client.post(
        "/auth/telegram-challenge/status",
        json={"challenge_id": challenge_id, "verifier": verifier},
    )
    assert started.status_code == 200
    assert started.json()["status"] == "bot_started"

    # Sharing someone else's contact must be rejected and must not verify.
    spoof_contact = client.post(
        "/bot/webhook",
        json={
            "message": {
                "chat": {"id": 900000101},
                "from": {"id": 900000101, "first_name": "Айбек"},
                "contact": {"user_id": 999999, "phone_number": "+996555000101"},
            }
        },
    )
    assert spoof_contact.status_code == 200
    still_waiting = client.post(
        "/auth/telegram-challenge/status",
        json={"challenge_id": challenge_id, "verifier": verifier},
    )
    assert still_waiting.json()["status"] == "bot_started"

    # Sharing own Telegram contact verifies the challenge.
    own_contact = client.post(
        "/bot/webhook",
        json={
            "message": {
                "chat": {"id": 900000101},
                "from": {"id": 900000101, "first_name": "Айбек"},
                "contact": {"user_id": 900000101, "phone_number": "996555000101"},
            }
        },
    )
    assert own_contact.status_code == 200

    verified = client.post(
        "/auth/telegram-challenge/status",
        json={"challenge_id": challenge_id, "verifier": verifier},
    )
    assert verified.status_code == 200
    assert verified.json()["status"] == "verified"
    assert verified.json()["is_new_user"] is True
    assert verified.json()["phone"] == "+996 555 000 101"

    completed = client.post(
        "/auth/telegram-challenge/complete",
        json={"challenge_id": challenge_id, "verifier": verifier, "name": "Айбек"},
    )
    assert completed.status_code == 200
    body = completed.json()
    assert body["access_token"]
    assert body["user"]["name"] == "Айбек"
    assert body["user"]["is_verified"] is True

    # Challenge cannot be replayed after completion.
    replay = client.post(
        "/auth/telegram-challenge/complete",
        json={"challenge_id": challenge_id, "verifier": verifier},
    )
    assert replay.status_code == 401


def test_telegram_challenge_existing_binding_requires_confirmation_and_expires(client, db, monkeypatch):
    _user(db, "+996555000102", "Элдар")
    db.add(
        models.TelegramBinding(
            phone="+996 555 000 102",
            phone_normalized="996555000102",
            chat_id=900000102,
        )
    )
    db.commit()

    sent: list[tuple[str, dict | None]] = []

    async def fake_send(chat_id, text, reply_markup=None):
        sent.append((text, reply_markup))
        return True

    async def fake_answer(callback_query_id, text=None):
        return True

    monkeypatch.setattr(auth, "send_telegram_message", fake_send)
    monkeypatch.setattr(auth, "answer_telegram_callback", fake_answer)

    created = client.post("/auth/telegram-challenge").json()
    challenge_id = created["challenge_id"]
    verifier = created["verifier"]

    start_resp = client.post(
        "/bot/webhook",
        json={
            "message": {
                "chat": {"id": 900000102},
                "from": {"id": 900000102, "first_name": "Элдар"},
                "text": f"/start auth_{challenge_id}",
            }
        },
    )
    assert start_resp.status_code == 200
    assert any("Подтверждение входа" in text for text, _ in sent)

    # /start alone must NOT auto-verify (prevents deep-link Login CSRF).
    before_confirm = client.post(
        "/auth/telegram-challenge/status",
        json={"challenge_id": challenge_id, "verifier": verifier},
    )
    assert before_confirm.status_code == 200
    assert before_confirm.json()["status"] == "bot_started"

    confirm_resp = client.post(
        "/bot/webhook",
        json={
            "callback_query": {
                "id": "cb-confirm-1",
                "from": {"id": 900000102, "first_name": "Элдар"},
                "message": {"chat": {"id": 900000102, "type": "private"}},
                "data": f"auth_ok:{challenge_id}",
            }
        },
    )
    assert confirm_resp.status_code == 200
    assert any("Вход в Birge подтверждён" in text for text, _ in sent)

    status_resp = client.post(
        "/auth/telegram-challenge/status",
        json={"challenge_id": challenge_id, "verifier": verifier},
    )
    assert status_resp.status_code == 200
    assert status_resp.json()["status"] == "verified"
    assert status_resp.json()["is_new_user"] is False

    completed = client.post(
        "/auth/telegram-challenge/complete",
        json={"challenge_id": challenge_id, "verifier": verifier},
    )
    assert completed.status_code == 200
    assert completed.json()["user"]["name"] == "Элдар"

    # Cancellation button expires the active challenge immediately.
    cancel_created = client.post("/auth/telegram-challenge").json()
    client.post(
        "/bot/webhook",
        json={
            "message": {
                "chat": {"id": 900000102},
                "from": {"id": 900000102, "first_name": "Элдар"},
                "text": f"/start auth_{cancel_created['challenge_id']}",
            }
        },
    )
    cancel_cb = client.post(
        "/bot/webhook",
        json={
            "callback_query": {
                "id": "cb-cancel-1",
                "from": {"id": 900000102, "first_name": "Элдар"},
                "message": {"chat": {"id": 900000102, "type": "private"}},
                "data": f"auth_no:{cancel_created['challenge_id']}",
            }
        },
    )
    assert cancel_cb.status_code == 200
    canceled_status = client.post(
        "/auth/telegram-challenge/status",
        json={
            "challenge_id": cancel_created["challenge_id"],
            "verifier": cancel_created["verifier"],
        },
    )
    assert canceled_status.json()["status"] == "expired"

    # Expired challenge reports expired status and cannot be completed.
    expired_created = client.post("/auth/telegram-challenge").json()
    row = (
        db.query(models.TelegramAuthChallenge)
        .filter_by(challenge_hash=auth.hash_challenge_token(expired_created["challenge_id"]))
        .first()
    )
    row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
    db.commit()

    exp_status = client.post(
        "/auth/telegram-challenge/status",
        json={
            "challenge_id": expired_created["challenge_id"],
            "verifier": expired_created["verifier"],
        },
    )
    assert exp_status.status_code == 200
    assert exp_status.json()["status"] == "expired"

    exp_complete = client.post(
        "/auth/telegram-challenge/complete",
        json={
            "challenge_id": expired_created["challenge_id"],
            "verifier": expired_created["verifier"],
        },
    )
    assert exp_complete.status_code == 401


def test_telegram_challenge_start_sends_no_web_magic_link(client, db, monkeypatch):
    """A challenge-verified login must finish in the app/tab, not via a web link."""
    _user(db, "+996555000107", "Нурсултан")
    db.add(
        models.TelegramBinding(
            phone="+996 555 000 107",
            phone_normalized="996555000107",
            chat_id=900000107,
        )
    )
    db.commit()

    sent: list[tuple[str, dict | None]] = []

    async def fake_send(chat_id, text, reply_markup=None):
        sent.append((text, reply_markup))
        return True

    async def fake_answer(callback_query_id, text=None):
        return True

    monkeypatch.setattr(auth, "send_telegram_message", fake_send)
    monkeypatch.setattr(auth, "answer_telegram_callback", fake_answer)

    created = client.post("/auth/telegram-challenge").json()
    start_resp = client.post(
        "/bot/webhook",
        json={
            "message": {
                "chat": {"id": 900000107},
                "from": {"id": 900000107, "first_name": "Нурсултан"},
                "text": f"/start auth_{created['challenge_id']}",
            }
        },
    )
    assert start_resp.status_code == 200
    confirm_resp = client.post(
        "/bot/webhook",
        json={
            "callback_query": {
                "id": "cb-confirm-2",
                "from": {"id": 900000107, "first_name": "Нурсултан"},
                "message": {"chat": {"id": 900000107, "type": "private"}},
                "data": f"auth_ok:{created['challenge_id']}",
            }
        },
    )
    assert confirm_resp.status_code == 200

    texts = [text for text, _markup in sent]
    assert any("Вход в Birge подтверждён" in text for text in texts)
    assert any("приложение или вкладку Birge" in text for text in texts)
    # Regression: the auth challenge used to also send a web magic link, which
    # opened a second session in the external browser instead of the app.
    assert not any("Вход в приложение Birge" in text for text in texts)
    assert not any(
        "?code=" in (button.get("url") or "")
        for _text, markup in sent
        for row in (markup or {}).get("inline_keyboard", [])
        for button in row
    )


def test_telegram_challenge_contact_sends_no_web_magic_link(client, db, monkeypatch):
    """The new-user contact path keeps polling the app instead of sending a link."""
    sent: list[tuple[str, dict | None]] = []

    async def fake_send(chat_id, text, reply_markup=None):
        sent.append((text, reply_markup))
        return True

    monkeypatch.setattr(auth, "send_telegram_message", fake_send)

    created = client.post("/auth/telegram-challenge").json()
    client.post(
        "/bot/webhook",
        json={
            "message": {
                "chat": {"id": 900000108},
                "from": {"id": 900000108, "first_name": "Асель"},
                "text": f"/start auth_{created['challenge_id']}",
            }
        },
    )
    contact_resp = client.post(
        "/bot/webhook",
        json={
            "message": {
                "chat": {"id": 900000108},
                "from": {"id": 900000108, "first_name": "Асель"},
                "contact": {"user_id": 900000108, "phone_number": "996555000108"},
            }
        },
    )
    assert contact_resp.status_code == 200

    texts = [text for text, _markup in sent]
    assert any("подтверждён" in text for text in texts)
    assert any("приложение или вкладку Birge" in text for text in texts)
    assert not any("Вход в приложение Birge" in text for text in texts)
    assert not any(
        "?code=" in (button.get("url") or "")
        for _text, markup in sent
        for row in (markup or {}).get("inline_keyboard", [])
        for button in row
    )


def test_batch_trip_request_statuses_returns_latest_and_validates_input(client, db):
    driver = _user(db, "+996555000105", "Водитель")
    passenger = _user(db, "+996555000106", "Пассажир")
    trip_one = _driver_trip(db, driver)
    trip_two = _driver_trip(db, driver)

    db.add(
        models.TripRequest(
            trip_id=trip_one.id,
            requester_id=passenger.id,
            driver_id=driver.id,
            status="declined",
        )
    )
    db.flush()
    db.add(
        models.TripRequest(
            trip_id=trip_one.id,
            requester_id=passenger.id,
            driver_id=driver.id,
            status="accepted",
        )
    )
    db.add(
        models.TripRequest(
            trip_id=trip_two.id,
            requester_id=passenger.id,
            driver_id=driver.id,
            status="pending",
        )
    )
    db.commit()

    resp = client.get(
        f"/trip-requests/statuses?trip_ids={trip_one.id},{trip_two.id}",
        headers=_headers(passenger),
    )
    assert resp.status_code == 200
    by_trip = {item["trip_id"]: item for item in resp.json()["items"]}
    assert by_trip[trip_one.id]["status"] == "accepted"
    assert by_trip[trip_two.id]["status"] == "pending"

    bad = client.get("/trip-requests/statuses?trip_ids=abc", headers=_headers(passenger))
    assert bad.status_code == 400


def test_native_webview_cors_and_body_refresh_flow(client, db):
    for origin in ("capacitor://localhost", "https://localhost"):
        preflight = client.options(
            "/auth/refresh",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type,x-csrf-token",
            },
        )
        assert preflight.status_code == 200
        assert preflight.headers.get("access-control-allow-origin") == origin

    user = _user(db, "+996555000109", "Mobile User")
    code = auth.issue_login_code(user, db)
    db.commit()

    # Native WebView origin receives refresh_token in payload as WKWebView fallback.
    exchange = client.post(
        "/auth/exchange-code",
        headers={"Origin": "capacitor://localhost"},
        json={"code": code},
    )
    assert exchange.status_code == 200
    exchange_body = exchange.json()
    assert exchange_body.get("refresh_token")

    # Simulate WKWebView blocking third-party cookies: clear all cookies before /auth/refresh.
    client.cookies.clear()

    # A normal web origin must NOT be able to refresh using only a JSON body without cookie+CSRF.
    web_attempt = client.post(
        "/auth/refresh",
        headers={"Origin": "https://birge-professional.vercel.app"},
        json={"refresh_token": exchange_body["refresh_token"]},
    )
    assert web_attempt.status_code == 401

    native_refresh = client.post(
        "/auth/refresh",
        headers={"Origin": "capacitor://localhost"},
        json={"refresh_token": exchange_body["refresh_token"]},
    )
    assert native_refresh.status_code == 200
    rotated_body = native_refresh.json()
    assert rotated_body.get("access_token")
    assert rotated_body.get("refresh_token")
    assert rotated_body["refresh_token"] != exchange_body["refresh_token"]

    # Consumed native refresh token must reject replay after grace window.
    _age_consumed_sessions(db, user)
    client.cookies.clear()
    replay = client.post(
        "/auth/refresh",
        headers={"Origin": "capacitor://localhost"},
        json={"refresh_token": exchange_body["refresh_token"]},
    )
    assert replay.status_code == 401


@contextlib.contextmanager
def _running_sse_server(monkeypatch, keepalive: float = 30.0):
    """Run the app in uvicorn so tests can hold real SSE connections open."""
    import socket
    import threading

    import uvicorn

    monkeypatch.setattr("routers.trip_requests.SSE_KEEPALIVE_SECONDS", keepalive)

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    config = uvicorn.Config(
        main.app,
        host="127.0.0.1",
        port=port,
        log_level="warning",
        lifespan="off",
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.time() + 10
        while not server.started and time.time() < deadline:
            time.sleep(0.05)
        assert server.started, "uvicorn did not start"
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def test_sse_stream_does_not_hold_database_connection(client, db, monkeypatch):
    """An open SSE stream must not pin a request-scoped DB session."""
    import httpx
    from fastapi.routing import APIRoute, iter_route_contexts

    for route_path in (
        "/trip-requests/events/{requester_id}",
        "/trip-requests/driver-events/{driver_id}",
    ):
        route = next(
            context.original_route
            for context in iter_route_contexts(main.app.routes)
            if isinstance(context.original_route, APIRoute)
            and context.original_route.path == route_path
        )
        dependency_calls = {dep.call for dep in route.dependant.dependencies}
        assert database.get_db not in dependency_calls

    user = _user(db, "+996555000072", "SSE без БД")
    _passenger_trip(db, user)
    ticket = auth.create_sse_ticket(
        user.id, "requester", user.id, user.token_version or 0
    )

    baseline = database.engine.pool.checkedout()
    with _running_sse_server(monkeypatch) as base_url:
        url = f"{base_url}/trip-requests/events/{user.id}?ticket={ticket}"
        with httpx.stream("GET", url, timeout=5.0) as response:
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("text/event-stream")
            # The auth session must be back in the pool before streaming; a
            # request-scoped Depends(get_db) kept it checked out instead.
            time.sleep(0.3)
            assert database.engine.pool.checkedout() == baseline


def test_sse_stream_limit_is_enforced_and_released(client, db, monkeypatch):
    """At most two streams per user; closing them frees the slots."""
    import httpx
    from realtime import sse_stream_limiter

    user = _user(db, "+996555000073", "SSE лимит")
    _passenger_trip(db, user)
    def _sse_url() -> str:
        ticket = auth.create_sse_ticket(
            user.id, "requester", user.id, user.token_version or 0
        )
        return f"{base_url}/trip-requests/events/{user.id}?ticket={ticket}"

    opened = []
    http_client = httpx.Client(timeout=5.0)
    try:
        with _running_sse_server(monkeypatch, keepalive=0.1) as base_url:
            first_url = _sse_url()
            for idx in range(2):
                stream = http_client.stream("GET", first_url if idx == 0 else _sse_url())
                response = stream.__enter__()
                opened.append(stream)
                assert response.status_code == 200

            # Replaying a consumed single-use SSE ticket must be rejected.
            replay = http_client.get(first_url)
            assert replay.status_code == 403

            assert sse_stream_limiter.active_count(user.id) == 2

            limited = http_client.get(_sse_url())
            assert limited.status_code == 429
            assert limited.headers["retry-after"] == "5"

            for stream in opened:
                stream.__exit__(None, None, None)
            opened.clear()

            deadline = time.time() + 5
            while (
                sse_stream_limiter.active_count(user.id)
                and time.time() < deadline
            ):
                time.sleep(0.05)
            assert sse_stream_limiter.active_count(user.id) == 0

            # A released slot must accept a fresh stream.
            stream = http_client.stream("GET", _sse_url())
            response = stream.__enter__()
            opened.append(stream)
            assert response.status_code == 200
    finally:
        for stream in opened:
            stream.__exit__(None, None, None)
        http_client.close()


def test_backup_password_setup_login_change_remove_and_export_privacy(client, db):
    user = _user(db, "+996555000081", "Пароль")
    headers = _headers(user)

    assert client.get("/users/me", headers=headers).json()["has_password"] is False

    weak = client.post(
        "/auth/password",
        json={"new_password": "onlyletters"},
        headers=headers,
    )
    assert weak.status_code == 400

    setup = client.post(
        "/auth/password",
        json={"new_password": "BirgePass123"},
        headers=headers,
    )
    assert setup.status_code == 200
    assert setup.json() == {"has_password": True}

    me = client.get("/users/me", headers=headers).json()
    assert me["has_password"] is True
    assert "password_hash" not in me

    exported = client.get("/users/me/export", headers=headers).json()
    assert "password_hash" not in exported["profile"]

    login_ok = client.post(
        "/auth/login-password",
        json={"phone": "0555000081", "password": "BirgePass123"},
    )
    assert login_ok.status_code == 200
    assert login_ok.json()["access_token"]
    assert login_ok.json()["user"]["has_password"] is True

    wrong_pwd = client.post(
        "/auth/login-password",
        json={"phone": "+996555000081", "password": "WrongPassword1"},
    )
    unknown_phone = client.post(
        "/auth/login-password",
        json={"phone": "+996555009999", "password": "WrongPassword1"},
    )
    assert wrong_pwd.status_code == 401
    assert unknown_phone.status_code == 401
    assert wrong_pwd.json()["detail"] == unknown_phone.json()["detail"]

    bad_change = client.post(
        "/auth/password",
        json={"current_password": "WrongPassword1", "new_password": "BirgePass2"},
        headers=headers,
    )
    assert bad_change.status_code == 400
    assert bad_change.json()["detail"] == "Неверный текущий пароль"
    assert client.get("/users/me", headers=headers).status_code == 200

    good_change = client.post(
        "/auth/password",
        json={"current_password": "BirgePass123", "new_password": "BirgePass2"},
        headers=headers,
    )
    assert good_change.status_code == 200

    assert client.post(
        "/auth/login-password",
        json={"phone": "+996555000081", "password": "BirgePass123"},
    ).status_code == 401
    assert client.post(
        "/auth/login-password",
        json={"phone": "+996555000081", "password": "BirgePass2"},
    ).status_code == 200

    bad_remove = client.post(
        "/auth/password/remove",
        json={"current_password": "WrongPassword1"},
        headers=headers,
    )
    assert bad_remove.status_code == 400
    assert bad_remove.json()["detail"] == "Неверный текущий пароль"
    assert client.get("/users/me", headers=headers).status_code == 200

    removed = client.post(
        "/auth/password/remove",
        json={"current_password": "BirgePass2"},
        headers=headers,
    )
    assert removed.status_code == 200
    assert removed.json() == {"has_password": False}
    assert client.post(
        "/auth/login-password",
        json={"phone": "+996555000081", "password": "BirgePass2"},
    ).status_code == 401


def test_unverified_user_cannot_enable_backup_password(client, db):
    user = models.User(name="Без верификации", phone="+996555000082", is_verified=False)
    db.add(user)
    db.commit()
    db.refresh(user)

    res = client.post(
        "/auth/password",
        json={"new_password": "BirgePass123"},
        headers=_headers(user),
    )
    assert res.status_code == 403


def test_suspended_user_rejected_across_auth_sse_ws_and_password_login(client, db):
    user = _user(db, "+996555000083", "Заблокирован")
    user.password_hash = auth.hash_password("BirgePass123")
    trip = _passenger_trip(db, user)
    sse_ticket = auth.create_sse_ticket(user.id, "requester", user.id, user.token_version or 0)
    ws_ticket = auth.create_ws_ticket(user.id, trip.id, user.token_version or 0)
    refresh = auth.issue_refresh_token(user, db)
    assert auth.save_sms_code("+996555000083", "111222", db)[0] is True

    user.is_blocked = True
    db.commit()

    assert client.post(
        "/auth/login-password",
        json={"phone": "+996555000083", "password": "BirgePass123"},
    ).status_code == 403
    assert client.post(
        "/auth/verify-code",
        json={"phone": "+996555000083", "code": "111222"},
    ).status_code == 403
    assert _refresh(client, refresh).status_code == 403
    assert client.get(
        f"/trip-requests/events/{user.id}?ticket={sse_ticket}"
    ).status_code == 403
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/ws/chat/{trip.id}/{user.id}?ticket={ws_ticket}"):
            pass


def test_delivery_provider_webhook_fallback_respects_budget_caps(client, db, monkeypatch):
    import asyncio
    import auth_delivery

    calls = []

    class FakeResponse:
        status_code = 200

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, json=None, headers=None):
            calls.append((url, json, headers))
            return FakeResponse()

    monkeypatch.setattr(auth_delivery.httpx, "AsyncClient", FakeClient)

    provider = auth_delivery.WebhookFallbackDeliveryProvider(
        webhook_url="https://sms.example.test/send",
        webhook_token="secret-tok",
        daily_phone_cap=2,
        daily_global_cap=5,
    )

    assert asyncio.run(provider.send_code("+996555000084", "996555000084", "123456", db)) is True
    assert asyncio.run(provider.send_code("+996555000084", "996555000084", "234567", db)) is True
    assert asyncio.run(provider.send_code("+996555000084", "996555000084", "345678", db)) is False
    assert len(calls) == 2
    assert calls[0][2]["Authorization"] == "Bearer secret-tok"
    limiter = get_rate_limiter()
    today = auth_delivery.get_bishkek_today_str()
    assert len(limiter._memory[f"otp:fallback:phone:{today}:996555000084"]) == 2
    assert len(limiter._memory[f"otp:fallback:global:{today}"]) == 2


def test_delivery_provider_phone_cap_rejection_does_not_spend_global_budget(
    client, db, monkeypatch
):
    import auth_delivery

    calls = []

    class FakeResponse:
        status_code = 200

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, json=None, headers=None):
            calls.append((url, json, headers))
            return FakeResponse()

    monkeypatch.setattr(auth_delivery.httpx, "AsyncClient", FakeClient)
    provider = auth_delivery.WebhookFallbackDeliveryProvider(
        webhook_url="https://sms.example.test/send",
        daily_phone_cap=1,
        daily_global_cap=5,
    )

    assert asyncio.run(provider.send_code("+996555000085", "996555000085", "111111", db)) is True
    assert asyncio.run(provider.send_code("+996555000085", "996555000085", "222222", db)) is False

    limiter = get_rate_limiter()
    today = auth_delivery.get_bishkek_today_str()
    assert len(limiter._memory[f"otp:fallback:phone:{today}:996555000085"]) == 1
    assert len(limiter._memory[f"otp:fallback:global:{today}"]) == 1
    assert len(calls) == 1


def test_delivery_provider_global_cap_rejection_does_not_spend_phone_budget(
    client, db, monkeypatch
):
    import auth_delivery

    calls = []

    class FakeResponse:
        status_code = 200

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, json=None, headers=None):
            calls.append((url, json, headers))
            return FakeResponse()

    monkeypatch.setattr(auth_delivery.httpx, "AsyncClient", FakeClient)
    provider = auth_delivery.WebhookFallbackDeliveryProvider(
        webhook_url="https://sms.example.test/send",
        daily_phone_cap=5,
        daily_global_cap=1,
    )

    assert asyncio.run(provider.send_code("+996555000087", "996555000087", "333333", db)) is True
    assert asyncio.run(provider.send_code("+996555000087", "996555000087", "444444", db)) is False
    assert asyncio.run(provider.send_code("+996555000088", "996555000088", "555555", db)) is False

    limiter = get_rate_limiter()
    today = auth_delivery.get_bishkek_today_str()
    assert len(limiter._memory[f"otp:fallback:phone:{today}:996555000087"]) == 1
    assert f"otp:fallback:phone:{today}:996555000088" not in limiter._memory
    assert len(limiter._memory[f"otp:fallback:global:{today}"]) == 1
    assert len(calls) == 1


def test_admin_block_cancels_open_trips_releases_seats_and_hides_matches(client, db, monkeypatch):
    import dependencies

    admin = _user(db, "+996555000090", "Админ")
    driver = _user(db, "+996555000091", "Водитель")
    bad_passenger = _user(db, "+996555000092", "Нарушитель")
    searcher = _user(db, "+996555000093", "Поиск")
    monkeypatch.setattr(dependencies, "_ADMIN_PHONES", {"996555000090"})

    driver_trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="08:30",
        date=main.get_bishkek_today_str(),
        status="matched",
        seats=1,
        seats_taken=1,
    )
    own_trip = models.Trip(
        user_id=bad_passenger.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="09:00",
        date=main.get_bishkek_today_str(),
        status="active",
        seats=2,
        seats_taken=0,
    )
    db.add_all([driver_trip, own_trip])
    db.commit()
    db.refresh(driver_trip)
    db.refresh(own_trip)

    req = models.TripRequest(
        trip_id=driver_trip.id,
        requester_id=bad_passenger.id,
        driver_id=driver.id,
        status="accepted",
    )
    report = models.AbuseReport(
        reporter_id=driver.id,
        target_user_id=bad_passenger.id,
        trip_id=driver_trip.id,
        reason="spam",
        status="open",
    )
    db.add_all([req, report])
    db.commit()
    db.refresh(report)

    res = client.patch(
        f"/admin/reports/{report.id}",
        json={"status": "resolved", "block_target": True},
        headers=_headers(admin),
    )
    assert res.status_code == 200
    assert res.json()["target_is_blocked"] is True

    db.refresh(driver_trip)
    db.refresh(own_trip)
    db.refresh(req)
    assert own_trip.status == "cancelled"
    assert req.status == "cancelled"
    assert driver_trip.seats_taken == 0
    assert driver_trip.status == "active"

    matches = client.get(
        "/trips/matches",
        params={
            "role": "passenger",
            "origin": "Ала-Арча",
            "destination": "ЦУМ",
            "time": "09:00",
        },
        headers=_headers(searcher),
    )
    assert matches.status_code == 200
    assert all(m["id"] != own_trip.id for m in matches.json())


def test_reminder_claim_is_atomic_across_collects(client, db):
    from datetime import timedelta
    from time_utils import get_bishkek_now
    import trip_maintenance

    driver = _user(db, "+996555000094", "Напоминание")
    in_one_hour = get_bishkek_now() + timedelta(minutes=60)
    trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time=in_one_hour.strftime("%H:%M"),
        date=in_one_hour.date().isoformat(),
        status="scheduled",
        seats=3,
        seats_taken=0,
        reminder_sent=False,
    )
    db.add(trip)
    db.commit()
    db.refresh(trip)

    first = trip_maintenance._collect_due_reminders()
    second = trip_maintenance._collect_due_reminders()
    assert [tid for tid, _, _ in first] == [trip.id]
    assert second == []


def test_reminder_claim_releases_for_retry_after_delivery_failure(client, db):
    from datetime import timedelta
    from time_utils import get_bishkek_now
    import trip_maintenance

    driver = _user(db, "+996555000097", "Повтор напоминания")
    in_one_hour = get_bishkek_now() + timedelta(minutes=60)
    trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time=in_one_hour.strftime("%H:%M"),
        date=in_one_hour.date().isoformat(),
        status="scheduled",
        seats=3,
        seats_taken=0,
        reminder_sent=False,
    )
    db.add(trip)
    db.commit()
    db.refresh(trip)

    first = trip_maintenance._collect_due_reminders()
    trip_id, claimed_at, _ = first[0]
    assert trip_id == trip.id
    assert trip.reminder_sent is False

    assert trip_maintenance._settle_reminder_claim(
        trip_id, claimed_at, delivered=False
    ) is True
    db.expire_all()
    assert db.get(models.Trip, trip.id).reminder_sent is False

    second = trip_maintenance._collect_due_reminders()
    assert [tid for tid, _, _ in second] == [trip.id]
    retry_id, retry_claim, _ = second[0]
    assert trip_maintenance._settle_reminder_claim(
        retry_id, retry_claim, delivered=True
    ) is True
    db.expire_all()
    assert db.get(models.Trip, trip.id).reminder_sent is True
    assert trip_maintenance._collect_due_reminders() == []


def test_reminder_retry_notifies_only_recipients_who_failed(client, db, monkeypatch):
    from datetime import timedelta
    from time_utils import get_bishkek_now
    import trip_maintenance

    driver = _user(db, "+996555000109", "Водитель частичного сбоя")
    passenger = _user(db, "+996555000110", "Пассажир частичного сбоя")
    for user, chat_id in ((driver, 900000109), (passenger, 900000110)):
        digits = "".join(ch for ch in user.phone if ch.isdigit())
        db.add(
            models.TelegramBinding(
                phone=user.phone,
                phone_normalized=digits,
                chat_id=chat_id,
            )
        )
    in_one_hour = get_bishkek_now() + timedelta(minutes=60)
    trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time=in_one_hour.strftime("%H:%M"),
        date=in_one_hour.date().isoformat(),
        status="scheduled",
        seats=3,
        seats_taken=1,
        reminder_sent=False,
    )
    db.add(trip)
    db.commit()
    db.refresh(trip)
    db.add(
        models.TripRequest(
            trip_id=trip.id,
            requester_id=passenger.id,
            driver_id=driver.id,
            status="accepted",
        )
    )
    db.commit()

    first = trip_maintenance._collect_due_reminders()
    trip_id, claimed_at, messages = first[0]
    assert [recipient for *_, recipient in messages] == [
        f"driver:{driver.id}",
        f"passenger:{passenger.id}",
    ]

    # The driver was notified, the passenger failed. Releasing the claim for a
    # retry must not forget which recipient already received the reminder.
    failing_chat_ids = {900000110}
    sent_chat_ids: list[int] = []

    async def fake_send(chat_id, text, reply_markup=None):
        sent_chat_ids.append(chat_id)
        return chat_id not in failing_chat_ids

    monkeypatch.setattr(auth, "send_telegram_message", fake_send)
    assert (
        asyncio.run(
            trip_maintenance._deliver_reminder_messages(trip_id, claimed_at, messages)
        )
        is False
    )
    assert sent_chat_ids == [900000109, 900000110]
    assert trip_maintenance._settle_reminder_claim(
        trip_id, claimed_at, delivered=False
    ) is True

    retry = trip_maintenance._collect_due_reminders()
    assert [tid for tid, _, _ in retry] == [trip.id]
    retry_id, retry_claim, retry_messages = retry[0]
    assert [recipient for *_, recipient in retry_messages] == [
        f"passenger:{passenger.id}"
    ]

    failing_chat_ids.clear()
    sent_chat_ids.clear()
    assert (
        asyncio.run(
            trip_maintenance._deliver_reminder_messages(
                retry_id, retry_claim, retry_messages
            )
        )
        is True
    )
    assert sent_chat_ids == [900000110]
    assert trip_maintenance._settle_reminder_claim(
        retry_id, retry_claim, delivered=True
    ) is True
    db.expire_all()
    saved = db.get(models.Trip, trip.id)
    assert saved.reminder_sent is True
    assert saved.reminder_delivered_to is None
    assert trip_maintenance._collect_due_reminders() == []


def test_reminder_sender_stops_when_claim_is_lost(client, db, monkeypatch):
    from datetime import timedelta
    from time_utils import get_bishkek_now
    import trip_maintenance

    driver = _user(db, "+996555000111", "Потеря claim")
    passenger = _user(db, "+996555000112", "Второй получатель")
    for user, chat_id in ((driver, 900000111), (passenger, 900000112)):
        digits = "".join(ch for ch in user.phone if ch.isdigit())
        db.add(
            models.TelegramBinding(
                phone=user.phone,
                phone_normalized=digits,
                chat_id=chat_id,
            )
        )
    in_one_hour = get_bishkek_now() + timedelta(minutes=60)
    trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time=in_one_hour.strftime("%H:%M"),
        date=in_one_hour.date().isoformat(),
        status="scheduled",
        seats=3,
        seats_taken=1,
        reminder_sent=False,
    )
    db.add(trip)
    db.commit()
    db.refresh(trip)
    db.add(
        models.TripRequest(
            trip_id=trip.id,
            requester_id=passenger.id,
            driver_id=driver.id,
            status="accepted",
        )
    )
    db.commit()

    trip_id, claimed_at, messages = trip_maintenance._collect_due_reminders()[0]
    assert len(messages) == 2

    # Another worker reclaimed the trip after the TTL; our token is stale.
    db.query(models.Trip).filter(models.Trip.id == trip_id).update(
        {models.Trip.reminder_claimed_at: claimed_at + timedelta(seconds=1)},
        synchronize_session=False,
    )
    db.commit()

    sent_chat_ids: list[int] = []

    async def fake_send(chat_id, text, reply_markup=None):
        sent_chat_ids.append(chat_id)
        return True

    monkeypatch.setattr(auth, "send_telegram_message", fake_send)
    delivered = asyncio.run(
        trip_maintenance._deliver_reminder_messages(trip_id, claimed_at, messages)
    )
    assert delivered is False
    # The first message went out, but recording it failed, so the sender stops
    # instead of duplicating recipients owned by the new worker.
    assert sent_chat_ids == [900000111]


def test_passenger_reminder_uses_passenger_role(client, db):
    from datetime import timedelta
    from time_utils import get_bishkek_now
    import trip_maintenance

    passenger = _user(db, "+996555000115", "Пассажир напоминания")
    digits = "".join(ch for ch in passenger.phone if ch.isdigit())
    db.add(
        models.TelegramBinding(
            phone=passenger.phone,
            phone_normalized=digits,
            chat_id=900000115,
        )
    )
    in_one_hour = get_bishkek_now() + timedelta(minutes=60)
    trip = models.Trip(
        user_id=passenger.id,
        role="passenger",
        origin="Ала-Арча",
        destination="ЦУМ",
        time=in_one_hour.strftime("%H:%M"),
        date=in_one_hour.date().isoformat(),
        status="scheduled",
        seats=1,
        seats_taken=0,
        reminder_sent=False,
    )
    db.add(trip)
    db.commit()
    db.refresh(trip)

    due = trip_maintenance._collect_due_reminders()
    assert [tid for tid, _, _ in due] == [trip.id]
    _, _, messages = due[0]
    assert len(messages) == 1
    assert "Роль: *Пассажир*" in messages[0][1]
    assert "Водитель" not in messages[0][1]


def test_data_retention_deletes_old_chat_and_clears_geodata(client, db, monkeypatch):
    from datetime import timedelta
    from time_utils import get_bishkek_now
    import trip_maintenance

    monkeypatch.setenv("RETENTION_ENABLED", "true")
    monkeypatch.setenv("RETENTION_REVIEW_DAYS", "30")
    driver = _user(db, "+996555000113", "Retention")
    today = get_bishkek_now().date()
    old_date = (today - timedelta(days=120)).isoformat()
    old_completed = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="09:00",
        date=old_date,
        status="completed",
        seats=3,
        seats_taken=1,
        origin_lat=42.1,
        origin_lng=74.1,
        dest_lat=42.2,
        dest_lng=74.2,
    )
    recent_completed = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="09:00",
        date=today.isoformat(),
        status="completed",
        seats=3,
        seats_taken=1,
        origin_lat=42.1,
        origin_lng=74.1,
        dest_lat=42.2,
        dest_lng=74.2,
    )
    old_active = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="09:00",
        date=old_date,
        status="active",
        seats=3,
        seats_taken=0,
        origin_lat=42.1,
        origin_lng=74.1,
        dest_lat=42.2,
        dest_lng=74.2,
    )
    old_undated = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="09:00",
        date=None,
        status="cancelled",
        seats=3,
        seats_taken=0,
        origin_lat=42.3,
        origin_lng=74.3,
        created_at=datetime.now(timezone.utc).replace(tzinfo=None)
        - timedelta(days=200),
    )
    db.add_all([old_completed, recent_completed, old_active, old_undated])
    db.commit()
    for trip in (old_completed, recent_completed, old_active, old_undated):
        db.add(
            models.ChatMessage(
                trip_id=trip.id,
                sender_id=driver.id,
                text=f"msg-{trip.id}",
                timestamp="09:00",
            )
        )
    db.commit()

    author = _user(db, "+996555000117", "Автор отзывов")
    for trip, rating in (
        (old_completed, 1),
        (recent_completed, 5),
        (old_active, 4),
        (old_undated, 3),
    ):
        db.add(
            models.Review(
                user_id=driver.id,
                author_id=author.id,
                author_name=author.name,
                trip_id=trip.id,
                text=f"review-{trip.id}",
                rating=rating,
            )
        )
    db.commit()
    driver.trust_rating = 1.0
    db.commit()

    stats = trip_maintenance.apply_data_retention(db)
    assert stats == {
        "deleted_chat_messages": 2,
        "cleared_trip_locations": 2,
        "deleted_reviews": 2,
        "cleared_account_photos": 0,
        "deleted_funnel_events": 0,
        "deleted_audit_logs": 0,
    }

    db.expire_all()
    old = db.get(models.Trip, old_completed.id)
    assert old.origin_lat is None and old.origin_lng is None
    assert old.dest_lat is None and old.dest_lng is None
    assert db.query(models.ChatMessage).filter_by(trip_id=old.id).count() == 0

    undated = db.get(models.Trip, old_undated.id)
    assert undated.origin_lat is None and undated.origin_lng is None
    assert db.query(models.ChatMessage).filter_by(trip_id=undated.id).count() == 0

    recent = db.get(models.Trip, recent_completed.id)
    assert recent.origin_lat == pytest.approx(42.1)
    assert db.query(models.ChatMessage).filter_by(trip_id=recent.id).count() == 1

    active = db.get(models.Trip, old_active.id)
    assert active.origin_lat == pytest.approx(42.1)
    assert db.query(models.ChatMessage).filter_by(trip_id=active.id).count() == 1

    assert db.get(models.User, driver.id).trust_rating == pytest.approx(4.5)
    assert db.query(models.Review).filter_by(trip_id=old_completed.id).count() == 0
    assert db.query(models.Review).filter_by(trip_id=old_undated.id).count() == 0
    assert db.query(models.Review).filter_by(trip_id=recent_completed.id).count() == 1
    assert db.query(models.Review).filter_by(trip_id=old_active.id).count() == 1


def test_data_retention_uses_configured_windows(client, db, monkeypatch):
    from datetime import timedelta
    from time_utils import get_bishkek_now
    import trip_maintenance

    monkeypatch.setenv("RETENTION_ENABLED", "true")
    monkeypatch.setenv("RETENTION_CHAT_DAYS", "1")
    monkeypatch.setenv("RETENTION_GEODATA_DAYS", "1")
    monkeypatch.setenv("RETENTION_REVIEW_DAYS", "1")
    driver = _user(db, "+996555000114", "Retention окно")
    old_date = (get_bishkek_now().date() - timedelta(days=10)).isoformat()
    trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="09:00",
        date=old_date,
        status="completed",
        seats=3,
        seats_taken=1,
        origin_lat=42.1,
        origin_lng=74.1,
    )
    db.add(trip)
    db.commit()
    db.add(
        models.ChatMessage(
            trip_id=trip.id,
            sender_id=driver.id,
            text="старое сообщение",
            timestamp="09:00",
        )
    )
    author = _user(db, "+996555000119", "Автор окна")
    db.add(
        models.Review(
            user_id=driver.id,
            author_id=author.id,
            author_name=author.name,
            trip_id=trip.id,
            text="старый отзыв",
            rating=2,
        )
    )
    db.commit()
    driver.trust_rating = 2.0
    db.commit()

    stats = trip_maintenance.apply_data_retention(db)
    assert stats == {
        "deleted_chat_messages": 1,
        "cleared_trip_locations": 1,
        "deleted_reviews": 1,
        "cleared_account_photos": 0,
        "deleted_funnel_events": 0,
        "deleted_audit_logs": 0,
    }
    assert db.get(models.User, driver.id).trust_rating == pytest.approx(5.0)


def test_data_retention_clears_passenger_cancelled_and_legacy_reviews(client, db, monkeypatch):
    from time_utils import get_bishkek_now
    import trip_maintenance

    monkeypatch.setenv("RETENTION_ENABLED", "true")
    monkeypatch.setenv("RETENTION_REVIEW_DAYS", "30")
    driver = _user(db, "+996555000131", "Retention passenger cancelled")
    old_author = _user(db, "+996555000132", "Автор старой поездки")
    recent_author = _user(db, "+996555000133", "Автор свежей поездки")
    legacy_author = _user(db, "+996555000134", "Автор legacy-отзыва")
    today = get_bishkek_now().date()
    old_date = (today - timedelta(days=120)).isoformat()
    old_trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="09:00",
        date=old_date,
        status="passenger_cancelled",
        seats=3,
        seats_taken=1,
        origin_lat=42.1,
        origin_lng=74.1,
        dest_lat=42.2,
        dest_lng=74.2,
    )
    recent_trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="09:00",
        date=today.isoformat(),
        status="passenger_cancelled",
        seats=3,
        seats_taken=1,
        origin_lat=42.1,
        origin_lng=74.1,
        dest_lat=42.2,
        dest_lng=74.2,
    )
    db.add_all([old_trip, recent_trip])
    db.commit()
    db.add_all([
        models.ChatMessage(
            trip_id=old_trip.id,
            sender_id=driver.id,
            text="old passenger cancelled chat",
            timestamp="09:00",
        ),
        models.ChatMessage(
            trip_id=recent_trip.id,
            sender_id=driver.id,
            text="recent passenger cancelled chat",
            timestamp="09:00",
        ),
        models.Review(
            user_id=driver.id,
            author_id=old_author.id,
            author_name=old_author.name,
            trip_id=old_trip.id,
            text="old passenger cancelled review",
            rating=2,
        ),
        models.Review(
            user_id=driver.id,
            author_id=recent_author.id,
            author_name=recent_author.name,
            trip_id=recent_trip.id,
            text="recent passenger cancelled review",
            rating=5,
        ),
        models.Review(
            user_id=driver.id,
            author_id=legacy_author.id,
            author_name=legacy_author.name,
            trip_id=None,
            text="legacy review without trip",
            rating=1,
        ),
        models.Review(
            user_id=None,
            author_id=legacy_author.id,
            author_name=legacy_author.name,
            trip_id=None,
            text="orphaned legacy review",
            rating=4,
        ),
    ])
    driver.trust_rating = 1.0
    db.commit()

    stats = trip_maintenance.apply_data_retention(db)
    assert stats == {
        "deleted_chat_messages": 1,
        "cleared_trip_locations": 1,
        "deleted_reviews": 3,
        "cleared_account_photos": 0,
        "deleted_funnel_events": 0,
        "deleted_audit_logs": 0,
    }

    db.expire_all()
    old = db.get(models.Trip, old_trip.id)
    assert old.origin_lat is None and old.origin_lng is None
    assert old.dest_lat is None and old.dest_lng is None
    assert db.query(models.ChatMessage).filter_by(trip_id=old_trip.id).count() == 0
    assert db.query(models.Review).filter_by(trip_id=old_trip.id).count() == 0
    assert db.query(models.Review).filter(models.Review.trip_id.is_(None)).count() == 0

    recent = db.get(models.Trip, recent_trip.id)
    assert recent.origin_lat == pytest.approx(42.1)
    assert recent.dest_lat == pytest.approx(42.2)
    assert db.query(models.ChatMessage).filter_by(trip_id=recent_trip.id).count() == 1
    assert db.query(models.Review).filter_by(trip_id=recent_trip.id).count() == 1
    assert db.get(models.User, driver.id).trust_rating == pytest.approx(5.0)


def test_data_retention_is_opt_in_by_default(client, db, monkeypatch):
    from datetime import timedelta
    from time_utils import get_bishkek_now
    import trip_maintenance

    monkeypatch.delenv("RETENTION_ENABLED", raising=False)
    driver = _user(db, "+996555000116", "Retention opt-in")
    old_date = (get_bishkek_now().date() - timedelta(days=120)).isoformat()
    trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="09:00",
        date=old_date,
        status="completed",
        seats=3,
        seats_taken=1,
        origin_lat=42.1,
        origin_lng=74.1,
        dest_lat=42.2,
        dest_lng=74.2,
    )
    db.add(trip)
    db.commit()
    db.add(
        models.ChatMessage(
            trip_id=trip.id,
            sender_id=driver.id,
            text="старое сообщение",
            timestamp="09:00",
        )
    )
    author = _user(db, "+996555000120", "Автор opt-in")
    db.add(
        models.Review(
            user_id=driver.id,
            author_id=author.id,
            author_name=author.name,
            trip_id=trip.id,
            text="старый отзыв",
            rating=1,
        )
    )
    legacy_author = _user(db, "+996555000129", "Автор legacy opt-in")
    db.add(
        models.Review(
            user_id=driver.id,
            author_id=legacy_author.id,
            author_name=legacy_author.name,
            trip_id=None,
            text="legacy без поездки",
            rating=3,
        )
    )
    deleted = models.User(
        name="Удалённый пользователь",
        phone="deleted_903_abc",
        photo="https://i.ibb.co/demo/deleted.jpg",
        car_photo="https://i.ibb.co/demo/deleted-car.jpg",
    )
    db.add(deleted)
    db.commit()

    assert trip_maintenance.apply_data_retention(db) == {
        "deleted_chat_messages": 0,
        "cleared_trip_locations": 0,
        "deleted_reviews": 0,
        "cleared_account_photos": 0,
        "deleted_funnel_events": 0,
        "deleted_audit_logs": 0,
    }
    # An explicit false (the RUNBOOK default) must be just as inert as unset.
    monkeypatch.setenv("RETENTION_ENABLED", "false")
    assert trip_maintenance.apply_data_retention(db) == {
        "deleted_chat_messages": 0,
        "cleared_trip_locations": 0,
        "deleted_reviews": 0,
        "cleared_account_photos": 0,
        "deleted_funnel_events": 0,
        "deleted_audit_logs": 0,
    }
    db.expire_all()
    saved = db.get(models.Trip, trip.id)
    assert saved.origin_lat == pytest.approx(42.1)
    assert saved.dest_lat == pytest.approx(42.2)
    assert db.query(models.ChatMessage).filter_by(trip_id=trip.id).count() == 1
    assert db.query(models.Review).filter_by(trip_id=trip.id).count() == 1
    assert db.query(models.Review).filter(models.Review.trip_id.is_(None)).count() == 1
    saved_deleted = db.get(models.User, deleted.id)
    assert saved_deleted.photo == "https://i.ibb.co/demo/deleted.jpg"
    assert saved_deleted.car_photo == "https://i.ibb.co/demo/deleted-car.jpg"


def test_data_retention_clears_external_photos_of_deleted_accounts(
    client, db, monkeypatch
):
    import trip_maintenance

    monkeypatch.setenv("RETENTION_ENABLED", "true")
    active = _user(db, "+996555000121", "Активный профиль")
    active.photo = "https://i.ibb.co/demo/active.jpg"
    active.car_photo = "https://i.ibb.co/demo/active-car.jpg"
    deleted = models.User(
        name="Удалённый пользователь",
        phone="deleted_904_abc",
        photo="https://i.ibb.co/demo/deleted.jpg",
        car_photo="https://i.ibb.co/demo/deleted-car.jpg",
    )
    db.add(deleted)
    db.commit()

    stats = trip_maintenance.apply_data_retention(db)
    assert stats == {
        "deleted_chat_messages": 0,
        "cleared_trip_locations": 0,
        "deleted_reviews": 0,
        "cleared_account_photos": 1,
        "deleted_funnel_events": 0,
        "deleted_audit_logs": 0,
    }

    db.expire_all()
    saved_active = db.get(models.User, active.id)
    assert saved_active.photo == "https://i.ibb.co/demo/active.jpg"
    assert saved_active.car_photo == "https://i.ibb.co/demo/active-car.jpg"
    saved_deleted = db.get(models.User, deleted.id)
    assert saved_deleted.photo is None
    assert saved_deleted.car_photo is None


def test_reminder_claim_expires_after_ttl(client, db):
    from datetime import timedelta, timezone
    from time_utils import get_bishkek_now
    import trip_maintenance

    driver = _user(db, "+996555000098", "Истёкший claim")
    in_one_hour = get_bishkek_now() + timedelta(minutes=60)
    trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time=in_one_hour.strftime("%H:%M"),
        date=in_one_hour.date().isoformat(),
        status="scheduled",
        seats=3,
        seats_taken=0,
        reminder_sent=False,
        reminder_claimed_at=(
            datetime.now(timezone.utc).replace(tzinfo=None)
            - trip_maintenance.REMINDER_CLAIM_TTL
            - timedelta(seconds=1)
        ),
    )
    db.add(trip)
    db.commit()
    db.refresh(trip)

    reclaimed = trip_maintenance._collect_due_reminders()
    assert [tid for tid, _, _ in reclaimed] == [trip.id]


def test_cleanup_lease_fails_closed_when_redis_errors(monkeypatch):
    import realtime
    import trip_maintenance

    class FailingRedis:
        def set(self, *args, **kwargs):
            raise ConnectionError("redis unavailable")

    monkeypatch.setattr(realtime, "_publish_client", FailingRedis())
    assert trip_maintenance._try_acquire_cleanup_lease() is False


def test_cleanup_lease_skips_when_another_worker_holds_it(monkeypatch):
    import realtime
    import trip_maintenance

    class HeldRedis:
        def set(self, *args, **kwargs):
            return None

    monkeypatch.setattr(realtime, "_publish_client", HeldRedis())
    assert trip_maintenance._try_acquire_cleanup_lease() is False


def test_find_matches_prioritizes_earlier_dates_over_later_future_trips(client, db):
    from datetime import datetime, timedelta

    driver = _user(db, "+996555000095", "Ранний")
    searcher = _user(db, "+996555000096", "Ищущий")
    today = main.get_bishkek_today_str()
    next_week = (datetime.strptime(today, "%Y-%m-%d").date() + timedelta(days=7)).isoformat()

    early_trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="09:00",
        date=today,
        status="active",
        seats=3,
        seats_taken=0,
    )
    later_trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="09:00",
        date=next_week,
        status="scheduled",
        seats=3,
        seats_taken=0,
    )
    db.add_all([early_trip, later_trip])
    db.commit()

    res = client.get(
        "/trips/matches",
        params={"role": "passenger", "origin": "Ала-Арча", "destination": "ЦУМ", "time": "09:00"},
        headers=_headers(searcher),
    )
    assert res.status_code == 200
    returned_ids = [item["id"] for item in res.json()]
    assert early_trip.id in returned_ids
    assert returned_ids[0] == early_trip.id
