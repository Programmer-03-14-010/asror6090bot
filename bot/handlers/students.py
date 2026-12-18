"""O'quvchilarni boshqarish. O'quvchi ID raqamini ADMIN kiritadi (bot o'zi ID bermaydi).

Imkoniyatlar: bittalab qo'shish, ko'plab qo'shish (matn / CSV / Excel), qidirish, ismi/ID/telefonini tahrirlash,
faolsizlantirish. Har bir o'zgarish audit logga yoziladi.
"""
import asyncio
import io
import logging
import math

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy import select

from backend.db import session_factory
from backend.models.models import User
from backend.services import users as users_svc
from backend.services.core import ApiError
from bot.keyboards import kb
from bot.middlewares.auth import IsAdmin
from bot.utils import esc

log = logging.getLogger("bot.students")
router = Router(name="students")
router.message.filter(IsAdmin())
router.callback_query.filter(IsAdmin())

PAGE = 8
MAX_FILE = 1_000_000
# Menyu tugmalari va /buyruqlar FSM kirishi sifatida qabul qilinmaydi (ular o'z handleriga tushadi)
TEXT = F.text & ~F.text.in_(kb.MENU_TEXTS) & ~F.text.startswith("/")


class AddStudent(StatesGroup):
    code = State()
    name = State()
    phone = State()
    confirm = State()


class EditStudent(StatesGroup):
    name = State()
    code = State()
    phone = State()


class SearchStudent(StatesGroup):
    q = State()


class BulkStudents(StatesGroup):
    wait = State()
    confirm = State()


def _ikb(*rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[list(r) for r in rows])


def _btn(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data)


async def _admin(s, tg) -> User:
    u = await users_svc.ensure_admin_user(s, {"id": tg.id, "first_name": tg.first_name, "last_name": tg.last_name,
                                               "username": tg.username})
    await s.commit()
    return u


def _n() -> int:
    from config.settings import get_settings
    return get_settings().student_id_digits


# =================== bittalab qo'shish ===================
async def _ask_code(target: Message):
    n = _n()
    await target.answer(f"➕ <b>Yangi o'quvchi</b>\n\n1/3 · O'quvchi <b>ID raqamini</b> kiriting — aynan {n} xonali son "
                        f"(masalan: <code>{'7'.zfill(n)}</code>). Shu raqamni o'quvchi titul varag'iga bo'yaydi.",
                        reply_markup=kb.cancel_inline())


@router.message(F.text == "➕ O'quvchi qo'shish")
async def add_start(m: Message, state: FSMContext):
    await state.clear()
    await state.set_state(AddStudent.code)
    await _ask_code(m)


@router.callback_query(F.data == "st_add")
async def add_start_cb(c: CallbackQuery, state: FSMContext):
    await c.answer()
    await state.clear()
    await state.set_state(AddStudent.code)
    await _ask_code(c.message)


@router.message(AddStudent.code, TEXT)
async def add_code(m: Message, state: FSMContext):
    try:
        code = users_svc.validate_student_code(m.text)
    except ApiError as e:
        await m.answer(f"❌ {esc(e.message)}\nQayta kiriting:")
        return
    async with session_factory()() as s:
        holder = (await s.execute(select(User).where(User.student_code == code))).scalar_one_or_none()
    if holder:
        await m.answer(f"❌ <code>{code}</code> raqami band: <b>{esc(holder.full_name)}</b>.\nBoshqa ID kiriting:")
        return
    await state.update_data(code=code)
    await state.set_state(AddStudent.name)
    await m.answer(f"ID: <code>{code}</code> ✅\n\n2/3 · O'quvchining <b>ism va familiyasini</b> to'liq yozing.\n"
                   f"Namuna: {kb.NAME_PLACEHOLDER}", reply_markup=kb.cancel_inline())


