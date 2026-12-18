"""Admin paneli: testlar, natijalar, eksport, review. Faqat adminlar (AdminGate + IsAdmin)."""
from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (CallbackQuery, FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup, Message,
                           WebAppInfo)
from sqlalchemy import func, select

from backend.db import session_factory
from backend.models.models import ScanReviewQueue, StudentScan, Test, TestResult, User
from backend.services import results as results_svc, tests_svc, users as users_svc
from backend.services.core import ApiError
from bot.keyboards import kb
from bot.middlewares.auth import IsAdmin
from bot.utils import esc, throttle

router = Router(name="admin")
router.message.filter(IsAdmin())
router.callback_query.filter(IsAdmin())


class Fin(StatesGroup):
    note = State()


async def _admin_user(s, tg) -> User:
    u = await users_svc.ensure_admin_user(s, {"id": tg.id, "first_name": tg.first_name, "last_name": tg.last_name,
                                               "username": tg.username})
    await s.commit()
    return u


async def _need_app(m: Message) -> bool:
    """Mini App kerak bo'lgan bo'limlar uchun: HTTPS manzil sozlanmagan bo'lsa tushunarli xabar."""
    if kb.webapp_ok():
        return True
    await m.answer("⚠️ Mini App manzili (WEBAPP_URL) HTTPS emas yoki sozlanmagan. .env faylida to'g'rilang.")
    return False


def _id(c: CallbackQuery) -> int:
    return int(c.data.split(":")[1])


@router.message(F.text == "➕ Test yaratish")
async def create(m: Message, state: FSMContext):
    await state.clear()
    if await _need_app(m):
        await m.answer("Yangi test yaratish (4 xonali ID, 60 talik yoki 90 talik tanlanadi, javob kaliti) Mini App'da:",
                       reply_markup=kb.open_app("/admin/create", "➕ Yangi test"))


@router.message(F.text == "🗂 Testlar tarixi")
async def history(m: Message, state: FSMContext):
    await state.clear()
    async with session_factory()() as s:
        tests, total = await tests_svc.list_tests(s, None, 1, 12)
    await m.answer(f"🗂 Testlar (jami {total}). Tanlang:", reply_markup=kb.tests_inline(tests, "info"))


@router.callback_query(F.data.regexp(r"^info:\d+$"))
async def info(c: CallbackQuery):
    await c.answer()
    async with session_factory()() as s:
        t = await tests_svc.get_by_id(s, _id(c))
        sm = await tests_svc.summary(s, t)
        st = await results_svc.test_stats(s, t)
    await c.message.answer(
        f"📋 <b>Test #{t.code}</b> {esc(t.name)} · {t.n_questions} talik\nHolat: <b>{t.status}</b>\n"
        f"Natijalar: {sm['results']} · Tekshiruv kutmoqda: {sm['pending_review']} · Navbatda: {sm['processing']}\n"
        f"Eng yuqori: {st['max']} · O'rtacha: {st['avg']} · Eng past: {st['min']}",
        reply_markup=kb.open_app(f"/admin/test/{t.id}", "Mini App'da ochish"))


@router.message(F.text == "🏁 Testni yakunlash")
async def finalize_list(m: Message, state: FSMContext):
    await state.clear()
    async with session_factory()() as s:
        rows = (await s.execute(select(Test).where(Test.status == "ACTIVE").order_by(Test.id.desc()).limit(12))).scalars().all()
    await m.answer("Qaysi testni yakunlaysiz?", reply_markup=kb.tests_inline(rows, "finq"))


