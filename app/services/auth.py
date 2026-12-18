"""Аутентификация: выдача токена и определение текущего пользователя."""

from __future__ import annotations

import asyncio

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AuthenticationError, InvalidCredentialsError
from app.core.security import create_access_token, decode_access_token, verify_password
from app.models import User
from app.repositories import UserRepository

# Хеш случайного пароля: проверяем его, если логина нет, чтобы время ответа
# не выдавало, существует ли пользователь.
_DUMMY_HASH = "$2b$12$EwZCjjkVr4ps.7sI5ZI7N.JAmyT4/xbCfZm.u.CoaqO0Jjg9QH2pa"


class AuthService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.settings = settings
        self.users = UserRepository(session)

    async def issue_token(self, username: str, password: str) -> str:
        async with self.session.begin():
            user = await self.users.get_by_username(username)
        password_hash = user.password_hash if user else _DUMMY_HASH
        # bcrypt — это ~0.2 с CPU. В event loop его не запускаем, иначе
        # каждый логин замораживает все остальные запросы.
        ok = await asyncio.to_thread(verify_password, password, password_hash)
        if user is None or not ok:
            raise InvalidCredentialsError()
        return create_access_token(user.id, self.settings)

    async def user_from_token(self, token: str | None) -> User:
        if not token:
            raise AuthenticationError()
        user_id = decode_access_token(token, self.settings)
        if user_id is None:
            raise AuthenticationError("Токен недействителен или истёк")
        async with self.session.begin():
            user = await self.users.get(user_id)
        if user is None:
            raise AuthenticationError("Токен недействителен или истёк")
        return user
