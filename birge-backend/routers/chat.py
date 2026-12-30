"""WebSocket trip chat."""
import asyncio
import json
import logging
import time
from typing import Optional

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy.orm import defer

import auth
import models
from database import SessionLocal
from push_service import schedule_push_to_user
from rate_limit import get_rate_limiter
from realtime import is_trip_participant, manager, publish_chat_message
from time_utils import get_bishkek_now
from trip_locks import list_trip_participant_ids, lock_user_rows, locked_user_is_current

logger = logging.getLogger("birge")

router = APIRouter(tags=["chat"])

# How often an idle socket re-checks that its session was not revoked.
WS_SESSION_CHECK_SECONDS = 20.0


def _connection_revoked(
    trip_int_id: int, user_id: int, ticket_version: Optional[int]
) -> Optional[str]:
    """Return a close reason when the session is revoked or trip access ends."""
    with SessionLocal() as db:
        user = (
            db.query(models.User)
            .options(defer(models.User.payment_details))
            .filter(models.User.id == user_id)
            .first()
        )
        if (
            not user
            or getattr(user, "is_blocked", False)
            or (user.phone or "").startswith("deleted_")
            or (ticket_version is not None and int(user.token_version or 0) != int(ticket_version))
        ):
            return "Session has been revoked"
        if not is_trip_participant(db, trip_int_id, user_id):
            return "Access denied to this trip chat"
        return None


def _authorize_ws_connection(trip_int_id: int, user_id: int, ticket: str) -> Optional[int]:
    """Validate WS user session, suspension flag, and trip participation."""
    with SessionLocal() as db:
        user = (
            db.query(models.User)
            .options(defer(models.User.payment_details))
            .filter(models.User.id == user_id)
            .first()
        )
        ticket_version = auth.get_token_version(ticket, "ws")
        if (
            not user
            or getattr(user, "is_blocked", False)
            or (user.phone or "").startswith("deleted_")
            or ticket_version is None
            or ticket_version != (user.token_version or 0)
        ):
            return None
        if not is_trip_participant(db, trip_int_id, user_id):
            return -1
        return int(ticket_version)


def _persist_chat_message(
    trip_int_id: int,
    user_id: int,
    text: str,
    timestamp: str,
    ticket_version: int,
) -> Optional[tuple[int, str, list[int]]]:
    """Store one chat message after locking and re-checking the sender row."""
    with SessionLocal() as db:
        sender = lock_user_rows(db, [user_id]).get(user_id)
        if (
            not locked_user_is_current(sender, ticket_version)
            or getattr(sender, "is_blocked", False)
        ):
            return None
        if not is_trip_participant(db, trip_int_id, user_id):
            return None
        sender_name = (sender.name or "Пользователь") if sender else "Пользователь"
        new_msg = models.ChatMessage(
            trip_id=trip_int_id,
            sender_id=user_id,
            text=text,
            timestamp=timestamp,
        )
        db.add(new_msg)
        db.flush()
        msg_id = new_msg.id
        recipient_ids = list_trip_participant_ids(db, trip_int_id, exclude_user_id=user_id)
        db.commit()
        return msg_id, sender_name, recipient_ids


