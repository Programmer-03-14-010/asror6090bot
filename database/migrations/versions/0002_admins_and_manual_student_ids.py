"""admins jadvali; o'quvchi ID admin tomonidan kiritiladi (users.student_code NULL bo'lishi mumkin).

Yangi o'rnatishda 0001 joriy modellardan hamma narsani yaratadi, shuning uchun bu yerda hammasi tekshirib bajariladi.
"""
import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if "admins" not in insp.get_table_names():
        op.create_table(
            "admins",
            sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
            sa.Column("telegram_id", sa.BigInteger, nullable=False),
            sa.Column("added_by_tg", sa.BigInteger, nullable=True),
            sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("removed_by_tg", sa.BigInteger, nullable=True),
        )
        op.create_index("ix_admins_telegram_id", "admins", ["telegram_id"], unique=True)
        op.create_index("ix_admins_is_active", "admins", ["is_active"])
    col = next(c for c in insp.get_columns("users") if c["name"] == "student_code")
    if not col["nullable"]:
        with op.batch_alter_table("users") as b:
            b.alter_column("student_code", existing_type=sa.String(10), nullable=True)


def downgrade():
    op.drop_table("admins")
