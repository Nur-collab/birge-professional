"""Pre-request trip inquiries, ephemeral live locations, and pickup-plan routes."""
import asyncio
import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session, defer, joinedload

import models
import schemas
from database import SessionLocal, get_db
from dependencies import get_current_user, snapshot_user_ref
from geo import get_route_preview, prefetch_exact_coords, resolve_coords
from live_locations import clear_live_location, get_live_locations, set_live_location
from pickup_planner import build_pickup_plan
from push_service import schedule_push_to_user
from rate_limit import enforce_user_limit, enforce_user_limit_sync
from realtime import is_trip_participant, publish_driver_event, publish_requester_event
from trip_locks import lock_user_rows, locked_user_is_current
from trip_matching import (
    INQUIRY_STATUSES,
    OPEN_MATCH_STATUSES,
    MatchQuery,
    query_from_trip,
    trip_pair_matches,
)

router = APIRouter(prefix="/trips", tags=["trips"])


def _any_candidate_matches(
    owner_trip: MatchQuery,
    candidate_trips: list[MatchQuery],
) -> bool:
    """Check owner-vs-candidate matching with batched geocode cache prefetch."""
    if not candidate_trips:
        return False
    labels_to_prefetch: list[str] = []
    if owner_trip.origin_lat is None or owner_trip.origin_lng is None:
        labels_to_prefetch.append(owner_trip.origin)
    if owner_trip.dest_lat is None or owner_trip.dest_lng is None:
        labels_to_prefetch.append(owner_trip.destination)
    for cand in candidate_trips:
        if cand.origin_lat is None or cand.origin_lng is None:
            labels_to_prefetch.append(cand.origin)
        if cand.dest_lat is None or cand.dest_lng is None:
            labels_to_prefetch.append(cand.destination)

    prefetched = prefetch_exact_coords(labels_to_prefetch)
    owner_o = resolve_coords(
        owner_trip.origin, owner_trip.origin_lat, owner_trip.origin_lng, prefetched=prefetched
    )
    owner_d = resolve_coords(
        owner_trip.destination, owner_trip.dest_lat, owner_trip.dest_lng, prefetched=prefetched
    )
    return any(
        trip_pair_matches(
            owner_trip,
            candidate,
            searcher_origin_coords=owner_o,
            searcher_dest_coords=owner_d,
            candidate_origin_coords=resolve_coords(
                candidate.origin, candidate.origin_lat, candidate.origin_lng, prefetched=prefetched
            ),
            candidate_dest_coords=resolve_coords(
                candidate.destination, candidate.dest_lat, candidate.dest_lng, prefetched=prefetched
            ),
        )
        for candidate in candidate_trips
    )


def _has_existing_inquiry_contact(db: Session, trip_id: int, asker_id: int) -> bool:
    """Return whether the asker already has a thread or active request on this trip."""
    has_thread = (
        db.query(models.TripInquiry.id)
        .filter(
            models.TripInquiry.trip_id == trip_id,
            models.TripInquiry.asker_id == asker_id,
        )
        .first()
        is not None
    )
    if has_thread:
        return True
    has_request = (
        db.query(models.TripRequest.id)
        .filter(
            models.TripRequest.trip_id == trip_id,
            models.TripRequest.requester_id == asker_id,
            models.TripRequest.status.in_(("pending", "accepted")),
        )
        .first()
        is not None
    )
    if has_request:
        return True
    return (
        db.query(models.TripRequest.id)
        .filter(
            models.TripRequest.requester_trip_id == trip_id,
            models.TripRequest.driver_id == asker_id,
            models.TripRequest.status == "accepted",
        )
        .first()
        is not None
    )


