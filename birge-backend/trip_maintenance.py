"""Background maintenance tasks: trip reminders and stale trip cleanup."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import json
import logging
import os
import time
from typing import Optional

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

import auth
import database
import models
from database import SessionLocal
from live_locations import clear_trip_locations, purge_expired_live_locations
from time_utils import BISHKEK_TZ, get_bishkek_now, get_bishkek_today_str, parse_time_minutes
from trip_locks import lock_trip_rows, lock_user_rows, schedule_next_recurring_trip

logger = logging.getLogger("birge")

# A claimed reminder can be retried after this TTL. The window is longer than
# the loop interval so a slow Telegram request is not duplicated immediately,
# while a crashed worker cannot suppress the reminder forever.
REMINDER_CLAIM_TTL = timedelta(minutes=15)
STALE_CLEANUP_LEASE_SECONDS = 900
# Data retention: a daily job deletes chat, reviews and external photo URLs
# past these windows, and clears coordinates for terminal trips.
RETENTION_LEASE_SECONDS = 23 * 60 * 60
RETENTION_CHAT_DAYS_DEFAULT = 90
RETENTION_GEODATA_DAYS_DEFAULT = 30
RETENTION_REVIEW_DAYS_DEFAULT = 365
RETENTION_FUNNEL_DAYS_DEFAULT = 90
TERMINAL_TRIP_STATUSES = ("completed", "cancelled", "passenger_cancelled")
# Retention is opt-in: a deployment that does not explicitly enable it never
# deletes chat, reviews or coordinates, so a deploy cannot destroy data by default.
RETENTION_ENABLED_ENV = "RETENTION_ENABLED"


def _retention_days(name: str, default: int) -> int:
    try:
        return max(1, int(os.environ.get(name, default)))
    except (TypeError, ValueError):
        return default


def retention_enabled() -> bool:
    """Return whether destructive data retention was explicitly enabled."""
    return os.environ.get(RETENTION_ENABLED_ENV, "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def _get_trip_datetime(trip: models.Trip) -> Optional[datetime]:
    """Return trip datetime in Bishkek timezone (UTC+6)."""
    if not trip.date:
        return None
    try:
        parts = [int(p) for p in str(trip.date).strip().split("-") if p.isdigit()]
        if len(parts) != 3:
            return None
        year, month, day = parts
        tm = parse_time_minutes(trip.time)
        hour, minute = (tm // 60, tm % 60) if tm is not None else (23, 59)
        return datetime(year, month, day, hour, minute, tzinfo=BISHKEK_TZ)
    except Exception:
        return None


def cleanup_stale_trips(db: Session) -> dict[str, int]:
    """Archive completed trips, cancel stale unmatched trips, and prune legacy rows."""
    now_bishkek = get_bishkek_now()
    now_utc = datetime.now(timezone.utc)
    stats = {
        "completed_driver_trips": 0,
        "cancelled_driver_trips": 0,
        "cancelled_passenger_trips": 0,
        "declined_stale_requests": 0,
        "pruned_legacy_trips": 0,
    }
    purge_expired_live_locations()
    stale_trip_ids_to_clear: set[int] = set()

    try:
        # Keep future scheduled trips out of memory.  Only strict ISO dates
        # cannot be stale after today; rows without a reliable date (including
        # legacy non-ISO strings) fall back to created_at with the same 4h/12h
        # buffers used by the exact check below.
        today_str = now_bishkek.date().isoformat()
        now_utc_naive = now_utc.replace(tzinfo=None)
        created_cutoff = now_utc_naive - timedelta(hours=4)
        in_progress_cutoff = now_utc_naive - timedelta(hours=12)
        iso_date_shape = and_(
            models.Trip.date.like("____-__-__"),
            *(
                func.substr(models.Trip.date, pos, 1).between("0", "9")
                for pos in (1, 2, 3, 4, 6, 7, 9, 10)
            ),
            func.substr(models.Trip.date, 6, 2).between("01", "12"),
            func.substr(models.Trip.date, 9, 2).between("01", "31"),
        )
        uses_created_at = or_(
            models.Trip.date.is_(None),
            ~iso_date_shape,
        )
        stale_candidate = or_(
            models.Trip.date <= today_str,
            and_(
                uses_created_at,
                or_(
                    and_(
                        models.Trip.status == "in_progress",
                        models.Trip.created_at <= in_progress_cutoff,
                    ),
                    and_(
                        models.Trip.status != "in_progress",
                        models.Trip.created_at <= created_cutoff,
                    ),
                ),
            ),
        )
        candidate_trips = (
            db.query(models.Trip)
            .filter(
                models.Trip.status.in_(["active", "scheduled", "matched", "in_progress"]),
                stale_candidate,
            )
            .all()
        )

        stale_driver_completed: list[models.Trip] = []
        stale_driver_cancelled: list[models.Trip] = []
        stale_passenger_cancelled: list[models.Trip] = []

        driver_candidate_ids = [t.id for t in candidate_trips if t.role == "driver"]
        driver_ids_with_requests: set[int] = set()
        if driver_candidate_ids:
            req_trip_rows = (
                db.query(models.TripRequest.trip_id)
                .filter(
                    models.TripRequest.trip_id.in_(driver_candidate_ids),
                    models.TripRequest.status.in_(["accepted", "completed"]),
                )
                .distinct()
                .all()
            )
            driver_ids_with_requests = {row[0] for row in req_trip_rows if row[0]}

        for trip in candidate_trips:
            buffer_hours = 12 if trip.status == "in_progress" else 4
            trip_dt = _get_trip_datetime(trip)

            is_stale = False
            if trip_dt:
                if now_bishkek - trip_dt >= timedelta(hours=buffer_hours):
                    is_stale = True
            elif trip.created_at:
                created_utc = (
                    trip.created_at
                    if trip.created_at.tzinfo
                    else trip.created_at.replace(tzinfo=timezone.utc)
                )
                if now_utc - created_utc >= timedelta(hours=buffer_hours):
                    is_stale = True
            elif trip.date and trip.date < now_bishkek.date().isoformat():
                is_stale = True

            if not is_stale:
                continue

            if trip.role == "driver":
                has_passengers = bool(trip.seats_taken and trip.seats_taken > 0) or (
                    trip.id in driver_ids_with_requests
                )
                if has_passengers:
                    stale_driver_completed.append(trip)
                else:
                    stale_driver_cancelled.append(trip)
            else:
                stale_passenger_cancelled.append(trip)

        driver_lock_ids = [t.id for t in stale_driver_completed] + [t.id for t in stale_driver_cancelled]
        passenger_lock_ids = [t.id for t in stale_passenger_cancelled]
        if driver_lock_ids:
            accepted_p_rows = (
                db.query(models.TripRequest.requester_trip_id)
                .filter(
                    models.TripRequest.trip_id.in_(driver_lock_ids),
                    models.TripRequest.status == "accepted",
                    models.TripRequest.requester_trip_id.isnot(None),
                )
                .all()
            )
            passenger_lock_ids.extend(r[0] for r in accepted_p_rows if r[0])

        # Lock recurring drivers BEFORE trip rows to respect global lock order:
        # user -> driver_trip -> passenger_trip -> trip_requests.
        recurring_driver_ids = [
            t.user_id
            for t in stale_driver_completed + stale_driver_cancelled
            if t.recurrence_days and t.user_id is not None
        ]
        if recurring_driver_ids:
            lock_user_rows(db, recurring_driver_ids)

        locked_trips = lock_trip_rows(
            db,
            driver_ids=driver_lock_ids,
            passenger_ids=passenger_lock_ids,
        )
        locked_ids_with_requests: set[int] = set()
        if driver_lock_ids:
            locked_req_rows = (
                db.query(models.TripRequest.trip_id)
                .filter(
                    models.TripRequest.trip_id.in_(driver_lock_ids),
                    models.TripRequest.status.in_(["accepted", "completed"]),
                )
                .distinct()
                .all()
            )
            locked_ids_with_requests = {row[0] for row in locked_req_rows if row[0]}

        reclassified_completed = []
        reclassified_cancelled = []
        for t in stale_driver_completed + stale_driver_cancelled:
            locked = locked_trips.get(t.id)
            if not locked or locked.status not in ("active", "scheduled", "matched", "in_progress"):
                continue
            has_pax_locked = bool(locked.seats_taken and locked.seats_taken > 0) or (
                locked.id in locked_ids_with_requests
            )
            if has_pax_locked:
                reclassified_completed.append(locked)
            else:
                reclassified_cancelled.append(locked)

        stale_driver_completed = reclassified_completed
        stale_driver_cancelled = reclassified_cancelled
        stale_passenger_cancelled = [
            locked_trips[t.id]
            for t in stale_passenger_cancelled
            if t.id in locked_trips and locked_trips[t.id].status in ("active", "scheduled", "matched", "in_progress")
        ]

        for d_trip in stale_driver_completed:
            d_trip.status = "completed"
            stale_trip_ids_to_clear.add(d_trip.id)
            stats["completed_driver_trips"] += 1

            accepted_reqs = (
                db.query(models.TripRequest)
                .filter(
                    models.TripRequest.trip_id == d_trip.id,
                    models.TripRequest.status == "accepted",
                )
                .all()
            )
            for req in accepted_reqs:
                req.status = "completed"
                if req.requester_trip_id:
                    p_trip = (
                        db.query(models.Trip)
                        .filter(models.Trip.id == req.requester_trip_id)
                        .first()
                    )
                    if p_trip:
                        stale_trip_ids_to_clear.add(p_trip.id)
                        if p_trip.status not in ("completed", "cancelled"):
                            p_trip.status = "completed"

            pending_reqs = (
                db.query(models.TripRequest)
                .filter(
                    models.TripRequest.trip_id == d_trip.id,
                    models.TripRequest.status == "pending",
                )
                .all()
            )
            for p_req in pending_reqs:
                p_req.status = "declined"
                stats["declined_stale_requests"] += 1

            if d_trip.recurrence_days:
                schedule_next_recurring_trip(db, d_trip, get_bishkek_today_str())

        for d_trip in stale_driver_cancelled:
            d_trip.status = "cancelled"
            stale_trip_ids_to_clear.add(d_trip.id)
            stats["cancelled_driver_trips"] += 1

            pending_reqs = (
                db.query(models.TripRequest)
                .filter(
                    models.TripRequest.trip_id == d_trip.id,
                    models.TripRequest.status == "pending",
                )
                .all()
            )
            for p_req in pending_reqs:
                p_req.status = "declined"
                stats["declined_stale_requests"] += 1

        for p_trip in stale_passenger_cancelled:
            was_accepted = (
                db.query(models.TripRequest)
                .filter(
                    models.TripRequest.requester_trip_id == p_trip.id,
                    models.TripRequest.status.in_(["accepted", "completed"]),
                )
                .first()
            )
            if was_accepted:
                continue

            p_trip.status = "cancelled"
            stale_trip_ids_to_clear.add(p_trip.id)
            stats["cancelled_passenger_trips"] += 1

            out_pending = (
                db.query(models.TripRequest)
                .filter(
                    models.TripRequest.requester_trip_id == p_trip.id,
                    models.TripRequest.status == "pending",
                )
                .all()
            )
            for req in out_pending:
                req.status = "declined"
                stats["declined_stale_requests"] += 1

        db.commit()
    except Exception:
        db.rollback()
        logger.exception("[cleanup_stale_trips] Transaction failed")
        raise

    # Run legacy pruning and expired auth cleanup in separate transactions so
    # row locks never invert the stale-trip lock order (driver -> passenger).
    try:
        cutoff_date = (now_bishkek - timedelta(days=14)).date().isoformat()
        cutoff_utc = (now_utc - timedelta(days=14)).replace(tzinfo=None)

        has_chat = (
            db.query(models.ChatMessage.id)
            .filter(models.ChatMessage.trip_id == models.Trip.id)
            .exists()
        )
        has_review = (
            db.query(models.Review.id)
            .filter(models.Review.trip_id == models.Trip.id)
            .exists()
        )
        has_inquiry = (
            db.query(models.TripInquiry.id)
            .filter(models.TripInquiry.trip_id == models.Trip.id)
            .exists()
        )
        has_report = (
            db.query(models.AbuseReport.id)
            .filter(models.AbuseReport.trip_id == models.Trip.id)
            .exists()
        )
        base_legacy_filter = (
            models.Trip.status == "cancelled",
            (
                (
                    models.Trip.date.is_not(None)
                    & (models.Trip.date != "")
                    & (models.Trip.date < cutoff_date)
                )
                | (
                    or_(models.Trip.date.is_(None), models.Trip.date == "")
                    & models.Trip.created_at.is_not(None)
                    & (models.Trip.created_at < cutoff_utc)
                )
            ),
            ~has_chat,
            ~has_review,
            ~has_inquiry,
            ~has_report,
        )
        legacy_trips = (
            db.query(models.Trip)
            .filter(*base_legacy_filter, models.Trip.role == "driver")
            .order_by(models.Trip.id.asc())
            .with_for_update(skip_locked=True)
            .limit(50)
            .all()
        )
        legacy_trips.extend(
            db.query(models.Trip)
            .filter(*base_legacy_filter, models.Trip.role != "driver")
            .order_by(models.Trip.id.asc())
            .with_for_update(skip_locked=True)
            .limit(50)
            .all()
        )

        if legacy_trips:
            legacy_ids = [t.id for t in legacy_trips]
            chat_trip_ids = {
                m.trip_id
                for m in db.query(models.ChatMessage.trip_id)
                .filter(models.ChatMessage.trip_id.in_(legacy_ids))
                .all()
            }
            review_trip_ids = {
                r.trip_id
                for r in db.query(models.Review.trip_id)
                .filter(models.Review.trip_id.in_(legacy_ids))
                .all()
            }
            inquiry_trip_ids = {
                q.trip_id
                for q in db.query(models.TripInquiry.trip_id)
                .filter(models.TripInquiry.trip_id.in_(legacy_ids))
                .all()
            }
            report_trip_ids = {
                r.trip_id
                for r in db.query(models.AbuseReport.trip_id)
                .filter(models.AbuseReport.trip_id.in_(legacy_ids))
                .all()
            }
            safe_to_delete = [
                tid
                for tid in legacy_ids
                if tid not in chat_trip_ids
                and tid not in review_trip_ids
                and tid not in inquiry_trip_ids
                and tid not in report_trip_ids
            ]
            if safe_to_delete:
                db.query(models.TripRequest).filter(
                    models.TripRequest.trip_id.in_(safe_to_delete)
                    | models.TripRequest.requester_trip_id.in_(safe_to_delete)
                ).delete(synchronize_session=False)
                deleted_count = (
                    db.query(models.Trip)
                    .filter(
                        models.Trip.id.in_(safe_to_delete),
                        models.Trip.status == "cancelled",
                    )
                    .delete(synchronize_session=False)
                )
                stats["pruned_legacy_trips"] = deleted_count
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("[cleanup_stale_trips] Legacy prune failed")

    # Bounded global purge of expired auth artifacts using Sprint 7 indexes.
    try:
        auth_cutoff = now_utc - timedelta(days=1)
        expired_sessions = [
            row[0]
            for row in db.query(models.RefreshSession.id)
            .filter(models.RefreshSession.expires_at < auth_cutoff)
            .limit(500)
            .all()
        ]
        if expired_sessions:
            db.query(models.RefreshSession).filter(
                models.RefreshSession.id.in_(expired_sessions)
            ).delete(synchronize_session=False)

        expired_codes = [
            row[0]
            for row in db.query(models.LoginCode.id)
            .filter(models.LoginCode.expires_at < auth_cutoff)
            .limit(500)
            .all()
        ]
        if expired_codes:
            db.query(models.LoginCode).filter(
                models.LoginCode.id.in_(expired_codes)
            ).delete(synchronize_session=False)

        expired_challenges = [
            row[0]
            for row in db.query(models.TelegramAuthChallenge.id)
            .filter(models.TelegramAuthChallenge.expires_at < auth_cutoff)
            .limit(500)
            .all()
        ]
        if expired_challenges:
            db.query(models.TelegramAuthChallenge).filter(
                models.TelegramAuthChallenge.id.in_(expired_challenges)
            ).delete(synchronize_session=False)

        expired_sms = [
            row[0]
            for row in db.query(models.SmsCode.id)
            .filter(models.SmsCode.expires_at < auth_cutoff)
            .limit(500)
            .all()
        ]
        if expired_sms:
            db.query(models.SmsCode).filter(
                models.SmsCode.id.in_(expired_sms)
            ).delete(synchronize_session=False)
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("[cleanup_stale_trips] Expired auth cleanup failed")

    for trip_id in stale_trip_ids_to_clear:
        clear_trip_locations(trip_id)

    return stats


def _expired_trip_date_filter(cutoff_date: str, cutoff_dt: datetime):
    """Match expired terminal trips cleanly without treating empty date '' as < cutoff."""
    return or_(
        and_(
            models.Trip.date.isnot(None),
            models.Trip.date != "",
            models.Trip.date < cutoff_date,
        ),
        and_(
            or_(models.Trip.date.is_(None), models.Trip.date == ""),
            models.Trip.created_at < cutoff_dt,
        ),
    )


def apply_data_retention(db: Session) -> dict[str, int]:
    """Delete expired chat, reviews and external photos, and clear coordinates.

    Disabled unless ``RETENTION_ENABLED`` is truthy, so deploying without an
    explicit retention decision never deletes data. When enabled, only
    terminal trips (including ``passenger_cancelled``) are touched: chat older
    than ``RETENTION_CHAT_DAYS`` (default 90), reviews older than
    ``RETENTION_REVIEW_DAYS`` (default 365), and coordinates older than
    ``RETENTION_GEODATA_DAYS`` (default 30). Legacy reviews without a trip_id
    have no timestamp, so they are removed on the first enabled run. Photo URLs
    of anonymized accounts (``phone`` starts with ``deleted_``) are cleared
    because those profiles no longer exist. Active trips and active profiles are
    kept.
    """
    stats = {
        "deleted_chat_messages": 0,
        "cleared_trip_locations": 0,
        "deleted_reviews": 0,
        "cleared_account_photos": 0,
        "deleted_funnel_events": 0,
        "deleted_audit_logs": 0,
    }
    if not retention_enabled():
        return stats

    now_bishkek = get_bishkek_now()
    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    chat_days = _retention_days("RETENTION_CHAT_DAYS", RETENTION_CHAT_DAYS_DEFAULT)
    geo_days = _retention_days("RETENTION_GEODATA_DAYS", RETENTION_GEODATA_DAYS_DEFAULT)
    review_days = _retention_days("RETENTION_REVIEW_DAYS", RETENTION_REVIEW_DAYS_DEFAULT)
    funnel_days = _retention_days("RETENTION_FUNNEL_DAYS", RETENTION_FUNNEL_DAYS_DEFAULT)
    audit_days = _retention_days("RETENTION_AUDIT_DAYS", 365)
    chat_cutoff = (now_bishkek - timedelta(days=chat_days)).date().isoformat()
    chat_cutoff_dt = now_utc - timedelta(days=chat_days)
    geo_cutoff = (now_bishkek - timedelta(days=geo_days)).date().isoformat()
    geo_cutoff_dt = now_utc - timedelta(days=geo_days)
    review_cutoff = (now_bishkek - timedelta(days=review_days)).date().isoformat()
    review_cutoff_dt = now_utc - timedelta(days=review_days)
    funnel_cutoff = (now_bishkek - timedelta(days=funnel_days)).date().isoformat()
    audit_cutoff_dt = now_utc - timedelta(days=audit_days)

    try:
        expired_chat_trips = select(models.Trip.id).where(
            models.Trip.status.in_(TERMINAL_TRIP_STATUSES),
            _expired_trip_date_filter(chat_cutoff, chat_cutoff_dt),
        )
        while True:
            expired_chat_ids = [
                row[0]
                for row in db.query(models.ChatMessage.id)
                .filter(models.ChatMessage.trip_id.in_(expired_chat_trips))
                .limit(1000)
                .all()
            ]
            if not expired_chat_ids:
                break
            stats["deleted_chat_messages"] += (
                db.query(models.ChatMessage)
                .filter(models.ChatMessage.id.in_(expired_chat_ids))
                .delete(synchronize_session=False)
            )
            db.commit()

        expired_review_trips = select(models.Trip.id).where(
            models.Trip.status.in_(TERMINAL_TRIP_STATUSES),
            _expired_trip_date_filter(review_cutoff, review_cutoff_dt),
        )
        while True:
            batch_reviews = (
                db.query(models.Review.id, models.Review.user_id)
                .filter(
                    or_(
                        models.Review.trip_id.in_(expired_review_trips),
                        models.Review.trip_id.is_(None),
                    )
                )
                .order_by(models.Review.id.asc())
                .limit(1000)
                .all()
            )
            if not batch_reviews:
                break
            batch_review_ids = [row[0] for row in batch_reviews]
            reviewed_user_ids = sorted(
                {row[1] for row in batch_reviews if row[1] is not None}
            )
            # Lock rated users before deleting ONLY this batch of review IDs so a
            # concurrent review insert on an old trip cannot desync trust_rating.
            locked_users = lock_user_rows(db, reviewed_user_ids)
            stats["deleted_reviews"] += (
                db.query(models.Review)
                .filter(models.Review.id.in_(batch_review_ids))
                .delete(synchronize_session=False)
            )
            for user_id in reviewed_user_ids:
                total, count = (
                    db.query(
                        func.coalesce(func.sum(models.Review.rating), 0),
                        func.count(models.Review.rating),
                    )
                    .filter(
                        models.Review.user_id == user_id,
                        models.Review.rating.isnot(None),
                    )
                    .one()
                )
                rated_user = locked_users.get(user_id)
                if rated_user is not None:
                    rated_user.trust_rating = (
                        round(float(total) / count, 1) if count else 5.0
                    )
            db.commit()

        stats["cleared_account_photos"] = (
            db.query(models.User)
            .filter(
                models.User.phone.like("deleted_%"),
                or_(
                    models.User.photo.isnot(None),
                    models.User.car_photo.isnot(None),
                ),
            )
            .update(
                {
                    models.User.photo: None,
                    models.User.car_photo: None,
                },
                synchronize_session=False,
            )
        )
        db.commit()

        while True:
            geo_batch_ids = [
                row[0]
                for row in db.query(models.Trip.id)
                .filter(
                    models.Trip.status.in_(TERMINAL_TRIP_STATUSES),
                    _expired_trip_date_filter(geo_cutoff, geo_cutoff_dt),
                    or_(
                        models.Trip.origin_lat.isnot(None),
                        models.Trip.origin_lng.isnot(None),
                        models.Trip.dest_lat.isnot(None),
                        models.Trip.dest_lng.isnot(None),
                    ),
                )
                .limit(1000)
                .all()
            ]
            if not geo_batch_ids:
                break
            stats["cleared_trip_locations"] += (
                db.query(models.Trip)
                .filter(models.Trip.id.in_(geo_batch_ids))
                .update(
                    {
                        models.Trip.origin_lat: None,
                        models.Trip.origin_lng: None,
                        models.Trip.dest_lat: None,
                        models.Trip.dest_lng: None,
                    },
                    synchronize_session=False,
                )
            )
            db.commit()

        while True:
            funnel_batch_ids = [
                row[0]
                for row in db.query(models.FunnelEvent.id)
                .filter(models.FunnelEvent.day < funnel_cutoff)
                .limit(1000)
                .all()
            ]
            if not funnel_batch_ids:
                break
            stats["deleted_funnel_events"] += (
                db.query(models.FunnelEvent)
                .filter(models.FunnelEvent.id.in_(funnel_batch_ids))
                .delete(synchronize_session=False)
            )
            db.commit()

        while True:
            audit_batch_ids = [
                row[0]
                for row in db.query(models.AuditLog.id)
                .filter(models.AuditLog.created_at < audit_cutoff_dt)
                .limit(1000)
                .all()
            ]
            if not audit_batch_ids:
                break
            stats["deleted_audit_logs"] += (
                db.query(models.AuditLog)
                .filter(models.AuditLog.id.in_(audit_batch_ids))
                .delete(synchronize_session=False)
            )
            db.commit()
    except Exception:
        db.rollback()
        logger.exception("[Retention] Transaction failed")
        raise

    return stats


def _delivered_recipients(trip: models.Trip) -> set[str]:
    """Return recipient keys already notified for this trip's reminder."""
    raw = trip.reminder_delivered_to
    if not raw:
        return set()
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        logger.warning(
            "[Reminder] Invalid reminder_delivered_to for trip_id=%s", trip.id
        )
        return set()
    if not isinstance(parsed, list):
        logger.warning(
            "[Reminder] reminder_delivered_to is not a list for trip_id=%s", trip.id
        )
        return set()
    return {item for item in parsed if isinstance(item, str)}


