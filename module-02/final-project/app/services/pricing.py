"""Рейтинг товаров, скидки по акциям и сборка ответа ProductOut."""

from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import utcnow
from app.models import Product, Promotion, Review
from app.schemas.catalog import CategoryOut, ProductOut

CENT = Decimal("0.01")


def rating_subquery():
    """Средняя оценка и число отзывов по каждому товару."""
    return (
        select(
            Review.product_id.label("product_id"),
            func.avg(Review.rating).label("rating"),
            func.count(Review.id).label("reviews_count"),
        )
        .group_by(Review.product_id)
        .subquery()
    )


def products_with_rating() -> tuple[Select, object]:
    """SELECT товаров вместе с рейтингом (LEFT JOIN на агрегат отзывов)."""
    ratings = rating_subquery()
    stmt = select(
        Product,
        ratings.c.rating,
        func.coalesce(ratings.c.reviews_count, 0),
    ).outerjoin(ratings, ratings.c.product_id == Product.id)
    return stmt, ratings


def active_promotions_filter():
    now = utcnow()
    return (Promotion.starts_at <= now) & (Promotion.ends_at > now)


async def get_discounts(session: AsyncSession, product_ids: list[int]) -> dict[int, int]:
    """Максимальная действующая скидка (%) для каждого товара."""
    promotions = (await session.scalars(select(Promotion).where(active_promotions_filter()))).all()
    discounts = dict.fromkeys(product_ids, 0)
    for promo in promotions:
        targets = {p.id for p in promo.products} or set(product_ids)
        for pid in targets & set(product_ids):
            discounts[pid] = max(discounts[pid], promo.discount_percent)
    return discounts


def apply_discount(price: Decimal, percent: int) -> Decimal:
    value = Decimal(price) * (100 - percent) / 100
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def build_product(product: Product, rating, reviews_count: int, discount: int) -> ProductOut:
    return ProductOut(
        id=product.id,
        name=product.name,
        description=product.description,
        price=float(product.price),
        final_price=float(apply_discount(product.price, discount)),
        discount_percent=discount,
        stock=product.stock,
        category=CategoryOut.model_validate(product.category),
        rating=round(float(rating), 2) if rating is not None else None,
        reviews_count=int(reviews_count),
        is_active=product.is_active,
    )


async def build_products(session: AsyncSession, rows: list[tuple]) -> list[ProductOut]:
    """rows — кортежи (Product, rating, reviews_count)."""
    discounts = await get_discounts(session, [row[0].id for row in rows])
    return [
        build_product(product, rating, count, discounts[product.id])
        for product, rating, count in rows
    ]


async def load_products(session: AsyncSession, product_ids: list[int]) -> dict[int, ProductOut]:
    """ProductOut для набора id (порядок не гарантируется)."""
    if not product_ids:
        return {}
    stmt, _ = products_with_rating()
    rows = (await session.execute(stmt.where(Product.id.in_(product_ids)))).all()
    return {item.id: item for item in await build_products(session, rows)}
