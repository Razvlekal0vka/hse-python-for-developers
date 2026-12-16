"""Каталог: категории, товары (фильтры, сортировка, пагинация) и отзывы.

Все запросы строятся через SQLAlchemy: значения передаются как параметры,
поэтому SQL-инъекции невозможны (в том числе в поиске по названию).
"""

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CartItem, Category, Product, ProductView, Review, User
from app.models import UserRole, WishlistItem
from app.schemas.catalog import (
    CategoryIn,
    ProductCreate,
    ProductDetail,
    ProductOut,
    ProductSort,
    ReviewIn,
    ReviewOut,
    ReviewUpdate,
)
from app.schemas.common import Page, PageParams
from app.services import pricing
from app.services.errors import BadRequest, Conflict, Forbidden, NotFound

# ---------- Категории ----------


async def list_categories(session: AsyncSession) -> list[Category]:
    return list((await session.scalars(select(Category).order_by(Category.name))).all())


async def get_category(session: AsyncSession, category_id: int) -> Category:
    category = await session.get(Category, category_id)
    if category is None:
        raise NotFound("Категория не найдена")
    return category


async def save_category(
    session: AsyncSession, data: CategoryIn, category: Category | None = None
) -> Category:
    """Создание (category=None) или переименование категории."""
    if category is None:
        category = Category()
        session.add(category)
    category.name = data.name
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise Conflict("Категория с таким названием уже существует") from exc
    return category


async def delete_category(session: AsyncSession, category_id: int) -> None:
    category = await get_category(session, category_id)
    has_products = await session.scalar(
        select(func.count(Product.id)).where(Product.category_id == category_id)
    )
    if has_products:
        raise Conflict("В категории есть товары — сначала перенесите их")
    await session.delete(category)
    await session.commit()


# ---------- Товары ----------

SORTING = {
    ProductSort.NEWEST: Product.id.desc(),
    ProductSort.PRICE_ASC: Product.price.asc(),
    ProductSort.PRICE_DESC: Product.price.desc(),
    ProductSort.NAME: Product.name.asc(),
}


async def list_products(
    session: AsyncSession,
    params: PageParams,
    *,
    search: str | None = None,
    category_id: int | None = None,
    min_price: float | None = None,
    max_price: float | None = None,
    min_rating: float | None = None,
    in_stock: bool | None = None,
    sort: ProductSort = ProductSort.NEWEST,
    include_inactive: bool = False,
) -> Page[ProductOut]:
    if min_price is not None and max_price is not None and min_price > max_price:
        raise BadRequest("min_price не может быть больше max_price")

    stmt, ratings = pricing.products_with_rating()
    conditions = []
    if not include_inactive:
        conditions.append(Product.is_active.is_(True))
    if search:
        conditions.append(Product.name.ilike(f"%{search}%"))
    if category_id is not None:
        conditions.append(Product.category_id == category_id)
    if min_price is not None:
        conditions.append(Product.price >= min_price)
    if max_price is not None:
        conditions.append(Product.price <= max_price)
    if min_rating is not None:
        conditions.append(func.coalesce(ratings.c.rating, 0) >= min_rating)
    if in_stock is not None:
        conditions.append(Product.stock > 0 if in_stock else Product.stock == 0)
    stmt = stmt.where(*conditions)

    total = await session.scalar(select(func.count()).select_from(stmt.subquery()))
    if sort == ProductSort.RATING:
        order = func.coalesce(ratings.c.rating, 0).desc()
    else:
        order = SORTING[sort]
    rows = (
        await session.execute(
            stmt.order_by(order, Product.id.desc()).offset(params.offset).limit(params.size)
        )
    ).all()
    items = await pricing.build_products(session, rows)
    return Page.build(items, total, params)


async def get_product_entity(
    session: AsyncSession, product_id: int, *, active_only: bool = True
) -> Product:
    product = await session.get(Product, product_id)
    if product is None or (active_only and not product.is_active):
        raise NotFound("Товар не найден")
    return product


async def get_product(session: AsyncSession, product_id: int) -> ProductOut:
    await get_product_entity(session, product_id, active_only=False)
    return (await pricing.load_products(session, [product_id]))[product_id]


