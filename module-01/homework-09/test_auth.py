# Тесты сервиса аутентификации: pytest test_auth.py

import os
import tempfile

os.environ["DB_URL"] = f"sqlite:///{tempfile.mkdtemp()}/test.db"

from fastapi.testclient import TestClient  # noqa: E402

from main import app  # noqa: E402


def register_and_login(client, username, read_only):
    r = client.post(
        "/auth/register",
        json={"username": username, "password": "secret123", "read_only": read_only},
    )
    assert r.status_code == 201
    r = client.post("/auth/login", json={"username": username, "password": "secret123"})
    assert r.status_code == 200
    return r.json()


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_full_flow():
    with TestClient(app) as client:
        # Без токена доступа нет
        assert client.get("/students").status_code == 401
        assert client.get("/students", headers=auth("bad")).status_code == 401

        # Повторная регистрация и неверный пароль
        tokens = register_and_login(client, "editor", read_only=False)
        assert client.post(
            "/auth/register", json={"username": "editor", "password": "secret123"}
        ).status_code == 409
        assert client.post(
            "/auth/login", json={"username": "editor", "password": "wrong!!"}
        ).status_code == 401

        # Пользователь с правами на запись: полный CRUD
        h = auth(tokens["access_token"])
        assert client.get("/auth/me", headers=h).json()["read_only"] is False
        assert len(client.get("/students", headers=h).json()) > 0
        r = client.post(
            "/students",
            headers=h,
            json={"last_name": "Тест", "first_name": "Тест", "faculty": "ФПМИ",
                  "course": "Мат. Анализ", "grade": 90},
        )
        assert r.status_code == 201
        sid = r.json()["id"]
        assert client.patch(f"/students/{sid}", headers=h, json={"grade": 95}).status_code == 200

        # Пользователь только для чтения
        ro = register_and_login(client, "reader", read_only=True)
        hr = auth(ro["access_token"])
        assert client.get(f"/students/{sid}", headers=hr).json()["grade"] == 95
        assert client.get("/courses", headers=hr).status_code == 200
        assert client.patch(f"/students/{sid}", headers=hr, json={"grade": 1}).status_code == 403
        assert client.delete(f"/students/{sid}", headers=hr).status_code == 403

        # Refresh: новая пара токенов, старая перестаёт работать
        r = client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
        assert r.status_code == 200
        new = r.json()
        assert client.get("/students", headers=h).status_code == 401
        assert client.post(
            "/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
        ).status_code == 401
        h = auth(new["access_token"])
        assert client.delete(f"/students/{sid}", headers=h).status_code == 204

        # Logout: токены сессии больше не действуют
        assert client.post("/auth/logout", headers=h).status_code == 204
        assert client.get("/students", headers=h).status_code == 401
        assert client.post(
            "/auth/refresh", json={"refresh_token": new["refresh_token"]}
        ).status_code == 401
