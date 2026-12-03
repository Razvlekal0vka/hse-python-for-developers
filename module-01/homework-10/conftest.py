# Общая настройка тестов: временная БД и Redis в памяти (fakeredis),
# чтобы тесты не трогали students.db и не требовали запущенного Redis.

import os
import tempfile

os.environ["DB_URL"] = f"sqlite:///{tempfile.mkdtemp()}/test.db"

import fakeredis  # noqa: E402
import pytest  # noqa: E402

from cache import cache  # noqa: E402


@pytest.fixture(autouse=True)
def fake_redis():
    cache.client = fakeredis.FakeRedis(decode_responses=True)
    yield cache.client
