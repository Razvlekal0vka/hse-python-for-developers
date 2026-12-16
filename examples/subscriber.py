"""Пример подписчика на события магазина (Redis pub/sub).

Запуск (при работающем Redis): python -m examples.subscriber
Выводит события order.created, order.status_changed, order.cancelled,
promotion.created — например, для отправки уведомлений покупателям.
"""

import asyncio
import json

from app.core.config import settings
from app.core.redis import EVENTS_CHANNEL, create_redis


async def main() -> None:
    redis = create_redis(settings.redis_url)
    pubsub = redis.pubsub()
    await pubsub.subscribe(EVENTS_CHANNEL)
    print(f"Слушаю канал {EVENTS_CHANNEL}...")
    async for message in pubsub.listen():
        if message["type"] == "message":
            print(json.loads(message["data"]))


if __name__ == "__main__":
    asyncio.run(main())
