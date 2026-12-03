# ДЗ 10 — Фоновые задачи и кеширование

Сервис студентов из ДЗ 7 (CRUD) и ДЗ 9 (аутентификация) с новыми возможностями:
фоновые задачи через **FastAPI BackgroundTasks** и кеширование ответов в **Redis**.

## Запуск

```bash
pip install -r requirements.txt
docker compose up -d          # Redis на localhost:6379 (или: brew install redis && redis-server)
uvicorn main:app --reload
```

Swagger: http://127.0.0.1:8000/docs. Сначала зарегистрируйтесь (`/auth/register` с
`"read_only": false`), войдите (`/auth/login`) и нажмите **Authorize**, вставив `access_token`.

Адрес Redis задаётся переменной `REDIS_URL` (по умолчанию `redis://localhost:6379/0`),
время жизни кеша — `CACHE_TTL` в секундах (по умолчанию 60).

## Шаг 1. Наполнение БД из csv-файла (фоновая задача)

`POST /students/import`

```json
{"csv_path": "students.csv", "replace": false}
```

- `csv_path` — путь к csv-файлу на сервере (колонки: Фамилия, Имя, Факультет, Курс, Оценка);
- `replace` — `true`: перед загрузкой удалить всех студентов, `false`: добавить к существующим.

Эндпоинт сразу отвечает `202 Accepted`, сама загрузка выполняется в фоне
(`import_csv_task`), результат пишется в лог.

## Шаг 2. Удаление записей по списку (фоновая задача)

`POST /students/delete`

```json
{"ids": [1, 2, 3]}
```

Ответ — `202 Accepted`, удаление выполняется в фоне (`delete_students_task`).

Оба эндпоинта изменяют данные, поэтому доступны только пользователям с правами на запись.

## Шаг 3. Кеширование в Redis

Кешируются все эндпоинты, возвращающие данные:
`GET /students`, `GET /students/{id}`, `GET /courses`, `GET /courses/{course}/low-grades`,
`GET /faculties/{faculty}/average`, `GET /auth/me`.

- Ключ кеша — путь запроса + параметры, значение — JSON ответа, TTL — `CACHE_TTL`.
- Заголовок ответа `X-Cache: HIT` / `MISS` показывает, взят ли ответ из кеша.
- Любое изменение данных (создание, изменение, удаление, фоновые импорт и удаление)
  сбрасывает кеш: увеличивается версия `cache:version`, и старые ключи больше не используются.
- Если Redis недоступен, сервис продолжает работать без кеша.

## Тесты

```bash
pytest
```

Тесты используют временную БД и `fakeredis`, запущенный Redis для них не нужен.
