"""Redis: хранилище refresh-токенов (TTL-таймеры), счётчик попыток входа
и публикация событий магазина (pub/sub).
"""

import json

from redis.asyncio import Redis

from app.core.config import settings

EVENTS_CHANNEL = "shop.events"


def create_redis(url: str) -> Redis:
    """url "fake://" — Redis в памяти (для локального запуска без Redis)."""
    if url.startswith("fake://"):
        from fakeredis import FakeAsyncRedis

        return FakeAsyncRedis(decode_responses=True)
    return Redis.from_url(url, decode_responses=True)


redis_client = create_redis(settings.redis_url)


async def get_redis() -> Redis:
    """Зависимость FastAPI (в тестах подменяется на fakeredis)."""
    return redis_client


async def publish_event(redis: Redis, event: str, payload: dict) -> None:
    """Публикует событие в канал shop.events (см. examples/subscriber.py)."""
    message = json.dumps({"event": event, **payload}, ensure_ascii=False)
    await redis.publish(EVENTS_CHANNEL, message)
