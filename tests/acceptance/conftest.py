"""
Фикстуры приёмочных тестов.

Тесты работают с вашим сервисом как с чёрным ящиком — только по HTTP.
Ни один тест не импортирует ваш код, поэтому внутреннее устройство сервиса
может быть любым, лишь бы контракт соблюдался.

Запуск:
    BASE_URL=http://localhost:8000/api/v1 \
    CALENDAR_STUB_URL=http://localhost:9000 \
    pytest tests/acceptance -v
"""

from __future__ import annotations

import os
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio

BASE_URL = os.environ.get("BASE_URL", "http://localhost:8000/api/v1")
CALENDAR_STUB_URL = os.environ.get("CALENDAR_STUB_URL", "http://localhost:9000")

# Пользователи, которые должны быть созданы (см. задание, раздел «Данные»).
USERS = {
    "alice": "alice-secret",
    "bob": "bob-secret",
    "admin": "admin-secret",
}

MSK = timezone(timedelta(hours=3))


# --------------------------------------------------------------------------
# HTTP-клиенты
# --------------------------------------------------------------------------


@pytest_asyncio.fixture
async def anon() -> httpx.AsyncClient:
    """Клиент без авторизации."""
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=20.0) as client:
        yield client


async def _token(client: httpx.AsyncClient, username: str) -> str:
    response = await client.post(
        "/auth/token",
        json={"username": username, "password": USERS[username]},
    )
    assert response.status_code == 200, (
        f"POST /auth/token для {username} вернул {response.status_code}. "
        "Проверьте, что сид создаёт пользователей из задания."
    )
    return response.json()["access_token"]


@pytest_asyncio.fixture
async def alice(anon: httpx.AsyncClient) -> httpx.AsyncClient:
    """Обычный пользователь. После теста освобождает только созданные им брони."""
    token = await _token(anon, "alice")
    active_ids: set[int] = set()
    bookings_path = anon.build_request("POST", "/bookings").url.path

    async def track_booking(response: httpx.Response) -> None:
        if response.request.method != "POST":
            return
        path = response.request.url.path
        if path == bookings_path and response.status_code == 201:
            await response.aread()
            active_ids.add(response.json()["id"])
        elif (
            path.startswith(bookings_path + "/")
            and path.endswith("/cancel")
            and response.status_code == 200
        ):
            await response.aread()
            active_ids.discard(response.json()["id"])

    async with httpx.AsyncClient(
        base_url=BASE_URL,
        timeout=20.0,
        headers={"Authorization": f"Bearer {token}"},
        event_hooks={"response": [track_booking]},
    ) as client:
        try:
            yield client
        finally:
            for booking_id in sorted(active_ids):
                result = await client.post(f"/bookings/{booking_id}/cancel")
                result.raise_for_status()


@pytest_asyncio.fixture
async def bob(anon: httpx.AsyncClient) -> httpx.AsyncClient:
    """Второй обычный пользователь — нужен для проверок доступа."""
    token = await _token(anon, "bob")
    async with httpx.AsyncClient(
        base_url=BASE_URL,
        timeout=20.0,
        headers={"Authorization": f"Bearer {token}"},
    ) as client:
        yield client


@pytest_asyncio.fixture
async def admin(anon: httpx.AsyncClient) -> httpx.AsyncClient:
    """Администратор — может создавать переговорки."""
    token = await _token(anon, "admin")
    async with httpx.AsyncClient(
        base_url=BASE_URL,
        timeout=20.0,
        headers={"Authorization": f"Bearer {token}"},
    ) as client:
        yield client


# --------------------------------------------------------------------------
# Данные
# --------------------------------------------------------------------------


@pytest_asyncio.fixture
async def resource(admin: httpx.AsyncClient) -> dict[str, Any]:
    """Свежая активная переговорка. Каждый тест получает свою."""
    response = await admin.post(
        "/resources",
        json={"name": f"Room-{uuid4().hex[:8]}", "capacity": 6},
    )
    assert response.status_code == 201, (
        f"POST /resources вернул {response.status_code}, ожидался 201. "
        f"Тело: {response.text[:300]}"
    )
    return response.json()


