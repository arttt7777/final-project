"""ORM-модели. Схема в базе создаётся только миграциями Alembic."""

from __future__ import annotations

import enum
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class UserRole(str, enum.Enum):
    user = "user"
    admin = "admin"


class BookingStatus(str, enum.Enum):
    pending = "pending"
    confirmed = "confirmed"
    cancelled = "cancelled"


ACTIVE_STATUSES = (BookingStatus.pending, BookingStatus.confirmed)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str] = mapped_column(String(128))
    role: Mapped[UserRole] = mapped_column(
        Enum(UserRole, name="user_role", values_callable=lambda e: [m.value for m in e])
    )


class Resource(Base):
    __tablename__ = "resources"
    __table_args__ = (
        CheckConstraint("capacity BETWEEN 1 AND 500", name="ck_resources_capacity"),
        Index("ix_resources_is_active_id", "is_active", "id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    capacity: Mapped[int] = mapped_column(Integer)
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Booking(Base):
    __tablename__ = "bookings"
    # Ограничение непересечения (EXCLUDE USING gist) объявлено в миграции 0001:
    # ORM его не описывает и autogenerate его не создаст.
    __table_args__ = (
        CheckConstraint("ends_at > starts_at", name="ck_bookings_interval"),
        Index("ix_bookings_user_starts", "user_id", "starts_at"),
        Index("ix_bookings_resource_starts", "resource_id", "starts_at"),
        Index(
            "ix_bookings_pending_created",
            "created_at",
            postgresql_where=text("status = 'pending'"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    resource_id: Mapped[int] = mapped_column(ForeignKey("resources.id"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[BookingStatus] = mapped_column(
        Enum(
            BookingStatus,
            name="booking_status",
            values_callable=lambda e: [m.value for m in e],
        )
    )
    comment: Mapped[str | None] = mapped_column(String(500))
    calendar_data_stale: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class IdempotencyRecord(Base):
    """Результат успешного создания брони под ключом клиента."""

    __tablename__ = "idempotency_keys"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    request_hash: Mapped[str] = mapped_column(String(64))
    booking_id: Mapped[int] = mapped_column(ForeignKey("bookings.id"))
    response_body: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


# --- Расширение: отчёты по загрузке ---


class ReportStatus(str, enum.Enum):
    draft = "draft"
    approved = "approved"


class UtilizationReport(Base):
    """Сохранённый снимок загрузки переговорок за период."""

    __tablename__ = "utilization_reports"
    # Уникальность периода (period_from, period_to) — ограничение в миграции 0003.

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    period_from: Mapped[date] = mapped_column(Date)
    period_to: Mapped[date] = mapped_column(Date)
    status: Mapped[ReportStatus] = mapped_column(
        Enum(ReportStatus, name="report_status", values_callable=lambda e: [m.value for m in e])
    )
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    total_hours: Mapped[Decimal] = mapped_column(Numeric(10, 2))

    rows: Mapped[list[UtilizationReportRow]] = relationship(
        back_populates="report",
        cascade="all, delete-orphan",
        order_by="UtilizationReportRow.resource_id",
    )


class UtilizationReportRow(Base):
    """Строка отчёта: одна переговорка. Название копируется, чтобы снимок
    не менялся, если переговорку потом переименуют."""

    __tablename__ = "utilization_report_rows"

    report_id: Mapped[int] = mapped_column(
        ForeignKey("utilization_reports.id", ondelete="CASCADE"), primary_key=True
    )
    resource_id: Mapped[int] = mapped_column(ForeignKey("resources.id"), primary_key=True)
    resource_name: Mapped[str] = mapped_column(String(120))
    bookings_count: Mapped[int] = mapped_column(Integer)
    booked_hours: Mapped[Decimal] = mapped_column(Numeric(10, 2))

    report: Mapped[UtilizationReport] = relationship(back_populates="rows")
