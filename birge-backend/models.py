from sqlalchemy import Boolean, CheckConstraint, Column, ForeignKey, Index, Integer, String, Float, DateTime, BigInteger, Text, text
from sqlalchemy.orm import relationship, validates
from sqlalchemy.types import TypeDecorator
from database import Base
from datetime import datetime, timezone
from pii_crypto import decrypt_if_needed, encrypt_if_needed


def _utc_now_naive() -> datetime:
    """Return current UTC time as a naive datetime matching existing DateTime columns."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def normalize_phone_digits(raw_phone: str | None) -> str | None:
    """Canonical digits-only phone key for indexed lookup (None for empty/deleted)."""
    if not raw_phone:
        return None
    text_val = str(raw_phone).strip()
    if not text_val or text_val.startswith("deleted_"):
        return None
    digits = "".join(ch for ch in text_val if ch.isdigit())
    if not digits:
        return None
    if len(digits) == 10 and digits.startswith("0"):
        digits = "996" + digits[1:]
    elif len(digits) == 9:
        digits = "996" + digits
    return digits[:32]


class EncryptedString(TypeDecorator):
    """Transparently encrypt payment PII while keeping the existing VARCHAR schema."""

    impl = String
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return encrypt_if_needed(value)

    def process_result_value(self, value, dialect):
        return decrypt_if_needed(value)

class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        # Verified email is a linking key between phone and OAuth sign-in.
        # Multiple NULLs are allowed, so phone-only accounts are unaffected.
        Index(
            "uq_users_email", "email", unique=True
        ),
        Index(
            "uq_users_phone_normalized",
            "phone_normalized",
            unique=True,
            sqlite_where=text("phone_normalized IS NOT NULL"),
            postgresql_where=text("phone_normalized IS NOT NULL"),
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, index=True)
    phone = Column(String, unique=True, index=True)
    phone_normalized = Column(String(32), nullable=True)
    photo = Column(String, default="")
    trust_rating = Column(Float, default=5.0)
    is_verified = Column(Boolean, default=False)
    trips_today = Column(Integer, default=0)
    registered_since = Column(String, default="2024")
    last_trip_date = Column(String) # For daily reset: 'YYYY-MM-DD'
    # Incrementing this value revokes every access/refresh token of the user.
    token_version = Column(Integer, nullable=False, default=0, server_default=text("0"))

    car_model = Column(String)
    car_color = Column(String)
    car_plate = Column(String)
    car_photo = Column(String, nullable=True)
    bio = Column(Text, nullable=True)
    whatsapp_phone = Column(String(32), nullable=True)
    telegram_username = Column(String(64), nullable=True)
    instagram_handle = Column(String(64), nullable=True)
    show_socials_in_profile = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    payment_bank = Column(String(80))
    payment_details = Column(EncryptedString)
    password_hash = Column(String(255), nullable=True)
    # Verified provider email, used to link OAuth sign-in to an existing account.
    email = Column(String(255), nullable=True)
    is_blocked = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    late_cancellations = Column(Integer, nullable=False, default=0, server_default=text("0"))

    trips = relationship("Trip", back_populates="user")
    reviews = relationship("Review", foreign_keys="[Review.user_id]", back_populates="user")

    @validates("phone")
    def _sync_phone_normalized(self, _key: str, value: str | None) -> str | None:
        self.phone_normalized = normalize_phone_digits(value)
        return value

    @property
    def has_password(self) -> bool:
        return bool(self.password_hash)


class OAuthIdentity(Base):
    """A provider identity attached to a Birge account.

    A separate row per (provider, subject) allows one account to link both
    Google and Apple, and makes the unique constraint precise instead of
    overwriting a single pair of columns on ``users``.
    """

    __tablename__ = "oauth_identities"
    __table_args__ = (
        # One identity per provider per account; also the index for user lookups.
        Index("uq_oauth_identities_user_provider", "user_id", "provider", unique=True),
        Index("uq_oauth_identities_provider_subject", "provider", "subject", unique=True),
    )

    id = Column(Integer, primary_key=True)
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    provider = Column(String(20), nullable=False)
    subject = Column(String(255), nullable=False)
    email = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=_utc_now_naive, nullable=False)


class Trip(Base):
    __tablename__ = "trips"
    __table_args__ = (
        Index("ix_trips_status_date_role", "status", "date", "role"),
        Index("ix_trips_route_lookup", "role", "origin", "destination", "date"),
        Index("ix_trips_user_status", "user_id", "status"),
        Index(
            "ix_trips_open_feed",
            "role",
            "date",
            "time",
            sqlite_where=text("status IN ('active', 'scheduled')"),
            postgresql_where=text("status IN ('active', 'scheduled')"),
        ),
        Index(
            "ix_trips_reminder_pending",
            "status",
            "date",
            sqlite_where=text("reminder_sent = false AND status IN ('active', 'scheduled', 'matched')"),
            postgresql_where=text("reminder_sent = false AND status IN ('active', 'scheduled', 'matched')"),
        ),
        CheckConstraint(
            "seats IS NULL OR (seats >= 1 AND seats <= 8)",
            name="ck_trips_seats_range",
        ),
        CheckConstraint(
            "seats_taken IS NULL OR seats_taken >= 0",
            name="ck_trips_seats_taken_range",
        ),
        CheckConstraint(
            "seats_taken IS NULL OR seats IS NULL OR seats_taken <= seats",
            name="ck_trips_seats_taken_le_seats",
        ),
        CheckConstraint(
            "price_per_seat IS NULL OR (price_per_seat >= 0 AND price_per_seat <= 100000)",
            name="ck_trips_price_range",
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    role = Column(String) # 'driver' or 'passenger'
    origin = Column(String)
    destination = Column(String)
    origin_lat = Column(Float, nullable=True)
    origin_lng = Column(Float, nullable=True)
    dest_lat = Column(Float, nullable=True)
    dest_lng = Column(Float, nullable=True)
    time = Column(String)
    status = Column(String, default="active") # active, matched, completed
    date = Column(String)                      # 'YYYY-MM-DD' дата поездки (опц.)
    seats = Column(Integer, default=3)         # макс мест (для водителя)
    seats_taken = Column(Integer, default=0)   # занято мест
    price_per_seat = Column(Integer, default=0) # стоимость одного места в сомах (0 = бесплатно)
    # True = цену стороны согласуют в чате; price_per_seat при этом равен 0,
    # чтобы «договорная» не смешивалась с «бесплатно».
    price_negotiable = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    recurrence_days = Column(String(40), nullable=True)  # e.g. '0,1,2,3,4' (Mon..Sun)
    reminder_sent = Column(Boolean, default=False) # True = напоминание уже отправлено (не повторяем при рестарте)
    # UTC claim timestamp: lets another worker retry a reminder if the sender
    # crashed before delivery. Cleared on success or explicit send failure.
    reminder_claimed_at = Column(DateTime, nullable=True)
    # JSON list of recipient keys (driver:<id>, passenger:<id>) already notified
    # for this reminder. Kept after a partial failure so a retry skips them.
    reminder_delivered_to = Column(Text, nullable=True)
    created_at = Column(DateTime, default=_utc_now_naive)  # UTC, для очистки legacy-поисков

    user = relationship("User", back_populates="trips")

    def __init__(self, **kwargs):
        if kwargs.get("seats") is None:
            kwargs["seats"] = 1 if kwargs.get("role") == "passenger" else 3
        super().__init__(**kwargs)

class Review(Base):
    __tablename__ = "reviews"
    __table_args__ = (
        Index("ix_reviews_user_author", "user_id", "author_id"),
        Index("ix_reviews_user_id_id", "user_id", "id"),
        Index(
            "uq_reviews_user_author_trip",
            "user_id",
            "author_id",
            "trip_id",
            unique=True,
            sqlite_where=text("author_id IS NOT NULL AND trip_id IS NOT NULL"),
            postgresql_where=text("author_id IS NOT NULL AND trip_id IS NOT NULL"),
        ),
        Index(
            "uq_reviews_user_author_legacy",
            "user_id",
            "author_id",
            unique=True,
            sqlite_where=text("author_id IS NOT NULL AND trip_id IS NULL"),
            postgresql_where=text("author_id IS NOT NULL AND trip_id IS NULL"),
        ),
        CheckConstraint(
            "rating IS NULL OR (rating >= 1 AND rating <= 5)",
            name="ck_reviews_rating_range",
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    author_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    author_name = Column(String)
    trip_id = Column(Integer, ForeignKey("trips.id", ondelete="CASCADE"), nullable=True, index=True)
    text = Column(String)
    rating = Column(Integer)

    user = relationship("User", foreign_keys=[user_id], back_populates="reviews")
    author = relationship("User", foreign_keys=[author_id])
    trip = relationship("Trip", foreign_keys=[trip_id])

class ChatMessage(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (
        Index("ix_chat_messages_trip_id_id", "trip_id", "id"),
    )

    id = Column(Integer, primary_key=True, index=True)
    trip_id = Column(Integer, ForeignKey("trips.id", ondelete="CASCADE"))
    sender_id = Column(Integer, ForeignKey("users.id"), index=True)
    text = Column(String)
    timestamp = Column(String)

    trip = relationship("Trip", backref="messages")
    sender = relationship("User")

# Запросы на поездку (пассажир → водитель)
class TripRequest(Base):
    __tablename__ = "trip_requests"
    __table_args__ = (
        Index("ix_trip_requests_trip_status", "trip_id", "status"),
        Index("ix_trip_requests_requester_status", "requester_id", "status"),
        Index("ix_trip_requests_driver_status", "driver_id", "status"),
        Index("ix_trip_requests_requester_trip_status", "requester_trip_id", "status"),
        Index(
            "uq_trip_requests_active",
            "trip_id",
            "requester_id",
            unique=True,
            sqlite_where=text("status IN ('pending', 'accepted')"),
            postgresql_where=text("status IN ('pending', 'accepted')"),
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    trip_id = Column(Integer, ForeignKey("trips.id", ondelete="CASCADE"))            # поездка водителя
    requester_trip_id = Column(Integer, ForeignKey("trips.id", ondelete="CASCADE"))  # поездка пассажира
    requester_id = Column(Integer, ForeignKey("users.id"))       # кто запрашивает
    driver_id = Column(Integer, ForeignKey("users.id"))          # кому адресован запрос
    status = Column(String, default="pending")                   # pending, accepted, declined
    created_at = Column(String)

    requester = relationship("User", foreign_keys=[requester_id])
    driver = relationship("User", foreign_keys=[driver_id])


# SMS-коды: хранятся в БД (не теряются при рестарте)
class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_entity", "entity_type", "entity_id"),
        Index("ix_audit_logs_actor_created", "actor_id", "created_at"),
        Index("ix_audit_logs_action_created", "action", "created_at"),
        Index("ix_audit_logs_created_at", "created_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    actor_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    action = Column(String, nullable=False)
    entity_type = Column(String, nullable=False)
    entity_id = Column(Integer, nullable=True)
    details = Column(Text, nullable=True)
    created_at = Column(DateTime, default=_utc_now_naive, nullable=False)


class SmsCode(Base):
    __tablename__ = "sms_codes"

    id = Column(Integer, primary_key=True, index=True)
    phone = Column(String, unique=True, index=True)
    code = Column(String)                              # HMAC-SHA256, never plaintext
    expires_at = Column(DateTime(timezone=True), index=True)       # Когда код истекает (5 минут)
    last_sent_at = Column(DateTime(timezone=True))     # Когда последний раз отправляли (rate limit)
    is_used = Column(Boolean, default=False)
    attempts = Column(Integer, default=0)             # Счётчик неверных попыток (защита от brute-force)


class RefreshSession(Base):
    """One issued refresh token; rotation revokes the previous JTI.

    Tokens descended from one login share ``family_id`` so that replaying an
    already-rotated token can revoke the whole family at once.
    """

    __tablename__ = "refresh_sessions"
    __table_args__ = (
        Index("ix_refresh_sessions_user_revoked", "user_id", "revoked_at"),
        Index("ix_refresh_sessions_expires_at", "expires_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    jti_hash = Column(String(64), unique=True, nullable=False, index=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    created_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    used_at = Column(DateTime(timezone=True), nullable=True)
    family_id = Column(String(32), index=True)


class LoginCode(Base):
    """Short-lived one-time code exchanged for a token pair (magic links)."""

    __tablename__ = "login_codes"
    __table_args__ = (
        Index("ix_login_codes_expires_used", "expires_at", "used_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    code_hash = Column(String(64), unique=True, nullable=False, index=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    created_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    used_at = Column(DateTime(timezone=True), nullable=True)


# Telegram: привязка номера телефона к chat_id
class TelegramBinding(Base):
    __tablename__ = "telegram_bindings"

    id = Column(Integer, primary_key=True, index=True)
    phone = Column(String, unique=True, index=True)          # "+996 555 123 456" (читаемый формат)
    phone_normalized = Column(String, index=True)             # "996555123456" (только цифры, для быстрого поиска)
    chat_id = Column(BigInteger, unique=True, index=True)     # Telegram chat_id (BigInteger для 64-бит ID в PostgreSQL)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class TelegramAuthChallenge(Base):
    """Browser-bound one-time Telegram contact verification challenge."""

    __tablename__ = "telegram_auth_challenges"
    __table_args__ = (
        Index("ix_tg_auth_challenges_chat_status", "chat_id", "status"),
        Index("ix_tg_auth_challenges_expires_consumed", "expires_at", "consumed_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    challenge_hash = Column(String(64), unique=True, nullable=False, index=True)
    verifier_hash = Column(String(64), nullable=False)
    chat_id = Column(BigInteger, nullable=True)
    phone_e164 = Column(String(24), nullable=True, index=True)
    phone_formatted = Column(String(32), nullable=True, index=True)
    status = Column(String(20), nullable=False, default="pending")
    expires_at = Column(DateTime(timezone=True), nullable=False)
    created_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    verified_at = Column(DateTime(timezone=True), nullable=True)
    consumed_at = Column(DateTime(timezone=True), nullable=True)


class AbuseReport(Base):
    """User-submitted safety/conduct report reviewed by allowlisted admins."""

    __tablename__ = "abuse_reports"
    __table_args__ = (
        Index("ix_abuse_reports_status_created", "status", "created_at"),
        Index(
            "uq_abuse_reports_open_trip",
            "reporter_id",
            "target_user_id",
            "trip_id",
            unique=True,
            sqlite_where=text("status = 'open' AND trip_id IS NOT NULL"),
            postgresql_where=text("status = 'open' AND trip_id IS NOT NULL"),
        ),
        Index(
            "uq_abuse_reports_open_general",
            "reporter_id",
            "target_user_id",
            unique=True,
            sqlite_where=text("status = 'open' AND trip_id IS NULL"),
            postgresql_where=text("status = 'open' AND trip_id IS NULL"),
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    reporter_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    target_user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    trip_id = Column(
        Integer,
        ForeignKey("trips.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    reason = Column(String(40), nullable=False)
    details = Column(Text, nullable=True)
    status = Column(String(20), nullable=False, default="open", server_default=text("'open'"))
    admin_note = Column(Text, nullable=True)
    reviewed_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    created_at = Column(DateTime, default=_utc_now_naive, nullable=False)
    resolved_at = Column(DateTime, nullable=True)

    reporter = relationship("User", foreign_keys=[reporter_id])
    target_user = relationship("User", foreign_keys=[target_user_id])


class FunnelEvent(Base):
    """Anonymized conversion funnel event (search -> request -> accept -> trip -> review)."""

    __tablename__ = "funnel_events"
    __table_args__ = (
        Index("ix_funnel_events_day_stage", "day", "stage"),
    )

    id = Column(Integer, primary_key=True, index=True)
    stage = Column(String(40), nullable=False, index=True)
    role = Column(String(20), nullable=True)
    actor_hash = Column(String(32), nullable=True)
    day = Column(String(10), nullable=False)
    meta = Column(String(80), nullable=True)
    created_at = Column(DateTime, default=_utc_now_naive, nullable=False)


class TripInquiry(Base):
    """Pre-request direct question/answer thread on an active or scheduled trip."""

    __tablename__ = "trip_inquiries"
    __table_args__ = (
        Index("ix_trip_inquiries_trip_asker_id", "trip_id", "asker_id", "id"),
    )

    id = Column(Integer, primary_key=True, index=True)
    trip_id = Column(
        Integer,
        ForeignKey("trips.id", ondelete="CASCADE"),
        nullable=False,
    )
    asker_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sender_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    text = Column(Text, nullable=False)
    created_at = Column(DateTime, default=_utc_now_naive, nullable=False)

    trip = relationship("Trip", foreign_keys=[trip_id])
    asker = relationship("User", foreign_keys=[asker_id])
    sender = relationship("User", foreign_keys=[sender_id])


class PushSubscription(Base):
    """Web Push (W3C Push API / VAPID) subscription bound to a user."""

    __tablename__ = "push_subscriptions"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    endpoint = Column(Text, nullable=False)
    endpoint_hash = Column(String(64), nullable=False, unique=True, index=True)
    p256dh = Column(String(255), nullable=False)
    auth = Column(String(128), nullable=False)
    user_agent = Column(String(255), nullable=True)
    created_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class PushDeviceToken(Base):
    """Native mobile push registration token (FCM/APNs via Capacitor) bound to a user."""

    __tablename__ = "push_device_tokens"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    platform = Column(String(16), nullable=False)
    token = Column(Text, nullable=False)
    token_hash = Column(String(64), nullable=False, unique=True, index=True)
    user_agent = Column(String(255), nullable=True)
    created_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
