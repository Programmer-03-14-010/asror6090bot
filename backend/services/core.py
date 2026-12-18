"""Umumiy yordamchilar: xato turi, audit log, app_settings, rate limiter."""
from __future__ import annotations

import asyncio
import time
from collections import defaultdict, deque
from typing import Any, Deque, Dict, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.models import AdminAction, AppSetting, User
from config.settings import get_settings
from omr.config import OMRConfig


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, extra: Optional[dict] = None):
        super().__init__(message)
        self.status, self.code, self.message, self.extra = status, code, message, extra or {}


async def audit(session: AsyncSession, actor: Optional[User], action: str, entity_type: str,
                entity_id: Any = None, before: Any = None, after: Any = None, note: Optional[str] = None) -> None:
    session.add(AdminAction(actor_id=actor.id if actor else None, actor_telegram_id=actor.telegram_id if actor else None,
                            action=action, entity_type=entity_type, entity_id=str(entity_id) if entity_id is not None else None,
                            before=before, after=after, note=note))


# ---------------- app_settings ----------------
_cache: Dict[str, tuple] = {}
DEFAULTS: Dict[str, Any] = {
    "omr": OMRConfig().to_dict(),
    "branding": {"app_name": get_settings().app_name},
}


async def get_setting(session: AsyncSession, key: str) -> Any:
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < 20:
        return hit[1]
    row = (await session.execute(select(AppSetting).where(AppSetting.key == key))).scalar_one_or_none()
    val = dict(DEFAULTS.get(key, {}))
    if row:
        val.update(row.value)
    _cache[key] = (time.time(), val)
    return val


async def set_setting(session: AsyncSession, key: str, value: dict, user: User) -> dict:
    if key not in DEFAULTS:
        raise ApiError(400, "BAD_SETTING", "Noma'lum sozlama")
    if key == "omr":
        cfg = OMRConfig.from_dict(value)
        if not (0.05 <= cfg.empty_threshold < cfg.mark_threshold <= 0.9):
            raise ApiError(400, "BAD_SETTING", "Chegaralar noto'g'ri: 0.05 <= bo'sh < bo'yalgan <= 0.9")
        value = cfg.to_dict()
    row = (await session.execute(select(AppSetting).where(AppSetting.key == key))).scalar_one_or_none()
    before = row.value if row else None
    if row:
        row.value, row.updated_by = value, user.id
    else:
        session.add(AppSetting(key=key, value=value, updated_by=user.id))
    await audit(session, user, "settings.update", "app_settings", key, before, value)
    _cache.pop(key, None)
    return value


async def get_omr_config(session: AsyncSession) -> OMRConfig:
    return OMRConfig.from_dict(await get_setting(session, "omr"))


# ---------------- rate limiter ----------------
class RateLimiter:
    """Redis bo'lsa -- Redis (ko'p jarayon uchun), bo'lmasa xotirada (bitta jarayon)."""

    def __init__(self) -> None:
        self._mem: Dict[str, Deque[float]] = defaultdict(deque)
        self._redis = None
        url = get_settings().redis_url
        if url:
            try:
                import redis.asyncio as aioredis
                self._redis = aioredis.from_url(url, decode_responses=True)
            except Exception:
                self._redis = None

    async def hit(self, key: str, limit: int, window: int) -> bool:
        """True -- ruxsat."""
        if self._redis is not None:
            try:
                k = f"rl:{key}:{int(time.time() // window)}"
                n = await self._redis.incr(k)
                if n == 1:
                    await self._redis.expire(k, window + 1)
                return n <= limit
            except Exception:
                pass
        now = time.monotonic()
        dq = self._mem[key]
        while dq and now - dq[0] > window:
            dq.popleft()
        if len(dq) >= limit:
            return False
        dq.append(now)
        if len(self._mem) > 50000:
            self._mem.clear()
        return True


limiter = RateLimiter()
