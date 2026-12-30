"""Google / Sign in with Apple routes.

Both providers behave the same way: the browser obtains a signed ID token from
the provider SDK and posts it here. The server verifies it, resolves the Birge
account (linking the identity to an existing account when a shared key exists),
and issues the same session pair as the phone flows.

Token verification and database work run in worker threads: blocking the
asyncio loop here would stall every other request on the worker.
"""
import asyncio
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

import auth as auth_service
import auth_oauth
import models
from database import get_db
from dependencies import get_current_user
from rate_limit import get_rate_limiter
from routers.auth import (
    _client_ip,
    _is_native_webview_origin,
    _issue_session_sync,
    _set_session_cookies,
)
from trip_locks import lock_current_user, lock_user_by_version, lock_user_rows

router = APIRouter(prefix="/auth/oauth", tags=["auth"])


class OAuthLoginPayload(BaseModel):
    id_token: str = Field(..., min_length=20, max_length=8192)


class OAuthLinkStatus(BaseModel):
    linked: bool
    provider: str


class OAuthLinkedProviders(BaseModel):
    providers: list[str]


def _looks_deleted(user: models.User) -> bool:
    return (user.phone or "").startswith("deleted_")


def _identity_for(
    db: Session,
    provider: str,
    subject: str,
) -> Optional[models.OAuthIdentity]:
    return (
        db.query(models.OAuthIdentity)
        .filter(
            models.OAuthIdentity.provider == provider,
            models.OAuthIdentity.subject == subject,
        )
        .first()
    )


def _user_of_identity(
    db: Session,
    identity: Optional[models.OAuthIdentity],
) -> Optional[models.User]:
    if identity is None:
        return None
    user = lock_user_rows(db, [identity.user_id]).get(identity.user_id)
    if user is None or _looks_deleted(user):
        return None
    return user


def _session_user(db: Session, authorization: Optional[str]) -> Optional[models.User]:
    """Best-effort caller identity for an explicit link from a signed-in app."""
    if not authorization or not authorization.startswith("Bearer "):
        return None
    raw_token = authorization.partition(" ")[2]
    user_id = auth_service.verify_token(raw_token)
    if not user_id:
        return None
    token_version = auth_service.get_token_version(raw_token)
    if token_version is None:
        return None
    user = lock_user_by_version(db, user_id, token_version)
    if not user or user.is_blocked or _looks_deleted(user):
        return None
    return user


def _attach_identity(
    db: Session,
    user: models.User,
    claims: dict,
) -> models.OAuthIdentity:
    """Persist one provider identity and remember its verified email."""
    identity = models.OAuthIdentity(
        user_id=user.id,
        provider=claims["provider"],
        subject=claims["subject"],
        email=claims["email"] or None,
    )
    db.add(identity)
    if not user.email and claims["email_verified"]:
        user.email = claims["email"]
    db.flush()
    return identity


def _resolve_login(
    db: Session,
    claims: dict,
    authorization: Optional[str],
) -> models.User:
    """Find the account for this identity, linking it when a shared key exists.

    Order matters:
    1. an existing identity always wins (normal sign-in);
    2. a signed-in caller explicitly adds this provider to their account;
    3. same provider-verified email on an existing account is linked;
    4. otherwise a new account is created.
    """
    identity = _identity_for(db, claims["provider"], claims["subject"])
    user = _user_of_identity(db, identity)

    if identity is not None and user is None:
        # Conditional DELETE avoids StaleDataError when parallel logins drop the
        # same orphaned identity belonging to a deleted user.
        db.query(models.OAuthIdentity).filter(
            models.OAuthIdentity.id == identity.id
        ).delete(synchronize_session=False)
        db.flush()
        identity = None

    if user is not None:
        return user

    session_user = _session_user(db, authorization)
    if session_user is not None:
        _attach_identity(db, session_user, claims)
        return session_user

    email = claims["email"] if claims["email_verified"] else ""
    if email:
        email_row = db.query(models.User.id).filter(models.User.email == email).first()
        email_user = (
            lock_user_rows(db, [email_row[0]]).get(email_row[0]) if email_row else None
        )
        if email_user is not None and _looks_deleted(email_user):
            email_user = None
        if email_user is not None:
            _attach_identity(db, email_user, claims)
            return email_user

    name = claims["name"] or (email.split("@")[0] if email else "") or "Пользователь"
    user = models.User(
        name=name[:80],
        # An OAuth identity has no verified Kyrgyz phone number yet; the user
        # can add one later from Settings, which also links the accounts by email.
        phone=None,
        email=email or None,
        is_verified=True,
        photo="",
    )
    db.add(user)
    db.flush()
    _attach_identity(db, user, claims)
    return user


def _login_with_provider_sync(
    db: Session,
    claims: dict,
    authorization: Optional[str],
    include_refresh_token: bool,
) -> tuple[dict, str, str]:
    try:
        user = _resolve_login(db, claims, authorization)
    except (IntegrityError, StaleDataError) as exc:
        # Two parallel first logins (or an email race) lost the insert; the
        # winner's rows are authoritative.
        db.rollback()
        identity = _identity_for(db, claims["provider"], claims["subject"])
        user = _user_of_identity(db, identity)
        if user is None:
            raise HTTPException(
                status_code=409,
                detail="Не удалось связать аккаунт. Повторите вход.",
            ) from exc

    if user.is_blocked:
        # Not committed: closing the request session rolls back, so a blocked
        # account never gets the identity attached.
        raise HTTPException(status_code=403, detail="Account is suspended")

    return _issue_session_sync(user, db, include_refresh_token=include_refresh_token)


