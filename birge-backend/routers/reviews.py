"""Review routes."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import models
import schemas
from analytics import record_funnel_event
from database import get_db
from dependencies import get_current_user
from rate_limit import enforce_user_limit_sync
from realtime import is_trip_participant
from trip_locks import lock_user_rows, locked_user_is_current

router = APIRouter(tags=["reviews"])


@router.post("/reviews/", response_model=schemas.Review)
def create_review(
    review: schemas.ReviewCreate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Сохраняет отзыв о пользователе после завершённой совместной поездки."""
    enforce_user_limit_sync(current_user.id, "review.create", 10, 3600)
    if review.user_id == current_user.id:
        raise HTTPException(status_code=400, detail="Cannot review yourself")

    expected_token_version = int(current_user.token_version or 0)
    locked_users = lock_user_rows(db, [current_user.id, review.user_id])
    actor = locked_users.get(current_user.id)
    if (
        not locked_user_is_current(actor, expected_token_version)
        or getattr(actor, "is_blocked", False)
    ):
        raise HTTPException(status_code=401, detail="Session has been revoked")
    current_user = actor
    user = locked_users.get(review.user_id)
    if not user or getattr(user, "is_blocked", False) or (user.phone or "").startswith("deleted_"):
        raise HTTPException(status_code=404, detail="User not found")

    joint_query = db.query(models.TripRequest).filter(
        (
            (models.TripRequest.requester_id == current_user.id)
            & (models.TripRequest.driver_id == review.user_id)
        )
        | (
            (models.TripRequest.requester_id == review.user_id)
            & (models.TripRequest.driver_id == current_user.id)
        )
    )

    if review.trip_id:
        resolved_trip_id = review.trip_id
        trip = db.query(models.Trip).filter(models.Trip.id == review.trip_id).first()
        if not trip:
            raise HTTPException(status_code=404, detail="Trip not found")
        if not is_trip_participant(db, review.trip_id, current_user.id) or not is_trip_participant(
            db, review.trip_id, review.user_id
        ):
            raise HTTPException(
                status_code=403,
                detail="Отзыв можно оставить только после совместной поездки",
            )

        joint = joint_query.filter(
            (models.TripRequest.trip_id == review.trip_id)
            | (models.TripRequest.requester_trip_id == review.trip_id),
            models.TripRequest.status == "completed",
        ).first()
        if not joint:
            raise HTTPException(
                status_code=403,
                detail="Отзыв можно оставить только после завершённой поездки",
            )
    else:
        joint = (
            joint_query.filter(models.TripRequest.status == "completed")
            .order_by(models.TripRequest.id.desc())
            .first()
        )
        if not joint:
            raise HTTPException(
                status_code=403,
                detail="Отзыв можно оставить только после завершённой поездки",
            )
        resolved_trip_id = joint.trip_id or joint.requester_trip_id
        if not resolved_trip_id:
            raise HTTPException(
                status_code=409,
                detail="Completed trip is required",
            )

    related_trip_ids = {resolved_trip_id}
    if joint.trip_id:
        related_trip_ids.add(joint.trip_id)
    if joint.requester_trip_id:
        related_trip_ids.add(joint.requester_trip_id)

    query = db.query(models.Review).filter(
        models.Review.user_id == review.user_id,
        models.Review.author_id == current_user.id,
        models.Review.trip_id.in_(related_trip_ids),
    )
    if query.first():
        raise HTTPException(status_code=409, detail="You have already reviewed this user")

    new_review = models.Review(
        user_id=review.user_id,
        author_id=current_user.id,
        author_name=current_user.name,
        trip_id=resolved_trip_id,
        text=review.text,
        rating=review.rating,
    )
    db.add(new_review)

    existing_sum, existing_count = (
        db.query(
            func.coalesce(func.sum(models.Review.rating), 0),
            func.count(models.Review.rating),
        )
        .filter(
            models.Review.user_id == review.user_id,
            models.Review.rating.isnot(None),
        )
        .one()
    )
    total_rating = int(existing_sum or 0) + review.rating
    count = int(existing_count or 0) + 1
    user.trust_rating = round(total_rating / count, 1)

    record_funnel_event(db, "review_submitted", current_user.id, meta=f"rating:{review.rating}")
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="You have already reviewed this user",
        ) from exc
    db.refresh(new_review)
    return new_review
