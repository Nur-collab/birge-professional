"""Telegram bot webhook and internal binding sync endpoints."""
import asyncio
from datetime import datetime, timezone
import logging
import os
import secrets
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session

import auth
import models
from config import IS_PRODUCTION
from database import get_db
from rate_limit import (
    RATE_LIMIT_UNAVAILABLE_DETAIL,
    RateLimitUnavailableError,
    get_rate_limiter,
)

logger = logging.getLogger("birge")

router = APIRouter(tags=["bot"])

TELEGRAM_WEBHOOK_SECRET = os.environ.get("TELEGRAM_WEBHOOK_SECRET", "")
INTERNAL_SYNC_SECRET = os.environ.get("INTERNAL_SYNC_SECRET", "")
INTERNAL_SYNC_ENABLED = os.environ.get("INTERNAL_SYNC_ENABLED", "").lower() == "true"

_BOT_LOGIN_CODE_WINDOW_SECONDS = 60
_BOT_LOGIN_CODE_MAX_PER_WINDOW = 10
_BLOCKED_ACCOUNT_REPLY = "⛔ Доступ к этому аккаунту временно ограничен."


def _user_snapshot(user: Optional[models.User]) -> Optional[dict]:
    if user is None:
        return None
    return {
        "id": user.id,
        "name": user.name or "Пользователь",
        "phone": user.phone or "",
        "is_blocked": bool(getattr(user, "is_blocked", False)),
        "is_verified": bool(getattr(user, "is_verified", False)),
        "trust_rating": user.trust_rating or 5.0,
    }


def _callback_auth_ok_sync(db: Session, chat_id: int, challenge_id: str) -> dict:
    existing_binding = (
        db.query(models.TelegramBinding)
        .filter(models.TelegramBinding.chat_id == chat_id)
        .first()
    )
    if not existing_binding or not challenge_id:
        return {"verified": False}
    binding_phone = existing_binding.phone
    binding_digits = existing_binding.phone_normalized
    is_valid, p_e164, _p_digits, p_formatted, _ = auth.normalize_kg_phone(
        binding_digits or binding_phone or ""
    )
    if not is_valid:
        return {"verified": False}
    cb_user = auth.find_user_by_phone(
        db,
        binding_phone,
        phone_digits=binding_digits,
    )
    if cb_user is not None and getattr(cb_user, "is_blocked", False):
        return {"verified": False, "blocked": True}
    verified = auth.verify_challenge_for_chat(
        chat_id,
        p_e164,
        p_formatted,
        db,
        challenge_id=challenge_id,
    )
    if not verified:
        return {"verified": False}
    db.commit()
    return {
        "verified": True,
        "phone_formatted": p_formatted,
        "has_user": cb_user is not None,
    }


def _callback_auth_no_sync(db: Session, chat_id: int, challenge_id: str) -> None:
    if auth.cancel_challenge_for_chat(chat_id, challenge_id, db):
        db.commit()


def _issue_login_code_sync(db: Session, user_id: int) -> str:
    user = db.query(models.User).filter(models.User.id == user_id).first()
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    code = auth.issue_login_code(user, db)
    db.commit()
    return code