def _collect_due_reminders() -> list[tuple[int, datetime, list[tuple[int, str, str, str]]]]:
    """Collect due reminders and return each claim token with pending messages.

    The claim is a UTC timestamp stored on the trip. Returning it lets the
    sender settle only its own claim, so a worker that was stalled past the
    TTL cannot mark a newer worker's retry as delivered. Recipients recorded
    by an earlier partial attempt are skipped, so a retry does not notify
    people whose message was already delivered.
    """
    now = get_bishkek_now()
    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    claim_cutoff = now_utc - REMINDER_CLAIM_TTL
    window_from = now + timedelta(minutes=50)
    window_to = now + timedelta(minutes=70)
    candidate_dates = list({window_from.date().isoformat(), window_to.date().isoformat()})

    due: list[tuple[int, datetime, list[tuple[int, str, str, str]]]] = []
    with SessionLocal() as db:
        claimable = or_(
            models.Trip.reminder_claimed_at.is_(None),
            models.Trip.reminder_claimed_at < claim_cutoff,
        )
        trips = (
            db.query(models.Trip)
            .filter(
                models.Trip.status.in_(["active", "scheduled", "matched"]),
                models.Trip.date.in_(candidate_dates),
                models.Trip.reminder_sent == False,  # noqa: E712
                claimable,
            )
            .all()
        )

        # Snapshot plain scalars before committing inside the loop so SQLAlchemy's
        # expire_on_commit=True does not trigger N+1 attribute reloads on subsequent trips.
        trip_snapshots = [
            (
                t.id,
                t.user_id,
                t.role,
                t.origin,
                t.destination,
                t.time,
                t.date,
                _delivered_recipients(t),
            )
            for t in trips
        ]

        for (
            trip_id,
            owner_id,
            trip_role,
            trip_origin,
            trip_destination,
            trip_time,
            trip_date,
            delivered_to,
        ) in trip_snapshots:
            if not trip_date or not trip_time:
                continue
            try:
                t_year, t_month, t_day = map(int, trip_date.split("-"))
                tm = parse_time_minutes(trip_time)
                if tm is None:
                    continue
                t_hour, t_min = divmod(tm, 60)
                trip_dt = datetime(t_year, t_month, t_day, t_hour, t_min, tzinfo=BISHKEK_TZ)
            except (ValueError, AttributeError):
                continue

            if not (window_from <= trip_dt <= window_to):
                continue

            # Atomically claim this trip across workers before sending reminders.
            # The timestamp is the claim token used by _settle_reminder_claim.
            claimed = (
                db.query(models.Trip)
                .filter(
                    models.Trip.id == trip_id,
                    models.Trip.status.in_(("active", "scheduled", "matched")),
                    models.Trip.reminder_sent == False,  # noqa: E712
                    or_(
                        models.Trip.reminder_claimed_at.is_(None),
                        models.Trip.reminder_claimed_at < claim_cutoff,
                    ),
                )
                .update(
                    {models.Trip.reminder_claimed_at: now_utc},
                    synchronize_session=False,
                )
            )
            db.commit()
            if claimed != 1:
                continue
            refreshed_trip = db.get(models.Trip, trip_id)
            if refreshed_trip is not None:
                delivered_to = _delivered_recipients(refreshed_trip)

            messages: list[tuple[int, str, str, str]] = []
            driver_user = (
                db.query(models.User).filter(models.User.id == owner_id).first()
            )
            accepted = (
                db.query(models.TripRequest)
                .filter(
                    models.TripRequest.trip_id == trip_id,
                    models.TripRequest.status == "accepted",
                )
                .all()
            )
            passenger_ids = [r.requester_id for r in accepted if r.requester_id]
            passengers_by_id = (
                {
                    u.id: u
                    for u in db.query(models.User)
                    .filter(models.User.id.in_(passenger_ids))
                    .all()
                }
                if passenger_ids
                else {}
            )

            # Batch-load Telegram bindings for all due trip participants to avoid
            # N+1 LIKE queries and mid-loop commits on the reminder session.
            participant_users = [
                u for u in (driver_user, *passengers_by_id.values()) if u and u.phone
            ]
            raw_phones = {u.phone for u in participant_users}
            norm_digits = {
                normalized
                for u in participant_users
                if (normalized := models.normalize_phone_digits(u.phone))
            }
            chat_id_by_phone: dict[str, int] = {}
            chat_id_by_digits: dict[str, int] = {}
            if raw_phones or norm_digits:
                binding_filters = []
                if raw_phones:
                    binding_filters.append(models.TelegramBinding.phone.in_(raw_phones))
                if norm_digits:
                    binding_filters.append(models.TelegramBinding.phone_normalized.in_(norm_digits))
                for binding in (
                    db.query(models.TelegramBinding)
                    .filter(or_(*binding_filters))
                    .all()
                ):
                    if binding.chat_id is None:
                        continue
                    if binding.phone:
                        chat_id_by_phone[binding.phone] = binding.chat_id
                    if binding.phone_normalized:
                        chat_id_by_digits[binding.phone_normalized] = binding.chat_id

            def _resolve_chat_id_cached(
                phone: Optional[str],
                by_phone: dict[str, int] = chat_id_by_phone,
                by_digits: dict[str, int] = chat_id_by_digits,
            ) -> Optional[int]:
                if not phone:
                    return None
                cid = by_phone.get(phone)
                if cid is not None:
                    return cid
                digits = "".join(ch for ch in phone if ch.isdigit())
                if digits and digits in by_digits:
                    return by_digits[digits]
                return None

            driver_key = f"driver:{owner_id}"
            if driver_user and driver_key not in delivered_to:
                driver_chat_id = _resolve_chat_id_cached(driver_user.phone)
                if driver_chat_id:
                    # A passenger trip is owned by a passenger; the reminder
                    # must not label its owner as the driver.
                    is_driver_trip = trip_role == "driver"
                    owner_role = "Водитель" if is_driver_trip else "Пассажир"
                    owner_emoji = "🚘" if is_driver_trip else "🤺"
                    msg = (
                        f"🚗 *Напоминание о поездке!*\n\n"
                        f"До отправления остался примерно *час*.\n"
                        f"↘️ {auth.escape_telegram_markdown(trip_origin)}\n"
                        f"↗️ {auth.escape_telegram_markdown(trip_destination)}\n"
                        f"🕕 {trip_time} — {trip_date}\n\n"
                        f"Роль: *{owner_role}* {owner_emoji}"
                    )
                    messages.append(
                        (driver_chat_id, msg, f"driver trip_id={trip_id}", driver_key)
                    )

            for req in accepted:
                passenger = passengers_by_id.get(req.requester_id)
                if not passenger:
                    continue
                passenger_key = f"passenger:{passenger.id}"
                if passenger_key in delivered_to:
                    continue
                passenger_chat_id = _resolve_chat_id_cached(passenger.phone)
                if not passenger_chat_id:
                    continue

                car_info = ""
                if driver_user and driver_user.car_model:
                    car_info = f"🚙 {auth.escape_telegram_markdown(driver_user.car_model)}"
                    if driver_user.car_color:
                        car_info += f" · {auth.escape_telegram_markdown(driver_user.car_color)}"
                    if driver_user.car_plate:
                        car_info += f" `{auth.escape_telegram_markdown(driver_user.car_plate)}`"
                    car_info = f"\n{car_info}"

                driver_name_safe = (
                    auth.escape_telegram_markdown(driver_user.name)
                    if driver_user
                    else "Неизвестно"
                )
                msg = (
                    f"🚗 *Напоминание о поездке!*\n\n"
                    f"До отправления остался примерно *час*.\n"
                    f"↘️ {auth.escape_telegram_markdown(trip_origin)}\n"
                    f"↗️ {auth.escape_telegram_markdown(trip_destination)}\n"
                    f"🕕 {trip_time} — {trip_date}\n"
                    f"👤 Водитель: *{driver_name_safe}*"
                    f"{car_info}\n\n"
                    f"Роль: *Пассажир* 🤺"
                )
                messages.append(
                    (
                        passenger_chat_id,
                        msg,
                        f"passenger user_id={passenger.id} trip_id={trip_id}",
                        passenger_key,
                    )
                )

            due.append((trip_id, now_utc, messages))
    return due


