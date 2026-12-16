"""Зависимости FastAPI: сессия БД, Redis, текущий пользователь, права."""

from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import security
from app.core.redis import get_redis
from app.db.session import get_session
from app.models import User, UserRole
from app.services.errors import Forbidden, Unauthorized

SessionDep = Annotated[AsyncSession, Depends(get_session)]
RedisDep = Annotated[Redis, Depends(get_redis)]

bearer = HTTPBearer(auto_error=False)


async def _user_from_token(session: AsyncSession, token: str) -> User:
    try:
        payload = security.decode_token(token, security.ACCESS)
    except security.TokenError as exc:
        raise Unauthorized("Токен недействителен или истёк") from exc
    user = await session.get(User, int(payload["sub"]))
    if user is None:
        raise Unauthorized("Пользователь не найден")
    return user


async def get_current_user(
    session: SessionDep,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> User:
    if credentials is None:
        raise Unauthorized("Требуется авторизация")
    return await _user_from_token(session, credentials.credentials)


async def get_optional_user(
    session: SessionDep,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> User | None:
    """Для публичных эндпоинтов, где авторизация необязательна."""
    if credentials is None:
        return None
    return await _user_from_token(session, credentials.credentials)


async def require_admin(user: User = Depends(get_current_user)) -> User:
    if user.role != UserRole.ADMIN:
        raise Forbidden("Требуются права администратора")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]
OptionalUser = Annotated[User | None, Depends(get_optional_user)]
AdminUser = Annotated[User, Depends(require_admin)]
