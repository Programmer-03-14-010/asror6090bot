from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from fastapi import Depends, Header, Request
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db import get_session
from backend.initdata import InitDataError, validate_init_data
from backend.models.models import User
from backend.services import admins as admins_svc, users as users_svc
from backend.services.core import ApiError, limiter
from config.settings import get_settings


@dataclass
class Ctx:
    user: User
    is_admin: bool
    is_owner: bool
    tg: dict


async def current_ctx(request: Request, authorization: Optional[str] = Header(None),
                      session: AsyncSession = Depends(get_session)) -> Ctx:
    """Mini App initData ni serverda HMAC bilan tekshiradi, so'ng foydalanuvchi ADMIN ekanini bazadan tekshiradi.
    Frontend yuborgan ID/role ga ishonilmaydi. Admin bo'lmagan hech kim hech qanday endpointga kira olmaydi."""
    s = get_settings()
    if not authorization or not authorization.lower().startswith("tma "):
        raise ApiError(401, "NO_AUTH", "Telegram orqali kiring")
    try:
        data = validate_init_data(authorization[4:], s.bot_token, s.init_data_max_age)
    except InitDataError:
        raise ApiError(401, "BAD_AUTH", "Telegram imzosi noto'g'ri yoki eskirgan. Ilovani qayta oching.")
    tg = data["user"]
    try:
        tg_id = int(tg["id"])
    except (KeyError, TypeError, ValueError):
        raise ApiError(401, "BAD_AUTH", "Telegram imzosi noto'g'ri")
    if not await admins_svc.is_admin(session, tg_id):
        raise ApiError(403, "FORBIDDEN", "Bu ilova faqat adminlar uchun")
    user = await users_svc.ensure_admin_user(session, tg)
    await session.commit()
    if not user.is_active:
        raise ApiError(403, "BLOCKED", "Hisob faol emas")
    request.state.user_id = user.id
    return Ctx(user, True, admins_svc.is_owner(tg_id), tg)


async def require_admin(ctx: Ctx = Depends(current_ctx)) -> Ctx:
    if not ctx.is_admin:
        raise ApiError(403, "FORBIDDEN", "Bu amal faqat adminlar uchun")
    return ctx


async def require_owner(ctx: Ctx = Depends(current_ctx)) -> Ctx:
    if not ctx.is_owner:
        raise ApiError(403, "OWNER_ONLY", "Bu amal faqat egalar uchun")
    return ctx


def rate(name: str, limit: int, window: int = 60) -> Callable:
    async def dep(request: Request, ctx: Ctx = Depends(current_ctx)) -> None:
        if not await limiter.hit(f"{name}:{ctx.user.id}", limit, window):
            raise ApiError(429, "RATE_LIMIT", "Juda ko'p so'rov. Biroz kuting.")
    return dep


async def write_limit(request: Request, ctx: Ctx = Depends(current_ctx)) -> None:
    """Barcha o'zgartiruvchi (POST/PUT/PATCH/DELETE) so'rovlarga umumiy cheklov."""
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        if not await limiter.hit(f"write:{ctx.user.id}", 240, 60):
            raise ApiError(429, "RATE_LIMIT", "Juda ko'p so'rov. Biroz kuting.")
