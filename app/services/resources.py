"""Сценарии работы с переговорками."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AccessDeniedError, NotFoundError
from app.models import Resource, User, UserRole
from app.repositories import ResourceRepository
from app.schemas import CreateResourceRequest, Pagination, ResourceList, ResourceOut


def require_admin(actor: User) -> None:
    if actor.role != UserRole.admin:
        raise AccessDeniedError("Операция доступна только администратору")


class ResourceService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.settings = settings
        self.resources = ResourceRepository(session)

    async def create(self, actor: User, data: CreateResourceRequest) -> ResourceOut:
        require_admin(actor)
        async with self.session.begin():
            resource = await self.resources.add(
                Resource(name=data.name, capacity=data.capacity, is_active=data.is_active)
            )
            result = ResourceOut.model_validate(resource)
        return result

    async def get(self, resource_id: int) -> ResourceOut:
        async with self.session.begin():
            resource = await self.resources.get(resource_id)
        if resource is None:
            raise NotFoundError("Переговорка не найдена")
        return ResourceOut.model_validate(resource)

    async def list(self, *, is_active: bool | None, limit: int, offset: int) -> ResourceList:
        limit = min(limit, self.settings.page_limit_max)
        async with self.session.begin():
            rows, total = await self.resources.list(
                is_active=is_active, limit=limit, offset=offset
            )
        return ResourceList(
            data=[ResourceOut.model_validate(r) for r in rows],
            pagination=Pagination.build(total=total, limit=limit, offset=offset),
        )
