import asyncio
import hashlib
import hmac
import logging
import os
import secrets
import weakref
import httpx
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from typing import Optional
from urllib.parse import quote
import jwt
from sqlalchemy import case, func, or_

from auth_challenges import (  # noqa: F401
    LOGIN_CODE_TTL_SECONDS,
    TELEGRAM_CHALLENGE_TTL_SECONDS,
    attach_chat_to_challenge,
    cancel_challenge_for_chat,
    consume_login_code,
    hash_challenge_token,
    hash_login_code,
    issue_login_code,
    issue_telegram_challenge,
    lookup_telegram_challenge,
    purge_telegram_challenges,
    verify_challenge_for_chat,
)

logger = logging.getLogger("birge")

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# Берём секрет из переменной окружения.
# На Render: Settings → Environment → Add SECRET_KEY
_env_secret = os.environ.get("SECRET_KEY", "")
_IS_PRODUCTION = bool(os.environ.get("RENDER")) or os.environ.get("ENVIRONMENT", "").lower() == "production"
if not _env_secret:
    if _IS_PRODUCTION:
        raise RuntimeError("SECRET_KEY must be set in production")
    # Генерируем случайный ключ как временный fallback (сессии не переживут рестарт).
    # Это нормально для разработки, но недопустимо в продакшене.
    _env_secret = secrets.token_hex(32)
    logger.warning(
        "[Auth] SECRET_KEY is not set; using ephemeral development key "
        "(sessions will reset on restart)"
    )

SECRET_KEY: str = _env_secret
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.environ.get("ACCESS_TOKEN_EXPIRE_MINUTES", "60"))
REFRESH_TOKEN_EXPIRE_DAYS = int(os.environ.get("REFRESH_TOKEN_EXPIRE_DAYS", "30"))
# A short window where reusing the just-rotated token is a benign parallel
# refresh (another tab or an immediate retry), not a stolen-token replay.
REFRESH_REUSE_GRACE_SECONDS = int(os.environ.get("REFRESH_REUSE_GRACE_SECONDS", "10"))
TELEGRAM_BOT_USERNAME = (
    os.environ.get("TELEGRAM_BOT_USERNAME", "BirgeAuthBot").strip().lstrip("@")
    or "BirgeAuthBot"
)
APP_PUBLIC_URL = os.environ.get(
    "APP_PUBLIC_URL", "https://birge-professional.vercel.app"
).rstrip("/")

SMS_CODE_TTL_MINUTES = 5        # Код действителен 5 минут
SMS_RATE_LIMIT_SECONDS = 60     # Повторная отправка — не чаще 1 раза в 60 сек
_OTP_HASH_SECRET = os.environ.get("OTP_HASH_KEY", "").strip() or SECRET_KEY

# Telegram Bot (токен должен задаваться в переменных окружения Render / .env)
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_API_URL = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}" if TELEGRAM_BOT_TOKEN else ""



KG_OPERATOR_PREFIXES = {
    "55": "Mega", "99": "Mega",
    "77": "Beeline", "22": "Beeline",
    "70": "О!", "50": "О!",
    "88": "Salam",
}


def normalize_kg_phone(raw_phone: str) -> tuple[bool, str, str, str, str]:
    """
    Нормализует и валидирует кыргызский мобильный номер.
    Возвращает: (is_valid, phone_e164, phone_digits, phone_formatted, operator_name_or_error)
    """
    digits = "".join(filter(str.isdigit, raw_phone or ""))
    if not digits:
        return False, "", "", "", "Номер не указан."

    if len(digits) == 10 and digits.startswith("0"):
        digits = "996" + digits[1:]
    elif len(digits) == 9:
        digits = "996" + digits

    if len(digits) != 12 or not digits.startswith("996"):
        return False, "", "", "", "Номер должен содержать 9 цифр после кода страны (+996)."

    operator_code = digits[3:5]
    operator_name = KG_OPERATOR_PREFIXES.get(operator_code)
    if not operator_name:
        return (
            False, "", "", "",
            f"Неизвестный код оператора '{operator_code}'. Поддерживаются: Mega (55x, 99x), Beeline (77x, 22x), О! (70x, 50x), Salam (88x)."
        )

    phone_e164 = f"+{digits}"
    phone_formatted = f"+996 {digits[3:6]} {digits[6:9]} {digits[9:12]}"
    return True, phone_e164, digits, phone_formatted, operator_name


