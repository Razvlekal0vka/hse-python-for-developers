# Функциональные тесты сервиса аутентификации (ДЗ 11)
#
# Выбранные эндпоинты (для каждого — успешные сценарии и обработка ошибок):
#   1. POST /auth/register
#   2. POST /auth/login
#   3. GET  /auth/me
#   4. POST /auth/refresh
#   5. POST /auth/logout
# Дополнительно — защита эндпоинтов CRUD (/students) авторизацией.
#
# Запуск: pytest -v

from datetime import timedelta

import pytest

import database
from conftest import PASSWORD, bearer


# ---------- 1. POST /auth/register ----------

class TestRegister:
    def test_success(self, register, username):
        r = register(username)
        assert r.status_code == 201
        body = r.json()
        assert body["username"] == username
        assert isinstance(body["id"], int)
        # Пароль (и его хэш) в ответе не возвращается
        assert "password" not in body and "password_hash" not in body

    def test_read_only_by_default(self, client, username):
        r = client.post("/auth/register", json={"username": username, "password": PASSWORD})
        assert r.status_code == 201
        assert r.json()["read_only"] is True

    def test_duplicate_username(self, register, username):
        assert register(username).status_code == 201
        r = register(username)
        assert r.status_code == 409
        assert r.json()["detail"] == "Пользователь уже существует"

    @pytest.mark.parametrize(
        "payload",
        [
            {"username": "ab", "password": PASSWORD},  # слишком короткий логин
            {"username": "valid_name", "password": "123"},  # слишком короткий пароль
            {"username": "valid_name"},  # нет пароля
            {"password": PASSWORD},  # нет логина
        ],
    )
    def test_invalid_data(self, client, payload):
        assert client.post("/auth/register", json=payload).status_code == 422


# ---------- 2. POST /auth/login ----------

class TestLogin:
    def test_success(self, client, register, username):
        register(username)
        r = client.post("/auth/login", json={"username": username, "password": PASSWORD})
        assert r.status_code == 200
        body = r.json()
        assert body["token_type"] == "bearer"
        assert body["access_token"] and body["refresh_token"]
        assert body["access_token"] != body["refresh_token"]
        assert body["expires_in"] == 15 * 60

    def test_each_login_creates_new_session(self, client, register, username):
        register(username)
        creds = {"username": username, "password": PASSWORD}
        first = client.post("/auth/login", json=creds).json()
        second = client.post("/auth/login", json=creds).json()
        assert first["access_token"] != second["access_token"]
        # Обе сессии действуют одновременно
        assert client.get("/auth/me", headers=bearer(first["access_token"])).status_code == 200
        assert client.get("/auth/me", headers=bearer(second["access_token"])).status_code == 200

    def test_wrong_password(self, client, register, username):
        register(username)
        r = client.post("/auth/login", json={"username": username, "password": "wrong_pass"})
        assert r.status_code == 401
        assert r.json()["detail"] == "Неверный логин или пароль"

    def test_unknown_user(self, client):
        r = client.post("/auth/login", json={"username": "no_such_user", "password": PASSWORD})
        assert r.status_code == 401
        assert r.json()["detail"] == "Неверный логин или пароль"

    def test_missing_fields(self, client):
        assert client.post("/auth/login", json={"username": "someone"}).status_code == 422


# ---------- 3. GET /auth/me ----------

class TestMe:
    def test_success(self, client, tokens):
        r = client.get("/auth/me", headers=bearer(tokens["access_token"]))
        assert r.status_code == 200
        assert r.json()["username"] == tokens["username"]
        assert r.json()["read_only"] is False

    def test_without_token(self, client):
        r = client.get("/auth/me")
        assert r.status_code == 401
        assert r.json()["detail"] == "Требуется авторизация"
        assert r.headers["WWW-Authenticate"] == "Bearer"

    def test_invalid_token(self, client):
        r = client.get("/auth/me", headers=bearer("not-a-real-token"))
        assert r.status_code == 401
        assert r.json()["detail"] == "Токен недействителен или истёк"

    def test_refresh_token_is_not_access_token(self, client, tokens):
        r = client.get("/auth/me", headers=bearer(tokens["refresh_token"]))
        assert r.status_code == 401

    def test_expired_access_token(self, client, tokens, monkeypatch):
        # «Перематываем» время вперёд на 16 минут — access-токен живёт 15
        later = database._now() + timedelta(minutes=16)
        monkeypatch.setattr(database, "_now", lambda: later)
        r = client.get("/auth/me", headers=bearer(tokens["access_token"]))
        assert r.status_code == 401


