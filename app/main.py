"""
Точка входа: сборка приложения и его жизненный цикл.

lifespan создаёт при старте и освобождает при остановке всё, что живёт
дольше одного запроса: пул соединений с БД, HTTP-клиент календаря и
фоновую задачу отмены просроченных броней.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta

from fastapi import FastAPI, Request

from app.api.errors import install_error_handlers
from app.clients.calendar import ProductionCalendar, make_calendar_http_client
from app.core.config import Settings, get_settings
from app.db.session import make_engine, make_session_factory
from app.routers import bookings, equipment, resources, system
from app.workers.expire_pending import PendingExpirer

API_PREFIX = "/api/v1"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = make_engine(settings)
        session_factory = make_session_factory(engine)
        calendar_http = make_calendar_http_client(settings)
        expirer = PendingExpirer(
            session_factory,
            ttl=timedelta(minutes=settings.pending_ttl_minutes),
            interval_seconds=settings.expire_interval_seconds,
        )

        app.state.settings = settings
        app.state.session_factory = session_factory
        app.state.calendar = ProductionCalendar.from_settings(calendar_http, settings)

        expirer.start()
        try:
            yield
        finally:
            # Порядок обратный созданию: сначала фоновая задача (ей нужна БД),
            # потом внешний клиент, потом пул соединений.
            await expirer.stop()
            await calendar_http.aclose()
            await engine.dispose()

    app = FastAPI(
        title="Meeting Room Booking API",
        version="1.0.0",
        lifespan=lifespan,
        openapi_url=f"{API_PREFIX}/openapi.json",
        docs_url=f"{API_PREFIX}/docs",
    )

    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or f"req_{uuid.uuid4().hex[:12]}"
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response

    install_error_handlers(app)

    app.include_router(system.router, prefix=API_PREFIX)
    app.include_router(resources.router, prefix=API_PREFIX)
    app.include_router(bookings.router, prefix=API_PREFIX)
    app.include_router(equipment.router, prefix=API_PREFIX)
    return app


app = create_app()