def _asker_matches_trip(
    db: Session,
    trip: models.Trip,
    asker_id: int,
    *,
    owner_initiated: bool,
) -> bool:
    """Check whether the asker has an open listing that matches the trip owner."""
    if not owner_initiated and trip.role == "passenger":
        owner_booked = (
            db.query(models.TripRequest.id)
            .filter(
                models.TripRequest.requester_trip_id == trip.id,
                models.TripRequest.status == "accepted",
            )
            .first()
            is not None
        )
        if owner_booked:
            return False
    counterpart_role = "passenger" if trip.role == "driver" else "driver"
    candidate_query = db.query(models.Trip).filter(
        models.Trip.user_id == asker_id,
        models.Trip.role == counterpart_role,
        # The matches endpoint shows only open listings; accepted or
        # in-progress trips belong to an existing thread/request.
        models.Trip.status.in_(OPEN_MATCH_STATUSES),
    )
    if counterpart_role == "passenger":
        accepted_exists = (
            db.query(models.TripRequest.id)
            .filter(
                models.TripRequest.requester_trip_id == models.Trip.id,
                models.TripRequest.status == "accepted",
            )
            .exists()
        )
        candidate_query = candidate_query.filter(~accepted_exists)
    candidate_trips = candidate_query.all()
    owner_snapshot = query_from_trip(trip)
    candidate_snapshots = [query_from_trip(candidate) for candidate in candidate_trips]
    return _any_candidate_matches(owner_snapshot, candidate_snapshots)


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
    limit: int = Query(50, ge=1, le=200),
    before_id: Optional[int] = Query(None, ge=1),
    asker_id: Optional[int] = Query(None, ge=1),
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Возвращает последние ``limit`` сообщений каждой доступной ветки пред-чата.

    ``before_id`` открывает более старую страницу сообщений. Автор объявления
    видит все ветки и может выбрать одну через ``asker_id``; гость всегда
    получает только свою ветку.
    """
    enforce_user_limit_sync(current_user.id, "trip.inquiry.read", 60, 60)
    trip = db.query(models.Trip).filter(models.Trip.id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    owner = (
        db.query(models.User)
        .options(defer(models.User.payment_details))
        .filter(models.User.id == trip.user_id)
        .first()
    )
    if not owner or owner.is_blocked or (owner.phone or "").startswith("deleted_"):
        raise HTTPException(status_code=404, detail="Trip not found")

    is_owner = trip.user_id == current_user.id
    effective_asker_id = asker_id if is_owner else current_user.id

    conditions = [models.TripInquiry.trip_id == trip_id]
    if effective_asker_id is not None:
        conditions.append(models.TripInquiry.asker_id == effective_asker_id)
    else:
        # Bound the number of threads returned to owners of high-traffic trips.
        latest_askers = (
            select(models.TripInquiry.asker_id)
            .where(models.TripInquiry.trip_id == trip_id)
            .group_by(models.TripInquiry.asker_id)
            .order_by(func.max(models.TripInquiry.id).desc())
            .limit(50)
        )
        conditions.append(models.TripInquiry.asker_id.in_(latest_askers))
    if before_id is not None:
        conditions.append(models.TripInquiry.id < before_id)

    # Rank newest messages per thread so one page never loads the whole chat,
    # then fetch limit + 1 to learn whether an older page exists.
    ranked = (
        db.query(
            models.TripInquiry.id.label("id"),
            func.row_number()
            .over(
                partition_by=models.TripInquiry.asker_id,
                order_by=models.TripInquiry.id.desc(),
            )
            .label("rn"),
        )
        .filter(*conditions)
        .subquery()
    )
    rows = (
        db.query(models.TripInquiry)
        .join(ranked, ranked.c.id == models.TripInquiry.id)
        .options(
            joinedload(models.TripInquiry.asker).defer(models.User.payment_details),
            joinedload(models.TripInquiry.sender).defer(models.User.payment_details),
        )
        .filter(ranked.c.rn <= limit + 1)
        .order_by(models.TripInquiry.id.asc())
        .all()
    )

    rows_by_asker: dict[int, list[models.TripInquiry]] = {}
    for row in rows:
        rows_by_asker.setdefault(row.asker_id, []).append(row)

    threads: list[schemas.TripInquiryThreadOut] = []
    for thread_rows in rows_by_asker.values():
        has_more = len(thread_rows) > limit
        page_rows = thread_rows[-limit:]
        first_row = page_rows[0]
        asker = first_row.asker
        threads.append(
            schemas.TripInquiryThreadOut(
                asker_id=first_row.asker_id,
                asker_name=asker.name if asker else None,
                asker_photo=asker.photo if asker else None,
                asker_rating=(
                    float(asker.trust_rating)
                    if asker and asker.trust_rating is not None
                    else 5.0
                ),
                asker_verified=bool(asker.is_verified) if asker else False,
                messages=[_serialize_inquiry_msg(row) for row in page_rows],
                has_more=has_more,
            )
        )

    return schemas.TripInquiriesResponse(
        trip_id=trip_id,
        is_owner=is_owner,
        threads=threads,
    )


def _create_trip_inquiry_sync(
    db: Session,
    trip_id: int,
    payload: schemas.TripInquiryCreate,
    actor_user: models.User,
) -> tuple[schemas.TripInquiryMessageOut, tuple[int, bool, str] | None]:
    """Run inquiry validation and DB persistence on a worker thread."""
    actor_user_id = actor_user.id
    expected_token_version = int(actor_user.token_version or 0)
    trip = db.query(models.Trip).filter(models.Trip.id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    owner_id = trip.user_id
    if owner_id == actor_user_id:
        if not payload.asker_id or payload.asker_id == actor_user_id:
            raise HTTPException(status_code=400, detail="Specify a passenger asker_id to reply")
        asker_id = payload.asker_id
    else:
        asker_id = actor_user_id

    # Lock every user this write depends on in ascending id order.  Account
    # deletion locks the same rows before scrubbing inquiries and updating
    # token_version, so a waiting writer must re-check after the lock.
    locked_users = lock_user_rows(db, [actor_user_id, owner_id, asker_id])
    actor = locked_users.get(actor_user_id)
    if (
        not locked_user_is_current(actor, expected_token_version)
        or getattr(actor, "is_blocked", False)
    ):
        raise HTTPException(status_code=401, detail="Session has been revoked")

    # Refresh the trip after taking the owner lock: deletion cancels the owner's
    # trips under that lock, so the pre-lock read can be stale.
    trip = (
        db.query(models.Trip)
        .filter(models.Trip.id == trip_id)
        .populate_existing()
        .first()
    )
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    owner = locked_users.get(trip.user_id)
    if not owner or getattr(owner, "is_blocked", False) or (owner.phone or "").startswith("deleted_"):
        raise HTTPException(status_code=404, detail="Trip not found")
    if trip.status not in INQUIRY_STATUSES:
        raise HTTPException(status_code=400, detail="Trip is not open for inquiries")

    is_owner = trip.user_id == actor.id
    if is_owner:
        asker = locked_users.get(asker_id)
        if (
            not asker
            or getattr(asker, "is_blocked", False)
            or (asker.phone or "").startswith("deleted_")
        ):
            raise HTTPException(status_code=404, detail="Asker not found")
    else:
        asker_id = actor.id

    # Replies in an existing dialog must not re-run match search.  Only a
    # first message from either side needs the matches check.
    if not _has_existing_inquiry_contact(db, trip_id, asker_id):
        if not _asker_matches_trip(db, trip, asker_id, owner_initiated=is_owner):
            raise HTTPException(status_code=403, detail="No matching trip for this user")

    sender_name = actor.name
    sender_photo = actor.photo
    row = models.TripInquiry(
        trip_id=trip_id,
        asker_id=asker_id,
        sender_id=actor.id,
        text=payload.text,
    )
    db.add(row)
    db.flush()
    row_id = row.id
    created_at = row.created_at.isoformat() if row.created_at else ""
    db.commit()

    notification: tuple[int, bool, str] | None = None
    target_id = asker_id if is_owner else trip.user_id
    if target_id and target_id != actor.id:
        event_payload = json.dumps({
            "event": "trip_inquiry",
            "trip_id": trip_id,
            "asker_id": asker_id,
            "sender_id": actor.id,
            "sender_name": sender_name,
            "text": payload.text[:120],
        })
        notify_driver = (trip.role == "passenger") if is_owner else (trip.role == "driver")
        notification = (target_id, notify_driver, event_payload)

    message_out = schemas.TripInquiryMessageOut(
        id=row_id,
        trip_id=trip_id,
        asker_id=asker_id,
        sender_id=actor.id,
        sender_name=sender_name,
        sender_photo=sender_photo,
        text=payload.text,
        created_at=created_at,
    )
    return message_out, notification


@router.post("/{trip_id}/inquiries", response_model=schemas.TripInquiryMessageOut)
async def create_trip_inquiry(
    trip_id: int,
    payload: schemas.TripInquiryCreate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Отправка сообщения в пред-чат по объявлению без создания заявки на поездку."""
    user_ref = snapshot_user_ref(current_user)
    db_bind = db.get_bind()
    await asyncio.to_thread(db.close)
    await enforce_user_limit(user_ref.id, "trip.inquiry", 20, 3600)

    def _run_inquiry_in_thread():
        session_ctx = Session(bind=db_bind) if db_bind is not None else SessionLocal()
        with session_ctx as thread_db:
            return _create_trip_inquiry_sync(thread_db, trip_id, payload, user_ref)

    message_out, notification = await asyncio.to_thread(_run_inquiry_in_thread)
    if notification is not None:
        target_id, notify_driver, event_payload = notification
        if notify_driver:
            await publish_driver_event(target_id, event_payload)
        else:
            await publish_requester_event(target_id, event_payload)
        preview = payload.text.strip()
        if len(preview) > 80:
            preview = f"{preview[:77]}..."
        schedule_push_to_user(
            target_id,
            title=f"Вопрос от {message_out.sender_name or 'попутчика'}",
            message=preview,
            url=f"/trips/{trip_id}",
        )
    return message_out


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
    owner = (
        db.query(models.User)
        .options(defer(models.User.payment_details))
        .filter(models.User.id == trip.user_id)
        .first()
    )
    if not owner or owner.is_blocked or (owner.phone or "").startswith("deleted_"):
        raise HTTPException(status_code=404, detail="Trip not found")
    if not is_trip_participant(db, trip_id, current_user.id, active_only=True):
        raise HTTPException(status_code=403, detail="Access denied to this trip")
    if trip.status not in ("active", "matched", "in_progress", "scheduled"):
        raise HTTPException(status_code=400, detail="Trip is not active")

    role = "driver" if (trip.role == "driver" and trip.user_id == current_user.id) else "passenger"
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
    owner = (
        db.query(models.User)
        .options(defer(models.User.payment_details))
        .filter(models.User.id == trip.user_id)
        .first()
    )
    if not owner or owner.is_blocked or (owner.phone or "").startswith("deleted_"):
        raise HTTPException(status_code=404, detail="Trip not found")
    if not is_trip_participant(db, trip_id, current_user.id, active_only=True):
        raise HTTPException(status_code=403, detail="Access denied to this trip")
    if trip.status in ("completed", "cancelled", "passenger_cancelled"):
        return schemas.TripLiveLocationsResponse(trip_id=trip_id, locations=[])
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