def _create_token(data: dict, token_type: str, expires_delta: timedelta):
    to_encode = data.copy()
    if "sub" in to_encode:
        to_encode["sub"] = str(to_encode["sub"])  # RFC 7519: sub claim MUST be a string
    to_encode.update({
        "exp": datetime.now(timezone.utc) + expires_delta,
        "typ": token_type,
    })
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def create_access_token(data: dict):
    return _create_token(data, "access", timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))


def create_refresh_token(data: dict, jti: Optional[str] = None):
    payload = data.copy()
    if jti:
        payload["jti"] = jti
    return _create_token(payload, "refresh", timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS))


def get_refresh_payload(token: str) -> Optional[dict]:
    """Return validated refresh claims, including the rotation JTI."""
    return _decode_payload(token, "refresh")


def get_refresh_jti(token: str) -> Optional[str]:
    payload = get_refresh_payload(token)
    jti = payload.get("jti") if payload else None
    return jti if isinstance(jti, str) and jti else None


def hash_refresh_jti(jti: str) -> str:
    return hashlib.sha256(jti.encode("utf-8")).hexdigest()


def purge_refresh_sessions(db, user_id: Optional[int] = None, now: Optional[datetime] = None) -> int:
    """Delete expired refresh sessions.

    Consumed rows survive until they expire: they are what lets a replay of
    an old JTI revoke its whole token family.
    """
    from models import RefreshSession

    now = now or datetime.now(timezone.utc)
    query = db.query(RefreshSession).filter(RefreshSession.expires_at < now)
    if user_id is not None:
        query = query.filter(RefreshSession.user_id == user_id)
    return query.delete(synchronize_session="fetch")


def issue_refresh_token(user, db, family_id: Optional[str] = None) -> str:
    """Issue a refresh token and persist its one-time JTI hash."""
    from models import RefreshSession

    # Keep the per-user session table bounded; expired rows are removed.
    purge_refresh_sessions(db, user_id=user.id)

    jti = secrets.token_urlsafe(32)
    token = create_refresh_token(
        {"sub": str(user.id), "ver": int(user.token_version or 0)},
        jti=jti,
    )
    db.add(
        RefreshSession(
            user_id=user.id,
            jti_hash=hash_refresh_jti(jti),
            family_id=family_id or secrets.token_urlsafe(16),
            expires_at=datetime.now(timezone.utc) + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS),
        )
    )
    return token