def _process_phone_binding_sync(db: Session, chat_id: int, raw_phone: str) -> dict:
    is_valid, p_e164, p_digits, p_formatted, op_or_err = auth.normalize_kg_phone(raw_phone)
    if not is_valid:
        return {"status": "invalid", "error": op_or_err}

    user = auth.find_user_by_phone(db, p_e164, p_formatted, p_digits)
    is_blocked = bool(user and getattr(user, "is_blocked", False))
    matching_bindings = (
        db.query(models.TelegramBinding)
        .filter(
            (models.TelegramBinding.phone_normalized == p_digits)
            | (models.TelegramBinding.phone == p_formatted)
            | (models.TelegramBinding.phone == p_e164)
            | (models.TelegramBinding.chat_id == chat_id)
        )
        .order_by(models.TelegramBinding.id.desc())
        .all()
    )
    binding = matching_bindings[0] if matching_bindings else None
    for extra in matching_bindings[1:]:
        db.delete(extra)
    if matching_bindings[1:]:
        db.flush()

    if binding:
        binding.chat_id = chat_id
        binding.phone = p_formatted
        binding.phone_normalized = p_digits
    else:
        db.add(
            models.TelegramBinding(
                phone=p_formatted,
                phone_normalized=p_digits,
                chat_id=chat_id,
            )
        )

    if user and not is_blocked:
        user.is_verified = True

    verified_challenge = None
    if not is_blocked:
        verified_challenge = auth.verify_challenge_for_chat(
            chat_id,
            p_e164,
            p_formatted,
            db,
        )

    try:
        db.commit()
    except Exception as exc:
        logger.warning("[Telegram] Binding save conflict (%s); retrying", type(exc).__name__)
        db.rollback()
        verified_challenge = None
        try:
            db.query(models.TelegramBinding).filter(
                (models.TelegramBinding.chat_id == chat_id)
                | (models.TelegramBinding.phone == p_formatted)
                | (models.TelegramBinding.phone_normalized == p_digits)
            ).delete(synchronize_session=False)
            db.add(
                models.TelegramBinding(
                    phone=p_formatted,
                    phone_normalized=p_digits,
                    chat_id=chat_id,
                )
            )
            if user and not is_blocked:
                user.is_verified = True
            verified_challenge = None
            if not is_blocked:
                verified_challenge = auth.verify_challenge_for_chat(
                    chat_id,
                    p_e164,
                    p_formatted,
                    db,
                )
            db.commit()
        except Exception:
            logger.exception("[Telegram] Binding retry failed")
            db.rollback()
            return {"status": "failed"}

    return {
        "status": "ok",
        "user": _user_snapshot(user),
        "verified_challenge": bool(verified_challenge),
        "phone_formatted": p_formatted,
        "op_or_err": op_or_err,
    }


def _start_auth_sync(db: Session, chat_id: int, challenge_id: str) -> dict:
    existing_binding = (
        db.query(models.TelegramBinding)
        .filter(models.TelegramBinding.chat_id == chat_id)
        .first()
    )
    if existing_binding:
        is_valid, p_e164, p_digits, p_formatted, _ = auth.normalize_kg_phone(
            existing_binding.phone_normalized or existing_binding.phone or ""
        )
        if is_valid:
            user = auth.find_user_by_phone(db, p_e164, phone_digits=p_digits)
            if user is not None and getattr(user, "is_blocked", False):
                return {"status": "blocked"}
            attached = auth.attach_chat_to_challenge(challenge_id, chat_id, db)
            if attached:
                db.commit()
                return {"status": "attached_existing", "phone_formatted": p_formatted}
    attached = auth.attach_chat_to_challenge(challenge_id, chat_id, db)
    if attached:
        db.commit()
        return {"status": "attached_new"}
    return {"status": "none"}


def _bound_user_sync(db: Session, chat_id: int) -> dict:
    binding = (
        db.query(models.TelegramBinding)
        .filter(models.TelegramBinding.chat_id == chat_id)
        .first()
    )
    if not binding:
        return {"status": "no_binding"}
    phone_digits = binding.phone_normalized or "".join(filter(str.isdigit, binding.phone or ""))
    user = auth.find_user_by_phone(db, binding.phone, phone_digits=phone_digits)
    if not user:
        return {"status": "no_user", "phone": binding.phone}
    return {"status": "ok", "phone": binding.phone, "user": _user_snapshot(user)}


