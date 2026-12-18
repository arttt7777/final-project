"""
Единственное место, где доменные исключения превращаются в HTTP-ответы.

Эндпоинты не содержат try/except: исключение из сервиса долетает сюда,
и таблица ERROR_MAP решает, какой статус и код отдать клиенту.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core import errors as e

logger = logging.getLogger(__name__)

# Порядок важен: ищем самый конкретный класс первым (по MRO исключения).
ERROR_MAP: dict[type[e.DomainError], tuple[int, str]] = {
    e.AuthenticationError: (401, "UNAUTHORIZED"),
    e.AccessDeniedError: (403, "FORBIDDEN"),
    e.NotFoundError: (404, "NOT_FOUND"),
    e.InvalidRequestError: (400, "INVALID_REQUEST"),
    e.BusinessValidationError: (422, "VALIDATION_ERROR"),
    e.NonWorkingDayError: (422, "NON_WORKING_DAY"),
    e.SlotTakenError: (409, "SLOT_TAKEN"),
    e.BookingLimitReachedError: (409, "BOOKING_LIMIT_REACHED"),
    e.ResourceInactiveError: (409, "RESOURCE_INACTIVE"),
    e.IdempotencyMismatchError: (409, "IDEMPOTENCY_MISMATCH"),
    e.InvalidStateError: (409, "INVALID_STATE"),
    e.EquipmentNameTakenError: (409, "EQUIPMENT_NAME_TAKEN"),
    e.EquipmentAlreadyAttachedError: (409, "EQUIPMENT_ALREADY_ATTACHED"),
    e.EquipmentInUseError: (409, "EQUIPMENT_IN_USE"),
}

_HTTP_CODES = {
    400: "INVALID_REQUEST",
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
}


def _request_id(request: Request) -> str:
    return getattr(request.state, "request_id", "") or "req_unknown"


def error_response(
    request: Request,
    status_code: int,
    code: str,
    message: str,
    details: list[dict[str, str]] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "code": code,
                "message": message,
                "details": details or [],
                "request_id": _request_id(request),
            }
        },
        headers=headers,
    )


def _lookup(exc: e.DomainError) -> tuple[int, str]:
    for cls in type(exc).__mro__:
        if cls in ERROR_MAP:
            return ERROR_MAP[cls]
    return 400, "INVALID_REQUEST"


def _loc_to_field(loc: tuple) -> str:
    """('body', 'items', 0, 'name') -> 'items[0].name'."""
    parts = [p for p in loc if p not in ("body", "query", "path", "header")]
    out = ""
    for part in parts:
        if isinstance(part, int):
            out += f"[{part}]"
        else:
            out += f".{part}" if out else str(part)
    return out


_ISSUE_BY_TYPE = {
    "missing": "required",
    "greater_than_equal": "minimum",
    "greater_than": "minimum",
    "less_than_equal": "maximum",
    "less_than": "maximum",
    "too_short": "minLength",
    "string_too_short": "minLength",
    "string_too_long": "maxLength",
    "enum": "enum",
    "literal_error": "enum",
}


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(e.DomainError)
    async def domain_error(request: Request, exc: e.DomainError) -> JSONResponse:
        status_code, code = _lookup(exc)
        headers = {"WWW-Authenticate": "Bearer"} if status_code == 401 else None
        details = [
            {"field": d.field, "issue": d.issue, "message": d.message}
            for d in exc.details
        ]
        return error_response(request, status_code, code, exc.message, details, headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        details = [
            {
                "field": _loc_to_field(tuple(err.get("loc", ()))),
                "issue": _ISSUE_BY_TYPE.get(err.get("type", ""), "format"),
                "message": err.get("msg", "Некорректное значение"),
            }
            for err in exc.errors()
        ]
        return error_response(
            request, 422, "VALIDATION_ERROR", "Некорректные данные запроса", details
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = _HTTP_CODES.get(exc.status_code, "INVALID_REQUEST")
        message = exc.detail if isinstance(exc.detail, str) else "Ошибка запроса"
        return error_response(request, exc.status_code, code, message)

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        # Подробности — только в лог. Клиент не видит ни stack trace, ни SQL.
        logger.exception("unhandled error, request_id=%s", _request_id(request))
        return error_response(request, 500, "INTERNAL_ERROR", "Внутренняя ошибка сервиса")
