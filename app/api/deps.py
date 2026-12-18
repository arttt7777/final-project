"""
Зависимости FastAPI: сессия, сервисы, текущий пользователь.

Роутеры получают отсюда готовые сервисы и пользователя — сами они
к сессии базы и внешним клиентам не обращаются.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.calendar import ProductionCalendar
from app.core.config import Settings
from app.models import User
from app.services.auth import AuthService
from app.services.bookings import BookingService
from app.services.equipment import EquipmentService
from app.services.resources import ResourceService

# auto_error=False: без токена FastAPI по умолчанию отвечает 403,
# а по контракту нужен 401 в формате ErrorResponse.
_bearer = HTTPBearer(auto_error=False)


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.session_factory() as session:
        yield session


def get_calendar(request: Request) -> ProductionCalendar:
    return request.app.state.calendar


SessionDep = Annotated[AsyncSession, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings_dep)]


def get_auth_service(session: SessionDep, settings: SettingsDep) -> AuthService:
    return AuthService(session, settings)


def get_booking_service(
    session: SessionDep,
    settings: SettingsDep,
    calendar: Annotated[ProductionCalendar, Depends(get_calendar)],
) -> BookingService:
    return BookingService(session, calendar, settings)


def get_resource_service(session: SessionDep, settings: SettingsDep) -> ResourceService:
    return ResourceService(session, settings)


def get_equipment_service(session: SessionDep, settings: SettingsDep) -> EquipmentService:
    return EquipmentService(session, settings)


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]


async def get_current_user(
    auth: AuthServiceDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    return await auth.user_from_token(credentials.credentials if credentials else None)


CurrentUser = Annotated[User, Depends(get_current_user)]
BookingServiceDep = Annotated[BookingService, Depends(get_booking_service)]
ResourceServiceDep = Annotated[ResourceService, Depends(get_resource_service)]
EquipmentServiceDep = Annotated[EquipmentService, Depends(get_equipment_service)]