def _load_pickup_plan_context_sync(
    db: Session,
    trip_id: int,
    user_id: int,
) -> tuple[
    tuple[float, float] | None,
    tuple[float, float] | None,
    list[dict],
    str,
    str,
    bool,
]:
    """Load pickup-plan coordinates and accepted passengers off the asyncio event loop."""
    try:
        trip = db.query(models.Trip).filter(models.Trip.id == trip_id).first()
        if not trip:
            raise HTTPException(status_code=404, detail="Trip not found")
        owner = (
        db.query(models.User)
        .options(defer(models.User.payment_details))
        .filter(models.User.id == trip.user_id)
        .first()
    )
        if not owner or owner.is_blocked or (owner.phone or "").startswith("deleted_"):
            raise HTTPException(status_code=404, detail="Trip not found")
        if not is_trip_participant(db, trip_id, user_id, active_only=True):
            raise HTTPException(status_code=403, detail="Access denied to this trip")
        if trip.status in ("completed", "cancelled", "passenger_cancelled"):
            raise HTTPException(status_code=400, detail="Trip is not active")

        driver_labels_to_prefetch: list[str] = []
        if trip.origin_lat is None or trip.origin_lng is None:
            driver_labels_to_prefetch.append(trip.origin)
        if trip.dest_lat is None or trip.dest_lng is None:
            driver_labels_to_prefetch.append(trip.destination)

        accepted_reqs = (
            db.query(models.TripRequest)
            .filter(
                models.TripRequest.trip_id == trip_id,
                models.TripRequest.status == "accepted",
            )
            .all()
        )
        req_trip_ids = [r.requester_trip_id for r in accepted_reqs if r.requester_trip_id]
        req_trips_by_id: dict[int, models.Trip] = {}
        if req_trip_ids:
            for t_row in db.query(models.Trip).filter(models.Trip.id.in_(req_trip_ids)).all():
                req_trips_by_id[t_row.id] = t_row

        user_ids = [r.requester_id for r in accepted_reqs if r.requester_id]
        users_by_id: dict[int, models.User] = {}
        fallback_trips_by_uid: dict[int, models.Trip] = {}
        if user_ids:
            for u_row in (
                db.query(models.User)
                .options(defer(models.User.payment_details))
                .filter(models.User.id.in_(user_ids))
                .all()
            ):
                users_by_id[u_row.id] = u_row
            # Fallback for requests created without requester_trip_id: pick newest passenger trip.
            for ft in (
                db.query(models.Trip)
                .filter(
                    models.Trip.user_id.in_(user_ids),
                    models.Trip.role == "passenger",
                    models.Trip.status.in_(("active", "matched", "scheduled")),
                )
                .order_by(models.Trip.id.desc())
                .all()
            ):
                fallback_trips_by_uid.setdefault(ft.user_id, ft)

        for p_trip in (*req_trips_by_id.values(), *fallback_trips_by_uid.values()):
            if p_trip.origin_lat is None or p_trip.origin_lng is None:
                driver_labels_to_prefetch.append(p_trip.origin)
            if p_trip.dest_lat is None or p_trip.dest_lng is None:
                driver_labels_to_prefetch.append(p_trip.destination)
        prefetched_coords = prefetch_exact_coords(driver_labels_to_prefetch)

        driver_origin = resolve_coords(trip.origin, trip.origin_lat, trip.origin_lng, prefetched=prefetched_coords)
        driver_dest = resolve_coords(trip.destination, trip.dest_lat, trip.dest_lng, prefetched=prefetched_coords)

        live_by_uid = {
            int(loc["user_id"]): loc
            for loc in get_live_locations(trip_id)
            if loc.get("lat") is not None and loc.get("lng") is not None
        }

        passenger_points: list[dict] = []
        for req in accepted_reqs:
            p_trip: Optional[models.Trip] = (
                req_trips_by_id.get(req.requester_trip_id)
                if req.requester_trip_id
                else fallback_trips_by_uid.get(req.requester_id)
            )
            p_user = users_by_id.get(req.requester_id)
            p_coords = (
                resolve_coords(p_trip.origin, p_trip.origin_lat, p_trip.origin_lng, prefetched=prefetched_coords)
                if p_trip
                else None
            )
            p_origin_label = p_trip.origin if p_trip else None
            p_dest_label = p_trip.destination if p_trip else None
            p_dest_coords = (
                resolve_coords(p_trip.destination, p_trip.dest_lat, p_trip.dest_lng, prefetched=prefetched_coords)
                if p_trip
                else None
            )
            if not p_coords and req.requester_id in live_by_uid:
                loc = live_by_uid[req.requester_id]
                p_coords = (float(loc["lat"]), float(loc["lng"]))
                p_origin_label = "Текущая геопозиция"
            if not p_coords:
                continue
            passenger_points.append({
                "user_id": req.requester_id,
                "name": p_user.name if p_user else None,
                "origin": p_origin_label,
                "destination": p_dest_label,
                "lat": p_coords[0],
                "lng": p_coords[1],
                "dest_lat": p_dest_coords[0] if p_dest_coords else None,
                "dest_lng": p_dest_coords[1] if p_dest_coords else None,
            })

        return driver_origin, driver_dest, passenger_points, trip.origin, trip.destination, (trip.user_id == user_id)
    finally:
        # Return DB connection to the pool before calling external routing/geocoding APIs.
        db.close()


