"""Kirish eshigi: botdan FAQAT adminlar foydalana oladi.

Har bir xabar/tugma bosilishi handlerga yetmasdan oldin shu yerda tekshiriladi (admin ro'yxati bazadan har safar
o'qiladi, shuning uchun adminlik olib tashlansa -- darhol kuchga kiradi). Xatolik bo'lsa (masalan, baza ishlamasa) --
ruxsat BERILMAYDI (fail-closed). Guruh/kanallardagi xabarlar umuman e'tiborga olinmaydi.
"""
from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable, Dict

from aiogram import BaseMiddleware
from aiogram.filters import Filter
from aiogram.types import CallbackQuery, Message, ReplyKeyboardRemove, TelegramObject

from backend.db import session_factory
from backend.services import admins as admins_svc
from bot.utils import throttle

log = logging.getLogger("bot.auth")

DENY_TEXT = ("⛔ <b>Bu bot faqat adminlar uchun.</b>\n\n"
             "Foydalanish uchun admin sizga ruxsat berishi kerak. Sizning Telegram ID raqamingiz:\n"
             "<code>{uid}</code>\n"
             "Shu raqamni adminga yuboring.")


class AdminGate(BaseMiddleware):
    async def __call__(self, handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
                       event: TelegramObject, data: Dict[str, Any]) -> Any:
        user = data.get("event_from_user")
        chat = data.get("event_chat")
        if user is None or user.is_bot:
            return None
        if chat is not None and chat.type != "private":      # guruh/kanal: hech narsa qilmaymiz
            return None
        async with session_factory()() as s:
            ok = await admins_svc.is_admin(s, user.id)
        if not ok:
            await self._deny(event, user.id)
            return None
        data["is_admin"] = True
        return await handler(event, data)

    @staticmethod
    async def _deny(event: TelegramObject, uid: int) -> None:
        try:
            if isinstance(event, CallbackQuery):
                await event.answer("⛔ Ruxsat yo'q", show_alert=True)
            elif isinstance(event, Message) and throttle(f"deny:{uid}", 30):     # spam bo'lmasligi uchun
                await event.answer(DENY_TEXT.format(uid=uid), reply_markup=ReplyKeyboardRemove())
        except Exception:  # noqa: BLE001
            log.info("rad etish xabari yuborilmadi uid=%s", uid)
        log.info("ruxsatsiz urinish uid=%s", uid)


class IsAdmin(Filter):
    """Ikkinchi himoya qatlami: middleware o'rnatmagan bo'lsa ham handlerlar ishlamaydi."""
    async def __call__(self, event: TelegramObject, is_admin: bool = False) -> bool:
        return bool(is_admin)
