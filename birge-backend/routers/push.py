"""Web Push (VAPID) subscription management endpoints."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database import get_db
from dependencies import get_current_user
from fcm_service import device_token_hash, validate_device_token
import models
from push_service import (
    endpoint_hash,
    get_vapid_public_key,
    validate_push_endpoint,
    validate_subscription_keys,
)
from rate_limit import enforce_user_limit, enforce_user_limit_sync
import schemas
from trip_locks import lock_user_by_version

router = APIRouter(prefix="/push", tags=["push"])


def _upsert_push_row(
    db: Session,
    *,
    model: type[Any],
    hash_column: Any,
    hash_value: str,
    user_id: int,
    apply_updates: Callable[[Any], None],
    build_row: Callable[[], Any],
    max_per_user: int = 10,
) -> None:
    """Insert or rebind a push registration row safely under concurrent requests."""
    for attempt in range(2):
        existing = db.query(model).filter(hash_column == hash_value).first()
        if existing is not None:
            apply_updates(existing)
        else:
            existing_count = db.query(model).filter(model.user_id == user_id).count()
            if existing_count >= max_per_user:
                oldest = (
                    db.query(model)
                    .filter(model.user_id == user_id)
                    .order_by(model.updated_at.asc())
                    .first()
                )
                if oldest is not None:
                    db.delete(oldest)
            db.add(build_row())
        try:
            db.commit()
            return
        except IntegrityError as exc:
            db.rollback()
            if attempt == 1:
                raise HTTPException(
                    status_code=409,
                    detail="Push subscription update conflicted; please retry",
                ) from exc


@router.get("/vapid-public-key", response_model=schemas.VapidPublicKeyResponse)
def read_vapid_public_key():
    """Return configured VAPID public key so browsers/PWAs can subscribe to Web Push."""
    key = get_vapid_public_key()
    return {"enabled": bool(key), "public_key": key}


def _validate_push_payload_sync(payload: schemas.PushSubscriptionCreate) -> tuple[str, str, str]:
    clean_endpoint = validate_push_endpoint(payload.endpoint)
    clean_p256dh, clean_auth = validate_subscription_keys(
        payload.keys.p256dh, payload.keys.auth
    )
    return clean_endpoint, clean_p256dh, clean_auth


def _save_push_subscription_sync(
    db: Session,
    user_id: int,
    expected_token_version: int,
    clean_endpoint: str,
    clean_p256dh: str,
    clean_auth: str,
    ua: str | None,
) -> bool:
    locked_user = lock_user_by_version(db, user_id, expected_token_version)
    if locked_user is None or getattr(locked_user, "is_blocked", False):
        return False
    ep_hash = endpoint_hash(clean_endpoint)
    now = datetime.now(timezone.utc)

    def _apply(row: models.PushSubscription) -> None:
        row.user_id = user_id
        row.endpoint = clean_endpoint
        row.p256dh = clean_p256dh
        row.auth = clean_auth
        row.user_agent = ua
        row.updated_at = now

    def _build() -> models.PushSubscription:
        return models.PushSubscription(
            user_id=user_id,
            endpoint=clean_endpoint,
            endpoint_hash=ep_hash,
            p256dh=clean_p256dh,
            auth=clean_auth,
            user_agent=ua,
            created_at=now,
            updated_at=now,
        )

    _upsert_push_row(
        db,
        model=models.PushSubscription,
        hash_column=models.PushSubscription.endpoint_hash,
        hash_value=ep_hash,
        user_id=user_id,
        apply_updates=_apply,
        build_row=_build,
    )
    return True


@router.post("/subscribe", response_model=schemas.PushSubscriptionStatusResponse)
async def subscribe_push(
    payload: schemas.PushSubscriptionCreate,
    request: Request,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Register or rebind a W3C Web Push subscription to the signed-in user."""
    await enforce_user_limit(current_user.id, "push.subscribe", 20, 3600)
    user_id = current_user.id
    expected_token_version = int(current_user.token_version or 0)
    await asyncio.to_thread(db.close)
    try:
        clean_endpoint, clean_p256dh, clean_auth = await asyncio.to_thread(
            _validate_push_payload_sync, payload
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    ua = (request.headers.get("user-agent") or "")[:250] or None
    saved = await asyncio.to_thread(
        _save_push_subscription_sync,
        db,
        user_id,
        expected_token_version,
        clean_endpoint,
        clean_p256dh,
        clean_auth,
        ua,
    )
    if not saved:
        raise HTTPException(status_code=401, detail="Session expired")
    return {"ok": True, "subscribed": True}


@router.delete("/subscribe", response_model=schemas.PushSubscriptionStatusResponse)
def unsubscribe_push(
    payload: schemas.PushSubscriptionDelete,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Remove a browser push subscription owned by the signed-in user."""
    enforce_user_limit_sync(current_user.id, "push.unsubscribe", 30, 3600)
    ep_hash = endpoint_hash((payload.endpoint or "").strip())
    db.query(models.PushSubscription).filter(
        models.PushSubscription.user_id == current_user.id,
        models.PushSubscription.endpoint_hash == ep_hash,
    ).delete(synchronize_session=False)
    db.commit()
    return {"ok": True, "subscribed": False}


@router.post("/device", response_model=schemas.PushSubscriptionStatusResponse)
def register_device_push_token(
    payload: schemas.PushDeviceTokenCreate,
    request: Request,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Register or rebind a native FCM/APNs push token to the signed-in user."""
    enforce_user_limit_sync(current_user.id, "push.device_subscribe", 30, 3600)
    try:
        clean_token = validate_device_token(payload.token)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    user_id = current_user.id
    expected_token_version = int(current_user.token_version or 0)
    locked_user = lock_user_by_version(db, user_id, expected_token_version)
    if locked_user is None or bool(locked_user.is_blocked):
        raise HTTPException(status_code=401, detail="Session expired")

    t_hash = device_token_hash(clean_token)
    now = datetime.now(timezone.utc)
    ua = (request.headers.get("user-agent") or "")[:250] or None

    def _apply(row: models.PushDeviceToken) -> None:
        row.user_id = user_id
        row.platform = payload.platform
        row.token = clean_token
        row.user_agent = ua
        row.updated_at = now

    def _build() -> models.PushDeviceToken:
        return models.PushDeviceToken(
            user_id=user_id,
            platform=payload.platform,
            token=clean_token,
            token_hash=t_hash,
            user_agent=ua,
            created_at=now,
            updated_at=now,
        )

    _upsert_push_row(
        db,
        model=models.PushDeviceToken,
        hash_column=models.PushDeviceToken.token_hash,
        hash_value=t_hash,
        user_id=user_id,
        apply_updates=_apply,
        build_row=_build,
    )
    return {"ok": True, "subscribed": True}


@router.delete("/device", response_model=schemas.PushSubscriptionStatusResponse)
def unregister_device_push_token(
    payload: schemas.PushDeviceTokenDelete,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Remove a native push device token owned by the signed-in user."""
    enforce_user_limit_sync(current_user.id, "push.device_unsubscribe", 30, 3600)
    t_hash = device_token_hash((payload.token or "").strip())
    db.query(models.PushDeviceToken).filter(
        models.PushDeviceToken.user_id == current_user.id,
        models.PushDeviceToken.token_hash == t_hash,
    ).delete(synchronize_session=False)
    db.commit()
    return {"ok": True, "subscribed": False}
