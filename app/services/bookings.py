"""
Сценарии работы с бронями.

Сервис не знает про HTTP: он принимает данные, бросает доменные исключения
и сам решает, где начинается и заканчивается транзакция (async with
session.begin()). Репозитории commit() не делают.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.calendar import ProductionCalendar
from app.core.config import Settings
from app.core.errors import (
    AccessDeniedError,
    BookingLimitReachedError,
    BusinessValidationError,
    ErrorItem,
    IdempotencyMismatchError,
    InvalidRequestError,
    InvalidStateError,
    NonWorkingDayError,
    NotFoundError,
    ResourceInactiveError,
    SlotTakenError,
)
from app.models import Booking, BookingStatus, IdempotencyRecord, User, UserRole
from app.repositories import (
    BookingRepository,
    IdempotencyRepository,
    ResourceRepository,
    UserRepository,
    constraint_name,
)
from app.schemas import (
    AvailabilityResponse,
    AvailabilitySlot,
    BookingList,
    BookingOut,
    CreateBookingRequest,
    Pagination,
)

MIN_DURATION = timedelta(minutes=15)
MAX_DURATION = timedelta(hours=8)
SLOT_STEP_MINUTES = 15
OVERLAP_CONSTRAINT = "ex_bookings_no_overlap"


@dataclass(frozen=True)
class BookingFilters:
    resource_id: int | None = None
    status: BookingStatus | None = None
    starts_from: datetime | None = None
    starts_to: datetime | None = None
    sort: str = "starts_at"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def request_fingerprint(data: CreateBookingRequest) -> str:
    """Хеш смыслового содержимого запроса: одно и то же время в разных
    часовых поясах даёт один и тот же хеш."""

    def norm(value: datetime) -> str:
        if value.tzinfo is not None:
            value = value.astimezone(timezone.utc)
        return value.isoformat()

    canonical = json.dumps(
        {
            "resource_id": data.resource_id,
            "starts_at": norm(data.starts_at),
            "ends_at": norm(data.ends_at),
            "comment": data.comment,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


class BookingService:
    def __init__(
        self,
        session: AsyncSession,
        calendar: ProductionCalendar,
        settings: Settings,
    ) -> None:
        self.session = session
        self.calendar = calendar
        self.settings = settings
        self.tz = ZoneInfo(settings.business_timezone)
        self.users = UserRepository(session)
        self.resources = ResourceRepository(session)
        self.bookings = BookingRepository(session)
        self.idempotency = IdempotencyRepository(session)

    # ------------------------------------------------------------------
    # Создание
    # ------------------------------------------------------------------

    async def create(
        self, actor: User, data: CreateBookingRequest, idempotency_key: str
    ) -> BookingOut:
        fingerprint = request_fingerprint(data)

        # 1. Повтор? Проверяем до бизнес-правил: повтор через час, когда
        #    время уже «в прошлом», всё равно должен вернуть исходный ответ.
        async with self.session.begin():
            replay = await self._replay(actor.id, idempotency_key, fingerprint)
        if replay is not None:
            return replay

        # 2. Правила, которым не нужна база.
        now = utcnow()
        self._validate_interval(data, now)

        # 3. Переговорка существует и активна.
        async with self.session.begin():
            resource = await self.resources.get(data.resource_id)
            if resource is None:
                raise NotFoundError("Переговорка не найдена")
            if not resource.is_active:
                raise ResourceInactiveError()

        # 4. Календарь — внешний вызов, делаем ДО открытия транзакции,
        #    чтобы не держать блокировки, пока ждём чужой сервер.
        stale = await self._check_working_days(data.starts_at, data.ends_at)

        # 5. Основная транзакция сценария.
        async with self.session.begin():
            await self.users.lock(actor.id)

            replay = await self._replay(actor.id, idempotency_key, fingerprint)
            if replay is not None:
                return replay

            active = await self.bookings.count_active_for_user(actor.id, now)
            if active >= self.settings.max_active_bookings:
                raise BookingLimitReachedError(
                    f"У сотрудника не может быть больше "
                    f"{self.settings.max_active_bookings} активных броней"
                )

            # Понятный ответ в обычном случае. От гонки защищает не эта
            # проверка, а EXCLUDE-ограничение в базе (см. except ниже).
            if await self.bookings.has_overlap(
                data.resource_id, data.starts_at, data.ends_at
            ):
                raise SlotTakenError()

            booking = Booking(
                resource_id=data.resource_id,
                user_id=actor.id,
                starts_at=data.starts_at,
                ends_at=data.ends_at,
                status=BookingStatus.pending,
                comment=data.comment,
                calendar_data_stale=stale,
            )
            try:
                booking = await self.bookings.add(booking)
            except IntegrityError as exc:
                if constraint_name(exc) == OVERLAP_CONSTRAINT:
                    raise SlotTakenError() from None
                raise

            result = BookingOut.model_validate(booking)
            await self.idempotency.add(
                IdempotencyRecord(
                    user_id=actor.id,
                    key=idempotency_key,
                    request_hash=fingerprint,
                    booking_id=booking.id,
                    response_body=result.model_dump(mode="json"),
                )
            )
        return result

    async def _replay(
        self, user_id: int, key: str, fingerprint: str
    ) -> BookingOut | None:
        record = await self.idempotency.get(user_id, key)
        if record is None:
            return None
        if record.request_hash != fingerprint:
            raise IdempotencyMismatchError()
        return BookingOut.model_validate(record.response_body)

    def _validate_interval(self, data: CreateBookingRequest, now: datetime) -> None:
        problems: list[ErrorItem] = []
        starts, ends = data.starts_at, data.ends_at

        for name, value in (("starts_at", starts), ("ends_at", ends)):
            if value.tzinfo is None:
                problems.append(
                    ErrorItem(name, "format", "Время должно содержать часовой пояс")
                )
        if problems:
            raise BusinessValidationError(details=problems)

        duration = ends - starts
        if duration <= timedelta(0):
            problems.append(
                ErrorItem("ends_at", "business_rule", "Конец брони должен быть позже начала")
            )
        elif duration < MIN_DURATION:
            problems.append(
                ErrorItem(
                    "ends_at", "business_rule", "Длительность брони не может быть меньше 15 минут"
                )
            )
        elif duration > MAX_DURATION:
            problems.append(
                ErrorItem(
                    "ends_at", "business_rule", "Длительность брони не может превышать 8 часов"
                )
            )

        local_start = starts.astimezone(self.tz)
        if (
            local_start.minute % SLOT_STEP_MINUTES
            or local_start.second
            or local_start.microsecond
        ):
            problems.append(
                ErrorItem(
                    "starts_at", "business_rule", "Начало брони должно быть кратно 15 минутам"
                )
            )

        if starts <= now:
            problems.append(
                ErrorItem("starts_at", "business_rule", "Бронировать можно только будущее время")
            )

        if problems:
            raise BusinessValidationError(details=problems)

    async def _check_working_days(self, starts: datetime, ends: datetime) -> bool:
        """Все календарные дни, которые задевает бронь, должны быть рабочими.
        Возвращает True, если хоть один ответ получен по запасному правилу."""
        first = starts.astimezone(self.tz).date()
        # ends — открытая граница: бронь до 00:00 следующий день не задевает.
        last = (ends - timedelta(microseconds=1)).astimezone(self.tz).date()

        stale = False
        day = first
        while day <= last:
            answer = await self.calendar.is_working_day(day)
            stale = stale or answer.stale
            if not answer.is_working:
                raise NonWorkingDayError(
                    f"{day.isoformat()} — нерабочий день",
                    details=[
                        ErrorItem(
                            "starts_at",
                            "business_rule",
                            "Бронировать можно только в рабочий день",
                        )
                    ],
                )
            day += timedelta(days=1)
        return stale

    # ------------------------------------------------------------------
    # Чтение
    # ------------------------------------------------------------------

    async def get(self, actor: User, booking_id: int) -> BookingOut:
        async with self.session.begin():
            booking = await self.bookings.get(booking_id)
        if booking is None:
            raise NotFoundError("Бронь не найдена")
        if booking.user_id != actor.id and actor.role != UserRole.admin:
            raise AccessDeniedError("Бронь принадлежит другому сотруднику")
        return BookingOut.model_validate(booking)

    async def list(
        self, actor: User, filters: BookingFilters, *, limit: int, offset: int
    ) -> BookingList:
        descending = filters.sort.startswith("-")
        field = filters.sort.lstrip("-")
        if field not in BookingRepository.SORTABLE:
            raise InvalidRequestError(
                "Недопустимое значение параметра sort",
                details=[
                    ErrorItem(
                        "sort", "enum", "Допустимые поля: starts_at, created_at"
                    )
                ],
            )
        limit = min(limit, self.settings.page_limit_max)
        # Обычный сотрудник видит только свои брони; администратор — все.
        owner = None if actor.role == UserRole.admin else actor.id

        async with self.session.begin():
            rows, total = await self.bookings.list(
                user_id=owner,
                resource_id=filters.resource_id,
                status=filters.status,
                starts_from=filters.starts_from,
                starts_to=filters.starts_to,
                sort_field=field,
                descending=descending,
                limit=limit,
                offset=offset,
            )
        return BookingList(
            data=[BookingOut.model_validate(b) for b in rows],
            pagination=Pagination.build(total=total, limit=limit, offset=offset),
        )

    async def availability(self, resource_id: int, day: date) -> AvailabilityResponse:
        window_start = datetime.combine(day, time.min, tzinfo=self.tz)
        window_end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=self.tz)

        async with self.session.begin():
            resource = await self.resources.get(resource_id)
            if resource is None:
                raise NotFoundError("Переговорка не найдена")
            if not resource.is_active:
                return AvailabilityResponse(resource_id=resource_id, date=day, slots=[])
            busy = await self.bookings.active_in_window(resource_id, window_start, window_end)

        slots: list[AvailabilitySlot] = []
        cursor = window_start.astimezone(timezone.utc)
        end = window_end.astimezone(timezone.utc)
        for booking in busy:
            if booking.starts_at > cursor:
                slots.append(AvailabilitySlot(starts_at=cursor, ends_at=booking.starts_at))
            cursor = max(cursor, booking.ends_at)
        if cursor < end:
            slots.append(AvailabilitySlot(starts_at=cursor, ends_at=end))
        return AvailabilityResponse(resource_id=resource_id, date=day, slots=slots)

    # ------------------------------------------------------------------
    # Переходы статусов
    # ------------------------------------------------------------------

    async def confirm(self, actor: User, booking_id: int) -> BookingOut:
        now = utcnow()
        async with self.session.begin():
            booking = await self._owned_for_update(actor, booking_id)
            if booking.status != BookingStatus.pending:
                raise InvalidStateError(
                    f"Подтвердить можно только бронь в статусе pending, "
                    f"текущий статус: {booking.status.value}"
                )
            ttl = timedelta(minutes=self.settings.pending_ttl_minutes)
            if booking.created_at + ttl <= now:
                # Фоновая задача ещё не дошла, но срок подтверждения истёк.
                raise InvalidStateError("Срок подтверждения брони истёк")
            if booking.starts_at <= now:
                raise InvalidStateError("Бронь уже началась")
            booking.status = BookingStatus.confirmed
            await self.session.flush()
            result = BookingOut.model_validate(booking)
        return result

    async def cancel(self, actor: User, booking_id: int) -> BookingOut:
        now = utcnow()
        async with self.session.begin():
            booking = await self._owned_for_update(actor, booking_id)
            if booking.status == BookingStatus.cancelled:
                raise InvalidStateError("Бронь уже отменена")
            if booking.ends_at <= now:
                raise InvalidStateError("Нельзя отменить завершившуюся бронь")
            booking.status = BookingStatus.cancelled
            await self.session.flush()
            result = BookingOut.model_validate(booking)
        return result

    async def _owned_for_update(self, actor: User, booking_id: int) -> Booking:
        booking = await self.bookings.get(booking_id, for_update=True)
        if booking is None:
            raise NotFoundError("Бронь не найдена")
        if booking.user_id != actor.id:
            raise AccessDeniedError("Операция доступна только владельцу брони")
        return booking
