# Интернет-магазин — бэкенд (итоговый проект)

Итоговый проект по дисциплине «Язык Python для разработчиков», тема №1 «Интернет-магазин».
REST API на **FastAPI** с асинхронными эндпоинтами: каталог с фильтрами, отзывы и рейтинг,
корзина, оформление заказов, рекламные акции со скидками, регистрация и вход по JWT-токенам.
Сверх задания сделаны избранное, история просмотров, рекомендации и другие функции (см. ниже).

**Стек:** Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0 (async), Alembic, PostgreSQL
(SQLite для локального запуска), Redis (refresh-токены с TTL, защита от перебора паролей,
pub/sub-события), Pytest, Docker Compose.

## Быстрый старт (Docker Compose)

Работает одинаково на **macOS, Windows и Linux**. Нужен Docker:
- **macOS / Windows** — [Docker Desktop](https://www.docker.com/products/docker-desktop/)
  (на Windows с включённым WSL 2, Docker Desktop предложит это при установке);
- **Linux** — Docker Engine и плагин Compose (`docker compose version` должен работать).

```bash
cd module-02/final-project
docker compose up --build
```

- Витрина (фронтенд): http://localhost:8000/
- API: http://localhost:8000/api/v1
- Swagger UI: http://localhost:8000/docs
- Администратор по умолчанию: `admin` / `admin12345` (меняется переменными `ADMIN_LOGIN`, `ADMIN_PASSWORD`)

При **первом запуске** база данных разворачивается автоматически: сервис применяет миграции
Alembic (`alembic upgrade head`), создаёт администратора и наполняет каталог демо-товарами и
акцией. Повторные запуски ничего не дублируют.

## Локальный запуск без Docker

Нужен Python 3.12. База — SQLite-файл, Redis — в памяти (`fake://`), больше ничего ставить не нужно.

**macOS / Linux:**
```bash
cd module-02/final-project
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload
```

**Windows (PowerShell):**
```powershell
cd module-02\final-project
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
uvicorn app.main:app --reload
```
Если PowerShell запрещает запуск скрипта активации, один раз выполните
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

Если порт 8000 занят, запустите на другом: `uvicorn app.main:app --port 8001`
(для Docker — поменяйте левую часть `"8000:8000"` в `docker-compose.yml`).

## Тесты

```bash
pytest                         # модульные/функциональные тесты + E2E
pytest --cov                   # с отчётом о покрытии
flake8                         # проверка PEP8
```

- `tests/` — 48 функциональных тестов: все эндпоинты, бизнес-логика, валидация,
  граничные условия, права доступа, SQL-инъекция в поиске. Каждый тест — на чистой БД,
  Redis подменяется на fakeredis.
- `examples/e2e_test.py` — **E2E-тест** полного сценария: старт сервиса (миграции + сиды) →
  вход администратора → товар и акция → регистрация покупателя → поиск → избранное → корзина →
  заказ → отзыв → смена статусов заказа → рекомендации → refresh → смена пароля.
  Можно запустить и против работающего контейнера:
  `E2E_BASE_URL=http://localhost:8000 pytest examples/e2e_test.py`
  (Windows PowerShell: `$env:E2E_BASE_URL="http://localhost:8000"; pytest examples/e2e_test.py`)
- **Покрытие кода тестами — 99%** (`pytest --cov`).

## Структура проекта

```
final-project/
├── app/
│   ├── main.py            # приложение FastAPI, обработчик ошибок, автоподготовка БД
│   ├── seed.py            # миграции + администратор и демо-данные при первом запуске
│   ├── api/
│   │   ├── deps.py        # зависимости: сессия БД, Redis, текущий пользователь, права
│   │   └── routes/        # эндпоинты: auth, users, catalog, shop
│   ├── core/              # настройки, JWT и пароли, Redis (токены, pub/sub)
│   ├── db/                # базовый класс моделей, асинхронный движок и сессии
│   ├── models/            # модели SQLAlchemy
│   ├── schemas/           # схемы Pydantic (валидация входа и формат ответов)
│   └── services/          # бизнес-логика (не зависит от HTTP)
├── alembic/               # миграции
├── tests/                 # функциональные тесты Pytest
├── examples/              # E2E-тест и пример подписчика на события Redis
├── Dockerfile, docker-compose.yml, requirements.txt, .env.example
```

## Модель данных (3НФ)

| Таблица | Поля | Связи и ограничения |
|---|---|---|
| `users` | id, first_name, last_name, login, email, password_hash, role (`admin`/`user`), created_at | login и email уникальны |
| `categories` | id, name | name уникально |
| `products` | id, name, description, price, stock, category_id, is_active, created_at | FK → categories (RESTRICT); price > 0, stock ≥ 0 |
| `reviews` | id, product_id, user_id, rating, text, created_at | FK → products, users; rating 1–5; один отзыв от пользователя на товар |
| `cart_items` | id, user_id, product_id, quantity, added_at | FK → users, products; уникальная пара (user, product); quantity > 0 |
| `wishlist_items` | id, user_id, product_id, added_at | избранное; уникальная пара (user, product) |
| `orders` | id, user_id, status, recipient_name, phone, address, comment, created_at, updated_at | FK → users; статус из перечисления |
| `order_items` | id, order_id, product_id, quantity, unit_price | FK → orders (CASCADE), products (RESTRICT) |
| `promotions` | id, title, description, discount_percent, starts_at, ends_at, created_at | скидка 1–90 %; ends_at > starts_at |
| `promotion_products` | promotion_id, product_id | связь «многие ко многим», составной PK |
| `product_views` | id, user_id, product_id, viewed_at | история просмотров, индекс (user_id, viewed_at) |

Почему это 3НФ:
- **рейтинг товара не хранится** в `products`: он вычисляется агрегатом по `reviews`, поэтому
  не может разойтись с отзывами;
- **сумма заказа не хранится**, она считается по позициям;
- `order_items.unit_price` — цена **на момент покупки** (с учётом скидки). Это свойство позиции
  заказа, а не товара, поэтому транзитивной зависимости нет, а история заказов не меняется
  при изменении цены;
- связь акций с товарами вынесена в отдельную таблицу `promotion_products`.

## API (`/api/v1`)

Документация со всеми схемами — в Swagger (`/docs`). 🔒 — нужен токен, 👑 — только администратор.

| Раздел | Эндпоинты |
|---|---|
| **Аутентификация** | `POST /auth/register`, `POST /auth/login`, `POST /auth/refresh`, `POST /auth/logout`, 🔒 `POST /auth/change-password` |
| **Профиль** | 🔒 `GET/PATCH /users/me`, 🔒 `GET/DELETE /users/me/history`, 🔒 `GET /users/me/recommendations`, 👑 `GET /users`, 👑 `PATCH /users/{id}/role` |
| **Главная** | `GET /home` — действующие акции, топ по рейтингу, новинки |
| **Категории** | `GET /categories`, `GET /categories/{id}`, 👑 `POST`, `PATCH`, `DELETE` |
| **Товары** | `GET /products` (фильтры, сортировка, пагинация), `GET /products/{id}` (страница товара + последние отзывы), 👑 `POST`, `PATCH`, `DELETE` |
| **Отзывы** | `GET /products/{id}/reviews`, 🔒 `POST /products/{id}/reviews`, 🔒 `PATCH/DELETE /reviews/{id}` (автор или администратор) |
| **Корзина** | 🔒 `GET /cart` (пагинация, фильтр по категории, итоги), 🔒 `POST /cart/items`, 🔒 `PATCH/DELETE /cart/items/{product_id}`, 🔒 `DELETE /cart` |
| **Избранное** | 🔒 `GET /wishlist`, 🔒 `POST /wishlist`, 🔒 `DELETE /wishlist/{product_id}`, 🔒 `POST /wishlist/{product_id}/to-cart` |
| **Заказы** | 🔒 `POST /orders` (из корзины), 🔒 `GET /orders` (фильтр по статусу), 🔒 `GET /orders/{id}`, 🔒 `POST /orders/{id}/cancel`, 👑 `PATCH /orders/{id}/status` |
| **Акции** | `GET /promotions` (действующие), `GET /promotions/{id}`, 👑 `GET /promotions/all`, 👑 `POST`, `PATCH`, `DELETE` |

Фильтры каталога `GET /products`: `search`, `category_id`, `min_price`, `max_price`,
`min_rating`, `in_stock`, `sort` (`newest`, `price_asc`, `price_desc`, `rating`, `name`),
пагинация `page`, `size`. Ответ со списком — `{items, total, page, size, pages}`.

## Безопасность

- Пароли хранятся как **PBKDF2-SHA256** с солью.
- **JWT**: короткоживущий access-токен (15 мин) и refresh-токен (7 дней). Refresh-токены
  лежат в Redis с TTL. Это позволяет **отзывать** их при выходе, обновлении (ротация,
  повторное использование запрещено) и смене пароля (завершаются все сессии).
- **Защита от перебора паролей**: после 5 неудачных попыток вход блокируется на 5 минут
  (счётчик с таймером в Redis) → `429`.
- **Роли**: `admin` управляет каталогом, акциями, статусами заказов и ролями пользователей;
  `user` работает только со своими корзиной, заказами и отзывами.
- **SQL-инъекции** невозможны: все запросы строятся через SQLAlchemy с параметрами
  (есть тест с инъекцией в поиске).
- Все входные данные валидируются Pydantic. Ошибки возвращаются с корректными кодами:
  `400`, `401`, `403`, `404`, `409`, `422`, `429`.

## Бизнес-логика

- **Скидки**: к товару применяется максимальная скидка из действующих акций. Акция без
  товаров действует на весь каталог. В ответах есть `price`, `final_price` и `discount_percent`.
- **Оформление заказа** идёт одной транзакцией: проверка остатков, блокировка строк товаров
  (`SELECT … FOR UPDATE`), фиксация цен со скидкой, списание со склада, очистка корзины.
- **Статусы заказа**: `new → paid → shipped → delivered`, отмена возможна из `new`/`paid`.
  Недопустимые переходы дают `409`, при отмене товар возвращается на склад.
- **Мягкое удаление товара**: товар скрывается из каталога, корзин и избранного,
  но остаётся в истории заказов.

## Дополнительный функционал (сверх задания)

1. **Избранное (вишлист)** с переносом товара в корзину одной командой.
2. **История просмотров** и **рекомендации** (ИИ-функция из задания): вес категорий
   по истории (недавние просмотры весят больше) → непросмотренные товары этих категорий
   по рейтингу → добор популярными.
3. **Главная страница** одним запросом: акции, топ по рейтингу, новинки.
4. **Акции со скидками**, которые сразу влияют на цены в каталоге, корзине и заказах.
5. **Жизненный цикл заказа** со статусами, отменой и возвратом товара на склад.
6. **События в Redis pub/sub** (`order.created`, `order.status_changed`,
   `order.cancelled`, `promotion.created`) — основа для уведомлений;
   подписчик-пример: `python -m examples.subscriber`.
7. **Защита от перебора паролей**, отзыв токенов, управление ролями администратором.
8. **Модерация отзывов** администратором, фильтр отзывов по оценке.
9. **Автоподготовка БД** при первом старте: миграции, администратор, демо-каталог.

## Фронтенд: витрина «Отдел снабжения»

Папка `frontend/` — одностраничная витрина в фирменном стиле FolloTeam: тёмная тема,
сигнальный оранжевый, шрифты Fira Sans Condensed и JetBrains Mono (лежат локально, лицензия OFL).
Здесь подписчики видят, что изготавливает команда и что можно получить на выставках и мероприятиях.
Сборка не нужна: чистые HTML, CSS и ES-модули. FastAPI отдаёт фронтенд с корня того же сервера,
поэтому после запуска достаточно открыть `http://localhost:8000/`. Swagger доступен на `/docs`.

| Экран | Что делает | Эндпоинты |
|---|---|---|
| Витрина `#/` | акции, рекомендации, каталог с фильтрами, сортировкой и пагинацией | `/home`, `/categories`, `/products`, `/users/me/recommendations` |
| Позиция `#/item/:id` | описание, цена со скидкой, количество, отзывы | `/products/{id}`, `/products/{id}/reviews`, `/reviews/{id}` |
| Заявка `#/request` | корзина, итоги и скидка, оформление; без входа — корзина гостя в `localStorage` | `/cart`, `/cart/items`, `/orders` |
| Кабинет `#/cabinet/…` | пропуск и профиль, смена пароля, заявки с отменой, избранное, история, рекомендации | `/users/me`, `/auth/change-password`, `/orders`, `/wishlist`, `/users/me/history` |
| Склад `#/admin/…` (только admin) | CRUD позиций и разделов, выдача заявок по статусам, акции, роли | `/products`, `/categories`, `/orders/{id}/status`, `/promotions`, `/users` |

**Корзина в localStorage** (доп. функция из задания): гость собирает заявку без регистрации.
Она хранится в браузере и переживает перезагрузку страницы, а цены и остатки при открытии
подтягиваются из API. После входа или регистрации позиции автоматически переносятся
в корзину пользователя на сервере (`POST /cart/items`), а снятые с выдачи пропускаются.

Access- и refresh-токены хранятся в `localStorage`. Когда access-токен истекает, клиент сам
обновляет его через `/auth/refresh` и повторяет запрос. Всё, что приходит из API, экранируется
перед вставкой в HTML (защита от XSS).

## Переменные окружения

| Переменная | По умолчанию | Описание |
|---|---|---|
| `DATABASE_URL` | `sqlite+aiosqlite:///./shop.db` | в Docker — PostgreSQL |
| `REDIS_URL` | `redis://localhost:6379/0` | `fake://` — Redis в памяти |
| `SECRET_KEY` | — | ключ подписи JWT (обязательно сменить в продакшене) |
| `ADMIN_LOGIN`, `ADMIN_PASSWORD`, `ADMIN_EMAIL` | `admin`, `admin12345` | администратор при первом запуске |
| `SEED_DEMO_DATA` | `true` | наполнить пустой каталог демо-данными |
| `AUTO_MIGRATE` | `true` | применять миграции при старте |
