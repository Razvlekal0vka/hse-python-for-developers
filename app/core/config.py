"""Настройки приложения: читаются из переменных окружения или файла .env."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Все параметры сервиса в одном месте."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "Online Shop API"

    # По умолчанию — локальная SQLite; в Docker — PostgreSQL
    database_url: str = "sqlite+aiosqlite:///./shop.db"
    # "fake://" — Redis в памяти (fakeredis), удобно для локального запуска
    redis_url: str = "redis://localhost:6379/0"

    # JWT
    secret_key: str = "change-me-in-production-to-a-long-random-string"
    jwt_algorithm: str = "HS256"
    access_token_ttl_minutes: int = 15
    refresh_token_ttl_days: int = 7

    # Хэширование паролей (PBKDF2-SHA256)
    password_hash_iterations: int = 200_000

    # Защита от перебора паролей (счётчик неудачных попыток в Redis)
    login_max_attempts: int = 5
    login_block_seconds: int = 300

    # Администратор, создаваемый при первом запуске
    admin_login: str = "admin"
    admin_password: str = "admin12345"
    admin_email: str = "admin@example.com"

    # При старте: применить миграции Alembic и заполнить БД демо-данными
    auto_migrate: bool = True
    seed_demo_data: bool = True


settings = Settings()
