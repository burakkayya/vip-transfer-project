"""K-99: boş dönüş.

Şoför uzaktaki bir işi alınca "dönüşünü yarım hakedişle dolduralım mı?" diye sorulur. Onay verdiyse, bıraktığı yere
yakın ve dönüş yoluna uyan yeni bir iş havuza çıkmadan ona atanır. Müşteri normal fiyatı öder; indirim yoktur.

- Yalnızca tamamı kartla ödenmiş transferler (nakitte şoför müşterinin ödediğini görür ve payını kendisi alır).
- Kaynak iş iptal olur ya da şoförden alınırsa dönüş işi onda kalır, hakedişi tama çıkar; isterse işi bırakır.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import delete, exists, or_, select
from sqlalchemy.orm import Session

from app import commission, packages
from app.errors import DomainError, NotFound
from app.localtime import LOCAL_TZ
from app.models import Booking, BookingLeg, DispatchOffer, Driver, EmptyLegOptin, Payment, Region
from app.models.enums import (
    BookingStatus, BookingType, LegStatus, OfferStatus, PaymentProviderCode, PaymentStatus, RegionType,
)
from app.providers.routing import Point, haversine_km
from app.services import activity, dispatch, eta, system_settings, trip_updates

log = logging.getLogger(__name__)

SOURCE_STATUSES = dispatch.ACTIVE_LEG_STATUSES
OPEN_BOOKING = (BookingStatus.CONFIRMED, BookingStatus.ASSIGNED, BookingStatus.IN_PROGRESS)


def _number(db: Session, key: str) -> Decimal:
    return Decimal(str(system_settings.get(db, key)))


def enabled(db: Session) -> bool:
    return bool(system_settings.get(db, "empty_leg_enabled"))


def _dropoff(leg: BookingLeg) -> Point:
    if leg.dropoff_lat is not None and leg.dropoff_lng is not None:
        return Point(leg.dropoff_lat, leg.dropoff_lng)
    return Point(leg.dropoff_region.latitude, leg.dropoff_region.longitude)


def _centre(region: Region) -> Point:
    return Point(region.latitude, region.longitude)


def optin_for(db: Session, leg_id: uuid.UUID, driver_id: uuid.UUID) -> EmptyLegOptin | None:
    return db.scalar(select(EmptyLegOptin).where(EmptyLegOptin.booking_leg_id == leg_id,
                                                 EmptyLegOptin.driver_id == driver_id))


def home_of(db: Session, leg: BookingLeg, driver: Driver, optin: EmptyLegOptin | None) -> Region:
    """Dönülecek yer: bu iş için seçilen, yoksa son seçilen, yoksa işin alındığı bölge."""
    region_id = optin.home_region_id if optin is not None else driver.home_region_id
    return (db.get(Region, region_id) if region_id is not None else None) or leg.pickup_region


def available(db: Session, leg: BookingLeg, driver: Driver, home: Region) -> bool:
    """Bu işin dönüşü boş geçer mi: varış havalimanı, il dışı ya da eve 30 km'den uzak."""
    if not enabled(db) or leg.booking.is_daily or leg.driver_id != driver.id or leg.status not in SOURCE_STATUSES:
        return False
    if leg.relay_at is not None or leg.empty_leg_source_leg_id is not None:
        return False
    if leg.dropoff_region.type is RegionType.AIRPORT:
        return True
    if driver.operating_province and leg.dropoff_region.province != driver.operating_province:
        return True
    return haversine_km(_dropoff(leg), _centre(home)) > _number(db, "empty_leg_home_km")


def matched_leg(db: Session, source: BookingLeg, driver_id: uuid.UUID) -> BookingLeg | None:
    return db.scalar(select(BookingLeg).where(
        BookingLeg.empty_leg_source_leg_id == source.id, BookingLeg.driver_id == driver_id,
        BookingLeg.status != LegStatus.CANCELLED).limit(1))


def ask(db: Session, leg: BookingLeg) -> None:
    """İş şoföre verilince bir kez sorulur."""
    driver = leg.driver
    if leg.empty_leg_rate is None and optin_for(db, leg.id, driver.id) is None \
            and available(db, leg, driver, home_of(db, leg, driver, None)):
        trip_updates.to_driver(db, leg, "empty_leg_ask")


