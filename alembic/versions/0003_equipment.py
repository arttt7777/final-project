"""Расширение: оборудование переговорок.

Revision ID: 0003_equipment
Revises: 0002_seed_users
Create Date: 2026-12-18
"""

from alembic import op
import sqlalchemy as sa

revision = "0003_equipment"
down_revision = "0002_seed_users"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "equipment",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("description", sa.String(500), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    # «Проектор» и «проектор» — одно и то же оборудование. Уникальность без
    # учёта регистра держит база, а не проверка в коде (защита от гонки).
    op.create_index(
        "uq_equipment_name_lower",
        "equipment",
        [sa.text("lower(name)")],
        unique=True,
    )

    op.create_table(
        "resource_equipment",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "resource_id", sa.BigInteger(), sa.ForeignKey("resources.id"), nullable=False
        ),
        sa.Column(
            "equipment_id",
            sa.BigInteger(),
            sa.ForeignKey("equipment.id"),
            nullable=False,
        ),
        sa.Column("quantity", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("resource_id", "equipment_id", name="uq_resource_equipment"),
        sa.CheckConstraint(
            "quantity BETWEEN 1 AND 100", name="ck_resource_equipment_qty"
        ),
    )
    # Уникальный индекс (resource_id, equipment_id) покрывает поиск по переговорке;
    # для обратного поиска «в каких переговорках есть X» нужен свой индекс.
    op.create_index(
        "ix_resource_equipment_equipment", "resource_equipment", ["equipment_id"]
    )


def downgrade() -> None:
    op.drop_table("resource_equipment")
    op.drop_table("equipment")