def rotate_refresh_token(token: str, user, db) -> Optional[str]:
    """Consume a refresh JTI and issue its replacement.

    Returns None when the token is invalid, expired or revoked. Reusing the
    just-rotated token within REFRESH_REUSE_GRACE_SECONDS is a parallel refresh
    or retry and gets its own branch of the family. After that window a replay
    is treated as theft: every refresh session is dropped and the user-wide
    token version is bumped, which revokes already issued access tokens too.
    """
    from models import PushDeviceToken, PushSubscription, RefreshSession

    jti = get_refresh_jti(token)
    if not jti:
        return None
    now = datetime.now(timezone.utc)
    session = (
        db.query(RefreshSession)
        .filter(
            RefreshSession.jti_hash == hash_refresh_jti(jti),
            RefreshSession.user_id == user.id,
        )
        .with_for_update()
        .first()
    )
    if not session:
        return None
    if session.used_at is not None:
        used_at = session.used_at
        if used_at.tzinfo is None:
            used_at = used_at.replace(tzinfo=timezone.utc)
        if now - used_at <= timedelta(seconds=REFRESH_REUSE_GRACE_SECONDS):
            # A second tab or an immediate retry can present the same token
            # while the first rotation is still fresh. Give it one extra
            # branch of the same family instead of logging the user out
            # everywhere; further duplicates are ignored.
            family_id = session.family_id or secrets.token_urlsafe(16)
            active_in_family = (
                db.query(RefreshSession)
                .filter(
                    RefreshSession.user_id == user.id,
                    RefreshSession.family_id == family_id,
                    RefreshSession.revoked_at.is_(None),
                )
                .count()
            )
            if active_in_family <= 1:
                session.family_id = family_id
                return issue_refresh_token(user, db, family_id=family_id)
            return None
        # Access tokens only carry the user-wide version, so bumping it is
        # the smallest way to kill the stolen one immediately. The cost is a
        # forced re-login on every device, which is the right response to a
        # confirmed refresh-token replay.
        from models import LoginCode

        user.token_version = int(user.token_version or 0) + 1
        db.query(RefreshSession).filter(
            RefreshSession.user_id == user.id
        ).delete(synchronize_session=False)
        db.query(LoginCode).filter(
            LoginCode.user_id == user.id
        ).delete(synchronize_session=False)
        db.query(PushSubscription).filter(
            PushSubscription.user_id == user.id
        ).delete(synchronize_session=False)
        db.query(PushDeviceToken).filter(
            PushDeviceToken.user_id == user.id
        ).delete(synchronize_session=False)
        return None
    if session.revoked_at is not None:
        return None
    expires_at = session.expires_at
    if expires_at is not None and expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at is None or expires_at < now:
        session.revoked_at = now
        return None
    if not session.family_id:
        # Legacy row: start a family now so replay detection still covers
        # the token that replaces it.
        session.family_id = secrets.token_urlsafe(16)
    session.used_at = now
    session.revoked_at = now
    return issue_refresh_token(user, db, family_id=session.family_id)


def _decode_payload(token: str, expected_type: str) -> Optional[dict]:
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        # Токены, выданные до разделения access/refresh, не имеют claim typ.
        token_type = payload.get("typ", "access")
        if token_type != expected_type:
            return None
        if payload.get("sub") is None:
            return None
        return payload
    except (jwt.InvalidTokenError, ValueError, TypeError):
        return None


def _decode_token(token: str, expected_type: str) -> Optional[int]:
    payload = _decode_payload(token, expected_type)
    if payload is None:
        return None
    try:
        return int(payload["sub"])
    except (TypeError, ValueError):
        return None


def verify_token(token: str) -> Optional[int]:
    """Проверяет access-токен и возвращает user_id."""
    return _decode_token(token, "access")


def verify_refresh_token(token: str) -> Optional[int]:
    """Проверяет refresh-токен и возвращает user_id."""
    return _decode_token(token, "refresh")