def _check_phone_sync(db: Session, chat_id: int, phone_digits: str) -> dict:
    sender_binding = (
        db.query(models.TelegramBinding)
        .filter(models.TelegramBinding.chat_id == chat_id)
        .first()
    )
    if not sender_binding or sender_binding.phone_normalized != phone_digits:
        return {"status": "forbidden"}
    user = auth.find_user_by_phone(db, f"+{phone_digits}", phone_digits=phone_digits)
    binding = (
        db.query(models.TelegramBinding)
        .filter(models.TelegramBinding.phone_normalized == phone_digits)
        .first()
    )
    return {
        "status": "ok",
        "user": _user_snapshot(user),
        "has_binding": binding is not None,
    }


@router.post("/bot/webhook")
async def telegram_webhook(
    payload: dict,
    x_telegram_bot_api_secret_token: Optional[str] = Header(
        None, alias="X-Telegram-Bot-Api-Secret-Token"
    ),
    db: Session = Depends(get_db),
):
    """Telegram Bot webhook handler protected by X-Telegram-Bot-Api-Secret-Token."""
    if not TELEGRAM_WEBHOOK_SECRET:
        if IS_PRODUCTION:
            raise HTTPException(status_code=503, detail="Webhook secret is not configured")
    elif not x_telegram_bot_api_secret_token or not secrets.compare_digest(
        x_telegram_bot_api_secret_token.encode("utf-8"),
        TELEGRAM_WEBHOOK_SECRET.encode("utf-8"),
    ):
        raise HTTPException(status_code=403, detail="Forbidden: Invalid webhook secret")

    try:
        callback_query = payload.get("callback_query")
        if isinstance(callback_query, dict) and callback_query:
            cb_id = str(callback_query.get("id") or "").strip()
            cb_data = str(callback_query.get("data") or "").strip()
            cb_sender = callback_query.get("from") or {}
            cb_msg = callback_query.get("message") or {}
            cb_chat = cb_msg.get("chat") or {}
            cb_chat_id: Optional[int] = cb_chat.get("id") or cb_sender.get("id")
            cb_chat_type: Optional[str] = cb_chat.get("type")
            cb_sender_id = cb_sender.get("id")
            if (
                not cb_chat_id
                or (cb_chat_type and cb_chat_type != "private")
                or int(cb_chat_id) <= 0
                or not cb_sender_id
                or int(cb_sender_id) != int(cb_chat_id)
            ):
                return {"ok": True}

            if cb_data.startswith("auth_ok:"):
                challenge_id = cb_data[len("auth_ok:"):].strip()
                result = await asyncio.to_thread(
                    _callback_auth_ok_sync, db, cb_chat_id, challenge_id
                )
                await asyncio.to_thread(db.close)
                if result.get("blocked"):
                    await auth.answer_telegram_callback(cb_id, "Доступ ограничен")
                    await auth.send_telegram_message(cb_chat_id, _BLOCKED_ACCOUNT_REPLY)
                    return {"ok": True}
                if result["verified"]:
                    p_formatted = result["phone_formatted"]
                    await auth.answer_telegram_callback(cb_id, "Вход подтверждён")
                    if result["has_user"]:
                        await auth.send_telegram_message(
                            cb_chat_id,
                            f"✅ *Вход в Birge подтверждён!*\n\n"
                            f"📱 Телефон: `{p_formatted}`\n"
                            f"🌐 *Вернитесь в приложение или вкладку Birge* — вход завершится автоматически.",
                        )
                    else:
                        await auth.send_telegram_message(
                            cb_chat_id,
                            f"✅ *Номер `{p_formatted}` подтверждён!*\n\n"
                            f"🌐 *Вернитесь в приложение или вкладку Birge* — введите имя, чтобы завершить регистрацию.",
                        )
                    return {"ok": True}
                await auth.answer_telegram_callback(cb_id, "Запрос истёк")
                await auth.send_telegram_message(
                    cb_chat_id,
                    "⌛ Срок действия запроса истёк или ссылка уже использована. Запросите вход в приложении заново.",
                )
                return {"ok": True}

            if cb_data.startswith("auth_no:"):
                challenge_id = cb_data[len("auth_no:"):].strip()
                await asyncio.to_thread(
                    _callback_auth_no_sync, db, cb_chat_id, challenge_id
                )
                await asyncio.to_thread(db.close)
                await auth.answer_telegram_callback(cb_id, "Вход отменён")
                await auth.send_telegram_message(
                    cb_chat_id,
                    "🚫 *Вход отменён.*\n\nНикому не пересылайте ссылки для входа в ваш аккаунт.",
                )
                return {"ok": True}
            return {"ok": True}

        message = payload.get("message", {})
        if not message:
            return {"ok": True}

        chat = message.get("chat") or {}
        chat_id: Optional[int] = chat.get("id")
        chat_type: Optional[str] = chat.get("type")
        text: str = (message.get("text") or "").strip()
        contact: dict = message.get("contact", {})
        sender: dict = message.get("from", {})
        first_name: str = sender.get("first_name", "Пользователь")

        if not chat_id or (chat_type and chat_type != "private") or int(chat_id) <= 0:
            return {"ok": True}

        main_keyboard = {
            "keyboard": [
                [{"text": "📱 Поделиться номером", "request_contact": True}],
                [{"text": "🔐 Войти в приложение"}],
                [{"text": "🔍 Проверить статус"}, {"text": "🔔 Тест связи"}],
                [{"text": "❓ Помощь"}],
            ],
            "resize_keyboard": True,
            "is_persistent": True,
        }

        async def _reply(reply_text: str, custom_kb: dict | None = main_keyboard) -> None:
            # Always release any checked-out DB connection before waiting on Telegram HTTP.
            await asyncio.to_thread(db.close)
            await auth.send_telegram_message(chat_id, reply_text, reply_markup=custom_kb)

        async def _send_login_link(user: dict) -> None:
            if user["is_blocked"] or user["phone"].startswith("deleted_"):
                await _reply(_BLOCKED_ACCOUNT_REPLY)
                return
            try:
                allowed = await get_rate_limiter().hit(
                    f"bot:login-code:{user['id']}",
                    _BOT_LOGIN_CODE_MAX_PER_WINDOW,
                    _BOT_LOGIN_CODE_WINDOW_SECONDS,
                    fail_closed=True,
                )
            except RateLimitUnavailableError:
                await _reply(f"⚠️ {RATE_LIMIT_UNAVAILABLE_DETAIL}")
                return
            if not allowed:
                await _reply("⏳ Слишком много ссылок для входа. Попробуйте через минуту.")
                return

            code = await asyncio.to_thread(_issue_login_code_sync, db, user["id"])
            login_url = auth.build_login_url(code)
            await _reply(
                "🔐 *Вход в приложение Birge*\n\n"
                f"Ссылка действует {auth.LOGIN_CODE_TTL_SECONDS} секунд и срабатывает один раз.\n"
                "Нажмите кнопку ниже, чтобы войти.",
                {"inline_keyboard": [[{"text": "🔐 Войти в Birge", "url": login_url}]]},
            )

        async def _process_phone_binding(raw_phone: str) -> None:
            result = await asyncio.to_thread(
                _process_phone_binding_sync, db, chat_id, raw_phone
            )
            if result["status"] == "invalid":
                await _reply(
                    f"❌ *Ошибка в номере телефона:*\n{result['error']}\n\n"
                    f"💡 Пример: `0555 123 456` или `+996 555 123 456`."
                )
                return
            if result["status"] == "failed":
                await _reply("⚠️ Не удалось сохранить привязку. Попробуйте ещё раз.")
                return

            user = result["user"]
            p_formatted = result["phone_formatted"]
            op_or_err = result["op_or_err"]
            verified_challenge = result["verified_challenge"]
            if user and user["is_blocked"]:
                await _reply(_BLOCKED_ACCOUNT_REPLY)
                return
            if user:
                safe_name = auth.escape_telegram_markdown(user["name"])
                challenge_note = (
                    "\n\n🌐 *Вернитесь в приложение или вкладку Birge — вход завершится автоматически.*"
                    if verified_challenge
                    else ""
                )
                await _reply(
                    f"✅ *Номер подтверждён и найден в системе Birge!*\n\n"
                    f"👤 *Профиль:* {safe_name}\n"
                    f"📱 *Телефон:* `{p_formatted}` ({op_or_err})\n"
                    f"⭐️ *Рейтинг доверия:* {user['trust_rating']} ★\n"
                    f"🛡 *Верификация:* Аккаунт успешно верифицирован (бейдж ✅ активен)\n\n"
                    f"🎉 *Теперь все сообщения гарантированно приходят сюда:*\n"
                    f"• Коды для быстрого входа\n"
                    f"• Запросы от попутчиков\n"
                    f"• Напоминания за 1 час до выезда\n"
                    f"• Экстренные уведомления (SOS)"
                    f"{challenge_note}"
                )
                # An active challenge is already polled by the tab/native app that
                # created it. A web magic link would open a second session in the
                # external browser, so only send it when there is no challenge.
                if not verified_challenge:
                    await _send_login_link(user)
            elif verified_challenge:
                await _reply(
                    f"✅ *Номер {p_formatted} ({op_or_err}) подтверждён!*\n\n"
                    f"Мы привязали ваш Telegram-аккаунт к этому номеру.\n\n"
                    f"👉 *Вернитесь в приложение или вкладку Birge* — введите имя и завершите вход (ждать 6-значный код не нужно)."
                )
            else:
                await _reply(
                    f"✅ *Telegram привязан к номеру {p_formatted} ({op_or_err})!*\n\n"
                    f"👉 Вернитесь в приложение или вкладку Birge, введите этот номер и нажмите *«Получить код»* "
                    f"(или *«Отправить код повторно»*) — 6-значный код сразу придёт сюда, а профиль автоматически получит галочку ✅."
                )

        if contact:
            sender_id = sender.get("id")
            if not sender_id or contact.get("user_id") != sender_id:
                await _reply(
                    "❌ Вы можете отправить только свой собственный контакт через кнопку «Поделиться номером»."
                )
                return {"ok": True}

            contact_phone = contact.get("phone_number", "").strip()
            if contact_phone:
                await _process_phone_binding(contact_phone)
                return {"ok": True}

        if text.startswith("/start"):
            start_parts = text.split(maxsplit=1)
            start_arg = start_parts[1].strip() if len(start_parts) > 1 else ""
            if start_arg.startswith("auth_"):
                challenge_id = start_arg[len("auth_"):].strip()
                if challenge_id:
                    result = await asyncio.to_thread(
                        _start_auth_sync, db, chat_id, challenge_id
                    )
                    if result["status"] == "blocked":
                        await _reply(_BLOCKED_ACCOUNT_REPLY)
                        return {"ok": True}
                    if result["status"] == "attached_existing":
                        await _reply(
                            f"🔐 *Подтверждение входа в Birge*\n\n"
                            f"📱 Аккаунт: `{result['phone_formatted']}`\n\n"
                            f"Если вход запустили *вы* — нажмите *«Подтвердить вход»*.\n"
                            f"Если ссылку прислал кто-то другой — нажмите *«Отмена»*.",
                            {
                                "inline_keyboard": [
                                    [
                                        {
                                            "text": "✅ Подтвердить вход",
                                            "callback_data": f"auth_ok:{challenge_id}",
                                        },
                                        {
                                            "text": "❌ Отмена",
                                            "callback_data": f"auth_no:{challenge_id}",
                                        },
                                    ]
                                ]
                            },
                        )
                        return {"ok": True}
                    if result["status"] == "attached_new":
                        safe_first = auth.escape_telegram_markdown(first_name)
                        await _reply(
                            f"👋 Привет, *{safe_first}*!\n\n"
                            f"Чтобы подтвердить номер и войти в *Birge*, нажмите кнопку ниже:\n"
                            f"*«📱 Поделиться номером»*.\n\n"
                            f"После этого вернитесь в приложение или вкладку Birge — ждать 6-значный код не придётся."
                        )
                        return {"ok": True}

            safe_first = auth.escape_telegram_markdown(first_name)
            await _reply(
                f"👋 Привет, *{safe_first}*!\n\n"
                f"Я официальный бот сервиса совместных поездок *Birge* (Бишкек и Кыргызстан) 🚗\n\n"
                f"Я отправляю вам:\n"
                f"• 🔐 Коды входа в приложение\n"
                f"• 🚗 Мгновенные запросы от попутчиков\n"
                f"• ⏰ Напоминания за час до поездки\n\n"
                f"Чтобы безопасно привязать номер, нажмите кнопку ниже:\n"
                f"*«📱 Поделиться номером»*."
            )
            return {"ok": True}

        if text in ("/login", "🔐 Войти в приложение", "войти", "вход"):
            result = await asyncio.to_thread(_bound_user_sync, db, chat_id)
            if result["status"] == "no_binding":
                await _reply(
                    "❌ Сначала привяжите номер телефона через кнопку "
                    "*«📱 Поделиться номером»*."
                )
                return {"ok": True}
            if result["status"] == "no_user":
                await _reply(
                    f"⚠️ Telegram привязан к номеру `{result['phone']}`, но профиль "
                    "в Birge ещё не создан. Зарегистрируйтесь в приложении и повторите."
                )
                return {"ok": True}
            await _send_login_link(result["user"])
            return {"ok": True}

        if text in ("/status", "🔍 Проверить статус", "проверить статус", "статус"):
            result = await asyncio.to_thread(_bound_user_sync, db, chat_id)
            if result["status"] == "no_binding":
                await _reply(
                    "❌ Ваш Telegram ещё не привязан к номеру телефона.\n\n"
                    "Нажмите кнопку *«📱 Поделиться номером»* ниже или напишите ваш номер телефона сообщением."
                )
            elif result["status"] == "no_user":
                await _reply(
                    f"📊 *Статус подключения:*\n\n"
                    f"⚠️ Telegram привязан к номеру `{result['phone']}`, но профиль в базе Birge ещё не создан.\n"
                    f"Создайте аккаунт в приложении, чтобы связать его."
                )
            elif result["user"]["is_blocked"]:
                await _reply(_BLOCKED_ACCOUNT_REPLY)
            else:
                safe_name = auth.escape_telegram_markdown(result["user"]["name"])
                verified_text = (
                    "Подтверждена ✅" if result["user"]["is_verified"] else "Не подтверждена"
                )
                await _reply(
                    f"📊 *Статус подключения Birge:*\n\n"
                    f"✅ Telegram привязан и активен!\n"
                    f"📱 Номер: `{result['phone']}`\n"
                    f"👤 Профиль в Birge: *{safe_name}*\n"
                    f"⭐️ Рейтинг: *{result['user']['trust_rating']} ★*\n"
                    f"🛡 Верификация: *{verified_text}*\n"
                    f"🔔 Доставка уведомлений: *Работает штатно*"
                )
            return {"ok": True}

        if text.startswith("/check") or text.lower().startswith("проверить "):
            args = text.replace("/check", "").replace("проверить", "").strip()
            if not args:
                await _reply("💡 Укажите номер для проверки. Пример:\n`/check 0555123456`")
                return {"ok": True}
            is_val, _, pdig, pfmt, op_err = auth.normalize_kg_phone(args)
            if not is_val:
                await _reply(f"❌ Номер невалиден: {op_err}")
                return {"ok": True}

            result = await asyncio.to_thread(_check_phone_sync, db, chat_id, pdig)
            if result["status"] == "forbidden":
                await _reply(
                    "❌ Проверять можно только свой номер.\n\n"
                    "Привяжите Telegram через кнопку *«📱 Поделиться номером»*."
                )
                return {"ok": True}

            user = result["user"]
            await _reply(
                f"🔍 *Результат проверки номера {pfmt} ({op_err}):*\n\n"
                f"• Регистрация в Birge: {'✅ Да (Пользователь: ' + auth.escape_telegram_markdown(user['name']) + ')' if user else '❌ Нет'}\n"
                f"• Telegram-бот подключен: {'✅ Да' if result['has_binding'] else '❌ Нет (сообщения не доставляются)'}\n"
                f"• Статус верификации: {'✅ Верифицирован' if user and user['is_verified'] else '⚠️ Не верифицирован'}"
            )
            return {"ok": True}

        if text in ("/test", "🔔 Тест связи", "тест", "проверка"):
            now_time = datetime.now(timezone.utc).strftime("%H:%M:%S UTC")
            await _reply(
                f"🔔 *Тест доставки сообщений пройден!*\n\n"
                f"✅ Связь с ботом Birge активна.\n"
                f"🆔 Ваш Chat ID: `{chat_id}`\n"
                f"⏱ Время проверки: `{now_time}`\n\n"
                f"Уведомления о поездках и коды подтверждения будут доставляться без задержек."
            )
            return {"ok": True}

        if text in ("/help", "❓ Помощь", "помощь"):
            await _reply(
                "ℹ️ *Справка по боту Birge:*\n\n"
                "• Нажмите *«📱 Поделиться номером»* для безопасной привязки аккаунта\n"
                "• `/login` — получить одноразовую ссылку для входа в приложение\n"
                "• `/status` — проверить ваш статус привязки и верификации\n"
                "• `/check <номер>` — проверить наличие номера в системе Birge\n"
                "• `/test` — проверить доставку сообщений\n\n"
                f"🌐 Веб-версия приложения: [Birge]({auth.APP_PUBLIC_URL})\n"
                "🆘 Служба поддержки: @birge_support"
            )
            return {"ok": True}

        await _reply(
            "🔒 Для защиты вашего аккаунта привязка номера телефона выполняется *только* через подтверждённый Telegram-контакт.\n\n"
            "👇 Нажмите кнопку *«📱 Поделиться номером»* внизу для безопасной привязки."
        )
        return {"ok": True}

    except Exception:
        logger.exception("[Telegram Webhook] Update processing failed")
        try:
            await asyncio.to_thread(db.rollback)
        except Exception:
            pass
        return {"ok": True}


