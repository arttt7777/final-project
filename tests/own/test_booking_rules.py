"""
Юнит-тесты правил брони, которым не нужна база: валидация интервала
и отпечаток запроса для идемпотентности.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.core.config import Settings
from app.core.errors import BusinessValidationError
from app.schemas import CreateBookingRequest
from app.services.bookings import BookingService, request_fingerprint

MSK = timezone(timedelta(hours=3))
NOW = datetime(2027, 3, 1, 9, 0, tzinfo=MSK)


@pytest.fixture
def service() -> BookingService:
    settings = Settings(jwt_secret="unit-test-secret-0123456789")
    return BookingService(session=None, calendar=None, settings=settings)  # type: ignore[arg-type]


def request(start: datetime, minutes: int = 60) -> CreateBookingRequest:
    return CreateBookingRequest(
        resource_id=1, starts_at=start, ends_at=start + timedelta(minutes=minutes)
    )


def issues(service: BookingService, data: CreateBookingRequest) -> set[tuple[str, str]]:
    with pytest.raises(BusinessValidationError) as caught:
        service._validate_interval(data, NOW)
    return {(d.field, d.message) for d in caught.value.details}


def test_valid_interval_passes(service):
    service._validate_interval(request(NOW + timedelta(hours=1)), NOW)


def test_exactly_eight_hours_is_allowed(service):
    service._validate_interval(request(NOW + timedelta(hours=1), minutes=8 * 60), NOW)


def test_naive_datetime_is_rejected(service):
    naive = datetime(2027, 3, 1, 10, 0)
    found = issues(service, request(naive))
    assert any(field == "starts_at" for field, _ in found)


def test_several_problems_reported_together(service):
    # 10:07 и в прошлом: клиент получает обе ошибки сразу, а не по одной.
    found = issues(service, request(NOW - timedelta(minutes=53), minutes=30))
    messages = {message for _, message in found}
    assert "Начало брони должно быть кратно 15 минутам" in messages
    assert "Бронировать можно только будущее время" in messages


def test_fingerprint_ignores_timezone_notation():
    moscow = request(datetime(2027, 3, 1, 10, 0, tzinfo=MSK))
    utc = request(datetime(2027, 3, 1, 7, 0, tzinfo=timezone.utc))
    assert request_fingerprint(moscow) == request_fingerprint(utc)


def test_fingerprint_depends_on_comment():
    base = request(datetime(2027, 3, 1, 10, 0, tzinfo=MSK))
    other = base.model_copy(update={"comment": "другое"})
    assert request_fingerprint(base) != request_fingerprint(other)
