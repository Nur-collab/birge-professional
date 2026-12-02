"""Attaching a phone to an account created through OAuth (phone = NULL)."""
import pytest
from fastapi.testclient import TestClient

import auth
import auth_delivery
import database
import main
import models
from rate_limit import get_rate_limiter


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


def _user(db, phone=None, name="Пользователь"):
    user = models.User(name=name, phone=phone)
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _headers(user):
    return {"Authorization": f"Bearer {auth.create_access_token({'sub': str(user.id)})}"}


def _capture_code(monkeypatch):
    captured = {}

    async def _deliver(phone, digits, code, db):
        captured["code"] = code
        return True, "test"

    monkeypatch.setattr(auth_delivery, "deliver_otp_code", _deliver)
    return captured


def test_oauth_account_binds_verified_phone(client, db, monkeypatch):
    user = _user(db)
    captured = _capture_code(monkeypatch)
    headers = _headers(user)

    sent = client.post(
        "/users/me/phone/send-code",
        headers=headers,
        json={"phone": "+996700000001"},
    )

    assert sent.status_code == 200, sent.text
    assert sent.json()["phone"] == "+996700000001"
    assert captured["code"]

    verified = client.post(
        "/users/me/phone/verify",
        headers=headers,
        json={"phone": "+996700000001", "code": captured["code"]},
    )

    assert verified.status_code == 200, verified.text
    assert verified.json()["phone"] == "+996700000001"
    db.expire_all()
    assert db.query(models.User).filter(models.User.id == user.id).one().phone == "+996700000001"


def test_number_of_another_profile_is_rejected(client, db, monkeypatch):
    _capture_code(monkeypatch)
    _user(db, phone="+996700000002", name="Занятый")
    me = _user(db)

    response = client.post(
        "/users/me/phone/send-code",
        headers=_headers(me),
        json={"phone": "+996700000002"},
    )

    assert response.status_code == 409
    assert (
        db.query(models.SmsCode)
        .filter(models.SmsCode.phone == "+996700000002")
        .count()
        == 0
    )


def test_verify_rechecks_that_the_number_is_free(client, db, monkeypatch):
    _capture_code(monkeypatch)
    _user(db, phone="+996700000003", name="Занятый")
    me = _user(db)

    response = client.post(
        "/users/me/phone/verify",
        headers=_headers(me),
        json={"phone": "+996700000003", "code": "123456"},
    )

    assert response.status_code == 409


def test_wrong_code_does_not_attach_the_phone(client, db, monkeypatch):
    user = _user(db)
    captured = _capture_code(monkeypatch)

    client.post(
        "/users/me/phone/send-code",
        headers=_headers(user),
        json={"phone": "+996700000004"},
    )
    wrong = "000000" if captured["code"] != "000000" else "111111"

    response = client.post(
        "/users/me/phone/verify",
        headers=_headers(user),
        json={"phone": "+996700000004", "code": wrong},
    )

    assert response.status_code == 400
    db.expire_all()
    assert db.query(models.User).filter(models.User.id == user.id).one().phone is None


def test_account_with_a_phone_cannot_rebind(client, db, monkeypatch):
    _capture_code(monkeypatch)
    user = _user(db, phone="+996700000005")

    response = client.post(
        "/users/me/phone/send-code",
        headers=_headers(user),
        json={"phone": "+996700000006"},
    )

    assert response.status_code == 409


def test_send_phone_bind_code_fails_closed_when_undelivered_in_production(client, db, monkeypatch):
    import routers.users as users_router

    user = _user(db)

    async def _undelivered(phone, digits, code, db):
        return False, "none"

    monkeypatch.setattr(auth_delivery, "deliver_otp_code", _undelivered)
    monkeypatch.setattr(users_router, "IS_PRODUCTION", True)

    res = client.post(
        "/users/me/phone/send-code",
        headers=_headers(user),
        json={"phone": "+996700000007"},
    )

    assert res.status_code == 503
    assert (
        db.query(models.SmsCode)
        .filter(models.SmsCode.phone == "+996700000007")
        .count()
        == 0
    )


def test_phoneless_verified_oauth_account_cannot_set_backup_password(client, db):
    user = models.User(name="OAuth", phone=None, email="oauth@example.com", is_verified=True)
    db.add(user)
    db.commit()
    db.refresh(user)
    db.add(models.OAuthIdentity(user_id=user.id, provider="google", subject="g-1", email="oauth@example.com"))
    db.commit()

    res = client.post(
        "/auth/password",
        json={"new_password": "BirgePass123"},
        headers=_headers(user),
    )
    assert res.status_code == 403

    exported = client.get("/users/me/export", headers=_headers(user))
    assert exported.status_code == 200
    assert exported.json()["linked_oauth_providers"] == ["google"]
