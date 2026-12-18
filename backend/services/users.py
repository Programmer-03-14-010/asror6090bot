"""Foydalanuvchilar va o'quvchilar.

MUHIM: o'quvchi ID (student_code) ni bot/tizim O'ZI BERMAYDI -- uni faqat ADMIN kiritadi.
O'quvchilar o'zlari ro'yxatdan o'tmaydi va botdan foydalanmaydi; ularni admin qo'shadi.
Admin hisoblari ham `users` jadvalida turadi (skan/audit uchun), lekin student_code = NULL.
"""
from __future__ import annotations

import csv
import io
import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.models import StudentScan, TestResult, User
from backend.services.core import ApiError, audit
from config.settings import get_settings
from omr.id_reader import luhn_valid

NAME_RE = re.compile(r"^[A-Za-zА-Яа-яЁёЎўҚқҒғҲҳ'’ʻʼ`\-\. ]{3,100}$")
MAX_BULK = 1000
_UNSET: Any = object()


# ---------------- tekshiruvlar ----------------
def validate_full_name(raw: str) -> str:
    s = re.sub(r"\s+", " ", (raw or "").strip())
    if not NAME_RE.match(s) or len(s.split(" ")) < 2 or any(len(t) < 2 for t in s.split(" ")):
        raise ApiError(400, "BAD_NAME", "Ism va familiyani to'liq kiriting (masalan: Abdullaxo'ja Bahodirov)")
    return s


def normalize_phone(raw: str) -> str:
    s = re.sub(r"[\s\-\(\)\.]", "", raw or "")
    if s.startswith("00"):
        s = "+" + s[2:]
    if re.fullmatch(r"[3-9]\d{8}", s):                 # 901234567
        s = "+998" + s
    elif re.fullmatch(r"998[3-9]\d{8}", s):
        s = "+" + s
    elif re.fullmatch(r"\+998[3-9]\d{8}", s):
        pass
    elif re.fullmatch(r"\+[1-9]\d{7,14}", s):           # boshqa xalqaro raqam
        pass
    else:
        raise ApiError(400, "BAD_PHONE", "Telefon raqami noto'g'ri. Namuna: +998 90 123 45 67")
    return s


def validate_student_code(raw: Any) -> str:
    """Admin kiritgan o'quvchi ID: aynan N xonali raqam (standart 4), 0000 emas."""
    n = get_settings().student_id_digits
    s = str(raw if raw is not None else "").strip()
    if not (s.isascii() and s.isdigit()) or len(s) != n:
        raise ApiError(400, "BAD_STUDENT_CODE", f"O'quvchi ID aynan {n} xonali raqam bo'lishi kerak (masalan: {'1'.zfill(n)})")
    if int(s) == 0:
        raise ApiError(400, "BAD_STUDENT_CODE", f"ID {'0' * n} bo'lishi mumkin emas")
    if not checksum_ok(s):
        raise ApiError(400, "BAD_STUDENT_CODE", "ID nazorat raqami (Luhn) mos kelmadi")
    return s


def checksum_ok(code: str) -> bool:
    """Nazorat raqami yoqilmagan bo'lsa har doim True (STUDENT_ID_CHECKSUM=0)."""
    return luhn_valid(code) if get_settings().student_id_checksum else True


def _esc_like(q: str) -> str:
    return q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# ---------------- qidirish ----------------
async def get_by_telegram(session: AsyncSession, tg_id: int) -> Optional[User]:
    return (await session.execute(select(User).where(User.telegram_id == tg_id))).scalar_one_or_none()


async def get_student(session: AsyncSession, uid: int) -> User:
    u = (await session.execute(select(User).where(User.id == uid, User.student_code.is_not(None)))).scalar_one_or_none()
    if not u:
        raise ApiError(404, "STUDENT_NOT_FOUND", "O'quvchi topilmadi")
    return u


async def find_by_student_code(session: AsyncSession, code: str) -> Optional[User]:
    """Skanerlash uchun. Faolsizlantirilgan o'quvchi ham qaytadi (chaqiruvchi tekshiradi)."""
    if not code or not code.isascii() or not code.isdigit() or not checksum_ok(code):
        return None
    return (await session.execute(select(User).where(User.student_code == code))).scalar_one_or_none()


async def search_students(session: AsyncSession, q: str = "", page: int = 1, size: int = 30, only_active: bool = False):
    stmt = select(User).where(User.student_code.is_not(None))
    if only_active:
        stmt = stmt.where(User.is_active.is_(True))
    q = (q or "").strip()[:60]
    if q:
        like = f"%{_esc_like(q)}%"
        stmt = stmt.where(or_(User.full_name.ilike(like, escape="\\"), User.student_code == q,
                              User.phone.ilike(like, escape="\\")))
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await session.execute(stmt.order_by(User.id.desc()).offset((page - 1) * size).limit(size))).scalars().all()
    return rows, total


