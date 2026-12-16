"""Хэширование паролей и работа с JWT-токенами."""

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import jwt

from app.core.config import settings

ACCESS = "access"
REFRESH = "refresh"


class TokenError(Exception):
    """Токен поддельный, истёк или другого типа."""


def hash_password(password: str) -> str:
    """PBKDF2-SHA256 с солью. Формат: pbkdf2_sha256$итерации$соль$хэш."""
    salt = secrets.token_hex(16)
    iterations = settings.password_hash_iterations
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), iterations)
    return f"pbkdf2_sha256${iterations}${salt}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, iterations, salt, expected = stored.split("$")
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode(), bytes.fromhex(salt), int(iterations)
        )
    except ValueError:
        return False
    return secrets.compare_digest(digest.hex(), expected)


def _encode(payload: dict, ttl: timedelta) -> str:
    now = datetime.now(UTC)
    payload = {**payload, "iat": now, "exp": now + ttl}
    return jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)


def create_access_token(user_id: int, role: str) -> str:
    ttl = timedelta(minutes=settings.access_token_ttl_minutes)
    return _encode({"sub": str(user_id), "role": role, "type": ACCESS}, ttl)


def create_refresh_token(user_id: int) -> tuple[str, str]:
    """Возвращает (токен, jti). jti сохраняется в Redis до истечения токена."""
    jti = uuid.uuid4().hex
    ttl = timedelta(days=settings.refresh_token_ttl_days)
    return _encode({"sub": str(user_id), "jti": jti, "type": REFRESH}, ttl), jti


def decode_token(token: str, expected_type: str) -> dict:
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[settings.jwt_algorithm])
    except jwt.PyJWTError as exc:
        raise TokenError(str(exc)) from exc
    if payload.get("type") != expected_type:
        raise TokenError("Неверный тип токена")
    return payload
