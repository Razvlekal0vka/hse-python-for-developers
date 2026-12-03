# Кеширование ответов в Redis
#
# Ключ кеша: "cache:v<версия>:<путь запроса>?<параметры>".
# При любом изменении данных версия увеличивается (INCR), и все старые ключи
# сразу перестают использоваться, а затем удаляются Redis по истечении TTL.
# Если Redis недоступен, сервис продолжает работать без кеша.

import json
import logging
import os
from typing import Any, Callable, Tuple

import redis
from redis.exceptions import RedisError


REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
CACHE_TTL = int(os.environ.get("CACHE_TTL", "60"))  # секунды
VERSION_KEY = "cache:version"

logger = logging.getLogger("cache")


class Cache:
    def __init__(self, client: "redis.Redis", ttl: int = CACHE_TTL) -> None:
        self.client = client
        self.ttl = ttl

    def _full_key(self, key: str) -> str:
        version = self.client.get(VERSION_KEY) or 0
        return f"cache:v{int(version)}:{key}"

    def get_or_set(self, key: str, loader: Callable[[], Any]) -> Tuple[Any, bool]:
        """Значение из кеша или результат loader(). Второй элемент — было ли попадание"""
        try:
            full_key = self._full_key(key)
            raw = self.client.get(full_key)
            if raw is not None:
                return json.loads(raw), True
        except RedisError as exc:
            logger.warning("Redis недоступен, работаем без кеша: %s", exc)
            return loader(), False

        value = loader()
        try:
            self.client.setex(full_key, self.ttl, json.dumps(value, ensure_ascii=False))
        except RedisError as exc:
            logger.warning("Не удалось записать в кеш: %s", exc)
        return value, False

    def invalidate(self) -> None:
        """Сбрасывает весь кеш данных (вызывается после любого изменения)"""
        try:
            self.client.incr(VERSION_KEY)
        except RedisError as exc:
            logger.warning("Не удалось сбросить кеш: %s", exc)


cache = Cache(
    redis.Redis.from_url(
        REDIS_URL,
        decode_responses=True,
        socket_connect_timeout=1,
        socket_timeout=1,
    )
)
