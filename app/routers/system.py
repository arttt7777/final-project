"""Аутентификация и служебные эндпоинты."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import AuthServiceDep
from app.schemas import HealthResponse, TokenRequest, TokenResponse

router = APIRouter()


@router.post(
    "/auth/token", response_model=TokenResponse, tags=["auth"], operation_id="issueToken"
)
async def issue_token(body: TokenRequest, auth: AuthServiceDep) -> TokenResponse:
    token = await auth.issue_token(body.username, body.password)
    return TokenResponse(access_token=token)


@router.get(
    "/health", response_model=HealthResponse, tags=["system"], operation_id="healthCheck"
)
def health() -> HealthResponse:
    # Обычный def: внутри нет ни I/O, ни await — FastAPI выполнит его в пуле
    # потоков, и event loop он не блокирует. Подробнее — DECISIONS.md.
    return HealthResponse()