@router.websocket("/ws/chat/{trip_id}/{user_id}")
async def websocket_endpoint(
    websocket: WebSocket,
    trip_id: str,
    user_id: int,
    ticket: Optional[str] = None,   # одноразовый ticket, не долгоживущий JWT
):
    """WebSocket чат поездки с короткоживущим ticket.

    Клиент подключается как:
        wss://host/ws/chat/{trip_id}/{user_id}?ticket=<ticket>
    Ticket проверяется до подключения; несовпадение user_id → закрытие 1008.
    """
    # --- Авторизация ticket ---
    if not ticket:
        await websocket.close(code=1008, reason="Ticket required")
        return

    try:
        trip_int_id = int(trip_id)
    except ValueError:
        await websocket.close(code=1008, reason="Invalid trip_id")
        return

    verified_user_id = auth.verify_ws_ticket(ticket, trip_int_id)
    if not verified_user_id or verified_user_id != user_id:
        await websocket.close(code=1008, reason="Invalid or forbidden ticket")
        return

    # Проверяем права доступа к чату поездки и актуальность сессии
    # (точечная сессия в threadpool, не блокирующая event loop).
    auth_result = await asyncio.to_thread(_authorize_ws_connection, trip_int_id, user_id, ticket)
    if auth_result is None:
        await websocket.close(code=1008, reason="Session has been revoked")
        return
    if auth_result < 0:
        await websocket.close(code=1008, reason="Access denied to this trip chat")
        return
    if not await asyncio.to_thread(auth.consume_ticket_jti, ticket, "ws"):
        await websocket.close(code=1008, reason="Ticket already used")
        return
    ticket_version = auth_result
    canonical_trip_id = str(trip_int_id)

    if not await manager.connect(websocket, canonical_trip_id, user_id):
        return
    last_session_check = time.monotonic()
    try:
        while True:
            try:
                data = await asyncio.wait_for(
                    websocket.receive_text(),
                    timeout=WS_SESSION_CHECK_SECONDS,
                )
            except asyncio.TimeoutError:
                revoke_reason = await asyncio.to_thread(
                    _connection_revoked, trip_int_id, user_id, ticket_version
                )
                last_session_check = time.monotonic()
                if revoke_reason:
                    await websocket.close(code=1008, reason=revoke_reason)
                    break
                await manager.refresh(websocket)
                continue

            if time.monotonic() - last_session_check >= WS_SESSION_CHECK_SECONDS:
                revoke_reason = await asyncio.to_thread(
                    _connection_revoked, trip_int_id, user_id, ticket_version
                )
                last_session_check = time.monotonic()
                if revoke_reason:
                    await websocket.close(code=1008, reason=revoke_reason)
                    break
                await manager.refresh(websocket)

            # Enforce rate limit and frame size before JSON parsing or DB checks so
            # malformed/oversized floods cannot stall the event loop or DB pool.
            if not await get_rate_limiter().hit(
                f"ws:chat:{user_id}:{trip_int_id}", 30, 60
            ):
                await websocket.send_text(json.dumps({"error": "rate_limited"}))
                continue

            if len(data) > 4096:
                await websocket.send_text(json.dumps({"error": "message_too_long"}))
                continue

            # Парсим JSON: ожидаем {"text": "привет"}
            try:
                msg_data = json.loads(data)
                text = (msg_data.get("text") or "").strip() if isinstance(msg_data, dict) else ""
            except (json.JSONDecodeError, AttributeError):
                text = str(data).strip()

            if not text:
                continue
            if len(text) > 1000:
                await websocket.send_text(json.dumps({"error": "message_too_long"}))
                continue

            timestamp = get_bishkek_now().strftime("%I:%M %p")

            # _persist_chat_message locks and validates sender token_version,
            # suspension status, and trip participation in one transaction.
            persisted = await asyncio.to_thread(
                _persist_chat_message,
                trip_int_id,
                user_id,
                text,
                timestamp,
                ticket_version,
            )
            last_session_check = time.monotonic()
            if persisted is None:
                await websocket.close(code=1008, reason="Session has been revoked")
                break
            await manager.refresh(websocket)
            msg_id, sender_name, recipient_ids = persisted

            # Рассылаем всем участникам комнаты
            response_data = {
                "id": msg_id,
                "text": text,
                "sender_id": user_id,
                "sender_name": sender_name,
                "timestamp": timestamp,
                "trip_id": trip_int_id,
            }
            await publish_chat_message(canonical_trip_id, json.dumps(response_data))
            preview = text if len(text) <= 80 else f"{text[:77]}..."
            for recipient_id in recipient_ids:
                schedule_push_to_user(
                    recipient_id,
                    title=f"Сообщение от {sender_name}",
                    message=preview,
                    url=f"/trips/{trip_int_id}",
                )

    except WebSocketDisconnect:
        pass
    except Exception as e:
        logger.warning(f"[WS] WebSocket error on trip {canonical_trip_id}, user {user_id}: {e}")
    finally:
        await manager.disconnect(websocket, canonical_trip_id)
