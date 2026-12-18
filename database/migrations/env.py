import asyncio

from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine

from backend.db import Base
from backend.models import models  # noqa
from config.settings import get_settings

target_metadata = Base.metadata


def _run(conn):
    context.configure(connection=conn, target_metadata=target_metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


async def _online():
    eng = create_async_engine(get_settings().database_url)
    async with eng.connect() as c:
        await c.run_sync(_run)
    await eng.dispose()


if context.is_offline_mode():
    context.configure(url=get_settings().database_url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    asyncio.run(_online())