@router.message(AddStudent.name, TEXT)
async def add_name(m: Message, state: FSMContext):
    try:
        name = users_svc.validate_full_name(m.text)
    except ApiError as e:
        await m.answer(f"❌ {esc(e.message)}")
        return
    await state.update_data(name=name)
    await state.set_state(AddStudent.phone)
    await m.answer("3/3 · <b>Telefon raqami</b> (ixtiyoriy). Namuna: +998 90 123 45 67",
                   reply_markup=_ikb([_btn("⏭ O'tkazib yuborish", "st_skip_phone")], [_btn(kb.CANCEL, "cancel")]))


async def _show_confirm(target: Message, state: FSMContext):
    d = await state.get_data()
    await state.set_state(AddStudent.confirm)
    await target.answer(f"Tekshiring:\n\n🆔 ID: <code>{d['code']}</code>\n👤 {esc(d['name'])}\n📞 {esc(d.get('phone') or '—')}",
                        reply_markup=_ikb([_btn("✅ Saqlash", "st_save")], [_btn(kb.CANCEL, "cancel")]))


@router.message(AddStudent.phone, TEXT)
async def add_phone(m: Message, state: FSMContext):
    try:
        phone = users_svc.normalize_phone(m.text)
    except ApiError as e:
        await m.answer(f"❌ {esc(e.message)}\nQayta yozing yoki «O'tkazib yuborish» ni bosing.")
        return
    await state.update_data(phone=phone)
    await _show_confirm(m, state)


@router.callback_query(AddStudent.phone, F.data == "st_skip_phone")
async def add_skip_phone(c: CallbackQuery, state: FSMContext):
    await c.answer()
    await state.update_data(phone=None)
    await _show_confirm(c.message, state)


@router.callback_query(AddStudent.confirm, F.data == "st_save")
async def add_save(c: CallbackQuery, state: FSMContext):
    await c.answer()
    d = await state.get_data()
    await c.message.edit_reply_markup(reply_markup=None)
    try:
        async with session_factory()() as s:
            admin = await _admin(s, c.from_user)
            u = await users_svc.create_student(s, admin, d["name"], d["code"], d.get("phone"))
            await s.commit()
    except ApiError as e:                                    # masalan, shu orada boshqa admin shu ID ni oldi
        await state.clear()
        await c.message.answer(f"❌ {esc(e.message)}", reply_markup=_ikb([_btn("🔁 Qayta urinish", "st_add")]))
        return
    await state.clear()
    await c.message.answer(f"✅ Qo'shildi: <code>{u.student_code}</code> — <b>{esc(u.full_name)}</b>",
                           reply_markup=_ikb([_btn("➕ Yana qo'shish", "st_add")], [_btn("👤 Kartani ochish", f"stu:{u.id}")]))


@router.callback_query(F.data.in_({"st_save", "st_skip_phone"}))
async def stale_button(c: CallbackQuery):
    await c.answer("Bu tugma eskirgan. Qaytadan boshlang.", show_alert=True)


# =================== ro'yxat / qidirish / karta ===================
async def _render_list(target: Message, state: FSMContext, page: int, edit: bool = False):
    q = (await state.get_data()).get("sq", "")
    async with session_factory()() as s:
        rows, total = await users_svc.search_students(s, q, page + 1, PAGE)
    pages = max(1, math.ceil(total / PAGE))
    if page >= pages:
        page = pages - 1
    btns = [[_btn(f"{'🚫 ' if not u.is_active else ''}{u.student_code} · {u.full_name}"[:60], f"stu:{u.id}")] for u in rows]
    nav = []
    if page > 0:
        nav.append(_btn("⬅️", f"stp:{page - 1}"))
    nav.append(_btn(f"{page + 1}/{pages}", "noop"))
    if page + 1 < pages:
        nav.append(_btn("➡️", f"stp:{page + 1}"))
    btns.append(nav)
    btns.append([_btn("🔎 Qidirish", "st_search"), _btn("➕ Qo'shish", "st_add")])
    btns.append([_btn("📥 Ko'plab qo'shish", "st_bulk")])
    if q:
        btns.append([_btn("✖️ Qidiruvni tozalash", "st_clear")])
    text = f"👥 <b>O'quvchilar</b>: jami {total}" + (f"\n🔎 Qidiruv: <i>{esc(q)}</i>" if q else "")
    if not rows:
        text += "\n\nHech narsa topilmadi."
    mk = InlineKeyboardMarkup(inline_keyboard=btns)
    if edit:
        try:
            await target.edit_text(text, reply_markup=mk)
            return
        except Exception:  # noqa: BLE001 (xabar o'zgarmagan bo'lishi mumkin)
            pass
    await target.answer(text, reply_markup=mk)


