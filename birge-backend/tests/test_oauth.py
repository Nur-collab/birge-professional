"""OAuth login, linking and unlink tests.

The provider signature check is stubbed: these tests cover identity resolution,
account linking, session issuance and the disabled/invalid/blocked paths, not
Google's JWKS. One test asserts that the real verification helper runs in a
worker thread, so a slow JWKS fetch cannot block the asyncio loop.
"""
import datetime as dt
import threading

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

import auth
import auth_oauth
import database
import main
import models
from rate_limit import get_rate_limiter

ID_TOKEN = "x" * 40


@pytest.fixture()
def client():
    database.Base.metadata.drop_all(bind=database.engine)
    database.Base.metadata.create_all(bind=database.engine)
    get_rate_limiter().reset_memory()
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


def _stub_identity(
    monkeypatch,
    provider="google",
    subject="google-sub-1",
    name="Айбек",
    email="user@example.com",
    email_verified=True,
):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-google-client")
    monkeypatch.setenv("APPLE_CLIENT_ID", "test-apple-client")

    def _verify(p, token):
        return {
            "provider": p,
            "subject": subject if p == provider else f"{p}-other",
            "name": name,
            "email": email,
            "email_verified": email_verified,
        }

    monkeypatch.setattr(auth_oauth, "verify_provider_token", _verify)


def _auth_headers(user):
    return {"Authorization": f"Bearer {auth.create_access_token({'sub': str(user.id)})}"}


def _make_phone_user(db, phone="+996700000001", name="Айбек", email=None):
    user = models.User(name=name, phone=phone, email=email)
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def test_google_login_creates_account_and_identity(client, db, monkeypatch):
    _stub_identity(monkeypatch)

    response = client.post("/auth/oauth/google", json={"id_token": ID_TOKEN})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["access_token"]
    assert body["csrf_token"]
    assert body["user"]["name"] == "Айбек"
    assert body["user"]["phone"] is None

    user = db.query(models.User).filter(models.User.id == body["user_id"]).one()
    assert user.email == "user@example.com"
    identity = db.query(models.OAuthIdentity).filter(models.OAuthIdentity.user_id == user.id).one()
    assert identity.provider == "google"
    assert identity.subject == "google-sub-1"


def test_second_login_reuses_the_same_account(client, db, monkeypatch):
    _stub_identity(monkeypatch)

    first = client.post("/auth/oauth/google", json={"id_token": ID_TOKEN})
    second = client.post("/auth/oauth/google", json={"id_token": "y" * 40})

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["user_id"] == second.json()["user_id"]
    assert db.query(models.User).count() == 1
    assert db.query(models.OAuthIdentity).count() == 1


def test_apple_login_uses_its_own_identity(client, db, monkeypatch):
    _stub_identity(monkeypatch, provider="apple", subject="apple-sub-1", name="Айгерим")

    response = client.post("/auth/oauth/apple", json={"id_token": ID_TOKEN})

    assert response.status_code == 200, response.text
    identity = db.query(models.OAuthIdentity).filter(
        models.OAuthIdentity.provider == "apple"
    ).one()
    assert identity.subject == "apple-sub-1"


def test_verified_email_links_existing_account_instead_of_duplicating(client, db, monkeypatch):
    _stub_identity(monkeypatch)
    existing = _make_phone_user(db, email="user@example.com")

    response = client.post("/auth/oauth/google", json={"id_token": ID_TOKEN})

    assert response.status_code == 200, response.text
    assert response.json()["user_id"] == existing.id
    assert db.query(models.User).count() == 1
    db.refresh(existing)
    identity = db.query(models.OAuthIdentity).filter(
        models.OAuthIdentity.user_id == existing.id
    ).one()
    assert identity.provider == "google"


def test_unverified_email_never_links_an_existing_account(client, db, monkeypatch):
    _stub_identity(monkeypatch, email_verified=False)
    existing = _make_phone_user(db, email="user@example.com")

    response = client.post("/auth/oauth/google", json={"id_token": ID_TOKEN})

    assert response.status_code == 200, response.text
    assert response.json()["user_id"] != existing.id
    assert db.query(models.User).count() == 2


