"""
Юнит-тесты клиента календаря. Сеть не используется: httpx.MockTransport
подменяет транспорт, сервер «отвечает» функцией внутри теста.
"""

from __future__ import annotations

from datetime import date

import httpx
import pytest

from app.clients.calendar import ProductionCalendar

pytestmark = pytest.mark.asyncio

MONDAY = date(2027, 3, 1)
SATURDAY = date(2027, 3, 6)


def make_calendar(handler) -> tuple[ProductionCalendar, httpx.AsyncClient]:
    http = httpx.AsyncClient(
        base_url="http://calendar.test", transport=httpx.MockTransport(handler)
    )
    calendar = ProductionCalendar(http, max_attempts=3, backoff_base=0.0, backoff_jitter=0.0)
    return calendar, http


async def test_working_day_and_cache():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, text="0")

    calendar, http = make_calendar(handler)
    async with http:
        first = await calendar.is_working_day(MONDAY)
        second = await calendar.is_working_day(MONDAY)

    assert first.is_working and not first.stale
    assert second.is_working and not second.stale
    assert calls == ["/20270301"], "один и тот же день не запрашивается дважды"


async def test_day_off_answer():
    calendar, http = make_calendar(lambda r: httpx.Response(200, text="1"))
    async with http:
        answer = await calendar.is_working_day(MONDAY)
    assert answer.is_working is False and answer.stale is False


async def test_retries_on_5xx_then_succeeds():
    attempts = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["n"] += 1
        if attempts["n"] < 3:
            return httpx.Response(503, text="busy")
        return httpx.Response(200, text="0")

    calendar, http = make_calendar(handler)
    async with http:
        answer = await calendar.is_working_day(MONDAY)

    assert attempts["n"] == 3
    assert answer.is_working and not answer.stale


async def test_no_retry_on_4xx_and_fallback():
    attempts = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["n"] += 1
        return httpx.Response(404)

    calendar, http = make_calendar(handler)
    async with http:
        answer = await calendar.is_working_day(SATURDAY)

    assert attempts["n"] == 1, "на 4xx повторов нет"
    assert answer.stale is True
    assert answer.is_working is False, "запасное правило: суббота — выходной"


async def test_timeout_falls_back_and_is_not_cached():
    state = {"down": True, "calls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        state["calls"] += 1
        if state["down"]:
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(200, text="1")

    calendar, http = make_calendar(handler)
    async with http:
        degraded = await calendar.is_working_day(MONDAY)
        assert degraded.stale is True and degraded.is_working is True
        assert state["calls"] == 3, "таймаут повторяется до max_attempts"

        state["down"] = False
        fresh = await calendar.is_working_day(MONDAY)

    assert fresh.stale is False
    assert fresh.is_working is False, "запасной ответ не закешировался"
