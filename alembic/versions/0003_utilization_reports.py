"""Расширение: сохранённые отчёты по загрузке переговорок.

Revision ID: 0003_utilization_reports
Revises: 0002_seed_users
Create Date: 2026-12-19
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0003_utilization_reports"
down_revision = "0002_seed_users"
branch_labels = None
depends_on = None


def upgrade() -> None:
    report_status = postgresql.ENUM("draft", "approved", name="report_status")

    op.create_table(
        "utilization_reports",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("period_from", sa.Date(), nullable=False),
        sa.Column("period_to", sa.Date(), nullable=False),
        sa.Column("status", report_status, nullable=False),
        sa.Column("created_by", sa.BigInteger(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("total_hours", sa.Numeric(10, 2), nullable=False),
        sa.CheckConstraint("period_to >= period_from", name="ck_reports_period"),
        sa.CheckConstraint(
            "(status = 'approved') = (approved_at IS NOT NULL)",
            name="ck_reports_approved_at",
        ),
        # Один отчёт на период: повторное сохранение — 409, а не второй снимок.
        # Уникальность держит база, чтобы два параллельных запроса не создали дубль.
        sa.UniqueConstraint("period_from", "period_to", name="uq_reports_period"),
    )
    op.create_index("ix_reports_created_at", "utilization_reports", ["created_at"])

    op.create_table(
        "utilization_report_rows",
        sa.Column(
            "report_id",
            sa.BigInteger(),
            sa.ForeignKey("utilization_reports.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "resource_id",
            sa.BigInteger(),
            sa.ForeignKey("resources.id"),
            primary_key=True,
        ),
        sa.Column("resource_name", sa.String(120), nullable=False),
        sa.Column("bookings_count", sa.Integer(), nullable=False),
        sa.Column("booked_hours", sa.Numeric(10, 2), nullable=False),
        sa.CheckConstraint("bookings_count >= 0", name="ck_report_rows_count"),
        sa.CheckConstraint("booked_hours >= 0", name="ck_report_rows_hours"),
    )


def downgrade() -> None:
    op.drop_table("utilization_report_rows")
    op.drop_table("utilization_reports")
    op.execute("DROP TYPE IF EXISTS report_status")
