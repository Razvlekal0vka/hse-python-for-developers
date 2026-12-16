"""Каталог: /categories, /products, отзывы."""

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import AdminUser, CurrentUser, OptionalUser, SessionDep
from app.schemas.catalog import (
    CategoryIn,
    CategoryOut,
    ProductCreate,
    ProductDetail,
    ProductOut,
    ProductSort,
    ProductUpdate,
    ReviewIn,
    ReviewOut,
    ReviewUpdate,
)
from app.schemas.common import Page, PageParams
from app.services import catalog

router = APIRouter(tags=["catalog"])
NO_CONTENT = status.HTTP_204_NO_CONTENT

# ---------- Категории ----------


@router.get("/categories", response_model=list[CategoryOut])
async def list_categories(session: SessionDep):
    return await catalog.list_categories(session)


@router.get("/categories/{category_id}", response_model=CategoryOut)
async def get_category(category_id: int, session: SessionDep):
    return await catalog.get_category(session, category_id)


@router.post("/categories", response_model=CategoryOut, status_code=status.HTTP_201_CREATED)
async def create_category(data: CategoryIn, _: AdminUser, session: SessionDep):
    return await catalog.save_category(session, data)


@router.patch("/categories/{category_id}", response_model=CategoryOut)
async def update_category(category_id: int, data: CategoryIn, _: AdminUser, session: SessionDep):
    category = await catalog.get_category(session, category_id)
    return await catalog.save_category(session, data, category)


@router.delete("/categories/{category_id}", status_code=NO_CONTENT)
async def delete_category(category_id: int, _: AdminUser, session: SessionDep):
    await catalog.delete_category(session, category_id)
    return Response(status_code=NO_CONTENT)


# ---------- Товары ----------


@router.get("/products", response_model=Page[ProductOut])
async def list_products(
    session: SessionDep,
    params: PageParams = Depends(),
    search: str | None = Query(None, max_length=100, description="Поиск по названию"),
    category_id: int | None = Query(None, gt=0),
    min_price: float | None = Query(None, ge=0),
    max_price: float | None = Query(None, ge=0),
    min_rating: float | None = Query(None, ge=0, le=5),
    in_stock: bool | None = None,
    sort: ProductSort = ProductSort.NEWEST,
):
    """Каталог с фильтрами по категории, цене, рейтингу, наличию и сортировкой."""
    return await catalog.list_products(
        session,
        params,
        search=search,
        category_id=category_id,
        min_price=min_price,
        max_price=max_price,
        min_rating=min_rating,
        in_stock=in_stock,
        sort=sort,
    )


@router.get("/products/{product_id}", response_model=ProductDetail)
async def get_product(product_id: int, session: SessionDep, user: OptionalUser):
    """Страница товара. Для авторизованных просмотр сохраняется в историю."""
    return await catalog.get_product_detail(session, product_id, user)


@router.post("/products", response_model=ProductOut, status_code=status.HTTP_201_CREATED)
async def create_product(data: ProductCreate, _: AdminUser, session: SessionDep):
    return await catalog.create_product(session, data)


@router.patch("/products/{product_id}", response_model=ProductOut)
async def update_product(product_id: int, data: ProductUpdate, _: AdminUser, session: SessionDep):
    fields = data.model_dump(exclude_unset=True, exclude_none=True)
    return await catalog.update_product(session, product_id, fields)


@router.delete("/products/{product_id}", status_code=NO_CONTENT)
async def delete_product(product_id: int, _: AdminUser, session: SessionDep):
    await catalog.delete_product(session, product_id)
    return Response(status_code=NO_CONTENT)


# ---------- Отзывы ----------


@router.get("/products/{product_id}/reviews", response_model=Page[ReviewOut])
async def list_reviews(
    product_id: int,
    session: SessionDep,
    params: PageParams = Depends(),
    min_rating: int | None = Query(None, ge=1, le=5),
):
    return await catalog.list_reviews(session, product_id, params, min_rating)


@router.post(
    "/products/{product_id}/reviews",
    response_model=ReviewOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_review(product_id: int, data: ReviewIn, user: CurrentUser, session: SessionDep):
    return await catalog.create_review(session, product_id, user, data)


@router.patch("/reviews/{review_id}", response_model=ReviewOut)
async def update_review(review_id: int, data: ReviewUpdate, user: CurrentUser, session: SessionDep):
    return await catalog.update_review(session, review_id, user, data)


@router.delete("/reviews/{review_id}", status_code=NO_CONTENT)
async def delete_review(review_id: int, user: CurrentUser, session: SessionDep):
    await catalog.delete_review(session, review_id, user)
    return Response(status_code=NO_CONTENT)
