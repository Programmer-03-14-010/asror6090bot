"""Boshlang'ich sxema (barcha jadvallar).

Keyingi o'zgarishlar uchun:  alembic revision --autogenerate -m "..."
"""
from alembic import op

from backend.db import Base
from backend.models import models  # noqa

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    Base.metadata.create_all(bind=op.get_bind())


def downgrade():
    Base.metadata.drop_all(bind=op.get_bind())
