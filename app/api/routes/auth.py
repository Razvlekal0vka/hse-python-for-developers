"""/auth — регистрация, вход, обновление токена, выход, смена пароля."""

from fastapi import APIRouter, Response, status

from app.api.deps import CurrentUser, RedisDep, SessionDep
from app.schemas.auth import (
    ChangePasswordIn,
    LoginIn,
    RefreshIn,
    RegisterIn,
    TokenPair,
    UserOut,
)
from app.services import auth as auth_service

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def register(data: RegisterIn, session: SessionDep):
    """Регистрация нового покупателя."""
    return await auth_service.register(session, data)


@router.post("/login", response_model=TokenPair)
async def login(data: LoginIn, session: SessionDep, redis: RedisDep):
    """Вход по логину и паролю: выдаёт access- и refresh-токены."""
    return await auth_service.login(session, redis, data)


@router.post("/refresh", response_model=TokenPair)
async def refresh(data: RefreshIn, session: SessionDep, redis: RedisDep):
    """Обновление токенов (старый refresh-токен становится недействительным)."""
    return await auth_service.refresh(session, redis, data.refresh_token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(data: RefreshIn, redis: RedisDep):
    """Выход: отзыв refresh-токена."""
    await auth_service.logout(redis, data.refresh_token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    data: ChangePasswordIn, user: CurrentUser, session: SessionDep, redis: RedisDep
):
    """Смена пароля; все refresh-токены пользователя отзываются."""
    await auth_service.change_password(session, redis, user, data)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
