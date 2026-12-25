"""ARQ worker: `arq app.worker.WorkerSettings`"""

from __future__ import annotations

import json
import logging
import os
import traceback
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID

import redis
from arq import cron
from arq.connections import RedisSettings

from app.config import get_settings
from app.db import SessionLocal
from app import retention
from app.services import incidents, jobs

log = logging.getLogger(__name__)


# MON-14: her işin son başarılı çalışma zamanı (ISO, UTC). İzleme bu anahtarın yaşına göre alarm kurar
# (ör. saatlik iş için 2 saatten eski). Anahtar süresizdir; iş hiç başarmazsa eski değer kalır.
LAST_SUCCESS_KEY = "worker:last_success:{name}"


def _mark_success(name: str, at: datetime) -> None:
    from app.services import quotes  # Redis bağlantısı zaman aşımlı ve paylaşımlı (REV-B-2)

    try:
        quotes._redis().set(LAST_SUCCESS_KEY.format(name=name), at.isoformat())
    except redis.RedisError as exc:
        log.warning("son başarılı çalışma yazılamadı (%s): %s", name, type(exc).__name__)


def _frames(exc: BaseException, limit: int = 8) -> str:
    """REV-C-8: hatanın kod konumu (dosya:satır işlev), en içteki `limit` çerçeve. İleti ve yerel değişkenler
    yazılmaz (kişisel veri taşıyabilir); yalnızca kaynak konumu teşhis için yeterlidir."""
    tb = traceback.extract_tb(exc.__traceback__)
    # Uygulamanın kendi çerçeveleri (işin hangi satırı) önce; kütüphane içi (SQLAlchemy, psycopg) en içteki 2 çerçeve.
    app_root = os.path.dirname(os.path.abspath(__file__))
    own = [f for f in tb if os.path.abspath(f.filename).startswith(app_root)][-limit:]
    inner = [f for f in tb[-2:] if f not in own]
    frames = list(reversed(own)) + list(reversed(inner))
    return " <- ".join(f"{os.path.basename(f.filename)}:{f.lineno} {f.name}" for f in frames) or "?"


def _run(job) -> bool:
    """MON-14: iş kendi işleminde ve kendi try/except'inde çalışır; hatası aynı gruptaki sonraki işleri
    atlatmaz. Hata iletisi kişisel veri (SQL parametresi, ad, telefon) taşıyabileceği için yalnızca iş adı ve
    istisna tipi loglanır. Başarılı çalışmada son başarı zamanı Redis'e yazılır."""
    name = job.__name__
    try:
        with SessionLocal() as db:  # hata durumunda oturum kapanırken işlem geri alınır
            count = job(db, datetime.now(timezone.utc))
            db.commit()
    except Exception as exc:  # noqa: BLE001 - bir işin hatası diğerlerini durdurmamalı
        log.error("GÜVENLİK ALARMI zamanlanmış iş başarısız: %s (%s) konum: %s", name, type(exc).__name__,
                  _frames(exc))
        # K-83: admin "Olaylar" ekranına ve e-postaya (aynı iş ve hata tek olayda toplanır).
        incidents.report_exception(exc, source="worker", kind="job_failure", code=f"{name}:{type(exc).__name__}",
                                   title=f"Zamanlanmış iş başarısız: {name} ({type(exc).__name__})",
                                   context={"job": name})
        return False
    if count:
        log.info("%s: %s kayıt", name, count)
    _mark_success(name, datetime.now(timezone.utc))
    return True


# Sağlık denetimi: işçinin kendisi çalışıyor mu (dakikalık iş, dış sağlayıcıya bağlı değil). Son başarısı bu süreden
# eskiyse işçi sağlıksız sayılır (`python -m app.cli worker-health`, konteyner sağlık kontrolü). Kur, uçuş gibi dış
# sağlayıcıya bağlı işler ayrı izlenir (son başarı anahtarları, MON-14; olay e-postası).
HEALTH_MAX_AGE = {
    "expire_dispatch_offers": 300,
}


