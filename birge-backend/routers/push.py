"""Web Push (VAPID) subscription management endpoints."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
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
from rate_limit import enforce_user_limit_sync
import schemas

router = APIRouter(prefix="/push", tags=["push"])


@router.get("/vapid-public-key", response_model=schemas.VapidPublicKeyResponse)
def read_vapid_public_key():
    """Return configured VAPID public key so browsers/PWAs can subscribe to Web Push."""
    key = get_vapid_public_key()
    return {"enabled": bool(key), "public_key": key}


@router.post("/subscribe", response_model=schemas.PushSubscriptionStatusResponse)
def subscribe_push(
    payload: schemas.PushSubscriptionCreate,
    request: Request,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Register or rebind a W3C Web Push subscription to the signed-in user."""
    enforce_user_limit_sync(current_user.id, "push.subscribe", 20, 3600)
    try:
        clean_endpoint = validate_push_endpoint(payload.endpoint)
        clean_p256dh, clean_auth = validate_subscription_keys(
            payload.keys.p256dh, payload.keys.auth
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    ep_hash = endpoint_hash(clean_endpoint)
    now = datetime.now(timezone.utc)
    ua = (request.headers.get("user-agent") or "")[:250] or None

    existing = (
        db.query(models.PushSubscription)
        .filter(models.PushSubscription.endpoint_hash == ep_hash)
        .first()
    )
    if existing:
        existing.user_id = current_user.id
        existing.endpoint = clean_endpoint
        existing.p256dh = clean_p256dh
        existing.auth = clean_auth
        existing.user_agent = ua
        existing.updated_at = now
    else:
        # Cap total stored subscriptions per user cleanly.
        existing_count = (
            db.query(models.PushSubscription)
            .filter(models.PushSubscription.user_id == current_user.id)
            .count()
        )
        if existing_count >= 10:
            oldest = (
                db.query(models.PushSubscription)
                .filter(models.PushSubscription.user_id == current_user.id)
                .order_by(models.PushSubscription.updated_at.asc())
                .first()
            )
            if oldest:
                db.delete(oldest)
        db.add(
            models.PushSubscription(
                user_id=current_user.id,
                endpoint=clean_endpoint,
                endpoint_hash=ep_hash,
                p256dh=clean_p256dh,
                auth=clean_auth,
                user_agent=ua,
                created_at=now,
                updated_at=now,
            )
        )
    db.commit()
    return {"ok": True, "subscribed": True}


@router.delete("/subscribe", response_model=schemas.PushSubscriptionStatusResponse)
def unsubscribe_push(
    payload: schemas.PushSubscriptionDelete,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Remove a browser push subscription owned by the signed-in user."""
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

    t_hash = device_token_hash(clean_token)
    now = datetime.now(timezone.utc)
    ua = (request.headers.get("user-agent") or "")[:250] or None

    existing = (
        db.query(models.PushDeviceToken)
        .filter(models.PushDeviceToken.token_hash == t_hash)
        .first()
    )
    if existing:
        existing.user_id = current_user.id
        existing.platform = payload.platform
        existing.token = clean_token
        existing.user_agent = ua
        existing.updated_at = now
    else:
        existing_count = (
            db.query(models.PushDeviceToken)
            .filter(models.PushDeviceToken.user_id == current_user.id)
            .count()
        )
        if existing_count >= 10:
            oldest = (
                db.query(models.PushDeviceToken)
                .filter(models.PushDeviceToken.user_id == current_user.id)
                .order_by(models.PushDeviceToken.updated_at.asc())
                .first()
            )
            if oldest:
                db.delete(oldest)
        db.add(
            models.PushDeviceToken(
                user_id=current_user.id,
                platform=payload.platform,
                token=clean_token,
                token_hash=t_hash,
                user_agent=ua,
                created_at=now,
                updated_at=now,
            )
        )
    db.commit()
    return {"ok": True, "subscribed": True}


@router.delete("/device", response_model=schemas.PushSubscriptionStatusResponse)
def unregister_device_push_token(
    payload: schemas.PushDeviceTokenDelete,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Remove a native push device token owned by the signed-in user."""
    t_hash = device_token_hash((payload.token or "").strip())
    db.query(models.PushDeviceToken).filter(
        models.PushDeviceToken.user_id == current_user.id,
        models.PushDeviceToken.token_hash == t_hash,
    ).delete(synchronize_session=False)
    db.commit()
    return {"ok": True, "subscribed": False}
