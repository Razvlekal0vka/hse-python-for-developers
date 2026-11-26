# ДЗ 9 — Сервис аутентификации

CRUD-сервис студентов из ДЗ 7 + маршрутизатор `/auth`.
Авторизация по **user_token/refresh**, у части пользователей права **только на чтение**.

## Запуск

```bash
pip install -r requirements.txt
uvicorn main:app --reload
```

Swagger: http://127.0.0.1:8000/docs (кнопка **Authorize** — вставить `access_token`).

## Эндпоинты `/auth`

| Метод | Путь | Описание |
|---|---|---|
| POST | `/auth/register` | регистрация: `{"username", "password", "read_only": true}` |
| POST | `/auth/login` | вход, возвращает `access_token` (15 мин) и `refresh_token` (7 дней) |
| POST | `/auth/refresh` | новая пара токенов по `refresh_token` (старая пара аннулируется) |
| POST | `/auth/logout` | выход, сессия завершается (заголовок `Authorization: Bearer <access_token>`) |
| GET  | `/auth/me` | текущий пользователь |

Все остальные эндпоинты (`/students`, `/courses`, `/faculties`) без действующего
`access_token` возвращают **401**. Пользователь с `read_only: true` может выполнять
только GET-запросы, на изменения получает **403**.

Пароли хранятся как PBKDF2-хэш с солью, токены в БД — как SHA-256-хэши.

## Тесты

```bash
pytest test_auth.py
```