def health(now: datetime | None = None) -> tuple[bool, list[str]]:
    """İşçinin zamanlanmış işleri çalıştırıp çalıştırmadığı (MON-14 son başarı anahtarlarından).
    Döner: (sağlıklı mı, açıklama satırları). Redis'e ulaşılamazsa sağlıksızdır."""
    from app.services import quotes

    now = now or datetime.now(timezone.utc)
    lines, ok = [], True
    try:
        r = quotes._redis()
        for name, max_age in HEALTH_MAX_AGE.items():
            raw = r.get(LAST_SUCCESS_KEY.format(name=name))
            if raw is None:
                ok = False
                lines.append(f"{name}: hiç başarılı çalışmadı")
                continue
            age = (now - datetime.fromisoformat(raw.decode() if isinstance(raw, bytes) else raw)).total_seconds()
            if age > max_age:
                ok = False
            lines.append(f"{name}: {int(age)} sn önce (sınır {max_age})")
    except redis.RedisError as exc:
        return False, [f"Redis'e ulaşılamadı: {type(exc).__name__}"]
    return ok, lines


async def every_minute(ctx) -> None:
    _run(jobs.expire_dispatch_offers)
    _run(jobs.cancel_unpaid_bookings)
    _run(jobs.refresh_flights)
    _run(jobs.mark_stuck_refunds_unknown)  # REV-A-7
    _run(jobs.whatsapp_sms_fallback)  # K-92
    _run(jobs.alarm_unassigned_legs)  # K-94
    _run(jobs.watch_operations)  # K-101
    _run(jobs.issue_return_coupons)  # K-98
    _run(jobs.match_empty_legs)  # K-99
    # K-94: en sona; bakanlık yavaşsa süre bütçesi (uetds.SUBMIT_BUDGET) dolana dek sürer, öncekileri bekletmez.
    _run(jobs.submit_uetds)


async def every_hour(ctx) -> None:
    _run(jobs.purge_flight_data)
    _run(jobs.purge_otp_challenges)
    _run(jobs.purge_trip_messages)
    _run(jobs.purge_passenger_identities)  # K-94
    _run(jobs.refresh_exchange_rate)
    _run(jobs.send_driver_cards)


async def evening(ctx) -> None:
    _run(jobs.send_daily_plans)


async def daily(ctx) -> None:
    _run(jobs.expire_documents)
    _run(jobs.warn_expiring_documents)  # K-101
    _run(retention.purge)  # K-83 saklama süreleri


def _json_default(value: Any) -> Any:
    """İş argümanlarında JSON'a doğrudan girmeyen güvenli tipler metne çevrilir."""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (UUID, Decimal)):
        return str(value)
    if isinstance(value, BaseException):  # başarısız işin sonucu (arq iş sonucunu da serialize eder)
        return f"{type(value).__name__}: {value}"
    raise TypeError(f"JSON'a çevrilemeyen iş verisi: {type(value).__name__}")


def job_serializer(data: dict[str, Any]) -> bytes:
    return json.dumps(data, default=_json_default, separators=(",", ":")).encode("utf-8")


def job_deserializer(raw: bytes) -> dict[str, Any]:
    """RT-01: pickle yerine JSON. Redis'e yazılan zararlı pickle yükü çalıştırılmaz, hata olarak reddedilir."""
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("geçersiz iş verisi")
    return data


def _redis_settings(dsn: str) -> RedisSettings:
    """ARQ `from_dsn` sorgu parametrelerini okumaz; üretimde iç CA (`?ssl_ca_certs=/certs/ca.crt`) elle aktarılır
    (deploy/docker-compose.prod.yml, rediss:// zorunlu)."""
    from urllib.parse import parse_qs, urlparse

    settings = RedisSettings.from_dsn(dsn)
    ca = parse_qs(urlparse(dsn).query).get("ssl_ca_certs")
    if ca:
        settings.ssl_ca_certs = ca[0]
    return settings


class WorkerSettings:
    redis_settings = _redis_settings(get_settings().redis_url)
    # arq varsayılanı pickle'dır (arq/jobs.py). İleride create_pool çağrısı eklenirse aynı ikili verilmeli.
    job_serializer = job_serializer
    job_deserializer = job_deserializer
    functions: list = []
    cron_jobs = [
        cron(every_minute, second=0),
        cron(every_hour, minute=5, second=0),
        cron(daily, hour=0, minute=10, second=0),  # UTC 00:10 = TR 03:10
        cron(evening, hour=17, minute=0, second=0),  # UTC 17:00 = TR 20:00
    ]
