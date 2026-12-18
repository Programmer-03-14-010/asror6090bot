"""Adminlarni boshqarish: ro'yxat, yangi admin qo'shish (har qanday admin), adminni o'chirish (faqat egalar)."""
import logging

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from backend.db import session_factory
from backend.services import admins as admins_svc, users as users_svc
from backend.services.core import ApiError
from bot.keyboards import kb
from bot.middlewares.auth import IsAdmin
from bot.utils import esc, safe_send

log = logging.getLogger("bot.admins")
router = Router(name="admins")
router.message.filter(IsAdmin())
router.callback_query.filter(IsAdmin())


class AddAdmin(StatesGroup):
    ask = State()
    confirm = State()


def _label(a: dict) -> str:
    who = esc(a["name"]) if a.get("name") else "ismi noma'lum"
    un = f" @{esc(a['username'])}" if a.get("username") else ""
    return f"{'👑' if a['is_owner'] else '👮'} {who}{un} — <code>{a['telegram_id']}</code>"


async def _show(target: Message, tg_id: int, edit: bool = False):
    async with session_factory()() as s:
        items = await admins_svc.list_admins(s)
    owner = admins_svc.is_owner(tg_id)
    text = (f"👮 <b>Adminlar</b> ({len(items)})\n\n" + "\n".join(_label(a) for a in items) +
            "\n\n👑 — egasi (o'chirib bo'lmaydi). Har qanday admin yangi admin qo'sha oladi; "
            "adminni faqat egalar o'chira oladi.")
    rows = [[InlineKeyboardButton(text="➕ Admin qo'shish", callback_data="adm_add")]]
    if owner:
        for a in items:
            if not a["is_owner"]:
                title = (a.get("name") or str(a["telegram_id"]))[:30]
                rows.append([InlineKeyboardButton(text=f"❌ {title} ni o'chirish", callback_data=f"adm_rm:{a['telegram_id']}")])
    mk = InlineKeyboardMarkup(inline_keyboard=rows)
    if edit:
        try:
            await target.edit_text(text, reply_markup=mk)
            return
        except Exception:  # noqa: BLE001
            pass
    await target.answer(text, reply_markup=mk)


@router.message(F.text == "👮 Adminlar")
async def admins_menu(m: Message, state: FSMContext):
    await state.clear()
    await _show(m, m.from_user.id)


@router.callback_query(F.data == "adm_add")
async def add_start(c: CallbackQuery, state: FSMContext):
    await c.answer()
    await state.clear()
    await state.set_state(AddAdmin.ask)
    await c.message.answer("➕ <b>Yangi admin</b>\n\nPastdagi tugma orqali Telegramdan foydalanuvchini tanlang yoki uning "
                           "<b>Telegram ID</b> raqamini yozing (foydalanuvchi botda /id yuborsa, ID sini ko'radi).",
                           reply_markup=kb.pick_user_kb())


async def _got_id(m: Message, state: FSMContext, bot: Bot, raw):
    try:
        tg_id = admins_svc.parse_tg_id(raw)
    except ApiError as e:
        await m.answer(f"❌ {esc(e.message)}")
        return
    async with session_factory()() as s:
        if admins_svc.is_owner(tg_id) or await admins_svc.is_admin(s, tg_id):
            await m.answer("ℹ️ Bu foydalanuvchi allaqachon admin.", reply_markup=kb.admin_menu())
            await state.clear()
            return
    who = ""
    try:                                                      # ism faqat foydalanuvchi botni ishga tushirgan bo'lsa ma'lum
        ch = await bot.get_chat(tg_id)
        who = f" ({esc(ch.full_name or '')}{' @' + esc(ch.username) if ch.username else ''})"
    except Exception:  # noqa: BLE001
        pass
    await state.update_data(new_id=tg_id)
    await state.set_state(AddAdmin.confirm)
    await m.answer(f"Telegram ID <code>{tg_id}</code>{who} <b>admin</b> qilinsinmi?\n\n"
                   "⚠️ Admin barcha o'quvchilar, testlar va natijalarni ko'ra va o'zgartira oladi.",
                   reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                       [InlineKeyboardButton(text="✅ Ha, admin qilish", callback_data="adm_add_ok")],
                       [InlineKeyboardButton(text=kb.CANCEL, callback_data="cancel")]]))