@router.get("/{trip_id}/pickup-plan", response_model=schemas.PickupPlanResponse)
async def get_trip_pickup_plan(
    trip_id: int,
    radius_m: float = Query(350.0, ge=100.0, le=1000.0),
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Рассчитывает кластеры (~350 м) и оптимальные точки сбора попутчиков вдоль маршрута водителя."""
    user_id = int(current_user.id)
    db_bind = db.get_bind()
    await asyncio.to_thread(db.close)
    await enforce_user_limit(user_id, "trip.pickup_plan", 60, 60)

    def _run_pickup_ctx_in_thread():
        session_ctx = Session(bind=db_bind) if db_bind is not None else SessionLocal()
        with session_ctx as thread_db:
            return _load_pickup_plan_context_sync(thread_db, trip_id, user_id)

    driver_origin, driver_dest, passenger_points, driver_origin_label, driver_dest_label, is_driver_actor = (
        await asyncio.to_thread(_run_pickup_ctx_in_thread)
    )

    route_geometry = None
    if driver_origin and driver_dest:
        try:
            route_preview = await get_route_preview(driver_origin, driver_dest)
            route_geometry = route_preview.get("geometry")
        except Exception:
            route_geometry = None

    plan = await build_pickup_plan(
        driver_origin,
        driver_dest,
        passenger_points,
        driver_origin_label=driver_origin_label,
        driver_dest_label=driver_dest_label,
        route_geometry=route_geometry,
        radius_m=radius_m,
    )
    # Hide other passengers' personal pickup/dropoff addresses and exact coordinates
    # from fellow passengers; the driver still sees everyone's stop details.
    if not is_driver_actor:
        for stop in plan.get("stops") or []:
            for pax in stop.get("passengers") or []:
                if int(pax.get("user_id") or 0) != user_id:
                    pax["origin"] = None
                    pax["origin_lat"] = None
                    pax["origin_lng"] = None
                    pax["destination"] = None
                    pax["dest_lat"] = None
                    pax["dest_lng"] = None
                    pax["dropoff_lat"] = None
                    pax["dropoff_lng"] = None
                    pax["dropoff_label"] = None
    return schemas.PickupPlanResponse(trip_id=trip_id, **plan)
