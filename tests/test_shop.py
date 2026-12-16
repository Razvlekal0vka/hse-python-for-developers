"""Корзина, избранное, заказы, акции, история, рекомендации, главная."""

import json
from datetime import UTC, datetime, timedelta

from app.core.redis import EVENTS_CHANNEL

ORDER = {
    "recipient_name": "Иван Петров",
    "phone": "+7 999 000-11-22",
    "address": "Москва, ул. Ленина, 1",
}


def iso(delta_days: float) -> str:
    return (datetime.now(UTC) + timedelta(days=delta_days)).isoformat()


# ---------- Корзина ----------


async def test_cart_flow(client, catalog, user_headers):
    h = user_headers
    phone, book = catalog["phone"]["id"], catalog["book"]["id"]
    r = await client.post("/cart/items", headers=h, json={"product_id": phone, "quantity": 2})
    assert r.status_code == 201
    # Повторное добавление увеличивает количество
    await client.post("/cart/items", headers=h, json={"product_id": phone, "quantity": 1})
    await client.post("/cart/items", headers=h, json={"product_id": book, "quantity": 2})

    cart = (await client.get("/cart", headers=h)).json()
    assert cart["total_quantity"] == 5
    assert cart["total_price"] == 3 * 1000 + 2 * 300

    r = await client.patch(f"/cart/items/{phone}", headers=h, json={"quantity": 1})
    assert r.json()["total_price"] == 1000 + 600

    # Фильтр по категории и пагинация
    r = await client.get("/cart", headers=h, params={"category_id": catalog["books"]["id"]})
    assert [i["product"]["name"] for i in r.json()["items"]["items"]] == ["Книга"]
    r = await client.get("/cart", headers=h, params={"size": 1, "page": 2})
    assert r.json()["items"]["total"] == 2 and len(r.json()["items"]["items"]) == 1

    assert (await client.delete(f"/cart/items/{book}", headers=h)).status_code == 204
    assert (await client.delete("/cart", headers=h)).status_code == 204
    assert (await client.get("/cart", headers=h)).json()["total_quantity"] == 0


async def test_cart_errors(client, catalog, user_headers):
    h = user_headers
    laptop = catalog["laptop"]["id"]  # на складе 2 шт.
    assert (await client.get("/cart")).status_code == 401
    r = await client.post("/cart/items", headers=h, json={"product_id": laptop, "quantity": 3})
    assert r.status_code == 409
    r = await client.post("/cart/items", headers=h, json={"product_id": 999})
    assert r.status_code == 404
    r = await client.post("/cart/items", headers=h, json={"product_id": laptop, "quantity": 0})
    assert r.status_code == 422
    await client.post("/cart/items", headers=h, json={"product_id": laptop, "quantity": 1})
    assert (
        await client.patch(f"/cart/items/{laptop}", headers=h, json={"quantity": 5})
    ).status_code == 409
    assert (
        await client.patch("/cart/items/999", headers=h, json={"quantity": 1})
    ).status_code == 404
    assert (await client.delete("/cart/items/999", headers=h)).status_code == 404


# ---------- Избранное ----------


async def test_wishlist(client, catalog, user_headers):
    h = user_headers
    pid = catalog["book"]["id"]
    assert (await client.post("/wishlist", headers=h, json={"product_id": pid})).status_code == 201
    assert (await client.post("/wishlist", headers=h, json={"product_id": pid})).status_code == 409
    assert (await client.post("/wishlist", headers=h, json={"product_id": 999})).status_code == 404

    r = await client.get("/wishlist", headers=h)
    assert r.json()["total"] == 1 and r.json()["items"][0]["product"]["name"] == "Книга"

    # Перенос в корзину
    assert (await client.post(f"/wishlist/{pid}/to-cart", headers=h)).status_code == 204
    assert (await client.get("/wishlist", headers=h)).json()["total"] == 0
    assert (await client.get("/cart", headers=h)).json()["total_quantity"] == 1
    assert (await client.delete(f"/wishlist/{pid}", headers=h)).status_code == 404


# ---------- Акции и скидки ----------