async def count_students(session: AsyncSession) -> int:
    return (await session.execute(select(func.count()).select_from(User).where(User.student_code.is_not(None)))).scalar_one()


def student_dict(u: User) -> dict:
    return {"id": u.id, "full_name": u.full_name, "student_code": u.student_code, "phone": u.phone,
            "is_active": u.is_active, "has_telegram": u.telegram_id is not None}


# ---------------- admin hisobi ----------------
async def ensure_admin_user(session: AsyncSession, tg: dict) -> User:
    """Admin uchun users qatori (o'quvchi ID siz). Telegram nomi o'zgargan bo'lsa yangilanadi."""
    tg_id = int(tg["id"])
    name = " ".join(x for x in (tg.get("first_name"), tg.get("last_name")) if x).strip()[:160] or "Admin"
    u = await get_by_telegram(session, tg_id)
    if u:
        if tg.get("username") != u.tg_username:
            u.tg_username = (tg.get("username") or None)
        return u
    u = User(telegram_id=tg_id, tg_username=(tg.get("username") or None), full_name=name, student_code=None)
    try:
        async with session.begin_nested():
            session.add(u)
            await session.flush()
    except IntegrityError:
        existing = await get_by_telegram(session, tg_id)
        if existing:
            return existing
        raise
    return u


# ---------------- o'quvchi qo'shish / o'zgartirish ----------------
async def _insert_student(session: AsyncSession, code: str, name: str, phone: Optional[str]) -> User:
    holder = (await session.execute(select(User).where(User.student_code == code))).scalar_one_or_none()
    if holder:
        raise ApiError(409, "CODE_TAKEN", f"Bu ID band: {holder.full_name}", {"holder": holder.full_name})
    u = User(student_code=code, full_name=name, phone=phone, created_by_admin=True)
    try:
        async with session.begin_nested():
            session.add(u)
            await session.flush()
    except IntegrityError:
        raise ApiError(409, "CODE_TAKEN", "Bu ID band")
    return u


async def create_student(session: AsyncSession, actor: Optional[User], full_name: str, student_code: str,
                         phone: Optional[str] = None) -> User:
    code = validate_student_code(student_code)
    name = validate_full_name(full_name)
    ph = normalize_phone(phone) if phone and str(phone).strip() else None
    u = await _insert_student(session, code, name, ph)
    await audit(session, actor, "student.create", "user", u.id, None, {"code": code, "name": name})
    return u


async def _has_history(session: AsyncSession, uid: int) -> bool:
    n1 = (await session.execute(select(func.count()).select_from(TestResult).where(TestResult.student_user_id == uid))).scalar_one()
    n2 = (await session.execute(select(func.count()).select_from(StudentScan).where(StudentScan.student_user_id == uid))).scalar_one()
    return bool(n1 or n2)


async def update_student(session: AsyncSession, actor: User, u: User, *, full_name: Any = _UNSET,
                         phone: Any = _UNSET, student_code: Any = _UNSET, is_active: Any = _UNSET) -> User:
    if u.student_code is None:
        raise ApiError(404, "STUDENT_NOT_FOUND", "O'quvchi topilmadi")
    before = {"name": u.full_name, "phone": u.phone, "code": u.student_code, "active": u.is_active}
    if full_name is not _UNSET:
        u.full_name = validate_full_name(full_name)
    if phone is not _UNSET:
        u.phone = normalize_phone(phone) if phone and str(phone).strip() else None
    if student_code is not _UNSET:
        code = validate_student_code(student_code)
        if code != u.student_code:
            if await _has_history(session, u.id):
                raise ApiError(409, "CODE_LOCKED", "Bu o'quvchining skan/natijalari bor, ID ni o'zgartirib bo'lmaydi. "
                                                   "Xato bo'lsa o'quvchini faolsizlantirib, yangisini qo'shing.")
            holder = (await session.execute(select(User).where(User.student_code == code))).scalar_one_or_none()
            if holder:
                raise ApiError(409, "CODE_TAKEN", f"Bu ID band: {holder.full_name}", {"holder": holder.full_name})
            u.student_code = code
    if is_active is not _UNSET:
        u.is_active = bool(is_active)
    try:
        await session.flush()
    except IntegrityError:
        raise ApiError(409, "CODE_TAKEN", "Bu ID band")
    await audit(session, actor, "student.update", "user", u.id, before,
                {"name": u.full_name, "phone": u.phone, "code": u.student_code, "active": u.is_active})
    return u


