"""Фикстуры тестов: чистая БД (SQLite) и Redis в памяти на каждый тест."""

import os
import tempfile
from pathlib import Path

# as_posix(): на Windows путь C:\... с обратными слешами ломает URL базы
_TMP = Path(tempfile.mkdtemp()).as_posix()
os.environ.update(
    DATABASE_URL=f"sqlite+aiosqlite:///{_TMP}/test.db",
    REDIS_URL="fake://",
    AUTO_MIGRATE="false",
    SEED_DEMO_DATA="false",
    PASSWORD_HASH_ITERATIONS="1000",
)

import httpx  # noqa: E402
import pytest  # noqa: E402
from fakeredis import FakeAsyncRedis  # noqa: E402

from app.core.redis import get_redis  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.session import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import User, UserRole  # noqa: E402

PASSWORD = "password123"


@pytest.fixture(autouse=True)
async def db():
    """Пересоздаём все таблицы перед каждым тестом."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield


@pytest.fixture
async def redis():
    client = FakeAsyncRedis(decode_responses=True)
    app.dependency_overrides[get_redis] = lambda: client
    yield client
    app.dependency_overrides.pop(get_redis, None)


@pytest.fixture
async def client(redis):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test/api/v1") as c:
        yield c


async def register(client, login: str, password: str = PASSWORD) -> httpx.Response:
    return await client.post(
        "/auth/register",
        json={
            "first_name": "Иван",
            "last_name": "Петров",
            "login": login,
            "email": f"{login}@example.com",
            "password": password,
        },
    )


async def login_headers(client, login: str, password: str = PASSWORD) -> dict:
    r = await client.post("/auth/login", json={"login": login, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
async def user_headers(client) -> dict:
    await register(client, "buyer")
    return await login_headers(client, "buyer")


@pytest.fixture
async def admin_headers(client) -> dict:
    await register(client, "admin")
    async with SessionLocal() as session:
        user = await session.get(User, 1)
        user.role = UserRole.ADMIN
        await session.commit()
    return await login_headers(client, "admin")


@pytest.fixture
async def catalog(client, admin_headers) -> dict:
    """Две категории и три товара."""
    h = admin_headers
    tech = (await client.post("/categories", headers=h, json={"name": "Техника"})).json()
    books = (await client.post("/categories", headers=h, json={"name": "Книги"})).json()

    async def product(name, price, stock, category):
        r = await client.post(
            "/products",
            headers=h,
            json={"name": name, "price": price, "stock": stock, "category_id": category["id"]},
        )
        assert r.status_code == 201, r.text
        return r.json()

    return {
        "tech": tech,
        "books": books,
        "phone": await product("Телефон", "1000.00", 5, tech),
        "laptop": await product("Ноутбук", "5000.00", 2, tech),
        "book": await product("Книга", "300.00", 10, books),
    }