def _record_reminder_delivery(
    trip_id: int,
    claimed_at: datetime,
    recipient_key: str,
) -> bool:
    """Persist one delivered recipient under the current claim.

    A partial failure releases the claim for a retry, but this record keeps
    the retry from notifying recipients whose message already went out.
    """
    with SessionLocal() as db:
        trip = (
            db.query(models.Trip)
            .filter(
                models.Trip.id == trip_id,
                models.Trip.reminder_sent == False,  # noqa: E712
                models.Trip.reminder_claimed_at == claimed_at,
            )
            .with_for_update()
            .first()
        )
        if trip is None:
            return False
        delivered_to = _delivered_recipients(trip)
        if recipient_key in delivered_to:
            return True
        delivered_to.add(recipient_key)
        trip.reminder_delivered_to = json.dumps(sorted(delivered_to))
        db.commit()
    return True


_MAX_REMINDER_ATTEMPTS = 5
_REMINDER_INLINE_RETRY_MAX_SECONDS = 10.0
_reminder_rate_limit_until = 0.0


def reset_reminder_backoff() -> None:
    """Clear Telegram 429 cooldown state (used by tests)."""
    global _reminder_rate_limit_until
    _reminder_rate_limit_until = 0.0


def _set_reminder_backoff(retry_after_seconds: float) -> None:
    global _reminder_rate_limit_until
    until = time.monotonic() + max(1.0, float(retry_after_seconds))
    if until > _reminder_rate_limit_until:
        _reminder_rate_limit_until = until


