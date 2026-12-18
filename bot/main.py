"""Bot ishga tushirish (polling):  python -m bot.main

Botdan FAQAT adminlar foydalana oladi (bot/middlewares/auth.py). O'quvchilar ro'yxatdan o'tmaydi:
ularni admin qo'shadi va ID raqamini o'zi kiritadi.
"""
import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (BotCommand, CallbackQuery, ChatMemberUpdated, ErrorEvent, MenuButtonDefault,
                           MenuButtonWebApp, Message, WebAppInfo)

from backend.db import init_engine
from backend.logging_setup import setup_logging
from backend.services.core import ApiError
from bot.handlers import admin, admins, start, students
from bot.keyboards import kb
from bot.middlewares.auth import AdminGate
from bot.utils import esc
from config.settings import get_settings

log = logging.getLogger("bot")


def build_dispatcher(storage=None) -> Dispatcher:
    dp = Dispatcher(storage=storage or MemoryStorage())
    gate = AdminGate()
    dp.message.outer_middleware(gate)              # har bir xabar va tugma bosilishi avval admin tekshiruvidan o'tadi
    dp.callback_query.outer_middleware(gate)
    # Tartib muhim: /start, bekor qilish -> menyu bo'limlari -> FSM kiritishlar
    dp.include_router(start.router)
    dp.include_router(admin.router)
    dp.include_router(admins.router)
    dp.include_router(students.router)

    @dp.my_chat_member()
    async def left_alone(ev: ChatMemberUpdated, bot: Bot):
        """Bot guruh/kanalga qo'shilsa -- darhol chiqib ketadi (ma'lumot guruhga tushib qolmasin)."""
        if ev.chat.type != "private" and ev.new_chat_member.status in ("member", "administrator"):
            try:
                await bot.leave_chat(ev.chat.id)
            except Exception:  # noqa: BLE001
                pass

    @dp.error()
    async def on_error(event: ErrorEvent):
        exc, upd = event.exception, event.update
        if isinstance(exc, ApiError):
            text = f"❌ {esc(exc.message)}"
        else:
            if "message is not modified" in str(exc):
                return True
            log.error("bot xatosi: %s", exc, exc_info=exc)
            text = "❌ Kutilmagan xatolik yuz berdi. Qayta urinib ko'ring."
        try:
            if upd.callback_query:
                await upd.callback_query.answer(text.replace("<", "").replace(">", "")[:190], show_alert=True)
            elif upd.message:
                await upd.message.answer(text)
        except Exception:  # noqa: BLE001
            pass
        return True

    return dp


async def _pick_storage(url: str):
    if url:
        try:
            from aiogram.fsm.storage.redis import RedisStorage
            st = RedisStorage.from_url(url, state_ttl=3600, data_ttl=3600)      # tashlab ketilgan amallar 1 soatda tozalanadi
            await st.redis.ping()
            return st
        except Exception:  # noqa: BLE001
            log.warning("Redis ishlamayapti, MemoryStorage ishlatiladi")
    return MemoryStorage()


async def main() -> None:
    setup_logging()
    s = get_settings()
    if not s.bot_token:
        raise SystemExit("BOT_TOKEN sozlanmagan (.env)")
    if not s.admin_ids:
        raise SystemExit("ADMIN_TELEGRAM_IDS bo'sh: kamida bitta ega (admin) Telegram ID si kerak (.env)")
    if not kb.webapp_ok():
        log.warning("WEBAPP_URL HTTPS emas (%s): Mini App tugmalari ko'rsatilmaydi", s.webapp_url)
    init_engine()
    bot = Bot(token=s.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = build_dispatcher(await _pick_storage(s.redis_url))
    try:
        await bot.set_chat_menu_button(menu_button=MenuButtonDefault())          # hamma uchun oddiy menyu
        await bot.set_my_commands([BotCommand(command="start", description="Boshlash"),
                                   BotCommand(command="help", description="Yordam"),
                                   BotCommand(command="cancel", description="Amalni bekor qilish")])
        if kb.webapp_ok():
            for oid in s.admin_ids:                                              # Mini App tugmasi faqat adminlarga
                try:
                    await bot.set_chat_menu_button(chat_id=oid, menu_button=MenuButtonWebApp(
                        text="Ilova", web_app=WebAppInfo(url=kb.webapp_url("/admin"))))
                except Exception:  # noqa: BLE001
                    pass
    except Exception:  # noqa: BLE001
        log.warning("bot sozlamalari o'rnatilmadi", exc_info=True)
    log.info("bot ishga tushdi (egalar: %d ta)", len(s.admin_ids))
    await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())


if __name__ == "__main__":
    asyncio.run(main())
