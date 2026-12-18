"""
Расширение «Оборудование».

Правила:
- название оборудования уникально без учёта регистра (409 EQUIPMENT_NAME_TAKEN);
- одно оборудование установлено в переговорке не более одного раза — количество
  задаётся полем quantity (409 EQUIPMENT_ALREADY_ATTACHED);
- нельзя удалить оборудование, пока оно установлено хоть в одной переговорке
  (409 EQUIPMENT_IN_USE);
- менять справочник и комплектацию может только администратор.
Уникальность держат ограничения базы; проверки в коде дают понятный ответ.
"""

from __future__ import annotations

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import (
    EquipmentAlreadyAttachedError,
    EquipmentInUseError,
    EquipmentNameTakenError,
    NotFoundError,
)
from app.models import Equipment, ResourceEquipment, User
from app.repositories import EquipmentRepository, ResourceRepository, constraint_name
from app.schemas import (
    AttachEquipmentRequest,
    CreateEquipmentRequest,
    EquipmentList,
    EquipmentOut,
    Pagination,
    ResourceEquipmentList,
    ResourceEquipmentOut,
    ResourceList,
    ResourceOut,
)
from app.services.resources import require_admin

NAME_CONSTRAINT = "uq_equipment_name_lower"
LINK_CONSTRAINT = "uq_resource_equipment"


def _link_out(link: ResourceEquipment) -> ResourceEquipmentOut:
    return ResourceEquipmentOut(
        resource_id=link.resource_id,
        equipment_id=link.equipment_id,
        name=link.equipment.name,
        quantity=link.quantity,
        created_at=link.created_at,
    )


class EquipmentService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.settings = settings
        self.equipment = EquipmentRepository(session)
        self.resources = ResourceRepository(session)

    async def create(self, actor: User, data: CreateEquipmentRequest) -> EquipmentOut:
        require_admin(actor)
        async with self.session.begin():
            try:
                item = await self.equipment.add(
                    Equipment(name=data.name.strip(), description=data.description)
                )
            except IntegrityError as exc:
                if constraint_name(exc) == NAME_CONSTRAINT:
                    raise EquipmentNameTakenError() from None
                raise
            result = EquipmentOut.model_validate(item)
        return result

    async def get(self, equipment_id: int) -> EquipmentOut:
        async with self.session.begin():
            item = await self.equipment.get(equipment_id)
        if item is None:
            raise NotFoundError("Оборудование не найдено")
        return EquipmentOut.model_validate(item)

    async def list(self, *, limit: int, offset: int) -> EquipmentList:
        limit = min(limit, self.settings.page_limit_max)
        async with self.session.begin():
            rows, total = await self.equipment.list(limit=limit, offset=offset)
        return EquipmentList(
            data=[EquipmentOut.model_validate(e) for e in rows],
            pagination=Pagination.build(total=total, limit=limit, offset=offset),
        )

    async def delete(self, actor: User, equipment_id: int) -> None:
        require_admin(actor)
        async with self.session.begin():
            item = await self.equipment.get(equipment_id)
            if item is None:
                raise NotFoundError("Оборудование не найдено")
            if await self.equipment.is_attached_anywhere(equipment_id):
                raise EquipmentInUseError()
            try:
                await self.equipment.delete(item)
            except IntegrityError:
                # Кто-то успел установить оборудование между проверкой и DELETE:
                # внешний ключ resource_equipment.equipment_id не даст удалить.
                raise EquipmentInUseError() from None

    async def attach(
        self, actor: User, resource_id: int, data: AttachEquipmentRequest
    ) -> ResourceEquipmentOut:
        require_admin(actor)
        async with self.session.begin():
            if await self.resources.get(resource_id) is None:
                raise NotFoundError("Переговорка не найдена")
            if await self.equipment.get(data.equipment_id) is None:
                raise NotFoundError("Оборудование не найдено")
            if await self.equipment.get_link(resource_id, data.equipment_id):
                raise EquipmentAlreadyAttachedError()
            try:
                link = await self.equipment.add_link(
                    ResourceEquipment(
                        resource_id=resource_id,
                        equipment_id=data.equipment_id,
                        quantity=data.quantity,
                    )
                )
            except IntegrityError as exc:
                if constraint_name(exc) == LINK_CONSTRAINT:
                    raise EquipmentAlreadyAttachedError() from None
                raise
            result = _link_out(link)
        return result

    async def detach(self, actor: User, resource_id: int, equipment_id: int) -> None:
        require_admin(actor)
        async with self.session.begin():
            link = await self.equipment.get_link(resource_id, equipment_id)
            if link is None:
                raise NotFoundError("Оборудование не установлено в этой переговорке")
            await self.equipment.delete_link(link)

    async def for_resource(self, resource_id: int) -> ResourceEquipmentList:
        async with self.session.begin():
            if await self.resources.get(resource_id) is None:
                raise NotFoundError("Переговорка не найдена")
            links = await self.equipment.links_for_resource(resource_id)
            data = [_link_out(link) for link in links]
        return ResourceEquipmentList(resource_id=resource_id, data=data)

    async def resources_with(
        self, equipment_id: int, *, is_active: bool | None, limit: int, offset: int
    ) -> ResourceList:
        limit = min(limit, self.settings.page_limit_max)
        async with self.session.begin():
            if await self.equipment.get(equipment_id) is None:
                raise NotFoundError("Оборудование не найдено")
            rows, total = await self.equipment.resources_with_equipment(
                equipment_id, is_active=is_active, limit=limit, offset=offset
            )
        return ResourceList(
            data=[ResourceOut.model_validate(r) for r in rows],
            pagination=Pagination.build(total=total, limit=limit, offset=offset),
        )
