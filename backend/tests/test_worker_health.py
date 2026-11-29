"""İşçi sağlık denetimi: son başarı anahtarlarının yaşı (MON-14)."""

from datetime import datetime, timedelta, timezone

import redis

from app import worker
from app.config import get_settings


def _set(name, at):
    redis.Redis.from_url(get_settings().redis_url).set(worker.LAST_SUCCESS_KEY.format(name=name), at.isoformat())


def test_health_ok_when_recent_and_fails_when_stale():
    now = datetime.now(timezone.utc)
    for name in worker.HEALTH_MAX_AGE:
        _set(name, now - timedelta(seconds=30))
    ok, lines = worker.health(now)
    assert ok and len(lines) == len(worker.HEALTH_MAX_AGE)
    _set("expire_dispatch_offers", now - timedelta(minutes=10))
    ok, lines = worker.health(now)
    assert not ok and any("expire_dispatch_offers" in line for line in lines)


def test_health_fails_when_never_ran():
    redis.Redis.from_url(get_settings().redis_url).delete(worker.LAST_SUCCESS_KEY.format(name="expire_dispatch_offers"))
    ok, lines = worker.health()
    assert not ok and any("hiç" in line for line in lines)
