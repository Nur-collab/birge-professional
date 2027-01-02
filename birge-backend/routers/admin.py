"""Administrative endpoints for maintenance, moderation reports, and conversion funnel analytics."""
import asyncio
from datetime import datetime, timezone
import json
import logging
import os
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
import redis as redis_lib
from sqlalchemy import text
from sqlalchemy.orm import Session, joinedload

import models
import schemas
from analytics import build_funnel_summary
from config import REDIS_URL
from database import SessionLocal, get_db
from dependencies import get_current_admin, snapshot_user_ref
from live_locations import clear_live_location, clear_trip_locations
from realtime import publish_driver_event, publish_requester_event
from slo import get_slo_snapshot
from time_utils import get_bishkek_today_str
from trip_locks import (
    cancel_user_open_trips_and_bookings,
    lock_user_rows,
    open_trip_ids_for_live_cleanup,
)
from trip_maintenance import retention_enabled, run_cleanup_if_leader

router = APIRouter(prefix="/admin", tags=["admin"])
logger = logging.getLogger("birge.admin")


@router.post("/cleanup-trips")
def run_admin_cleanup(
    current_user: models.User = Depends(get_current_admin),
):
    """Force stale-trip cleanup by an allowlisted admin using the shared lease."""
    stats = run_cleanup_if_leader()
    if stats is None:
        raise HTTPException(status_code=409, detail="Cleanup is already running")
    return {"ok": True, "stats": stats}


