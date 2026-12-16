"""Корзина, избранное, заказы, акции, история просмотров и рекомендации."""

from collections import Counter

from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redis import publish_event
from app.models import (
    CartItem,
    Order,
    OrderItem,
    OrderStatus,
    Product,
    ProductView,
    Promotion,
    User,
    UserRole,
    WishlistItem,
)
from app.schemas.catalog import ProductOut, ProductSort
from app.schemas.common import Page, PageParams
from app.schemas.shop import (
    CartItemIn,
    CartItemOut,
    CartOut,
    HomeOut,
    OrderCreate,
    OrderItemOut,
    OrderOut,
    PromotionCreate,
    PromotionOut,
    ViewOut,
    WishlistItemOut,
)
from app.services import pricing
from app.services.catalog import get_product_entity, list_products
from app.services.errors import BadRequest, Conflict, NotFound

# ---------- Корзина ----------


async def get_cart(
    session: AsyncSession,
    user: User,
    params: PageParams,
    category_id: int | None = None,
) -> CartOut:
    """Страница корзины (с фильтром по категории) и итоги по всей корзине."""
    all_items = (
        await session.scalars(
            select(CartItem)
            .where(CartItem.user_id == user.id)
            .order_by(CartItem.added_at.desc(), CartItem.id.desc())
        )
    ).all()
    products = await pricing.load_products(session, [i.product_id for i in all_items])
    lines = [
        CartItemOut(
            product=products[item.product_id],
            quantity=item.quantity,
            line_total=round(products[item.product_id].final_price * item.quantity, 2),
            added_at=item.added_at,
        )
        for item in all_items
    ]
    filtered = [
        line for line in lines if category_id is None or line.product.category.id == category_id
    ]
    page_items = filtered[params.offset : params.offset + params.size]
    return CartOut(
        items=Page.build(page_items, len(filtered), params),
        total_quantity=sum(line.quantity for line in lines),
        total_price=round(sum(line.product.price * line.quantity for line in lines), 2),
        total_discounted=round(sum(line.line_total for line in lines), 2),
    )


async def _cart_item(session: AsyncSession, user: User, product_id: int) -> CartItem | None:
    return await session.scalar(
        select(CartItem).where(CartItem.user_id == user.id, CartItem.product_id == product_id)
    )


async def add_to_cart(session: AsyncSession, user: User, data: CartItemIn) -> None:
    """Добавляет товар; если он уже в корзине — увеличивает количество."""
    product = await get_product_entity(session, data.product_id)
    item = await _cart_item(session, user, data.product_id)
    quantity = data.quantity + (item.quantity if item else 0)
    if quantity > product.stock:
        raise Conflict(f"На складе только {product.stock} шт.")
    if item is None:
        session.add(CartItem(user_id=user.id, product_id=product.id, quantity=quantity))
    else:
        item.quantity = quantity
    await session.commit()


async def set_cart_quantity(
    session: AsyncSession, user: User, product_id: int, quantity: int
) -> None:
    item = await _cart_item(session, user, product_id)
    if item is None:
        raise NotFound("Товара нет в корзине")
    if quantity > item.product.stock:
        raise Conflict(f"На складе только {item.product.stock} шт.")
    item.quantity = quantity
    await session.commit()


async def remove_from_cart(session: AsyncSession, user: User, product_id: int) -> None:
    item = await _cart_item(session, user, product_id)
    if item is None:
        raise NotFound("Товара нет в корзине")
    await session.delete(item)
    await session.commit()


async def clear_cart(session: AsyncSession, user: User) -> None:
    for item in await session.scalars(select(CartItem).where(CartItem.user_id == user.id)):
        await session.delete(item)
    await session.commit()


# ---------- Избранное ----------


async def list_wishlist(
    session: AsyncSession, user: User, params: PageParams
) -> Page[WishlistItemOut]:
    stmt = select(WishlistItem).where(WishlistItem.user_id == user.id)
    total = await session.scalar(select(func.count()).select_from(stmt.subquery()))
    items = (
        await session.scalars(
            stmt.order_by(WishlistItem.added_at.desc(), WishlistItem.id.desc())
            .offset(params.offset)
            .limit(params.size)
        )
    ).all()
    products = await pricing.load_products(session, [i.product_id for i in items])
    return Page.build(
        [WishlistItemOut(product=products[i.product_id], added_at=i.added_at) for i in items],
        total,
        params,
    )