# ---------- 4. POST /auth/refresh ----------

class TestRefresh:
    def test_success(self, client, tokens):
        r = client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
        assert r.status_code == 200
        new = r.json()
        assert new["access_token"] != tokens["access_token"]
        assert new["refresh_token"] != tokens["refresh_token"]
        assert client.get("/auth/me", headers=bearer(new["access_token"])).status_code == 200

    def test_old_pair_revoked_after_refresh(self, client, tokens):
        client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
        # Старый access-токен больше не действует
        assert client.get("/auth/me", headers=bearer(tokens["access_token"])).status_code == 401
        # Старый refresh-токен нельзя использовать повторно
        r = client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
        assert r.status_code == 401

    def test_works_after_access_expired(self, client, tokens, monkeypatch):
        # Через час access-токен истёк, а refresh (7 дней) ещё действует
        later = database._now() + timedelta(hours=1)
        monkeypatch.setattr(database, "_now", lambda: later)
        assert client.get("/auth/me", headers=bearer(tokens["access_token"])).status_code == 401
        r = client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
        assert r.status_code == 200

    def test_invalid_refresh_token(self, client):
        r = client.post("/auth/refresh", json={"refresh_token": "garbage"})
        assert r.status_code == 401
        assert r.json()["detail"] == "Refresh-токен недействителен или истёк"

    def test_expired_refresh_token(self, client, tokens, monkeypatch):
        later = database._now() + timedelta(days=8)
        monkeypatch.setattr(database, "_now", lambda: later)
        r = client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
        assert r.status_code == 401

    def test_missing_body(self, client):
        assert client.post("/auth/refresh", json={}).status_code == 422


# ---------- 5. POST /auth/logout ----------

class TestLogout:
    def test_success(self, client, tokens):
        h = bearer(tokens["access_token"])
        assert client.post("/auth/logout", headers=h).status_code == 204
        # После выхода токены сессии недействительны
        assert client.get("/auth/me", headers=h).status_code == 401
        r = client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
        assert r.status_code == 401

    def test_other_sessions_stay_active(self, client, tokens):
        creds = {"username": tokens["username"], "password": PASSWORD}
        other = client.post("/auth/login", json=creds).json()
        client.post("/auth/logout", headers=bearer(tokens["access_token"]))
        assert client.get("/auth/me", headers=bearer(other["access_token"])).status_code == 200

    def test_without_token(self, client):
        r = client.post("/auth/logout")
        assert r.status_code == 401
        assert r.json()["detail"] == "Требуется авторизация"

    def test_twice(self, client, tokens):
        h = bearer(tokens["access_token"])
        assert client.post("/auth/logout", headers=h).status_code == 204
        r = client.post("/auth/logout", headers=h)
        assert r.status_code == 401
        assert r.json()["detail"] == "Сессия не найдена"


# ---------- Доступ к остальным эндпоинтам ----------

class TestProtectedEndpoints:
    def test_students_require_auth(self, client):
        assert client.get("/students").status_code == 401

    def test_students_with_token(self, client, tokens):
        r = client.get("/students", headers=bearer(tokens["access_token"]))
        assert r.status_code == 200
        assert len(r.json()) > 0

    def test_read_only_user_cannot_modify(self, client, register, username):
        register(username, read_only=True)
        token = client.post(
            "/auth/login", json={"username": username, "password": PASSWORD}
        ).json()["access_token"]
        h = bearer(token)
        assert client.get("/courses", headers=h).status_code == 200
        r = client.patch("/students/1", headers=h, json={"grade": 50})
        assert r.status_code == 403
        assert r.json()["detail"] == "У пользователя права только на чтение"
