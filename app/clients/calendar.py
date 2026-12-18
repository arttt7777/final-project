"""
Клиент производственного календаря (контракт isdayoff.ru).

GET {base}/YYYYMMDD -> "0" рабочий, "1" выходной, "100" некорректная дата.

Что здесь сделано:
- один httpx.AsyncClient на всё приложение (создаётся в lifespan);
- тайм-аут на каждом вызове, раздельно connect и read;
- повторы только при тайм-ауте, обрыве соединения и 5xx, с экспоненциальной
  паузой и случайной добавкой (jitter); на 4xx повторов нет;
- кеш удачных ответов: один день не запрашивается дважды;
- если календарь не ответил — запасное правило «пн-пт рабочие» и признак
  stale=True. Запасной ответ НЕ кешируется: когда календарь оживёт,
  день спросят снова.
"""

from __future__ import annotations

import asyncio
import logging
import random
from dataclasses import dataclass
from datetime import date

import httpx

from app.core.config import Settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class WorkdayAnswer:
    is_working: bool
    stale: bool


class CalendarUnavailable(Exception):
    """Календарь не дал достоверного ответа. Наружу клиента не выходит."""


class _Retryable(Exception):
    pass


def make_calendar_http_client(settings: Settings) -> httpx.AsyncClient:
    timeout = httpx.Timeout(
        connect=settings.calendar_connect_timeout,
        read=settings.calendar_read_timeout,
        write=settings.calendar_read_timeout,
        pool=settings.calendar_connect_timeout,
    )
    return httpx.AsyncClient(base_url=settings.calendar_base_url, timeout=timeout)


class ProductionCalendar:
    def __init__(
        self,
        http: httpx.AsyncClient,
        *,
        max_attempts: int = 3,
        backoff_base: float = 0.2,
        backoff_jitter: float = 0.2,
    ) -> None:
        self._http = http
        self._max_attempts = max_attempts
        self._backoff_base = backoff_base
        self._backoff_jitter = backoff_jitter
        self._cache: dict[date, bool] = {}
        # Один замок на день: параллельные запросы про один день не идут
        # в календарь пачкой, а ждут первый ответ (single flight).
        self._locks: dict[date, asyncio.Lock] = {}

    @classmethod
    def from_settings(cls, http: httpx.AsyncClient, settings: Settings) -> ProductionCalendar:
        return cls(
            http,
            max_attempts=settings.calendar_max_attempts,
            backoff_base=settings.calendar_backoff_base,
            backoff_jitter=settings.calendar_backoff_jitter,
        )

    async def is_working_day(self, day: date) -> WorkdayAnswer:
        if day in self._cache:
            return WorkdayAnswer(self._cache[day], stale=False)

        lock = self._locks.setdefault(day, asyncio.Lock())
        async with lock:
            if day in self._cache:
                return WorkdayAnswer(self._cache[day], stale=False)
            try:
                is_working = await self._fetch(day)
            except CalendarUnavailable:
                logger.warning("calendar unavailable for %s, using weekday fallback", day)
                return WorkdayAnswer(day.weekday() < 5, stale=True)
            self._cache[day] = is_working
            return WorkdayAnswer(is_working, stale=False)

    async def _fetch(self, day: date) -> bool:
        path = f"/{day:%Y%m%d}"
        for attempt in range(1, self._max_attempts + 1):
            try:
                return await self._fetch_once(path)
            except _Retryable as exc:
                if attempt == self._max_attempts:
                    raise CalendarUnavailable(str(exc)) from exc
                await asyncio.sleep(self._backoff(attempt))
        raise CalendarUnavailable("no attempts")  # pragma: no cover

    async def _fetch_once(self, path: str) -> bool:
        try:
            response = await self._http.get(path)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            # TransportError покрывает обрыв соединения и отказ в подключении.
            raise _Retryable(type(exc).__name__) from exc

        if response.status_code >= 500:
            raise _Retryable(f"HTTP {response.status_code}")
        if response.status_code >= 400:
            # 4xx — ошибка запроса; повтор не поможет.
            raise CalendarUnavailable(f"HTTP {response.status_code}")

        body = response.text.strip()
        if body == "0":
            return True
        if body == "1":
            return False
        raise CalendarUnavailable(f"unexpected body {body[:20]!r}")

    def _backoff(self, attempt: int) -> float:
        return self._backoff_base * (2 ** (attempt - 1)) + random.uniform(
            0, self._backoff_jitter
        )
