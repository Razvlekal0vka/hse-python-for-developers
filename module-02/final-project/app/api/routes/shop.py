"""Главная страница, корзина, избранное, заказы и акции."""

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import AdminUser, CurrentUser, RedisDep, SessionDep
from app.models import OrderStatus
from app.schemas.common import Page, PageParams
from app.schemas.shop import (
    CartItemIn,
    CartOut,
    CartQuantityIn,
    HomeOut,
    OrderCreate,
    OrderOut,
    OrderStatusIn,
    PromotionCreate,
    PromotionOut,
    PromotionUpdate,
    WishlistIn,
    WishlistItemOut,
)
from app.services import shop

router = APIRouter()
NO_CONTENT = status.HTTP_204_NO_CONTENT


@router.get("/home", response_model=HomeOut, tags=["home"])
async def home(session: SessionDep):
    """Главная страница: действующие акции, топ по рейтингу, новинки."""
    return await shop.home(session)


# ---------- Корзина ----------

cart = APIRouter(prefix="/cart", tags=["cart"])


@cart.get("", response_model=CartOut)
async def get_cart(
    user: CurrentUser,
    session: SessionDep,
    params: PageParams = Depends(),
    category_id: int | None = Query(None, gt=0),
):
    """Корзина с итоговой стоимостью (с учётом скидок)."""
    return await shop.get_cart(session, user, params, category_id)


@cart.post("/items", response_model=CartOut, status_code=status.HTTP_201_CREATED)
async def add_item(data: CartItemIn, user: CurrentUser, session: SessionDep):
    await shop.add_to_cart(session, user, data)
    return await shop.get_cart(session, user, PageParams(page=1, size=100))


@cart.patch("/items/{product_id}", response_model=CartOut)
async def set_quantity(
    product_id: int, data: CartQuantityIn, user: CurrentUser, session: SessionDep
):
    await shop.set_cart_quantity(session, user, product_id, data.quantity)
    return await shop.get_cart(session, user, PageParams(page=1, size=100))


@cart.delete("/items/{product_id}", status_code=NO_CONTENT)
async def remove_item(product_id: int, user: CurrentUser, session: SessionDep):
    await shop.remove_from_cart(session, user, product_id)
    return Response(status_code=NO_CONTENT)


@cart.delete("", status_code=NO_CONTENT)
async def clear(user: CurrentUser, session: SessionDep):
    await shop.clear_cart(session, user)
    return Response(status_code=NO_CONTENT)


# ---------- Избранное ----------

wishlist = APIRouter(prefix="/wishlist", tags=["wishlist"])


@wishlist.get("", response_model=Page[WishlistItemOut])
async def get_wishlist(user: CurrentUser, session: SessionDep, params: PageParams = Depends()):
    return await shop.list_wishlist(session, user, params)


@wishlist.post("", status_code=status.HTTP_201_CREATED)
async def add_wishlist(data: WishlistIn, user: CurrentUser, session: SessionDep):
    await shop.add_to_wishlist(session, user, data.product_id)
    return {"product_id": data.product_id}


@wishlist.delete("/{product_id}", status_code=NO_CONTENT)
async def remove_wishlist(product_id: int, user: CurrentUser, session: SessionDep):
    await shop.remove_from_wishlist(session, user, product_id)
    return Response(status_code=NO_CONTENT)


@wishlist.post("/{product_id}/to-cart", status_code=NO_CONTENT)
async def wishlist_to_cart(product_id: int, user: CurrentUser, session: SessionDep):
    """Перенос товара из избранного в корзину."""
    await shop.move_wishlist_to_cart(session, user, product_id)
    return Response(status_code=NO_CONTENT)


# ---------- Заказы ----------

orders = APIRouter(prefix="/orders", tags=["orders"])


@orders.post("", response_model=OrderOut, status_code=status.HTTP_201_CREATED)
async def create_order(data: OrderCreate, user: CurrentUser, session: SessionDep, redis: RedisDep):
    """Оформление заказа из содержимого корзины."""
    return await shop.create_order(session, redis, user, data)


@orders.get("", response_model=Page[OrderOut])
async def list_orders(
    user: CurrentUser,
    session: SessionDep,
    params: PageParams = Depends(),
    status_filter: OrderStatus | None = Query(None, alias="status"),
    user_id: int | None = Query(None, gt=0, description="Только для администратора"),
):
    return await shop.list_orders(session, user, params, status_filter, user_id)


@orders.get("/{order_id}", response_model=OrderOut)
async def get_order(order_id: int, user: CurrentUser, session: SessionDep):
    return shop.order_out(await shop.get_order(session, user, order_id))


@orders.post("/{order_id}/cancel", response_model=OrderOut)
async def cancel_order(order_id: int, user: CurrentUser, session: SessionDep, redis: RedisDep):
    return await shop.cancel_order(session, redis, user, order_id)


@orders.patch("/{order_id}/status", response_model=OrderOut)
async def change_status(
    order_id: int, data: OrderStatusIn, admin: AdminUser, session: SessionDep, redis: RedisDep
):
    """Смена статуса заказа администратором (new → paid → shipped → delivered)."""
    return await shop.change_order_status(session, redis, admin, order_id, data.status)


# ---------- Акции ----------

promotions = APIRouter(prefix="/promotions", tags=["promotions"])


@promotions.get("", response_model=Page[PromotionOut])
async def list_active(session: SessionDep, params: PageParams = Depends()):
    """Действующие акции."""
    return await shop.list_promotions(session, params, active_only=True)


@promotions.get("/all", response_model=Page[PromotionOut])
async def list_all(_: AdminUser, session: SessionDep, params: PageParams = Depends()):
    """Все акции, включая будущие и завершённые (администратор)."""
    return await shop.list_promotions(session, params, active_only=False)


@promotions.get("/{promotion_id}", response_model=PromotionOut)
async def get_promotion(promotion_id: int, session: SessionDep):
    return shop.promotion_out(await shop.get_promotion(session, promotion_id))


@promotions.post("", response_model=PromotionOut, status_code=status.HTTP_201_CREATED)
async def create_promotion(
    data: PromotionCreate, _: AdminUser, session: SessionDep, redis: RedisDep
):
    return await shop.create_promotion(session, redis, data)


@promotions.patch("/{promotion_id}", response_model=PromotionOut)
async def update_promotion(
    promotion_id: int, data: PromotionUpdate, _: AdminUser, session: SessionDep
):
    fields = data.model_dump(exclude_unset=True, exclude_none=True)
    return await shop.update_promotion(session, promotion_id, fields)


@promotions.delete("/{promotion_id}", status_code=NO_CONTENT)
async def delete_promotion(promotion_id: int, _: AdminUser, session: SessionDep):
    await shop.delete_promotion(session, promotion_id)
    return Response(status_code=NO_CONTENT)


router.include_router(cart)
router.include_router(wishlist)
router.include_router(orders)
router.include_router(promotions)