def opt_in(db: Session, driver: Driver, leg: BookingLeg, home_region_id: int, now: datetime) -> None:
    home = db.get(Region, home_region_id)
    if home is None or not home.is_active:
        raise NotFound("bölge bulunamadı", code="region_not_found")
    if not available(db, leg, driver, home):
        raise DomainError("bu işin dönüşü için uygun değil", code="empty_leg_unavailable")
    optin = optin_for(db, leg.id, driver.id)
    if optin is None:
        optin = EmptyLegOptin(booking_leg_id=leg.id, driver_id=driver.id, home_region_id=home.id)
        db.add(optin)
    optin.home_region_id, optin.withdrawn_at = home.id, None
    driver.home_region_id = home.id
    db.flush()
    activity.record(db, leg.booking_id, "empty_leg.opt_in", leg_id=leg.id, data={"driver_id": driver.id})
    match_source(db, optin, now)


def withdraw(db: Session, driver: Driver, leg: BookingLeg) -> None:
    """Onay geri alınır: yeni iş atanmaz; atanmış iş şoförde kalır (bırakmak için işi bırakır). Yaşadığı ilçe onayla
    alındığı için bu işin ve kapanmış işlerin kaydı silinir; başka açık işteki onayı sürer."""
    active = select(BookingLeg.id).where(BookingLeg.driver_id == driver.id, BookingLeg.id != leg.id,
                                         BookingLeg.status.in_(SOURCE_STATUSES))
    db.execute(delete(EmptyLegOptin).where(
        EmptyLegOptin.driver_id == driver.id,
        or_(EmptyLegOptin.booking_leg_id.not_in(active), EmptyLegOptin.withdrawn_at.is_not(None))))
    driver.home_region_id = None


# --- Eşleştirme -------------------------------------------------------------------


def _card_only(db: Session, booking: Booking) -> bool:
    """Tamamı kartla ödenmiş mi: nakit yok, elle kaydedilen tahsilat yok."""
    if booking.cash_by_driver or packages.pays_driver_cash(booking):
        return False
    paid = list(db.scalars(select(Payment.provider).where(Payment.booking_id == booking.id,
                                                          Payment.status == PaymentStatus.PAID)))
    return bool(paid) and PaymentProviderCode.MANUAL not in paid


def _pending_query(now: datetime):
    return (select(BookingLeg).join(Booking, Booking.id == BookingLeg.booking_id)
            .where(BookingLeg.status == LegStatus.PENDING, BookingLeg.driver_id.is_(None), BookingLeg.pickup_at > now,
                   Booking.status.in_(OPEN_BOOKING), Booking.booking_type == BookingType.SCHEDULED))


def _fits(db: Session, source: BookingLeg, home: Region, leg: BookingLeg) -> bool:
    if leg.booking.is_daily or leg.booking_id == source.booking_id:
        return False
    arrival = dispatch.effective_pickup_at(source) + timedelta(minutes=source.duration_minutes or 60)
    gap = (leg.pickup_at - arrival) / timedelta(minutes=1)
    if not _number(db, "empty_leg_min_minutes") <= Decimal(gap) <= _number(db, "empty_leg_max_minutes"):
        return False
    return (haversine_km(_dropoff(source), eta.pickup_point(leg)) <= _number(db, "empty_leg_radius_km")
            and (leg.dropoff_region_id == home.id
                 or haversine_km(_dropoff(leg), _centre(home)) <= _number(db, "empty_leg_home_km")))


def _open_optins(db: Session, now: datetime, *extra):
    """Eşleşmesi olmayan geçerli onaylar; satır kilitlenir ki aynı dönüşe iki iş verilmesin."""
    taken = select(BookingLeg.empty_leg_source_leg_id).where(
        BookingLeg.empty_leg_source_leg_id.is_not(None), BookingLeg.status != LegStatus.CANCELLED)
    return list(db.scalars(
        select(EmptyLegOptin).join(BookingLeg, BookingLeg.id == EmptyLegOptin.booking_leg_id)
        .where(EmptyLegOptin.withdrawn_at.is_(None), BookingLeg.driver_id == EmptyLegOptin.driver_id,
               BookingLeg.status.in_(SOURCE_STATUSES), BookingLeg.id.not_in(taken),
               BookingLeg.pickup_at > now - timedelta(hours=24), *extra)
        .with_for_update(of=EmptyLegOptin, skip_locked=True)))


