"""Категории, товары (фильтры, сортировка, пагинация) и отзывы."""

import pytest

from tests.conftest import login_headers, register

# ---------- Категории ----------


async def test_categories_crud(client, admin_headers):
    h = admin_headers
    r = await client.post("/categories", headers=h, json={"name": "Игрушки"})
    assert r.status_code == 201
    cid = r.json()["id"]
    assert (
        await client.post("/categories", headers=h, json={"name": "Игрушки"})
    ).status_code == 409
    assert (await client.get(f"/categories/{cid}")).json()["name"] == "Игрушки"
    assert [c["name"] for c in (await client.get("/categories")).json()] == ["Игрушки"]

    r = await client.patch(f"/categories/{cid}", headers=h, json={"name": "Детям"})
    assert r.json()["name"] == "Детям"
    assert (await client.delete(f"/categories/{cid}", headers=h)).status_code == 204
    assert (await client.get(f"/categories/{cid}")).status_code == 404


async def test_categories_permissions_and_validation(client, admin_headers, user_headers):
    assert (await client.post("/categories", json={"name": "X"})).status_code == 401
    assert (
        await client.post("/categories", headers=user_headers, json={"name": "X"})
    ).status_code == 403
    assert (
        await client.post("/categories", headers=admin_headers, json={"name": ""})
    ).status_code == 422


async def test_category_with_products_cannot_be_deleted(client, admin_headers, catalog):
    r = await client.delete(f"/categories/{catalog['tech']['id']}", headers=admin_headers)
    assert r.status_code == 409


# ---------- Товары ----------


async def test_create_product_validation(client, admin_headers, catalog):
    h = admin_headers
    base = {"name": "Товар", "price": "10.00", "stock": 1, "category_id": catalog["tech"]["id"]}
    for bad in ({"price": "0"}, {"price": "-5"}, {"stock": -1}, {"name": ""}, {"price": "1.999"}):
        assert (await client.post("/products", headers=h, json={**base, **bad})).status_code == 422
    r = await client.post("/products", headers=h, json={**base, "category_id": 999})
    assert r.status_code == 404


async def test_list_products_filters_and_pagination(client, catalog):
    r = await client.get("/products")
    assert r.json()["total"] == 3

    r = await client.get("/products", params={"category_id": catalog["tech"]["id"]})
    assert {p["name"] for p in r.json()["items"]} == {"Телефон", "Ноутбук"}

    r = await client.get("/products", params={"min_price": 500, "max_price": 2000})
    assert [p["name"] for p in r.json()["items"]] == ["Телефон"]

    r = await client.get("/products", params={"search": "ниг"})
    assert [p["name"] for p in r.json()["items"]] == ["Книга"]

    r = await client.get("/products", params={"sort": "price_desc", "size": 2, "page": 1})
    body = r.json()
    assert [p["name"] for p in body["items"]] == ["Ноутбук", "Телефон"]
    assert body["pages"] == 2 and body["size"] == 2

    r = await client.get("/products", params={"sort": "price_asc", "size": 2, "page": 2})
    assert [p["name"] for p in r.json()["items"]] == ["Ноутбук"]

    r = await client.get("/products", params={"sort": "name"})
    assert [p["name"] for p in r.json()["items"]] == ["Книга", "Ноутбук", "Телефон"]


async def test_list_products_invalid_params(client, catalog):
    assert (
        await client.get("/products", params={"min_price": 10, "max_price": 1})
    ).status_code == 400
    assert (await client.get("/products", params={"page": 0})).status_code == 422
    assert (await client.get("/products", params={"size": 1000})).status_code == 422
    assert (await client.get("/products", params={"sort": "random"})).status_code == 422
    assert (await client.get("/products", params={"min_rating": 6})).status_code == 422


async def test_sql_injection_in_search_is_harmless(client, catalog):
    r = await client.get("/products", params={"search": "' OR 1=1; DROP TABLE products; --"})
    assert r.status_code == 200 and r.json()["total"] == 0
    assert (await client.get("/products")).json()["total"] == 3


async def test_in_stock_filter(client, admin_headers, catalog):
    await client.patch(
        f"/products/{catalog['book']['id']}", headers=admin_headers, json={"stock": 0}
    )
    r = await client.get("/products", params={"in_stock": False})
    assert [p["name"] for p in r.json()["items"]] == ["Книга"]
    r = await client.get("/products", params={"in_stock": True})
    assert r.json()["total"] == 2