async def add_to_wishlist(session: AsyncSession, user: User, product_id: int) -> None:
    await get_product_entity(session, product_id)
    session.add(WishlistItem(user_id=user.id, product_id=product_id))
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise Conflict("Товар уже в избранном") from exc


async def remove_from_wishlist(session: AsyncSession, user: User, product_id: int) -> None:
    item = await session.scalar(
        select(WishlistItem).where(
            WishlistItem.user_id == user.id, WishlistItem.product_id == product_id
        )
    )
    if item is None:
        raise NotFound("Товара нет в избранном")
    await session.delete(item)
    await session.commit()


async def move_wishlist_to_cart(session: AsyncSession, user: User, product_id: int) -> None:
    """Доп. функция: перенести товар из избранного в корзину."""
    await add_to_cart(session, user, CartItemIn(product_id=product_id, quantity=1))
    await remove_from_wishlist(session, user, product_id)


# ---------- Заказы ----------

# Разрешённые переходы статусов (для администратора)
TRANSITIONS = {
    OrderStatus.NEW: {OrderStatus.PAID, OrderStatus.CANCELLED},
    OrderStatus.PAID: {OrderStatus.SHIPPED, OrderStatus.CANCELLED},
    OrderStatus.SHIPPED: {OrderStatus.DELIVERED},
    OrderStatus.DELIVERED: set(),
    OrderStatus.CANCELLED: set(),
}


def order_out(order: Order) -> OrderOut:
    items = [
        OrderItemOut(
            product_id=item.product_id,
            product_name=item.product.name,
            quantity=item.quantity,
            unit_price=float(item.unit_price),
            line_total=float(item.unit_price * item.quantity),
        )
        for item in order.items
    ]
    return OrderOut(
        id=order.id,
        user_id=order.user_id,
        status=order.status,
        recipient_name=order.recipient_name,
        phone=order.phone,
        address=order.address,
        comment=order.comment,
        items=items,
        total=round(sum(i.line_total for i in items), 2),
        created_at=order.created_at,
        updated_at=order.updated_at,
    )


async def create_order(
    session: AsyncSession, redis: Redis, user: User, data: OrderCreate
) -> OrderOut:
    """Оформление заказа из корзины: проверка остатков, фиксация цен со
    скидкой, списание со склада, очистка корзины — в одной транзакции."""
    cart = (await session.scalars(select(CartItem).where(CartItem.user_id == user.id))).all()
    if not cart:
        raise BadRequest("Корзина пуста")

    ids = [item.product_id for item in cart]
    # Блокируем строки товаров на время оформления (PostgreSQL: SELECT ... FOR UPDATE OF products).
    # of=Product обязателен: категория подгружается через LEFT JOIN, а PostgreSQL
    # не разрешает FOR UPDATE для «необязательной» стороны внешнего соединения.
    stmt = select(Product).where(Product.id.in_(ids)).with_for_update(of=Product)
    products = {p.id: p for p in await session.scalars(stmt)}
    discounts = await pricing.get_discounts(session, ids)

    order = Order(user_id=user.id, **data.model_dump())
    for item in cart:
        product = products[item.product_id]
        if not product.is_active:
            raise Conflict(f"Товар «{product.name}» больше не продаётся")
        if item.quantity > product.stock:
            raise Conflict(f"Товара «{product.name}» на складе только {product.stock} шт.")
        product.stock -= item.quantity
        order.items.append(
            OrderItem(
                product_id=product.id,
                quantity=item.quantity,
                unit_price=pricing.apply_discount(product.price, discounts[product.id]),
            )
        )
        await session.delete(item)
    session.add(order)
    await session.commit()
    await session.refresh(order, ["items"])

    result = order_out(order)
    await publish_event(
        redis, "order.created", {"order_id": order.id, "user_id": user.id, "total": result.total}
    )
    return result