def _settle_reminder_claim(
    trip_id: int,
    claimed_at: datetime,
    *,
    delivered: bool,
) -> bool:
    """Mark a reminder delivered or release its claim for a bounded retry.

    Delivery is at-least-once: a crash after Telegram accepted a message but
    before this update can retry it after REMINDER_CLAIM_TTL. The alternative,
    marking before sending, loses the reminder permanently. On a full delivery
    (or after _MAX_REMINDER_ATTEMPTS transient cycles) the per-recipient record
    is cleared; on a bounded partial failure it is kept so the retry only
    notifies the remaining recipients.
    """
    with SessionLocal() as db:
        if delivered:
            updated = (
                db.query(models.Trip)
                .filter(
                    models.Trip.id == trip_id,
                    models.Trip.reminder_sent == False,  # noqa: E712
                    models.Trip.reminder_claimed_at == claimed_at,
                )
                .update(
                    {
                        models.Trip.reminder_claimed_at: None,
                        models.Trip.reminder_sent: True,
                        models.Trip.reminder_delivered_to: None,
                    },
                    synchronize_session=False,
                )
            )
            db.commit()
            return updated == 1

        trip = (
            db.query(models.Trip)
            .filter(
                models.Trip.id == trip_id,
                models.Trip.reminder_sent == False,  # noqa: E712
                models.Trip.reminder_claimed_at == claimed_at,
            )
            .with_for_update()
            .first()
        )
        if trip is None:
            return False

        items = _delivered_recipients(trip)
        attempts = 0
        non_attempt_items: set[str] = set()
        for entry in items:
            if entry.startswith("__attempt__:"):
                try:
                    attempts = max(attempts, int(entry.split(":", 1)[1]))
                except ValueError:
                    pass
            else:
                non_attempt_items.add(entry)
        attempts += 1
        trip.reminder_claimed_at = None
        if attempts >= _MAX_REMINDER_ATTEMPTS:
            trip.reminder_sent = True
            trip.reminder_delivered_to = None
        else:
            non_attempt_items.add(f"__attempt__:{attempts}")
            trip.reminder_delivered_to = json.dumps(sorted(non_attempt_items))
        db.commit()
        return True