@router.message(F.text == "👥 O'quvchilar")
async def students_menu(m: Message, state: FSMContext):
    await state.clear()
    await _render_list(m, state, 0)


@router.callback_query(F.data.regexp(r"^stp:\d+$"))
async def students_page(c: CallbackQuery, state: FSMContext):
    await c.answer()
    await _render_list(c.message, state, int(c.data.split(":")[1]), edit=True)


@router.callback_query(F.data == "st_clear")
async def search_clear(c: CallbackQuery, state: FSMContext):
    await c.answer()
    await state.clear()
    await _render_list(c.message, state, 0, edit=True)


@router.callback_query(F.data == "st_search")
async def search_start(c: CallbackQuery, state: FSMContext):
    await c.answer()
    await state.clear()
    await state.set_state(SearchStudent.q)
    await c.message.answer("🔎 Ism, ID yoki telefon raqamining bir qismini yozing:", reply_markup=kb.cancel_inline())


@router.message(SearchStudent.q, TEXT)
async def search_do(m: Message, state: FSMContext):
    await state.clear()
    await state.update_data(sq=m.text.strip()[:60])
    await _render_list(m, state, 0)


def _card(u: User) -> str:
    return (f"👤 <b>{esc(u.full_name)}</b>\n🆔 ID: <code>{u.student_code}</code>\n📞 {esc(u.phone or '—')}\n"
            f"Holat: {'✅ faol' if u.is_active else '🚫 faolsizlantirilgan'}")


def _card_kb(u: User) -> InlineKeyboardMarkup:
    return _ikb([_btn("✏️ Ism", f"stn:{u.id}"), _btn("🔢 ID", f"stc:{u.id}"), _btn("📞 Telefon", f"stt:{u.id}")],
                [_btn("🚫 Faolsizlantirish" if u.is_active else "✅ Faollashtirish", f"sta:{u.id}")],
                [_btn("⬅️ Ro'yxat", "stp:0")])


async def _send_card(target: Message, uid: int, edit: bool = False):
    async with session_factory()() as s:
        u = await users_svc.get_student(s, uid)
    if edit:
        try:
            await target.edit_text(_card(u), reply_markup=_card_kb(u))
            return
        except Exception:  # noqa: BLE001
            pass
    await target.answer(_card(u), reply_markup=_card_kb(u))


@router.callback_query(F.data.regexp(r"^stu:\d+$"))
async def card(c: CallbackQuery, state: FSMContext):
    await c.answer()
    await state.set_state(None)
    await _send_card(c.message, int(c.data.split(":")[1]), edit=True)


@router.callback_query(F.data.regexp(r"^sta:\d+$"))
async def toggle_active(c: CallbackQuery):
    uid = int(c.data.split(":")[1])
    async with session_factory()() as s:
        admin = await _admin(s, c.from_user)
        u = await users_svc.get_student(s, uid)
        await users_svc.update_student(s, admin, u, is_active=not u.is_active)
        await s.commit()
    await c.answer("Faolsizlantirildi" if not u.is_active else "Faollashtirildi")
    await _send_card(c.message, uid, edit=True)