@router.callback_query(F.data.regexp(r"^finq:\d+$"))
async def finalize_ask(c: CallbackQuery):
    await c.answer()
    async with session_factory()() as s:
        t = await tests_svc.get_by_id(s, _id(c))
        sm = await tests_svc.summary(s, t)
    unresolved = sm["pending_review"] + sm["processing"]
    txt = (f"🏁 <b>Test #{t.code}</b> yakunlansinmi?\n\nSkanerlangan natijalar: {sm['results']}\n"
           f"Review kutmoqda: {sm['pending_review']}\nNavbatda/jarayonda: {sm['processing']}\n"
           f"Xato skanlar: {sm['rejected'] + sm['failed']}\n\n⚠️ Yakunlangach natijalar qulflanadi.")
    rows = [[InlineKeyboardButton(text="✅ Yakunlash", callback_data=f"fin:{t.id}")]]
    if unresolved:
        txt += f"\n\n❗ {unresolved} ta tekshirilmagan skan bor. Avval ularni ko'rib chiqing."
        rows = []
        if kb.webapp_ok():
            rows.append([InlineKeyboardButton(text="🔍 Tekshirishga o'tish", web_app=WebAppInfo(url=kb.webapp_url("/admin/review")))])
        rows.append([InlineKeyboardButton(text="⚠️ Tekshirmasdan yakunlash (sabab bilan)", callback_data=f"finf:{t.id}")])
    await c.message.answer(txt, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


async def _do_finalize(m: Message, tid: int, tg, force: bool, note: str):
    async with session_factory()() as s:
        admin = await _admin_user(s, tg)
        t = await tests_svc.get_by_id(s, tid)
        await tests_svc.finalize(s, admin, t, force, note)
        files = await results_svc.generate_exports(s, t, admin)
        await s.commit()
        paths = [f.path for f in files if f.kind in ("xlsx", "pdf")]
        st = await results_svc.test_stats(s, t)
    await m.answer(f"✅ Test #{t.code} yakunlandi. Qatnashchilar: {st['count']} · O'rtacha: {st['avg']}")
    for p in paths:
        await m.answer_document(FSInputFile(p))


@router.callback_query(F.data.regexp(r"^fin:\d+$"))
async def finalize_do(c: CallbackQuery):
    await c.answer()
    await c.message.edit_reply_markup(reply_markup=None)         # ikki marta bosilmasin
    await _do_finalize(c.message, _id(c), c.from_user, False, "")


@router.callback_query(F.data.regexp(r"^finf:\d+$"))
async def finalize_force(c: CallbackQuery, state: FSMContext):
    await state.set_state(Fin.note)
    await state.update_data(tid=_id(c))
    await c.message.answer("Tekshirilmagan skanlar qolgani sababini yozing (kamida 5 belgi). Bekor qilish: /cancel",
                           reply_markup=kb.cancel_inline())
    await c.answer()


@router.message(Fin.note, F.text, ~F.text.in_(kb.MENU_TEXTS), ~F.text.startswith("/"))
async def finalize_note(m: Message, state: FSMContext):
    note = m.text.strip()
    if len(note) < 5:
        await m.answer("Sabab kamida 5 belgi bo'lsin. Qayta yozing:")
        return
    data = await state.get_data()
    await state.clear()
    await _do_finalize(m, int(data["tid"]), m.from_user, True, note[:500])


@router.message(F.text == "📊 Natijalar")
async def results_list(m: Message, state: FSMContext):
    await state.clear()
    async with session_factory()() as s:
        tests, _ = await tests_svc.list_tests(s, None, 1, 12)
    await m.answer("Qaysi test natijalari?", reply_markup=kb.tests_inline(tests, "res"))


@router.callback_query(F.data.regexp(r"^res:\d+$"))
async def results_show(c: CallbackQuery):
    await c.answer()
    async with session_factory()() as s:
        t = await tests_svc.get_by_id(s, _id(c))
        rows = await results_svc.result_rows(s, t)
        st = await results_svc.test_stats(s, t)
    top = "\n".join(f"{r.rank}. {esc(r.student_name)} — <b>{r.correct}</b>/{t.n_questions} ({r.percent:.0f}%)" for r in rows[:15])
    await c.message.answer(f"📊 <b>Test #{t.code}</b>\nQatnashchilar: {st['count']} · Eng yuqori {st['max']} · "
                           f"O'rtacha {st['avg']} · Eng past {st['min']}\n\n{top or 'Natija yo‘q'}")


async def _pick_test(m: Message, state: FSMContext, label: str, kind: str):
    await state.clear()
    async with session_factory()() as s:
        tests, _ = await tests_svc.list_tests(s, None, 1, 12)
    await m.answer(f"Qaysi test uchun {label}?", reply_markup=kb.tests_inline(tests, f"file{kind}"))


@router.message(F.text == "📗 Excel yuklab olish")
async def excel(m: Message, state: FSMContext):
    await _pick_test(m, state, "Excel", "xlsx")


@router.message(F.text == "📕 PDF yuklab olish")
async def pdf(m: Message, state: FSMContext):
    await _pick_test(m, state, "PDF", "pdf")


@router.callback_query(F.data.regexp(r"^file(xlsx|pdf):\d+$"))
async def send_file(c: CallbackQuery):
    kind, tid = c.data[4:].split(":")
    if not throttle(f"export:{c.from_user.id}", 8):               # og'ir amal: ketma-ket bosishdan himoya
        await c.answer("Biroz kuting…", show_alert=False)
        return
    await c.answer("Tayyorlanmoqda…")
    async with session_factory()() as s:
        admin = await _admin_user(s, c.from_user)
        t = await tests_svc.get_by_id(s, int(tid))
        files = await results_svc.generate_exports(s, t, admin, (kind,))   # har doim joriy ma'lumot bilan
        await s.commit()
    await c.message.answer_document(FSInputFile(files[0].path), caption=f"Test #{t.code} natijalari")


@router.message(F.text == "🔍 Skanlarni tekshirish")
async def review(m: Message, state: FSMContext):
    await state.clear()
    async with session_factory()() as s:
        n = (await s.execute(select(func.count()).select_from(ScanReviewQueue).where(ScanReviewQueue.status == "OPEN"))).scalar_one()
    await m.answer(f"🔍 Tekshiruv kutayotgan skanlar: <b>{n}</b>", reply_markup=kb.open_app("/admin/review", "Tekshirishni boshlash"))


@router.message(F.text == "📈 Statistika")
async def stats(m: Message, state: FSMContext):
    await state.clear()
    async with session_factory()() as s:
        by = dict((await s.execute(select(Test.status, func.count()).group_by(Test.status))).all())
        students = await users_svc.count_students(s)
        scans = (await s.execute(select(func.count()).select_from(StudentScan))).scalar_one()
        res = (await s.execute(select(func.count()).select_from(TestResult))).scalar_one()
    await m.answer("📈 <b>Statistika</b>\n" + f"O'quvchilar: {students}\nSkanlar: {scans}\nNatijalar: {res}\n"
                   + "\n".join(f"{esc(k)}: {v}" for k, v in by.items()))
