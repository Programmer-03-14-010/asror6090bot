from __future__ import annotations

from typing import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from config.settings import get_settings


class Base(DeclarativeBase):
    pass


_engine = None
_Session: async_sessionmaker[AsyncSession] | None = None


def init_engine(url: str | None = None):
    global _engine, _Session
    s = get_settings()
    url = url or s.database_url
    kw = {}
    if not url.startswith("sqlite"):
        kw = dict(pool_size=20, max_overflow=30, pool_pre_ping=True, pool_recycle=1800)
    _engine = create_async_engine(url, **kw)
    _Session = async_sessionmaker(_engine, expire_on_commit=False)
    return _engine


def engine():
    return _engine or init_engine()


def session_factory() -> async_sessionmaker[AsyncSession]:
    if _Session is None:
        init_engine()
    return _Session  # type: ignore


async def get_session() -> AsyncIterator[AsyncSession]:
    async with session_factory()() as s:
        yield s
