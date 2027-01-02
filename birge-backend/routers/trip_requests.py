"""Trip-request routes and server-sent event streams."""
import asyncio
import json
import time
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, defer, joinedload

import auth
import models
import schemas
from analytics import record_funnel_event
from database import SessionLocal, get_db
from dependencies import get_current_user, snapshot_user_ref
from geo import assess_passenger_fit, evaluate_trip_match, prefetch_exact_coords, resolve_coords
from push_service import schedule_push_to_user
from rate_limit import enforce_user_limit, enforce_user_limit_sync
from realtime import (
    driver_sse_manager,
    publish_driver_event,
    publish_requester_event,
    sse_manager,
    sse_stream_limiter,
)
from time_utils import get_bishkek_now, get_bishkek_today_str
from trip_locks import booking_seats_count, lock_trip_rows, lock_user_rows, locked_user_is_current
from trip_matching import route_matches

router = APIRouter(prefix="/trip-requests", tags=["trip-requests"])

# SSE keepalive interval; also bounds how long a revoked stream stays open.
SSE_KEEPALIVE_SECONDS = 20.0


def _session_revoked(user_id: int, ticket_version: Optional[int]) -> bool:
    """Re-check a long-lived SSE stream against user status and token version."""
    with SessionLocal() as session:
        user = (
            session.query(models.User)
            .options(defer(models.User.payment_details))
            .filter(models.User.id == user_id)
            .first()
        )
        if not user or getattr(user, "is_blocked", False) or (user.phone or "").startswith("deleted_"):
            return True
        if ticket_version is not None and int(user.token_version or 0) != int(ticket_version):
            return True
        return False


_STREAM_ROLE_BY_NAME = {"driver": "driver", "requester": "passenger"}
_STREAM_ACTIVE_STATUSES = ("active", "scheduled", "matched", "in_progress")


def _user_has_stream_role(db: Session, user_id: int, stream: str) -> bool:
    """Return whether the user currently has a trip for the stream's role."""
    role = _STREAM_ROLE_BY_NAME.get(stream)
    if role is None:
        return False
    return (
        db.query(models.Trip.id)
        .filter(
            models.Trip.user_id == user_id,
            models.Trip.role == role,
            models.Trip.status.in_(_STREAM_ACTIVE_STATUSES),
        )
        .first()
        is not None
    )


def _authorize_sse_ticket(
    ticket: Optional[str],
    stream: str,
    target_id: int,
) -> int:
    """Validate ticket, session, and role; return the ticket token version.

    The session is deliberately scoped to this check. An SSE response must not
    receive a request-scoped Session dependency: FastAPI closes such a
    dependency only after the streaming response ends, which would pin one
    PostgreSQL connection to every open stream.
    """
    if not ticket:
        raise HTTPException(status_code=401, detail="SSE ticket required")

    user_id = auth.verify_sse_ticket(ticket, stream, target_id)
    if not user_id or user_id != target_id:
        raise HTTPException(status_code=403, detail="Invalid or expired SSE ticket")

    with SessionLocal() as db:
        user = (
            db.query(models.User)
            .options(defer(models.User.payment_details))
            .filter(models.User.id == user_id)
            .first()
        )
        if not user or (user.phone or "").startswith("deleted_"):
            raise HTTPException(status_code=401, detail="User not found")
        if getattr(user, "is_blocked", False):
            raise HTTPException(status_code=403, detail="Account is suspended")

        ticket_version = auth.get_token_version(ticket, "sse")
        if ticket_version is None or ticket_version != (user.token_version or 0):
            raise HTTPException(status_code=401, detail="Session has been revoked")

        if not _user_has_stream_role(db, user_id, stream):
            raise HTTPException(
                status_code=403,
                detail="No active trip for this SSE stream",
            )

        if not auth.consume_ticket_jti(ticket, "sse"):
            raise HTTPException(status_code=403, detail="SSE ticket already used")

        return ticket_version


