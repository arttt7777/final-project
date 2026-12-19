"""
Pydantic-схемы. Запрос и ответ — всегда разные классы.

В схемах создания нет id, user_id, status: клиент не может их передать.
Лишние поля в теле игнорируются (поведение Pydantic по умолчанию).
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- Auth ---


class TokenRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"


# --- Общее ---


class Pagination(BaseModel):
    total: int
    limit: int
    offset: int
    has_more: bool

    @classmethod
    def build(cls, *, total: int, limit: int, offset: int) -> Pagination:
        return cls(total=total, limit=limit, offset=offset, has_more=offset + limit < total)


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"


# --- Переговорки ---


class CreateResourceRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    capacity: int = Field(ge=1, le=500)
    is_active: bool = True


class ResourceOut(ORMModel):
    id: int
    name: str
    capacity: int
    is_active: bool
    created_at: datetime


class ResourceList(BaseModel):
    data: list[ResourceOut]
    pagination: Pagination


class AvailabilitySlot(BaseModel):
    starts_at: datetime
    ends_at: datetime


class AvailabilityResponse(BaseModel):
    resource_id: int
    date: date
    slots: list[AvailabilitySlot]


# --- Брони ---


class CreateBookingRequest(BaseModel):
    resource_id: int = Field(ge=1)
    starts_at: datetime
    ends_at: datetime
    comment: str | None = Field(default=None, max_length=500)


class BookingOut(ORMModel):
    id: int
    resource_id: int
    user_id: int
    starts_at: datetime
    ends_at: datetime
    status: Literal["pending", "confirmed", "cancelled"]
    comment: str | None
    created_at: datetime
    calendar_data_stale: bool = False


class BookingList(BaseModel):
    data: list[BookingOut]
    pagination: Pagination


# --- Отчёты по загрузке (расширение) ---


class UtilizationPeriodRequest(BaseModel):
    date_from: date
    date_to: date


class UtilizationRow(ORMModel):
    resource_id: int
    resource_name: str
    bookings_count: int
    booked_hours: float


class UtilizationPreview(BaseModel):
    date_from: date
    date_to: date
    total_hours: float
    rows: list[UtilizationRow]


class UtilizationReportSummary(BaseModel):
    id: int
    date_from: date
    date_to: date
    status: Literal["draft", "approved"]
    created_by: int
    created_at: datetime
    approved_at: datetime | None
    total_hours: float


class UtilizationReportOut(UtilizationReportSummary):
    rows: list[UtilizationRow]


class UtilizationReportList(BaseModel):
    data: list[UtilizationReportSummary]
    pagination: Pagination