async def _deliver_reminder_messages(
    trip_id: int,
    claimed_at: datetime,
    messages: list[tuple[int, str, str, str]],
) -> bool:
    """Send one trip's pending reminders; respect Telegram 429 retry_after and claim loss."""
    delivered = True
    for chat_id, msg, label, recipient_key in messages:
        if hasattr(auth, "consume_telegram_permanent_error"):
            auth.consume_telegram_permanent_error()
        if hasattr(auth, "consume_telegram_retry_after"):
            auth.consume_telegram_retry_after()

        sent = await auth.send_telegram_message(chat_id, msg)
        retry_after = (
            auth.consume_telegram_retry_after()
            if not sent and hasattr(auth, "consume_telegram_retry_after")
            else None
        )
        if retry_after is not None:
            _set_reminder_backoff(retry_after)
            if retry_after <= _REMINDER_INLINE_RETRY_MAX_SECONDS:
                logger.warning(
                    "[Reminder] Telegram 429 for %s; sleeping %.1fs before single retry",
                    label,
                    retry_after,
                )
                await asyncio.sleep(retry_after)
                if hasattr(auth, "consume_telegram_permanent_error"):
                    auth.consume_telegram_permanent_error()
                sent = await auth.send_telegram_message(chat_id, msg)
                if not sent and hasattr(auth, "consume_telegram_retry_after"):
                    second_retry = auth.consume_telegram_retry_after()
                    if second_retry is not None:
                        _set_reminder_backoff(second_retry)
                        logger.warning(
                            "[Reminder] Repeated 429 for %s; pausing batch for %.1fs",
                            label,
                            second_retry,
                        )
                        return False
            else:
                logger.warning(
                    "[Reminder] Telegram 429 (%.1fs) for %s; deferring remaining recipients",
                    retry_after,
                    label,
                )
                return False

        permanent_fail = (
            not sent
            and hasattr(auth, "consume_telegram_permanent_error")
            and auth.consume_telegram_permanent_error()
        )
        if not sent:
            if permanent_fail:
                logger.warning("[Reminder] Permanent delivery failure %s; skipping retries", label)
            else:
                delivered = False
                logger.warning("[Reminder] Delivery failed %s", label)
                continue
        else:
            logger.info("[Reminder] Notified %s", label)
        recorded = await asyncio.to_thread(
            _record_reminder_delivery,
            trip_id,
            claimed_at,
            recipient_key,
        )
        if not recorded:
            # Another worker reclaimed the trip. Continuing would duplicate the
            # messages that worker is already sending.
            logger.warning("[Reminder] Lost claim while recording %s", label)
            return False
    return delivered


