"""Trip, chat and payment routes."""
from datetime import datetime, timedelta
import html
import json
import logging
import os
from typing import Annotated, List, Literal, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_ as _or
from sqlalchemy.orm import Session, joinedload

import auth as auth_service
import models
import schemas
from analytics import record_funnel_event
from database import get_db
from dependencies import get_current_user
from geo import (
    BISHKEK_CENTER,
    estimate_route_metrics,
    evaluate_trip_match,
    forward_geocode,
    get_route_preview,
    nearest_place,
    resolve_coords,
    resolve_coords_async,
    reverse_geocode,
)
from places import Place, find_place
from pickup_planner import build_pickup_plan
from live_locations import (
    clear_live_location,
    clear_trip_locations,
    get_live_locations,
    set_live_location,
)
from rate_limit import enforce_user_limit, enforce_user_limit_sync, get_rate_limiter
from realtime import (
    is_trip_participant,
    publish_chat_message,
    publish_driver_event,
    publish_requester_event,
)
from time_utils import get_bishkek_now, get_bishkek_today_str, parse_time_minutes

logger = logging.getLogger("birge")
router = APIRouter(prefix="/trips", tags=["trips"])


@router.post("/", response_model=schemas.Trip)
def create_trip(trip: schemas.TripCreate, current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    enforce_user_limit_sync(current_user.id, "trip.create", 20, 3600)
    user = current_user
    if not user:
         raise HTTPException(status_code=404, detail="User not found")

    today_str = get_bishkek_today_str()

    # Сбрасываем лимит, если начался новый день
    if user.last_trip_date != today_str:
        user.trips_today = 0
        user.last_trip_date = today_str

    # Проверка лимита водителя
    if trip.role == "driver":
        if user.trips_today >= 3:
            raise HTTPException(status_code=400, detail="Daily driver trip limit (3) exceeded")

    trip_data = trip.model_dump()
    trip_data["user_id"] = user.id

    origin_coords = resolve_coords(trip.origin, trip.origin_lat, trip.origin_lng)
    dest_coords = resolve_coords(trip.destination, trip.dest_lat, trip.dest_lng)
    if origin_coords:
        trip_data["origin_lat"] = origin_coords[0]
        trip_data["origin_lng"] = origin_coords[1]
    if dest_coords:
        trip_data["dest_lat"] = dest_coords[0]
        trip_data["dest_lng"] = dest_coords[1]

    # Если дата поездки в будущем — ставим статус 'scheduled', иначе 'active'
    trip_date = trip_data.get("date")
    if trip_date and trip_date > today_str:
        trip_data["status"] = "scheduled"
    else:
        trip_data["status"] = "active"

    valid_trip_fields = {c.name for c in models.Trip.__table__.columns}
    filtered_data = {k: v for k, v in trip_data.items() if k in valid_trip_fields}

    new_trip = models.Trip(**filtered_data)
    if trip.role == "driver":
        user.trips_today += 1
    db.add(new_trip)
    db.commit()
    db.refresh(new_trip)
    return new_trip

@router.get("/geocode", response_model=List[schemas.GeocodeResult])
async def geocode_address(
    q: str = Query(..., min_length=2, max_length=120),
    limit: int = Query(5, ge=1, le=10),
    current_user: models.User = Depends(get_current_user),
):
    """Forward-geocode a Bishkek/Chuy address via curated hubs, cache, Photon, and Nominatim."""
    await enforce_user_limit(current_user.id, "trip.geocode", 60, 60)
    return await forward_geocode(q, limit=limit)


@router.get("/reverse-geocode", response_model=schemas.GeocodeResult)
async def reverse_geocode_coords(
    lat: float = Query(..., ge=-90, le=90),
    lng: float = Query(..., ge=-180, le=180),
    current_user: models.User = Depends(get_current_user),
):
    """Reverse-geocode coordinates into a Bishkek street/landmark label."""
    await enforce_user_limit(current_user.id, "trip.geocode", 60, 60)
    return await reverse_geocode(lat, lng)


@router.get("/route-preview", response_model=schemas.RoutePreviewResponse)
async def route_preview(
    origin: Optional[str] = Query(None, max_length=200),
    destination: Optional[str] = Query(None, max_length=200),
    origin_lat: Optional[float] = Query(None, ge=-90, le=90),
    origin_lng: Optional[float] = Query(None, ge=-180, le=180),
    dest_lat: Optional[float] = Query(None, ge=-90, le=90),
    dest_lng: Optional[float] = Query(None, ge=-180, le=180),
    current_user: models.User = Depends(get_current_user),
):
    """Return driving polyline geometry, distance_km, and ETA via OSRM + fallback."""
    await enforce_user_limit(current_user.id, "trip.geocode", 60, 60)
    from_coords = await resolve_coords_async(origin, origin_lat, origin_lng) or (42.8500, 74.5600)
    to_coords = await resolve_coords_async(destination, dest_lat, dest_lng) or BISHKEK_CENTER
    return await get_route_preview(from_coords, to_coords)


@router.get("/matches", response_model=List[schemas.Trip])
def find_matches(
    role: str,
    origin: str,
    destination: str,
    time: str,
    date: Optional[str] = None,
    origin_lat: Annotated[Optional[float], Query(ge=-90, le=90)] = None,
    origin_lng: Annotated[Optional[float], Query(ge=-180, le=180)] = None,
    dest_lat: Annotated[Optional[float], Query(ge=-90, le=90)] = None,
    dest_lng: Annotated[Optional[float], Query(ge=-180, le=180)] = None,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Улучшенный алгоритм поиска попутчиков:
    1. Точное совпадение точек посадки/высадки (радиус 2 км)
    2. Коридорный матчинг маршрута (по пути водителя в пределах 2 км в том же направлении)
    3. Fallback: текстовый поиск с нормализацией
    4. Время: разница не более 30 минут
    """
    enforce_user_limit_sync(current_user.id, "trip.matches", 60, 60)
    target_role = "passenger" if role == "driver" else "driver"

    # Показываем как 'active', так и 'scheduled' поездки
    trip_query = db.query(models.Trip).options(joinedload(models.Trip.user)).filter(
        models.Trip.role == target_role,
        _or(models.Trip.status == "active", models.Trip.status == "scheduled"),
        models.Trip.user_id != current_user.id,
        # Не показываем машины, в которых уже нет свободных мест
        _or(
            models.Trip.seats.is_(None),
            models.Trip.seats_taken.is_(None),
            models.Trip.seats_taken < models.Trip.seats,
        ),
    )

    # Фильтр по дате: если дата передана — показываем только её (+ legacy записи без даты)
    if date:
        trip_query = trip_query.filter(
            _or(models.Trip.date == date, models.Trip.date.is_(None))
        )

    potential_trips = trip_query.order_by(models.Trip.id.desc()).limit(200).all()
    search_o_coords = resolve_coords(origin, origin_lat, origin_lng)
    search_d_coords = resolve_coords(destination, dest_lat, dest_lng)
    my_total = parse_time_minutes(time)

    ranked_matches: list[tuple[int, float, int, models.Trip, str, Optional[float]]] = []
    match_priority = {"exact": 0, "corridor": 1, "text": 2}

    for trip in potential_trips:
        cand_o_coords = resolve_coords(trip.origin, trip.origin_lat, trip.origin_lng)
        cand_d_coords = resolve_coords(trip.destination, trip.dest_lat, trip.dest_lng)
        matched, match_type, detour_km = evaluate_trip_match(
            searcher_role=role,
            searcher_origin=origin,
            searcher_dest=destination,
            candidate_origin=trip.origin,
            candidate_dest=trip.destination,
            searcher_origin_coords=search_o_coords,
            searcher_dest_coords=search_d_coords,
            candidate_origin_coords=cand_o_coords,
            candidate_dest_coords=cand_d_coords,
        )
        if not matched or not match_type:
            continue

        # Сравниваем время (разница не более 30 минут)
        t_total = parse_time_minutes(trip.time)
        circular_diff = 0
        if my_total is not None and t_total is not None:
            diff = abs(my_total - t_total)
            circular_diff = min(diff, 1440 - diff)
            if circular_diff > 30:
                continue

        ranked_matches.append(
            (
                match_priority.get(match_type, 2),
                detour_km if detour_km is not None else 99.0,
                circular_diff,
                trip,
                match_type,
                detour_km,
            )
        )

    ranked_matches.sort(key=lambda row: (row[0], row[1], row[2], -row[3].id))

    # Поиск доступен посторонним: номер машины раскрываем только после
    # принятия поездки, когда профиль уже доступен через /users/{id}.
    result = []
    for _, _, _, trip, match_type, detour_km in ranked_matches:
        item = schemas.Trip.model_validate(trip)
        item.match_type = match_type
        item.detour_km = detour_km
        trip_o = resolve_coords(trip.origin, trip.origin_lat, trip.origin_lng)
        trip_d = resolve_coords(trip.destination, trip.dest_lat, trip.dest_lng)
        dist_km, eta_min = estimate_route_metrics(trip_o, trip_d)
        item.distance_km = dist_km
        item.eta_minutes = eta_min
        if item.user is not None:
            item.user.car_plate = None
        result.append(item)
    record_funnel_event(
        db,
        "search",
        current_user.id,
        role=role,
        meta=f"results:{len(result)}",
        commit=True,
    )
    return result


def _feed_area(
    label: Optional[str],
    lat: Optional[float],
    lng: Optional[float],
) -> Optional[Place]:
    """Map a trip endpoint to a catalog area, never to an exact address."""
    if isinstance(lat, (int, float)) and isinstance(lng, (int, float)):
        place = nearest_place(float(lat), float(lng))
        if place is not None:
            return place
    return find_place(label or "")


@router.get("/feed", response_model=List[schemas.Trip])
def get_feed(
    role: Literal["all", "driver", "passenger"] = "all",
    date: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    limit: int = Query(30, ge=1, le=100),
    offset: int = Query(0, ge=0, le=1000),
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Active driver trips and passenger requests, with area-level locations.

    Exact pickup/dropoff stays private until a request is accepted; the feed
    returns the nearest catalog area instead of the raw address. Car plates and
    phone numbers are never exposed here.
    """
    enforce_user_limit_sync(current_user.id, "trip.feed", 120, 60)
    today = get_bishkek_today_str()

    query = db.query(models.Trip).options(joinedload(models.Trip.user)).filter(
        models.Trip.role.in_(("driver", "passenger")),
        models.Trip.status.in_(("active", "scheduled")),
        models.Trip.user_id != current_user.id,
    )
    if role != "all":
        query = query.filter(models.Trip.role == role)
    if date:
        query = query.filter(_or(models.Trip.date == date, models.Trip.date.is_(None)))
    else:
        query = query.filter(_or(models.Trip.date >= today, models.Trip.date.is_(None)))
    # Drivers with no free seats are not useful in an active feed.
    query = query.filter(
        _or(
            models.Trip.role != "driver",
            models.Trip.seats.is_(None),
            models.Trip.seats_taken.is_(None),
            models.Trip.seats_taken < models.Trip.seats,
        )
    )

    rows = (
        query.order_by(
            models.Trip.date.asc().nulls_last(),
            models.Trip.time.asc(),
            models.Trip.id.desc(),
        )
        .offset(offset)
        .limit(limit)
        .all()
    )

    result: List[schemas.Trip] = []
    for trip in rows:
        item = schemas.Trip.model_validate(trip)
        origin = _feed_area(trip.origin, trip.origin_lat, trip.origin_lng)
        destination = _feed_area(trip.destination, trip.dest_lat, trip.dest_lng)
        item.origin = origin.name if origin else "Бишкек"
        item.destination = destination.name if destination else "Бишкек"
        item.origin_lat = origin.lat if origin else None
        item.origin_lng = origin.lng if origin else None
        item.dest_lat = destination.lat if destination else None
        item.dest_lng = destination.lng if destination else None
        item.location_hidden = True
        if item.user is not None:
            item.user.car_plate = None
        result.append(item)
    return result


@router.post("/{trip_id}/ws-ticket")
def create_trip_ws_ticket(
    trip_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Выдаёт короткоживущий ticket для WebSocket-чата поездки."""
    if not is_trip_participant(db, trip_id, current_user.id):
        raise HTTPException(status_code=403, detail="Access denied to this trip chat")
    return {
        "ticket": auth_service.create_ws_ticket(
            current_user.id, trip_id, current_user.token_version or 0
        ),
        "expires_in": auth_service.WS_TICKET_EXPIRE_SECONDS,
    }

@router.get("/{trip_id}", response_model=schemas.Trip)
def get_trip_detail(trip_id: int, current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Return a trip to its driver or an accepted participant.

    Non-participants receive 404 rather than 403 to avoid leaking trip IDs.
    The response uses the existing ``Trip`` schema, so no public fields change.
    """
    trip = db.query(models.Trip).filter(models.Trip.id == trip_id).first()
    if not trip or not is_trip_participant(db, trip_id, current_user.id):
        raise HTTPException(status_code=404, detail="Trip not found")
    return trip


@router.get("/{trip_id}/messages", response_model=List[schemas.ChatMessage])
def get_trip_messages(trip_id: int, current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Возвращает историю сообщений поездки с обязательной проверкой прав доступа."""
    if not is_trip_participant(db, trip_id, current_user.id):
        raise HTTPException(status_code=403, detail="Access denied to this trip chat")
    messages = db.query(models.ChatMessage).filter(models.ChatMessage.trip_id == trip_id).all()
    return messages


def _is_late_cancellation(trip: models.Trip, has_accepted: bool) -> bool:
    """True if cancelling with accepted co-travelers within 30 minutes before departure."""
    if not has_accepted or not trip.time:
        return False
    mins = parse_time_minutes(trip.time)
    if mins is None:
        return False
    now_kg = get_bishkek_now()
    base_date = now_kg.date()
    if trip.date:
        try:
            base_date = datetime.strptime(trip.date, "%Y-%m-%d").date()
        except ValueError:
            return False
    dep_dt = datetime(
        base_date.year,
        base_date.month,
        base_date.day,
        mins // 60,
        mins % 60,
        tzinfo=now_kg.tzinfo,
    )
    seconds_until = (dep_dt - now_kg).total_seconds()
    return 0 <= seconds_until <= 1800


def _schedule_next_recurring_trip(
    db: Session,
    completed_trip: models.Trip,
    today_str: str,
) -> Optional[models.Trip]:
    """Create the next scheduled occurrence when a recurring trip completes."""
    if not completed_trip.recurrence_days:
        return None
    weekdays = {
        int(part)
        for part in completed_trip.recurrence_days.split(",")
        if part.strip().isdigit() and 0 <= int(part) <= 6
    }
    if not weekdays:
        return None

    today_date = datetime.strptime(today_str, "%Y-%m-%d").date()
    base_date = today_date
    if completed_trip.date:
        try:
            parsed = datetime.strptime(completed_trip.date, "%Y-%m-%d").date()
            if parsed > base_date:
                base_date = parsed
        except ValueError:
            pass

    next_date_str: Optional[str] = None
    for offset in range(1, 8):
        candidate = base_date + timedelta(days=offset)
        if candidate.weekday() in weekdays:
            next_date_str = candidate.isoformat()
            break
    if not next_date_str:
        return None

    existing = (
        db.query(models.Trip.id)
        .filter(
            models.Trip.user_id == completed_trip.user_id,
            models.Trip.role == completed_trip.role,
            models.Trip.origin == completed_trip.origin,
            models.Trip.destination == completed_trip.destination,
            models.Trip.date == next_date_str,
            models.Trip.time == completed_trip.time,
            models.Trip.status.in_(("active", "scheduled", "matched")),
        )
        .first()
    )
    if existing:
        return None

    next_trip = models.Trip(
        user_id=completed_trip.user_id,
        role=completed_trip.role,
        origin=completed_trip.origin,
        destination=completed_trip.destination,
        origin_lat=completed_trip.origin_lat,
        origin_lng=completed_trip.origin_lng,
        dest_lat=completed_trip.dest_lat,
        dest_lng=completed_trip.dest_lng,
        time=completed_trip.time,
        date=next_date_str,
        seats=completed_trip.seats or 3,
        seats_taken=0,
        price_per_seat=completed_trip.price_per_seat or 0,
        recurrence_days=completed_trip.recurrence_days,
        status="scheduled",
    )
    db.add(next_trip)
    db.flush()
    return next_trip


@router.patch("/{trip_id}/status")
async def update_trip_status(
    trip_id: int,
    status_update: schemas.TripStatusUpdate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Обновляет статус поездки.

    Поддерживаемые переходы:
      active | matched | in_progress | completed — управляет водитель.
      passenger_cancelled — пассажир выходит из поездки; водитель получает SSE.
    """
    import json as _json

    await enforce_user_limit(current_user.id, "trip.status", 60, 60)
    trip = db.query(models.Trip).filter(models.Trip.id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")

    old_status = trip.status
    new_status = status_update.status
    today = get_bishkek_today_str()

    def _update_passenger_trip(requester_trip_id: Optional[int], passenger_id: int, completed: bool) -> None:
        """Синхронизирует собственную поездку пассажира с решением водителя."""
        if not requester_trip_id:
            return
        p_trip = db.query(models.Trip).filter(
            models.Trip.id == requester_trip_id,
            models.Trip.user_id == passenger_id,
        ).first()
        if not p_trip:
            return
        if completed:
            p_trip.status = "completed"
        elif p_trip.status in ("active", "matched", "scheduled"):
            p_trip.status = "scheduled" if (p_trip.date and p_trip.date > today) else "active"

    # --- Пассажир отменяет участие ---
    if (new_status in ("passenger_cancelled", "cancelled")) and trip.user_id != current_user.id:
        req = db.query(models.TripRequest).filter(
            models.TripRequest.trip_id == trip_id,
            models.TripRequest.requester_id == current_user.id,
            models.TripRequest.status == "accepted",
        ).first()
        if not req:
            raise HTTPException(status_code=403, detail="Вы не участник этой поездки")

        req.status = "cancelled"
        if trip.seats_taken and trip.seats_taken > 0:
            trip.seats_taken -= 1
        # Если поездка была "matched", но теперь есть свободные места — возвращаем в active / scheduled
        if trip.status == "matched" and (trip.seats_taken or 0) < (trip.seats or 3):
            trip.status = "scheduled" if (trip.date and trip.date > today) else "active"

        _update_passenger_trip(req.requester_trip_id, current_user.id, completed=False)
        late_cancel = _is_late_cancellation(trip, has_accepted=True)
        if late_cancel:
            current_user.late_cancellations = (current_user.late_cancellations or 0) + 1
        db.add(models.AuditLog(
            actor_id=current_user.id,
            action="trip.passenger_cancelled",
            entity_type="trip",
            entity_id=trip_id,
            details=_json.dumps({"from": old_status, "request_id": req.id, "late_cancellation": late_cancel}),
        ))
        db.commit()

        await publish_driver_event(trip.user_id, _json.dumps({
            "event": "passenger_cancelled",
            "trip_id": trip_id,
            "passenger_name": current_user.name,
        }))
        return {
            "id": trip_id,
            "status": "passenger_cancelled",
            "late_cancellation": late_cancel,
            "late_cancellations": current_user.late_cancellations or 0,
        }

    # Пассажир завершает поездку со своей стороны (после отправки отзыва)
    if new_status == "completed" and trip.user_id != current_user.id:
        req = db.query(models.TripRequest).filter(
            models.TripRequest.trip_id == trip_id,
            models.TripRequest.requester_id == current_user.id,
            models.TripRequest.status == "accepted",
        ).first()
        if not req:
            raise HTTPException(status_code=403, detail="Вы не участник этой поездки")

        req.status = "completed"
        _update_passenger_trip(req.requester_trip_id, current_user.id, completed=True)
        db.add(models.AuditLog(
            actor_id=current_user.id,
            action="trip.passenger_completed",
            entity_type="trip",
            entity_id=trip_id,
            details=_json.dumps({"from": old_status, "request_id": req.id}),
        ))
        db.commit()
        return {"id": trip_id, "status": "passenger_completed"}

    # --- Водитель управляет статусом ---
    if trip.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Only the driver can change trip status")
    if new_status == "passenger_cancelled":
        raise HTTPException(status_code=400, detail="passenger_cancelled is only for passengers")

    trip.status = new_status
    notifications: list[tuple[int, str]] = []
    next_recurring: Optional[models.Trip] = None
    late_cancel = False

    if new_status == "in_progress":
        record_funnel_event(db, "trip_started", current_user.id, role="driver")

    elif new_status == "completed":
        accepted = db.query(models.TripRequest).filter(
            models.TripRequest.trip_id == trip_id,
            models.TripRequest.status == "accepted",
        ).all()
        event_data = _json.dumps({"event": "trip_completed", "trip_id": trip_id})
        for r in accepted:
            r.status = "completed"
            _update_passenger_trip(r.requester_trip_id, r.requester_id, completed=True)
            if r.requester_id:
                notifications.append((r.requester_id, event_data))
        record_funnel_event(db, "trip_completed", current_user.id, role="driver")
        next_recurring = _schedule_next_recurring_trip(db, trip, today)

    elif new_status == "cancelled":
        accepted = db.query(models.TripRequest).filter(
            models.TripRequest.trip_id == trip_id,
            models.TripRequest.status == "accepted",
        ).all()
        late_cancel = _is_late_cancellation(trip, has_accepted=bool(accepted))
        if late_cancel:
            current_user.late_cancellations = (current_user.late_cancellations or 0) + 1
        event_data = _json.dumps({
            "event": "trip_cancelled",
            "trip_id": trip_id,
            "driver_name": current_user.name,
        })
        for r in accepted:
            r.status = "cancelled"
            _update_passenger_trip(r.requester_trip_id, r.requester_id, completed=False)
            if r.requester_id:
                notifications.append((r.requester_id, event_data))
        trip.seats_taken = 0

    db.add(models.AuditLog(
        actor_id=current_user.id,
        action="trip.status_changed",
        entity_type="trip",
        entity_id=trip_id,
        details=_json.dumps({
            "from": old_status,
            "to": new_status,
            "role": "driver",
            "late_cancellation": late_cancel,
        }),
    ))

    # Сначала фиксируем изменения в БД, затем уведомляем: обрыв SSE не должен
    # откатывать уже принятое пользователем решение.
    db.commit()

    if new_status in ("completed", "cancelled", "passenger_cancelled"):
        clear_trip_locations(trip_id)

    for user_id, payload in notifications:
        await publish_requester_event(user_id, payload)

    resp_body: dict = {"id": trip_id, "status": new_status}
    if new_status == "cancelled":
        resp_body["late_cancellation"] = late_cancel
        resp_body["late_cancellations"] = current_user.late_cancellations or 0
    if next_recurring is not None:
        resp_body["next_scheduled_trip"] = {
            "id": next_recurring.id,
            "date": next_recurring.date,
        }
    return resp_body


@router.delete("/{trip_id}")
async def cancel_trip(
    trip_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Отмена/удаление своей поездки с синхронизацией связанных заявок."""
    import json as _json

    await enforce_user_limit(current_user.id, "trip.cancel", 10, 60)
    trip = db.query(models.Trip).filter(
        models.Trip.id == trip_id,
        models.Trip.user_id == current_user.id,
    ).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found or access denied")

    today = get_bishkek_today_str()
    driver_notifications: list[tuple[int, str]] = []
    passenger_notifications: list[tuple[int, str]] = []

    # 1. Пользователь удаляет свою поисковую поездку как пассажир.
    #    Нужно освободить места в поездках водителей, которые уже приняли его.
    own_requests = db.query(models.TripRequest).filter(
        models.TripRequest.requester_trip_id == trip_id,
        models.TripRequest.requester_id == current_user.id,
        models.TripRequest.status == "accepted",
    ).all()
    late_cancel = False
    for r in own_requests:
        driver_trip = db.query(models.Trip).filter(models.Trip.id == r.trip_id).first()
        if driver_trip:
            if _is_late_cancellation(driver_trip, has_accepted=True):
                late_cancel = True
            if driver_trip.seats_taken and driver_trip.seats_taken > 0:
                driver_trip.seats_taken -= 1
            if driver_trip.status == "matched" and (driver_trip.seats_taken or 0) < (driver_trip.seats or 3):
                driver_trip.status = "scheduled" if (driver_trip.date and driver_trip.date > today) else "active"
            if driver_trip.user_id:
                driver_notifications.append((
                    driver_trip.user_id,
                    _json.dumps({
                        "event": "passenger_cancelled",
                        "trip_id": driver_trip.id,
                        "passenger_name": current_user.name,
                    }),
                ))

    # 2. Пользователь удаляет свою поездку как водитель — уведомляем пассажиров.
    accepted = db.query(models.TripRequest).filter(
        models.TripRequest.trip_id == trip_id,
        models.TripRequest.status == "accepted",
    ).all()
    if accepted and _is_late_cancellation(trip, has_accepted=True):
        late_cancel = True
    if late_cancel:
        current_user.late_cancellations = (current_user.late_cancellations or 0) + 1
    for r in accepted:
        if r.requester_trip_id:
            p_trip = db.query(models.Trip).filter(
                models.Trip.id == r.requester_trip_id,
                models.Trip.user_id == r.requester_id,
            ).first()
            if p_trip and p_trip.status in ("active", "matched", "scheduled"):
                p_trip.status = "scheduled" if (p_trip.date and p_trip.date > today) else "active"
        if r.requester_id:
            passenger_notifications.append((
                r.requester_id,
                _json.dumps({
                    "event": "trip_cancelled",
                    "trip_id": trip_id,
                    "driver_name": current_user.name,
                }),
            ))

    db.add(models.AuditLog(
        actor_id=current_user.id,
        action="trip.deleted",
        entity_type="trip",
        entity_id=trip_id,
        details=_json.dumps({"from": trip.status, "role": trip.role}),
    ))

    # Безопасная очистка зависимых сущностей перед удалением
    db.query(models.ChatMessage).filter(models.ChatMessage.trip_id == trip_id).delete(synchronize_session=False)
    db.query(models.TripRequest).filter(
        (models.TripRequest.trip_id == trip_id) | (models.TripRequest.requester_trip_id == trip_id)
    ).delete(synchronize_session=False)
    db.delete(trip)
    db.commit()
    clear_trip_locations(trip_id)

    for user_id, payload in driver_notifications:
        await publish_driver_event(user_id, payload)
    for user_id, payload in passenger_notifications:
        await publish_requester_event(user_id, payload)

    return {
        "id": trip_id,
        "deleted": True,
        "late_cancellation": late_cancel,
        "late_cancellations": current_user.late_cancellations or 0,
    }


@router.post("/{trip_id}/panic")
async def send_panic_alert(
    trip_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Пассажир нажал тревожную кнопку — отправляем уведомление в Telegram поддержки.
    TELEGRAM_ADMIN_CHAT_ID должен быть задан в env (chat_id группы или личного чата поддержки).
    """
    await enforce_user_limit(current_user.id, "trip.panic", 5, 60)
    trip = db.query(models.Trip).filter(models.Trip.id == trip_id).first()
    if not trip or not is_trip_participant(db, trip_id, current_user.id):
        raise HTTPException(status_code=403, detail="Только участник поездки может отправить сигнал тревоги")

    # Shared per-trip 30s cooldown via Redis (or bounded in-memory fallback).
    if not await get_rate_limiter().hit(f"trip:panic:cooldown:{trip_id}", 1, 30):
        raise HTTPException(status_code=429, detail="Сигнал тревоги уже отправлен. Пожалуйста, подождите.")

    admin_chat_id = os.environ.get("TELEGRAM_ADMIN_CHAT_ID")
    bot_token = os.environ.get("TELEGRAM_BOT_TOKEN")

    if not bot_token:
        return {"sent": False, "reason": "bot_token_missing"}

    # Если нет admin chat — fallback: отправляем самому пользователю
    if not admin_chat_id:
        admin_chat_id = auth_service.get_telegram_chat_id(current_user.phone, db)

    if not admin_chat_id:
        return {"sent": False, "reason": "no_chat_id"}

    safe_name = html.escape(current_user.name or "Пользователь")
    safe_phone = html.escape(current_user.phone or "")
    safe_origin = html.escape(trip.origin or "")
    safe_dest = html.escape(trip.destination or "")
    safe_time = html.escape(trip.time or "")

    msg_parts = [
        "🚨 <b>ТРЕВОГА — ПАССАЖИР В ОПАСНОСТИ!</b>",
        "",
        f"👤 <b>{safe_name}</b>",
        f"📱 <code>{safe_phone}</code>",
        f"🚗 Поездка #<b>{trip_id}</b>",
        f"📍 {safe_origin} → {safe_dest}",
        f"🕐 {safe_time}",
        "",
        "⚠️ Срочно свяжитесь с пассажиром!",
    ]
    message = "\n".join(msg_parts)

    try:
        async with httpx.AsyncClient(timeout=5) as client:
            resp = await client.post(
                f"https://api.telegram.org/bot{bot_token}/sendMessage",
                json={
                    "chat_id": admin_chat_id,
                    "text": message,
                    "parse_mode": "HTML",
                },
            )
        return {"sent": resp.status_code == 200}
    except Exception as e:
        # Never return transport text to the client: it can include the Telegram
        # URL and therefore the bot token.
        logger.warning("[Panic] Telegram delivery failed: %s", type(e).__name__)
        return {"sent": False, "reason": "delivery_failed"}

@router.get("/{trip_id}/passengers")
def get_trip_passengers(trip_id: int, current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Список принятых пассажиров для поездки водителя"""
    trip = db.query(models.Trip).filter(models.Trip.id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")

    if not is_trip_participant(db, trip_id, current_user.id):
        raise HTTPException(status_code=403, detail="Access denied to passenger list")

    accepted = db.query(models.TripRequest).filter(
        models.TripRequest.trip_id == trip_id,
        models.TripRequest.status == "accepted"
    ).all()

    requester_ids = {r.requester_id for r in accepted if r.requester_id}
    users_map: dict[int, models.User] = {}
    if requester_ids:
        users_map = {
            u.id: u for u in db.query(models.User).filter(models.User.id.in_(requester_ids)).all()
        }

    passengers = []
    for r in accepted:
        user = users_map.get(r.requester_id)
        if user:
            passengers.append({
                "id": user.id,
                "name": user.name,
                "photo": user.photo,
                "trust_rating": user.trust_rating,
                "is_verified": user.is_verified,
                "request_id": r.id,
            })

    return {
        "trip_id": trip_id,
        "seats": trip.seats or 3,
        "seats_taken": trip.seats_taken or 0,
        "passengers": passengers,
    }


@router.get("/{trip_id}/payment")
def get_trip_payment(
    trip_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Платёжные реквизиты водителя — только участникам конкретной поездки."""
    trip = db.query(models.Trip).filter(models.Trip.id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    if not is_trip_participant(db, trip_id, current_user.id):
        raise HTTPException(status_code=403, detail="Access denied to payment details")

    owner = db.query(models.User).filter(models.User.id == trip.user_id).first()
    if not owner:
        raise HTTPException(status_code=404, detail="Driver not found")

    db.add(models.AuditLog(
        actor_id=current_user.id,
        action="payment.view",
        entity_type="trip",
        entity_id=trip_id,
        details=json.dumps({"driver_id": owner.id}),
    ))
    db.commit()

    return {
        "driver_id": owner.id,
        "driver_name": owner.name,
        "mbank_phone": owner.mbank_phone,
        "elkart_number": owner.elkart_number,
        "phone": owner.phone,
    }


@router.post("/{trip_id}/messages", response_model=schemas.ChatMessage)
async def send_trip_message(
    trip_id: int,
    message: schemas.ChatMessageInput,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Отправка сообщения через REST с теми же правами, что и WebSocket."""
    import json as _json

    await enforce_user_limit(current_user.id, "trip.message", 30, 60)
    if not is_trip_participant(db, trip_id, current_user.id):
        raise HTTPException(status_code=403, detail="Access denied to this trip chat")

    text = message.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Message cannot be empty")

    timestamp = get_bishkek_now().strftime("%I:%M %p")
    new_msg = models.ChatMessage(
        trip_id=trip_id,
        sender_id=current_user.id,
        text=text,
        timestamp=timestamp,
    )
    db.add(new_msg)
    db.commit()
    db.refresh(new_msg)

    await publish_chat_message(trip_id, _json.dumps({
        "id": new_msg.id,
        "text": text,
        "sender_id": current_user.id,
        "sender_name": current_user.name,
        "timestamp": timestamp,
        "trip_id": trip_id,
    }))

    return new_msg


def _serialize_inquiry_msg(row: models.TripInquiry) -> schemas.TripInquiryMessageOut:
    return schemas.TripInquiryMessageOut(
        id=row.id,
        trip_id=row.trip_id,
        asker_id=row.asker_id,
        sender_id=row.sender_id,
        sender_name=row.sender.name if row.sender else None,
        sender_photo=row.sender.photo if row.sender else None,
        text=row.text,
        created_at=row.created_at.isoformat() if row.created_at else "",
    )


@router.get("/{trip_id}/inquiries", response_model=schemas.TripInquiriesResponse)
def get_trip_inquiries(
    trip_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Возвращает ветки пред-чата по объявлению: все для автора, либо только свою ветку для гостя."""
    enforce_user_limit_sync(current_user.id, "trip.inquiry.read", 60, 60)
    trip = db.query(models.Trip).filter(models.Trip.id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")

    is_owner = trip.user_id == current_user.id
    query = (
        db.query(models.TripInquiry)
        .options(joinedload(models.TripInquiry.asker), joinedload(models.TripInquiry.sender))
        .filter(models.TripInquiry.trip_id == trip_id)
    )
    if not is_owner:
        query = query.filter(models.TripInquiry.asker_id == current_user.id)

    rows = query.order_by(models.TripInquiry.id.asc()).limit(200).all()
    threads_map: dict[int, schemas.TripInquiryThreadOut] = {}
    for row in rows:
        thread = threads_map.get(row.asker_id)
        if thread is None:
            asker = row.asker
            thread = schemas.TripInquiryThreadOut(
                asker_id=row.asker_id,
                asker_name=asker.name if asker else None,
                asker_photo=asker.photo if asker else None,
                asker_rating=float(asker.trust_rating) if asker and asker.trust_rating is not None else 5.0,
                asker_verified=bool(asker.is_verified) if asker else False,
                messages=[],
            )
            threads_map[row.asker_id] = thread
        thread.messages.append(_serialize_inquiry_msg(row))

    return schemas.TripInquiriesResponse(
        trip_id=trip_id,
        is_owner=is_owner,
        threads=list(threads_map.values()),
    )


@router.post("/{trip_id}/inquiries", response_model=schemas.TripInquiryMessageOut)
async def create_trip_inquiry(
    trip_id: int,
    payload: schemas.TripInquiryCreate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Отправка сообщения в пред-чат по объявлению без создания заявки на поездку."""
    await enforce_user_limit(current_user.id, "trip.inquiry", 20, 3600)
    trip = db.query(models.Trip).filter(models.Trip.id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    if trip.status not in ("active", "scheduled", "matched"):
        raise HTTPException(status_code=400, detail="Trip is not open for inquiries")

    is_owner = trip.user_id == current_user.id
    if is_owner:
        if not payload.asker_id or payload.asker_id == current_user.id:
            raise HTTPException(status_code=400, detail="Specify a passenger asker_id to reply")
        asker = (
            db.query(models.User)
            .filter(models.User.id == payload.asker_id, models.User.is_blocked.is_(False))
            .first()
        )
        if not asker:
            raise HTTPException(status_code=404, detail="Asker not found")
        asker_id = asker.id
    else:
        asker_id = current_user.id

    row = models.TripInquiry(
        trip_id=trip_id,
        asker_id=asker_id,
        sender_id=current_user.id,
        text=payload.text,
    )
    db.add(row)
    db.commit()
    db.refresh(row)

    target_id = asker_id if is_owner else trip.user_id
    if target_id and target_id != current_user.id:
        event_payload = json.dumps({
            "event": "trip_inquiry",
            "trip_id": trip_id,
            "asker_id": asker_id,
            "sender_id": current_user.id,
            "sender_name": current_user.name,
            "text": payload.text[:120],
        })
        if is_owner:
            await publish_requester_event(target_id, event_payload)
        else:
            await publish_driver_event(target_id, event_payload)

    return schemas.TripInquiryMessageOut(
        id=row.id,
        trip_id=row.trip_id,
        asker_id=row.asker_id,
        sender_id=row.sender_id,
        sender_name=current_user.name,
        sender_photo=current_user.photo,
        text=row.text,
        created_at=row.created_at.isoformat() if row.created_at else "",
    )


@router.put("/{trip_id}/location", response_model=schemas.TripLiveLocationsResponse)
def update_trip_live_location(
    trip_id: int,
    payload: schemas.LiveLocationUpdate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Обновляет эфемерные live-координаты участника (opt-in, хранение только в TTL-кеше)."""
    enforce_user_limit_sync(current_user.id, "trip.location", 120, 60)
    trip = db.query(models.Trip).filter(models.Trip.id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    if not is_trip_participant(db, trip_id, current_user.id):
        raise HTTPException(status_code=403, detail="Access denied to this trip")
    if trip.status not in ("active", "matched", "in_progress", "scheduled"):
        raise HTTPException(status_code=400, detail="Trip is not active")

    role = "driver" if trip.user_id == current_user.id else "passenger"
    set_live_location(
        trip_id,
        current_user.id,
        name=current_user.name,
        role=role,
        lat=payload.lat,
        lng=payload.lng,
        accuracy_m=payload.accuracy_m,
    )
    return schemas.TripLiveLocationsResponse(
        trip_id=trip_id,
        locations=get_live_locations(trip_id),
    )


@router.get("/{trip_id}/locations", response_model=schemas.TripLiveLocationsResponse)
def get_trip_live_locations(
    trip_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Возвращает активные opt-in координаты участников поездки."""
    enforce_user_limit_sync(current_user.id, "trip.location.read", 120, 60)
    trip = db.query(models.Trip).filter(models.Trip.id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    if not is_trip_participant(db, trip_id, current_user.id):
        raise HTTPException(status_code=403, detail="Access denied to this trip")
    return schemas.TripLiveLocationsResponse(
        trip_id=trip_id,
        locations=get_live_locations(trip_id),
    )


@router.delete("/{trip_id}/location")
def stop_trip_live_location(
    trip_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Немедленно прекращает публикацию геопозиции участника."""
    enforce_user_limit_sync(current_user.id, "trip.location", 120, 60)
    if not is_trip_participant(db, trip_id, current_user.id):
        raise HTTPException(status_code=403, detail="Access denied to this trip")
    clear_live_location(trip_id, current_user.id)
    return {"ok": True}


@router.get("/{trip_id}/pickup-plan", response_model=schemas.PickupPlanResponse)
async def get_trip_pickup_plan(
    trip_id: int,
    radius_m: float = Query(350.0, ge=100.0, le=1000.0),
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Рассчитывает кластеры (~350 м) и оптимальные точки сбора попутчиков вдоль маршрута водителя."""
    await enforce_user_limit(current_user.id, "trip.pickup_plan", 60, 60)
    trip = db.query(models.Trip).filter(models.Trip.id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    if not is_trip_participant(db, trip_id, current_user.id):
        raise HTTPException(status_code=403, detail="Access denied to this trip")

    driver_origin = resolve_coords(trip.origin, trip.origin_lat, trip.origin_lng)
    driver_dest = resolve_coords(trip.destination, trip.dest_lat, trip.dest_lng)

    accepted_reqs = (
        db.query(models.TripRequest)
        .filter(
            models.TripRequest.trip_id == trip_id,
            models.TripRequest.status == "accepted",
        )
        .all()
    )
    req_trip_ids = [r.requester_trip_id for r in accepted_reqs if r.requester_trip_id]
    req_trips_by_id = {}
    if req_trip_ids:
        for t_row in db.query(models.Trip).filter(models.Trip.id.in_(req_trip_ids)).all():
            req_trips_by_id[t_row.id] = t_row

    user_ids = [r.requester_id for r in accepted_reqs if r.requester_id]
    users_by_id = {}
    if user_ids:
        for u_row in db.query(models.User).filter(models.User.id.in_(user_ids)).all():
            users_by_id[u_row.id] = u_row

    passenger_points: list[dict] = []
    for req in accepted_reqs:
        p_trip = req_trips_by_id.get(req.requester_trip_id) if req.requester_trip_id else None
        p_user = users_by_id.get(req.requester_id)
        if not p_trip:
            continue
        p_coords = resolve_coords(p_trip.origin, p_trip.origin_lat, p_trip.origin_lng)
        if not p_coords:
            continue
        passenger_points.append({
            "user_id": req.requester_id,
            "name": p_user.name if p_user else None,
            "origin": p_trip.origin,
            "lat": p_coords[0],
            "lng": p_coords[1],
        })

    plan = await build_pickup_plan(
        driver_origin,
        driver_dest,
        passenger_points,
        radius_m=radius_m,
    )
    return schemas.PickupPlanResponse(trip_id=trip_id, **plan)
