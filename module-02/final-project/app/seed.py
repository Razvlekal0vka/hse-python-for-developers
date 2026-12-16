"""Автоматическое развёртывание БД: миграции и начальные данные.

Запускается при старте приложения (см. app/main.py) и вручную:
    python -m app.seed
"""

import asyncio
import logging
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import hash_password
from app.db.base import utcnow
from app.models import Category, Product, Promotion, User, UserRole

logger = logging.getLogger("seed")
PROJECT_DIR = Path(__file__).resolve().parent.parent

# Демо-наполнение витрины «Отдел снабжения» FolloTeam: что команда изготавливает
# и что можно получить на выставках и мероприятиях. Цены условные.
DEMO_CATALOG = {
    "Униформа": [
        (
            "Футболка «Знак»",
            "Знак >>FT_ на груди, нашивка отдела на рукаве. Размеры XS–XXL",
            "1490",
            40,
        ),
        (
            "Худи «Знак»",
            "Тот же знак на груди, капюшон и карман-кенгуру. Размеры XS–XXL",
            "3490",
            15,
        ),
        (
            "Шопер «Знак»",
            "Плотный хлопок, 34 × 39 см. Спереди знак >>FT_, сзади — девиз",
            "990",
            25,
        ),
    ],
    "Снаряжение": [
        ("Нашивка отдела", "Тканая нашивка с полной компоновкой >>FT_ | FOLLOTEAM", "390", 60),
        ("Ремешок для ключей", "Тканая петля с жаккардовым >>FT_, металлический зажим", "290", 50),
        ("Шнурок на шею", "Чёрный шнурок с оранжевой кромкой, карабин и бирка >>FT_", "350", 0),
    ],
    "Наклейки и сувениры": [
        ("Стикерпак", "14 наклеек: знак, девиз, штамп ОТК, пропуск и таблички отдела", "250", 120),
        (
            "Плата-значок Follo TCT",
            "Сувенирная печатная плата с подсветкой — силуэт робота-уборщика",
            "690",
            10,
        ),
    ],
}


def run_migrations() -> None:
    """alembic upgrade head (создаёт все таблицы при первом запуске)."""
    config = Config(str(PROJECT_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(PROJECT_DIR / "alembic"))
    config.set_main_option("sqlalchemy.url", settings.database_url)
    command.upgrade(config, "head")


async def seed(session: AsyncSession) -> None:
    """Создаёт администратора и (по настройке) демо-каталог, если БД пуста."""
    admin = await session.scalar(select(User).where(User.login == settings.admin_login))
    if admin is None:
        session.add(
            User(
                first_name="Admin",
                last_name="Shop",
                login=settings.admin_login,
                email=settings.admin_email,
                password_hash=hash_password(settings.admin_password),
                role=UserRole.ADMIN,
            )
        )
        logger.info("Создан администратор %s", settings.admin_login)

    has_categories = await session.scalar(select(func.count(Category.id)))
    if settings.seed_demo_data and not has_categories:
        products = []
        for category_name, items in DEMO_CATALOG.items():
            category = Category(name=category_name)
            session.add(category)
            for name, description, price, stock in items:
                product = Product(
                    name=name,
                    description=description,
                    price=Decimal(price),
                    stock=stock,
                    category=category,
                )
                products.append(product)
                session.add(product)
        session.add(
            Promotion(
                title="Неделя выставок",
                description="Скидка 10% на футболки и худи на время выставочного сезона",
                discount_percent=10,
                starts_at=utcnow() - timedelta(days=1),
                ends_at=utcnow() + timedelta(days=30),
                products=products[:2],
            )
        )
        logger.info("Добавлены демо-данные каталога")
    await session.commit()


async def _main() -> None:
    from app.db.session import SessionLocal

    await asyncio.to_thread(run_migrations)
    async with SessionLocal() as session:
        await seed(session)


if __name__ == "__main__":
    asyncio.run(_main())