async def reminder_loop() -> None:
    """Send 1-hour-before Telegram reminders without holding DB sessions open across HTTP."""
    while True:
        await asyncio.sleep(60)
        if time.monotonic() < _reminder_rate_limit_until:
            continue
        try:
            due_trips = await asyncio.to_thread(_collect_due_reminders)
            if due_trips:
                sem = asyncio.Semaphore(5)

                async def _send_and_settle(
                    trip_id: int,
                    claimed_at: datetime,
                    messages: list[tuple[int, str, str, str]],
                    limiter: asyncio.Semaphore = sem,
                ) -> None:
                    if time.monotonic() < _reminder_rate_limit_until:
                        await asyncio.to_thread(
                            _settle_reminder_claim,
                            trip_id,
                            claimed_at,
                            delivered=False,
                        )
                        return
                    async with limiter:
                        if time.monotonic() < _reminder_rate_limit_until:
                            await asyncio.to_thread(
                                _settle_reminder_claim,
                                trip_id,
                                claimed_at,
                                delivered=False,
                            )
                            return
                        delivered = await _deliver_reminder_messages(
                            trip_id, claimed_at, messages
                        )
                        await asyncio.to_thread(
                            _settle_reminder_claim,
                            trip_id,
                            claimed_at,
                            delivered=delivered,
                        )

                await asyncio.gather(
                    *(
                        _send_and_settle(trip_id, claimed_at, messages)
                        for trip_id, claimed_at, messages in due_trips
                    )
                )
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.warning("[Reminder] Loop error: %s", type(exc).__name__)