async def test_promotions_crud_and_discounts(client, catalog, admin_headers, user_headers, redis):
    h = admin_headers
    phone = catalog["phone"]["id"]
    pubsub = redis.pubsub()
    await pubsub.subscribe(EVENTS_CHANNEL)

    r = await client.post(
        "/promotions",
        headers=h,
        json={
            "title": "Скидка на телефон",
            "discount_percent": 20,
            "starts_at": iso(-1),
            "ends_at": iso(5),
            "product_ids": [phone],
        },
    )
    assert r.status_code == 201 and r.json()["is_active"] is True
    promo_id = r.json()["id"]

    product = (await client.get(f"/products/{phone}")).json()
    assert product["discount_percent"] == 20 and product["final_price"] == 800
    assert (await client.get(f"/products/{catalog['book']['id']}")).json()["final_price"] == 300

    # Будущая акция на весь каталог не действует и не видна в публичном списке
    await client.post(
        "/promotions",
        headers=h,
        json={"title": "Будущая", "discount_percent": 50, "starts_at": iso(10), "ends_at": iso(20)},
    )
    assert (await client.get("/promotions")).json()["total"] == 1
    assert (await client.get("/promotions/all", headers=h)).json()["total"] == 2
    assert (await client.get("/promotions/all", headers=user_headers)).status_code == 403

    r = await client.patch(
        f"/promotions/{promo_id}", headers=h, json={"discount_percent": 30, "product_ids": []}
    )
    assert r.json()["discount_percent"] == 30 and r.json()["product_ids"] == []
    # Теперь акция на весь каталог
    assert (await client.get(f"/products/{catalog['book']['id']}")).json()["final_price"] == 210

    assert (await client.get(f"/promotions/{promo_id}")).status_code == 200
    assert (await client.delete(f"/promotions/{promo_id}", headers=h)).status_code == 204
    assert (await client.get(f"/promotions/{promo_id}")).status_code == 404

    # Событие опубликовано в Redis pub/sub
    message = None
    for _ in range(5):
        message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.1)
        if message:
            break
    assert json.loads(message["data"])["event"] == "promotion.created"


async def test_promotion_validation(client, catalog, admin_headers):
    h = admin_headers
    base = {"title": "Акция", "discount_percent": 10, "starts_at": iso(0), "ends_at": iso(1)}
    for bad in (
        {"discount_percent": 0},
        {"discount_percent": 95},
        {"ends_at": iso(-1)},
        {"title": ""},
    ):
        assert (
            await client.post("/promotions", headers=h, json={**base, **bad})
        ).status_code == 422
    assert (
        await client.post("/promotions", headers=h, json={**base, "product_ids": [999]})
    ).status_code == 404
    pid = (await client.post("/promotions", headers=h, json=base)).json()["id"]
    assert (
        await client.patch(f"/promotions/{pid}", headers=h, json={"ends_at": iso(-5)})
    ).status_code == 400
    assert (await client.patch(f"/promotions/{pid}", headers=h, json={})).status_code == 400
    assert (
        await client.patch("/promotions/999", headers=h, json={"title": "X"})
    ).status_code == 404


# ---------- Заказы ----------


async def _fill_cart(client, h, catalog):
    await client.post(
        "/cart/items", headers=h, json={"product_id": catalog["phone"]["id"], "quantity": 2}
    )
    await client.post(
        "/cart/items", headers=h, json={"product_id": catalog["book"]["id"], "quantity": 1}
    )


async def test_create_order(client, catalog, user_headers, admin_headers, redis):
    h = user_headers
    await client.post(
        "/promotions",
        headers=admin_headers,
        json={
            "title": "10%",
            "discount_percent": 10,
            "starts_at": iso(-1),
            "ends_at": iso(1),
            "product_ids": [catalog["phone"]["id"]],
        },
    )
    await _fill_cart(client, h, catalog)

    r = await client.post("/orders", headers=h, json=ORDER)
    assert r.status_code == 201
    order = r.json()
    assert order["status"] == "new"
    assert order["total"] == 2 * 900 + 300  # цена со скидкой зафиксирована
    # Склад уменьшился, корзина очищена
    assert (await client.get(f"/products/{catalog['phone']['id']}")).json()["stock"] == 3
    assert (await client.get("/cart", headers=h)).json()["total_quantity"] == 0

    assert (await client.get(f"/orders/{order['id']}", headers=h)).json()["id"] == order["id"]
    assert (await client.get("/orders", headers=h)).json()["total"] == 1


async def test_order_validation_and_errors(client, catalog, user_headers, admin_headers):
    h = user_headers
    assert (
        await client.post("/orders", headers=h, json=ORDER)
    ).status_code == 400  # пустая корзина
    for bad in ({"phone": "abc"}, {"address": "x"}, {"recipient_name": ""}):
        assert (await client.post("/orders", headers=h, json={**ORDER, **bad})).status_code == 422

    await client.post(
        "/cart/items", headers=h, json={"product_id": catalog["laptop"]["id"], "quantity": 2}
    )
    # Пока товар лежал в корзине, остаток уменьшился
    await client.patch(
        f"/products/{catalog['laptop']['id']}", headers=admin_headers, json={"stock": 1}
    )
    assert (await client.post("/orders", headers=h, json=ORDER)).status_code == 409


async def test_order_visibility(client, catalog, user_headers, admin_headers):
    await _fill_cart(client, user_headers, catalog)
    oid = (await client.post("/orders", headers=user_headers, json=ORDER)).json()["id"]

    from tests.conftest import login_headers, register

    await register(client, "stranger")
    h2 = await login_headers(client, "stranger")
    assert (await client.get(f"/orders/{oid}", headers=h2)).status_code == 404
    assert (await client.get("/orders", headers=h2)).json()["total"] == 0
    # Администратор видит все заказы и может фильтровать
    assert (await client.get("/orders", headers=admin_headers)).json()["total"] == 1
    r = await client.get("/orders", headers=admin_headers, params={"user_id": 999})
    assert r.json()["total"] == 0
    r = await client.get("/orders", headers=admin_headers, params={"status": "paid"})
    assert r.json()["total"] == 0