def test_signed_in_caller_links_provider_to_their_account(client, db, monkeypatch):
    _stub_identity(monkeypatch)
    existing = _make_phone_user(db)

    response = client.post(
        "/auth/oauth/google",
        json={"id_token": ID_TOKEN},
        headers=_auth_headers(existing),
    )

    assert response.status_code == 200, response.text
    assert response.json()["user_id"] == existing.id
    assert db.query(models.User).count() == 1
    identity = db.query(models.OAuthIdentity).filter(
        models.OAuthIdentity.user_id == existing.id
    ).one()
    assert identity.provider == "google"


def test_revoked_access_token_cannot_link_provider(client, db, monkeypatch):
    """Logout bumps token_version; an old access token must not authorize linking."""
    _stub_identity(
        monkeypatch,
        subject="attacker-google-sub",
        name="Attacker",
        email="attacker@example.com",
    )
    victim = _make_phone_user(db)
    old_headers = _auth_headers(victim)

    victim.token_version = 1
    db.commit()

    response = client.post(
        "/auth/oauth/google",
        json={"id_token": ID_TOKEN},
        headers=old_headers,
    )

    assert response.status_code == 200, response.text
    assert response.json()["user_id"] != victim.id
    db.expire_all()
    assert db.query(models.OAuthIdentity).filter_by(user_id=victim.id).count() == 0
    assert client.get("/users/me", headers=old_headers).status_code == 401


def test_link_endpoint_attaches_provider_and_lists_it(client, db, monkeypatch):
    _stub_identity(monkeypatch)
    existing = _make_phone_user(db)
    headers = _auth_headers(existing)

    response = client.post("/auth/oauth/google/link", json={"id_token": ID_TOKEN}, headers=headers)

    assert response.status_code == 200, response.text
    assert response.json() == {"linked": True, "provider": "google"}
    listed = client.get("/auth/oauth/linked", headers=headers)
    assert listed.status_code == 200
    assert listed.json()["providers"] == ["google"]


