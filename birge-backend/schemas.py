from pydantic import BaseModel, Field, ConfigDict, field_validator, model_validator
from typing import List, Optional, Literal
from datetime import datetime

from pii_crypto import CIPHERTEXT_PREFIX

# --- Input Schemas ---
class SendCodeRequest(BaseModel):
    phone: str = Field(..., min_length=4, max_length=32)

class VerifyCodeRequest(BaseModel):
    phone: str = Field(..., min_length=4, max_length=32)
    code: str = Field(..., min_length=4, max_length=8)

class ExchangeCodeRequest(BaseModel):
    code: str = Field(..., min_length=20, max_length=128)


class RefreshTokenRequest(BaseModel):
    refresh_token: Optional[str] = Field(default=None, min_length=16, max_length=2048)


class TelegramChallengeResponse(BaseModel):
    challenge_id: str
    verifier: str
    bot_username: str
    telegram_url: str
    expires_in: int


class TelegramChallengeStatusRequest(BaseModel):
    challenge_id: str = Field(..., min_length=16, max_length=128)
    verifier: str = Field(..., min_length=20, max_length=128)


class TelegramChallengeStatusResponse(BaseModel):
    status: Literal["pending", "bot_started", "verified", "expired"]
    phone: Optional[str] = None
    is_new_user: bool = False
    expires_in: int = 0


class TelegramChallengeCompleteRequest(BaseModel):
    challenge_id: str = Field(..., min_length=16, max_length=128)
    verifier: str = Field(..., min_length=20, max_length=128)
    name: Optional[str] = Field(default=None, max_length=80)


class TripStatusUpdate(BaseModel):
    status: Literal["active", "matched", "in_progress", "completed", "cancelled", "passenger_cancelled"]

class TripRequestCreate(BaseModel):
    trip_id: int = Field(..., gt=0)
    requester_trip_id: Optional[int] = Field(None, gt=0)
    driver_id: Optional[int] = Field(None, gt=0)

class TripRequestStatusUpdate(BaseModel):
    status: Literal["accepted", "declined"]

# --- User Schemas ---
class ReviewBase(BaseModel):
    text: str = Field(default="", max_length=1000)
    rating: int = Field(..., ge=1, le=5)

class ReviewCreate(ReviewBase):
    """Клиент передаёт target user_id, rating и text. Опционально trip_id."""
    user_id: int = Field(..., gt=0)
    trip_id: Optional[int] = Field(None, gt=0)

class Review(BaseModel):
    """Ответ API; без input-валидаторов для совместимости со старыми отзывами."""
    id: int
    user_id: int
    author_id: Optional[int] = None
    author_name: Optional[str] = ""
    trip_id: Optional[int] = None
    text: Optional[str] = ""
    rating: Optional[int] = 5

    model_config = ConfigDict(from_attributes=True)

class UserBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    phone: str = Field(..., min_length=4, max_length=32)
    photo: Optional[str] = Field("", max_length=1000)
    car_model: Optional[str] = Field(None, max_length=80)
    car_color: Optional[str] = Field(None, max_length=40)
    car_plate: Optional[str] = Field(None, max_length=20)
    payment_bank: Optional[str] = Field(None, max_length=80)
    payment_details: Optional[str] = Field(None, max_length=120)

class UserPublic(BaseModel):
    """Публичный профиль без телефона и платёжных реквизитов."""
    id: int
    name: Optional[str] = ""
    photo: Optional[str] = ""
    trust_rating: float = 5.0
    is_verified: bool = False
    car_model: Optional[str] = None
    car_color: Optional[str] = None
    car_plate: Optional[str] = None
    car_photo: Optional[str] = None
    bio: Optional[str] = None
    registered_since: Optional[str] = "2024"
    late_cancellations: int = 0

    model_config = ConfigDict(from_attributes=True)


class UserPublicProfile(UserPublic):
    """Расширенная публичная карточка профиля для просмотра с объявления."""
    whatsapp_phone: Optional[str] = None
    telegram_username: Optional[str] = None
    instagram_handle: Optional[str] = None
    show_socials_in_profile: bool = False
    shares_trip: bool = False
    reviews_count: int = 0
    recent_reviews: List[Review] = Field(default_factory=list)


class UserUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=80)
    photo: Optional[str] = Field(None, max_length=1000)
    car_model: Optional[str] = Field(None, max_length=80)
    car_color: Optional[str] = Field(None, max_length=40)
    car_plate: Optional[str] = Field(None, max_length=20)
    car_photo: Optional[str] = Field(None, max_length=1000)
    bio: Optional[str] = Field(None, max_length=500)
    whatsapp_phone: Optional[str] = Field(None, max_length=32)
    telegram_username: Optional[str] = Field(None, max_length=64)
    instagram_handle: Optional[str] = Field(None, max_length=64)
    show_socials_in_profile: Optional[bool] = None
    payment_bank: Optional[str] = Field(None, max_length=80)
    payment_details: Optional[str] = Field(None, max_length=120)

    @field_validator("photo", "car_photo")
    @classmethod
    def _validate_photo_url(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if not cleaned.startswith("https://"):
            raise ValueError("photo URL must start with https://")
        return cleaned

    @field_validator("payment_details")
    @classmethod
    def _validate_payment_details(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if cleaned.startswith(CIPHERTEXT_PREFIX):
            raise ValueError("payment_details cannot use a reserved internal prefix")
        return cleaned

    @field_validator("telegram_username", "instagram_handle")
    @classmethod
    def _clean_social_handle(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip().lstrip("@").strip()
        if not cleaned:
            return None
        if any(ch.isspace() for ch in cleaned):
            raise ValueError("handle must not contain spaces")
        return cleaned

    @field_validator("bio", "whatsapp_phone")
    @classmethod
    def _trim_optional_text(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

class UserCreate(UserBase):
    pass

class PhoneBindSendCode(BaseModel):
    phone: str = Field(..., min_length=4, max_length=32)


class PhoneBindVerify(BaseModel):
    phone: str = Field(..., min_length=4, max_length=32)
    code: str = Field(..., min_length=4, max_length=10)


class User(BaseModel):
    """Профиль владельца; допускает NULL в legacy-записях."""
    id: int
    name: Optional[str] = ""
    phone: Optional[str] = ""
    photo: Optional[str] = ""
    trust_rating: float = 5.0
    is_verified: bool = False
    trips_today: int = 0
    registered_since: Optional[str] = "2024"
    car_model: Optional[str] = None
    car_color: Optional[str] = None
    car_plate: Optional[str] = None
    car_photo: Optional[str] = None
    bio: Optional[str] = None
    whatsapp_phone: Optional[str] = None
    telegram_username: Optional[str] = None
    instagram_handle: Optional[str] = None
    show_socials_in_profile: bool = False
    payment_bank: Optional[str] = None
    payment_details: Optional[str] = None
    has_password: bool = False
    is_blocked: bool = False
    late_cancellations: int = 0
    is_admin: bool = False
    reviews: List[Review] = []

    model_config = ConfigDict(from_attributes=True)


class PasswordLoginRequest(BaseModel):
    phone: str = Field(..., min_length=6, max_length=32)
    password: str = Field(..., min_length=1, max_length=128)


class SetBackupPasswordRequest(BaseModel):
    new_password: str = Field(..., min_length=8, max_length=128)
    current_password: Optional[str] = Field(None, max_length=128)


class RemoveBackupPasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=128)


class BackupPasswordStatusResponse(BaseModel):
    has_password: bool

# --- Trip Schemas ---
class TripBase(BaseModel):
    role: Literal["driver", "passenger"]
    origin: str = Field(..., min_length=2, max_length=120)
    destination: str = Field(..., min_length=2, max_length=120)
    time: str = Field(..., pattern=r"^\d{1,2}:\d{2}$")
    date: Optional[str] = None          # 'YYYY-MM-DD', None = без привязки к дате
    # Водитель: сколько свободных мест (по умолчанию 3). Пассажир: сколько человек едет (по умолчанию 1).
    seats: Optional[int] = Field(None, ge=1, le=8)
    price_per_seat: int = Field(0, ge=0, le=100000)  # стоимость места в сомах (0 = бесплатно)
    # True = цену стороны согласуют в чате. Сервер обнуляет price_per_seat,
    # чтобы «договорная» не выглядела как «бесплатно».
    price_negotiable: bool = False
    recurrence_days: Optional[str] = Field(None, max_length=40)

    @field_validator("recurrence_days")
    @classmethod
    def _normalize_recurrence_days(cls, value: Optional[str]) -> Optional[str]:
        if value in (None, ""):
            return None
        parts = [p.strip() for p in str(value).split(",") if p.strip()]
        if not parts:
            return None
        days: list[int] = []
        for p in parts:
            if not p.isdigit():
                raise ValueError("recurrence_days must contain comma-separated weekdays 0..6")
            d = int(p)
            if d < 0 or d > 6:
                raise ValueError("recurrence_days values must be between 0 (Mon) and 6 (Sun)")
            if d not in days:
                days.append(d)
        return ",".join(str(d) for d in sorted(days))

    @field_validator("date")
    @classmethod
    def _validate_date(cls, value: Optional[str]) -> Optional[str]:
        if value in (None, ""):
            return None
        try:
            parsed = datetime.strptime(value, "%Y-%m-%d").date()
        except ValueError as exc:
            raise ValueError("date must be in YYYY-MM-DD format") from exc
        return parsed.isoformat()

    @field_validator("time")
    @classmethod
    def _normalize_time(cls, value: str) -> str:
        hours, minutes = (int(part) for part in value.split(":"))
        if not (0 <= hours < 24 and 0 <= minutes < 60):
            raise ValueError("time must be a valid 24-hour time")
        return f"{hours:02d}:{minutes:02d}"

    @model_validator(mode="after")
    def _default_role_seats(self) -> "TripBase":
        if self.seats is None:
            self.seats = 1 if self.role == "passenger" else 3
        return self

class TripCreate(TripBase):
    origin_lat: Optional[float] = Field(None, ge=-90, le=90)
    origin_lng: Optional[float] = Field(None, ge=-180, le=180)
    dest_lat: Optional[float] = Field(None, ge=-90, le=90)
    dest_lng: Optional[float] = Field(None, ge=-180, le=180)

class Trip(BaseModel):
    """Ответ API. Без input-валидаторов: в БД могут быть legacy-форматы времени."""
    id: int
    user_id: int
    role: str
    origin: str
    destination: str
    origin_lat: Optional[float] = None
    origin_lng: Optional[float] = None
    dest_lat: Optional[float] = None
    dest_lng: Optional[float] = None
    time: str
    date: Optional[str] = None
    seats: int = 3
    seats_taken: int = 0
    price_per_seat: int = 0
    price_negotiable: bool = False
    recurrence_days: Optional[str] = None
    status: str
    match_type: Optional[str] = None
    detour_km: Optional[float] = None
    distance_km: Optional[float] = None
    eta_minutes: Optional[int] = None
    location_hidden: bool = False       # В ленте адреса заменены районом до принятия заявки
    user: Optional[UserPublic] = None   # Защита от утечки телефонов и платёжных данных в поиске!

    model_config = ConfigDict(from_attributes=True)


class GeocodeResult(BaseModel):
    label: str
    lat: float
    lng: float
    source: str


class PlaceOut(BaseModel):
    """A curated Bishkek/Chuy place with coordinates and search aliases."""
    id: str
    name: str
    category: str
    lat: float
    lng: float
    aliases: List[str] = Field(default_factory=list)
    city: str = "Бишкек"
    show_in_hubs: bool = False


class RoutePreviewResponse(BaseModel):
    origin_lat: float
    origin_lng: float
    dest_lat: float
    dest_lng: float
    distance_km: float
    eta_minutes: int
    geometry: List[List[float]]
    source: str

# --- Chat Schemas ---
class ChatMessageInput(BaseModel):
    text: str = Field(..., min_length=1, max_length=1000)

class ChatMessageBase(BaseModel):
    trip_id: int = Field(..., gt=0)
    text: str = Field(..., min_length=1, max_length=1000)
    timestamp: str = Field(..., max_length=40)

class ChatMessageCreate(ChatMessageBase):
    pass

class ChatMessage(ChatMessageBase):
    id: int
    sender_id: Optional[int] = None
    sender: Optional[UserPublic] = None

    model_config = ConfigDict(from_attributes=True)


class TripInquiryCreate(BaseModel):
    text: str = Field(..., min_length=1, max_length=1000)
    asker_id: Optional[int] = Field(None, gt=0)

    @field_validator("text")
    @classmethod
    def _clean_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("text cannot be empty")
        return cleaned


class TripInquiryMessageOut(BaseModel):
    id: int
    trip_id: int
    asker_id: int
    sender_id: int
    sender_name: Optional[str] = None
    sender_photo: Optional[str] = None
    text: str
    created_at: str


class TripInquiryThreadOut(BaseModel):
    asker_id: int
    asker_name: Optional[str] = None
    asker_photo: Optional[str] = None
    asker_rating: float = 5.0
    asker_verified: bool = False
    messages: List[TripInquiryMessageOut] = Field(default_factory=list)
    has_more: bool = False


class TripInquiriesResponse(BaseModel):
    trip_id: int
    is_owner: bool
    threads: List[TripInquiryThreadOut] = Field(default_factory=list)


class LiveLocationUpdate(BaseModel):
    lat: float = Field(..., ge=-90, le=90)
    lng: float = Field(..., ge=-180, le=180)
    accuracy_m: Optional[float] = Field(None, ge=0, le=5000)


class LiveLocationParticipant(BaseModel):
    user_id: int
    name: Optional[str] = None
    role: Literal["driver", "passenger"]
    lat: float
    lng: float
    accuracy_m: Optional[float] = None
    updated_at: str


class TripLiveLocationsResponse(BaseModel):
    trip_id: int
    locations: List[LiveLocationParticipant] = Field(default_factory=list)


class PickupPassengerPoint(BaseModel):
    user_id: int
    name: Optional[str] = None
    origin: Optional[str] = None
    origin_lat: Optional[float] = None
    origin_lng: Optional[float] = None
    destination: Optional[str] = None
    dest_lat: Optional[float] = None
    dest_lng: Optional[float] = None
    walk_distance_m: int = 0
    route_offset_m: int = 0
    on_route: bool = False
    dropoff_delta_m: int = 0
    dropoff_lat: Optional[float] = None
    dropoff_lng: Optional[float] = None
    dropoff_label: Optional[str] = None
    dropoff_walk_m: int = 0


class PickupStop(BaseModel):
    index: int
    lat: float
    lng: float
    route_lat: Optional[float] = None
    route_lng: Optional[float] = None
    driver_shift_m: int = 0
    label: str
    t_along_route: float
    spread_m: int = 0
    max_walk_m: int = 0
    dropoff_spread_m: int = 0
    passengers: List[PickupPassengerPoint] = Field(default_factory=list)


class PickupPlanResponse(BaseModel):
    trip_id: int
    mode: Literal["empty", "single_meeting_point", "ordered_stops"]
    cluster_radius_m: int = 350
    driver_origin: Optional[str] = None
    driver_destination: Optional[str] = None
    driver_origin_lat: Optional[float] = None
    driver_origin_lng: Optional[float] = None
    driver_dest_lat: Optional[float] = None
    driver_dest_lng: Optional[float] = None
    stops: List[PickupStop] = Field(default_factory=list)
    dropoff_spread_m: int = 0
    total_detour_km: float = 0.0
    total_detour_minutes: int = 0
    summary: Optional[str] = None


class ExportedTripRequest(BaseModel):
    id: int
    trip_id: Optional[int] = None
    requester_trip_id: Optional[int] = None
    requester_id: Optional[int] = None
    driver_id: Optional[int] = None
    status: Optional[str] = None
    created_at: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class ExportedChatMessage(BaseModel):
    id: int
    trip_id: Optional[int] = None
    text: str
    timestamp: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class ExportedTripInquiry(BaseModel):
    id: int
    trip_id: int
    asker_id: int
    sender_id: int
    text: str
    created_at: Optional[str] = None


class ExportedAbuseReport(BaseModel):
    id: int
    target_user_id: int
    trip_id: Optional[int] = None
    reason: str
    details: Optional[str] = None
    status: str
    created_at: Optional[str] = None
    resolved_at: Optional[str] = None


class UserDataExport(BaseModel):
    exported_at: str
    profile: User
    email: Optional[str] = None
    telegram_linked: bool
    linked_oauth_providers: List[str] = []
    trips: List[Trip] = []
    trip_requests: List[ExportedTripRequest] = []
    reviews_received: List[Review] = []
    reviews_written: List[Review] = []
    chat_messages: List[ExportedChatMessage] = []
    trip_inquiries: List[ExportedTripInquiry] = []
    reports_submitted: List[ExportedAbuseReport] = []


class AccountDeleteResponse(BaseModel):
    ok: bool = True
    deleted: bool = True
    cancelled_trips: int = 0
    released_bookings: int = 0


ReportReason = Literal[
    "no_show",
    "unsafe_driving",
    "rude_behavior",
    "payment_issue",
    "spam",
    "other",
]
ReportStatus = Literal["open", "reviewed", "resolved", "dismissed"]


class AbuseReportCreate(BaseModel):
    target_user_id: int = Field(..., gt=0)
    trip_id: Optional[int] = Field(None, gt=0)
    reason: ReportReason
    details: str = Field(default="", max_length=1000)


class AbuseReportOut(BaseModel):
    id: int
    reporter_id: Optional[int] = None
    reporter_name: Optional[str] = None
    target_user_id: int
    target_name: Optional[str] = None
    trip_id: Optional[int] = None
    reason: str
    details: Optional[str] = None
    status: str
    admin_note: Optional[str] = None
    target_is_blocked: bool = False
    created_at: Optional[str] = None
    resolved_at: Optional[str] = None


class AbuseReportModerationUpdate(BaseModel):
    status: ReportStatus
    admin_note: Optional[str] = Field(None, max_length=500)
    block_target: Optional[bool] = None


class FunnelStageSummary(BaseModel):
    stage: str
    events_count: int
    unique_actors: int
    conversion_from_prev_pct: float
    conversion_from_search_pct: float


class FunnelDaySummary(BaseModel):
    day: str
    counts: dict[str, int]


class FunnelSummaryResponse(BaseModel):
    days: int
    since_day: str
    stages: List[FunnelStageSummary]
    by_day: List[FunnelDaySummary]


class SloRouteErrorSummary(BaseModel):
    route: str
    count: int


class SloTargets(BaseModel):
    availability_pct: float
    p95_ms: float


class SloWindowMetrics(BaseModel):
    requests: int
    status_2xx_3xx: int
    status_4xx: int
    status_5xx: int
    availability_pct: float
    error_budget_remaining_pct: float
    latency_p50_ms: float
    latency_p95_ms: float
    latency_p99_ms: float
    top_5xx_routes: List[SloRouteErrorSummary]


class SloCumulativeMetrics(BaseModel):
    requests: int
    status_5xx: int
    probe_requests: int


class SloDependenciesStatus(BaseModel):
    database: bool
    redis: Optional[bool] = None


class SloStatusResponse(BaseModel):
    slo_status: Literal["healthy", "degraded", "breached"]
    window_seconds: int
    uptime_seconds: int
    targets: SloTargets
    window: SloWindowMetrics
    cumulative: SloCumulativeMetrics
    dependencies: SloDependenciesStatus
    web_background_loops_enabled: bool
    retention_enabled: bool


class VapidPublicKeyResponse(BaseModel):
    enabled: bool
    public_key: Optional[str] = None


class PushSubscriptionKeys(BaseModel):
    p256dh: str = Field(..., min_length=16, max_length=255)
    auth: str = Field(..., min_length=8, max_length=128)


class PushSubscriptionCreate(BaseModel):
    endpoint: str = Field(..., min_length=8, max_length=1024)
    keys: PushSubscriptionKeys


class PushSubscriptionDelete(BaseModel):
    endpoint: str = Field(..., min_length=8, max_length=1024)


class PushSubscriptionStatusResponse(BaseModel):
    ok: bool = True
    subscribed: bool = True


class PushDeviceTokenCreate(BaseModel):
    token: str = Field(..., min_length=32, max_length=4096)
    platform: Literal["android", "ios"] = "android"


class PushDeviceTokenDelete(BaseModel):
    token: str = Field(..., min_length=32, max_length=4096)
