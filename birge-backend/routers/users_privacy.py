"""User data export and account deletion routes (GDPR / store compliance)."""
import asyncio
from datetime import datetime, timezone
import json
import secrets

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

import auth as auth_service
import models
import schemas
from config import AUTH_COOKIE_PATH, IS_PRODUCTION
from database import SessionLocal, get_db
from dependencies import get_current_user
from live_locations import clear_live_location, clear_trip_locations
from rate_limit import enforce_user_limit, enforce_user_limit_sync
from realtime import publish_driver_event, publish_requester_event
from time_utils import get_bishkek_today_str
from trip_locks import (
    cancel_user_open_trips_and_bookings,
    lock_current_user,
    open_trip_ids_for_live_cleanup,
)

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me/export", response_model=schemas.UserDataExport)
def export_current_user_data(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Export personal profile, trips, requests, reviews, and messages as JSON."""
    enforce_user_limit_sync(current_user.id, "user.export", 5, 3600)

    user = (
        db.query(models.User)
        .filter(models.User.id == current_user.id)
        .first()
    ) or current_user

    telegram_linked = bool(auth_service.get_telegram_chat_id(user.phone, db))
    linked_oauth_providers = sorted(
        row.provider
        for row in db.query(models.OAuthIdentity)
        .filter(models.OAuthIdentity.user_id == user.id)
        .all()
    )

    trip_requests = (
        db.query(models.TripRequest)
        .filter(
            or_(
                models.TripRequest.requester_id == user.id,
                models.TripRequest.driver_id == user.id,
            )
        )
        .order_by(models.TripRequest.id.desc())
        .limit(500)
        .all()
    )

    own_trips = (
        db.query(models.Trip)
        .options(joinedload(models.Trip.user).defer(models.User.payment_details))
        .filter(models.Trip.user_id == user.id)
        .order_by(models.Trip.id.desc())
        .limit(500)
        .all()
    )
    own_trip_ids = {t.id for t in own_trips}
    # Only include counterpart trips the user actually participated in so
    # declined/pending requests cannot leak exact addresses or car plates.
    related_trip_ids = {
        r.trip_id
        for r in trip_requests
        if (
            r.trip_id
            and r.trip_id not in own_trip_ids
            and r.status in ("accepted", "completed")
        )
    }
    related_trips = []
    if related_trip_ids:
        related_trips = (
            db.query(models.Trip)
            .options(joinedload(models.Trip.user).defer(models.User.payment_details))
            .filter(models.Trip.id.in_(related_trip_ids))
            .all()
        )
    all_trips = sorted(own_trips + related_trips, key=lambda t: t.id, reverse=True)

    reviews_received = (
        db.query(models.Review)
        .filter(models.Review.user_id == user.id)
        .order_by(models.Review.id.desc())
        .limit(500)
        .all()
    )
    reviews_written = (
        db.query(models.Review)
        .filter(models.Review.author_id == user.id)
        .order_by(models.Review.id.desc())
        .limit(500)
        .all()
    )
    chat_messages = (
        db.query(models.ChatMessage)
        .filter(models.ChatMessage.sender_id == user.id)
        .order_by(models.ChatMessage.id.desc())
        .limit(1000)
        .all()
    )
    chat_messages.reverse()
    trip_inquiries = (
        db.query(models.TripInquiry)
        .filter(
            or_(
                models.TripInquiry.sender_id == user.id,
                models.TripInquiry.asker_id == user.id,
            )
        )
        .order_by(models.TripInquiry.id.desc())
        .limit(1000)
        .all()
    )
    trip_inquiries.reverse()
    reports_submitted = (
        db.query(models.AbuseReport)
        .filter(models.AbuseReport.reporter_id == user.id)
        .order_by(models.AbuseReport.id.desc())
        .limit(500)
        .all()
    )

    payload = schemas.UserDataExport.model_validate({
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "profile": user,
        "email": user.email,
        "telegram_linked": telegram_linked,
        "linked_oauth_providers": linked_oauth_providers,
        "trips": all_trips,
        "trip_requests": trip_requests,
        "reviews_received": reviews_received,
        "reviews_written": reviews_written,
        "chat_messages": chat_messages,
        "trip_inquiries": [
            {
                "id": row.id,
                "trip_id": row.trip_id,
                "asker_id": row.asker_id,
                "sender_id": row.sender_id,
                "text": row.text,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
            for row in trip_inquiries
        ],
        "reports_submitted": [
            {
                "id": row.id,
                "target_user_id": row.target_user_id,
                "trip_id": row.trip_id,
                "reason": row.reason,
                "details": row.details,
                "status": row.status,
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "resolved_at": row.resolved_at.isoformat() if row.resolved_at else None,
            }
            for row in reports_submitted
        ],
    })
    db.add(models.AuditLog(
        actor_id=user.id,
        action="user.data_exported",
        entity_type="user",
        entity_id=user.id,
    ))
    db.commit()
    return payload


def _delete_account_sync(
    db: Session,
    actor_user: models.User,
) -> tuple[int, int, list[tuple[int, str]], list[tuple[int, str]]]:
    """Run synchronous account lock, PII scrubbing, and open-booking cleanup on a worker thread."""
    # This row lock is the fence for the whole deletion snapshot.  Request
    # creation and acceptance lock the same participant rows first, so no
    # pending/accepted request can be committed between the snapshot and the
    # trip locks below.
    actor_user = lock_current_user(db, actor_user)
    if not actor_user:
        raise HTTPException(status_code=401, detail="Session has been revoked")

    has_in_progress_own = (
        db.query(models.Trip.id)
        .filter(
            models.Trip.user_id == actor_user.id,
            models.Trip.status == "in_progress",
        )
        .first()
        is not None
    )
    has_in_progress_passenger = (
        db.query(models.TripRequest.id)
        .join(models.Trip, models.Trip.id == models.TripRequest.trip_id)
        .filter(
            models.TripRequest.requester_id == actor_user.id,
            models.TripRequest.status == "accepted",
            models.Trip.status == "in_progress",
        )
        .first()
        is not None
    )
    if has_in_progress_own or has_in_progress_passenger:
        raise HTTPException(
            status_code=409,
            detail="Finish or cancel your active trip before deleting your account",
        )

    today = get_bishkek_today_str()
    own_open_trip_ids, participant_trip_ids = open_trip_ids_for_live_cleanup(
        db, actor_user.id
    )
    actor_id = actor_user.id
    cancelled_trips, released_bookings, notifications, driver_notifications = (
        cancel_user_open_trips_and_bookings(
            db, actor_user, today, reject_in_progress=True
        )
    )

    old_phone = actor_user.phone or ""

    if old_phone:
        bindings = auth_service.find_telegram_bindings_by_phone(old_phone, db)
        if bindings:
            db.query(models.TelegramBinding).filter(
                models.TelegramBinding.id.in_([row.id for row in bindings])
            ).delete(synchronize_session=False)
        phone_variants = {old_phone}
        is_valid_kg, p_e164, _p_digits, p_formatted, _op = auth_service.normalize_kg_phone(
            old_phone
        )
        if is_valid_kg:
            phone_variants.add(p_e164)
            phone_variants.add(p_formatted)
        db.query(models.SmsCode).filter(
            models.SmsCode.phone.in_(phone_variants)
        ).delete(synchronize_session=False)
        db.query(models.TelegramAuthChallenge).filter(
            or_(
                models.TelegramAuthChallenge.phone_e164.in_(phone_variants),
                models.TelegramAuthChallenge.phone_formatted.in_(phone_variants),
            )
        ).delete(synchronize_session=False)

    db.query(models.OAuthIdentity).filter(
        models.OAuthIdentity.user_id == actor_user.id
    ).delete(synchronize_session=False)
    # User-written content can contain PII. Keep the rows so the other
    # participant still has the thread, but remove the author and the text.
    db.query(models.ChatMessage).filter(
        models.ChatMessage.sender_id == actor_user.id
    ).update(
        {
            models.ChatMessage.text: "[удалено]",
            models.ChatMessage.sender_id: None,
        },
        synchronize_session=False,
    )
    db.query(models.Review).filter(
        models.Review.author_id == actor_user.id
    ).update(
        {
            models.Review.author_name: "Удалённый пользователь",
            models.Review.author_id: None,
        },
        synchronize_session=False,
    )
    db.query(models.RefreshSession).filter(
        models.RefreshSession.user_id == actor_user.id
    ).delete(synchronize_session=False)
    db.query(models.LoginCode).filter(
        models.LoginCode.user_id == actor_user.id
    ).delete(synchronize_session=False)
    db.query(models.PushSubscription).filter(
        models.PushSubscription.user_id == actor_user.id
    ).delete(synchronize_session=False)
    db.query(models.PushDeviceToken).filter(
        models.PushDeviceToken.user_id == actor_user.id
    ).delete(synchronize_session=False)

    db.query(models.TripInquiry).filter(
        or_(
            models.TripInquiry.sender_id == actor_user.id,
            models.TripInquiry.asker_id == actor_user.id,
        )
    ).delete(synchronize_session=False)

    actor_user.token_version = int(actor_user.token_version or 0) + 1
    actor_user.name = "Удалённый пользователь"
    actor_user.phone = f"deleted_{actor_user.id}_{secrets.token_hex(6)}"
    actor_user.photo = None
    actor_user.car_model = None
    actor_user.car_color = None
    actor_user.car_plate = None
    actor_user.car_photo = None
    actor_user.bio = None
    actor_user.whatsapp_phone = None
    actor_user.telegram_username = None
    actor_user.instagram_handle = None
    actor_user.show_socials_in_profile = False
    actor_user.payment_bank = None
    actor_user.payment_details = None
    actor_user.password_hash = None
    actor_user.email = None
    actor_user.is_verified = False

    db.add(models.AuditLog(
        actor_id=actor_user.id,
        action="user.account_deleted",
        entity_type="user",
        entity_id=actor_user.id,
        details=json.dumps({
            "cancelled_trips": cancelled_trips,
            "released_bookings": released_bookings,
        }),
    ))
    db.commit()
    for trip_id in own_open_trip_ids:
        clear_trip_locations(trip_id)
    for trip_id in participant_trip_ids - own_open_trip_ids:
        clear_live_location(trip_id, actor_id)
    return cancelled_trips, released_bookings, notifications, driver_notifications


@router.delete("/me", response_model=schemas.AccountDeleteResponse)
async def delete_current_user_account(
    response: Response = None,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Cancel open trips/bookings, scrub PII, revoke sessions, and delete account."""
    actor_id = int(current_user.id)
    actor_token_version = int(current_user.token_version or 0)
    # Preserve the caller's engine bind so direct PG concurrency tests and HTTP
    # requests alike open a fresh thread-local Session on the right database.
    db_bind = db.get_bind()
    await asyncio.to_thread(db.close)
    await enforce_user_limit(actor_id, "user.delete", 3, 3600)

    def _run_delete_in_thread():
        session_ctx = (
            Session(bind=db_bind) if db_bind is not None else SessionLocal()
        )
        with session_ctx as thread_db:
            actor_ref = models.User(id=actor_id, token_version=actor_token_version)
            return _delete_account_sync(thread_db, actor_ref)

    cancelled_trips, released_bookings, notifications, driver_notifications = (
        await asyncio.to_thread(_run_delete_in_thread)
    )

    for requester_id, payload in notifications:
        await publish_requester_event(requester_id, payload)
    for driver_id, payload in driver_notifications:
        await publish_driver_event(driver_id, payload)

    if response is not None:
        response.delete_cookie(
            "birge_refresh",
            path=AUTH_COOKIE_PATH,
            secure=IS_PRODUCTION,
            httponly=True,
            samesite="lax",
        )
        response.delete_cookie(
            "birge_csrf",
            path=AUTH_COOKIE_PATH,
            secure=IS_PRODUCTION,
            httponly=False,
            samesite="lax",
        )

    return {
        "ok": True,
        "deleted": True,
        "cancelled_trips": cancelled_trips,
        "released_bookings": released_bookings,
    }
