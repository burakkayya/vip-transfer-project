"""K-92 maskeli arama: müşteri sürücüsünü, sürücü müşterisini santral üzerinden arar.

- Numara hiçbir tarafa gösterilmez; santral önce aramayı başlatanın telefonunu çalar, açınca karşı tarafa bağlar.
- Yalnızca sürücüsü atanmış, bitmemiş ve iptal edilmemiş işte; alıştan `call_window_before_minutes` önce açılır.
- Aynı iş için bir taraf saatte en fazla `call_max_per_hour` arama başlatabilir.
- Her istek `call_sessions` tablosuna yazılır (numarasız; 180 gün, retention.py).
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import Conflict, ServiceUnavailable, TooManyRequests
from app.models import BookingLeg, CallSession
from app.models.enums import LegStatus
from app.providers import calls as provider

log = logging.getLogger(__name__)

CALLABLE = (LegStatus.ASSIGNED, LegStatus.EN_ROUTE, LegStatus.ARRIVED, LegStatus.STARTED)


def opens_at(leg: BookingLeg) -> datetime:
    return leg.pickup_at - timedelta(minutes=get_settings().call_window_before_minutes)


def opens_at_for_client(leg: BookingLeg) -> datetime | None:
    """İstemciye gösterilecek açılış anı: sağlayıcı kapalıysa ya da iş aranamazsa None (boş vaat yazılmaz)."""
    if not provider.enabled() or leg.driver is None or leg.status not in CALLABLE:
        return None
    return opens_at(leg)


def available(leg: BookingLeg, now: datetime) -> bool:
    """Arama düğmesi gösterilsin mi: sağlayıcı açık, sürücü atanmış, iş açık ve zaman penceresinde."""
    return (provider.enabled() and leg.driver is not None and leg.status in CALLABLE and now >= opens_at(leg))


def _check(db: Session, leg: BookingLeg, initiator: str, now: datetime) -> None:
    if not provider.enabled():
        raise ServiceUnavailable("arama şu an kullanılamıyor", code="calls_unavailable")
    if leg.driver is None or leg.status not in CALLABLE:
        raise Conflict("bu yolculuk için arama yapılamaz", code="call_not_allowed")
    if now < opens_at(leg):
        raise Conflict("arama alış saatine yakın açılır", code="call_too_early",
                       details={"opens_at": opens_at(leg).isoformat()})
    # Aynı iş için eşzamanlı istekler sırayla sayılsın diye iş satırı kilitlenir.
    db.execute(select(BookingLeg.id).where(BookingLeg.id == leg.id).with_for_update())
    recent = db.scalar(select(func.count(CallSession.id)).where(
        CallSession.booking_leg_id == leg.id, CallSession.initiator == initiator,
        CallSession.created_at > now - timedelta(hours=1)))
    if recent >= get_settings().call_max_per_hour:
        raise TooManyRequests("çok fazla arama denemesi, lütfen biraz sonra tekrar deneyin", code="call_rate_limited")


def start(db: Session, leg: BookingLeg, initiator: str, now: datetime) -> CallSession:
    """`initiator`: customer | driver. Başarısız deneme de kayda geçer ve hata döner."""
    _check(db, leg, initiator, now)
    customer_phone = leg.booking.customer.user.phone if leg.booking.customer.user is not None else None
    driver_phone = leg.driver.user.phone
    if not customer_phone or not driver_phone:
        raise Conflict("karşı tarafın telefonu kayıtlı değil", code="call_not_allowed")
    if initiator == "customer":
        first, second, user_id = customer_phone, driver_phone, leg.booking.customer.user_id
    else:
        first, second, user_id = driver_phone, customer_phone, leg.driver.user_id
    session = CallSession(id=uuid.uuid4(), booking_leg_id=leg.id, initiator=initiator, initiator_user_id=user_id,
                          status="started", created_at=now)
    db.add(session)
    # Deneme sağlayıcı beklenmeden kaydedilir: iş satırı kilidi santralin yanıtı (15 sn'ye kadar) boyunca açık kalmaz,
    # eşzamanlı istekler bu kaydı görüp sınıra sayar.
    db.commit()
    try:
        session.provider_ref = provider.get_call_bridge().bridge(first, second, str(session.id))[:120]
    except provider.CallError as exc:
        session.status, session.error = "failed", str(exc)[:120]
        db.commit()  # başarısız deneme de sınıra sayılır ve incelenebilir
        raise ServiceUnavailable("arama başlatılamadı, lütfen tekrar deneyin", code="call_failed") from exc
    return session