@router.post("/sse-ticket")
def issue_sse_ticket(
    stream: Literal["driver", "requester"],
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Issue a short-lived ticket only for the matching active trip role."""
    enforce_user_limit_sync(current_user.id, "trip.sse_ticket", 30, 60)
    if not _user_has_stream_role(db, current_user.id, stream):
        raise HTTPException(
            status_code=403,
            detail="No active trip for this SSE stream",
        )

    ticket = auth.create_sse_ticket(
        current_user.id,
        stream,
        current_user.id,
        current_user.token_version or 0,
    )
    return {"ticket": ticket, "expires_in": auth.SSE_TICKET_EXPIRE_SECONDS}


class _TrackedSSEResponse(StreamingResponse):
    """Release the SSE slot even if the client disconnects before the generator starts."""

    def __init__(self, content, *, on_aborted_start, **kwargs) -> None:
        super().__init__(content, **kwargs)
        self._on_aborted_start = on_aborted_start
        self.generator_started = False

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            if not self.generator_started:
                await asyncio.to_thread(self._on_aborted_start)


async def _build_sse_stream_response(
    *,
    stream: Literal["driver", "requester"],
    user_id: int,
    ticket: Optional[str],
    event_name: str,
    channel_manager,
) -> StreamingResponse:
    """Authorize SSE ticket, acquire concurrency slot, and stream events."""
    ticket_version = await asyncio.to_thread(_authorize_sse_ticket, ticket, stream, user_id)

    acquired = (
        await asyncio.to_thread(sse_stream_limiter.try_acquire, user_id)
        if sse_stream_limiter.is_distributed
        else sse_stream_limiter.try_acquire(user_id)
    )
    if not acquired:
        raise HTTPException(
            status_code=429,
            detail="Too many open SSE streams",
            headers={"Retry-After": "5"},
        )

    def _release_slot() -> None:
        sse_stream_limiter.release(user_id)

    async def event_generator():
        response_ref.generator_started = True
        q = channel_manager.subscribe(user_id)
        seq = 0
        last_refresh = time.monotonic()
        last_revoked_check = last_refresh
        try:
            while True:
                try:
                    data = await asyncio.wait_for(q.get(), timeout=SSE_KEEPALIVE_SECONDS)
                except asyncio.TimeoutError:
                    if await asyncio.to_thread(_session_revoked, user_id, ticket_version):
                        return
                    now_mono = time.monotonic()
                    last_revoked_check = now_mono
                    if sse_stream_limiter.is_distributed:
                        await asyncio.to_thread(sse_stream_limiter.refresh, user_id)
                    last_refresh = now_mono
                    yield ": keepalive\n\n"
                    continue
                now_mono = time.monotonic()
                if now_mono - last_revoked_check >= 5.0:
                    if await asyncio.to_thread(_session_revoked, user_id, ticket_version):
                        return
                    last_revoked_check = now_mono
                if (
                    sse_stream_limiter.is_distributed
                    and now_mono - last_refresh >= SSE_KEEPALIVE_SECONDS
                ):
                    await asyncio.to_thread(sse_stream_limiter.refresh, user_id)
                    last_refresh = now_mono
                seq += 1
                yield f"id: {seq}\nevent: {event_name}\ndata: {data}\n\n"
        finally:
            channel_manager.unsubscribe(user_id, q)
            if sse_stream_limiter.is_distributed:
                await asyncio.shield(asyncio.to_thread(_release_slot))
            else:
                _release_slot()

    response_ref = _TrackedSSEResponse(
        event_generator(),
        on_aborted_start=_release_slot,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
    return response_ref


@router.get("/driver-events/{driver_id}")
async def driver_trip_request_events(
    driver_id: int,
    ticket: Optional[str] = None,
):
    """SSE-стрим для водителя."""
    return await _build_sse_stream_response(
        stream="driver",
        user_id=driver_id,
        ticket=ticket,
        event_name="new_request",
        channel_manager=driver_sse_manager,
    )


@router.get("/events/{requester_id}")
async def trip_request_events(
    requester_id: int,
    ticket: Optional[str] = None,
):
    """SSE-стрим для пассажира."""
    return await _build_sse_stream_response(
        stream="requester",
        user_id=requester_id,
        ticket=ticket,
        event_name="request_update",
        channel_manager=sse_manager,
    )


def _validate_requester_trip_match(
    requester_trip: models.Trip,
    driver_trip: models.Trip,
    *,
    status_code: int,
) -> tuple[
    tuple[float, float],
    tuple[float, float],
    tuple[float, float],
    tuple[float, float],
]:
    """Validate date, route, and the 30-minute window for a trip request."""
    today = get_bishkek_today_str()
    if requester_trip.date and requester_trip.date < today:
        raise HTTPException(
            status_code=status_code,
            detail="Поездка пассажира уже в прошлом",
        )
    if (
        requester_trip.date
        and driver_trip.date
        and requester_trip.date != driver_trip.date
    ):
        raise HTTPException(
            status_code=status_code,
            detail="Дата поездки пассажира не совпадает с датой поездки водителя",
        )

    drv_o = resolve_coords(driver_trip.origin, driver_trip.origin_lat, driver_trip.origin_lng)
    drv_d = resolve_coords(driver_trip.destination, driver_trip.dest_lat, driver_trip.dest_lng)
    pax_o = resolve_coords(requester_trip.origin, requester_trip.origin_lat, requester_trip.origin_lng)
    pax_d = resolve_coords(requester_trip.destination, requester_trip.dest_lat, requester_trip.dest_lng)
    match = route_matches(
        requester_trip,
        driver_trip,
        searcher_origin_coords=pax_o,
        searcher_dest_coords=pax_d,
        candidate_origin_coords=drv_o,
        candidate_dest_coords=drv_d,
    )
    if not match.matched:
        route_ok, _, _ = evaluate_trip_match(
            searcher_role="passenger",
            searcher_origin=requester_trip.origin,
            searcher_dest=requester_trip.destination,
            candidate_origin=driver_trip.origin,
            candidate_dest=driver_trip.destination,
            searcher_origin_coords=pax_o,
            searcher_dest_coords=pax_d,
            candidate_origin_coords=drv_o,
            candidate_dest_coords=drv_d,
        )
        if not route_ok:
            raise HTTPException(
                status_code=status_code,
                detail="Маршрут пассажира слишком далеко от маршрута водителя",
            )
        raise HTTPException(
            status_code=status_code,
            detail="Время поездки пассажира отличается более чем на 30 минут",
        )
    return drv_o, drv_d, pax_o, pax_d


def _send_trip_request_sync(
    db: Session,
    req_in: schemas.TripRequestCreate,
    actor_user: models.User,
) -> tuple[dict, int, dict | None]:
    """Run synchronous DB locking, coordinate checks, and booking creation on a worker thread."""
    trip_id = req_in.trip_id                     # ID поездки водителя
    requester_trip_id = req_in.requester_trip_id  # ID поездки пассажира
    requester_id = actor_user.id                 # ID пассажира — только из токена!
    if not requester_trip_id:
        raise HTTPException(status_code=400, detail="Укажите поездку пассажира")

    # Read the driver only to learn which user row to lock.  Every validation
    # below runs again after the user and trip locks have been acquired.
    driver_trip = db.query(models.Trip).filter(models.Trip.id == trip_id).first()
    if not driver_trip:
        raise HTTPException(status_code=404, detail="Поездка не найдена")
    if driver_trip.user_id == actor_user.id:
        raise HTTPException(status_code=400, detail="Нельзя отправить запрос на собственную поездку")
    if driver_trip.role != "driver":
        raise HTTPException(status_code=400, detail="Можно отправить запрос только на поездку водителя")

    # User rows are the first lock in the shared order.  The actor token
    # version was captured before the refresh; if account deletion won the
    # row lock while this request was waiting, the request must not commit.
    expected_token_version = int(actor_user.token_version or 0)
    users = lock_user_rows(db, [requester_id, driver_trip.user_id])
    actor = users.get(requester_id)
    if not locked_user_is_current(actor, expected_token_version):
        raise HTTPException(status_code=401, detail="Session has been revoked")
    actor_user = actor

    # Protect the driver trip and the passenger search trip before re-reading
    # them.  Account/trip deletion takes the same locks, so a new request
    # cannot slip in after its ID snapshot.
    locked_trips = lock_trip_rows(
        db,
        driver_ids=[trip_id],
        passenger_ids=[requester_trip_id],
    )
    driver_trip = locked_trips.get(trip_id)
    if not driver_trip:
        raise HTTPException(status_code=404, detail="Поездка не найдена")
    if driver_trip.user_id == actor_user.id:
        raise HTTPException(status_code=400, detail="Нельзя отправить запрос на собственную поездку")
    if driver_trip.role != "driver":
        raise HTTPException(status_code=400, detail="Можно отправить запрос только на поездку водителя")
    if driver_trip.status not in ("active", "scheduled"):
        raise HTTPException(status_code=400, detail="Эта поездка больше не принимает запросы")

    today = get_bishkek_today_str()
    if driver_trip.date and driver_trip.date < today:
        raise HTTPException(status_code=400, detail="Нельзя отправить запрос на прошедшую поездку")

    # requester_trip_id приходит от клиента — проверяем владельца, чтобы нельзя
    # было подставить чужую поездку и повлиять на её статус.
    requester_trip = locked_trips.get(requester_trip_id)
    if not requester_trip or requester_trip.role != "passenger":
        raise HTTPException(status_code=403, detail="Некорректная поездка пассажира")
    if requester_trip.user_id != actor_user.id:
        raise HTTPException(status_code=403, detail="Некорректная поездка пассажира")
    if requester_trip.status not in ("active", "scheduled"):
        raise HTTPException(status_code=400, detail="Ваша поездка уже не активна")
    already_accepted = (
        db.query(models.TripRequest.id)
        .filter(
            models.TripRequest.requester_trip_id == requester_trip_id,
            models.TripRequest.status == "accepted",
        )
        .first()
    )
    if already_accepted:
        raise HTTPException(
            status_code=409,
            detail="Ваша поездка уже подтверждена с другим водителем",
        )
    drv_o, drv_d, pax_o, pax_d = _validate_requester_trip_match(
        requester_trip, driver_trip, status_code=400
    )

    fit_metrics = assess_passenger_fit(drv_o, drv_d, pax_o, pax_d)

    seats_needed = booking_seats_count(db, requester_trip_id, locked_trips)
    if (driver_trip.seats_taken or 0) + seats_needed > (driver_trip.seats or 3):
        if (driver_trip.seats_taken or 0) >= (driver_trip.seats or 3):
            raise HTTPException(status_code=400, detail="В автомобиле не осталось свободных мест")
        raise HTTPException(
            status_code=400,
            detail=f"В автомобиле недостаточно свободных мест (нужно {seats_needed})",
        )

    driver_id = driver_trip.user_id              # Берём строго из БД, а не из клиентского пейлоада

    # Проверяем, не отправлял ли уже активную заявку
    existing = db.query(models.TripRequest).filter(
        models.TripRequest.trip_id == trip_id,
        models.TripRequest.requester_id == requester_id,
        models.TripRequest.status.in_(["pending", "accepted"]),
    ).first()
    if existing:
        return {"id": existing.id, "status": existing.status, "message": "Already sent"}, 0, None

    req = models.TripRequest(
        trip_id=trip_id,
        requester_trip_id=requester_trip_id,
        requester_id=requester_id,
        driver_id=driver_id,
        status="pending",
        created_at=get_bishkek_now().strftime("%Y-%m-%d %H:%M:%S"),
    )
    db.add(req)
    record_funnel_event(db, "request_sent", requester_id, role="passenger")
    try:
        db.commit()
    except IntegrityError:
        # A concurrent request won the partial unique index race.
        db.rollback()
        existing = db.query(models.TripRequest).filter(
            models.TripRequest.trip_id == trip_id,
            models.TripRequest.requester_id == requester_id,
            models.TripRequest.status.in_(["pending", "accepted"]),
        ).first()
        if existing:
            return {"id": existing.id, "status": existing.status, "message": "Already sent"}, 0, None
        raise
    db.refresh(req)

    # Собираем данные пассажира для SSE-пуша водителю
    driver_trip = db.query(models.Trip).filter(models.Trip.id == trip_id).first()
    requester_trip_row = db.query(models.Trip).filter(models.Trip.id == requester_trip_id).first()

    sse_payload = {
        "id": req.id,
        "trip_id": trip_id,
        "requester_trip_id": requester_trip_id,
        "requester_id": requester_id,
        "driver_id": driver_id,
        "status": "pending",
        "requester_name": actor_user.name,
        "requester_photo": actor_user.photo,
        "requester_rating": actor_user.trust_rating,
        "origin": driver_trip.origin if driver_trip else "",
        "destination": driver_trip.destination if driver_trip else "",
        "time": driver_trip.time if driver_trip else "",
        "date": driver_trip.date if driver_trip else "",
        "passenger_origin": requester_trip_row.origin if requester_trip_row else None,
        "passenger_destination": requester_trip_row.destination if requester_trip_row else None,
        "passenger_time": requester_trip_row.time if requester_trip_row else None,
        "seats_needed": seats_needed,
        "pickup_distance_m": fit_metrics["pickup_offset_m"],
        "dropoff_distance_m": fit_metrics["dropoff_offset_m"],
        "detour_km": fit_metrics["detour_km"],
        "detour_minutes": fit_metrics["detour_minutes"],
    }
    return {"id": req.id, "status": "pending"}, driver_id, sse_payload


@router.post("/")
async def send_trip_request(
    req_in: schemas.TripRequestCreate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Пассажир отправляет запрос водителю на поездку.
    requester_id берётся из JWT (защита от spoofing).
    После сохранения в БД немедленно уведомляет водителя через SSE.
    """
    user_ref = snapshot_user_ref(current_user)
    db_bind = db.get_bind()
    await asyncio.to_thread(db.close)
    await enforce_user_limit(user_ref.id, "trip_request.create", 20, 600)

    def _run_send_in_thread():
        session_ctx = Session(bind=db_bind) if db_bind is not None else SessionLocal()
        with session_ctx as thread_db:
            return _send_trip_request_sync(thread_db, req_in, user_ref)

    response_body, driver_id, sse_payload = await asyncio.to_thread(_run_send_in_thread)

    # Мгновенно уведомляем водителя через SSE (если он подписан) и Web Push
    if sse_payload is not None and driver_id:
        await publish_driver_event(driver_id, json.dumps(sse_payload))
        schedule_push_to_user(
            driver_id,
            title="Новая заявка в Бирге",
            message=f"{sse_payload['requester_name']}: {sse_payload['origin']} → {sse_payload['destination']}",
            url="/scheduled",
        )

    return response_body


@router.get("/incoming/")
def get_incoming_requests(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Водитель получает входящие запросы (pending).
    Возвращает только запросы адресованные ТЕКУЩЕМУ пользователю.
    Свежие заявки идут первыми; ``offset`` позволяет забрать следующую страницу.
    """
    enforce_user_limit_sync(current_user.id, "trip_request.incoming", 120, 60)
    today_str = get_bishkek_today_str()
    # Один запрос с eager-load пользователей (без N+1)
    requests = (
        db.query(models.TripRequest)
        .options(
            joinedload(models.TripRequest.requester).defer(models.User.payment_details),
            joinedload(models.TripRequest.driver).defer(models.User.payment_details),
        )
        .join(models.Trip, models.Trip.id == models.TripRequest.trip_id)
        .filter(
            models.TripRequest.driver_id == current_user.id,
            models.TripRequest.status == "pending",
            models.Trip.status.in_(("active", "scheduled")),
            or_(models.Trip.date >= today_str, models.Trip.date.is_(None)),
            func.coalesce(models.Trip.seats_taken, 0)
            < func.coalesce(models.Trip.seats, 3),
        )
        .order_by(models.TripRequest.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    # Bulk-загрузка поездок водителя одним IN-запросом (вместо N запросов в цикле)
    # Bulk-загрузка поездок водителя и пассажира одним IN-запросом (без N+1)
    trip_ids = list({r.trip_id for r in requests if r.trip_id})
    req_trip_ids = list({r.requester_trip_id for r in requests if r.requester_trip_id})
    trips_map: dict[int, models.Trip] = {}
    req_trips_map: dict[int, models.Trip] = {}
    if trip_ids:
        trips_map = {
            t.id: t
            for t in db.query(models.Trip).filter(models.Trip.id.in_(trip_ids)).all()
        }
    if req_trip_ids:
        req_trips_map = {
            t.id: t
            for t in db.query(models.Trip).filter(models.Trip.id.in_(req_trip_ids)).all()
        }
    labels_to_prefetch = []
    for t_row in (*trips_map.values(), *req_trips_map.values()):
        if t_row.origin_lat is None or t_row.origin_lng is None:
            labels_to_prefetch.append(t_row.origin)
        if t_row.dest_lat is None or t_row.dest_lng is None:
            labels_to_prefetch.append(t_row.destination)
    prefetched_coords = prefetch_exact_coords(labels_to_prefetch)

    result = []
    for r in requests:
        requester = r.requester
        driver = r.driver
        driver_trip = trips_map.get(r.trip_id)
        req_trip = req_trips_map.get(r.requester_trip_id) if r.requester_trip_id else None
        # Заявка на отменённую/завершённую или уже заполненную поездку
        # не должна показываться.
        if not driver_trip or driver_trip.status not in ("active", "scheduled"):
            continue
        if (driver_trip.seats_taken or 0) >= (driver_trip.seats or 3):
            continue
        fit_metrics = (
            assess_passenger_fit(
                resolve_coords(driver_trip.origin, driver_trip.origin_lat, driver_trip.origin_lng, prefetched=prefetched_coords),
                resolve_coords(driver_trip.destination, driver_trip.dest_lat, driver_trip.dest_lng, prefetched=prefetched_coords),
                resolve_coords(req_trip.origin, req_trip.origin_lat, req_trip.origin_lng, prefetched=prefetched_coords),
                resolve_coords(req_trip.destination, req_trip.dest_lat, req_trip.dest_lng, prefetched=prefetched_coords),
            )
            if req_trip
            else {"pickup_offset_m": None, "dropoff_offset_m": None, "detour_km": None, "detour_minutes": None}
        )
        result.append({
            "id": r.id,
            "trip_id": r.trip_id,
            "requester_trip_id": r.requester_trip_id,
            "requester_id": r.requester_id,
            "requester_name": requester.name if requester else "Пассажир",
            "requester_photo": requester.photo if requester else "",
            "requester_rating": requester.trust_rating if requester else 5.0,
            "origin": driver_trip.origin if driver_trip else "",
            "destination": driver_trip.destination if driver_trip else "",
            "time": driver_trip.time if driver_trip else "",
            "date": driver_trip.date if driver_trip else "",
            "passenger_origin": req_trip.origin if req_trip else None,
            "passenger_destination": req_trip.destination if req_trip else None,
            "passenger_time": req_trip.time if req_trip else None,
            "seats_needed": req_trip.seats or 1 if req_trip else 1,
            "pickup_distance_m": fit_metrics["pickup_offset_m"],
            "dropoff_distance_m": fit_metrics["dropoff_offset_m"],
            "detour_km": fit_metrics["detour_km"],
            "detour_minutes": fit_metrics["detour_minutes"],
            "status": r.status,
            "created_at": r.created_at,
            "driver_car_model": driver.car_model if driver else None,
            "driver_car_plate": driver.car_plate if (driver and r.status in ("accepted", "completed")) else None,
            "driver_car_color": driver.car_color if driver else None,
        })
    return result


def _respond_to_request_sync(
    db: Session,
    request_id: int,
    status_update: schemas.TripRequestStatusUpdate,
    actor_user: models.User,
) -> tuple[dict, list[tuple[int, str]]]:
    """Run synchronous DB locking and acceptance/decline state transitions on a worker thread."""
    req = db.query(models.TripRequest).filter(models.TripRequest.id == request_id).first()
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")
    if req.driver_id != actor_user.id:
        raise HTTPException(status_code=403, detail="Access denied")

    # Lock the participants before the trips.  A passenger account deletion
    # locks the requester row, so accept cannot slip past the deletion
    # snapshot and resurrect an already-cancelled request.
    expected_token_version = int(actor_user.token_version or 0)
    users = lock_user_rows(db, [req.requester_id, req.driver_id, actor_user.id])
    locked_driver = users.get(actor_user.id)
    if not locked_user_is_current(locked_driver, expected_token_version):
        raise HTTPException(status_code=401, detail="Session has been revoked")
    actor_user = locked_driver
    driver = locked_driver
    today = get_bishkek_today_str()
    declined_events: list[tuple[int, str]] = []

    # Lock driver trip, then the passenger search trip, before the request.
    # This is the shared order for every seats_taken mutation.
    locked_trips = lock_trip_rows(
        db,
        driver_ids=[req.trip_id],
        passenger_ids=[req.requester_trip_id],
    )
    trip = locked_trips.get(req.trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")

    # Пока ждали блокировку поездки, заявку могли принять/отклонить.
    req = (
        db.query(models.TripRequest)
        .filter(models.TripRequest.id == request_id)
        .with_for_update()
        .populate_existing()
        .first()
    )
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")
    if req.driver_id != actor_user.id:
        raise HTTPException(status_code=403, detail="Access denied")
    if req.status != "pending":
        raise HTTPException(status_code=400, detail="Request has already been processed")

    new_status = status_update.status
    if new_status == "accepted":
        if trip.role != "driver":
            raise HTTPException(status_code=400, detail="Принять запрос можно только на поездку водителя")
        if trip.status not in ("active", "scheduled"):
            raise HTTPException(status_code=400, detail="Эта поездка больше не принимает пассажиров")
        if trip.date and trip.date < today:
            raise HTTPException(status_code=400, detail="Нельзя принять запрос на прошедшую поездку")
        if not req.requester_trip_id:
            raise HTTPException(
                status_code=409,
                detail="Заявка без поездки пассажира не может быть принята",
            )
        requester_trip = locked_trips.get(req.requester_trip_id)
        if not requester_trip or requester_trip.status not in ("active", "scheduled"):
            raise HTTPException(
                status_code=409,
                detail="Поездка пассажира уже не активна или занята",
            )
        if requester_trip.role != "passenger" or requester_trip.user_id != req.requester_id:
            raise HTTPException(
                status_code=409,
                detail="Поездка пассажира не принадлежит заявителю",
            )
        already_booked = (
            db.query(models.TripRequest)
            .filter(
                models.TripRequest.requester_trip_id == req.requester_trip_id,
                models.TripRequest.id != req.id,
                models.TripRequest.status == "accepted",
            )
            .with_for_update()
            .first()
        )
        if already_booked:
            raise HTTPException(
                status_code=409,
                detail="Пассажир уже принят в другую поездку",
            )
        _validate_requester_trip_match(requester_trip, trip, status_code=409)
        seats_needed = booking_seats_count(db, req.requester_trip_id, locked_trips)
        if (trip.seats_taken or 0) + seats_needed > (trip.seats or 3):
            if (trip.seats_taken or 0) >= (trip.seats or 3):
                raise HTTPException(status_code=400, detail="Все места в автомобиле уже заняты")
            raise HTTPException(
                status_code=400,
                detail=f"В автомобиле недостаточно свободных мест (нужно {seats_needed})",
            )

    # Условный переход защищает и там, где row-lock не работает (SQLite).
    claimed = (
        db.query(models.TripRequest)
        .filter(
            models.TripRequest.id == req.id,
            models.TripRequest.status == "pending",
        )
        .update({models.TripRequest.status: new_status}, synchronize_session=False)
    )
    if claimed != 1:
        db.rollback()
        raise HTTPException(status_code=400, detail="Request has already been processed")
    db.expire(req)

    if new_status == "accepted":
        # Atomic increment with capacity re-check: two accepts for different
        # passengers must never both consume the last seat.
        booked = (
            db.query(models.Trip)
            .filter(
                models.Trip.id == trip.id,
                models.Trip.status.in_(("active", "scheduled")),
                func.coalesce(models.Trip.seats_taken, 0) + seats_needed
                <= func.coalesce(models.Trip.seats, 3),
            )
            .update(
                {
                    models.Trip.seats_taken:
                        func.coalesce(models.Trip.seats_taken, 0) + seats_needed,
                },
                synchronize_session=False,
            )
        )
        if booked != 1:
            db.rollback()
            raise HTTPException(status_code=400, detail="Все места в автомобиле уже заняты")
        db.expire(trip)
        db.refresh(trip)
        is_full = trip.seats_taken >= (trip.seats or 3)
        # "matched" закрывает набор только для поездки на сегодня.
        # Будущая поездка остаётся "scheduled", иначе она исчезает из
        # запланированных и из напоминаний за час.
        if is_full and (not trip.date or trip.date <= today):
            trip.status = "matched"

        # Если мест больше нет — автоматически отклоняем остальные заявки,
        # чтобы они не висели у водителя и не блокировали пассажиров.
        if is_full:
            other_pending = db.query(models.TripRequest).filter(
                models.TripRequest.trip_id == trip.id,
                models.TripRequest.id != req.id,
                models.TripRequest.status == "pending",
            ).all()
            for other in other_pending:
                other.status = "declined"
                declined_events.append((
                    other.requester_id,
                    json.dumps({
                        "id": other.id,
                        "status": "declined",
                        "trip_id": other.trip_id,
                        "requester_id": other.requester_id,
                        "driver_id": actor_user.id,
                        "driver_name": actor_user.name,
                    }),
                ))

        # Синхронизируем собственную поисковую поездку пассажира: после
        # принятия она больше не должна попадаться другим водителям.
        p_trip = locked_trips.get(req.requester_trip_id)
        if (
            p_trip
            and p_trip.user_id == req.requester_id
            and p_trip.status in ("active", "scheduled", "matched")
        ):
            p_trip.status = "scheduled" if (p_trip.date and p_trip.date > today) else "matched"

        # Отклоняем остальные ожидающие заявки с тем же requester_trip_id,
        # чтобы пассажира не приняли в две машины одновременно, и уведомляем
        # остальных водителей через SSE, чтобы модальные окна закрылись.
        auto_declined_driver_events: list[tuple[int, str]] = []
        if req.requester_trip_id:
            competing = (
                db.query(models.TripRequest)
                .filter(
                    models.TripRequest.requester_trip_id == req.requester_trip_id,
                    models.TripRequest.id != req.id,
                    models.TripRequest.status == "pending",
                )
                .all()
            )
            for other in competing:
                other.status = "declined"
                if other.driver_id:
                    auto_declined_driver_events.append((
                        other.driver_id,
                        json.dumps({
                            "event": "request_auto_declined",
                            "request_id": other.id,
                            "trip_id": other.trip_id,
                        }),
                    ))
                if other.requester_id:
                    declined_events.append((
                        other.requester_id,
                        json.dumps({
                            "id": other.id,
                            "status": "declined",
                            "trip_id": other.trip_id,
                            "requester_id": other.requester_id,
                            "driver_id": other.driver_id,
                        }),
                    ))
    else:
        auto_declined_driver_events = []

    db.add(models.AuditLog(
        actor_id=actor_user.id,
        action="trip_request.status_changed",
        entity_type="trip_request",
        entity_id=req.id,
        details=json.dumps({"from": "pending", "to": new_status, "trip_id": req.trip_id}),
    ))
    if new_status == "accepted":
        record_funnel_event(db, "request_accepted", actor_user.id, role="driver")
    db.commit()

    response_payload = {
        "id": req.id,
        "status": new_status,
        "trip_id": req.trip_id,
        "requester_trip_id": req.requester_trip_id,
        "requester_id": req.requester_id,
        "driver_id": req.driver_id,
        "driver_name": driver.name,
        "driver_photo": driver.photo,
        "driver_car_model": driver.car_model,
        "driver_car_plate": driver.car_plate if new_status == "accepted" else None,
        "driver_car_color": driver.car_color,
    }
    return response_payload, declined_events, auto_declined_driver_events


@router.patch("/{request_id}")
async def respond_to_request(
    request_id: int,
    status_update: schemas.TripRequestStatusUpdate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Водитель принимает (accepted) или отклоняет (declined) запрос.
    При accepted — мгновенно уведомляет пассажира через SSE.
    Только водитель (driver_id == current_user.id) может менять статус своего запроса.
    """
    user_ref = snapshot_user_ref(current_user)
    db_bind = db.get_bind()
    await asyncio.to_thread(db.close)
    await enforce_user_limit(user_ref.id, "trip_request.respond", 60, 60)

    def _run_respond_in_thread():
        session_ctx = Session(bind=db_bind) if db_bind is not None else SessionLocal()
        with session_ctx as thread_db:
            return _respond_to_request_sync(thread_db, request_id, status_update, user_ref)

    response_payload, declined_events, auto_declined_driver_events = await asyncio.to_thread(
        _run_respond_in_thread
    )
    new_status = response_payload["status"]
    requester_id = response_payload["requester_id"]
    driver_name = response_payload["driver_name"]
    trip_id = response_payload["trip_id"]

    # Мгновенно уведомляем пассажиров и других водителей через SSE (не ждём polling)
    for driver_id, payload in auto_declined_driver_events:
        if driver_id:
            await publish_driver_event(driver_id, payload)
    for user_id, payload in declined_events:
        if user_id:
            await publish_requester_event(user_id, payload)
    if new_status in ("accepted", "declined") and requester_id:
        await publish_requester_event(requester_id, json.dumps(response_payload))
        push_title = (
            "Заявка принята!" if new_status == "accepted" else "Заявка отклонена"
        )
        push_msg = (
            f"Водитель {driver_name} подтвердил поездку"
            if new_status == "accepted"
            else f"Водитель {driver_name} отклонил заявку"
        )
        push_url = f"/trips/{trip_id}" if new_status == "accepted" else "/matches"
        schedule_push_to_user(
            requester_id,
            title=push_title,
            message=push_msg,
            url=push_url,
        )

    return response_payload


@router.get("/statuses")
def check_request_statuses(
    trip_ids: Optional[str] = None,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Batch status lookup for the current passenger's trip requests."""
    enforce_user_limit_sync(current_user.id, "trip_request.statuses", 120, 60)

    query = (
        db.query(models.TripRequest)
        .options(joinedload(models.TripRequest.driver).defer(models.User.payment_details))
        .filter(models.TripRequest.requester_id == current_user.id)
    )
    if trip_ids is not None:
        raw_parts = [part.strip() for part in trip_ids.split(",") if part.strip()]
        if not raw_parts:
            return {"items": []}
        try:
            parsed_ids = [int(part) for part in raw_parts]
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid trip_ids") from exc
        if any(tid <= 0 for tid in parsed_ids) or len(parsed_ids) > 50:
            raise HTTPException(status_code=400, detail="trip_ids must contain 1..50 positive IDs")
        query = query.filter(models.TripRequest.trip_id.in_(parsed_ids))

    rows = query.order_by(models.TripRequest.id.desc()).limit(100).all()
    seen_trips: set[int] = set()
    items = []
    for req in rows:
        if req.trip_id in seen_trips:
            continue
        seen_trips.add(req.trip_id)
        driver = req.driver
        items.append({
            "id": req.id,
            "status": req.status,
            "trip_id": req.trip_id,
            "requester_trip_id": req.requester_trip_id,
            "driver_id": req.driver_id,
            "driver_name": driver.name if driver else None,
            "driver_photo": driver.photo if driver else None,
            "driver_car_model": driver.car_model if driver else None,
            "driver_car_plate": driver.car_plate if (driver and req.status in ("accepted", "completed")) else None,
            "driver_car_color": driver.car_color if driver else None,
        })
    return {"items": items}


@router.get("/status/{trip_id}")
def check_request_status(
    trip_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Пассажир проверяет статус своего запроса на поездку водителя (polling).
    requester_id берётся из JWT — пользователь не может запросить чужой статус.
    """
    enforce_user_limit_sync(current_user.id, "trip_request.status", 120, 60)
    req = db.query(models.TripRequest).filter(
        models.TripRequest.trip_id == trip_id,
        models.TripRequest.requester_id == current_user.id,
    ).order_by(models.TripRequest.id.desc()).first()

    if not req:
        return {"status": "not_sent"}

    driver = (
        db.query(models.User)
        .options(defer(models.User.payment_details))
        .filter(models.User.id == req.driver_id)
        .first()
    )
    return {
        "id": req.id,
        "status": req.status,
        "trip_id": req.trip_id,
        "requester_trip_id": req.requester_trip_id,
        "driver_id": req.driver_id,
        "driver_name": driver.name if driver else None,
        "driver_photo": driver.photo if driver else None,
        "driver_car_model": driver.car_model if driver else None,
        "driver_car_plate": driver.car_plate if (driver and req.status in ("accepted", "completed")) else None,
        "driver_car_color": driver.car_color if driver else None,
    }