def _ensure_utc(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def find_user_by_phone(
    db,
    phone_e164: str,
    phone_formatted: str = "",
    phone_digits: str = "",
):
    """Look up a User by indexed phone or normalized digits without suffix LIKE scans."""
    from models import User, normalize_phone_digits

    canonical = normalize_phone_digits(phone_digits or phone_e164 or phone_formatted)
    clauses = []
    if canonical:
        clauses.append(User.phone_normalized == canonical)
    if phone_e164:
        clauses.append(User.phone == phone_e164)
    if phone_formatted:
        clauses.append(User.phone == phone_formatted)
    if phone_digits:
        clauses.append(User.phone == phone_digits)
    if not clauses:
        return None
    expr = clauses[0]
    for clause in clauses[1:]:
        expr = expr | clause
    return db.query(User).filter(expr).first()


def build_telegram_bot_url(start_payload: Optional[str] = None) -> str:
    """Build the public t.me link for the auth bot, optionally with /start payload."""
    base = f"https://t.me/{TELEGRAM_BOT_USERNAME}"
    if not start_payload:
        return base
    return f"{base}?start={quote(start_payload, safe='')}"


def build_login_url(code: str) -> str:
    """Build the frontend magic link for a one-time code."""
    return f"{APP_PUBLIC_URL}/?code={quote(code, safe='')}"


def is_token_version_current(db, user_id: int, version: Optional[int]) -> bool:
    """True when a long-lived stream still matches the user's session version."""
    from models import User

    if version is None:
        return False
    current = db.query(User.token_version).filter(User.id == user_id).scalar()
    return current is not None and int(current or 0) == int(version)


def get_token_version(token: str, expected_type: str = "access") -> Optional[int]:
    """Возвращает версию сессии из токена; старые токены считаются версией 0."""
    payload = _decode_payload(token, expected_type)
    if payload is None:
        return None
    try:
        version = int(payload.get("ver", 0))
    except (TypeError, ValueError):
        return None
    return version if version >= 0 else None


from collections import OrderedDict
import threading
import time as _time

WS_TICKET_EXPIRE_SECONDS = 60
SSE_TICKET_EXPIRE_SECONDS = 60
_TICKET_CONSUME_TTL_SECONDS = 65
_TICKET_CONSUME_MAX_ENTRIES = 16384
_consumed_ticket_jtis: OrderedDict[str, float] = OrderedDict()
_consumed_tickets_lock = threading.Lock()


def reset_consumed_tickets() -> None:
    """Clear process-local consumed ticket cache (tests)."""
    with _consumed_tickets_lock:
        _consumed_ticket_jtis.clear()


def consume_ticket_jti(token: str, expected_typ: str) -> bool:
    """Atomically mark a WS/SSE ticket jti as used once; fail closed if Redis errors."""
    payload = _decode_payload(token, expected_typ)
    if payload is None:
        return False
    jti = payload.get("jti")
    if not isinstance(jti, str) or not jti:
        return False

    from config import REDIS_URL
    from rate_limit import get_rate_limiter

    if REDIS_URL:
        limiter = get_rate_limiter()
        try:
            client = limiter.get_active_client()
            if client is None:
                return False
            claimed = client.set(
                f"birge:ticket:{expected_typ}:{jti}",
                "1",
                nx=True,
                ex=_TICKET_CONSUME_TTL_SECONDS,
            )
            return bool(claimed)
        except Exception as exc:
            limiter.mark_redis_failed(exc, "TicketConsume")
            return False

    now = _time.monotonic()
    key = f"{expected_typ}:{jti}"
    with _consumed_tickets_lock:
        if len(_consumed_ticket_jtis) > 4096:
            expired = [k for k, exp in _consumed_ticket_jtis.items() if exp <= now]
            for k in expired:
                _consumed_ticket_jtis.pop(k, None)
        while len(_consumed_ticket_jtis) >= _TICKET_CONSUME_MAX_ENTRIES:
            _consumed_ticket_jtis.popitem(last=False)
        exp = _consumed_ticket_jtis.get(key)
        if exp is not None and exp > now:
            return False
        _consumed_ticket_jtis[key] = now + _TICKET_CONSUME_TTL_SECONDS
        _consumed_ticket_jtis.move_to_end(key)
        return True


def create_ws_ticket(user_id: int, trip_id: int, token_version: int = 0) -> str:
    """Одноразовый короткоживущий ticket для WebSocket-подключения."""
    return _create_token(
        {
            "sub": str(user_id),
            "trip_id": int(trip_id),
            "ver": int(token_version),
            "jti": secrets.token_hex(16),
        },
        "ws",
        timedelta(seconds=WS_TICKET_EXPIRE_SECONDS),
    )


def verify_ws_ticket(token: str, trip_id: int) -> Optional[int]:
    """Проверяет ticket и привязку к конкретной поездке."""
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        if payload.get("typ") != "ws":
            return None
        if int(payload.get("trip_id", -1)) != int(trip_id):
            return None
        user_id_str = payload.get("sub")
        return int(user_id_str) if user_id_str is not None else None
    except (jwt.InvalidTokenError, ValueError, TypeError):
        return None


def create_sse_ticket(
    user_id: int,
    stream: str,
    target_id: int,
    token_version: int = 0,
) -> str:
    """Одноразовый короткоживущий ticket для одного SSE-стрима пользователя."""
    return _create_token(
        {
            "sub": str(user_id),
            "stream": stream,
            "target_id": int(target_id),
            "ver": int(token_version),
            "jti": secrets.token_hex(16),
        },
        "sse",
        timedelta(seconds=SSE_TICKET_EXPIRE_SECONDS),
    )


def verify_sse_ticket(token: str, stream: str, target_id: int) -> Optional[int]:
    """Проверяет SSE-ticket: пользователь, стрим и target_id должны совпасть."""
    payload = _decode_payload(token, "sse")
    if payload is None:
        return None
    if payload.get("stream") != stream:
        return None
    try:
        if int(payload.get("target_id", -1)) != int(target_id):
            return None
        return int(payload["sub"])
    except (TypeError, ValueError):
        return None


# ---------- Telegram: найти chat_id по номеру телефона ----------

def _phone_digits(raw_phone: Optional[str]) -> str:
    return "".join(ch for ch in str(raw_phone or "") if ch.isdigit())


def _telegram_phone_key(raw_phone: Optional[str]) -> str:
    from models import normalize_phone_digits

    canonical = normalize_phone_digits(raw_phone)
    if not canonical:
        return ""
    digits = _phone_digits(raw_phone)
    return digits[-9:] if len(digits) >= 9 else canonical


def find_telegram_bindings_by_phone(phone: str, db) -> list:
    """Return all TelegramBinding rows matching one phone key.

    Full numbers match by their last 9 digits across both stored fields, so
    legacy formats are handled without mutating rows.
    """
    from models import TelegramBinding, normalize_phone_digits

    raw_phone = (phone or "").strip()
    key = _telegram_phone_key(raw_phone)
    if not key:
        return []
    canonical = normalize_phone_digits(raw_phone)
    variants = {v for v in (canonical, key, f"0{key}" if len(key) == 9 else "") if v}
    clauses = [
        TelegramBinding.phone == raw_phone,
        TelegramBinding.phone_normalized.in_(variants),
        # Rows missing phone_normalized are empty after migration b7d4e9f2a6c1
        # in production; keep this check only for unmigrated legacy records.
        TelegramBinding.phone_normalized.is_(None),
    ]
    rows = db.query(TelegramBinding).filter(or_(*clauses)).all()
    matches = [
        row
        for row in rows
        if key in {
            _telegram_phone_key(row.phone_normalized),
            _telegram_phone_key(row.phone),
        }
    ]
    matches.sort(
        key=lambda row: (
            normalize_phone_digits(row.phone_normalized) != canonical,
            normalize_phone_digits(row.phone) != canonical,
            row.id or 0,
        )
    )
    return matches


def get_telegram_chat_id(phone: str, db) -> Optional[int]:
    """Ищет Telegram chat_id по нормализованному или legacy-номеру телефона."""
    from models import TelegramBinding

    phone_digits = _phone_digits(phone)
    if not phone_digits:
        return None

    bindings = find_telegram_bindings_by_phone(phone, db)
    if bindings:
        return bindings[0].chat_id

    # Fallback на Render для локальной разработки (когда webhook Telegram приходит на прод)
    render_url = os.environ.get("RENDER_EXTERNAL_URL", "").rstrip("/")
    internal_secret = os.environ.get("INTERNAL_SYNC_SECRET", "")
    internal_enabled = os.environ.get("INTERNAL_SYNC_ENABLED", "").lower() == "true"
    is_prod = bool(os.environ.get("RENDER")) or os.environ.get("ENVIRONMENT", "").lower() == "production"

    if not is_prod and internal_enabled and render_url and internal_secret:
        try:
            import urllib.request, json
            req = urllib.request.Request(
                f"{render_url}/internal/get-binding?phone={phone_digits}",
                headers={"X-Internal-Sync-Secret": internal_secret},
            )
            with urllib.request.urlopen(req, timeout=3.0) as resp:
                if resp.status == 200:
                    data = json.loads(resp.read().decode("utf-8"))
                    if data.get("found") and data.get("chat_id"):
                        remote_chat_id = int(data["chat_id"])
                        new_b = TelegramBinding(
                            phone=data.get("phone") or phone,
                            phone_normalized=data.get("phone_normalized") or phone_digits,
                            chat_id=remote_chat_id,
                        )
                        db.add(new_b)
                        try:
                            db.commit()
                        except Exception:
                            db.rollback()
                        return remote_chat_id
        except Exception:
            pass

    return None


_TELEGRAM_MD_ESCAPE_CHARS = ("\\", "_", "*", "`", "[")


def escape_telegram_markdown(value: Optional[str]) -> str:
    """Escape dynamic text for Telegram legacy Markdown parse_mode."""
    text = str(value or "")
    for ch in _TELEGRAM_MD_ESCAPE_CHARS:
        text = text.replace(ch, f"\\{ch}")
    return text


async def send_telegram_code(chat_id: int, code: str) -> bool:
    """Отправляет код верификации через Telegram Bot."""
    if not TELEGRAM_BOT_TOKEN:
        return False
    message = (
        f"🔐 *Ваш код для входа в Birge:*\n\n"
        f"➡️ `{code}`\n\n"
        f"_Код действителен 5 минут. Не передавайте его никому._"
    )
    return await send_telegram_message(chat_id, message)


_LAST_TELEGRAM_PERMANENT_ERROR: ContextVar[bool] = ContextVar(
    "birge_last_telegram_permanent_error", default=False
)
_LAST_TELEGRAM_RETRY_AFTER: ContextVar[Optional[float]] = ContextVar(
    "birge_last_telegram_retry_after", default=None
)
_telegram_http_clients: weakref.WeakKeyDictionary[object, httpx.AsyncClient] = (
    weakref.WeakKeyDictionary()
)


def _get_telegram_http_client() -> httpx.AsyncClient:
    loop = asyncio.get_running_loop()
    client = _telegram_http_clients.get(loop)
    if client is None or client.is_closed:
        client = httpx.AsyncClient(
            timeout=10.0,
            limits=httpx.Limits(max_connections=15, max_keepalive_connections=10),
        )
        _telegram_http_clients[loop] = client
    return client


async def close_telegram_client() -> None:
    """Close the shared Telegram HTTP client bound to the current event loop."""
    loop = asyncio.get_running_loop()
    client = _telegram_http_clients.pop(loop, None)
    if client is not None and not client.is_closed:
        await client.aclose()


def consume_telegram_permanent_error() -> bool:
    """Return True if the preceding send_telegram_message call failed permanently (400/403)."""
    val = _LAST_TELEGRAM_PERMANENT_ERROR.get()
    _LAST_TELEGRAM_PERMANENT_ERROR.set(False)
    return val


def consume_telegram_retry_after() -> Optional[float]:
    """Return seconds requested by Telegram HTTP 429 retry_after (clamped 1..120s)."""
    val = _LAST_TELEGRAM_RETRY_AFTER.get()
    _LAST_TELEGRAM_RETRY_AFTER.set(None)
    return val


def _extract_telegram_retry_after(resp: httpx.Response) -> float:
    raw: Optional[float] = None
    try:
        body = resp.json()
        params = body.get("parameters") if isinstance(body, dict) else None
        if isinstance(params, dict) and params.get("retry_after") is not None:
            raw = float(params["retry_after"])
    except (ValueError, TypeError):
        raw = None
    if raw is None:
        header_val = resp.headers.get("Retry-After")
        if header_val is not None:
            try:
                raw = float(header_val.strip())
            except ValueError:
                raw = None
    if raw is None:
        return 5.0
    return max(1.0, min(120.0, raw))


async def send_telegram_message(
    chat_id: int | str,
    text: str,
    reply_markup: Optional[dict] = None
) -> bool:
    """Отправляет сообщение через Telegram Bot с поддержкой Markdown и клавиатуры."""
    _LAST_TELEGRAM_PERMANENT_ERROR.set(False)
    _LAST_TELEGRAM_RETRY_AFTER.set(None)
    token = TELEGRAM_BOT_TOKEN
    if not token:
        logger.warning("[Telegram] TELEGRAM_BOT_TOKEN is not configured")
        return False
    api_url = f"https://api.telegram.org/bot{token}"
    try:
        payload: dict = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "Markdown",
        }
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup

        client = _get_telegram_http_client()
        resp = await client.post(f"{api_url}/sendMessage", json=payload)
        if resp.status_code == 200 and resp.json().get("ok", False):
            return True
        if resp.status_code in (400, 403):
            _LAST_TELEGRAM_PERMANENT_ERROR.set(True)
        elif resp.status_code == 429:
            retry_after = _extract_telegram_retry_after(resp)
            _LAST_TELEGRAM_RETRY_AFTER.set(retry_after)
            logger.warning("[Telegram] Rate limited (429); retry_after=%.1fs", retry_after)
        return False
    except Exception as e:
        # Telegram/client errors may include the request URL with the bot token.
        logger.warning("[Telegram] Delivery error: %s", type(e).__name__)
        return False