@router.get("/reports", response_model=List[schemas.AbuseReportOut])
def list_abuse_reports(
    status: Optional[str] = Query(None, max_length=20),
    limit: int = Query(50, ge=1, le=200),
    current_user: models.User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """List submitted abuse reports for moderation review."""
    query = (
        db.query(models.AbuseReport)
        .options(
            joinedload(models.AbuseReport.reporter).defer(models.User.payment_details),
            joinedload(models.AbuseReport.target_user).defer(models.User.payment_details),
        )
        .order_by(models.AbuseReport.id.desc())
    )
    if status:
        query = query.filter(models.AbuseReport.status == status)
    reports = query.limit(limit).all()

    return [
        schemas.AbuseReportOut(
            id=r.id,
            reporter_id=r.reporter_id,
            reporter_name=r.reporter.name if r.reporter else None,
            target_user_id=r.target_user_id,
            target_name=r.target_user.name if r.target_user else None,
            trip_id=r.trip_id,
            reason=r.reason,
            details=r.details,
            status=r.status,
            admin_note=r.admin_note,
            target_is_blocked=bool(r.target_user.is_blocked) if r.target_user else False,
            created_at=r.created_at.isoformat() if r.created_at else None,
            resolved_at=r.resolved_at.isoformat() if r.resolved_at else None,
        )
        for r in reports
    ]


def _moderate_abuse_report_sync(
    db: Session,
    report_id: int,
    payload: schemas.AbuseReportModerationUpdate,
    actor_user: models.User,
) -> tuple[schemas.AbuseReportOut, list[tuple[int, str]], list[tuple[int, str]]]:
    """Run synchronous report moderation, user suspension, and trip cleanup on a worker thread."""
    # Look up target_user_id first so we lock User before AbuseReport (global lock order)
    # and avoid PostgreSQL's outer-join FOR UPDATE error on nullable reporter_id.
    report_meta = (
        db.query(models.AbuseReport.id, models.AbuseReport.target_user_id)
        .filter(models.AbuseReport.id == report_id)
        .first()
    )
    if not report_meta:
        raise HTTPException(status_code=404, detail="Report not found")

    locked_target: Optional[models.User] = None
    if payload.block_target is not None and report_meta.target_user_id is not None:
        if report_meta.target_user_id == actor_user.id and payload.block_target:
            raise HTTPException(status_code=400, detail="Cannot block yourself")
        locked_target = lock_user_rows(db, [report_meta.target_user_id]).get(
            report_meta.target_user_id
        )

    report = (
        db.query(models.AbuseReport)
        .options(
            joinedload(models.AbuseReport.reporter).defer(models.User.payment_details),
            joinedload(models.AbuseReport.target_user).defer(models.User.payment_details),
        )
        .filter(models.AbuseReport.id == report_id)
        .with_for_update(of=models.AbuseReport)
        .first()
    )
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")

    now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
    now_tz = datetime.now(timezone.utc)
    today = get_bishkek_today_str()
    report.status = payload.status
    if payload.admin_note is not None:
        report.admin_note = payload.admin_note.strip() or None
    report.reviewed_by = actor_user.id
    if payload.status in ("resolved", "dismissed"):
        report.resolved_at = now_naive

    requester_notifications: list[tuple[int, str]] = []
    driver_notifications: list[tuple[int, str]] = []
    cancelled_trips = 0
    released_bookings = 0
    own_open_trip_ids: set[int] = set()
    participant_trip_ids: set[int] = set()
    blocked_user_id: Optional[int] = None

    target = locked_target if locked_target is not None else report.target_user
    if payload.block_target is not None and target is not None:
        if target.id == actor_user.id and payload.block_target:
            raise HTTPException(status_code=400, detail="Cannot block yourself")
        if (target.phone or "").startswith("deleted_"):
            raise HTTPException(status_code=409, detail="Cannot change status of a deleted account")
        target.is_blocked = bool(payload.block_target)
        if payload.block_target:
            target.token_version = (target.token_version or 0) + 1
            db.query(models.RefreshSession).filter(
                models.RefreshSession.user_id == target.id,
                models.RefreshSession.revoked_at.is_(None),
            ).update({"revoked_at": now_tz}, synchronize_session=False)
            db.query(models.LoginCode).filter(
                models.LoginCode.user_id == target.id,
            ).delete(synchronize_session=False)
            db.query(models.PushSubscription).filter(
                models.PushSubscription.user_id == target.id,
            ).delete(synchronize_session=False)
            db.query(models.PushDeviceToken).filter(
                models.PushDeviceToken.user_id == target.id,
            ).delete(synchronize_session=False)
            own_open_trip_ids, participant_trip_ids = open_trip_ids_for_live_cleanup(
                db, target.id
            )
            blocked_user_id = target.id
            cancelled_trips, released_bookings, requester_notifications, driver_notifications = (
                cancel_user_open_trips_and_bookings(db, target, today)
            )

    db.add(
        models.AuditLog(
            actor_id=actor_user.id,
            action="report.moderated",
            entity_type="abuse_report",
            entity_id=report.id,
            details=json.dumps(
                {
                    "status": report.status,
                    "block_target": payload.block_target,
                    "target_user_id": report.target_user_id,
                    "cancelled_trips": cancelled_trips,
                    "released_bookings": released_bookings,
                }
            ),
        )
    )
    db.commit()
    if blocked_user_id is not None:
        for trip_id in own_open_trip_ids:
            clear_trip_locations(trip_id)
        for trip_id in participant_trip_ids - own_open_trip_ids:
            clear_live_location(trip_id, blocked_user_id)
    db.refresh(report)

    report_out = schemas.AbuseReportOut(
        id=report.id,
        reporter_id=report.reporter_id,
        reporter_name=report.reporter.name if report.reporter else None,
        target_user_id=report.target_user_id,
        target_name=target.name if target else None,
        trip_id=report.trip_id,
        reason=report.reason,
        details=report.details,
        status=report.status,
        admin_note=report.admin_note,
        target_is_blocked=bool(target.is_blocked) if target else False,
        created_at=report.created_at.isoformat() if report.created_at else None,
        resolved_at=report.resolved_at.isoformat() if report.resolved_at else None,
    )
    return report_out, requester_notifications, driver_notifications


@router.patch("/reports/{report_id}", response_model=schemas.AbuseReportOut)
async def moderate_abuse_report(
    report_id: int,
    payload: schemas.AbuseReportModerationUpdate,
    current_user: models.User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Update moderation status on a report and optionally suspend/unsuspend the target user."""
    actor_ref = snapshot_user_ref(current_user)
    db_bind = db.get_bind()
    await asyncio.to_thread(db.close)

    def _run_mod_in_thread():
        session_ctx = Session(bind=db_bind) if db_bind is not None else SessionLocal()
        with session_ctx as thread_db:
            return _moderate_abuse_report_sync(thread_db, report_id, payload, actor_ref)

    report_out, requester_notifications, driver_notifications = await asyncio.to_thread(
        _run_mod_in_thread
    )

    for requester_id, msg_payload in requester_notifications:
        await publish_requester_event(requester_id, msg_payload)
    for driver_id, msg_payload in driver_notifications:
        await publish_driver_event(driver_id, msg_payload)

    return report_out


@router.get("/funnel", response_model=schemas.FunnelSummaryResponse)
def get_conversion_funnel(
    days: int = Query(7, ge=1, le=90),
    current_user: models.User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Return anonymized conversion funnel counts and conversion percentages."""
    return build_funnel_summary(db, days=days)


@router.get("/slo", response_model=schemas.SloStatusResponse)
def get_slo_status(
    current_user: models.User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Return rolling SLI/SLO metrics and dependency readiness for operations/alerting."""
    snapshot = get_slo_snapshot()
    db_ok = True
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        logger.warning("[SLO] Database check failed: %s", type(exc).__name__)
        db_ok = False

    redis_ok: Optional[bool] = None
    if REDIS_URL:
        client = None
        try:
            client = redis_lib.Redis.from_url(
                REDIS_URL,
                protocol=2,
                socket_connect_timeout=2,
                socket_timeout=2,
            )
            redis_ok = bool(client.ping())
        except Exception as exc:
            logger.warning("[SLO] Redis check failed: %s", type(exc).__name__)
            redis_ok = False
        finally:
            if client is not None:
                client.close()

    bg_raw = os.environ.get("WEB_BACKGROUND_LOOPS_ENABLED", "true").strip().lower()
    return {
        **snapshot,
        "dependencies": {"database": db_ok, "redis": redis_ok},
        "web_background_loops_enabled": bg_raw not in {"0", "false", "no", "off"},
        "retention_enabled": retention_enabled(),
    }
