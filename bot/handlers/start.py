"""/start, yordam, bekor qilish. Hammasi faqat adminlar uchun (AdminGate + IsAdmin)."""
import logging

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, MenuButtonWebApp, Message, WebAppInfo

from backend.db import session_factory
from backend.services import admins as admins_svc, users as users_svc
from bot.keyboards import kb
from bot.middlewares.auth import IsAdmin
from bot.utils import esc

log = logging.getLogger("bot.start")
router = Router(name="start")
router.message.filter(IsAdmin())
router.callback_query.filter(IsAdmin())

HELP = (
    "ℹ️ <b>Yordam</b>\n\n"
    "<b>O'quvchilar.</b> O'quvchi ID raqamini <u>siz</u> belgilaysiz: «➕ O'quvchi qo'shish» → 4 xonali ID → ism → telefon. "
    "Ko'p o'quvchini bir yo'la qo'shish: «👥 O'quvchilar» → «📥 Ko'plab qo'shish» (matn yoki Excel/CSV).\n"
    "<b>Test.</b> «➕ Test yaratish» — 60 yoki 90 talik test va javoblar kaliti (Mini App'da).\n"
    "<b>Skaner.</b> Titullarni Mini App orqali siz skanerlaysiz: ID bazada bo'lmasa skan «tekshiruv»ga tushadi.\n"
    "<b>Adminlar.</b> «👮 Adminlar» — yangi admin qo'shish (adminni faqat egalar o'chira oladi).\n\n"
    "Buyruqlar: /start · /cancel (joriy amalni bekor qilish) · /id (Telegram ID)")


async def _remember_admin(m: Message) -> None:
    tg = m.from_user
    async with session_factory()() as s:
        await users_svc.ensure_admin_user(s, {"id": tg.id, "first_name": tg.first_name, "last_name": tg.last_name,
                                              "username": tg.username})
        await s.commit()


@router.message(CommandStart())
@router.message(Command("admin"))
async def start(m: Message, state: FSMContext, bot: Bot):
    await state.clear()
    await _remember_admin(m)
    if kb.webapp_ok():
        try:                                              # Mini App tugmasi faqat shu admin uchun
            await bot.set_chat_menu_button(chat_id=m.chat.id, menu_button=MenuButtonWebApp(
                text="Ilova", web_app=WebAppInfo(url=kb.webapp_url("/admin"))))
        except Exception:  # noqa: BLE001
            log.info("menu tugmasi o'rnatilmadi chat=%s", m.chat.id)
    role = "👑 egasi" if admins_svc.is_owner(m.from_user.id) else "👮 admin"
    await m.answer(f"Assalomu alaykum, <b>{esc(m.from_user.full_name)}</b>! Siz — {role}.\n"
                   "<b>Asrorxo'ja Education</b> imtihon tekshirish boti.", reply_markup=kb.admin_menu())
    app = kb.open_app("/admin")
    if app:
        await m.answer("To'liq boshqaruv — Mini App'da:", reply_markup=app)


@router.message(Command("help"))
@router.message(F.text == "ℹ️ Yordam")
async def help_(m: Message, state: FSMContext):
    await state.clear()
    await m.answer(HELP)


@router.message(Command("id"))
async def my_id(m: Message):
    await m.answer(f"Sizning Telegram ID: <code>{m.from_user.id}</code>")


@router.message(Command("cancel"))
@router.message(F.text == kb.CANCEL)
async def cancel(m: Message, state: FSMContext):
    await state.clear()
    await m.answer("Bekor qilindi.", reply_markup=kb.admin_menu())


@router.callback_query(F.data == "cancel")
async def cancel_cb(c: CallbackQuery, state: FSMContext):
    await state.clear()
    await c.answer("Bekor qilindi")
    if c.message:
        try:
            await c.message.edit_reply_markup(reply_markup=None)
        except Exception:  # noqa: BLE001
            pass
        await c.message.answer("Bekor qilindi.", reply_markup=kb.admin_menu())


@router.callback_query(F.data == "noop")
async def noop(c: CallbackQuery):
    await c.answer()