def _try_acquire_maintenance_lease(name: str, ttl_seconds: int) -> bool:
    """Acquire a short Redis lease; fail closed if Redis is configured but down."""
    import realtime

    client = realtime._publish_client
    if client is None:
        return True
    try:
        return bool(
            client.set(
                f"birge:maint:{name}_lock",
                "1",
                nx=True,
                ex=max(1, int(ttl_seconds)),
            )
        )
    except Exception as exc:
        # A transient Redis error must not make every web worker run the same
        # cleanup concurrently. The next loop iteration retries the lease.
        logger.warning(
            "[Maintenance] Lease %s unavailable: %s",
            name,
            type(exc).__name__,
        )
        return False


def _try_acquire_cleanup_lease() -> bool:
    return _try_acquire_maintenance_lease(
        "stale_cleanup",
        STALE_CLEANUP_LEASE_SECONDS,
    )


def _run_periodic_cleanup_if_leader() -> dict[str, int]:
    if not _try_acquire_cleanup_lease():
        return {}
    with database.SessionLocal() as db:
        return cleanup_stale_trips(db)


def run_cleanup_if_leader() -> dict[str, int]:
    """Run startup cleanup only on the worker that owns the maintenance lease."""
    return _run_periodic_cleanup_if_leader()


def run_retention_if_leader() -> dict[str, int]:
    """Apply data retention only in the worker that owns the daily lease."""
    if not retention_enabled():
        return {}
    if not _try_acquire_maintenance_lease("retention", RETENTION_LEASE_SECONDS):
        return {}
    with database.SessionLocal() as db:
        return apply_data_retention(db)


async def stale_cleanup_loop() -> None:
    """Periodic stale-trip cleanup loop (every 15 minutes)."""
    while True:
        try:
            await asyncio.sleep(STALE_CLEANUP_LEASE_SECONDS)
            stats = await asyncio.to_thread(_run_periodic_cleanup_if_leader)
            if stats and sum(stats.values()) > 0:
                logger.info("[AutoCleanup] Periodic cleanup completed: %s", stats)
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.warning("[AutoCleanup] Loop error: %s", type(exc).__name__)


async def retention_loop() -> None:
    """Hourly check that applies retention once per daily Redis lease."""
    while True:
        try:
            await asyncio.sleep(3600)
            stats = await asyncio.to_thread(run_retention_if_leader)
            if stats and sum(stats.values()) > 0:
                logger.info("[Retention] Applied: %s", stats)
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.warning("[Retention] Loop error: %s", type(exc).__name__)