@pytest_asyncio.fixture
async def inactive_resource(admin: httpx.AsyncClient) -> dict[str, Any]:
    """Деактивированная переговорка."""
    response = await admin.post(
        "/resources",
        json={
            "name": f"Room-off-{uuid4().hex[:8]}",
            "capacity": 4,
            "is_active": False,
        },
    )
    assert response.status_code == 201
    return response.json()


def next_working_day(offset_days: int = 7) -> date:
    """
    Ближайший будний день не раньше чем через offset_days.

    Заглушка календаря считает рабочими днями пн-пт, поэтому тестам достаточно
    пропустить выходные.
    """
    day = datetime.now(MSK).date() + timedelta(days=offset_days)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day


def slot(
    resource_id: int,
    hour: int = 10,
    minutes: int = 60,
    day: date | None = None,
) -> dict[str, Any]:
    """Корректное тело запроса на создание брони."""
    day = day or next_working_day()
    starts = datetime.combine(day, time(hour, 0), tzinfo=MSK)
    ends = starts + timedelta(minutes=minutes)
    return {
        "resource_id": resource_id,
        "starts_at": starts.isoformat(),
        "ends_at": ends.isoformat(),
        "comment": "acceptance",
    }


@pytest.fixture
def booking_payload(resource: dict[str, Any]) -> dict[str, Any]:
    return slot(resource["id"])


@pytest_asyncio.fixture
async def calendar_booking_payload(
    resource: dict[str, Any], pytestconfig: pytest.Config
) -> dict[str, Any]:
    """Выбирает отдельный будний день для проверки сбоя календаря."""
    async with httpx.AsyncClient(base_url=CALENDAR_STUB_URL, timeout=10.0) as client:
        response = await client.post("/control/unused-workday")
    if response.status_code in (404, 405):
        # У заглушки из исходного архива нет операции резервирования даты.
        cache_key = "acceptance/last_calendar_test_day"
        previous = pytestconfig.cache.get(cache_key, date.min.isoformat())
        last_day = date.fromisoformat(previous)
        next_offset = (last_day - datetime.now(MSK).date()).days + 1
        day = next_working_day(offset_days=max(14, next_offset))
        pytestconfig.cache.set(cache_key, day.isoformat())
    else:
        response.raise_for_status()
        day = date.fromisoformat(response.json()["day"])
    return slot(resource["id"], day=day)


def idem() -> dict[str, str]:
    """Свежий заголовок идемпотентности."""
    return {"Idempotency-Key": str(uuid4())}


# --------------------------------------------------------------------------
# Управление заглушкой производственного календаря
# --------------------------------------------------------------------------


@pytest_asyncio.fixture
async def calendar():
    """
    Управляет режимом заглушки календаря.

    Использование:
        await calendar("fail")   — заглушка отвечает 500
        await calendar("slow")   — заглушка отвечает через 30 секунд
        await calendar("ok")     — нормальный режим

    После теста режим автоматически возвращается в ok.
    """
    async with httpx.AsyncClient(base_url=CALENDAR_STUB_URL, timeout=10.0) as client:

        async def set_mode(mode: str) -> None:
            response = await client.post("/control/mode", json={"mode": mode})
            assert response.status_code == 200, (
                "Заглушка календаря недоступна. Поднимите её командой из задания "
                "и убедитесь, что сервис ходит именно в неё (CALENDAR_BASE_URL)."
            )

        try:
            yield set_mode
        finally:
            await client.post("/control/mode", json={"mode": "ok"})


# --------------------------------------------------------------------------
# Вспомогательное
# --------------------------------------------------------------------------


def assert_error_shape(body: dict[str, Any], expected_code: str | None = None) -> None:
    """Проверяет, что тело ошибки соответствует ErrorResponse из контракта."""
    assert "error" in body, f"В теле ошибки нет ключа error: {body}"
    error = body["error"]
    for field in ("code", "message", "details", "request_id"):
        assert field in error, f"В error нет поля {field}: {error}"
    assert isinstance(error["details"], list), "details должен быть массивом"
    assert isinstance(error["request_id"], str) and error["request_id"], (
        "request_id должен быть непустой строкой"
    )
    if expected_code is not None:
        assert error["code"] == expected_code, (
            f"Ожидался code={expected_code}, получен {error['code']}"
        )