@router.get("/internal/get-binding")
def internal_get_binding(
    phone: str,
    x_internal_sync_secret: Optional[str] = Header(None, alias="X-Internal-Sync-Secret"),
    db: Session = Depends(get_db),
):
    """Internal endpoint for syncing Telegram bindings in development."""
    if IS_PRODUCTION or not INTERNAL_SYNC_ENABLED:
        raise HTTPException(status_code=404, detail="Not found")
    if not INTERNAL_SYNC_SECRET:
        raise HTTPException(status_code=503, detail="Internal sync is not configured")
    if not x_internal_sync_secret or not secrets.compare_digest(
        x_internal_sync_secret.encode("utf-8"),
        INTERNAL_SYNC_SECRET.encode("utf-8"),
    ):
        raise HTTPException(status_code=403, detail="Forbidden: Invalid secret")

    phone_digits = "".join(filter(str.isdigit, phone or ""))
    if not phone_digits:
        return {"found": False}

    binding = (
        db.query(models.TelegramBinding)
        .filter(
            (models.TelegramBinding.phone_normalized == phone_digits)
            | (models.TelegramBinding.phone == phone)
            | (models.TelegramBinding.phone_normalized.endswith(phone_digits[-9:]))
        )
        .first()
    )
    if not binding:
        return {"found": False}

    return {
        "found": True,
        "phone": binding.phone,
        "phone_normalized": binding.phone_normalized,
        "chat_id": binding.chat_id,
    }