def test_link_rejects_invalid_identity_token_without_revoking_session(
    client, db, monkeypatch
):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-google-client")
    user = _make_phone_user(db, phone="+996700000021")
    headers = _auth_headers(user)

    def _reject(provider, token):
        raise ValueError("Invalid identity token")

    monkeypatch.setattr(auth_oauth, "verify_provider_token", _reject)

    response = client.post(
        "/auth/oauth/google/link", json={"id_token": ID_TOKEN}, headers=headers
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Недействительный токен входа"
    assert client.get("/users/me", headers=headers).status_code == 200


def test_link_endpoint_rejects_identity_of_another_account(client, db, monkeypatch):
    _stub_identity(monkeypatch)
    owner = client.post("/auth/oauth/google", json={"id_token": ID_TOKEN}).json()["user_id"]
    other = _make_phone_user(db, phone="+996700000002", email="other@example.com")

    response = client.post(
        "/auth/oauth/google/link",
        json={"id_token": ID_TOKEN},
        headers=_auth_headers(other),
    )

    assert response.status_code == 409
    identity = db.query(models.OAuthIdentity).one()
    assert identity.user_id == owner


def test_link_rejects_a_second_identity_of_the_same_provider(client, db, monkeypatch):
    _stub_identity(monkeypatch, subject="google-sub-2")
    user = _make_phone_user(db)
    db.add(
        models.OAuthIdentity(
            user_id=user.id,
            provider="google",
            subject="google-sub-1",
            email="first@example.com",
        )
    )
    db.commit()

    response = client.post(
        "/auth/oauth/google/link",
        json={"id_token": ID_TOKEN},
        headers=_auth_headers(user),
    )

    assert response.status_code == 409
    assert db.query(models.OAuthIdentity).count() == 1


def test_blocked_email_match_does_not_persist_identity(client, db, monkeypatch):
    _stub_identity(monkeypatch)
    blocked = _make_phone_user(db, phone="+996700000013", email="user@example.com")
    blocked.is_blocked = True
    db.commit()

    response = client.post("/auth/oauth/google", json={"id_token": ID_TOKEN})

    assert response.status_code == 403
    assert db.query(models.OAuthIdentity).count() == 0


def test_provider_outage_returns_503(client, monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-google-client")

    def _down(provider, token):
        raise auth_oauth.OAuthUnavailableError("down")

    monkeypatch.setattr(auth_oauth, "verify_provider_token", _down)

    response = client.post("/auth/oauth/google", json={"id_token": ID_TOKEN})

    assert response.status_code == 503


def test_unlink_last_login_method_is_refused(client, db, monkeypatch):
    _stub_identity(monkeypatch)
    body = client.post("/auth/oauth/google", json={"id_token": ID_TOKEN}).json()
    headers = {"Authorization": f"Bearer {body['access_token']}"}

    response = client.delete("/auth/oauth/google/link", headers=headers)

    assert response.status_code == 409
    assert db.query(models.OAuthIdentity).count() == 1


def test_phone_less_oauth_account_can_drive_book_and_chat(client, db, monkeypatch):
    """An OAuth account has no phone; the core trip flows must still work."""
    _stub_identity(monkeypatch)
    session = client.post("/auth/oauth/google", json={"id_token": ID_TOKEN}).json()
    oauth_user_id = session["user_id"]
    headers = {"Authorization": f"Bearer {session['access_token']}"}
    assert db.query(models.User).filter(models.User.id == oauth_user_id).one().phone is None

    today = main.get_bishkek_today_str()
    created = client.post(
        "/trips/",
        headers=headers,
        json={
            "role": "driver",
            "origin": "Ала-Арча",
            "destination": "ЦУМ",
            "time": "09:30",
            "date": today,
            "seats": 2,
            "price_per_seat": 100,
        },
    )
    assert created.status_code == 200, created.text
    own_trip_id = created.json()["id"]
    assert created.json()["user_id"] == oauth_user_id

    # Chat: driver is a participant of their own trip, both REST and WS paths.
    sent = client.post(
        f"/trips/{own_trip_id}/messages",
        headers=headers,
        json={"text": "Привет из OAuth-аккаунта"},
    )
    assert sent.status_code == 200, sent.text
    assert sent.json()["text"] == "Привет из OAuth-аккаунта"
    ticket = client.post(f"/trips/{own_trip_id}/ws-ticket", headers=headers)
    assert ticket.status_code == 200, ticket.text
    assert ticket.json()["ticket"]

    # Booking: request a seat on another driver's trip.
    driver = _make_phone_user(db, phone="+996700000011", name="Водитель")
    driver_trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="09:30",
        date=today,
        status="active",
        seats=2,
        seats_taken=0,
    )
    requester_trip = models.Trip(
        user_id=oauth_user_id,
        role="passenger",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="09:30",
        date=today,
        status="active",
    )
    db.add_all([driver_trip, requester_trip])
    db.commit()
    db.refresh(driver_trip)
    db.refresh(requester_trip)

    booked = client.post(
        "/trip-requests/",
        headers=headers,
        json={"trip_id": driver_trip.id, "requester_trip_id": requester_trip.id},
    )
    assert booked.status_code == 200, booked.text
    assert booked.json()["status"] == "pending"

    accepted = client.patch(
        f"/trip-requests/{booked.json()['id']}",
        headers=_auth_headers(driver),
        json={"status": "accepted"},
    )
    assert accepted.status_code == 200, accepted.text

    # Chat as an accepted passenger of that trip.
    passenger_message = client.post(
        f"/trips/{driver_trip.id}/messages",
        headers=headers,
        json={"text": "Я на месте"},
    )
    assert passenger_message.status_code == 200, passenger_message.text


def test_unlink_clears_the_email_and_prevents_silent_relink(client, db, monkeypatch):
    """A real unlink must not be undone by the next sign-in with the same provider."""
    _stub_identity(monkeypatch)
    first = client.post("/auth/oauth/google", json={"id_token": ID_TOKEN}).json()
    user = db.query(models.User).filter(models.User.id == first["user_id"]).one()
    # Another login method is required, otherwise unlink is refused by design.
    user.phone = "+996700000009"
    db.commit()
    headers = {"Authorization": f"Bearer {first['access_token']}"}

    unlinked = client.delete("/auth/oauth/google/link", headers=headers)

    assert unlinked.status_code == 200, unlinked.text
    db.expire_all()
    user = db.query(models.User).filter(models.User.id == first["user_id"]).one()
    assert user.email is None
    assert db.query(models.OAuthIdentity).count() == 0

    again = client.post("/auth/oauth/google", json={"id_token": ID_TOKEN})

    assert again.status_code == 200, again.text
    assert again.json()["user_id"] != first["user_id"]
    assert db.query(models.User).count() == 2


def test_identity_of_deleted_account_is_released(client, db, monkeypatch):
    _stub_identity(monkeypatch)
    deleted = models.User(name="Удалённый", phone="deleted_7_abc", email=None)
    db.add(deleted)
    db.flush()
    db.add(
        models.OAuthIdentity(
            user_id=deleted.id,
            provider="google",
            subject="google-sub-1",
            email="user@example.com",
        )
    )
    db.commit()

    response = client.post("/auth/oauth/google", json={"id_token": ID_TOKEN})

    assert response.status_code == 200, response.text
    assert response.json()["user_id"] != deleted.id
    identity = db.query(models.OAuthIdentity).one()
    assert identity.user_id != deleted.id


def test_verification_runs_off_the_event_loop(client, monkeypatch):
    """A JWKS network call must not block the asyncio event loop."""
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-google-client")
    seen = {}

    def _verify(provider, token):
        seen["thread"] = threading.current_thread()
        return {
            "provider": provider,
            "subject": "thread-sub",
            "name": "Айбек",
            "email": "thread@example.com",
            "email_verified": True,
        }

    monkeypatch.setattr(auth_oauth, "verify_provider_token", _verify)

    response = client.post("/auth/oauth/google", json={"id_token": ID_TOKEN})

    assert response.status_code == 200, response.text
    assert seen["thread"] is not threading.main_thread()


def test_oauth_login_db_work_runs_off_event_loop(client, monkeypatch):
    from routers import oauth as oauth_routes

    _stub_identity(monkeypatch)
    seen = {}
    original = oauth_routes._resolve_login

    def resolve_login(db, claims, authorization):
        seen["thread"] = threading.current_thread()
        return original(db, claims, authorization)

    monkeypatch.setattr(oauth_routes, "_resolve_login", resolve_login)

    response = client.post("/auth/oauth/google", json={"id_token": ID_TOKEN})

    assert response.status_code == 200, response.text
    assert seen["thread"] is not threading.main_thread()


def _signed_token(private_key, **overrides):
    now = dt.datetime.now(dt.timezone.utc)
    claims = {
        "iss": "https://accounts.google.com",
        "aud": "test-google-client",
        "sub": "real-sub-1",
        "email": "Real@Example.com",
        "email_verified": "true",
        "name": "Реальный",
        "iat": now,
        "exp": now + dt.timedelta(minutes=5),
    }
    claims.update(overrides)
    return jwt.encode(claims, private_key, algorithm="RS256")


def test_real_verifier_checks_signature_audience_and_issuer(monkeypatch):
    """The real verifier (not the login stub) accepts only its own tokens."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    class _Key:
        def __init__(self, public_key):
            self.key = public_key

    class _JWKS:
        def get_signing_key_from_jwt(self, token):
            return _Key(key.public_key())

    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-google-client")
    monkeypatch.setattr(auth_oauth, "_jwk_client", lambda url: _JWKS())

    claims = auth_oauth.verify_provider_token("google", _signed_token(key))

    assert claims["subject"] == "real-sub-1"
    assert claims["email"] == "real@example.com"
    assert claims["email_verified"] is True

    for overrides in (
        {"aud": "someone-else"},
        {"iss": "https://evil.example"},
        {"exp": dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=5)},
    ):
        with pytest.raises(ValueError):
            auth_oauth.verify_provider_token("google", _signed_token(key, **overrides))


def test_unconfigured_provider_is_disabled(client, monkeypatch):
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)

    response = client.post("/auth/oauth/google", json={"id_token": ID_TOKEN})

    assert response.status_code == 503


def test_invalid_identity_token_is_rejected(client, monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-google-client")

    def _reject(provider, token):
        raise ValueError("Invalid identity token")

    monkeypatch.setattr(auth_oauth, "verify_provider_token", _reject)

    response = client.post("/auth/oauth/google", json={"id_token": ID_TOKEN})

    assert response.status_code == 401


def test_blocked_oauth_account_cannot_log_in(client, db, monkeypatch):
    _stub_identity(monkeypatch, subject="blocked-sub")
    user = models.User(name="Заблокирован", phone=None, is_blocked=True)
    db.add(user)
    db.flush()
    db.add(
        models.OAuthIdentity(
            user_id=user.id,
            provider="google",
            subject="blocked-sub",
            email="blocked@example.com",
        )
    )
    db.commit()

    response = client.post("/auth/oauth/google", json={"id_token": ID_TOKEN})

    assert response.status_code == 403
