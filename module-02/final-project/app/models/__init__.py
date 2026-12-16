"""Модели данных. Импорт всех моделей нужен Alembic для autogenerate."""

from app.models.cart import CartItem, WishlistItem
from app.models.catalog import Category, Product, Review
from app.models.history import ProductView
from app.models.order import Order, OrderItem, OrderStatus
from app.models.promotion import Promotion, promotion_products
from app.models.user import User, UserRole

__all__ = [
    "CartItem",
    "Category",
    "Order",
    "OrderItem",
    "OrderStatus",
    "Product",
    "ProductView",
    "Promotion",
    "Review",
    "User",
    "UserRole",
    "WishlistItem",
    "promotion_products",
]
