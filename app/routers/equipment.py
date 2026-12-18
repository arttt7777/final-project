"""HTTP-слой справочника оборудования (расширение)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path, Query, Response, status

from app.api.deps import CurrentUser, EquipmentServiceDep
from app.schemas import (
    CreateEquipmentRequest,
    EquipmentList,
    EquipmentOut,
    ResourceList,
)

router = APIRouter(prefix="/equipment", tags=["equipment"])

EquipmentId = Annotated[int, Path(ge=1)]


@router.get("", response_model=EquipmentList, operation_id="listEquipment")
async def list_equipment(
    _: CurrentUser,
    service: EquipmentServiceDep,
    limit: Annotated[int, Query(ge=1)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> EquipmentList:
    return await service.list(limit=limit, offset=offset)


@router.post(
    "",
    response_model=EquipmentOut,
    status_code=status.HTTP_201_CREATED,
    operation_id="createEquipment",
)
async def create_equipment(
    body: CreateEquipmentRequest,
    actor: CurrentUser,
    service: EquipmentServiceDep,
    response: Response,
) -> EquipmentOut:
    item = await service.create(actor, body)
    response.headers["Location"] = f"/api/v1/equipment/{item.id}"
    return item


@router.get("/{equipment_id}", response_model=EquipmentOut, operation_id="getEquipment")
async def get_equipment(
    equipment_id: EquipmentId, _: CurrentUser, service: EquipmentServiceDep
) -> EquipmentOut:
    return await service.get(equipment_id)


@router.delete(
    "/{equipment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="deleteEquipment",
)
async def delete_equipment(
    equipment_id: EquipmentId, actor: CurrentUser, service: EquipmentServiceDep
) -> Response:
    await service.delete(actor, equipment_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{equipment_id}/resources",
    response_model=ResourceList,
    operation_id="listResourcesWithEquipment",
)
async def list_resources_with_equipment(
    equipment_id: EquipmentId,
    _: CurrentUser,
    service: EquipmentServiceDep,
    limit: Annotated[int, Query(ge=1)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    is_active: bool | None = None,
) -> ResourceList:
    return await service.resources_with(
        equipment_id, is_active=is_active, limit=limit, offset=offset
    )