def _give(db: Session, optin: EmptyLegOptin, source: BookingLeg, leg: BookingLeg, now: datetime) -> bool:
    db.refresh(leg, with_for_update={"of": BookingLeg})
    if leg.driver_id is not None or leg.status is not LegStatus.PENDING or not _card_only(db, leg.booking):
        return False
    if db.scalar(select(exists().where(DispatchOffer.booking_leg_id == leg.id,
                                       DispatchOffer.driver_id == optin.driver_id,
                                       DispatchOffer.status == OfferStatus.REJECTED))):
        return False
    candidate = next(iter(dispatch.eligible_candidates(db, leg, require_online=False, now=now,
                                                       driver_id=optin.driver_id, paired_with=source.id)), None)
    if candidate is None:
        return False
    leg.empty_leg_source_leg_id = source.id
    leg.empty_leg_rate = _number(db, "empty_leg_share_percent") / 100
    dispatch.assign(db, leg, candidate, actor_id=None, now=now)
    trip_updates.to_driver(db, leg, "empty_leg_assigned", pickup_at=leg.pickup_at.astimezone(LOCAL_TZ).strftime("%d.%m %H:%M"),
                           amount=f"{commission.leg_split(leg).net:.2f}", currency=leg.booking.currency.value)
    db.flush()
    return True


def match_source(db: Session, optin: EmptyLegOptin, now: datetime) -> bool:
    """Bir onay için havuzdaki en yakın uygun işi atar."""
    source = db.get(BookingLeg, optin.booking_leg_id)
    if source is None or matched_leg(db, source, optin.driver_id) is not None or not enabled(db):
        return False
    home = db.get(Region, optin.home_region_id)
    if not available(db, source, source.driver, home):
        return False
    until = source.pickup_at + timedelta(hours=24)
    legs = [leg for leg in db.scalars(_pending_query(now).where(BookingLeg.pickup_at > source.pickup_at,
                                                                BookingLeg.pickup_at < until))
            if _fits(db, source, home, leg)]
    legs.sort(key=lambda leg: haversine_km(_dropoff(source), eta.pickup_point(leg)))
    return any(_give(db, optin, source, leg, now) for leg in legs)


def match_booking(db: Session, booking: Booking, now: datetime) -> int:
    """Ödemesi alınan rezervasyonun işleri havuza çıkmadan önce onay vermiş şoförlere sorulur. Buradaki hata ödemeyi
    bozmaz: iş olağan havuzda kalır."""
    if not enabled(db) or booking.is_daily or booking.booking_type is not BookingType.SCHEDULED:
        return 0
    try:
        with db.begin_nested():
            db.flush()
            if not _card_only(db, booking):
                return 0
            return sum(_match_leg(db, leg, now) for leg in booking.legs)
    except Exception:  # noqa: BLE001 - ödeme onayı eşleştirme yüzünden geri alınmamalı
        log.exception("boş dönüş eşleştirmesi başarısız (rezervasyon=%s)", booking.id)
        return 0


def _match_leg(db: Session, leg: BookingLeg, now: datetime) -> bool:
    found = []
    for optin in _open_optins(db, now, BookingLeg.pickup_at < leg.pickup_at,
                              BookingLeg.pickup_at > leg.pickup_at - timedelta(hours=24)):
        source, home = db.get(BookingLeg, optin.booking_leg_id), db.get(Region, optin.home_region_id)
        if available(db, source, source.driver, home) and _fits(db, source, home, leg):
            found.append((haversine_km(_dropoff(source), eta.pickup_point(leg)), str(optin.id), optin, source))
    return any(_give(db, optin, source, leg, now) for _, _, optin, source in sorted(found, key=lambda x: x[:2]))


def match_all(db: Session, now: datetime) -> int:
    """Dakikalık görev: sonradan uygun hale gelen (havuza dönen, saati değişen) işler."""
    if not enabled(db):
        return 0
    return sum(match_source(db, optin, now) for optin in _open_optins(db, now))


# --- Değişiklikler -----------------------------------------------------------------


def source_lost(db: Session, source: BookingLeg, driver: Driver | None, now: datetime) -> None:
    """Kaynak iş iptal oldu, şoförden alındı ya da yolcu gelmedi: dönüş işi tam hakedişe çıkar."""
    if driver is None:
        return
    optin = optin_for(db, source.id, driver.id)
    if optin is not None and optin.withdrawn_at is None:
        optin.withdrawn_at = now
    leg = matched_leg(db, source, driver.id)
    if leg is None or leg.status is LegStatus.COMPLETED:
        return
    leg.empty_leg_source_leg_id = leg.empty_leg_rate = None
    trip_updates.to_driver(db, leg, "empty_leg_full_pay")
    activity.record(db, leg.booking_id, "empty_leg.full_pay", actor_type="system", leg_id=leg.id)


def on_driver_removed(db: Session, leg: BookingLeg, driver: Driver, now: datetime) -> None:
    source_lost(db, leg, driver, now)
    leg.empty_leg_source_leg_id = leg.empty_leg_rate = None
