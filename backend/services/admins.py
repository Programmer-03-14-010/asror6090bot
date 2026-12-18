"""Adminlarni boshqarish.

* Egalar (owner) -- .env dagi ADMIN_TELEGRAM_IDS. Doim admin, bot orqali o'chirib bo'lmaydi.
* Oddiy adminlar -- `admins` jadvalida. Har qanday admin yangi admin qo'sha oladi;
  adminni FAQAT egalar o'chira oladi (admin o'z-o'zidan hokimiyatni kengaytirib/boshqalarni siqib chiqara olmasligi uchun).
Har bir o'zgarish audit logga yoziladi.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.models import Admin, User
from backend.services.core import ApiError, audit
from config.settings import MAX_TG_ID, get_settings


def parse_tg_id(raw) -> int:
    """Telegram ID ni tekshiradi (faqat musbat butun son)."""
    s = str(raw).strip()
    if not s.isdigit() or not (0 < int(s) < MAX_TG_ID):
        raise ApiError(400, "BAD_TG_ID", "Telegram ID noto'g'ri. U faqat raqamlardan iborat bo'lishi kerak (masalan: 123456789)")
    return int(s)


def is_owner(tg_id: Optional[int]) -> bool:
    return get_settings().is_owner(tg_id)


async def is_admin(session: AsyncSession, tg_id: Optional[int]) -> bool:
    if tg_id is None:
        return False
    if is_owner(tg_id):
        return True
    row = (await session.execute(select(Admin.id).where(Admin.telegram_id == tg_id, Admin.is_active.is_(True)))).first()
    return row is not None


async def add_admin(session: AsyncSession, actor: User, new_tg_id: int) -> Admin:
    if actor.telegram_id is None or not await is_admin(session, actor.telegram_id):
        raise ApiError(403, "FORBIDDEN", "Bu amal faqat adminlar uchun")
    new_tg_id = parse_tg_id(new_tg_id)
    if is_owner(new_tg_id):
        raise ApiError(409, "ALREADY_OWNER", "Bu foydalanuvchi allaqachon egasi (doimiy admin)")
    row = (await session.execute(select(Admin).where(Admin.telegram_id == new_tg_id))).scalar_one_or_none()
    if row and row.is_active:
        raise ApiError(409, "ALREADY_ADMIN", "Bu foydalanuvchi allaqachon admin")
    if row:                                            # avval o'chirilgan -- qayta faollashtiriladi
        row.is_active, row.removed_at, row.removed_by_tg = True, None, None
        row.added_by_tg, row.created_at = actor.telegram_id, datetime.now(timezone.utc)
    else:
        row = Admin(telegram_id=new_tg_id, added_by_tg=actor.telegram_id)
        try:
            async with session.begin_nested():
                session.add(row)
                await session.flush()
        except IntegrityError:                         # ikki admin bir vaqtda qo'shdi
            raise ApiError(409, "ALREADY_ADMIN", "Bu foydalanuvchi allaqachon admin")
    await audit(session, actor, "admin.add", "admin", new_tg_id, None, {"telegram_id": new_tg_id})
    return row


async def remove_admin(session: AsyncSession, actor: User, target_tg_id: int) -> Admin:
    if actor.telegram_id is None or not is_owner(actor.telegram_id):
        raise ApiError(403, "OWNER_ONLY", "Adminni faqat egalar (ADMIN_TELEGRAM_IDS) o'chira oladi")
    target_tg_id = parse_tg_id(target_tg_id)
    if is_owner(target_tg_id):
        raise ApiError(403, "CANNOT_REMOVE_OWNER", "Egasini o'chirib bo'lmaydi")
    row = (await session.execute(select(Admin).where(Admin.telegram_id == target_tg_id,
                                                     Admin.is_active.is_(True)))).scalar_one_or_none()
    if not row:
        raise ApiError(404, "ADMIN_NOT_FOUND", "Bunday admin topilmadi")
    row.is_active, row.removed_at, row.removed_by_tg = False, datetime.now(timezone.utc), actor.telegram_id
    await audit(session, actor, "admin.remove", "admin", target_tg_id, {"telegram_id": target_tg_id}, None)
    return row


async def list_admins(session: AsyncSession) -> List[dict]:
    rows = (await session.execute(select(Admin).where(Admin.is_active.is_(True)).order_by(Admin.id))).scalars().all()
    ids = set(get_settings().admin_ids) | {r.telegram_id for r in rows}
    users = {u.telegram_id: u for u in (await session.execute(select(User).where(User.telegram_id.in_(ids)))).scalars().all()} if ids else {}

    def card(tg_id: int, owner: bool, added_by: Optional[int], created) -> dict:
        u = users.get(tg_id)
        return {"telegram_id": tg_id, "name": u.full_name if u else None, "username": u.tg_username if u else None,
                "is_owner": owner, "added_by": added_by, "created_at": created.isoformat() if created else None}
    out = [card(i, True, None, None) for i in sorted(get_settings().admin_ids)]
    out += [card(r.telegram_id, False, r.added_by_tg, r.created_at) for r in rows if not is_owner(r.telegram_id)]
    return out


async def other_admin_ids(session: AsyncSession, exclude: Optional[int] = None) -> List[int]:
    """Xabarnoma yuborish uchun: barcha faol adminlar va egalar."""
    ids = set(get_settings().admin_ids)
    ids |= {r for (r,) in (await session.execute(select(Admin.telegram_id).where(Admin.is_active.is_(True)))).all()}
    ids.discard(exclude)
    return sorted(ids)