# ---------------- ommaviy qo'shish ----------------
_LINE_RE = re.compile(r"^(\d+)[\s,;\t|:.\-]+(.+)$")
_PHONE_TAIL = re.compile(r"(?:[,;\t|]|\s)\s*(\+?\d[\d\s\-()]{7,}\d)\s*$")


def parse_bulk_text(text: str) -> List[Tuple[int, str, str, Optional[str]]]:
    """Qatorlar: `0101 Ali Valiyev +998901234567` (telefon ixtiyoriy). Qaytaradi: [(qator, id, ism, telefon)]
    Noto'g'ri qator uchun ID bo'sh ('') va ism o'rniga xato matni qaytadi."""
    out = []
    for i, line in enumerate((text or "").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        m = _LINE_RE.match(line)
        if not m:
            out.append((i, "", "Qator ID raqamidan boshlanishi kerak", None))
            continue
        code, rest = m.group(1), m.group(2).strip()
        phone = None
        pm = _PHONE_TAIL.search(rest)
        if pm:
            phone, rest = pm.group(1), rest[:pm.start()].strip(" ,;\t|")
        out.append((i, code, rest, phone))
    return out


def parse_bulk_table(rows: Iterable[Iterable[Any]]) -> List[Tuple[int, str, str, Optional[str]]]:
    """CSV/XLSX qatorlari: [ID, Ism-familiya, Telefon(ixtiyoriy)]. Sarlavha qatori avtomatik o'tkazib yuboriladi."""
    n = get_settings().student_id_digits
    out = []
    for i, row in enumerate(rows, 1):
        cells = list(row)
        if not any(c not in (None, "") for c in cells):
            continue
        raw_id = cells[0] if cells else None
        if isinstance(raw_id, bool):
            raw_id = None
        if isinstance(raw_id, (int, float)):
            raw_id = str(int(raw_id)).zfill(n)         # Excel "0123" ni 123 qilib yuboradi
        code = str(raw_id or "").strip()
        name = str(cells[1] if len(cells) > 1 and cells[1] is not None else "").strip()
        phone = str(cells[2]).strip() if len(cells) > 2 and cells[2] not in (None, "") else None
        if i == 1 and not code.isdigit():
            continue                                      # sarlavha
        if isinstance(cells[2] if len(cells) > 2 else None, (int, float)) and phone:
            phone = str(int(cells[2]))
        out.append((i, code, name, phone))
    return out


def read_csv_rows(data: bytes) -> List[List[str]]:
    text = data.decode("utf-8-sig", errors="replace")
    try:
        dialect = csv.Sniffer().sniff(text[:2048], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    return [r for r in csv.reader(io.StringIO(text), dialect)]


def read_xlsx_rows(data: bytes) -> List[List[Any]]:
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        ws = wb.worksheets[0]
        return [list(r) for r in ws.iter_rows(values_only=True, max_row=MAX_BULK + 5)]
    finally:
        wb.close()


def validate_bulk(rows: List[Tuple[int, str, str, Optional[str]]]) -> Tuple[List[dict], List[dict]]:
    """Bazaga yozmasdan tekshiradi: (to'g'rilar, xatolar). Ichki takrorlanishlar ham xato."""
    if len(rows) > MAX_BULK:
        raise ApiError(413, "TOO_MANY_ROWS", f"Bir martada {MAX_BULK} tadan ko'p qator mumkin emas")
    good, bad, seen = [], [], {}
    for line, code, name, phone in rows:
        try:
            if not code and name:                         # parser xatosi
                raise ApiError(400, "BAD_LINE", name)
            c = validate_student_code(code)
            nm = validate_full_name(name)
            ph = normalize_phone(phone) if phone else None
            if c in seen:
                raise ApiError(400, "DUP_IN_BATCH", f"ID {c} ro'yxatda takrorlangan ({seen[c]}-qator)")
            seen[c] = line
            good.append({"line": line, "student_code": c, "full_name": nm, "phone": ph})
        except ApiError as e:
            bad.append({"line": line, "student_code": code, "reason": e.message})
    return good, bad


async def bulk_create(session: AsyncSession, actor: Optional[User], rows: List[Tuple[int, str, str, Optional[str]]]) -> dict:
    good, bad = validate_bulk(rows)
    created = []
    for g in good:
        try:
            u = await _insert_student(session, g["student_code"], g["full_name"], g["phone"])
            created.append(u.student_code)
        except ApiError as e:
            bad.append({"line": g["line"], "student_code": g["student_code"], "reason": e.message})
    await audit(session, actor, "student.bulk_create", "user", None, None, {"created": len(created), "errors": len(bad), "codes": created})
    return {"created": len(created), "errors": sorted(bad, key=lambda b: b["line"])}