async def test_product_detail_and_update(client, admin_headers, catalog):
    pid = catalog["phone"]["id"]
    r = await client.get(f"/products/{pid}")
    assert r.status_code == 200
    assert r.json()["latest_reviews"] == [] and r.json()["rating"] is None
    assert (await client.get("/products/999")).status_code == 404

    r = await client.patch(
        f"/products/{pid}",
        headers=admin_headers,
        json={"price": "1200.50", "category_id": catalog["books"]["id"]},
    )
    assert r.json()["price"] == 1200.5 and r.json()["category"]["name"] == "Книги"
    assert (
        await client.patch(f"/products/{pid}", headers=admin_headers, json={})
    ).status_code == 400
    assert (
        await client.patch(f"/products/{pid}", headers=admin_headers, json={"category_id": 999})
    ).status_code == 404


async def test_delete_product_is_soft(client, admin_headers, user_headers, catalog):
    pid = catalog["phone"]["id"]
    await client.post("/cart/items", headers=user_headers, json={"product_id": pid})
    assert (await client.delete(f"/products/{pid}", headers=admin_headers)).status_code == 204
    assert (await client.get(f"/products/{pid}")).status_code == 404
    assert (await client.get("/products")).json()["total"] == 2
    # Удалённый товар исчезает из корзины
    cart = (await client.get("/cart", headers=user_headers)).json()
    assert cart["items"]["total"] == 0
    assert (await client.delete(f"/products/{pid}", headers=admin_headers)).status_code == 404


# ---------- Отзывы и рейтинг ----------


async def test_reviews_and_rating(client, catalog, user_headers):
    pid = catalog["phone"]["id"]
    r = await client.post(
        f"/products/{pid}/reviews", headers=user_headers, json={"rating": 5, "text": "Отлично"}
    )
    assert r.status_code == 201 and r.json()["author"] == "buyer"
    # Повторный отзыв того же пользователя запрещён
    r = await client.post(f"/products/{pid}/reviews", headers=user_headers, json={"rating": 4})
    assert r.status_code == 409

    await register(client, "second")
    h2 = await login_headers(client, "second")
    await client.post(f"/products/{pid}/reviews", headers=h2, json={"rating": 2})

    product = (await client.get(f"/products/{pid}")).json()
    assert product["rating"] == 3.5 and product["reviews_count"] == 2
    assert len(product["latest_reviews"]) == 2

    r = await client.get(f"/products/{pid}/reviews", params={"min_rating": 4})
    assert r.json()["total"] == 1

    r = await client.get("/products", params={"min_rating": 3})
    assert [p["name"] for p in r.json()["items"]] == ["Телефон"]
    r = await client.get("/products", params={"sort": "rating"})
    assert r.json()["items"][0]["name"] == "Телефон"


@pytest.mark.parametrize("rating", [0, 6])
async def test_review_validation(client, catalog, user_headers, rating):
    r = await client.post(
        f"/products/{catalog['phone']['id']}/reviews", headers=user_headers, json={"rating": rating}
    )
    assert r.status_code == 422


async def test_review_requires_auth_and_existing_product(client, catalog, user_headers):
    pid = catalog["phone"]["id"]
    assert (await client.post(f"/products/{pid}/reviews", json={"rating": 5})).status_code == 401
    r = await client.post("/products/999/reviews", headers=user_headers, json={"rating": 5})
    assert r.status_code == 404
    assert (await client.get("/products/999/reviews")).status_code == 404


async def test_edit_and_delete_review_permissions(client, catalog, user_headers, admin_headers):
    pid = catalog["phone"]["id"]
    rid = (
        await client.post(f"/products/{pid}/reviews", headers=user_headers, json={"rating": 3})
    ).json()["id"]
    await register(client, "stranger")
    h2 = await login_headers(client, "stranger")

    assert (
        await client.patch(f"/reviews/{rid}", headers=h2, json={"rating": 1})
    ).status_code == 403
    r = await client.patch(
        f"/reviews/{rid}", headers=user_headers, json={"rating": 4, "text": "Лучше"}
    )
    assert r.json()["rating"] == 4 and r.json()["text"] == "Лучше"
    assert (await client.patch(f"/reviews/{rid}", headers=user_headers, json={})).status_code == 400
    assert (
        await client.patch("/reviews/999", headers=user_headers, json={"rating": 1})
    ).status_code == 404

    # Администратор может удалить любой отзыв (модерация)
    assert (await client.delete(f"/reviews/{rid}", headers=admin_headers)).status_code == 204
    assert (await client.delete(f"/reviews/{rid}", headers=user_headers)).status_code == 404
