"""Регистрация, вход, обновление токенов, выход и смена пароля.

Refresh-токены хранятся в Redis как ключи refresh:<user_id>:<jti> с TTL,
равным сроку жизни токена (Redis сам удаляет их по таймеру). Это позволяет
отзывать токены: при выходе, ротации и смене пароля.
"""

from redis.asyncio import Redis
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import security
from app.core.config import settings
from app.models import User, UserRole
from app.schemas.auth import ChangePasswordIn, LoginIn, RegisterIn, TokenPair
from app.services.errors import Conflict, TooManyRequests, Unauthorized

REFRESH_TTL_SECONDS = settings.refresh_token_ttl_days * 24 * 3600


def _refresh_key(user_id: int, jti: str) -> str:
    return f"refresh:{user_id}:{jti}"


async def issue_tokens(redis: Redis, user: User) -> TokenPair:
    access = security.create_access_token(user.id, user.role.value)
    refresh, jti = security.create_refresh_token(user.id)
    await redis.set(_refresh_key(user.id, jti), "1", ex=REFRESH_TTL_SECONDS)
    return TokenPair(access_token=access, refresh_token=refresh)


async def register(session: AsyncSession, data: RegisterIn, role: UserRole = UserRole.USER) -> User:
    exists = await session.scalar(
        select(User.id).where(or_(User.login == data.login, User.email == data.email))
    )
    if exists:
        raise Conflict("Пользователь с таким логином или email уже существует")
    user = User(
        first_name=data.first_name,
        last_name=data.last_name,
        login=data.login,
        email=data.email,
        password_hash=security.hash_password(data.password),
        role=role,
    )
    session.add(user)
    await session.commit()
    return user


async def login(session: AsyncSession, redis: Redis, data: LoginIn) -> TokenPair:
    # Защита от перебора: после N неудач логин блокируется на время (таймер Redis)
    fail_key = f"login_fail:{data.login}"
    attempts = int(await redis.get(fail_key) or 0)
    if attempts >= settings.login_max_attempts:
        raise TooManyRequests("Слишком много попыток входа, попробуйте позже")

    user = await session.scalar(select(User).where(User.login == data.login))
    if user is None or not security.verify_password(data.password, user.password_hash):
        await redis.incr(fail_key)
        await redis.expire(fail_key, settings.login_block_seconds)
        raise Unauthorized("Неверный логин или пароль")

    await redis.delete(fail_key)
    return await issue_tokens(redis, user)


async def refresh(session: AsyncSession, redis: Redis, token: str) -> TokenPair:
    """Ротация: старый refresh-токен удаляется, выдаётся новая пара."""
    try:
        payload = security.decode_token(token, security.REFRESH)
    except security.TokenError as exc:
        raise Unauthorized("Refresh-токен недействителен") from exc
    user_id, jti = int(payload["sub"]), payload["jti"]
    if not await redis.delete(_refresh_key(user_id, jti)):
        raise Unauthorized("Refresh-токен отозван или уже использован")
    user = await session.get(User, user_id)
    if user is None:
        raise Unauthorized("Пользователь не найден")
    return await issue_tokens(redis, user)


async def logout(redis: Redis, token: str) -> None:
    try:
        payload = security.decode_token(token, security.REFRESH)
    except security.TokenError as exc:
        raise Unauthorized("Refresh-токен недействителен") from exc
    await redis.delete(_refresh_key(int(payload["sub"]), payload["jti"]))


async def revoke_all_refresh_tokens(redis: Redis, user_id: int) -> None:
    async for key in redis.scan_iter(match=f"refresh:{user_id}:*"):
        await redis.delete(key)


async def change_password(
    session: AsyncSession, redis: Redis, user: User, data: ChangePasswordIn
) -> None:
    if not security.verify_password(data.old_password, user.password_hash):
        raise Unauthorized("Неверный текущий пароль")
    user.password_hash = security.hash_password(data.new_password)
    await session.commit()
    # Все сессии на других устройствах завершаются
    await revoke_all_refresh_tokens(redis, user.id)