async def get_order(session: AsyncSession, user: User, order_id: int) -> Order:
    order = await session.get(Order, order_id)
    if order is None or (order.user_id != user.id and user.role != UserRole.ADMIN):
        raise NotFound("Заказ не найден")
    return order


async def list_orders(
    session: AsyncSession,
    user: User,
    params: PageParams,
    status: OrderStatus | None = None,
    user_id: int | None = None,
) -> Page[OrderOut]:
    """Пользователь видит свои заказы, администратор — все (с фильтром user_id)."""
    stmt = select(Order)
    if user.role != UserRole.ADMIN:
        stmt = stmt.where(Order.user_id == user.id)
    elif user_id is not None:
        stmt = stmt.where(Order.user_id == user_id)
    if status is not None:
        stmt = stmt.where(Order.status == status)
    total = await session.scalar(select(func.count()).select_from(stmt.subquery()))
    orders = (
        await session.scalars(
            stmt.order_by(Order.id.desc()).offset(params.offset).limit(params.size)
        )
    ).all()
    return Page.build([order_out(o) for o in orders], total, params)


async def _restock(session: AsyncSession, order: Order) -> None:
    for item in order.items:
        product = await session.get(Product, item.product_id)
        product.stock += item.quantity


async def cancel_order(session: AsyncSession, redis: Redis, user: User, order_id: int) -> OrderOut:
    """Покупатель может отменить заказ, пока он не оплачен; товар возвращается на склад."""
    order = await get_order(session, user, order_id)
    if order.status != OrderStatus.NEW:
        raise Conflict("Отменить можно только новый (неоплаченный) заказ")
    order.status = OrderStatus.CANCELLED
    await _restock(session, order)
    await session.commit()
    await publish_event(redis, "order.cancelled", {"order_id": order.id})
    return order_out(order)


async def change_order_status(
    session: AsyncSession, redis: Redis, admin: User, order_id: int, status: OrderStatus
) -> OrderOut:
    order = await get_order(session, admin, order_id)
    if status not in TRANSITIONS[order.status]:
        raise Conflict(f"Нельзя перевести заказ из «{order.status.value}» в «{status.value}»")
    if status == OrderStatus.CANCELLED:
        await _restock(session, order)
    order.status = status
    await session.commit()
    await publish_event(
        redis, "order.status_changed", {"order_id": order.id, "status": status.value}
    )
    return order_out(order)


# ---------- Акции ----------


def promotion_out(promo: Promotion) -> PromotionOut:
    now = pricing.utcnow()
    return PromotionOut(
        id=promo.id,
        title=promo.title,
        description=promo.description,
        discount_percent=promo.discount_percent,
        starts_at=promo.starts_at,
        ends_at=promo.ends_at,
        product_ids=sorted(p.id for p in promo.products),
        is_active=promo.starts_at <= now < promo.ends_at,
    )


async def list_promotions(
    session: AsyncSession, params: PageParams, active_only: bool = True
) -> Page[PromotionOut]:
    stmt = select(Promotion)
    if active_only:
        stmt = stmt.where(pricing.active_promotions_filter())
    total = await session.scalar(select(func.count()).select_from(stmt.subquery()))
    promos = (
        await session.scalars(
            stmt.order_by(Promotion.ends_at.asc(), Promotion.id)
            .offset(params.offset)
            .limit(params.size)
        )
    ).all()
    return Page.build([promotion_out(p) for p in promos], total, params)


async def get_promotion(session: AsyncSession, promotion_id: int) -> Promotion:
    promo = await session.get(Promotion, promotion_id)
    if promo is None:
        raise NotFound("Акция не найдена")
    return promo


async def _products_by_ids(session: AsyncSession, ids: list[int]) -> list[Product]:
    products = (await session.scalars(select(Product).where(Product.id.in_(ids)))).all()
    missing = set(ids) - {p.id for p in products}
    if missing:
        raise NotFound(f"Товары не найдены: {sorted(missing)}")
    return list(products)


async def create_promotion(
    session: AsyncSession, redis: Redis, data: PromotionCreate
) -> PromotionOut:
    promo = Promotion(**data.model_dump(exclude={"product_ids"}))
    promo.products = await _products_by_ids(session, data.product_ids)
    session.add(promo)
    await session.commit()
    await publish_event(redis, "promotion.created", {"promotion_id": promo.id})
    return promotion_out(promo)


