# Тесты ДЗ 10: фоновые задачи и кеширование. Запуск: pytest
#
# TestClient выполняет фоновые задачи сразу после отправки ответа,
# поэтому их результат можно проверить следующим запросом.

from pathlib import Path

from fastapi.testclient import TestClient

from main import app

CSV = str(Path(__file__).with_name("students.csv"))


def login(client, username, read_only):
    client.post(
        "/auth/register",
        json={"username": username, "password": "secret123", "read_only": read_only},
    )
    r = client.post("/auth/login", json={"username": username, "password": "secret123"})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def count(client, h):
    return len(client.get("/students", headers=h, params={"limit": 500}).json())


def test_import_csv_background():
    with TestClient(app) as client:
        h = login(client, "importer", read_only=False)

        r = client.post("/students/import", headers=h, json={"csv_path": CSV, "replace": True})
        assert r.status_code == 202
        assert count(client, h) == 215

        # replace=False — записи добавляются к существующим
        r = client.post("/students/import", headers=h, json={"csv_path": CSV})
        assert r.status_code == 202
        assert count(client, h) == 430

        # Пользователи после импорта не удалились — токен по-прежнему действует
        assert client.get("/auth/me", headers=h).status_code == 200

        # Несуществующий файл
        r = client.post("/students/import", headers=h, json={"csv_path": "/nope.csv"})
        assert r.status_code == 400

        # read-only пользователю импорт запрещён
        ro = login(client, "importer_ro", read_only=True)
        assert client.post(
            "/students/import", headers=ro, json={"csv_path": CSV}
        ).status_code == 403


def test_delete_many_background():
    with TestClient(app) as client:
        h = login(client, "deleter", read_only=False)
        client.post("/students/import", headers=h, json={"csv_path": CSV, "replace": True})
        ids = [s["id"] for s in client.get("/students", headers=h, params={"limit": 3}).json()]

        r = client.post("/students/delete", headers=h, json={"ids": ids + [999999]})
        assert r.status_code == 202
        assert count(client, h) == 212
        for sid in ids:
            assert client.get(f"/students/{sid}", headers=h).status_code == 404

        # Пустой список — ошибка валидации
        assert client.post("/students/delete", headers=h, json={"ids": []}).status_code == 422


def test_cache_hit_and_invalidation(fake_redis):
    with TestClient(app) as client:
        h = login(client, "cacher", read_only=False)
        client.post("/students/import", headers=h, json={"csv_path": CSV, "replace": True})

        # Все эндпоинты чтения кешируются: первый запрос MISS, второй HIT
        sid = client.get("/students", headers=h, params={"limit": 1}).json()[0]["id"]
        course = client.get("/courses", headers=h).json()[0]
        fake_redis.flushall()
        for url in [
            "/students",
            f"/students/{sid}",
            "/courses",
            f"/courses/{course}/low-grades",
            "/faculties/ФПМИ/average",
            "/auth/me",
        ]:
            first = client.get(url, headers=h)
            second = client.get(url, headers=h)
            assert first.status_code == 200, url
            assert first.headers["X-Cache"] == "MISS", url
            assert second.headers["X-Cache"] == "HIT", url
            assert first.json() == second.json(), url

        # Разные параметры — разные ключи кеша
        assert client.get("/students", headers=h, params={"limit": 2}).headers["X-Cache"] == "MISS"

        # Данные в кеше действительно лежат в Redis
        assert any(k.startswith("cache:v") for k in fake_redis.keys("*"))

        # Изменение данных сбрасывает кеш и новый ответ содержит изменения
        client.patch(f"/students/{sid}", headers=h, json={"grade": 77})
        r = client.get(f"/students/{sid}", headers=h)
        assert r.headers["X-Cache"] == "MISS"
        assert r.json()["grade"] == 77

        # Фоновое удаление тоже сбрасывает кеш
        client.get("/students", headers=h)
        client.post("/students/delete", headers=h, json={"ids": [sid]})
        assert client.get(f"/students/{sid}", headers=h).status_code == 404


def test_works_without_redis():
    """Если Redis недоступен, сервис отвечает без кеша"""
    import redis

    from cache import cache

    cache.client = redis.Redis(port=1, socket_connect_timeout=0.2)  # заведомо закрытый порт
    with TestClient(app) as client:
        h = login(client, "noredis", read_only=False)
        r = client.get("/courses", headers=h)
        assert r.status_code == 200
        assert r.headers["X-Cache"] == "MISS"
