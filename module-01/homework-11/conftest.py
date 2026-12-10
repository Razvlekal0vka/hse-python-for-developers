# Общие фикстуры для тестов сервиса аутентификации
#
# Тесты работают с временной SQLite-базой, поэтому students.db не меняется.

import os
import tempfile
import uuid

os.environ["DB_URL"] = f"sqlite:///{tempfile.mkdtemp()}/test.db"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from main import app  # noqa: E402

PASSWORD = "secret123"


@pytest.fixture(scope="session")
def client():
    """Клиент приложения (с запуском lifespan — база наполняется из students.csv)"""
    with TestClient(app) as c:
        yield c


@pytest.fixture
def username():
    """Уникальный логин, чтобы тесты не мешали друг другу"""
    return f"user_{uuid.uuid4().hex[:8]}"


@pytest.fixture
def register(client):
    """Регистрирует пользователя и возвращает ответ сервера"""

    def _register(username, password=PASSWORD, read_only=True):
        return client.post(
            "/auth/register",
            json={"username": username, "password": password, "read_only": read_only},
        )

    return _register


@pytest.fixture
def tokens(client, register, username):
    """Зарегистрированный и вошедший пользователь: пара токенов + логин"""
    register(username, read_only=False)
    r = client.post("/auth/login", json={"username": username, "password": PASSWORD})
    assert r.status_code == 200
    return {**r.json(), "username": username}


def bearer(token):
    return {"Authorization": f"Bearer {token}"}
