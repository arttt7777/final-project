"""
Доменные исключения.

Здесь нет HTTP-кодов: сервисный слой сообщает, ЧТО пошло не так, а в какой
HTTP-ответ это превращается, решает один обработчик в app/routers/errors.py.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ErrorItem:
    """Деталь ошибки, привязанная к полю запроса."""

    field: str
    issue: str
    message: str


class DomainError(Exception):
    """Базовый класс всех ожидаемых ошибок бизнес-логики."""

    default_message = "Ошибка бизнес-логики"

    def __init__(self, message: str | None = None, details: list[ErrorItem] | None = None):
        self.message = message or self.default_message
        self.details = details or []
        super().__init__(self.message)


# --- Аутентификация и доступ ---


class AuthenticationError(DomainError):
    default_message = "Требуется аутентификация"


class InvalidCredentialsError(AuthenticationError):
    default_message = "Неверный логин или пароль"


class AccessDeniedError(DomainError):
    default_message = "Недостаточно прав для операции"


# --- Общие ---


class NotFoundError(DomainError):
    default_message = "Объект не найден"


class InvalidRequestError(DomainError):
    default_message = "Некорректный запрос"


class BusinessValidationError(DomainError):
    default_message = "Некорректные данные запроса"


# --- Брони ---


class BookingError(DomainError):
    default_message = "Ошибка бронирования"


class SlotTakenError(BookingError):
    default_message = "Это время уже занято"


class BookingLimitReachedError(BookingError):
    default_message = "Достигнут лимит активных броней"


class ResourceInactiveError(BookingError):
    default_message = "Переговорка неактивна"


class NonWorkingDayError(BookingError):
    default_message = "Бронировать можно только в рабочий день"


class IdempotencyMismatchError(BookingError):
    default_message = "Ключ идемпотентности уже использован с другим телом запроса"


class InvalidStateError(BookingError):
    default_message = "Операция недопустима в текущем статусе брони"


# --- Оборудование (расширение) ---


class EquipmentError(DomainError):
    default_message = "Ошибка работы с оборудованием"


class EquipmentNameTakenError(EquipmentError):
    default_message = "Оборудование с таким названием уже существует"


class EquipmentAlreadyAttachedError(EquipmentError):
    default_message = "Оборудование уже установлено в переговорке"


class EquipmentInUseError(EquipmentError):
    default_message = "Оборудование установлено в переговорках, удалить нельзя"