async def answer_telegram_callback(
    callback_query_id: str,
    text: Optional[str] = None,
) -> bool:
    """Acknowledge an inline keyboard button press so Telegram clears the spinner."""
    token = TELEGRAM_BOT_TOKEN
    if not token or not callback_query_id:
        return False
    api_url = f"https://api.telegram.org/bot{token}"
    try:
        payload: dict = {"callback_query_id": callback_query_id}
        if text:
            payload["text"] = text
        client = _get_telegram_http_client()
        resp = await client.post(f"{api_url}/answerCallbackQuery", json=payload, timeout=5.0)
        return resp.status_code == 200 and resp.json().get("ok", False)
    except Exception as e:
        logger.warning("[Telegram] Callback ack error: %s", type(e).__name__)
        return False


# ---------- SMS через БД ----------

def hash_sms_code(phone: str, code: str) -> str:
    """HMAC-SHA256 OTP; the plaintext code never reaches the database."""
    message = f"{phone}:{code}".encode("utf-8")
    return hmac.new(_OTP_HASH_SECRET.encode("utf-8"), message, hashlib.sha256).hexdigest()


def save_sms_code(phone: str, code: str, db):
    """
    Сохраняет или обновляет SMS-код в БД.
    Возвращает (True, None) при успехе или (False, error_message) при rate limit.
    """
    from sqlalchemy.exc import IntegrityError

    from models import SmsCode

    now = datetime.now(timezone.utc)
    # The unique phone index closes the select-then-insert race. A concurrent
    # insert loses with IntegrityError; retrying reads the winner's row and
    # applies the same rate-limit decision.
    for attempt in range(2):
        existing = (
            db.query(SmsCode)
            .filter(SmsCode.phone == phone)
            .with_for_update()
            .first()
        )

        if existing:
            # Rate limiting: не чаще одного раза в SMS_RATE_LIMIT_SECONDS
            if existing.last_sent_at:
                last_sent = existing.last_sent_at
                if last_sent.tzinfo is None:
                    last_sent = last_sent.replace(tzinfo=timezone.utc)
                seconds_since = (now - last_sent).total_seconds()
                if seconds_since < SMS_RATE_LIMIT_SECONDS:
                    wait = int(SMS_RATE_LIMIT_SECONDS - seconds_since)
                    return False, f"Подождите {wait} сек. перед повторной отправкой"

            existing.code = hash_sms_code(phone, code)
            existing.expires_at = now + timedelta(minutes=SMS_CODE_TTL_MINUTES)
            existing.last_sent_at = now
            existing.is_used = False
            existing.attempts = 0  # Сбрасываем счётчик неверных попыток при новом коде
        else:
            db.add(SmsCode(
                phone=phone,
                code=hash_sms_code(phone, code),
                expires_at=now + timedelta(minutes=SMS_CODE_TTL_MINUTES),
                last_sent_at=now,
                is_used=False,
                attempts=0,
            ))

        try:
            db.commit()
            return True, None
        except IntegrityError:
            db.rollback()
            if attempt == 1:
                return False, "Не удалось сохранить код. Повторите попытку."

    return False, "Не удалось сохранить код. Повторите попытку."