_EDIT_PROMPT = {
    "n": (EditStudent.name, "✏️ Yangi <b>ism va familiyani</b> yozing:"),
    "c": (EditStudent.code, "🔢 Yangi <b>ID</b> ni yozing (faqat skan/natijasi hali yo'q o'quvchining ID sini o'zgartirish mumkin):"),
    "t": (EditStudent.phone, "📞 Yangi <b>telefon</b> raqamini yozing (o'chirish uchun «-» yozing):"),
}


@router.callback_query(F.data.regexp(r"^st[nct]:\d+$"))
async def edit_start(c: CallbackQuery, state: FSMContext):
    await c.answer()
    what, uid = c.data[2], int(c.data.split(":")[1])
    st, prompt = _EDIT_PROMPT[what]
    await state.clear()
    await state.set_state(st)
    await state.update_data(uid=uid)
    await c.message.answer(prompt, reply_markup=kb.cancel_inline())


async def _apply_edit(m: Message, state: FSMContext, field: str):
    d = await state.get_data()
    uid, raw = int(d["uid"]), m.text.strip()
    try:
        async with session_factory()() as s:
            admin = await _admin(s, m.from_user)
            u = await users_svc.get_student(s, uid)
            if field == "phone":
                await users_svc.update_student(s, admin, u, phone=None if raw in ("-", "—") else raw)
            else:
                await users_svc.update_student(s, admin, u, **{field: raw})
            await s.commit()
    except ApiError as e:
        await m.answer(f"❌ {esc(e.message)}\nQayta yozing yoki /cancel.")
        return
    await state.clear()
    await m.answer("✅ Saqlandi.")
    await _send_card(m, uid)


@router.message(EditStudent.name, TEXT)
async def edit_name(m: Message, state: FSMContext):
    await _apply_edit(m, state, "full_name")


@router.message(EditStudent.code, TEXT)
async def edit_code(m: Message, state: FSMContext):
    await _apply_edit(m, state, "student_code")


@router.message(EditStudent.phone, TEXT)
async def edit_phone(m: Message, state: FSMContext):
    await _apply_edit(m, state, "phone")


# =================== ko'plab qo'shish ===================
BULK_HELP = ("📥 <b>Ko'plab o'quvchi qo'shish</b>\n\nHar bir qatorga bittadan yozing: <code>ID  Ism Familiya  Telefon</code> "
             "(telefon ixtiyoriy). Masalan:\n<code>0101 Ali Valiyev +998901234567\n0102 Madina Karimova</code>\n\n"
             "Yoki <b>.xlsx / .csv</b> fayl yuboring: 1-ustun — ID, 2-ustun — ism-familiya, 3-ustun — telefon "
             f"(eng ko'pi bilan {users_svc.MAX_BULK} qator, fayl ≤ 1 MB).")


@router.callback_query(F.data == "st_bulk")
async def bulk_start(c: CallbackQuery, state: FSMContext):
    await c.answer()
    await state.clear()
    await state.set_state(BulkStudents.wait)
    await c.message.answer(BULK_HELP, reply_markup=kb.cancel_inline())


def _preview(good, bad) -> str:
    lines = [f"✅ To'g'ri: <b>{len(good)}</b> ta   ❌ Xato: <b>{len(bad)}</b> ta"]
    for b in bad[:15]:
        lines.append(f"• {b['line']}-qator <code>{esc(b['student_code'])}</code>: {esc(b['reason'])[:90]}")
    if len(bad) > 15:
        lines.append(f"… va yana {len(bad) - 15} ta xato")
    return "\n".join(lines)


