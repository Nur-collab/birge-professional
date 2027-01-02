"""Trip, chat and payment routes."""
import asyncio
from datetime import datetime
import html
import json
import logging
import math
import os
from typing import Annotated, List, Literal, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import and_ as _and, case, func, or_ as _or
from sqlalchemy.orm import Session, contains_eager, defer, joinedload

import auth as auth_service
import models
import schemas
from analytics import record_funnel_event
from database import SessionLocal, get_db
from dependencies import get_current_user, snapshot_user_ref
from geo import (
    estimate_route_metrics,
    forward_geocode,
    get_route_preview,
    nearest_place,
    prefetch_exact_coords,
    resolve_coords,
    resolve_coords_async,
    reverse_geocode,
)
from places import Place, find_place
from live_locations import clear_live_location, clear_trip_locations, get_live_locations
from push_service import schedule_push_to_user
from rate_limit import enforce_user_limit, enforce_user_limit_sync, get_rate_limiter
from realtime import (
    is_trip_participant,
    publish_chat_message,
    publish_driver_event,
    publish_requester_event,
)
from time_utils import get_bishkek_now, get_bishkek_today_str, parse_time_minutes
from trip_matching import (
    INQUIRY_STATUSES,
    OPEN_MATCH_STATUSES,
    MatchQuery,
    default_seats,
    free_seats,
    is_own_listing,
    match_trip_pair,
    query_from_trip,
    route_matches,
    select_own_trip,
)
from trip_locks import (
    booking_seats_count,
    count_driver_trips_for_date,
    list_trip_participant_ids,
    lock_current_user,
    lock_trip_rows,
    release_driver_seats,
    schedule_next_recurring_trip,
)

logger = logging.getLogger("birge")
router = APIRouter(prefix="/trips", tags=["trips"])


