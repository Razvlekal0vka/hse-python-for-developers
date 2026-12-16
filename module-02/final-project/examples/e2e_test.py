"""E2E-тест: полный сценарий покупки от регистрации до доставки заказа.

По умолчанию запускается против приложения в процессе (с запуском lifespan:
миграции Alembic + администратор и демо-данные), т.е. проверяется весь путь
«старт сервиса -> HTTP API -> БД -> Redis».

Против запущенного сервиса (например, в Docker):
    E2E_BASE_URL=http://localhost:8000 pytest examples/e2e_test.py
"""

import os
import tempfile
from pathlib import Path
import uuid

import httpx
import pytest

BASE_URL = os.environ.get("E2E_BASE_URL")
ADMIN = {
    "login": os.environ.get("ADMIN_LOGIN", "admin"),
    "password": os.environ.get("ADMIN_PASSWORD", "admin12345"),
}


@pytest.fixture
async def api():
    if BASE_URL:
        async with httpx.AsyncClient(base_url=f"{BASE_URL}/api/v1", timeout=10) as client:
            yield client
        return

    # Сервис в процессе на отдельной чистой БД, с настоящими миграциями
    from app.core import config
    from app.db import session as db_session

    # as_posix(): прямые слеши в пути работают в URL базы и на Windows
    db_file = (Path(tempfile.mkdtemp()) / "e2e.db").as_posix()
    config.settings.database_url = f"sqlite+aiosqlite:///{db_file}"
    config.settings.auto_migrate = True
    config.settings.seed_demo_data = True
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    engine = create_async_engine(config.settings.database_url)
    original = db_session.SessionLocal
    db_session.SessionLocal = async_sessionmaker(engine, expire_on_commit=False)

    from fakeredis import FakeAsyncRedis

    from app import main
    from app.core.redis import get_redis

    main.SessionLocal = db_session.SessionLocal
    fake = FakeAsyncRedis(decode_responses=True)
    main.app.dependency_overrides[get_redis] = lambda: fake

    async def session_override():
        async with db_session.SessionLocal() as s:
            yield s

    main.app.dependency_overrides[db_session.get_session] = session_override
    try:
        async with main.app.router.lifespan_context(main.app):
            transport = httpx.ASGITransport(app=main.app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://e2e/api/v1"
            ) as client:
                yield client
    finally:
        main.app.dependency_overrides.clear()
        db_session.SessionLocal = original
        main.SessionLocal = original
        config.settings.auto_migrate = False
        config.settings.seed_demo_data = False
        await engine.dispose()


async def test_full_purchase_flow(api):
    suffix = uuid.uuid4().hex[:6]

    # 1. Администратор (создан автоматически при первом запуске) входит в систему
    r = await api.post("/auth/login", json=ADMIN)
    assert r.status_code == 200, r.text
    admin = {"Authorization": f"Bearer {r.json()['access_token']}"}

    # 2. Администратор заводит категорию, товар и акцию
    category = (await api.post("/categories", headers=admin, json={"name": f"E2E {suffix}"})).json()
    product = (
        await api.post(
            "/products",
            headers=admin,
            json={
                "name": f"E2E товар {suffix}",
                "price": "1000.00",
                "stock": 10,
                "category_id": category["id"],
            },
        )
    ).json()
    r = await api.post(
        "/promotions",
        headers=admin,
        json={
            "title": "E2E скидка",
            "discount_percent": 15,
            "starts_at": "2000-01-01T00:00:00Z",
            "ends_at": "2100-01-01T00:00:00Z",
            "product_ids": [product["id"]],
        },
    )
    assert r.status_code == 201

    # 3. Покупатель регистрируется и входит
    login = f"buyer_{suffix}"
    r = await api.post(
        "/auth/register",
        json={
            "first_name": "Анна",
            "last_name": "Смирнова",
            "login": login,
            "email": f"{login}@example.com",
            "password": "strongpass1",
        },
    )
    assert r.status_code == 201
    tokens = (
        await api.post("/auth/login", json={"login": login, "password": "strongpass1"})
    ).json()
    user = {"Authorization": f"Bearer {tokens['access_token']}"}

    # 4. Главная страница с акциями, поиск и карточка товара (пишется в историю)
    home = (await api.get("/home")).json()
    assert any(p["title"] == "E2E скидка" for p in home["promotions"])
    found = (await api.get("/products", params={"search": suffix})).json()
    assert found["total"] == 1 and found["items"][0]["final_price"] == 850
    card = (await api.get(f"/products/{product['id']}", headers=user)).json()
    assert card["discount_percent"] == 15

    # 5. Избранное -> корзина -> количество
    await api.post("/wishlist", headers=user, json={"product_id": product["id"]})
    assert (await api.post(f"/wishlist/{product['id']}/to-cart", headers=user)).status_code == 204
    cart = (
        await api.patch(f"/cart/items/{product['id']}", headers=user, json={"quantity": 3})
    ).json()
    assert cart["total_discounted"] == 3 * 850

    # 6. Оформление заказа
    r = await api.post(
        "/orders",
        headers=user,
        json={
            "recipient_name": "Анна Смирнова",
            "phone": "+79990001122",
            "address": "Москва, Тверская, 1",
        },
    )
    assert r.status_code == 201
    order = r.json()
    assert order["total"] == 2550
    assert (await api.get(f"/products/{product['id']}")).json()["stock"] == 7

    # 7. Отзыв о купленном товаре
    r = await api.post(
        f"/products/{product['id']}/reviews",
        headers=user,
        json={"rating": 5, "text": "Всё отлично!"},
    )
    assert r.status_code == 201

    # 8. Администратор проводит заказ по статусам
    for status in ("paid", "shipped", "delivered"):
        r = await api.patch(f"/orders/{order['id']}/status", headers=admin, json={"status": status})
        assert r.json()["status"] == status

    # 9. Личный кабинет: история, заказы, рекомендации
    assert (await api.get("/users/me/history", headers=user)).json()["total"] >= 1
    orders = (await api.get("/orders", headers=user)).json()
    assert orders["items"][0]["status"] == "delivered"
    assert (await api.get("/users/me/recommendations", headers=user)).status_code == 200

    # 10. Обновление токена, смена пароля и выход
    new_tokens = (
        await api.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    ).json()
    user = {"Authorization": f"Bearer {new_tokens['access_token']}"}
    r = await api.post(
        "/auth/change-password",
        headers=user,
        json={"old_password": "strongpass1", "new_password": "newstrongpass2"},
    )
    assert r.status_code == 204
    r = await api.post("/auth/refresh", json={"refresh_token": new_tokens["refresh_token"]})
    assert r.status_code == 401