async def _bulk_preview(m: Message, state: FSMContext, rows):
    try:
        good, bad = users_svc.validate_bulk(rows)
    except ApiError as e:
        await m.answer(f"❌ {esc(e.message)}")
        return
    if not rows:
        await m.answer("Qator topilmadi. Qayta yuboring.")
        return
    # bazada band ID larni ham oldindan ko'rsatamiz
    async with session_factory()() as s:
        taken = {c for (c,) in (await s.execute(select(User.student_code).where(
            User.student_code.in_([g["student_code"] for g in good])))).all()} if good else set()
    still = []
    for g in good:
        if g["student_code"] in taken:
            bad.append({"line": g["line"], "student_code": g["student_code"], "reason": "bu ID bazada band"})
        else:
            still.append(g)
    bad.sort(key=lambda b: b["line"])
    if not still:
        await m.answer(_preview(still, bad) + "\n\nQo'shiladigan o'quvchi yo'q. To'g'rilab qayta yuboring.",
                       reply_markup=kb.cancel_inline())
        return
    await state.update_data(rows=still)
    await state.set_state(BulkStudents.confirm)
    await m.answer(_preview(still, bad) + f"\n\nXatolar o'tkazib yuboriladi. {len(still)} ta o'quvchi qo'shilsinmi?",
                   reply_markup=_ikb([_btn(f"✅ {len(still)} tasini qo'shish", "st_bulk_ok")], [_btn(kb.CANCEL, "cancel")]))


@router.message(BulkStudents.wait, TEXT)
async def bulk_text(m: Message, state: FSMContext):
    if len(m.text) > 100_000:
        await m.answer("Xabar juda katta. Fayl sifatida yuboring.")
        return
    await _bulk_preview(m, state, users_svc.parse_bulk_text(m.text))


@router.message(BulkStudents.wait, F.document)
async def bulk_file(m: Message, state: FSMContext, bot: Bot):
    doc = m.document
    name = (doc.file_name or "").lower()
    if doc.file_size and doc.file_size > MAX_FILE:
        await m.answer("Fayl 1 MB dan oshmasin.")
        return
    if not name.endswith((".csv", ".xlsx")):
        await m.answer("Faqat .xlsx yoki .csv fayl qabul qilinadi.")
        return
    buf = io.BytesIO()
    await bot.download(doc, destination=buf)
    data = buf.getvalue()
    if len(data) > MAX_FILE:
        await m.answer("Fayl 1 MB dan oshmasin.")
        return
    try:
        if name.endswith(".xlsx"):
            table = await asyncio.get_running_loop().run_in_executor(None, users_svc.read_xlsx_rows, data)
        else:
            table = users_svc.read_csv_rows(data)
    except Exception:  # noqa: BLE001
        log.info("fayl o'qilmadi", exc_info=True)
        await m.answer("❌ Faylni o'qib bo'lmadi. Namunaga qarang va qayta yuboring.")
        return
    await _bulk_preview(m, state, users_svc.parse_bulk_table(table))


@router.callback_query(BulkStudents.confirm, F.data == "st_bulk_ok")
async def bulk_do(c: CallbackQuery, state: FSMContext):
    await c.answer()
    await c.message.edit_reply_markup(reply_markup=None)
    d = await state.get_data()
    await state.clear()
    rows = [(g["line"], g["student_code"], g["full_name"], g.get("phone")) for g in d.get("rows", [])]
    async with session_factory()() as s:
        admin = await _admin(s, c.from_user)
        res = await users_svc.bulk_create(s, admin, rows)
        await s.commit()
    txt = f"✅ Qo'shildi: <b>{res['created']}</b> ta o'quvchi."
    if res["errors"]:
        txt += f"\n❌ Qo'shilmadi: {len(res['errors'])} ta\n" + "\n".join(
            f"• <code>{esc(e['student_code'])}</code>: {esc(e['reason'])[:90]}" for e in res["errors"][:15])
    await c.message.answer(txt, reply_markup=_ikb([_btn("👥 Ro'yxat", "stp:0")]))


@router.callback_query(F.data == "st_bulk_ok")
async def bulk_stale(c: CallbackQuery):
    await c.answer("Bu tugma eskirgan.", show_alert=True)