async def update_promotion(session: AsyncSession, promotion_id: int, fields: dict) -> PromotionOut:
    if not fields:
        raise BadRequest("Нет полей для обновления")
    promo = await get_promotion(session, promotion_id)
    if "product_ids" in fields:
        promo.products = await _products_by_ids(session, fields.pop("product_ids") or [])
    for name, value in fields.items():
        setattr(promo, name, value)
    if promo.ends_at <= promo.starts_at:
        raise BadRequest("Дата окончания должна быть позже даты начала")
    await session.commit()
    return promotion_out(promo)


async def delete_promotion(session: AsyncSession, promotion_id: int) -> None:
    promo = await get_promotion(session, promotion_id)
    await session.delete(promo)
    await session.commit()


# ---------- История просмотров и рекомендации ----------


async def list_history(session: AsyncSession, user: User, params: PageParams) -> Page[ViewOut]:
    stmt = select(ProductView).where(ProductView.user_id == user.id)
    total = await session.scalar(select(func.count()).select_from(stmt.subquery()))
    views = (
        await session.scalars(
            stmt.order_by(ProductView.viewed_at.desc(), ProductView.id.desc())
            .offset(params.offset)
            .limit(params.size)
        )
    ).all()
    products = await pricing.load_products(session, [v.product_id for v in views])
    return Page.build(
        [ViewOut(product=products[v.product_id], viewed_at=v.viewed_at) for v in views],
        total,
        params,
    )


async def clear_history(session: AsyncSession, user: User) -> None:
    for view in await session.scalars(select(ProductView).where(ProductView.user_id == user.id)):
        await session.delete(view)
    await session.commit()


async def recommendations(session: AsyncSession, user: User, limit: int = 10) -> list[ProductOut]:
    """Рекомендации на основе истории просмотров.

    1. Считаем, какие категории пользователь просматривал чаще всего
       (недавние просмотры весят больше).
    2. Предлагаем товары из этих категорий, которые он ещё не смотрел,
       в порядке: вес категории -> рейтинг -> число отзывов.
    3. Если истории нет или кандидатов мало — добираем самыми популярными.
    """
    views = (
        await session.scalars(
            select(ProductView)
            .where(ProductView.user_id == user.id)
            .order_by(ProductView.viewed_at.desc(), ProductView.id.desc())
            .limit(100)
        )
    ).all()
    seen = {v.product_id for v in views}
    weights: Counter[int] = Counter()
    for position, view in enumerate(views):
        weights[view.product.category_id] += 1 / (1 + position / 10)

    stmt, ratings = pricing.products_with_rating()
    base = stmt.where(Product.is_active.is_(True), Product.stock > 0)
    if seen:
        base = base.where(Product.id.not_in(seen))
    popularity = (
        func.coalesce(ratings.c.rating, 0).desc(),
        func.coalesce(ratings.c.reviews_count, 0).desc(),
        Product.id.desc(),
    )

    rows = []
    if weights:
        candidates = (
            await session.execute(
                base.where(Product.category_id.in_(weights)).order_by(*popularity)
            )
        ).all()
        rows = sorted(candidates, key=lambda r: -weights[r[0].category_id])[:limit]
    if len(rows) < limit:
        chosen = [r[0].id for r in rows] or [0]
        rows += (
            await session.execute(
                base.where(Product.id.not_in(chosen)).order_by(*popularity).limit(limit - len(rows))
            )
        ).all()
    return await pricing.build_products(session, rows)


# ---------- Главная страница ----------


async def home(session: AsyncSession) -> HomeOut:
    """Действующие акции, лучшие по рейтингу товары и новинки."""
    params = PageParams(page=1, size=6)
    promotions = await list_promotions(session, PageParams(page=1, size=10))
    top = await list_products(session, params, sort=ProductSort.RATING, min_rating=0.01)
    new = await list_products(session, params, sort=ProductSort.NEWEST)
    return HomeOut(promotions=promotions.items, top_rated=top.items, new_arrivals=new.items)
