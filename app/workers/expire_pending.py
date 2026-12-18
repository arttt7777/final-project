"""
Фоновая задача: отменяет брони, не подтверждённые за 15 минут.

Запускается в lifespan при старте приложения и корректно останавливается
при выключении: выставляем событие stop, ждём, пока текущая итерация
закончится, и только потом закрываем пул соединений.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.repositories import BookingRepository

logger = logging.getLogger(__name__)


class PendingExpirer:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        ttl: timedelta,
        interval_seconds: float,
    ) -> None:
        self._session_factory = session_factory
        self._ttl = ttl
        self._interval = interval_seconds
        self._stop = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    async def run_once(self) -> int:
        cutoff = datetime.now(timezone.utc) - self._ttl
        async with self._session_factory() as session, session.begin():
            return await BookingRepository(session).expire_pending(cutoff)

    async def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                expired = await self.run_once()
                if expired:
                    logger.info("expired %d pending bookings", expired)
            except Exception:  # noqa: BLE001 - задача не должна умирать от сбоя БД
                logger.exception("pending expiration failed")
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self._interval)
            except TimeoutError:
                pass

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop(), name="expire-pending-bookings")

    async def stop(self, timeout: float = 10.0) -> None:
        self._stop.set()
        if self._task is None:
            return
        try:
            await asyncio.wait_for(self._task, timeout=timeout)
        except TimeoutError:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