@router.message(AddAdmin.ask, F.users_shared)
async def add_shared(m: Message, state: FSMContext, bot: Bot):
    us = m.users_shared
    ids = [u.user_id for u in (us.users or [])] or list(us.user_ids or [])
    if not ids:
        await m.answer("Foydalanuvchi tanlanmadi.")
        return
    await _got_id(m, state, bot, ids[0])


@router.message(AddAdmin.ask, F.text, ~F.text.in_(kb.MENU_TEXTS), ~F.text.startswith("/"))
async def add_text(m: Message, state: FSMContext, bot: Bot):
    await _got_id(m, state, bot, m.text)


@router.callback_query(AddAdmin.confirm, F.data == "adm_add_ok")
async def add_confirm(c: CallbackQuery, state: FSMContext, bot: Bot):
    await c.answer()
    d = await state.get_data()
    await state.clear()
    await c.message.edit_reply_markup(reply_markup=None)
    new_id = int(d["new_id"])
    try:
        async with session_factory()() as s:
            actor = await users_svc.ensure_admin_user(s, {"id": c.from_user.id, "first_name": c.from_user.first_name,
                                                          "last_name": c.from_user.last_name, "username": c.from_user.username})
            await admins_svc.add_admin(s, actor, new_id)
            await s.commit()
            others = await admins_svc.other_admin_ids(s, exclude=c.from_user.id)
    except ApiError as e:
        await c.message.answer(f"❌ {esc(e.message)}", reply_markup=kb.admin_menu())
        return
    log.warning("admin qo'shildi: %s (qo'shgan: %s)", new_id, c.from_user.id)
    await c.message.answer(f"✅ <code>{new_id}</code> admin qilindi.", reply_markup=kb.admin_menu())
    await safe_send(bot, new_id, "✅ Sizni <b>admin</b> etib tayinlashdi. Botni boshlash uchun /start bosing.")
    note = f"👮 {esc(c.from_user.full_name)} (<code>{c.from_user.id}</code>) yangi admin qo'shdi: <code>{new_id}</code>"
    for oid in others:
        if oid != new_id:
            await safe_send(bot, oid, note)


@router.callback_query(F.data == "adm_add_ok")
async def add_stale(c: CallbackQuery):
    await c.answer("Bu tugma eskirgan.", show_alert=True)


@router.callback_query(F.data.regexp(r"^adm_rm:\d+$"))
async def rm_ask(c: CallbackQuery):
    if not admins_svc.is_owner(c.from_user.id):
        await c.answer("⛔ Adminni faqat egalar o'chira oladi", show_alert=True)
        return
    await c.answer()
    tg_id = int(c.data.split(":")[1])
    await c.message.answer(f"<code>{tg_id}</code> adminlikdan olib tashlansinmi?",
                           reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                               [InlineKeyboardButton(text="✅ Ha, o'chirish", callback_data=f"adm_rmok:{tg_id}")],
                               [InlineKeyboardButton(text=kb.CANCEL, callback_data="cancel")]]))


@router.callback_query(F.data.regexp(r"^adm_rmok:\d+$"))
async def rm_do(c: CallbackQuery, bot: Bot):
    tg_id = int(c.data.split(":")[1])
    try:
        async with session_factory()() as s:
            actor = await users_svc.ensure_admin_user(s, {"id": c.from_user.id, "first_name": c.from_user.first_name,
                                                          "last_name": c.from_user.last_name, "username": c.from_user.username})
            await admins_svc.remove_admin(s, actor, tg_id)          # egalik serverda yana tekshiriladi
            await s.commit()
    except ApiError as e:
        await c.answer(e.message, show_alert=True)
        return
    log.warning("admin o'chirildi: %s (o'chirgan: %s)", tg_id, c.from_user.id)
    await c.answer("O'chirildi")
    await c.message.edit_reply_markup(reply_markup=None)
    await safe_send(bot, tg_id, "ℹ️ Sizning adminlik huquqingiz olib tashlandi.")
    await _show(c.message, c.from_user.id)
