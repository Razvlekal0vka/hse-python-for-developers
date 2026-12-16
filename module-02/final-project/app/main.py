"""Точка входа FastAPI-приложения «Интернет-магазин»."""

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import auth, catalog, shop, users
from app.core.config import settings
from app.db.session import SessionLocal
from app.seed import run_migrations, seed
from app.services.errors import ServiceError

logging.basicConfig(level=logging.INFO)

API_PREFIX = "/api/v1"
FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


@asynccontextmanager
async def lifespan(app: FastAPI):
    # БД разворачивается автоматически при первом запуске:
    # миграции Alembic + администратор и демо-данные
    if settings.auto_migrate:
        await asyncio.to_thread(run_migrations)
    async with SessionLocal() as session:
        await seed(session)
    yield


app = FastAPI(
    title=settings.app_name,
    description="Бэкенд интернет-магазина: каталог, отзывы, корзина, "
    "избранное, заказы, акции и рекомендации.",
    version="1.0.0",
    lifespan=lifespan,
)


@app.exception_handler(ServiceError)
async def service_error_handler(_: Request, exc: ServiceError) -> JSONResponse:
    """Ошибки бизнес-логики -> HTTP-ответ с понятным сообщением."""
    headers = {"WWW-Authenticate": "Bearer"} if exc.status_code == 401 else None
    return JSONResponse(
        status_code=exc.status_code, content={"detail": exc.detail}, headers=headers
    )


@app.get("/health", tags=["health"])
async def health():
    return {"status": "ok"}


for module in (auth, users, catalog, shop):
    app.include_router(module.router, prefix=API_PREFIX)

# Фронтенд-витрина (статические файлы) отдаётся тем же сервером с корня сайта.
# Монтируется последним, чтобы не перекрывать /api/v1, /docs и /health.
if FRONTEND_DIR.is_dir():
    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
