"""User profile routes."""
import asyncio
import base64
import logging
import os
import secrets
from typing import List, Optional

import httpx
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy import case, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, defer, joinedload, selectinload

import auth as auth_service
import auth_delivery
import models
import schemas
from config import IS_PRODUCTION
from database import get_db
from dependencies import get_current_user, is_admin_user
from rate_limit import enforce_user_limit, enforce_user_limit_sync
from time_utils import get_bishkek_today_str
from trip_locks import lock_current_user, lock_user_rows, locked_user_is_current

logger = logging.getLogger("birge")
router = APIRouter(prefix="/users", tags=["users"])

# How many recent completed trips per role are returned for reviews in "My Trips".
_COMPLETED_TRIPS_LIMIT = 20


@router.get("/me", response_model=schemas.User)
def read_current_user(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Возвращает профиль текущего пользователя по JWT токену.
    Eager-load отзывов: без этого Profile.jsx покажет 0 отзывов.
    """
    user = (
        db.query(models.User)
        .options(selectinload(models.User.reviews))
        .filter(models.User.id == current_user.id)
        .first()
    )
    resolved = user or current_user
    payload = schemas.User.model_validate(resolved)
    payload.is_admin = is_admin_user(resolved)
    return payload

def _is_accepted_passenger(db: Session, driver_id: int, passenger_id: int) -> bool:
    """True, если passenger принят в поездку driver."""
    return (
        db.query(models.TripRequest.id)
        .join(models.Trip, models.Trip.id == models.TripRequest.trip_id)
        .filter(
            models.Trip.user_id == driver_id,
            models.TripRequest.requester_id == passenger_id,
            models.TripRequest.status.in_(("accepted", "completed")),
        )
        .first()
        is not None
    )


def _shares_accepted_trip(db: Session, viewer_id: int, target_id: int) -> bool:
    """True, если пользователи вместе приняли одну поездку."""
    if _is_accepted_passenger(db, viewer_id, target_id) or _is_accepted_passenger(
        db, target_id, viewer_id
    ):
        return True

    # Два принятых пассажира одной поездки тоже видят профили друг друга.
    statuses = ("accepted", "completed")
    viewer_trips_subq = (
        select(models.TripRequest.trip_id)
        .where(
            models.TripRequest.requester_id == viewer_id,
            models.TripRequest.trip_id.isnot(None),
            models.TripRequest.status.in_(statuses),
        )
    )
    return (
        db.query(models.TripRequest.id)
        .filter(
            models.TripRequest.requester_id == target_id,
            models.TripRequest.trip_id.in_(viewer_trips_subq),
            models.TripRequest.status.in_(statuses),
        )
        .first()
        is not None
    )


def _is_deleted_user(user: models.User) -> bool:
    return (user.phone or "").startswith("deleted_")


@router.get("/{user_id}/public", response_model=schemas.UserPublicProfile)
def read_user_public_showcase(
    user_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Публичная витрина профиля (фото авто, био, рейтинг, отзывы) для просмотра с объявлений.

    Телефон регистрации, платёжные реквизиты и госномер не раскрываются посторонним;
    соцсети (WhatsApp/Telegram/Instagram) видны только если пользователь включил их показ
    в профиле или уже участвует в принятой совместной поездке.
    """
    enforce_user_limit_sync(current_user.id, "user.profile.read", 60, 60)
    user = (
        db.query(models.User)
        .options(defer(models.User.payment_details))
        .filter(models.User.id == user_id)
        .first()
    )
    if not user or user.is_blocked or _is_deleted_user(user):
        raise HTTPException(status_code=404, detail="User not found")

    is_self = user_id == current_user.id
    shares = is_self or _shares_accepted_trip(db, current_user.id, user_id)
    expose_socials = bool(shares or user.show_socials_in_profile)

    reviews_count = (
        db.query(func.count(models.Review.id))
        .filter(models.Review.user_id == user_id)
        .scalar()
        or 0
    )
    recent_reviews = (
        db.query(models.Review)
        .filter(models.Review.user_id == user_id)
        .order_by(models.Review.id.desc())
        .limit(5)
        .all()
    )
    return schemas.UserPublicProfile(
        id=user.id,
        name=user.name,
        photo=user.photo,
        trust_rating=user.trust_rating if user.trust_rating is not None else 5.0,
        is_verified=bool(user.is_verified),
        car_model=user.car_model,
        car_color=user.car_color,
        car_plate=user.car_plate if shares else None,
        car_photo=user.car_photo,
        bio=user.bio,
        registered_since=user.registered_since,
        late_cancellations=int(user.late_cancellations or 0),
        whatsapp_phone=user.whatsapp_phone if expose_socials else None,
        telegram_username=user.telegram_username if expose_socials else None,
        instagram_handle=user.instagram_handle if expose_socials else None,
        show_socials_in_profile=bool(user.show_socials_in_profile),
        shares_trip=bool(shares),
        reviews_count=int(reviews_count),
        recent_reviews=recent_reviews,
    )


@router.get("/{user_id}", response_model=schemas.UserPublic)
def read_user_public(
    user_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Профиль доступен только себе и участникам принятой совместной поездки."""
    enforce_user_limit_sync(current_user.id, "user.profile.read", 60, 60)
    user = (
        db.query(models.User)
        .options(defer(models.User.payment_details))
        .filter(models.User.id == user_id)
        .first()
    )
    if (
        not user
        or user.is_blocked
        or _is_deleted_user(user)
        or (
            user_id != current_user.id
            and not _shares_accepted_trip(db, current_user.id, user_id)
        )
    ):
        # 404 не подтверждает существование профиля посторонним.
        raise HTTPException(status_code=404, detail="User not found")
    return user


def _serialize_user_with_admin(user: models.User) -> schemas.User:
    """Serialize a User ORM row and populate the computed admin flag."""
    result = schemas.User.model_validate(user)
    result.is_admin = is_admin_user(user)
    return result


@router.patch("/me", response_model=schemas.User)
def update_current_user(
    user_update: schemas.UserUpdate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Обновляет профиль и данные машины текущего пользователя."""
    enforce_user_limit_sync(current_user.id, "user.update", 20, 3600)
    locked_user = lock_current_user(db, current_user)
    if not locked_user:
        raise HTTPException(status_code=401, detail="Session has been revoked")
    update_data = user_update.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        setattr(locked_user, key, value)
    db.commit()
    db.refresh(locked_user)
    return _serialize_user_with_admin(locked_user)


def _prepare_phone_bind_sync(
    db: Session,
    current_user_id: int,
    p_e164: str,
    p_formatted: str,
    p_digits: str,
    code: str,
) -> tuple[bool, str]:
    existing = auth_service.find_user_by_phone(db, p_e164, p_formatted, p_digits)
    if existing is not None and existing.id != current_user_id:
        raise HTTPException(
            status_code=409, detail="Этот номер уже привязан к другому профилю"
        )
    return auth_service.save_sms_code(p_e164, code, db)


def _clear_phone_bind_code_sync(db: Session, p_e164: str) -> None:
    db.query(models.SmsCode).filter(models.SmsCode.phone == p_e164).delete(
        synchronize_session=False
    )
    db.commit()


@router.post("/me/phone/send-code")
async def send_phone_bind_code(
    payload: schemas.PhoneBindSendCode,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Send an OTP to attach a phone to an account that has none (OAuth)."""
    await enforce_user_limit(
        current_user.id, "user.phone_bind", 5, 3600, fail_closed=True
    )
    if current_user.phone:
        raise HTTPException(
            status_code=409, detail="Телефон уже привязан к этому профилю"
        )

    is_valid, p_e164, p_digits, p_formatted, error = auth_service.normalize_kg_phone(
        payload.phone
    )
    if not is_valid:
        raise HTTPException(status_code=400, detail=error)

    code = str(secrets.randbelow(900000) + 100000)
    ok, message = await asyncio.to_thread(
        _prepare_phone_bind_sync,
        db,
        current_user.id,
        p_e164,
        p_formatted,
        p_digits,
        code,
    )
    if not ok:
        raise HTTPException(status_code=429, detail=message)

    await asyncio.to_thread(db.close)
    delivered, _channel = await auth_delivery.deliver_otp_code(
        p_e164, p_digits, code, db
    )
    if not delivered:
        if IS_PRODUCTION:
            await asyncio.to_thread(_clear_phone_bind_code_sync, db, p_e164)
            raise HTTPException(
                status_code=503,
                detail=(
                    f"Не удалось доставить код. Откройте @{auth_service.TELEGRAM_BOT_USERNAME}, "
                    "нажмите Start → «Поделиться номером» и запросите код снова."
                ),
            )
        else:
            print(f"\n📱 КОД ДЛЯ ПРИВЯЗКИ {p_formatted} ({p_e164}): {code}\n")

    return {"message": "Код отправлен", "phone": p_e164}


def _verify_phone_bind_sync(
    db: Session,
    current_user: models.User,
    p_e164: str,
    p_formatted: str,
    p_digits: str,
    raw_code: str,
) -> schemas.User:
    locked_user = lock_current_user(db, current_user)
    if not locked_user:
        raise HTTPException(status_code=401, detail="Session has been revoked")
    if locked_user.phone:
        raise HTTPException(
            status_code=409, detail="Телефон уже привязан к этому профилю"
        )

    existing = auth_service.find_user_by_phone(db, p_e164, p_formatted, p_digits)
    if existing is not None and existing.id != locked_user.id:
        raise HTTPException(
            status_code=409, detail="Этот номер уже привязан к другому профилю"
        )

    if not auth_service.verify_sms_code(p_e164, raw_code, db):
        raise HTTPException(status_code=400, detail="Неверный или истёкший код")

    locked_user = lock_current_user(db, current_user)
    if not locked_user or (locked_user.phone or "").startswith("deleted_"):
        raise HTTPException(status_code=401, detail="Session has been revoked")
    if getattr(locked_user, "is_blocked", False):
        raise HTTPException(status_code=403, detail="Account is suspended")
    if locked_user.phone:
        raise HTTPException(
            status_code=409, detail="Телефон уже привязан к этому профилю"
        )
    existing_after = auth_service.find_user_by_phone(db, p_e164, p_formatted, p_digits)
    if existing_after is not None and existing_after.id != locked_user.id:
        raise HTTPException(
            status_code=409, detail="Этот номер уже привязан к другому профилю"
        )

    locked_user.phone = p_e164
    try:
        db.commit()
    except IntegrityError as exc:
        # Two accounts confirmed the same free number at once.
        db.rollback()
        raise HTTPException(
            status_code=409, detail="Этот номер уже привязан к другому профилю"
        ) from exc
    db.refresh(locked_user)
    return _serialize_user_with_admin(locked_user)


@router.post("/me/phone/verify", response_model=schemas.User)
async def verify_phone_bind(
    payload: schemas.PhoneBindVerify,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Confirm the OTP and store the number on the current profile."""
    await enforce_user_limit(
        current_user.id, "user.phone_verify", 10, 3600, fail_closed=True
    )
    is_valid, p_e164, p_digits, p_formatted, error = auth_service.normalize_kg_phone(
        payload.phone
    )
    if not is_valid:
        raise HTTPException(status_code=400, detail=error)

    return await asyncio.to_thread(
        _verify_phone_bind_sync,
        db,
        current_user,
        p_e164,
        p_formatted,
        p_digits,
        payload.code.strip(),
    )


MAX_PROFILE_PHOTO_BYTES = 5 * 1024 * 1024


def _detect_image_type(content: bytes) -> Optional[str]:
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "image/webp"
    return None


def _strip_jpeg_metadata(content: bytes) -> bytes:
    """Drop APP1..APP15/COM metadata segments across single- and multi-scan JPEGs (fail-closed)."""
    if not content.startswith(b"\xff\xd8"):
        return content
    out = bytearray(b"\xff\xd8")
    i = 2
    n = len(content)
    saw_eoi = False
    pending_marker: Optional[int] = None
    while pending_marker is not None or i < n:
        if pending_marker is not None:
            marker = pending_marker
            pending_marker = None
        else:
            if content[i] != 0xFF:
                raise ValueError("Unexpected non-marker byte in JPEG header")
            while i < n and content[i] == 0xFF:
                i += 1
            if i >= n:
                raise ValueError("Truncated JPEG marker")
            marker = content[i]
            i += 1

        if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7 or marker == 0x01:
            out.extend((0xFF, marker))
            if marker == 0xD9:
                saw_eoi = True
                break
            continue

        if marker == 0xDA:  # Start of Scan: parse entropy stream cleanly so multi-scan APPn/COM are stripped.
            if i + 2 > n:
                raise ValueError("Truncated JPEG SOS header")
            sos_len = int.from_bytes(content[i : i + 2], "big")
            if sos_len < 2 or i + sos_len > n:
                raise ValueError("Invalid JPEG SOS header length")
            out.extend((0xFF, marker))
            out.extend(content[i : i + sos_len])
            i += sos_len
            while i < n:
                ff_pos = content.find(b"\xff", i)
                if ff_pos == -1:
                    out.extend(content[i:])
                    i = n
                    break
                out.extend(content[i:ff_pos])
                i = ff_pos
                while i < n and content[i] == 0xFF:
                    i += 1
                if i >= n:
                    raise ValueError("Truncated JPEG entropy marker")
                next_byte = content[i]
                i += 1
                if next_byte == 0x00 or 0xD0 <= next_byte <= 0xD7:
                    # Byte-stuffed literal 0xFF or restart marker stays inside entropy data.
                    out.extend((0xFF, next_byte))
                    continue
                pending_marker = next_byte
                break
            continue

        if i + 2 > n:
            raise ValueError("Truncated JPEG marker header")
        seg_len = int.from_bytes(content[i : i + 2], "big")
        if seg_len < 2 or i + seg_len > n:
            raise ValueError("Invalid JPEG segment length")
        # Strip APP1..APP15 (EXIF/XMP/IPTC/ICC) and COM; keep JFIF APP0 and frame/table markers.
        if not (0xE1 <= marker <= 0xEF or marker == 0xFE):
            out.extend((0xFF, marker))
            out.extend(content[i : i + seg_len])
        i += seg_len

    if not saw_eoi:
        raise ValueError("Truncated JPEG missing EOI marker")
    return bytes(out)


def _strip_png_metadata(content: bytes) -> bytes:
    """Drop eXIf/tEXt/zTXt/iTXt/tIME chunks from PNG bytes."""
    sig = b"\x89PNG\r\n\x1a\n"
    if not content.startswith(sig):
        return content
    out = bytearray(sig)
    i = len(sig)
    n = len(content)
    strip_chunks = {b"eXIf", b"iCCP", b"tEXt", b"zTXt", b"iTXt", b"tIME"}
    saw_iend = False
    while i + 12 <= n:
        length = int.from_bytes(content[i : i + 4], "big")
        chunk_type = content[i + 4 : i + 8]
        total = 12 + length
        if length < 0 or i + total > n:
            raise ValueError("Invalid PNG chunk length")
        if chunk_type not in strip_chunks:
            out.extend(content[i : i + total])
        i += total
        if chunk_type == b"IEND":
            saw_iend = True
            break
    if not saw_iend:
        raise ValueError("Truncated PNG missing IEND chunk")
    return bytes(out)


def _strip_webp_metadata(content: bytes) -> bytes:
    """Drop EXIF and XMP chunks from a RIFF/WEBP image container cleanly."""
    if len(content) < 12 or content[:4] != b"RIFF" or content[8:12] != b"WEBP":
        return content
    out = bytearray(content[:12])
    i = 12
    n = len(content)
    declared_size = int.from_bytes(content[4:8], "little") + 8
    if declared_size < 12 or declared_size > n:
        raise ValueError("Invalid or truncated WebP RIFF container")
    end_limit = declared_size
    while i + 8 <= end_limit:
        chunk_id = content[i : i + 4]
        chunk_size = int.from_bytes(content[i + 4 : i + 8], "little")
        padded_size = chunk_size + (chunk_size & 1)
        end = i + 8 + padded_size
        if end > end_limit:
            raise ValueError("Invalid WebP chunk size")
        if chunk_id in (b"EXIF", b"XMP ", b"ICCP"):
            i = end
            continue
        if chunk_id == b"VP8X":
            if chunk_size < 4:
                raise ValueError("Truncated WebP VP8X chunk")
            chunk = bytearray(content[i:end])
            # Clear ICCP (0x20), EXIF (0x08), and XMP (0x04) metadata flags.
            chunk[8] &= ~0x2C
            out.extend(chunk)
        else:
            out.extend(content[i:end])
        i = end
    if i != end_limit:
        raise ValueError("Trailing unparsed bytes in WebP container")
    # Update RIFF chunk size (total byte length minus 8 bytes for "RIFF" + size).
    out[4:8] = (len(out) - 8).to_bytes(4, "little")
    return bytes(out)


def _strip_image_metadata(content: bytes, mime_type: str) -> bytes:
    """Strip EXIF/GPS metadata segments from JPEG, PNG, and WebP images (fail-closed)."""
    if mime_type == "image/jpeg":
        stripped = _strip_jpeg_metadata(content)
        if not stripped.startswith(b"\xff\xd8"):
            raise ValueError("Corrupted JPEG image header")
        return stripped
    if mime_type == "image/png":
        stripped = _strip_png_metadata(content)
        if not stripped.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("Corrupted PNG image header")
        return stripped
    if mime_type == "image/webp":
        stripped = _strip_webp_metadata(content)
        if stripped[:4] != b"RIFF" or stripped[8:12] != b"WEBP":
            raise ValueError("Corrupted WebP image header")
        return stripped
    raise ValueError(f"Unsupported image mime type: {mime_type}")


_IMGBB_UPLOAD_SEMS: dict[int, asyncio.Semaphore] = {}


def _get_imgbb_upload_sem() -> asyncio.Semaphore:
    loop_id = id(asyncio.get_running_loop())
    sem = _IMGBB_UPLOAD_SEMS.get(loop_id)
    if sem is None:
        if len(_IMGBB_UPLOAD_SEMS) > 8:
            _IMGBB_UPLOAD_SEMS.clear()
        sem = asyncio.Semaphore(3)
        _IMGBB_UPLOAD_SEMS[loop_id] = sem
    return sem


async def _upload_image_to_imgbb(file: UploadFile) -> str:
    """Validate an uploaded image, strip EXIF/GPS metadata, and persist via ImgBB."""
    api_key = os.environ.get("IMGBB_API_KEY", "").strip()
    if not api_key:
        raise HTTPException(status_code=503, detail="Photo upload is not configured")

    try:
        content = await file.read(MAX_PROFILE_PHOTO_BYTES + 1)
    finally:
        await file.close()
    if not content:
        raise HTTPException(status_code=400, detail="Empty file")
    if len(content) > MAX_PROFILE_PHOTO_BYTES:
        raise HTTPException(status_code=413, detail="File is too large (max 5 MB)")
    mime_type = _detect_image_type(content)
    if not mime_type:
        raise HTTPException(status_code=400, detail="Only JPEG, PNG and WebP images are allowed")

    def _sanitize_and_encode() -> str:
        clean_bytes = _strip_image_metadata(content, mime_type)
        return base64.b64encode(clean_bytes).decode("ascii")

    async with _get_imgbb_upload_sem():
        try:
            encoded = await asyncio.to_thread(_sanitize_and_encode)
        except Exception as exc:
            logger.warning("[PhotoUpload] Failed to strip image metadata (%s): %s", mime_type, type(exc).__name__)
            raise HTTPException(status_code=400, detail="Invalid or unreadable image") from exc
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                response = await client.post(
                    "https://api.imgbb.com/1/upload",
                    data={"key": api_key, "image": encoded},
                )
        except httpx.HTTPError as exc:
            logger.warning("[PhotoUpload] ImgBB request failed: %s", type(exc).__name__)
            raise HTTPException(status_code=502, detail="Photo storage is unavailable") from exc

    if response.status_code != 200:
        logger.warning("[PhotoUpload] ImgBB returned HTTP %s", response.status_code)
        raise HTTPException(status_code=502, detail="Photo upload failed")

    try:
        payload = response.json()
    except ValueError as exc:
        raise HTTPException(status_code=502, detail="Invalid photo storage response") from exc

    data = payload.get("data") if isinstance(payload, dict) else None
    photo_url = (data or {}).get("url") or (data or {}).get("display_url")
    if not isinstance(photo_url, str) or not photo_url.startswith("https://"):
        raise HTTPException(status_code=502, detail="Photo storage returned no valid HTTPS URL")
    return photo_url


def _save_uploaded_photo_sync(
    db: Session,
    user_id: int,
    expected_token_version: int,
    field_name: str,
    photo_url: str,
) -> None:
    user = lock_user_rows(db, [user_id]).get(user_id)
    if (
        not user
        or not locked_user_is_current(user, expected_token_version)
        or getattr(user, "is_blocked", False)
    ):
        raise HTTPException(status_code=401, detail="Session has been revoked")
    setattr(user, field_name, photo_url)
    db.commit()


@router.post("/me/photo")
async def upload_profile_photo(
    file: UploadFile = File(...),
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Загружает фото профиля через сервер, не раскрывая ImgBB-ключ в браузере."""
    await enforce_user_limit(current_user.id, "user.photo", 5, 3600)
    user_id = current_user.id
    expected_token_version = int(current_user.token_version or 0)
    # Release DB connection before external ImgBB upload.
    await asyncio.to_thread(db.close)
    photo_url = await _upload_image_to_imgbb(file)
    await asyncio.to_thread(
        _save_uploaded_photo_sync, db, user_id, expected_token_version, "photo", photo_url
    )
    return {"photo": photo_url}


@router.post("/me/car-photo")
async def upload_car_photo(
    file: UploadFile = File(...),
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Загружает фото автомобиля через сервер, не раскрывая ImgBB-ключ в браузере."""
    await enforce_user_limit(current_user.id, "user.car_photo", 5, 3600)
    user_id = current_user.id
    expected_token_version = int(current_user.token_version or 0)
    await asyncio.to_thread(db.close)
    car_photo_url = await _upload_image_to_imgbb(file)
    await asyncio.to_thread(
        _save_uploaded_photo_sync, db, user_id, expected_token_version, "car_photo", car_photo_url
    )
    return {"car_photo": car_photo_url}


@router.get("/me/trips", response_model=List[schemas.Trip])
def read_current_user_trips(
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
    statuses: Optional[str] = Query(None, max_length=120),
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Возвращает историю поездок пользователя (и как водителя, и как пассажира).

    ``statuses`` — необязательный список через запятую; ``limit``/``offset``
    дают страницы в порядке убывания ``date``, ``time`` и ``id``.
    """
    enforce_user_limit_sync(current_user.id, "user.trips.read", 120, 60)
    joined_trip_ids = select(models.TripRequest.trip_id).where(
        models.TripRequest.requester_id == current_user.id,
        models.TripRequest.status.in_(["accepted", "completed"]),
    )
    query = (
        db.query(models.Trip)
        .options(joinedload(models.Trip.user).defer(models.User.payment_details))
        .filter(
            or_(
                models.Trip.user_id == current_user.id,
                models.Trip.id.in_(joined_trip_ids),
            )
        )
    )
    if statuses:
        status_values = [value.strip() for value in statuses.split(",") if value.strip()]
        if status_values:
            query = query.filter(models.Trip.status.in_(status_values))
    return (
        query.order_by(
            models.Trip.date.desc().nulls_last(),
            models.Trip.time.desc().nulls_last(),
            models.Trip.id.desc(),
        )
        .offset(offset)
        .limit(limit)
        .all()
    )


@router.get("/me/active-trip")
def get_my_active_trip(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_user_limit_sync(current_user.id, "user.active_trip.read", 120, 60)
    today = get_bishkek_today_str()

    # 1. Сначала проверяем: является ли пользователь принятым пассажиром в активной поездке водителя
    # in_progress активна независимо от смены суток; active/matched/scheduled — на сегодня или без даты
    active_driver_filter = or_(
        models.Trip.status == "in_progress",
        (
            models.Trip.status.in_(["active", "matched", "scheduled"])
            & or_(models.Trip.date == today, models.Trip.date.is_(None))
        ),
    )
    accepted_pair = (
        db.query(models.TripRequest, models.Trip)
        .join(models.Trip, models.Trip.id == models.TripRequest.trip_id)
        .filter(
            models.TripRequest.requester_id == current_user.id,
            models.TripRequest.status == "accepted",
            active_driver_filter,
        )
        .order_by(
            case((models.Trip.status == "in_progress", 0), else_=1),
            models.TripRequest.id.desc(),
        )
        .first()
    )

    if accepted_pair:
        _, driver_trip = accepted_pair
        return {
            "found": True,
            "trip_id": driver_trip.id,
            "status": driver_trip.status,
            "role": "passenger",
            "my_role": "passenger",
            "is_driver": False,
            "origin": driver_trip.origin,
            "destination": driver_trip.destination,
            "time": driver_trip.time,
            "date": driver_trip.date,
            "seats": driver_trip.seats or 3,
            "driver_id": driver_trip.user_id,
        }

    # 2. Поездка, созданная самим пользователем (как водитель или пассажир в поиске)
    # in_progress активна независимо от смены суток; active/matched/scheduled — на сегодня или без даты
    trip = (
        db.query(models.Trip)
        .filter(
            models.Trip.user_id == current_user.id,
            or_(
                models.Trip.status == "in_progress",
                (
                    models.Trip.status.in_(["active", "matched", "scheduled"])
                    & or_(models.Trip.date == today, models.Trip.date.is_(None))
                ),
            ),
        )
        .order_by(
            case((models.Trip.status == "in_progress", 0), else_=1),
            models.Trip.id.desc(),
        )
        .first()
    )

    if trip:
        return {
            "found": True,
            "trip_id": trip.id,
            "status": trip.status,
            "role": trip.role,
            "my_role": trip.role,
            "is_driver": trip.role == "driver",
            "origin": trip.origin,
            "destination": trip.destination,
            "time": trip.time,
            "date": trip.date,
            "seats": trip.seats or 3,
        }

    return {"found": False}

def _verify_user_sync(db: Session, user: models.User) -> dict:
    locked_user = lock_current_user(db, user)
    if (
        not locked_user
        or (locked_user.phone or "").startswith("deleted_")
        or getattr(locked_user, "is_blocked", False)
    ):
        raise HTTPException(status_code=401, detail="Session has been revoked")
    if locked_user.is_verified:
        return {"status": "already_verified"}
    chat_id = auth_service.get_telegram_chat_id(locked_user.phone, db)
    if not chat_id:
        return {"status": "need_telegram"}
    locked_user.is_verified = True
    db.commit()
    db.refresh(locked_user)
    return {"status": "verified", "chat_id": chat_id, "name": locked_user.name}


@router.post("/me/verify")
async def verify_user(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Верификация аккаунта через Telegram.
    Если TelegramBinding есть — ставим is_verified=True сразу.
    Если нет — возвращаем ссылку на бота.
    """
    await enforce_user_limit(current_user.id, "user.verify", 5, 3600)
    result = await asyncio.to_thread(_verify_user_sync, db, current_user)
    await asyncio.to_thread(db.close)
    if result["status"] == "already_verified":
        return {"status": "already_verified"}
    if result["status"] == "verified":
        msg = (
            f"✅ *Аккаунт верифицирован!*\n\n"
            f"Привет, {auth_service.escape_telegram_markdown(result['name'])}! Твой аккаунт Birge теперь имеет значок ✅ на профиле.\n"
            f"Другие пользователи будут точно знать, что ты настоящий — это повышает доверие 🙏"
        )
        await auth_service.send_telegram_message(result["chat_id"], msg)
        return {"status": "verified", "message": "Аккаунт успешно верифицирован"}
    # Telegram не привязан — возвращаем ссылку на реального бота без PII в URL
    bot_url = auth_service.build_telegram_bot_url()
    return {
        "status": "need_telegram",
        "bot_url": bot_url,
        "message": (
            f"Откройте @{auth_service.TELEGRAM_BOT_USERNAME}, "
            "нажмите Start → «Поделиться номером» и запустите проверку снова"
        ),
    }


@router.get("/me/scheduled-trips")
def read_scheduled_trips(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Возвращает запланированные поездки пользователя (и как водителя, и как пассажира)."""
    enforce_user_limit_sync(current_user.id, "user.scheduled_trips.read", 120, 60)
    today_str = get_bishkek_today_str()
    user_id = current_user.id

    result = []

    # 1. Поездки где пользователь — ВОДИТЕЛЬ.
    # "matched" для будущей поездки означает «все места заняты», но поездка
    # остаётся запланированной и не должна исчезать из списка.
    driver_trips = db.query(models.Trip).filter(
        models.Trip.user_id == user_id,
        models.Trip.role == "driver",
        models.Trip.status.in_(["scheduled", "matched"]),
        models.Trip.date > today_str
    ).order_by(models.Trip.date, models.Trip.time).limit(100).all()

    # Bulk-загрузка пассажиров для всех поездок водителя (без N+1)
    driver_trip_ids = [t.id for t in driver_trips]
    accepted_by_trip: dict[int, list[models.TripRequest]] = {}
    passengers_map: dict[int, models.User] = {}
    if driver_trip_ids:
        accepted_reqs = db.query(models.TripRequest).filter(
            models.TripRequest.trip_id.in_(driver_trip_ids),
            models.TripRequest.status == "accepted",
        ).all()
        passenger_ids = {r.requester_id for r in accepted_reqs if r.requester_id}
        if passenger_ids:
            passengers_map = {
                u.id: u
                for u in db.query(models.User)
                .options(defer(models.User.payment_details))
                .filter(models.User.id.in_(passenger_ids))
                .all()
            }
        for r in accepted_reqs:
            accepted_by_trip.setdefault(r.trip_id, []).append(r)

    for trip in driver_trips:
        passengers = []
        for r in accepted_by_trip.get(trip.id, []):
            passenger_user = passengers_map.get(r.requester_id)
            if passenger_user:
                passengers.append({
                    "id": passenger_user.id,
                    "name": passenger_user.name,
                    "photo": passenger_user.photo,
                    "trust_rating": passenger_user.trust_rating,
                    "is_verified": passenger_user.is_verified,
                    "request_id": r.id,
                })
        result.append({
            "trip_id": trip.id,
            "role": "driver",
            "status": trip.status,
            "origin": trip.origin,
            "destination": trip.destination,
            "date": trip.date,
            "time": trip.time,
            "seats": trip.seats or 3,
            "seats_taken": trip.seats_taken or 0,
            "price_per_seat": trip.price_per_seat or 0,
            "price_negotiable": bool(trip.price_negotiable),
            "recurrence_days": trip.recurrence_days,
            "passengers": passengers,
            "driver": None,
        })

    # 2. Поездки где пользователь — ПАССАЖИР (принятые TripRequest для будущих поездок)
    accepted_requests = (
        db.query(models.TripRequest)
        .options(joinedload(models.TripRequest.driver).defer(models.User.payment_details))  # eager-load водителя без N+1
        .filter(
            models.TripRequest.requester_id == user_id,
            models.TripRequest.status == "accepted",
        )
        .order_by(models.TripRequest.id.desc())
        .limit(100)
        .all()
    )

    # Bulk-загрузка поездок водителей одним IN-запросом
    passenger_trip_ids = list({r.trip_id for r in accepted_requests if r.trip_id})
    passenger_trips_map: dict[int, models.Trip] = {}
    if passenger_trip_ids:
        passenger_trips_map = {
            t.id: t
            for t in db.query(models.Trip)
            .filter(models.Trip.id.in_(passenger_trip_ids))
            .all()
        }

    accepted_requester_trip_ids: set[int] = set()
    for req in accepted_requests:
        if req.requester_trip_id:
            accepted_requester_trip_ids.add(req.requester_trip_id)
        driver_trip = passenger_trips_map.get(req.trip_id)
        if not driver_trip:
            continue
        # Только будущие поездки, которые ещё не отменены и не завершены
        if driver_trip.status not in ("scheduled", "matched"):
            continue
        trip_date = driver_trip.date or ""
        if not trip_date or trip_date <= today_str:
            continue
        driver_user = req.driver  # уже загружен через joinedload
        result.append({
            "trip_id": req.trip_id,
            "requester_trip_id": req.requester_trip_id,
            "role": "passenger",
            "status": driver_trip.status,
            "origin": driver_trip.origin,
            "destination": driver_trip.destination,
            "date": driver_trip.date,
            "time": driver_trip.time,
            "seats": driver_trip.seats or 3,
            "seats_taken": driver_trip.seats_taken or 0,
            "price_per_seat": driver_trip.price_per_seat or 0,
            "price_negotiable": bool(driver_trip.price_negotiable),
            "recurrence_days": driver_trip.recurrence_days,
            "passengers": [],
            "driver": {
                "id": driver_user.id if driver_user else None,
                "name": driver_user.name if driver_user else "Водитель",
                "photo": driver_user.photo if driver_user else "",
                "trust_rating": driver_user.trust_rating if driver_user else None,
                "is_verified": driver_user.is_verified if driver_user else False,
                "car_model": driver_user.car_model if driver_user else None,
                "car_color": driver_user.car_color if driver_user else None,
                "car_plate": driver_user.car_plate if driver_user else None,
            } if driver_user else None,
        })

    # 2b. Будущие собственные поиски пассажира (ещё не принятые водителем),
    # чтобы пассажир видел и мог отменить их в разделе «Мои поездки».
    open_pax_query = db.query(models.Trip).filter(
        models.Trip.user_id == user_id,
        models.Trip.role == "passenger",
        models.Trip.status.in_(["active", "scheduled"]),
        models.Trip.date > today_str,
    )
    if accepted_requester_trip_ids:
        open_pax_query = open_pax_query.filter(
            ~models.Trip.id.in_(accepted_requester_trip_ids)
        )
    for pax_trip in open_pax_query.order_by(models.Trip.date, models.Trip.time).limit(100).all():
        result.append({
            "trip_id": pax_trip.id,
            "role": "passenger",
            "status": pax_trip.status,
            "origin": pax_trip.origin,
            "destination": pax_trip.destination,
            "date": pax_trip.date,
            "time": pax_trip.time,
            "seats": pax_trip.seats or 1,
            "seats_taken": 0,
            "price_per_seat": pax_trip.price_per_seat or 0,
            "price_negotiable": bool(pax_trip.price_negotiable),
            "recurrence_days": pax_trip.recurrence_days,
            "passengers": [],
            "driver": None,
        })

    # 3. Завершённые поездки: нужны в «Моих поездках» только для отзывов.
    # Показываем последние завершённые поездки и помечаем уже оценённых попутчиков.
    completed_rows: list[dict] = []
    review_trip_ids: set[int] = set()

    completed_driver_trips = (
        db.query(models.Trip)
        .filter(
            models.Trip.user_id == user_id,
            models.Trip.role == "driver",
            models.Trip.status == "completed",
        )
        .order_by(models.Trip.id.desc())
        .limit(_COMPLETED_TRIPS_LIMIT)
        .all()
    )
    completed_driver_ids = [t.id for t in completed_driver_trips]
    completed_reqs_by_trip: dict[int, list[models.TripRequest]] = {}
    completed_users_map: dict[int, models.User] = {}
    if completed_driver_ids:
        completed_reqs = (
            db.query(models.TripRequest)
            .filter(
                models.TripRequest.trip_id.in_(completed_driver_ids),
                models.TripRequest.status == "completed",
            )
            .order_by(models.TripRequest.id.asc())
            .all()
        )
        passenger_ids = {r.requester_id for r in completed_reqs if r.requester_id}
        if passenger_ids:
            completed_users_map = {
                u.id: u
                for u in db.query(models.User)
                .options(defer(models.User.payment_details))
                .filter(models.User.id.in_(passenger_ids))
                .all()
            }
        for r in completed_reqs:
            completed_reqs_by_trip.setdefault(r.trip_id, []).append(r)

    for trip in completed_driver_trips:
        passengers = []
        for r in completed_reqs_by_trip.get(trip.id, []):
            passenger_user = completed_users_map.get(r.requester_id)
            if not passenger_user:
                continue
            passengers.append({
                "id": passenger_user.id,
                "name": passenger_user.name,
                "photo": passenger_user.photo,
                "trust_rating": passenger_user.trust_rating,
                "is_verified": passenger_user.is_verified,
                "request_id": r.id,
                "reviewed": False,
            })
        if not passengers:
            # A completed trip without passengers has nobody to review.
            continue
        review_trip_ids.add(trip.id)
        completed_rows.append({
            "trip_id": trip.id,
            "role": "driver",
            "status": "completed",
            "origin": trip.origin,
            "destination": trip.destination,
            "date": trip.date,
            "time": trip.time,
            "seats": trip.seats or 3,
            "seats_taken": trip.seats_taken or 0,
            "price_per_seat": trip.price_per_seat or 0,
            "price_negotiable": bool(trip.price_negotiable),
            "recurrence_days": trip.recurrence_days,
            "passengers": passengers,
            "driver": None,
        })

    completed_requests = (
        db.query(models.TripRequest)
        .options(joinedload(models.TripRequest.driver).defer(models.User.payment_details))
        .filter(
            models.TripRequest.requester_id == user_id,
            models.TripRequest.status == "completed",
        )
        .order_by(models.TripRequest.id.desc())
        .limit(_COMPLETED_TRIPS_LIMIT)
        .all()
    )
    completed_driver_trip_ids = list({r.trip_id for r in completed_requests if r.trip_id})
    completed_driver_trips_map: dict[int, models.Trip] = {}
    if completed_driver_trip_ids:
        completed_driver_trips_map = {
            t.id: t
            for t in db.query(models.Trip)
            .filter(models.Trip.id.in_(completed_driver_trip_ids))
            .all()
        }

    seen_passenger_completed_trips: set[int] = set()
    for req in completed_requests:
        driver_trip = completed_driver_trips_map.get(req.trip_id)
        if not driver_trip or driver_trip.id in seen_passenger_completed_trips:
            continue
        driver_user = req.driver  # уже загружен через joinedload
        if not driver_user:
            continue
        seen_passenger_completed_trips.add(driver_trip.id)
        review_trip_ids.add(driver_trip.id)
        completed_rows.append({
            "trip_id": req.trip_id,
            "requester_trip_id": req.requester_trip_id,
            "role": "passenger",
            "status": "completed",
            "origin": driver_trip.origin,
            "destination": driver_trip.destination,
            "date": driver_trip.date,
            "time": driver_trip.time,
            "seats": driver_trip.seats or 3,
            "seats_taken": driver_trip.seats_taken or 0,
            "price_per_seat": driver_trip.price_per_seat or 0,
            "price_negotiable": bool(driver_trip.price_negotiable),
            "recurrence_days": driver_trip.recurrence_days,
            "passengers": [],
            "driver": {
                "id": driver_user.id,
                "name": driver_user.name,
                "photo": driver_user.photo,
                "trust_rating": driver_user.trust_rating,
                "is_verified": driver_user.is_verified,
                "car_model": driver_user.car_model,
                "car_color": driver_user.car_color,
                "car_plate": driver_user.car_plate,
                "reviewed": False,
            },
        })

    if review_trip_ids:
        reviewed_rows = (
            db.query(models.Review.trip_id, models.Review.user_id)
            .filter(
                models.Review.trip_id.in_(review_trip_ids),
                models.Review.author_id == user_id,
            )
            .all()
        )
        reviewed_pairs = {
            (int(trip_id), int(partner_id))
            for trip_id, partner_id in reviewed_rows
            if trip_id is not None and partner_id is not None
        }
        for row in completed_rows:
            for passenger in row.get("passengers") or []:
                passenger["reviewed"] = (
                    int(row["trip_id"]), int(passenger["id"])
                ) in reviewed_pairs
            driver = row.get("driver")
            if driver and driver.get("id") is not None:
                driver["reviewed"] = (
                    int(row["trip_id"]), int(driver["id"])
                ) in reviewed_pairs

    # Плановые поездки сортируем по дате; завершённые идут отдельным блоком.
    result.sort(key=lambda x: (x.get("date") or "", x.get("time") or ""))
    return result + completed_rows