async def get_product_detail(
    session: AsyncSession, product_id: int, viewer: User | None
) -> ProductDetail:
    """Страница товара; просмотр авторизованного пользователя пишется в историю."""
    await get_product_entity(session, product_id)
    product = (await pricing.load_products(session, [product_id]))[product_id]
    reviews = (
        await session.scalars(
            select(Review)
            .where(Review.product_id == product_id)
            .order_by(Review.created_at.desc(), Review.id.desc())
            .limit(5)
        )
    ).all()
    if viewer is not None:
        session.add(ProductView(user_id=viewer.id, product_id=product_id))
        await session.commit()
    return ProductDetail(
        **product.model_dump(),
        latest_reviews=[review_out(r) for r in reviews],
    )


async def create_product(session: AsyncSession, data: ProductCreate) -> ProductOut:
    await get_category(session, data.category_id)
    product = Product(**data.model_dump())
    session.add(product)
    await session.commit()
    return await get_product(session, product.id)


async def update_product(session: AsyncSession, product_id: int, fields: dict) -> ProductOut:
    if not fields:
        raise BadRequest("Нет полей для обновления")
    product = await get_product_entity(session, product_id, active_only=False)
    if "category_id" in fields:
        await get_category(session, fields["category_id"])
    for name, value in fields.items():
        setattr(product, name, value)
    await session.commit()
    session.expire(product, ["category"])
    return await get_product(session, product_id)


async def delete_product(session: AsyncSession, product_id: int) -> None:
    """Мягкое удаление: товар скрывается из каталога, корзин и избранного,
    но остаётся в истории заказов."""
    product = await get_product_entity(session, product_id)
    product.is_active = False
    for model in (CartItem, WishlistItem):
        items = await session.scalars(select(model).where(model.product_id == product_id))
        for item in items:
            await session.delete(item)
    await session.commit()


# ---------- Отзывы ----------


def review_out(review: Review) -> ReviewOut:
    return ReviewOut(
        id=review.id,
        product_id=review.product_id,
        user_id=review.user_id,
        author=review.user.login,
        rating=review.rating,
        text=review.text,
        created_at=review.created_at,
    )


async def list_reviews(
    session: AsyncSession,
    product_id: int,
    params: PageParams,
    min_rating: int | None = None,
) -> Page[ReviewOut]:
    await get_product_entity(session, product_id, active_only=False)
    stmt = select(Review).where(Review.product_id == product_id)
    if min_rating is not None:
        stmt = stmt.where(Review.rating >= min_rating)
    total = await session.scalar(select(func.count()).select_from(stmt.subquery()))
    reviews = (
        await session.scalars(
            stmt.order_by(Review.created_at.desc(), Review.id.desc())
            .offset(params.offset)
            .limit(params.size)
        )
    ).all()
    return Page.build([review_out(r) for r in reviews], total, params)


async def create_review(
    session: AsyncSession, product_id: int, user: User, data: ReviewIn
) -> ReviewOut:
    await get_product_entity(session, product_id)
    review = Review(product_id=product_id, user_id=user.id, **data.model_dump())
    session.add(review)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise Conflict("Вы уже оставили отзыв на этот товар") from exc
    await session.refresh(review, ["user"])
    return review_out(review)


async def _own_review(session: AsyncSession, review_id: int, user: User) -> Review:
    review = await session.get(Review, review_id)
    if review is None:
        raise NotFound("Отзыв не найден")
    if review.user_id != user.id and user.role != UserRole.ADMIN:
        raise Forbidden("Можно изменять только свои отзывы")
    return review


async def update_review(
    session: AsyncSession, review_id: int, user: User, data: ReviewUpdate
) -> ReviewOut:
    fields = data.model_dump(exclude_unset=True, exclude_none=True)
    if not fields:
        raise BadRequest("Нет полей для обновления")
    review = await _own_review(session, review_id, user)
    for name, value in fields.items():
        setattr(review, name, value)
    await session.commit()
    return review_out(review)


async def delete_review(session: AsyncSession, review_id: int, user: User) -> None:
    review = await _own_review(session, review_id, user)
    await session.delete(review)
    await session.commit()
