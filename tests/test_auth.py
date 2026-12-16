"""Регистрация, вход, обновление токена, выход, смена пароля, профиль."""

import pytest

from app.core import security
from tests.conftest import PASSWORD, login_headers, register


async def test_register_success(client):
    r = await register(client, "alice")
    assert r.status_code == 201
    body = r.json()
    assert body["login"] == "alice" and body["role"] == "user"
    assert "password" not in body and "password_hash" not in body


async def test_register_duplicate_login_and_email(client):
    await register(client, "alice")
    assert (await register(client, "alice")).status_code == 409
    r = await client.post(
        "/auth/register",
        json={
            "first_name": "A",
            "last_name": "B",
            "login": "other",
            "email": "alice@example.com",
            "password": PASSWORD,
        },
    )
    assert r.status_code == 409


@pytest.mark.parametrize(
    "field, value",
    [
        ("login", "ab"),  # слишком короткий
        ("login", "bad login!"),  # недопустимые символы
        ("email", "not-an-email"),
        ("password", "short"),
        ("first_name", ""),
    ],
)
async def test_register_validation(client, field, value):
    data = {
        "first_name": "A",
        "last_name": "B",
        "login": "valid",
        "email": "v@example.com",
        "password": PASSWORD,
        field: value,
    }
    assert (await client.post("/auth/register", json=data)).status_code == 422


async def test_login_and_me(client):
    await register(client, "alice")
    r = await client.post("/auth/login", json={"login": "alice", "password": PASSWORD})
    assert r.status_code == 200
    tokens = r.json()
    assert tokens["token_type"] == "bearer"
    me = await client.get(
        "/users/me", headers={"Authorization": f"Bearer {tokens['access_token']}"}
    )
    assert me.json()["login"] == "alice"


async def test_login_wrong_password_and_unknown_user(client):
    await register(client, "alice")
    r = await client.post("/auth/login", json={"login": "alice", "password": "wrongpass"})
    assert r.status_code == 401
    r = await client.post("/auth/login", json={"login": "ghost", "password": PASSWORD})
    assert r.status_code == 401


async def test_login_brute_force_protection(client):
    await register(client, "alice")
    for _ in range(5):
        await client.post("/auth/login", json={"login": "alice", "password": "wrongpass"})
    r = await client.post("/auth/login", json={"login": "alice", "password": PASSWORD})
    assert r.status_code == 429


async def test_refresh_rotates_tokens(client):
    await register(client, "alice")
    tokens = (
        await client.post("/auth/login", json={"login": "alice", "password": PASSWORD})
    ).json()
    r = await client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert r.status_code == 200
    assert r.json()["refresh_token"] != tokens["refresh_token"]
    # Старый refresh-токен повторно не принимается
    r = await client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert r.status_code == 401


async def test_refresh_rejects_garbage_and_access_token(client):
    await register(client, "alice")
    tokens = (
        await client.post("/auth/login", json={"login": "alice", "password": PASSWORD})
    ).json()
    assert (
        await client.post("/auth/refresh", json={"refresh_token": "garbage"})
    ).status_code == 401
    r = await client.post("/auth/refresh", json={"refresh_token": tokens["access_token"]})
    assert r.status_code == 401


async def test_logout_revokes_refresh_token(client):
    await register(client, "alice")
    tokens = (
        await client.post("/auth/login", json={"login": "alice", "password": PASSWORD})
    ).json()
    r = await client.post("/auth/logout", json={"refresh_token": tokens["refresh_token"]})
    assert r.status_code == 204
    r = await client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert r.status_code == 401
    assert (await client.post("/auth/logout", json={"refresh_token": "bad"})).status_code == 401


async def test_change_password(client):
    await register(client, "alice")
    tokens = (
        await client.post("/auth/login", json={"login": "alice", "password": PASSWORD})
    ).json()
    h = {"Authorization": f"Bearer {tokens['access_token']}"}

    r = await client.post(
        "/auth/change-password",
        headers=h,
        json={"old_password": "wrongpass", "new_password": "newpassword1"},
    )
    assert r.status_code == 401
    r = await client.post(
        "/auth/change-password",
        headers=h,
        json={"old_password": PASSWORD, "new_password": PASSWORD},
    )
    assert r.status_code == 422
    r = await client.post(
        "/auth/change-password",
        headers=h,
        json={"old_password": PASSWORD, "new_password": "newpassword1"},
    )
    assert r.status_code == 204

    # Старые refresh-токены отозваны, вход — только с новым паролем
    r = await client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert r.status_code == 401
    r = await client.post("/auth/login", json={"login": "alice", "password": PASSWORD})
    assert r.status_code == 401
    await login_headers(client, "alice", "newpassword1")


async def test_protected_endpoint_requires_valid_token(client):
    assert (await client.get("/users/me")).status_code == 401
    r = await client.get("/users/me", headers={"Authorization": "Bearer nonsense"})
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"] == "Bearer"
    # Токен удалённого (несуществующего) пользователя
    token = security.create_access_token(999, "user")
    r = await client.get("/users/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401


async def test_update_profile(client, user_headers):
    r = await client.patch("/users/me", headers=user_headers, json={"first_name": "Пётр"})
    assert r.status_code == 200 and r.json()["first_name"] == "Пётр"
    assert (await client.patch("/users/me", headers=user_headers, json={})).status_code == 400
    await register(client, "other")
    r = await client.patch("/users/me", headers=user_headers, json={"email": "other@example.com"})
    assert r.status_code == 409


async def test_admin_user_management(client, admin_headers, user_headers):
    # Обычный пользователь не видит список пользователей
    assert (await client.get("/users", headers=user_headers)).status_code == 403
    r = await client.get("/users", headers=admin_headers, params={"role": "user"})
    assert r.status_code == 200 and r.json()["total"] == 1
    buyer_id = r.json()["items"][0]["id"]

    r = await client.patch(f"/users/{buyer_id}/role", headers=admin_headers, json={"role": "admin"})
    assert r.json()["role"] == "admin"
    assert (
        await client.patch("/users/1/role", headers=admin_headers, json={"role": "user"})
    ).status_code == 400
    assert (
        await client.patch("/users/999/role", headers=admin_headers, json={"role": "user"})
    ).status_code == 404


def test_password_hashing():
    stored = security.hash_password("secret")
    assert security.verify_password("secret", stored)
    assert not security.verify_password("other", stored)
    assert not security.verify_password("secret", "broken-hash")
