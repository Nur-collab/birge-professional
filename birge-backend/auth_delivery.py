"""Modular OTP delivery providers (Telegram primary + optional fallback webhook).

AUD-017 Level 1 hook: keeps Telegram Bot as the default zero-cost delivery
channel and allows plugging an external WhatsApp/SMS gateway later via
``CODE_DELIVERY_WEBHOOK_URL`` + ``CODE_DELIVERY_WEBHOOK_TOKEN`` with a strict
per-phone/global daily budget cap.
"""
from __future__ import annotations

import asyncio
import logging
import os
from typing import Optional, Protocol

import httpx
from sqlalchemy.orm import Session

import auth as auth_service
import database
from time_utils import get_bishkek_today_str
from rate_limit import RateLimitUnavailableError, get_rate_limiter

logger = logging.getLogger("birge")


class CodeDeliveryProvider(Protocol):
    """Interface for sending one-time login verification codes."""

    name: str

    async def send_code(self, phone_e164: str, phone_digits: str, code: str, db: Session) -> bool:
        ...


class TelegramBotDeliveryProvider:
    """Free OTP delivery to users who linked their contact in @BirgeAuthBot."""

    name = "telegram"

    async def send_code(self, phone_e164: str, phone_digits: str, code: str, db: Session) -> bool:
        def _lookup_chat_id() -> Optional[int]:
            with database.SessionLocal() as thread_db:
                return auth_service.get_telegram_chat_id(phone_digits, thread_db)

        chat_id = await asyncio.to_thread(_lookup_chat_id)
        if not chat_id:
            return False
        return await auth_service.send_telegram_code(chat_id, code)


class WebhookFallbackDeliveryProvider:
    """Optional Level 1 SMS/WhatsApp webhook provider with daily budget guards."""

    name = "webhook_fallback"

    def __init__(
        self,
        webhook_url: str = "",
        webhook_token: str = "",
        daily_phone_cap: int = 4,
        daily_global_cap: int = 500,
    ) -> None:
        self.webhook_url = webhook_url.strip()
        self.webhook_token = webhook_token.strip()
        self.daily_phone_cap = max(1, int(daily_phone_cap))
        self.daily_global_cap = max(1, int(daily_global_cap))

    @classmethod
    def from_env(cls) -> "WebhookFallbackDeliveryProvider":
        return cls(
            webhook_url=os.environ.get("CODE_DELIVERY_WEBHOOK_URL", ""),
            webhook_token=os.environ.get("CODE_DELIVERY_WEBHOOK_TOKEN", ""),
            daily_phone_cap=int(os.environ.get("CODE_DELIVERY_DAILY_PHONE_CAP", "4") or "4"),
            daily_global_cap=int(os.environ.get("CODE_DELIVERY_DAILY_GLOBAL_CAP", "500") or "500"),
        )

    async def send_code(self, phone_e164: str, phone_digits: str, code: str, db: Session) -> bool:
        if not self.webhook_url:
            return False

        today = get_bishkek_today_str()
        limiter = get_rate_limiter()
        phone_key = f"otp:fallback:phone:{today}:{phone_digits}"
        global_key = f"otp:fallback:global:{today}"
        try:
            if hasattr(limiter, "hit_many"):
                allowed = await limiter.hit_many(
                    (
                        (phone_key, self.daily_phone_cap, 86400),
                        (global_key, self.daily_global_cap, 86400),
                    ),
                    fail_closed=True,
                )
            else:
                # Lightweight test doubles may only implement ``hit``.
                allowed = await limiter.hit(
                    phone_key, self.daily_phone_cap, 86400, fail_closed=True
                )
                if allowed:
                    allowed = await limiter.hit(
                        global_key, self.daily_global_cap, 86400, fail_closed=True
                    )
        except RateLimitUnavailableError:
            logger.warning(
                "[AuthDelivery] Shared rate limiter unavailable; skipping external send"
            )
            return False
        if not allowed:
            logger.warning("[AuthDelivery] Fallback OTP budget reached; skipping external send")
            return False

        headers = {"Content-Type": "application/json"}
        if self.webhook_token:
            headers["Authorization"] = f"Bearer {self.webhook_token}"

        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.post(
                    self.webhook_url,
                    json={"phone": phone_e164, "code": code},
                    headers=headers,
                )
            if 200 <= resp.status_code < 300:
                return True
            logger.warning("[AuthDelivery] Fallback webhook returned HTTP %s", resp.status_code)
            return False
        except httpx.HTTPError as exc:
            logger.warning("[AuthDelivery] Fallback webhook failed: %s", type(exc).__name__)
            return False


async def deliver_otp_code(
    phone_e164: str,
    phone_digits: str,
    code: str,
    db: Session,
) -> tuple[bool, Optional[str]]:
    """Attempt OTP delivery across ordered providers without leaking channel details."""
    providers: list[CodeDeliveryProvider] = [
        TelegramBotDeliveryProvider(),
        WebhookFallbackDeliveryProvider.from_env(),
    ]
    for provider in providers:
        if await provider.send_code(phone_e164, phone_digits, code, db):
            return True, provider.name
    return False, None
