"""/users — личный кабинет, история просмотров, рекомендации, управление ролями."""

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import AdminUser, CurrentUser, SessionDep
from app.models import User, UserRole
from app.schemas.auth import RoleUpdate, UserOut, UserUpdate
from app.schemas.catalog import ProductOut
from app.schemas.common import Page, PageParams
from app.schemas.shop import ViewOut
from app.services import shop
from app.services.errors import BadRequest, Conflict, NotFound

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me", response_model=UserOut)
async def me(user: CurrentUser):
    """Профиль текущего пользователя."""
    return user


@router.patch("/me", response_model=UserOut)
async def update_me(data: UserUpdate, user: CurrentUser, session: SessionDep):
    """Изменение имени, фамилии и email."""
    fields = data.model_dump(exclude_unset=True, exclude_none=True)
    if not fields:
        raise BadRequest("Нет полей для обновления")
    for name, value in fields.items():
        setattr(user, name, value)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise Conflict("Email уже занят") from exc
    return user


@router.get("/me/history", response_model=Page[ViewOut])
async def history(user: CurrentUser, session: SessionDep, params: PageParams = Depends()):
    """История просмотров товаров (новые сверху)."""
    return await shop.list_history(session, user, params)


@router.delete("/me/history", status_code=status.HTTP_204_NO_CONTENT)
async def clear_history(user: CurrentUser, session: SessionDep):
    await shop.clear_history(session, user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me/recommendations", response_model=list[ProductOut])
async def recommendations(
    user: CurrentUser, session: SessionDep, limit: int = Query(10, ge=1, le=50)
):
    """Персональные рекомендации на основе истории просмотров."""
    return await shop.recommendations(session, user, limit)


@router.get("", response_model=Page[UserOut])
async def list_users(
    _: AdminUser,
    session: SessionDep,
    params: PageParams = Depends(),
    role: UserRole | None = None,
):
    """Список пользователей (только администратор)."""
    stmt = select(User)
    if role is not None:
        stmt = stmt.where(User.role == role)
    total = await session.scalar(select(func.count()).select_from(stmt.subquery()))
    users = (
        await session.scalars(stmt.order_by(User.id).offset(params.offset).limit(params.size))
    ).all()
    return Page.build([UserOut.model_validate(u) for u in users], total, params)


@router.patch("/{user_id}/role", response_model=UserOut)
async def change_role(user_id: int, data: RoleUpdate, admin: AdminUser, session: SessionDep):
    """Назначение или снятие прав администратора."""
    if user_id == admin.id:
        raise BadRequest("Нельзя изменить собственную роль")
    user = await session.get(User, user_id)
    if user is None:
        raise NotFound("Пользователь не найден")
    user.role = data.role
    await session.commit()
    return user
