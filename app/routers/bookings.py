"""HTTP-слой броней: разбор параметров и вызов сервиса. Без try/except."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Path, Query, Response, status

from app.api.deps import BookingServiceDep, CurrentUser
from app.models import BookingStatus
from app.schemas import BookingList, BookingOut, CreateBookingRequest
from app.services.bookings import BookingFilters

router = APIRouter(prefix="/bookings", tags=["bookings"])

BookingId = Annotated[int, Path(ge=1)]


@router.get("", response_model=BookingList, operation_id="listBookings")
async def list_bookings(
    actor: CurrentUser,
    service: BookingServiceDep,
    limit: Annotated[int, Query(ge=1)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    resource_id: Annotated[int | None, Query(ge=1)] = None,
    status_: Annotated[BookingStatus | None, Query(alias="status")] = None,
    starts_from: Annotated[datetime | None, Query(alias="from")] = None,
    starts_to: Annotated[datetime | None, Query(alias="to")] = None,
    sort: str = "starts_at",
) -> BookingList:
    filters = BookingFilters(
        resource_id=resource_id,
        status=status_,
        starts_from=starts_from,
        starts_to=starts_to,
        sort=sort,
    )
    return await service.list(actor, filters, limit=limit, offset=offset)


@router.post(
    "",
    response_model=BookingOut,
    status_code=status.HTTP_201_CREATED,
    operation_id="createBooking",
)
async def create_booking(
    body: CreateBookingRequest,
    actor: CurrentUser,
    service: BookingServiceDep,
    response: Response,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
) -> BookingOut:
    booking = await service.create(actor, body, str(idempotency_key))
    response.headers["Location"] = f"/api/v1/bookings/{booking.id}"
    return booking


@router.get("/{booking_id}", response_model=BookingOut, operation_id="getBooking")
async def get_booking(
    booking_id: BookingId, actor: CurrentUser, service: BookingServiceDep
) -> BookingOut:
    return await service.get(actor, booking_id)


@router.post(
    "/{booking_id}/confirm", response_model=BookingOut, operation_id="confirmBooking"
)
async def confirm_booking(
    booking_id: BookingId, actor: CurrentUser, service: BookingServiceDep
) -> BookingOut:
    return await service.confirm(actor, booking_id)


@router.post(
    "/{booking_id}/cancel", response_model=BookingOut, operation_id="cancelBooking"
)
async def cancel_booking(
    booking_id: BookingId, actor: CurrentUser, service: BookingServiceDep
) -> BookingOut:
    return await service.cancel(actor, booking_id)
