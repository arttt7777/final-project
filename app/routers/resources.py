"""HTTP-слой переговорок."""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Path, Query, Response, status

from app.api.deps import BookingServiceDep, CurrentUser, ResourceServiceDep
from app.schemas import (
    AvailabilityResponse,
    CreateResourceRequest,
    ResourceList,
    ResourceOut,
)

router = APIRouter(prefix="/resources", tags=["resources"])

ResourceId = Annotated[int, Path(ge=1)]


@router.get("", response_model=ResourceList, operation_id="listResources")
async def list_resources(
    _: CurrentUser,
    service: ResourceServiceDep,
    limit: Annotated[int, Query(ge=1)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    is_active: bool | None = None,
) -> ResourceList:
    return await service.list(is_active=is_active, limit=limit, offset=offset)


@router.post(
    "",
    response_model=ResourceOut,
    status_code=status.HTTP_201_CREATED,
    operation_id="createResource",
)
async def create_resource(
    body: CreateResourceRequest,
    actor: CurrentUser,
    service: ResourceServiceDep,
    response: Response,
) -> ResourceOut:
    resource = await service.create(actor, body)
    response.headers["Location"] = f"/api/v1/resources/{resource.id}"
    return resource


@router.get("/{resource_id}", response_model=ResourceOut, operation_id="getResource")
async def get_resource(
    resource_id: ResourceId, _: CurrentUser, service: ResourceServiceDep
) -> ResourceOut:
    return await service.get(resource_id)


@router.get(
    "/{resource_id}/availability",
    response_model=AvailabilityResponse,
    operation_id="getResourceAvailability",
)
async def get_availability(
    resource_id: ResourceId,
    date_: Annotated[date, Query(alias="date")],
    _: CurrentUser,
    service: BookingServiceDep,
) -> AvailabilityResponse:
    return await service.availability(resource_id, date_)
