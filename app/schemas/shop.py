"""Схемы корзины, избранного, заказов, акций и истории просмотров."""

from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models import OrderStatus
from app.schemas.catalog import ProductOut
from app.schemas.common import Page

# ---------- Корзина ----------


class CartItemIn(BaseModel):
    product_id: int = Field(gt=0)
    quantity: int = Field(default=1, ge=1, le=1000)


class CartQuantityIn(BaseModel):
    quantity: int = Field(ge=1, le=1000)


class CartItemOut(BaseModel):
    product: ProductOut
    quantity: int
    line_total: float
    added_at: datetime


class CartOut(BaseModel):
    """Содержимое корзины (страница) и итоги по всей корзине."""

    items: Page[CartItemOut]
    total_quantity: int
    total_price: float
    total_discounted: float


# ---------- Избранное ----------


class WishlistIn(BaseModel):
    product_id: int = Field(gt=0)


class WishlistItemOut(BaseModel):
    product: ProductOut
    added_at: datetime


# ---------- История просмотров ----------


class ViewOut(BaseModel):
    product: ProductOut
    viewed_at: datetime


# ---------- Заказы ----------


class OrderCreate(BaseModel):
    recipient_name: str = Field(min_length=2, max_length=200)
    phone: str = Field(min_length=5, max_length=30, pattern=r"^\+?[0-9()\- ]+$")
    address: str = Field(min_length=5, max_length=500)
    comment: str = Field(default="", max_length=1000)


class OrderItemOut(BaseModel):
    product_id: int
    product_name: str
    quantity: int
    unit_price: float
    line_total: float


class OrderOut(BaseModel):
    id: int
    user_id: int
    status: OrderStatus
    recipient_name: str
    phone: str
    address: str
    comment: str
    items: list[OrderItemOut]
    total: float
    created_at: datetime
    updated_at: datetime


class OrderStatusIn(BaseModel):
    status: OrderStatus


# ---------- Акции ----------


def _naive_utc(value: datetime) -> datetime:
    """Даты храним в UTC без часового пояса."""
    if value.tzinfo is not None:
        value = value.astimezone(UTC).replace(tzinfo=None)
    return value


class PromotionCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    discount_percent: int = Field(ge=1, le=90)
    starts_at: datetime
    ends_at: datetime
    # Пустой список — акция на весь каталог
    product_ids: list[int] = Field(default_factory=list, max_length=500)

    _normalize = field_validator("starts_at", "ends_at")(_naive_utc)

    @model_validator(mode="after")
    def check_period(self) -> "PromotionCreate":
        if self.ends_at <= self.starts_at:
            raise ValueError("Дата окончания должна быть позже даты начала")
        return self


class PromotionUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    discount_percent: int | None = Field(default=None, ge=1, le=90)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    product_ids: list[int] | None = Field(default=None, max_length=500)

    @field_validator("starts_at", "ends_at")
    @classmethod
    def normalize(cls, value: datetime | None) -> datetime | None:
        return _naive_utc(value) if value is not None else None


class PromotionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    description: str
    discount_percent: int
    starts_at: datetime
    ends_at: datetime
    product_ids: list[int]
    is_active: bool


# ---------- Главная страница ----------


class HomeOut(BaseModel):
    promotions: list[PromotionOut]
    top_rated: list[ProductOut]
    new_arrivals: list[ProductOut]