def verify_sms_code(phone: str, code: str, db) -> bool:
    """
    Проверяет SMS-код из БД с защитой от перебора (Brute-force).
    Лимит: максимум 5 неверных попыток ввода.
    После успешной проверки атомарно помечает код как использованный.
    """
    from models import SmsCode

    now = datetime.now(timezone.utc)
    entry = (
        db.query(SmsCode)
        .filter(SmsCode.phone == phone)
        .with_for_update()
        .populate_existing()
        .first()
    )

    if not entry:
        return False
    if entry.is_used:
        return False

    # Проверяем лимит попыток
    current_attempts = getattr(entry, "attempts", 0) or 0
    if current_attempts >= 5:
        db.query(SmsCode).filter(SmsCode.id == entry.id).update(
            {SmsCode.is_used: True},
            synchronize_session=False,
        )
        db.commit()
        db.expire(entry)
        return False

    # Нормализуем expires_at: если naive — считаем UTC
    exp = entry.expires_at
    if exp is not None and exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    if exp is None or exp < now:
        return False  # Код устарел

    expected = hash_sms_code(phone, code)
    if not entry.code or not hmac.compare_digest(entry.code, expected):
        # Атомарный инкремент: параллельные неверные попытки не теряются и не обходят лимит.
        next_attempts = func.coalesce(SmsCode.attempts, 0) + 1
        db.query(SmsCode).filter(
            SmsCode.id == entry.id,
            SmsCode.is_used.is_(False),
            func.coalesce(SmsCode.attempts, 0) < 5,
        ).update(
            {
                SmsCode.attempts: next_attempts,
                SmsCode.is_used: case((next_attempts >= 5, True), else_=False),
            },
            synchronize_session=False,
        )
        db.commit()
        db.expire(entry)
        return False

    # Атомарное погашение: только один параллельный запрос может принять код.
    claimed = (
        db.query(SmsCode)
        .filter(
            SmsCode.id == entry.id,
            SmsCode.is_used.is_(False),
            func.coalesce(SmsCode.attempts, 0) < 5,
            SmsCode.code == expected,
        )
        .update({SmsCode.is_used: True}, synchronize_session=False)
    )
    db.commit()
    db.expire(entry)
    return claimed == 1


