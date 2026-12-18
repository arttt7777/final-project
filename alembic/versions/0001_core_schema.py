"""Схема ядра: пользователи, переговорки, брони, идемпотентность.

Ограничение непересечения броней написано руками: autogenerate не умеет
EXCLUDE-ограничения.

Revision ID: 0001_core_schema
Revises:
Create Date: 2026-12-18
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001_core_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # btree_gist нужен, чтобы в одном GiST-индексе сравнивать resource_id
    # на равенство (=) и интервалы на пересечение (&&).
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")

    user_role = postgresql.ENUM("user", "admin", name="user_role")
    booking_status = postgresql.ENUM(
        "pending", "confirmed", "cancelled", name="booking_status"
    )

    op.create_table(
        "users",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("username", sa.String(64), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(128), nullable=False),
        sa.Column("role", user_role, nullable=False),
    )

    op.create_table(
        "resources",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("capacity", sa.Integer(), nullable=False),
        sa.Column(
            "is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint("capacity BETWEEN 1 AND 500", name="ck_resources_capacity"),
    )
    op.create_index("ix_resources_is_active_id", "resources", ["is_active", "id"])

    op.create_table(
        "bookings",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "resource_id", sa.BigInteger(), sa.ForeignKey("resources.id"), nullable=False
        ),
        sa.Column("user_id", sa.BigInteger(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", booking_status, nullable=False),
        sa.Column("comment", sa.String(500), nullable=True),
        sa.Column(
            "calendar_data_stale",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint("ends_at > starts_at", name="ck_bookings_interval"),
    )

    # Главное ограничение сервиса: две АКТИВНЫЕ брони одной переговорки не
    # пересекаются. '[)' — полуоткрытый интервал, поэтому 10-11 и 11-12 не
    # конфликтуют. WHERE исключает отменённые брони: отмена освобождает слот.
    op.execute(
        """
        ALTER TABLE bookings
        ADD CONSTRAINT ex_bookings_no_overlap
        EXCLUDE USING gist (
            resource_id WITH =,
            tstzrange(starts_at, ends_at, '[)') WITH &&
        )
        WHERE (status IN ('pending', 'confirmed'))
        """
    )

    # Списки «мои брони» и «брони переговорки», сортировка по starts_at.
    op.create_index("ix_bookings_user_starts", "bookings", ["user_id", "starts_at"])
    op.create_index(
        "ix_bookings_resource_starts", "bookings", ["resource_id", "starts_at"]
    )
    # Фоновая задача ищет pending старше 15 минут.
    op.create_index(
        "ix_bookings_pending_created",
        "bookings",
        ["created_at"],
        postgresql_where=sa.text("status = 'pending'"),
    )

    op.create_table(
        "idempotency_keys",
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id"),
            primary_key=True,
        ),
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column(
            "booking_id", sa.BigInteger(), sa.ForeignKey("bookings.id"), nullable=False
        ),
        sa.Column("response_body", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )


def downgrade() -> None:
    op.drop_table("idempotency_keys")
    op.drop_table("bookings")
    op.drop_table("resources")
    op.drop_table("users")
    op.execute("DROP TYPE IF EXISTS booking_status")
    op.execute("DROP TYPE IF EXISTS user_role")
