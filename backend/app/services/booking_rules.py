"""Rezervasyon zamanı kuralları (K-91, K-94).

Mevzuat gereği transfer hizmetinde anlık çağırma yapılamaz: rezervasyon alış saatinden en az 2 saat önce yapılır
(K-94: U-ETDS sefer bildirimi için süre 1 saatten 2 saate çıkarıldı).
Bu süre yasal alt sınırdır; admin ayarı (`scheduled_min_lead_hours`) yalnızca daha uzun bir süre belirleyebilir.
Kural tüm kanallar için geçerlidir (web, mobil, admin manuel rezervasyon); teklif (quote) aşamasında da uygulanır,
böylece müşteri uygunsuz bir saat için fiyat bile görmez.

`allow_instant_bookings` (ortam değişkeni, varsayılan kapalı) yalnızca eski anlık iş akışının testleri ve mevzuat
değişirse yeniden açabilmek içindir; arayüzden değiştirilemez.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import DomainError
from app.services import system_settings

LEGAL_MIN_LEAD_HOURS = 2


def instant_allowed() -> bool:
    return bool(get_settings().allow_instant_bookings)


def min_lead_hours(db: Session) -> int:
    """Geçerli en kısa ön süre: ayar ne olursa olsun yasal alt sınırın altına inmez."""
    return max(LEGAL_MIN_LEAD_HOURS, int(system_settings.get(db, "scheduled_min_lead_hours")))


def earliest_pickup(db: Session, now: datetime) -> datetime:
    return now + timedelta(hours=min_lead_hours(db))


def check_pickup_lead(db: Session, pickup_at: datetime, now: datetime) -> None:
    hours = min_lead_hours(db)
    earliest = now + timedelta(hours=hours)
    if pickup_at < earliest:
        raise DomainError(
            f"rezervasyon alış saatinden en az {hours} saat önce yapılmalı",
            code="lead_time_too_short",
            details={"hours": hours, "earliest": earliest.isoformat()},
        )