# ---------- Резервный пароль (AUD-017 Level 2) ----------

_PASSWORD_SCHEME = "pbkdf2_sha256"
_PASSWORD_ITERATIONS = 600_000
_DUMMY_PASSWORD_SALT = b"birge_dummy_timing_salt_v1"
_DUMMY_PASSWORD_DIGEST = hashlib.pbkdf2_hmac(
    "sha256",
    b"birge-constant-time-dummy-password",
    _DUMMY_PASSWORD_SALT,
    _PASSWORD_ITERATIONS,
).hex()


def validate_password_strength(password: str) -> Optional[str]:
    """Validate backup password complexity and return an error message or None."""
    if not isinstance(password, str) or password != password.strip():
        return "Пароль не должен начинаться или заканчиваться пробелами"
    if len(password) < 8:
        return "Пароль должен содержать минимум 8 символов"
    if len(password) > 128:
        return "Пароль слишком длинный (максимум 128 символов)"
    has_letter = any(ch.isalpha() for ch in password)
    has_digit = any(ch.isdigit() for ch in password)
    if not (has_letter and has_digit):
        return "Пароль должен содержать хотя бы одну букву и одну цифру"
    return None


def hash_password(password: str) -> str:
    """Hash a backup password with PBKDF2-HMAC-SHA256 and a random 16-byte salt."""
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        _PASSWORD_ITERATIONS,
    )
    return f"{_PASSWORD_SCHEME}${_PASSWORD_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored_hash: Optional[str]) -> bool:
    """Verify a password in near-constant time, even when no hash is stored."""
    if not stored_hash or not isinstance(password, str):
        hashlib.pbkdf2_hmac(
            "sha256",
            (password or "").encode("utf-8"),
            _DUMMY_PASSWORD_SALT,
            _PASSWORD_ITERATIONS,
        )
        return False

    parts = stored_hash.split("$")
    if len(parts) != 4 or parts[0] != _PASSWORD_SCHEME:
        hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            _DUMMY_PASSWORD_SALT,
            _PASSWORD_ITERATIONS,
        )
        return False

    try:
        iterations = int(parts[1])
        salt = bytes.fromhex(parts[2])
        expected_hex = parts[3]
    except ValueError:
        return False

    if iterations < 100_000 or not salt or not expected_hex:
        return False

    candidate = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        iterations,
    ).hex()
    return hmac.compare_digest(candidate, expected_hex)