@router.post("/", response_model=schemas.Trip)
def create_trip(trip: schemas.TripCreate, current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    enforce_user_limit_sync(current_user.id, "trip.create", 20, 3600)
    # Lock the actor row so concurrent driver requests cannot bypass the
    # 3-trips/day cap, and reject a creation that waited while the account was
    # deleted.  This is the same first lock as account deletion.
    user = lock_current_user(db, current_user)
    if not user:
        raise HTTPException(status_code=401, detail="Session has been revoked")

    today_str = get_bishkek_today_str()

    trip_data = trip.model_dump()
    trip_data["user_id"] = user.id
    if trip_data.get("date") and trip_data["date"] < today_str:
        raise HTTPException(
            status_code=400,
            detail="Дата поездки не может быть в прошлом",
        )

    # Enforce the anti-taxi cap (3 non-cancelled driver trips) per target trip.date,
    # not per creation date, so planning future days neither burns today's slots
    # nor allows booking 6 trips onto tomorrow across midnight.
    quota_date = trip_data.get("date") or today_str
    if trip.role == "driver":
        if count_driver_trips_for_date(db, user.id, quota_date) >= 3:
            raise HTTPException(
                status_code=400,
                detail=f"Daily driver trip limit (3) exceeded for {quota_date}",
            )

    # «Договорная» и «бесплатно» — разные вещи: при договорной цене фиксированная
    # сумма не хранится, иначе UI покажет 0 сом как бесплатную поездку.
    if trip_data.get("price_negotiable"):
        trip_data["price_per_seat"] = 0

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
    db.add(new_trip)
    db.flush()
    if trip.role == "driver":
        user.trips_today = count_driver_trips_for_date(db, user.id, today_str)
        user.last_trip_date = today_str
    elif user.last_trip_date != today_str:
        user.trips_today = count_driver_trips_for_date(db, user.id, today_str)
        user.last_trip_date = today_str
    db.commit()
    db.refresh(new_trip)
    return new_trip

@router.get("/geocode", response_model=List[schemas.GeocodeResult])
async def geocode_address(
    q: str = Query(..., min_length=2, max_length=120),
    limit: int = Query(5, ge=1, le=10),
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Forward-geocode a Bishkek/Chuy address via curated hubs, cache, Photon, and Nominatim."""
    user_id = current_user.id
    await asyncio.to_thread(db.close)
    await enforce_user_limit(user_id, "trip.geocode", 60, 60)
    return await forward_geocode(q, limit=limit)


@router.get("/reverse-geocode", response_model=schemas.GeocodeResult)
async def reverse_geocode_coords(
    lat: float = Query(..., ge=-90, le=90),
    lng: float = Query(..., ge=-180, le=180),
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Reverse-geocode coordinates into a Bishkek street/landmark label."""
    user_id = current_user.id
    await asyncio.to_thread(db.close)
    await enforce_user_limit(user_id, "trip.geocode", 60, 60)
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
    db: Session = Depends(get_db),
):
    """Return driving polyline geometry, distance_km, and ETA via OSRM + fallback."""
    user_id = current_user.id
    await asyncio.to_thread(db.close)
    await enforce_user_limit(user_id, "trip.geocode", 60, 60)
    from_coords = await resolve_coords_async(origin, origin_lat, origin_lng)
    to_coords = await resolve_coords_async(destination, dest_lat, dest_lng)
    # Never substitute the city centre for an address we could not resolve:
    # the client would render a short fake route instead of its own estimate.
    if from_coords is None or to_coords is None:
        raise HTTPException(
            status_code=422,
            detail="Не удалось определить координаты маршрута",
        )
    return await get_route_preview(from_coords, to_coords)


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


def _resolve_search_trip(
    db: Session,
    user_id: int,
    query: MatchQuery,
    my_trip_id: Optional[int],
) -> Optional[MatchQuery]:
    """Trip-shaped search context, matching the first-message permission.

    A valid ``my_trip_id`` is the listing the owner will write from, so search
    uses it verbatim.  Without a pin, the deterministic own listing wins: the
    smallest car for a driver, the largest party for a passenger.  Search and
    permission then share seats, route, date and time, not just a seat number.

    ``None`` means the user owns trips but none is writable or none can answer
    this search.  Showing candidates anyway would offer a first message that
    cannot be sent, so the caller returns an empty list.  A user with no trips
    at all keeps the stateless query search.
    """
    own_trips = (
        db.query(models.Trip)
        .filter(
            models.Trip.user_id == user_id,
            models.Trip.role == query.role,
            models.Trip.status.in_(INQUIRY_STATUSES),
        )
        .all()
    )
    pinned = next((trip for trip in own_trips if trip.id == my_trip_id), None)
    if my_trip_id is not None:
        if pinned is not None and is_own_listing(query, pinned):
            return query_from_trip(pinned)
        pinned_exists = pinned is not None or (
            db.query(models.Trip.id)
            .filter(
                models.Trip.id == my_trip_id,
                models.Trip.user_id == user_id,
                models.Trip.role == query.role,
            )
            .first()
            is not None
        )
        if pinned_exists:
            return None

    selected = select_own_trip(own_trips, query)
    if selected is not None:
        return query_from_trip(selected)
    if own_trips:
        return None

    today = get_bishkek_today_str()
    recent_closed_query = db.query(models.Trip).filter(
        models.Trip.user_id == user_id,
        models.Trip.role == query.role,
        _or(models.Trip.date >= today, models.Trip.date.is_(None)),
    )
    if query.date:
        recent_closed_query = recent_closed_query.filter(
            _or(models.Trip.date == query.date, models.Trip.date.is_(None))
        )
    recent_closed = recent_closed_query.order_by(models.Trip.id.desc()).limit(20).all()
    has_closed_matching_trip = any(
        route_matches(query, closed_trip).matched for closed_trip in recent_closed
    )
    return None if has_closed_matching_trip else query


def _mask_public_trip_locations(item: schemas.Trip, trip: models.Trip) -> None:
    """Replace exact endpoints with catalog areas for a non-participant view."""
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


# Search prefilter: each route is a straight segment, so its bounding box is
# the box of its two endpoints.  A corridor match means the routes pass within
# 2 km, so this margin cannot drop a real match.
MATCH_PREFILTER_MARGIN_KM = 2.5
MATCH_CANDIDATE_LIMIT = 500
# A 100-result page stays below the search p95 target even with 500 candidates.
MATCH_PAGE_LIMIT_DEFAULT = 100
MATCH_PAGE_LIMIT_MAX = MATCH_CANDIDATE_LIMIT
_KM_PER_DEGREE = 111.32


def _point_box(lat: float, lng: float) -> tuple[float, float, float, float]:
    """Small lat/lng box around one point, wide enough for the corridor."""
    lat_margin = MATCH_PREFILTER_MARGIN_KM / _KM_PER_DEGREE
    lng_margin = MATCH_PREFILTER_MARGIN_KM / (
        _KM_PER_DEGREE * max(0.2, math.cos(math.radians(lat)))
    )
    return (lat - lat_margin, lat + lat_margin, lng - lng_margin, lng + lng_margin)


def _route_box(
    origin: tuple[float, float], dest: tuple[float, float]
) -> tuple[float, float, float, float]:
    """Expanded box of a whole route."""
    lats = (origin[0], dest[0])
    lngs = (origin[1], dest[1])
    center_lat = (min(lats) + max(lats)) / 2.0
    lat_margin = MATCH_PREFILTER_MARGIN_KM / _KM_PER_DEGREE
    lng_margin = MATCH_PREFILTER_MARGIN_KM / (
        _KM_PER_DEGREE * max(0.2, math.cos(math.radians(center_lat)))
    )
    return (
        min(lats) - lat_margin,
        max(lats) + lat_margin,
        min(lngs) - lng_margin,
        max(lngs) + lng_margin,
    )


def _inside_box(lat_column, lng_column, box: tuple[float, float, float, float]):
    lat_low, lat_high, lng_low, lng_high = box
    return _and(
        lat_column >= lat_low,
        lat_column <= lat_high,
        lng_column >= lng_low,
        lng_column <= lng_high,
    )


def _route_prefilter(search_role: str, origin, dest):
    """SQL prefilter that keeps every possible route match.

    Rows without coordinates stay in the query: the matcher can still resolve
    their labels by text.  For a passenger search the candidate driver route
    must cross boxes around both search points.  For a driver search both
    candidate passenger points must sit inside the expanded search route box.
    """
    if origin is None or dest is None:
        return None

    missing_coords = _or(
        models.Trip.origin_lat.is_(None),
        models.Trip.origin_lng.is_(None),
        models.Trip.dest_lat.is_(None),
        models.Trip.dest_lng.is_(None),
    )

    if search_role == "passenger":
        cand_lat_low = case(
            (
                models.Trip.origin_lat <= models.Trip.dest_lat,
                models.Trip.origin_lat,
            ),
            else_=models.Trip.dest_lat,
        )
        cand_lat_high = case(
            (
                models.Trip.origin_lat >= models.Trip.dest_lat,
                models.Trip.origin_lat,
            ),
            else_=models.Trip.dest_lat,
        )
        cand_lng_low = case(
            (
                models.Trip.origin_lng <= models.Trip.dest_lng,
                models.Trip.origin_lng,
            ),
            else_=models.Trip.dest_lng,
        )
        cand_lng_high = case(
            (
                models.Trip.origin_lng >= models.Trip.dest_lng,
                models.Trip.origin_lng,
            ),
            else_=models.Trip.dest_lng,
        )

        def overlaps(box: tuple[float, float, float, float]):
            lat_low, lat_high, lng_low, lng_high = box
            return _and(
                cand_lat_high >= lat_low,
                cand_lat_low <= lat_high,
                cand_lng_high >= lng_low,
                cand_lng_low <= lng_high,
            )

        return _or(
            missing_coords,
            _and(overlaps(_point_box(*origin)), overlaps(_point_box(*dest))),
        )

    box = _route_box(origin, dest)
    return _or(
        missing_coords,
        _and(
            _inside_box(models.Trip.origin_lat, models.Trip.origin_lng, box),
            _inside_box(models.Trip.dest_lat, models.Trip.dest_lng, box),
        ),
    )


@router.get("/matches", response_model=List[schemas.Trip])
def find_matches(
    role: Literal["driver", "passenger"],
    origin: str,
    destination: str,
    time: str,
    date: Optional[str] = None,
    seats: Annotated[Optional[int], Query(ge=1, le=8)] = None,
    my_trip_id: Annotated[Optional[int], Query(ge=1)] = None,
    origin_lat: Annotated[Optional[float], Query(ge=-90, le=90)] = None,
    origin_lng: Annotated[Optional[float], Query(ge=-180, le=180)] = None,
    dest_lat: Annotated[Optional[float], Query(ge=-90, le=90)] = None,
    dest_lng: Annotated[Optional[float], Query(ge=-180, le=180)] = None,
    limit: Annotated[
        int, Query(ge=1, le=MATCH_PAGE_LIMIT_MAX)
    ] = MATCH_PAGE_LIMIT_DEFAULT,
    offset: Annotated[int, Query(ge=0, le=MATCH_CANDIDATE_LIMIT)] = 0,
    poll: bool = False,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
    response: Response = None,
):
    """
    Улучшенный алгоритм поиска попутчиков:
    1. Точное совпадение точек посадки/высадки (радиус 2 км)
    2. Коридорный матчинг маршрута (по пути водителя в пределах 2 км в том же направлении)
    3. Fallback: текстовый поиск с нормализацией
    4. Время: разница не более 30 минут
    5. SQL prefilter по bbox и дате, затем страница limit/offset
    """
    enforce_user_limit_sync(current_user.id, "trip.matches", 60, 60)
    if parse_time_minutes(time) is None:
        raise HTTPException(status_code=422, detail="Invalid time format; expected HH:MM")
    target_role = "passenger" if role == "driver" else "driver"

    # Показываем как 'active', так и 'scheduled' поездки
    trip_query = (
        db.query(models.Trip)
        .join(models.Trip.user)
        .options(contains_eager(models.Trip.user).defer(models.User.payment_details))
        .filter(
            models.Trip.role == target_role,
            models.Trip.status.in_(OPEN_MATCH_STATUSES),
            models.Trip.user_id != current_user.id,
            models.User.is_blocked.is_(False),
        )
    )
    search_trip = _resolve_search_trip(
        db,
        current_user.id,
        MatchQuery(
            role=role,
            origin=origin,
            destination=destination,
            time=time,
            date=date,
            origin_lat=origin_lat,
            origin_lng=origin_lng,
            dest_lat=dest_lat,
            dest_lng=dest_lng,
            seats=seats if seats is not None else default_seats(role),
        ),
        my_trip_id,
    )
    if search_trip is None:
        if response is not None:
            response.headers["X-Has-More"] = "false"
        if not poll and offset == 0:
            record_funnel_event(
                db,
                "search",
                current_user.id,
                role=role,
                meta="results:0",
                commit=True,
            )
        return []
    search_o_coords = resolve_coords(
        search_trip.origin, search_trip.origin_lat, search_trip.origin_lng
    )
    search_d_coords = resolve_coords(
        search_trip.destination, search_trip.dest_lat, search_trip.dest_lng
    )
    route_prefilter = _route_prefilter(
        search_trip.role, search_o_coords, search_d_coords
    )
    if route_prefilter is not None:
        trip_query = trip_query.filter(route_prefilter)

    seats_for_search = free_seats(search_trip)
    if target_role == "driver":
        trip_query = trip_query.filter(
            (
                func.coalesce(models.Trip.seats, default_seats("driver"))
                - func.coalesce(models.Trip.seats_taken, 0)
            )
            >= seats_for_search
        )
    else:
        accepted_pax_req_exists = (
            db.query(models.TripRequest.id)
            .filter(
                models.TripRequest.requester_trip_id == models.Trip.id,
                models.TripRequest.status == "accepted",
            )
            .exists()
        )
        trip_query = trip_query.filter(
            func.coalesce(models.Trip.seats, default_seats("passenger"))
            <= seats_for_search,
            ~accepted_pax_req_exists,
        )

    # Фильтр по дате: если дата передана — показываем только её (+ legacy записи без даты);
    # иначе исключаем прошедшие дни, чтобы старые поездки не вытесняли свежие из выборки.
    today = get_bishkek_today_str()
    if search_trip.date:
        trip_query = trip_query.filter(
            _or(models.Trip.date == search_trip.date, models.Trip.date.is_(None))
        )
        # Filter the ±30 min window in SQL before LIMIT 500 when both endpoints
        # sit cleanly within the same calendar day (legacy non-HH:MM rows pass through).
        target_min = parse_time_minutes(search_trip.time)
        if target_min is not None:
            low_min = target_min - 30
            high_min = target_min + 30
            if 0 <= low_min and high_min < 1440:
                low_hhmm = f"{low_min // 60:02d}:{low_min % 60:02d}"
                high_hhmm = f"{high_min // 60:02d}:{high_min % 60:02d}"
                trip_query = trip_query.filter(
                    _or(
                        models.Trip.time.between(low_hhmm, high_hhmm),
                        func.length(models.Trip.time) != 5,
                        models.Trip.time.is_(None),
                    )
                )
    else:
        trip_query = trip_query.filter(
            _or(models.Trip.date >= today, models.Trip.date.is_(None))
        )

    potential_trips = (
        trip_query.order_by(
            models.Trip.date.asc().nulls_last(),
            models.Trip.id.desc(),
        )
        .limit(MATCH_CANDIDATE_LIMIT)
        .all()
    )
    # search_o_coords/search_d_coords are already resolved for _route_prefilter.
    labels_to_prefetch: list[str] = []
    for candidate in potential_trips:
        if candidate.origin_lat is None or candidate.origin_lng is None:
            labels_to_prefetch.append(candidate.origin)
        if candidate.dest_lat is None or candidate.dest_lng is None:
            labels_to_prefetch.append(candidate.destination)
    prefetched_coords = prefetch_exact_coords(labels_to_prefetch)
    ranked_matches: list[tuple[int, float, int, models.Trip, str, Optional[float]]] = []
    match_priority = {"exact": 0, "corridor": 1, "text": 2}

    for trip in potential_trips:
        cand_o_coords = resolve_coords(
            trip.origin, trip.origin_lat, trip.origin_lng, prefetched=prefetched_coords
        )
        cand_d_coords = resolve_coords(
            trip.destination, trip.dest_lat, trip.dest_lng, prefetched=prefetched_coords
        )
        match = match_trip_pair(
            search_trip,
            trip,
            searcher_origin_coords=search_o_coords,
            searcher_dest_coords=search_d_coords,
            candidate_origin_coords=cand_o_coords,
            candidate_dest_coords=cand_d_coords,
        )
        if not match.matched or not match.match_type:
            continue

        ranked_matches.append(
            (
                match_priority.get(match.match_type, 2),
                match.detour_km if match.detour_km is not None else 99.0,
                match.time_diff_minutes,
                trip,
                match.match_type,
                match.detour_km,
            )
        )

    ranked_matches.sort(
        key=lambda row: (row[0], row[1], row[2], row[3].date or "9999-99-99", -row[3].id)
    )

    # Поиск доступен посторонним: номер машины раскрываем только после
    # принятия поездки, когда профиль уже доступен через /users/{id}.
    result = []
    for _, _, _, trip, match_type, detour_km in ranked_matches[
        offset : offset + limit
    ]:
        item = schemas.Trip.model_validate(trip)
        item.match_type = match_type
        item.detour_km = detour_km
        trip_o = resolve_coords(
            trip.origin, trip.origin_lat, trip.origin_lng, prefetched=prefetched_coords
        )
        trip_d = resolve_coords(
            trip.destination, trip.dest_lat, trip.dest_lng, prefetched=prefetched_coords
        )
        dist_km, eta_min = estimate_route_metrics(trip_o, trip_d)
        item.distance_km = dist_km
        item.eta_minutes = eta_min
        _mask_public_trip_locations(item, trip)
        result.append(item)
    if response is not None:
        response.headers["X-Has-More"] = (
            "true" if (offset + limit) < len(ranked_matches) else "false"
        )
    if not poll and offset == 0:
        record_funnel_event(
            db,
            "search",
            current_user.id,
            role=role,
            meta=f"results:{len(ranked_matches)}",
            commit=True,
        )
    return result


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
    now_kg = get_bishkek_now()
    today = now_kg.date().isoformat()
    # Keep today's trips visible during a 20-minute grace window after scheduled departure.
    # Clamp at 00:00 so early-morning runs (00:00–00:19) never wrap to 23:xx and hide today's rides.
    feed_grace_minutes = 20
    cutoff_minutes = max(0, now_kg.hour * 60 + now_kg.minute - feed_grace_minutes)
    cutoff_hhmm = f"{cutoff_minutes // 60:02d}:{cutoff_minutes % 60:02d}"

    query = (
        db.query(models.Trip)
        .join(models.Trip.user)
        .options(contains_eager(models.Trip.user).defer(models.User.payment_details))
        .filter(
            models.Trip.role.in_(("driver", "passenger")),
            models.Trip.status.in_(("active", "scheduled")),
            models.Trip.user_id != current_user.id,
            models.User.is_blocked.is_(False),
        )
    )
    if role != "all":
        query = query.filter(models.Trip.role == role)
    if date:
        query = query.filter(_or(models.Trip.date == date, models.Trip.date.is_(None)))
    else:
        query = query.filter(_or(models.Trip.date >= today, models.Trip.date.is_(None)))
    if cutoff_minutes > 0:
        query = query.filter(
            _or(
                models.Trip.date.is_(None),
                models.Trip.date != today,
                models.Trip.time.is_(None),
                func.length(models.Trip.time) != 5,
                models.Trip.time >= cutoff_hhmm,
            )
        )
    accepted_pax_req_exists = (
        db.query(models.TripRequest.id)
        .filter(
            models.TripRequest.requester_trip_id == models.Trip.id,
            models.TripRequest.status == "accepted",
        )
        .exists()
    )
    # Drivers with no free seats and already-booked passengers are excluded from the feed.
    query = query.filter(
        _or(
            models.Trip.role != "driver",
            func.coalesce(models.Trip.seats_taken, 0) < func.coalesce(models.Trip.seats, 3),
        ),
        _or(
            models.Trip.role != "passenger",
            ~accepted_pax_req_exists,
        ),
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
        if cutoff_minutes > 0 and trip.date == today and trip.time and len(trip.time) != 5:
            parsed_min = parse_time_minutes(trip.time)
            if parsed_min is not None and parsed_min < cutoff_minutes:
                continue
        item = schemas.Trip.model_validate(trip)
        _mask_public_trip_locations(item, trip)
        result.append(item)
    return result


@router.post("/{trip_id}/ws-ticket")
def create_trip_ws_ticket(
    trip_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Выдаёт короткоживущий ticket для WebSocket-чата поездки."""
    enforce_user_limit_sync(current_user.id, "trip.ws_ticket", 20, 60)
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
    enforce_user_limit_sync(current_user.id, "trip.detail.read", 120, 60)
    trip = db.query(models.Trip).filter(models.Trip.id == trip_id).first()
    if not trip or not is_trip_participant(db, trip_id, current_user.id):
        raise HTTPException(status_code=404, detail="Trip not found")
    return trip


@router.get("/{trip_id}/messages", response_model=List[schemas.ChatMessage])
def get_trip_messages(
    trip_id: int,
    limit: int = Query(100, ge=1, le=200),
    before_id: Optional[int] = Query(None, ge=1),
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Возвращает историю сообщений поездки с обязательной проверкой прав доступа.

    ``before_id`` is an opaque cursor for older pages; the response stays in
    chronological order so existing clients can keep rendering it unchanged.
    """
    enforce_user_limit_sync(current_user.id, "trip.messages.read", 120, 60)
    if not is_trip_participant(db, trip_id, current_user.id):
        raise HTTPException(status_code=403, detail="Access denied to this trip chat")
    query = (
        db.query(models.ChatMessage)
        .options(joinedload(models.ChatMessage.sender).defer(models.User.payment_details))
        .filter(models.ChatMessage.trip_id == trip_id)
    )
    if before_id is not None:
        query = query.filter(models.ChatMessage.id < before_id)
    messages = (
        query.order_by(models.ChatMessage.id.desc()).limit(limit).all()
    )
    return list(reversed(messages))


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
    return seconds_until <= 1800 and (seconds_until >= -7200 or trip.status == "in_progress")


_schedule_next_recurring_trip = schedule_next_recurring_trip


def _update_trip_status_sync(
    db: Session,
    trip_id: int,
    status_update: schemas.TripStatusUpdate,
    actor_user: models.User,
) -> tuple[dict, list[tuple[int, str]], list[tuple[int, str]]]:
    """Run synchronous DB locking and trip status transitions on a worker thread."""
    # User row first: passenger cancellation can update late_cancellations, so
    # it must not hold a trip while waiting for the account-deletion user lock.
    actor_user = lock_current_user(db, actor_user)
    if not actor_user:
        raise HTTPException(status_code=401, detail="Session has been revoked")
    # Сохраняем порядок блокировок (user -> driver_trip -> passenger_trip -> trip_requests):
    # если владелец меняет статус собственной пассажирской поездки, сначала лочим связанную поездку водителя.
    trip_hint = db.query(models.Trip.id, models.Trip.role, models.Trip.user_id).filter(
        models.Trip.id == trip_id
    ).first()
    if not trip_hint:
        raise HTTPException(status_code=404, detail="Trip not found")

    if trip_hint.role == "passenger" and trip_hint.user_id == actor_user.id:
        own_reqs = (
            db.query(models.TripRequest)
            .filter(
                models.TripRequest.requester_trip_id == trip_id,
                models.TripRequest.requester_id == actor_user.id,
                models.TripRequest.status.in_(("pending", "accepted")),
            )
            .all()
        )
        locked_pair = lock_trip_rows(
            db,
            driver_ids=[r.trip_id for r in own_reqs if r.trip_id],
            passenger_ids=[trip_id],
        )
        trip = locked_pair.get(trip_id)
    else:
        locked_pair = {}
        trip = (
            db.query(models.Trip)
            .filter(models.Trip.id == trip_id)
            .with_for_update()
            .populate_existing()
            .first()
        )
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")

    old_status = trip.status
    new_status = status_update.status
    if old_status in ("completed", "cancelled", "passenger_cancelled"):
        raise HTTPException(status_code=409, detail="Completed or cancelled trips cannot be changed")
    today = get_bishkek_today_str()

    # Пассажир меняет статус собственной пассажирской заявки/поездки (trip_id == requester_trip_id).
    if trip.role == "passenger" and trip.user_id == actor_user.id:
        if new_status not in ("cancelled", "passenger_cancelled", "completed"):
            raise HTTPException(
                status_code=400,
                detail="Пассажир может только отменить или завершить свою поездку",
            )
        if (
            new_status == "completed"
            and trip.status == "scheduled"
            and trip.date
            and trip.date > today
        ):
            raise HTTPException(
                status_code=409,
                detail="Нельзя завершить запланированную поездку до её даты",
            )

        accepted_own = (
            db.query(models.TripRequest)
            .filter(
                models.TripRequest.requester_trip_id == trip_id,
                models.TripRequest.requester_id == actor_user.id,
                models.TripRequest.status == "accepted",
            )
            .with_for_update()
            .populate_existing()
            .first()
        )
        pending_own = (
            db.query(models.TripRequest)
            .filter(
                models.TripRequest.requester_trip_id == trip_id,
                models.TripRequest.requester_id == actor_user.id,
                models.TripRequest.status == "pending",
            )
            .with_for_update()
            .populate_existing()
            .all()
        )

        driver_notif: Optional[tuple[int, int]] = None
        late_cancel_pax = False
        cleared_driver_trip_id: Optional[int] = None

        if new_status in ("cancelled", "passenger_cancelled"):
            for p_req in pending_own:
                p_req.status = "cancelled"
            if accepted_own:
                driver_trip = locked_pair.get(accepted_own.trip_id)
                accepted_own.status = "cancelled"
                if driver_trip:
                    cleared_driver_trip_id = driver_trip.id
                    seats_to_release = booking_seats_count(db, trip_id, locked_pair)
                    release_driver_seats(db, driver_trip.id, seats_to_release)
                    db.expire(driver_trip)
                    db.refresh(driver_trip)
                    if driver_trip.status == "matched" and (driver_trip.seats_taken or 0) < (driver_trip.seats or 3):
                        driver_trip.status = (
                            "scheduled" if (driver_trip.date and driver_trip.date > today) else "active"
                        )
                    late_cancel_pax = _is_late_cancellation(driver_trip, has_accepted=True)
                    if late_cancel_pax:
                        actor_user.late_cancellations = (actor_user.late_cancellations or 0) + 1
                    if driver_trip.user_id:
                        driver_notif = (driver_trip.user_id, driver_trip.id)
            trip.status = "cancelled"
        else:
            if accepted_own:
                driver_trip = locked_pair.get(accepted_own.trip_id)
                if driver_trip and driver_trip.status not in ("in_progress", "completed"):
                    raise HTTPException(
                        status_code=409,
                        detail="Поездка ещё не началась: завершить можно после старта или отмените бронь",
                    )
                accepted_own.status = "completed"
                cleared_driver_trip_id = accepted_own.trip_id
            trip.status = "completed"

        db.add(models.AuditLog(
            actor_id=actor_user.id,
            action="trip.passenger_status_changed",
            entity_type="trip",
            entity_id=trip_id,
            details=json.dumps({"from": old_status, "to": trip.status, "late_cancellation": late_cancel_pax}),
        ))
        db.commit()
        clear_trip_locations(trip_id)
        if cleared_driver_trip_id:
            # Cancellation and completion both end sharing for this passenger.
            clear_live_location(cleared_driver_trip_id, actor_user.id)
        driver_notifications: list[tuple[int, str]] = []
        if driver_notif:
            driver_notifications.append((
                driver_notif[0],
                json.dumps({
                    "event": "passenger_cancelled",
                    "trip_id": driver_notif[1],
                    "passenger_name": actor_user.name,
                }),
            ))
        return (
            {
                "id": trip_id,
                "status": trip.status,
                "late_cancellation": late_cancel_pax,
                "late_cancellations": actor_user.late_cancellations or 0,
            },
            driver_notifications,
            [],
        )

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
        elif p_trip.status in ("active", "matched", "scheduled", "in_progress"):
            p_trip.status = "scheduled" if (p_trip.date and p_trip.date > today) else "active"

    # --- Пассажир отменяет участие ---
    if (new_status in ("passenger_cancelled", "cancelled")) and trip.user_id != actor_user.id:
        req_hint = db.query(models.TripRequest).filter(
            models.TripRequest.trip_id == trip_id,
            models.TripRequest.requester_id == actor_user.id,
            models.TripRequest.status == "accepted",
        ).first()
        if not req_hint:
            raise HTTPException(status_code=403, detail="Вы не участник этой поездки")
        lock_trip_rows(db, passenger_ids=[req_hint.requester_trip_id])
        req = (
            db.query(models.TripRequest)
            .filter(
                models.TripRequest.trip_id == trip_id,
                models.TripRequest.requester_id == actor_user.id,
                models.TripRequest.status == "accepted",
            )
            .with_for_update()
            .populate_existing()
            .first()
        )
        if not req:
            raise HTTPException(status_code=403, detail="Вы не участник этой поездки")

        # Условный переход не даёт двум отменам одной заявки списать место дважды.
        claimed = (
            db.query(models.TripRequest)
            .filter(
                models.TripRequest.id == req.id,
                models.TripRequest.status == "accepted",
            )
            .update({models.TripRequest.status: "cancelled"}, synchronize_session=False)
        )
        if claimed != 1:
            db.rollback()
            raise HTTPException(status_code=403, detail="Вы не участник этой поездки")
        db.expire(req)

        # Атомарный decrement: параллельная отмена не потеряет списание.
        seats_to_release = booking_seats_count(db, req.requester_trip_id)
        release_driver_seats(db, trip_id, seats_to_release)
        db.expire(trip)
        db.refresh(trip)
        # Если поездка была "matched", но теперь есть свободные места — возвращаем в active / scheduled
        if trip.status == "matched" and (trip.seats_taken or 0) < (trip.seats or 3):
            trip.status = "scheduled" if (trip.date and trip.date > today) else "active"

        _update_passenger_trip(req.requester_trip_id, actor_user.id, completed=False)
        late_cancel = _is_late_cancellation(trip, has_accepted=True)
        if late_cancel:
            actor_user.late_cancellations = (actor_user.late_cancellations or 0) + 1
        db.add(models.AuditLog(
            actor_id=actor_user.id,
            action="trip.passenger_cancelled",
            entity_type="trip",
            entity_id=trip_id,
            details=json.dumps({"from": old_status, "request_id": req.id, "late_cancellation": late_cancel}),
        ))
        db.commit()
        clear_live_location(trip_id, actor_user.id)

        return (
            {
                "id": trip_id,
                "status": "passenger_cancelled",
                "late_cancellation": late_cancel,
                "late_cancellations": actor_user.late_cancellations or 0,
            },
            [(
                trip.user_id,
                json.dumps({
                    "event": "passenger_cancelled",
                    "trip_id": trip_id,
                    "passenger_name": actor_user.name,
                }),
            )],
            [],
        )

    # Пассажир завершает поездку со своей стороны (после отправки отзыва)
    if new_status == "completed" and trip.user_id != actor_user.id:
        if trip.status not in ("in_progress", "completed"):
            raise HTTPException(
                status_code=409,
                detail="Поездка ещё не началась: завершить можно после старта или отмените бронь",
            )
        req_hint = db.query(models.TripRequest).filter(
            models.TripRequest.trip_id == trip_id,
            models.TripRequest.requester_id == actor_user.id,
            models.TripRequest.status == "accepted",
        ).first()
        if not req_hint:
            raise HTTPException(status_code=403, detail="Вы не участник этой поездки")
        lock_trip_rows(db, passenger_ids=[req_hint.requester_trip_id])
        req = (
            db.query(models.TripRequest)
            .filter(
                models.TripRequest.trip_id == trip_id,
                models.TripRequest.requester_id == actor_user.id,
                models.TripRequest.status == "accepted",
            )
            .with_for_update()
            .populate_existing()
            .first()
        )
        if not req:
            raise HTTPException(status_code=403, detail="Вы не участник этой поездки")

        claimed = (
            db.query(models.TripRequest)
            .filter(
                models.TripRequest.id == req.id,
                models.TripRequest.status == "accepted",
            )
            .update({models.TripRequest.status: "completed"}, synchronize_session=False)
        )
        if claimed != 1:
            db.rollback()
            raise HTTPException(status_code=403, detail="Вы не участник этой поездки")
        db.expire(req)
        _update_passenger_trip(req.requester_trip_id, actor_user.id, completed=True)
        db.add(models.AuditLog(
            actor_id=actor_user.id,
            action="trip.passenger_completed",
            entity_type="trip",
            entity_id=trip_id,
            details=json.dumps({"from": old_status, "request_id": req.id}),
        ))
        db.commit()
        # A passenger who finished the trip stops sharing location immediately.
        clear_live_location(trip_id, actor_user.id)
        return {"id": trip_id, "status": "passenger_completed"}, [], []

    # --- Водитель управляет статусом ---
    if trip.user_id != actor_user.id:
        raise HTTPException(status_code=403, detail="Only the driver can change trip status")
    if new_status == "passenger_cancelled":
        raise HTTPException(status_code=400, detail="passenger_cancelled is only for passengers")
    if (
        new_status in ("in_progress", "completed")
        and trip.date
        and trip.date > today
    ):
        raise HTTPException(
            status_code=409,
            detail="Нельзя начать или завершить поездку до её даты",
        )
    if old_status == "in_progress" and new_status in ("active", "scheduled", "matched"):
        raise HTTPException(
            status_code=409,
            detail="Нельзя вернуть начатую поездку в поиск",
        )
    if (
        trip.role == "driver"
        and old_status == "matched"
        and new_status in ("active", "scheduled")
        and int(trip.seats_taken or 0) >= int(trip.seats or 1)
    ):
        raise HTTPException(
            status_code=409,
            detail="Все места заняты — нельзя открыть поездку в поиске",
        )
    if (
        trip.role == "driver"
        and old_status in ("active", "scheduled")
        and new_status == "matched"
        and int(trip.seats_taken or 0) <= 0
    ):
        raise HTTPException(
            status_code=409,
            detail="Нельзя отметить поездку заполненной без пассажиров",
        )
    if new_status == "active" and trip.date and trip.date > today:
        raise HTTPException(
            status_code=409,
            detail="Поездка на будущую дату должна оставаться запланированной",
        )

    trip.status = new_status
    notifications: list[tuple[int, str]] = []
    next_recurring: Optional[models.Trip] = None
    late_cancel = False

    if new_status == "in_progress":
        record_funnel_event(db, "trip_started", actor_user.id, role="driver")

    elif new_status == "completed":
        accepted = db.query(models.TripRequest).filter(
            models.TripRequest.trip_id == trip_id,
            models.TripRequest.status == "accepted",
        ).all()
        lock_trip_rows(
            db,
            passenger_ids=[r.requester_trip_id for r in accepted],
        )
        accepted = (
            db.query(models.TripRequest)
            .filter(
                models.TripRequest.trip_id == trip_id,
                models.TripRequest.status == "accepted",
            )
            .order_by(models.TripRequest.id)
            .with_for_update()
            .populate_existing()
            .all()
        )
        pending = (
            db.query(models.TripRequest)
            .filter(
                models.TripRequest.trip_id == trip_id,
                models.TripRequest.status == "pending",
            )
            .order_by(models.TripRequest.id)
            .with_for_update()
            .populate_existing()
            .all()
        )
        for r in pending:
            r.status = "declined"
            if r.requester_id:
                notifications.append((
                    r.requester_id,
                    json.dumps({
                        "id": r.id,
                        "event": "request_declined",
                        "status": "declined",
                        "trip_id": trip_id,
                        "requester_id": r.requester_id,
                        "driver_id": actor_user.id,
                        "driver_name": actor_user.name,
                    }),
                ))
        event_data = json.dumps({"event": "trip_completed", "trip_id": trip_id})
        for r in accepted:
            r.status = "completed"
            _update_passenger_trip(r.requester_trip_id, r.requester_id, completed=True)
            if r.requester_id:
                notifications.append((r.requester_id, event_data))
        record_funnel_event(db, "trip_completed", actor_user.id, role="driver")
        next_recurring = _schedule_next_recurring_trip(db, trip, today)

    elif new_status == "cancelled":
        accepted = db.query(models.TripRequest).filter(
            models.TripRequest.trip_id == trip_id,
            models.TripRequest.status == "accepted",
        ).all()
        lock_trip_rows(
            db,
            passenger_ids=[r.requester_trip_id for r in accepted],
        )
        accepted = (
            db.query(models.TripRequest)
            .filter(
                models.TripRequest.trip_id == trip_id,
                models.TripRequest.status == "accepted",
            )
            .order_by(models.TripRequest.id)
            .with_for_update()
            .populate_existing()
            .all()
        )
        # A cancelled trip must not leave pending requests in the driver's
        # queue (the DELETE flow already closes them).
        pending = (
            db.query(models.TripRequest)
            .filter(
                models.TripRequest.trip_id == trip_id,
                models.TripRequest.status == "pending",
            )
            .order_by(models.TripRequest.id)
            .with_for_update()
            .populate_existing()
            .all()
        )
        for r in pending:
            r.status = "cancelled"
            if r.requester_id:
                notifications.append((
                    r.requester_id,
                    json.dumps({
                        "id": r.id,
                        "event": "trip_cancelled",
                        "status": "cancelled",
                        "trip_id": trip_id,
                        "driver_name": actor_user.name,
                    }),
                ))
        late_cancel = _is_late_cancellation(trip, has_accepted=bool(accepted))
        if late_cancel:
            actor_user.late_cancellations = (actor_user.late_cancellations or 0) + 1
        event_data = json.dumps({
            "event": "trip_cancelled",
            "trip_id": trip_id,
            "driver_name": actor_user.name,
        })
        for r in accepted:
            r.status = "cancelled"
            _update_passenger_trip(r.requester_trip_id, r.requester_id, completed=False)
            if r.requester_id:
                notifications.append((r.requester_id, event_data))
        trip.seats_taken = 0
        if trip.role == "driver" and (trip.date or today) == today:
            actor_user.trips_today = count_driver_trips_for_date(db, actor_user.id, today)
            actor_user.last_trip_date = today

    db.add(models.AuditLog(
        actor_id=actor_user.id,
        action="trip.status_changed",
        entity_type="trip",
        entity_id=trip_id,
        details=json.dumps({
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

    resp_body: dict = {"id": trip_id, "status": new_status}
    if new_status == "cancelled":
        resp_body["late_cancellation"] = late_cancel
        resp_body["late_cancellations"] = actor_user.late_cancellations or 0
    if next_recurring is not None:
        resp_body["next_scheduled_trip"] = {
            "id": next_recurring.id,
            "date": next_recurring.date,
        }
    return resp_body, [], notifications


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
    user_ref = snapshot_user_ref(current_user)
    db_bind = db.get_bind()
    await asyncio.to_thread(db.close)
    await enforce_user_limit(user_ref.id, "trip.status", 60, 60)

    def _run_status_in_thread():
        session_ctx = Session(bind=db_bind) if db_bind is not None else SessionLocal()
        with session_ctx as thread_db:
            return _update_trip_status_sync(thread_db, trip_id, status_update, user_ref)

    resp_body, driver_notifications, requester_notifications = await asyncio.to_thread(
        _run_status_in_thread
    )
    for driver_id, payload in driver_notifications:
        await publish_driver_event(driver_id, payload)
        try:
            evt = json.loads(payload)
            if evt.get("event") == "passenger_cancelled":
                schedule_push_to_user(
                    driver_id,
                    title="Пассажир отменил поездку",
                    message=f"{evt.get('passenger_name') or 'Попутчик'} отменил бронь",
                    url=f"/trips/{trip_id}",
                )
        except Exception:
            pass
    for user_id, payload in requester_notifications:
        await publish_requester_event(user_id, payload)
        try:
            evt = json.loads(payload)
            evt_name = evt.get("event")
            if evt_name == "trip_cancelled":
                schedule_push_to_user(
                    user_id,
                    title="Поездка отменена",
                    message=f"Водитель {evt.get('driver_name') or ''} отменил поездку".strip(),
                    url="/scheduled",
                )
            elif evt_name == "trip_completed":
                schedule_push_to_user(
                    user_id,
                    title="Поездка завершена",
                    message="Оставьте отзыв о попутчике в разделе «Мои»",
                    url="/scheduled",
                )
            elif evt_name == "request_declined":
                schedule_push_to_user(
                    user_id,
                    title="Заявка закрыта",
                    message="Поездка уже завершена или отменена",
                    url="/matches",
                )
        except Exception:
            pass
    return resp_body


_HARD_DELETE_DETAIL = (
    "Active, in-progress, completed, and scheduled trips with accepted "
    "passengers cannot be deleted; cancel them through the status endpoint"
)


def _hard_delete_forbidden(
    trip: models.Trip,
    has_accepted_passengers: bool = False,
) -> bool:
    """Active rides and history must be cancelled, not physically deleted."""
    if trip.status in ("in_progress", "completed"):
        return True
    if trip.role != "driver":
        return False
    if trip.status in ("active", "matched"):
        return True
    return trip.status == "scheduled" and has_accepted_passengers


def _cancel_trip_sync(
    db: Session,
    trip_id: int,
    actor_user: models.User,
) -> tuple[dict, list[tuple[int, str]], list[tuple[int, str]]]:
    """Run synchronous trip soft-deletion and linked booking release on a worker thread."""
    # User locks come first in the shared order.  Holding the owner row while
    # collecting request IDs prevents a request/accept from being committed
    # after this deletion's snapshot; the trip lock then protects its rows.
    actor_user = lock_current_user(db, actor_user)
    if not actor_user:
        raise HTTPException(status_code=401, detail="Session has been revoked")

    trip = (
        db.query(models.Trip)
        .filter(
            models.Trip.id == trip_id,
            models.Trip.user_id == actor_user.id,
        )
        .populate_existing()
        .first()
    )
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found or access denied")
    if _hard_delete_forbidden(trip):
        raise HTTPException(status_code=409, detail=_HARD_DELETE_DETAIL)

    today = get_bishkek_today_str()
    driver_notifications: list[tuple[int, str]] = []
    passenger_notifications: list[tuple[int, str]] = []

    # Same global order as accept/complete: driver trips, passenger trip,
    # then requests.  Gather ids without locks, then lock them in order.
    if trip.role == "driver":
        driver_ids = [trip.id]
        accepted_hint = db.query(models.TripRequest).filter(
            models.TripRequest.trip_id == trip_id,
            models.TripRequest.status == "accepted",
        ).all()
        passenger_ids = [r.requester_trip_id for r in accepted_hint]
    else:
        own_hint = db.query(models.TripRequest).filter(
            models.TripRequest.requester_trip_id == trip_id,
            models.TripRequest.requester_id == actor_user.id,
            models.TripRequest.status.in_(("pending", "accepted")),
        ).all()
        driver_ids = [r.trip_id for r in own_hint]
        passenger_ids = [trip.id]

    locked_trips = lock_trip_rows(
        db,
        driver_ids=driver_ids,
        passenger_ids=passenger_ids,
    )
    trip = locked_trips.get(trip_id, trip)
    # Re-check after the row lock: status or accepted requests may have changed
    # while we waited. A scheduled ride with committed passengers must keep its
    # booking history and go through the cancellation endpoint instead.
    has_accepted_passengers = False
    if trip.role == "driver" and trip.status == "scheduled":
        has_accepted_passengers = db.query(models.TripRequest.id).filter_by(
            trip_id=trip_id,
            status="accepted",
        ).first() is not None
    if _hard_delete_forbidden(trip, has_accepted_passengers):
        raise HTTPException(status_code=409, detail=_HARD_DELETE_DETAIL)

    old_status = trip.status

    # 1. Пользователь удаляет свою поисковую поездку как пассажир.
    #    Нужно освободить места в поездках водителей, которые уже приняли его.
    own_requests = (
        db.query(models.TripRequest)
        .filter(
            models.TripRequest.requester_trip_id == trip_id,
            models.TripRequest.requester_id == actor_user.id,
            models.TripRequest.status == "accepted",
        )
        .order_by(models.TripRequest.id)
        .with_for_update()
        .populate_existing()
        .all()
    )
    for r in own_requests:
        driver_trip = locked_trips.get(r.trip_id)
        if driver_trip and driver_trip.status == "in_progress":
            raise HTTPException(status_code=409, detail=_HARD_DELETE_DETAIL)
    late_cancel = False
    for r in own_requests:
        driver_trip = locked_trips.get(r.trip_id)
        if driver_trip:
            if _is_late_cancellation(driver_trip, has_accepted=True):
                late_cancel = True
            seats_to_release = booking_seats_count(db, r.requester_trip_id, locked_trips)
            release_driver_seats(db, driver_trip.id, seats_to_release)
            db.expire(driver_trip)
            db.refresh(driver_trip)
            if driver_trip.status == "matched" and (driver_trip.seats_taken or 0) < (driver_trip.seats or 3):
                driver_trip.status = "scheduled" if (driver_trip.date and driver_trip.date > today) else "active"
            if driver_trip.user_id:
                driver_notifications.append((
                    driver_trip.user_id,
                    json.dumps({
                        "event": "passenger_cancelled",
                        "trip_id": driver_trip.id,
                        "passenger_name": actor_user.name,
                    }),
                ))

    # 2. Пользователь удаляет свою поездку как водитель — уведомляем пассажиров.
    accepted = (
        db.query(models.TripRequest)
        .filter(
            models.TripRequest.trip_id == trip_id,
            models.TripRequest.status == "accepted",
        )
        .order_by(models.TripRequest.id)
        .with_for_update()
        .populate_existing()
        .all()
    )
    if accepted and _is_late_cancellation(trip, has_accepted=True):
        late_cancel = True
    if late_cancel:
        actor_user.late_cancellations = (actor_user.late_cancellations or 0) + 1
    for r in accepted:
        if r.requester_trip_id:
            p_trip = locked_trips.get(r.requester_trip_id)
            if p_trip and p_trip.status in ("active", "matched", "scheduled", "in_progress"):
                p_trip.status = "scheduled" if (p_trip.date and p_trip.date > today) else "active"
        if r.requester_id:
            passenger_notifications.append((
                r.requester_id,
                json.dumps({
                    "event": "trip_cancelled",
                    "trip_id": trip_id,
                    "driver_name": actor_user.name,
                }),
            ))

    db.add(models.AuditLog(
        actor_id=actor_user.id,
        action="trip.deleted",
        entity_type="trip",
        entity_id=trip_id,
        details=json.dumps({
            "from": old_status,
            "role": trip.role,
            "mode": "soft",
        }),
    ))

    # Keep the trip, chat and request history for moderation and support.
    # Only open requests are closed; accepted ones were released above.
    related_requests = (
        db.query(models.TripRequest)
        .filter(
            (
                (models.TripRequest.trip_id == trip_id)
                | (models.TripRequest.requester_trip_id == trip_id)
            ),
            models.TripRequest.status.in_(("pending", "accepted")),
        )
        .order_by(models.TripRequest.id)
        .with_for_update()
        .populate_existing()
        .all()
    )
    for request_row in related_requests:
        if request_row.status == "pending" and request_row.trip_id == trip_id and request_row.requester_id:
            passenger_notifications.append((
                request_row.requester_id,
                json.dumps({
                    "id": request_row.id,
                    "event": "trip_cancelled",
                    "status": "cancelled",
                    "trip_id": trip_id,
                    "driver_name": actor_user.name,
                }),
            ))
        request_row.status = "cancelled"
    trip.status = "cancelled"
    trip.seats_taken = 0
    if trip.role == "driver" and (trip.date or today) == today:
        actor_user.trips_today = count_driver_trips_for_date(db, actor_user.id, today)
        actor_user.last_trip_date = today
    db.commit()
    clear_trip_locations(trip_id)
    for r in own_requests:
        if r.trip_id:
            clear_live_location(r.trip_id, actor_user.id)

    resp_body = {
        "id": trip_id,
        "deleted": True,
        "soft_deleted": True,
        "late_cancellation": late_cancel,
        "late_cancellations": actor_user.late_cancellations or 0,
    }
    return resp_body, driver_notifications, passenger_notifications


@router.delete("/{trip_id}")
async def cancel_trip(
    trip_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Отмена/удаление своей поездки с синхронизацией связанных заявок."""
    user_ref = snapshot_user_ref(current_user)
    db_bind = db.get_bind()
    await asyncio.to_thread(db.close)
    await enforce_user_limit(user_ref.id, "trip.cancel", 10, 60)

    def _run_cancel_in_thread():
        session_ctx = Session(bind=db_bind) if db_bind is not None else SessionLocal()
        with session_ctx as thread_db:
            return _cancel_trip_sync(thread_db, trip_id, user_ref)

    resp_body, driver_notifications, passenger_notifications = await asyncio.to_thread(
        _run_cancel_in_thread
    )

    for user_id, payload in driver_notifications:
        await publish_driver_event(user_id, payload)
    for user_id, payload in passenger_notifications:
        await publish_requester_event(user_id, payload)

    return resp_body


def _verify_panic_trip_sync(
    db: Session,
    trip_id: int,
    user_id: int,
) -> dict[str, str]:
    trip = db.query(models.Trip).filter(models.Trip.id == trip_id).first()
    if not trip or not is_trip_participant(db, trip_id, user_id):
        raise HTTPException(status_code=403, detail="Только участник поездки может отправить сигнал тревоги")

    # Determine actor role and matched driver/vehicle context for support responders.
    is_owner = int(trip.user_id) == int(user_id)
    driver_user: models.User | None = None
    if trip.role == "driver":
        actor_role = "driver" if is_owner else "passenger"
        driver_user = db.get(models.User, trip.user_id)
    else:
        accepted = (
            db.query(models.TripRequest)
            .filter(
                models.TripRequest.requester_trip_id == trip.id,
                models.TripRequest.status.in_(("accepted", "completed")),
            )
            .first()
        )
        if accepted and accepted.driver_id:
            driver_user = db.get(models.User, accepted.driver_id)
            actor_role = "driver" if int(accepted.driver_id) == int(user_id) else "passenger"
        else:
            actor_role = "passenger"

    return {
        "origin": trip.origin or "",
        "destination": trip.destination or "",
        "time": trip.time or "",
        "actor_role": actor_role,
        "driver_name": (driver_user.name or "") if driver_user else "",
        "car_model": (driver_user.car_model or "") if driver_user else "",
        "car_color": (driver_user.car_color or "") if driver_user else "",
        "car_plate": (driver_user.car_plate or "") if driver_user else "",
    }


def _record_panic_audit_sync(db: Session, trip_id: int, user_id: int, actor_role: str) -> None:
    db.add(models.AuditLog(
        actor_id=user_id,
        action="trip.panic",
        entity_type="trip",
        entity_id=trip_id,
        details=json.dumps({"actor_role": actor_role}),
    ))
    db.commit()


@router.post("/{trip_id}/panic")
async def send_panic_alert(
    trip_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Участник нажал тревожную кнопку — отправляем уведомление в Telegram поддержки.
    TELEGRAM_ADMIN_CHAT_ID должен быть задан в env (chat_id группы или личного чата поддержки).
    """
    user_id = current_user.id
    user_name = current_user.name or "Пользователь"
    user_phone = current_user.phone or ""
    db_bind = db.get_bind()
    await asyncio.to_thread(db.close)
    await enforce_user_limit(user_id, "trip.panic", 5, 60)

    def _verify_in_thread():
        session_ctx = Session(bind=db_bind) if db_bind is not None else SessionLocal()
        with session_ctx as thread_db:
            return _verify_panic_trip_sync(thread_db, trip_id, user_id)

    ctx = await asyncio.to_thread(_verify_in_thread)

    admin_chat_id = os.environ.get("TELEGRAM_ADMIN_CHAT_ID")
    bot_token = os.environ.get("TELEGRAM_BOT_TOKEN")

    if not bot_token:
        return {"sent": False, "reason": "bot_token_missing"}

    if not admin_chat_id:
        logger.error("[Panic] TELEGRAM_ADMIN_CHAT_ID is missing; panic alert cannot reach support (trip=%s)", trip_id)
        return {"sent": False, "reason": "admin_chat_missing"}

    cooldown_key = f"trip:panic:cooldown:{trip_id}:{user_id}"
    # Per-user cooldown so one participant cannot silence another's SOS on the same trip.
    if not await get_rate_limiter().hit(cooldown_key, 1, 30):
        raise HTTPException(status_code=429, detail="Сигнал тревоги уже отправлен. Пожалуйста, подождите.")

    def _audit_in_thread():
        session_ctx = Session(bind=db_bind) if db_bind is not None else SessionLocal()
        with session_ctx as thread_db:
            _record_panic_audit_sync(thread_db, trip_id, user_id, ctx["actor_role"])

    await asyncio.to_thread(_audit_in_thread)

    trip_live_locations = await asyncio.to_thread(get_live_locations, trip_id)
    live_loc = next(
        (
            loc
            for loc in trip_live_locations
            if int(loc.get("user_id") or 0) == int(user_id)
            and loc.get("lat") is not None
            and loc.get("lng") is not None
        ),
        None,
    )

    is_driver_actor = ctx["actor_role"] == "driver"
    role_title = "ВОДИТЕЛЬ" if is_driver_actor else "ПАССАЖИР"
    safe_name = html.escape(user_name)
    safe_phone = html.escape(user_phone)
    safe_origin = html.escape(ctx["origin"])
    safe_dest = html.escape(ctx["destination"])
    safe_time = html.escape(ctx["time"])

    msg_parts = [
        f"🚨 <b>ТРЕВОГА — {role_title} В ОПАСНОСТИ!</b>",
        "",
        f"👤 <b>{safe_name}</b> ({role_title.lower()})",
        f"📱 <code>{safe_phone}</code>",
        f"🚗 Поездка #<b>{trip_id}</b>",
        f"📍 {safe_origin} → {safe_dest}",
        f"🕐 {safe_time}",
    ]
    if ctx["car_model"] or ctx["car_plate"] or (not is_driver_actor and ctx["driver_name"]):
        car_bits = [bit for bit in (ctx["car_model"], ctx["car_color"], ctx["car_plate"]) if bit]
        driver_line = []
        if not is_driver_actor and ctx["driver_name"]:
            driver_line.append(html.escape(ctx["driver_name"]))
        if car_bits:
            driver_line.append(html.escape(" · ".join(car_bits)))
        if driver_line:
            msg_parts.append(f"🚘 {' — '.join(driver_line)}")
    if live_loc is not None:
        lat = float(live_loc["lat"])
        lng = float(live_loc["lng"])
        msg_parts.append(
            f'🌐 GPS: <a href="https://maps.google.com/?q={lat:.6f},{lng:.6f}">{lat:.5f}, {lng:.5f}</a>'
        )
    msg_parts.extend([
        "",
        "⚠️ Срочно свяжитесь с участником поездки!",
    ])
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
        if resp.status_code != 200:
            await get_rate_limiter().release(cooldown_key)
            return {"sent": False, "reason": "delivery_failed"}
        try:
            body = resp.json()
        except ValueError:
            await get_rate_limiter().release(cooldown_key)
            return {"sent": False, "reason": "delivery_failed"}
        if not (isinstance(body, dict) and body.get("ok") is True):
            await get_rate_limiter().release(cooldown_key)
            return {"sent": False, "reason": "delivery_failed"}
        return {"sent": True}
    except Exception as e:
        # Never return transport text to the client: it can include the Telegram
        # URL and therefore the bot token.
        await get_rate_limiter().release(cooldown_key)
        logger.warning("[Panic] Telegram delivery failed: %s", type(e).__name__)
        return {"sent": False, "reason": "delivery_failed"}

@router.get("/{trip_id}/passengers")
def get_trip_passengers(trip_id: int, current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Список принятых пассажиров для поездки водителя"""
    enforce_user_limit_sync(current_user.id, "trip.passengers.read", 120, 60)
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
            u.id: u
            for u in db.query(models.User)
            .options(defer(models.User.payment_details))
            .filter(models.User.id.in_(requester_ids))
            .all()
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
    """Платёжные реквизиты водителя — только принятому пассажиру его поездки.

    Пассажирские поездки реквизитов не отдают: иначе принявший водитель мог
    получить телефон и платёжные данные пассажира.
    """
    enforce_user_limit_sync(current_user.id, "trip.payment.read", 60, 60)
    trip = db.query(models.Trip).filter(models.Trip.id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    if trip.role != "driver":
        raise HTTPException(status_code=403, detail="Access denied to payment details")

    accepted = (
        db.query(models.TripRequest.id)
        .filter(
            models.TripRequest.trip_id == trip_id,
            models.TripRequest.requester_id == current_user.id,
            models.TripRequest.driver_id == trip.user_id,
            models.TripRequest.status.in_(("accepted", "completed")),
        )
        .first()
    )
    if not accepted:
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
        "payment_bank": owner.payment_bank,
        "payment_details": owner.payment_details,
    }


def _persist_rest_trip_message_sync(
    db: Session,
    trip_id: int,
    actor_user: models.User,
    text: str,
    timestamp: str,
) -> tuple[models.ChatMessage, list[int]]:
    actor = lock_current_user(db, actor_user)
    if not actor or getattr(actor, "is_blocked", False):
        raise HTTPException(status_code=401, detail="Session has been revoked")
    if not is_trip_participant(db, trip_id, actor.id):
        raise HTTPException(status_code=403, detail="Access denied to this trip chat")
    new_msg = models.ChatMessage(
        trip_id=trip_id,
        sender_id=actor.id,
        text=text,
        timestamp=timestamp,
    )
    db.add(new_msg)
    db.flush()
    new_msg_id = new_msg.id
    recipient_ids = list_trip_participant_ids(db, trip_id, exclude_user_id=actor.id)
    db.commit()
    loaded = (
        db.query(models.ChatMessage)
        .options(joinedload(models.ChatMessage.sender).defer(models.User.payment_details))
        .filter(models.ChatMessage.id == new_msg_id)
        .first()
    )
    return loaded, recipient_ids


@router.post("/{trip_id}/messages", response_model=schemas.ChatMessage)
async def send_trip_message(
    trip_id: int,
    message: schemas.ChatMessageInput,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Отправка сообщения через REST с теми же правами, что и WebSocket."""
    user_ref = snapshot_user_ref(current_user)
    db_bind = db.get_bind()
    await asyncio.to_thread(db.close)
    await enforce_user_limit(user_ref.id, "trip.message", 30, 60)

    text = message.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Message cannot be empty")

    timestamp = get_bishkek_now().strftime("%I:%M %p")

    def _persist_in_thread():
        session_ctx = Session(bind=db_bind) if db_bind is not None else SessionLocal()
        with session_ctx as thread_db:
            return _persist_rest_trip_message_sync(thread_db, trip_id, user_ref, text, timestamp)

    new_msg, recipient_ids = await asyncio.to_thread(_persist_in_thread)
    sender_name = (
        new_msg.sender.name if new_msg.sender and new_msg.sender.name else "Пользователь"
    )

    await publish_chat_message(trip_id, json.dumps({
        "id": new_msg.id,
        "text": text,
        "sender_id": new_msg.sender_id,
        "sender_name": sender_name,
        "timestamp": timestamp,
        "trip_id": trip_id,
    }))
    preview = text if len(text) <= 80 else f"{text[:77]}..."
    for recipient_id in recipient_ids:
        schedule_push_to_user(
            recipient_id,
            title=f"Сообщение от {sender_name}",
            message=preview,
            url=f"/trips/{trip_id}",
        )

    return new_msg