async def test_cancel_order_returns_stock(client, catalog, user_headers):
    h = user_headers
    await _fill_cart(client, h, catalog)
    oid = (await client.post("/orders", headers=h, json=ORDER)).json()["id"]
    r = await client.post(f"/orders/{oid}/cancel", headers=h)
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert (await client.get(f"/products/{catalog['phone']['id']}")).json()["stock"] == 5
    assert (await client.post(f"/orders/{oid}/cancel", headers=h)).status_code == 409


async def test_order_status_transitions(client, catalog, user_headers, admin_headers, redis):
    await _fill_cart(client, user_headers, catalog)
    oid = (await client.post("/orders", headers=user_headers, json=ORDER)).json()["id"]
    url = f"/orders/{oid}/status"

    assert (
        await client.patch(url, headers=user_headers, json={"status": "paid"})
    ).status_code == 403
    assert (
        await client.patch(url, headers=admin_headers, json={"status": "delivered"})
    ).status_code == 409
    assert (
        await client.patch(url, headers=admin_headers, json={"status": "unknown"})
    ).status_code == 422
    for status in ("paid", "shipped", "delivered"):
        r = await client.patch(url, headers=admin_headers, json={"status": status})
        assert r.status_code == 200 and r.json()["status"] == status
    # Оплаченный заказ покупатель отменить уже не может
    assert (await client.post(f"/orders/{oid}/cancel", headers=user_headers)).status_code == 409
    assert (
        await client.patch("/orders/999/status", headers=admin_headers, json={"status": "paid"})
    ).status_code == 404


async def test_admin_cancel_paid_order(client, catalog, user_headers, admin_headers):
    await _fill_cart(client, user_headers, catalog)
    oid = (await client.post("/orders", headers=user_headers, json=ORDER)).json()["id"]
    await client.patch(f"/orders/{oid}/status", headers=admin_headers, json={"status": "paid"})
    r = await client.patch(
        f"/orders/{oid}/status", headers=admin_headers, json={"status": "cancelled"}
    )
    assert r.json()["status"] == "cancelled"
    assert (await client.get(f"/products/{catalog['book']['id']}")).json()["stock"] == 10


async def test_order_for_deleted_product_fails(client, catalog, user_headers, admin_headers):
    h = user_headers
    await client.post("/cart/items", headers=h, json={"product_id": catalog["book"]["id"]})
    # Товар деактивирован напрямую (минуя удаление из корзин)
    from app.db.session import SessionLocal
    from app.models import Product

    async with SessionLocal() as session:
        (await session.get(Product, catalog["book"]["id"])).is_active = False
        await session.commit()
    assert (await client.post("/orders", headers=h, json=ORDER)).status_code == 409


# ---------- История, рекомендации, главная ----------


async def test_history_and_recommendations(client, catalog, user_headers, admin_headers):
    h = user_headers
    # Без истории — популярные товары
    assert len((await client.get("/users/me/recommendations", headers=h)).json()) == 3

    # Ещё один товар в категории «Техника»
    await client.post(
        "/products",
        headers=admin_headers,
        json={"name": "Планшет", "price": "2000", "stock": 3, "category_id": catalog["tech"]["id"]},
    )
    await client.get(f"/products/{catalog['phone']['id']}", headers=h)
    await client.get(f"/products/{catalog['phone']['id']}", headers=h)
    await client.get(f"/products/{catalog['book']['id']}")  # аноним — не пишется

    history = (await client.get("/users/me/history", headers=h)).json()
    assert history["total"] == 2
    assert history["items"][0]["product"]["name"] == "Телефон"

    recs = (await client.get("/users/me/recommendations", headers=h, params={"limit": 2})).json()
    # Просмотренный товар не рекомендуется, первыми идут товары той же категории
    assert catalog["phone"]["id"] not in [p["id"] for p in recs]
    assert all(p["category"]["name"] == "Техника" for p in recs)

    assert (await client.delete("/users/me/history", headers=h)).status_code == 204
    assert (await client.get("/users/me/history", headers=h)).json()["total"] == 0
    assert (
        await client.get("/users/me/recommendations", headers=h, params={"limit": 0})
    ).status_code == 422


async def test_home_page(client, catalog, user_headers, admin_headers):
    await client.post(
        f"/products/{catalog['book']['id']}/reviews", headers=user_headers, json={"rating": 5}
    )
    await client.post(
        "/promotions",
        headers=admin_headers,
        json={"title": "Акция", "discount_percent": 5, "starts_at": iso(-1), "ends_at": iso(1)},
    )
    home = (await client.get("/home")).json()
    assert [p["title"] for p in home["promotions"]] == ["Акция"]
    assert [p["name"] for p in home["top_rated"]] == ["Книга"]
    assert len(home["new_arrivals"]) == 3


async def test_health():
    import httpx

    from app.main import app

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        assert (await c.get("/health")).json() == {"status": "ok"}