def _link_provider_sync(
    db: Session,
    user_id: int,
    token_version: int,
    provider: str,
    claims: dict,
) -> None:
    actor = lock_user_by_version(db, user_id, token_version)
    if actor is None or (actor.phone or "").startswith("deleted_"):
        raise HTTPException(status_code=401, detail="Session has been revoked")
    if actor.is_blocked:
        raise HTTPException(status_code=403, detail="Account is suspended")

    existing = _identity_for(db, provider, claims["subject"])
    if existing is not None and existing.user_id != actor.id:
        raise HTTPException(
            status_code=409,
            detail="Этот аккаунт уже привязан к другому профилю Birge",
        )
    if existing is not None:
        return

    same_provider = (
        db.query(models.OAuthIdentity)
        .filter(
            models.OAuthIdentity.user_id == actor.id,
            models.OAuthIdentity.provider == provider,
        )
        .first()
    )
    if same_provider is not None:
        raise HTTPException(
            status_code=409,
            detail="К профилю уже привязан другой аккаунт этого провайдера",
        )

    try:
        _attach_identity(db, actor, claims)
        db.commit()
    except (IntegrityError, StaleDataError) as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Не удалось привязать аккаунт. Повторите попытку.",
        ) from exc


async def _verified_claims(
    provider: str, id_token: str, invalid_token_status: int = 401
) -> dict:
    """Verify an ID token off the event loop and map failures to HTTP codes."""
    try:
        return await asyncio.to_thread(
            auth_oauth.verify_provider_token, provider, id_token
        )
    except auth_oauth.OAuthConfigError as exc:
        raise HTTPException(status_code=503, detail="Этот способ входа пока не настроен") from exc
    except auth_oauth.OAuthUnavailableError as exc:
        raise HTTPException(
            status_code=503, detail="Провайдер входа временно недоступен"
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=invalid_token_status, detail="Недействительный токен входа"
        ) from exc


@router.post("/{provider}")
async def login_with_provider(
    provider: Literal["google", "apple"],
    payload: OAuthLoginPayload,
    request: Request,
    response: Response,
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db),
):
    """Exchange a verified provider ID token for a Birge session."""
    if not auth_oauth.provider_configured(provider):
        # Disabled on purpose until the deployment sets the client id.
        raise HTTPException(status_code=503, detail="Этот способ входа пока не настроен")

    if not await get_rate_limiter().hit(
        f"auth:oauth:{provider}:{_client_ip(request)}",
        20,
        300,
        fail_closed=True,
    ):
        raise HTTPException(status_code=429, detail="Слишком много попыток входа")

    claims = await _verified_claims(provider, payload.id_token)

    session, refresh_token, csrf_token = await asyncio.to_thread(
        _login_with_provider_sync,
        db,
        claims,
        authorization,
        _is_native_webview_origin(request),
    )
    _set_session_cookies(response, refresh_token, csrf_token)
    return session


@router.get("/linked", response_model=OAuthLinkedProviders)
def list_linked_providers(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Providers already attached to the signed-in account."""
    rows = (
        db.query(models.OAuthIdentity)
        .filter(models.OAuthIdentity.user_id == current_user.id)
        .all()
    )
    return {"providers": sorted(row.provider for row in rows)}


@router.post("/{provider}/link", response_model=OAuthLinkStatus)
async def link_provider(
    provider: Literal["google", "apple"],
    payload: OAuthLoginPayload,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Attach a provider identity to the signed-in account (no new account)."""
    if not auth_oauth.provider_configured(provider):
        raise HTTPException(status_code=503, detail="Этот способ входа пока не настроен")

    if not await get_rate_limiter().hit(
        f"auth:oauth:link:{current_user.id}", 20, 300, fail_closed=True
    ):
        raise HTTPException(status_code=429, detail="Слишком много попыток привязки")

    user_id = current_user.id
    token_version = int(current_user.token_version or 0)
    await asyncio.to_thread(db.close)

    # 401 on this authenticated endpoint means the Birge session expired.
    # A rejected provider token is a bad request payload, so return 400.
    claims = await _verified_claims(
        provider, payload.id_token, invalid_token_status=400
    )

    await asyncio.to_thread(
        _link_provider_sync, db, user_id, token_version, provider, claims
    )
    return {"linked": True, "provider": provider}


@router.delete("/{provider}/link", response_model=OAuthLinkStatus)
def unlink_provider(
    provider: Literal["google", "apple"],
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Detach a provider identity, never leaving the account without a login."""
    user = lock_current_user(db, current_user)
    if not user:
        raise HTTPException(status_code=401, detail="Session has been revoked")

    identity = (
        db.query(models.OAuthIdentity)
        .filter(
            models.OAuthIdentity.user_id == user.id,
            models.OAuthIdentity.provider == provider,
        )
        .first()
    )
    if identity is None:
        raise HTTPException(status_code=404, detail="Этот способ входа не привязан")

    other_identities = (
        db.query(models.OAuthIdentity)
        .filter(
            models.OAuthIdentity.user_id == user.id,
            models.OAuthIdentity.id != identity.id,
        )
        .count()
    )
    has_phone = bool(user.phone)
    has_password = bool(user.password_hash)
    if other_identities == 0 and not has_phone and not has_password:
        raise HTTPException(
            status_code=409,
            detail="Это последний способ входа. Сначала добавьте телефон или пароль.",
        )

    identity_email = (identity.email or "").strip().lower()
    db.delete(identity)
    if identity_email and (user.email or "") == identity_email:
        # The verified email was this provider's linking key. Keeping it would
        # silently re-link the same identity on the next sign-in, so a real
        # unlink drops it too. Other linked providers still sign in by subject.
        user.email = None
    db.commit()
    return {"linked": False, "provider": provider}
