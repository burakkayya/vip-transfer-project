"""Kuponlar (K-98): tek yön transfere dönüş kuponu, bizim kaynaklı iptalde özür kuponu.

Kupon müşteriye bağlı ve tek kullanımlıktır. Rezervasyon açılınca ayrılır; ödenmeden kapanırsa ya da rezervasyonu biz
iptal edersek geri verilir, müşteri iptalinde yanar. Dönüş kuponunu veren rezervasyon iptal olursa kullanılmamış
kupon geçersiz olur. İndirim `app.packages`te hesaplanır, şoför payını etkilemez.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.errors import DomainError
from app.models import Booking, BookingLeg, Consent, Coupon, Payment
from app.models.enums import BookingSource, BookingStatus, ConsentType, LegStatus, PaymentStatus, ServiceType
from app.services import audit, system_settings

RETURN, APOLOGY = "return", "apology"
RETURN_VALID = timedelta(days=30)
APOLOGY_VALID = timedelta(days=180)
# Bundan eski onaylara kupon üretilmez (ör. ayar uzun süre kapalı kaldıysa toplu ileti gitmesin).
RETURN_LOOKBACK = timedelta(days=2)
_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"


def _new_code(db: Session) -> str:
    while True:
        code = "".join(secrets.choice(_ALPHABET) for _ in range(8))
        if db.scalar(select(Coupon.id).where(Coupon.code == code)) is None:
            return code


def _create(db: Session, booking: Booking, kind: str, percent: int, valid_until: datetime,
            actor_id: uuid.UUID | None = None) -> Coupon:
    coupon = Coupon(code=_new_code(db), kind=kind, percent=percent, customer_id=booking.customer_id,
                    source_booking_id=booking.id, valid_until=valid_until)
    booking.coupons.append(coupon)
    db.flush()
    audit.record(db, actor_id=actor_id, action="coupon.create", entity_type="coupon", entity_id=coupon.id,
                 changes={"kind": kind, "percent": percent, "booking_code": booking.booking_code})
    return coupon


# --- Kullanım --------------------------------------------------------------------------------


def find(db: Session, code: str, now: datetime, *, customer_id: uuid.UUID | None = None, lock: bool = False) -> Coupon:
    """Geçerli kuponu döner. Teklifte müşteri bilinmeyebilir; sahiplik rezervasyonda denetlenir."""
    q = select(Coupon).where(Coupon.code == code.strip().upper())
    coupon = db.scalar(q.with_for_update().execution_options(populate_existing=True) if lock else q)
    if coupon is None or coupon.voided_at is not None:
        raise DomainError("kupon kodu geçersiz", code="coupon_invalid")
    if customer_id is not None and coupon.customer_id != customer_id:
        raise DomainError("bu kupon başka bir hesaba ait", code="coupon_not_yours")
    if coupon.used_booking_id is not None:
        raise DomainError("bu kupon kullanılmış", code="coupon_used")
    if coupon.valid_until <= now:
        raise DomainError("kuponun süresi dolmuş", code="coupon_expired")
    return coupon


def percent(db: Session, code: str | None, now: datetime) -> int:
    return find(db, code, now).percent if code else 0


def reserve(coupon: Coupon, booking: Booking, now: datetime) -> None:
    booking.coupon_id = coupon.id
    coupon.used_booking_id, coupon.used_at = booking.id, now


def release(db: Session, booking: Booking) -> None:
    """Rezervasyon ödenmeden kapandı ya da biz iptal ettik: kullandığı kupon yeniden kullanılabilir."""
    if booking.coupon_id is None:
        return
    coupon = db.get(Coupon, booking.coupon_id, with_for_update=True, populate_existing=True)
    if coupon is not None and coupon.used_booking_id == booking.id:
        coupon.used_booking_id = coupon.used_at = None


def on_booking_cancelled(db: Session, booking: Booking, now: datetime, *, give_back: bool) -> None:
    if give_back:
        release(db, booking)
    for coupon in booking.coupons:
        if coupon.kind == RETURN and coupon.used_booking_id is None and coupon.voided_at is None:
            coupon.voided_at = now


# --- Üretim ------------------------------------------------------------------------------------


def apology(db: Session, booking: Booking, now: datetime, actor_id: uuid.UUID) -> Coupon | None:
    """Bizim kaynaklı iptalde özür kuponu. Oran ayarda 0 ise verilmez."""
    rate = int(system_settings.get(db, "apology_coupon_percent"))
    return _create(db, booking, APOLOGY, rate, now + APOLOGY_VALID, actor_id) if rate > 0 else None


def marketing_allowed(db: Session, customer_id: uuid.UUID) -> bool:
    """Müşterinin son pazarlama tercihi (KVKK ve İYS: izin yoksa ileti gitmez)."""
    return bool(db.scalar(select(Consent.accepted).where(
        Consent.customer_id == customer_id, Consent.consent_type == ConsentType.MARKETING)
        .order_by(Consent.accepted_at.desc(), Consent.id).limit(1)))


def issue_return(db: Session, now: datetime, limit: int = 100) -> int:
    """Ödemesi en az `return_coupon_delay_hours` saat önce alınan tek yön transferlere dönüş kuponu."""
    from app.services import trip_updates
    from app.localtime import LOCAL_TZ

    rate = int(system_settings.get(db, "return_coupon_percent"))
    if rate <= 0:
        return 0
    paid_before = now - timedelta(hours=int(system_settings.get(db, "return_coupon_delay_hours")))
    bookings = list(db.scalars(
        select(Booking).where(
            Booking.service_type == ServiceType.TRANSFER, Booking.is_round_trip.is_(False),
            Booking.source == BookingSource.CUSTOMER,
            Booking.status.in_([BookingStatus.CONFIRMED, BookingStatus.ASSIGNED, BookingStatus.IN_PROGRESS,
                                BookingStatus.COMPLETED]),
            exists().where(Payment.booking_id == Booking.id, Payment.purpose == "booking",
                           Payment.status == PaymentStatus.PAID, Payment.paid_at <= paid_before,
                           Payment.paid_at > paid_before - RETURN_LOOKBACK),
            ~exists().where(Coupon.source_booking_id == Booking.id, Coupon.kind == RETURN),
        ).order_by(Booking.created_at).limit(limit).with_for_update(of=Booking, skip_locked=True)
    ).unique())
    for booking in bookings:
        leg: BookingLeg = booking.legs[0]
        coupon = _create(db, booking, RETURN, rate, leg.pickup_at + RETURN_VALID)
        if leg.status is not LegStatus.CANCELLED and marketing_allowed(db, booking.customer_id):
            trip_updates.to_customer(db, leg, "return_coupon", coupon=coupon.code, percent=rate,
                                     until=coupon.valid_until.astimezone(LOCAL_TZ).strftime("%d.%m.%Y"))
    return len(bookings)


