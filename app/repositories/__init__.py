"""
Репозитории: только запросы к базе.

Ни один метод не делает commit(): границы транзакции задаёт сервисный слой
на уровне сценария. Все запросы строятся через SQLAlchemy — параметры
передаются связанными переменными, а не склейкой строк.
"""

from __future__ import annotations

from datetime import datetime
from typing import Sequence

from sqlalchemy import Select, and_, case, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import (
    ACTIVE_STATUSES,
    Booking,
    BookingStatus,
    IdempotencyRecord,
    Resource,
    User,
    UtilizationReport,
)


def constraint_name(exc: IntegrityError) -> str | None:
    """Имя нарушенного ограничения из ошибки драйвера (asyncpg)."""
    orig = getattr(exc, "orig", None)
    cause = getattr(orig, "__cause__", None) or orig
    return getattr(cause, "constraint_name", None)


async def _count(session: AsyncSession, query: Select) -> int:
    return await session.scalar(
        select(func.count()).select_from(query.order_by(None).subquery())
    ) or 0


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, user_id: int) -> User | None:
        return await self.session.get(User, user_id)

    async def get_by_username(self, username: str) -> User | None:
        return await self.session.scalar(select(User).where(User.username == username))

    async def lock(self, user_id: int) -> None:
        """
        SELECT ... FOR UPDATE по строке пользователя.

        Сериализует создание броней одного сотрудника: без этого пять
        параллельных запросов увидят «4 активные брони» и все пройдут лимит.
        """
        await self.session.execute(
            select(User.id).where(User.id == user_id).with_for_update()
        )


class ResourceRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, resource_id: int) -> Resource | None:
        return await self.session.get(Resource, resource_id)

    async def list(
        self, *, is_active: bool | None, limit: int, offset: int
    ) -> tuple[Sequence[Resource], int]:
        query = select(Resource)
        if is_active is not None:
            query = query.where(Resource.is_active == is_active)
        total = await _count(self.session, query)
        rows = await self.session.scalars(
            query.order_by(Resource.id).limit(limit).offset(offset)
        )
        return rows.all(), total

    async def add(self, resource: Resource) -> Resource:
        self.session.add(resource)
        await self.session.flush()
        await self.session.refresh(resource)
        return resource


class BookingRepository:
    SORTABLE = {"starts_at": Booking.starts_at, "created_at": Booking.created_at}

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, booking_id: int, *, for_update: bool = False) -> Booking | None:
        query = select(Booking).where(Booking.id == booking_id)
        if for_update:
            query = query.with_for_update()
        return await self.session.scalar(query)

    async def list(
        self,
        *,
        user_id: int | None,
        resource_id: int | None,
        status: BookingStatus | None,
        starts_from: datetime | None,
        starts_to: datetime | None,
        sort_field: str,
        descending: bool,
        limit: int,
        offset: int,
    ) -> tuple[Sequence[Booking], int]:
        query = select(Booking)
        if user_id is not None:
            query = query.where(Booking.user_id == user_id)
        if resource_id is not None:
            query = query.where(Booking.resource_id == resource_id)
        if status is not None:
            query = query.where(Booking.status == status)
        if starts_from is not None:
            query = query.where(Booking.starts_at >= starts_from)
        if starts_to is not None:
            query = query.where(Booking.starts_at < starts_to)

        total = await _count(self.session, query)

        column = self.SORTABLE[sort_field]
        order = column.desc() if descending else column.asc()
        tie = Booking.id.desc() if descending else Booking.id.asc()
        rows = await self.session.scalars(
            query.order_by(order, tie).limit(limit).offset(offset)
        )
        return rows.all(), total

    async def count_active_for_user(self, user_id: int, now: datetime) -> int:
        return await self.session.scalar(
            select(func.count())
            .select_from(Booking)
            .where(
                Booking.user_id == user_id,
                Booking.status.in_(ACTIVE_STATUSES),
                Booking.ends_at > now,
            )
        ) or 0

    async def has_overlap(
        self, resource_id: int, starts_at: datetime, ends_at: datetime
    ) -> bool:
        # Полуоткрытые интервалы [a, b) и [c, d) пересекаются, если a < d и c < b.
        found = await self.session.scalar(
            select(Booking.id)
            .where(
                Booking.resource_id == resource_id,
                Booking.status.in_(ACTIVE_STATUSES),
                Booking.starts_at < ends_at,
                Booking.ends_at > starts_at,
            )
            .limit(1)
        )
        return found is not None

    async def active_in_window(
        self, resource_id: int, window_start: datetime, window_end: datetime
    ) -> Sequence[Booking]:
        rows = await self.session.scalars(
            select(Booking)
            .where(
                Booking.resource_id == resource_id,
                Booking.status.in_(ACTIVE_STATUSES),
                Booking.starts_at < window_end,
                Booking.ends_at > window_start,
            )
            .order_by(Booking.starts_at)
        )
        return rows.all()

    async def add(self, booking: Booking) -> Booking:
        """Может бросить IntegrityError (ex_bookings_no_overlap) — ловит сервис."""
        self.session.add(booking)
        await self.session.flush()
        await self.session.refresh(booking)
        return booking

    async def expire_pending(self, created_before: datetime) -> int:
        result = await self.session.execute(
            update(Booking)
            .where(
                Booking.status == BookingStatus.pending,
                Booking.created_at < created_before,
            )
            .values(status=BookingStatus.cancelled)
        )
        return result.rowcount or 0


class IdempotencyRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, user_id: int, key: str) -> IdempotencyRecord | None:
        return await self.session.get(IdempotencyRecord, (user_id, key))

    async def add(self, record: IdempotencyRecord) -> None:
        self.session.add(record)
        await self.session.flush()


class ReportRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def utilization(
        self, window_start: datetime, window_end: datetime
    ) -> Sequence[tuple[int, str, int, float]]:
        """
        Загрузка каждой переговорки за окно [window_start, window_end).

        Одним запросом: LEFT JOIN оставляет переговорки без броней (0 часов),
        а LEAST/GREATEST обрезают бронь по краям окна — бронь 23:00–01:00
        на границе периода засчитывается только своей частью.
        """
        # Важно: LEAST/GREATEST в PostgreSQL пропускают NULL. Для переговорки
        # без броней LEFT JOIN даёт строку с NULL, и без CASE она превратилась
        # бы в «занято всё окно». Поэтому часы считаем только у реальных броней.
        overlap = case(
            (Booking.id.is_(None), 0),
            else_=func.extract(
                "epoch",
                func.least(Booking.ends_at, window_end)
                - func.greatest(Booking.starts_at, window_start),
            ),
        )
        query = (
            select(
                Resource.id,
                Resource.name,
                func.count(Booking.id),
                func.coalesce(func.sum(overlap), 0) / 3600,
            )
            .select_from(Resource)
            .outerjoin(
                Booking,
                and_(
                    Booking.resource_id == Resource.id,
                    Booking.status.in_(ACTIVE_STATUSES),
                    Booking.starts_at < window_end,
                    Booking.ends_at > window_start,
                ),
            )
            .group_by(Resource.id)
            .order_by(Resource.id)
        )
        result = await self.session.execute(query)
        return [(r[0], r[1], int(r[2]), float(r[3])) for r in result.all()]

    async def exists_for_period(self, period_from, period_to) -> int | None:
        return await self.session.scalar(
            select(UtilizationReport.id).where(
                UtilizationReport.period_from == period_from,
                UtilizationReport.period_to == period_to,
            )
        )

    async def get(
        self, report_id: int, *, for_update: bool = False
    ) -> UtilizationReport | None:
        # selectinload: строки отчёта приходят вторым запросом сразу для всего
        # отчёта, а не отдельным SELECT на каждую строку (N+1).
        query = (
            select(UtilizationReport)
            .options(selectinload(UtilizationReport.rows))
            .where(UtilizationReport.id == report_id)
        )
        if for_update:
            query = query.with_for_update(of=UtilizationReport)
        return await self.session.scalar(query)

    async def list(self, *, limit: int, offset: int) -> tuple[Sequence[UtilizationReport], int]:
        query = select(UtilizationReport)
        total = await _count(self.session, query)
        rows = await self.session.scalars(
            query.order_by(UtilizationReport.period_from.desc(), UtilizationReport.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return rows.all(), total

    async def add(self, report: UtilizationReport) -> UtilizationReport:
        """Может бросить IntegrityError (uq_reports_period)."""
        self.session.add(report)
        await self.session.flush()
        loaded = await self.get(report.id)
        assert loaded is not None
        return loaded

    async def delete(self, report: UtilizationReport) -> None:
        await self.session.delete(report)
        await self.session.flush()
