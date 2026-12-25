"""K-103: personelin panelden yaptığı rezervasyon değişikliği (tarih, saat, adres, araç tipi, kişi sayısı).

Müşteri kendisi değiştiremez: iptal edip yeniden rezervasyon yapar ya da tam iade süresi geçtiyse personele yazar.
Sözleşme fiyatı (`leg_price`) değişmez. Fark önizlemede bugünkü fiyatla hesaplanır (eski güzergâhın bugünkü fiyatı ile
yeni güzergâhınki karşılaştırılır; aradaki tarife ya da kur değişikliği müşteriye yansımaz). Farkı alıp almamaya
personel karar verir: alınırsa ayrı bir ek ödemedir (`charges`), ucuzladıysa iade mevcut iade işlemiyle yapılır.
İptal kademesi ilk alış saatine göre kalır (`refund_pickup_at`).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import Conflict, DomainError, NotFound
from app.models import Booking, BookingLeg, RoundTripDiscount, VehicleType
from app.models.enums import DiscountType, LegStatus, RegionType
from app.providers.routing import RoutingProvider
from app.services import activity, audit, bookings, charges, daily_rental, leg_changes, route_line, trip_issues
from app.services import trip_updates
from app.services.quotes import Place, quote_leg


@dataclass(frozen=True)
class Change:
    pickup_at: datetime | None = None
    pickup: Place | None = None
    dropoff: Place | None = None
    vehicle_type_code: str | None = None
    passenger_count: int | None = None


@dataclass(frozen=True)
class Preview:
    old_price: Decimal
    new_price: Decimal
    # Fark birden çok yolculuğu kapsıyorsa yolculuk → kendi farkı (ek ödeme buna göre paylaşılır).
    by_leg: dict[uuid.UUID, Decimal] | None = None

    @property
    def difference(self) -> Decimal:
        return self.new_price - self.old_price


@dataclass(frozen=True)
class _Plan:
    """Yazılmadan önce denetlenen ve dış servisten (güzergâh) hesaplanan değişiklik."""

    vehicle_type: VehicleType
    route: object | None  # quotes.LegQuote (adres değiştiyse)
    daily_rate: object | None
    preview: Preview


def _current(leg: BookingLeg, side: str) -> Place:
    return Place(region_id=getattr(leg, f"{side}_region_id"), lat=getattr(leg, f"{side}_lat"),
                 lng=getattr(leg, f"{side}_lng"), address=getattr(leg, f"{side}_address"))


# Şoför yolda ya da alışta beklerken yalnızca araç tipi ve kişi sayısı değişir (grup araca sığmadı); büyük aracı personel
# "Başka şoföre ver" ile gönderir, o ana kadar iş eski şoförde kalır.
WAITING = (LegStatus.EN_ROUTE, LegStatus.ARRIVED)


def _open_legs(booking: Booking) -> list[BookingLeg]:
    return [leg for leg in booking.legs if leg.status in leg_changes.NOT_STARTED]


def _discount_factor(db: Session, booking: Booking) -> Decimal:
    live = [leg for leg in booking.legs if leg.status is not LegStatus.CANCELLED]
    if not booking.is_round_trip or len(live) < 2 or booking.round_trip_discount_id is None:
        return Decimal(1)
    discount = db.get(RoundTripDiscount, booking.round_trip_discount_id)
    return 1 - discount.value / Decimal(100) if discount.type is DiscountType.PERCENT else Decimal(1)


def _effective(booking: Booking, leg: BookingLeg, change: Change) -> Change:
    """Kayıttakiyle aynı olan alanlar değişiklik sayılmaz (ör. zaman aşımından sonra aynen yinelenen istek)."""
    def place(side: str, new: Place | None) -> Place | None:
        return None if new is None or new == _current(leg, side) else new

    out = replace(change, pickup_at=None if change.pickup_at == leg.pickup_at else change.pickup_at,
                  pickup=place("pickup", change.pickup), dropoff=place("dropoff", change.dropoff),
                  vehicle_type_code=None if change.vehicle_type_code == booking.vehicle_type.code
                  else change.vehicle_type_code)
    return out


def _check(db: Session, booking: Booking, leg: BookingLeg, change: Change, now: datetime) -> VehicleType:
    fixed_trip = change.pickup_at is None and change.pickup is None and change.dropoff is None
    allowed = (*leg_changes.NOT_STARTED, *WAITING) if fixed_trip else leg_changes.NOT_STARTED
    if booking.status not in leg_changes.LIVE_BOOKING or leg.status not in allowed:
        raise Conflict("yalnızca yola çıkılmamış yolculuk değiştirilir", code="leg_not_changeable")
    vt = booking.vehicle_type
    if change.vehicle_type_code is not None and change.vehicle_type_code != vt.code:
        vt = db.scalar(select(VehicleType).where(VehicleType.code == change.vehicle_type_code,
                                                 VehicleType.is_active.is_(True)))
        if vt is None:
            raise NotFound("araç tipi bulunamadı", code="vehicle_type_not_found")
    count = change.passenger_count or booking.passenger_count
    if count < booking.passenger_count:
        raise DomainError("kişi sayısı azaltılamaz; eksik gelen yolcu için değişiklik gerekmez",
                          code="not_more_passengers", details={"current": booking.passenger_count})
    if fixed_trip and vt is booking.vehicle_type and count == booking.passenger_count:
        raise DomainError("değişen bir bilgi yok", code="nothing_to_change")
    if count > vt.capacity:
        raise DomainError("yolcu sayısı araç kapasitesini aşıyor", code="capacity_exceeded",
                          details={"capacity": vt.capacity})
    if booking.luggage_count > vt.luggage_capacity:
        raise DomainError("bagaj sayısı araç kapasitesini aşıyor", code="luggage_exceeded")
    if booking.is_daily and change.dropoff is not None:
        raise DomainError("günlük kiralamada varış adresi yok", code="not_for_daily")
    if change.pickup_at is not None:
        if change.pickup_at <= now:
            raise DomainError("yeni alış saati geçmişte olamaz", code="pickup_in_past")
        leg_changes.check_leg_order(booking, leg, change.pickup_at)
    return vt


def _plan(db: Session, booking: Booking, leg: BookingLeg, change: Change, *, router: RoutingProvider,
          now: datetime) -> _Plan:
    change = _effective(booking, leg, change)
    vt = _check(db, booking, leg, change, now)
    new_vehicle = vt is not booking.vehicle_type
    moved = change.pickup is not None or change.dropoff is not None
    zero = Preview(leg.leg_price, leg.leg_price)
    if booking.is_daily:
        if not new_vehicle:
            return _Plan(vt, _daily_region(db, change), None, zero)
        rate = daily_rental.active_daily_rate(db, vt.id, now)
        old_day, new_day = (daily_rental.terms(db, r, booking.daily_package, booking.currency,
                                               booking.exchange_rate).day_price for r in (booking.daily_rate, rate))
        days = list(dict.fromkeys([leg.id, *(x.id for x in _open_legs(booking))]))
        return _Plan(vt, _daily_region(db, change), rate,
                     Preview(old_day * len(days), new_day * len(days), dict.fromkeys(days, new_day - old_day)))
    if not moved and not new_vehicle:
        return _Plan(vt, None, None, zero)
    factor, route = _discount_factor(db, booking), None
    old = new = Decimal("0")
    by_leg: dict[uuid.UUID, Decimal] = {}
    # Araç tipi rezervasyonun tamamı için değişir; adres yalnızca seçilen yolculuğun.
    others = [x for x in _open_legs(booking) if x is not leg] if new_vehicle else []
    for x in [leg, *others]:
        pickup, dropoff = _current(x, "pickup"), _current(x, "dropoff")
        before = quote_leg(db, booking.vehicle_type, pickup, dropoff, booking.currency, router=router, now=now).price
        old += before
        if x is leg:
            pickup, dropoff = change.pickup or pickup, change.dropoff or dropoff
        q = quote_leg(db, vt, pickup, dropoff, booking.currency, router=router, now=now)
        new += q.price
        by_leg[x.id] = q.price - before
        if x is leg and moved:
            route = q
    cent = Decimal("0.01")
    return _Plan(vt, route, None, Preview((old * factor).quantize(cent), (new * factor).quantize(cent), by_leg))


def _daily_region(db: Session, change: Change):
    from app.services.quotes import _point, _region

    if change.pickup is None:
        return None
    region = _region(db, change.pickup.region_id)
    _point(change.pickup, region)  # adres bölgenin içinde mi
    return region


def preview(db: Session, booking: Booking, leg_id: uuid.UUID, change: Change, *, router: RoutingProvider,
            now: datetime) -> Preview:
    return _plan(db, booking, leg_changes.leg_of(booking, leg_id), change, router=router, now=now).preview


def _move(leg: BookingLeg, side: str, place: Place, region) -> None:
    setattr(leg, f"{side}_region_id", region.id)
    setattr(leg, f"{side}_region", region)
    for field, value in (("lat", place.lat), ("lng", place.lng), ("address", place.address)):
        setattr(leg, f"{side}_{field}", value)


def apply(db: Session, booking: Booking, leg_id: uuid.UUID, change: Change, *, charge_amount: Decimal | None,
          reason: str, router: RoutingProvider, actor_id: uuid.UUID, now: datetime, ip: str | None) -> BookingLeg:
    # Güzergâh sorgusu kilit alınmadan yapılır; denetimler kilitten sonra yinelenir.
    plan = _plan(db, booking, leg_changes.leg_of(booking, leg_id), change, router=router, now=now)
    bookings.lock_booking(db, booking)
    leg = leg_changes.leg_of(booking, leg_id)
    change = _effective(booking, leg, change)
    _check(db, booking, leg, change, now)
    if plan.route is None and (change.pickup is not None or (change.dropoff is not None and not booking.is_daily)):
        raise Conflict("rezervasyon bu sırada değişti; sayfayı yenileyip yeniden deneyin", code="booking_changed")

    old = {"pickup_at": leg.pickup_at, "pickup_region": leg.pickup_region_id, "dropoff_region": leg.dropoff_region_id,
           "vehicle_type": booking.vehicle_type.code}
    moved = change.pickup is not None or change.dropoff is not None
    new_vehicle = plan.vehicle_type.id != booking.vehicle_type_id
    if change.pickup_at is not None and change.pickup_at != leg.pickup_at:
        leg.refund_pickup_at = leg.refund_pickup_at or leg.pickup_at
        leg.pickup_at = change.pickup_at
    if booking.is_daily:
        if change.pickup is not None:
            for side in ("pickup", "dropoff"):
                _move(leg, side, change.pickup, plan.route)
        if plan.daily_rate is not None:
            booking.daily_rate_id, booking.daily_rate = plan.daily_rate.id, plan.daily_rate
    elif moved:
        if change.pickup is not None:
            _move(leg, "pickup", change.pickup, plan.route.pickup_region)
        if change.dropoff is not None:
            _move(leg, "dropoff", change.dropoff, plan.route.dropoff_region)
        leg.distance_km, leg.duration_minutes = plan.route.distance_km, plan.route.duration_minutes
        if leg.flight is not None:
            if RegionType.AIRPORT in (leg.pickup_region.type, leg.dropoff_region.type):
                leg.flight.direction = bookings.flight_direction(leg)
            else:
                leg.flight = None
    if new_vehicle:
        booking.vehicle_type_id, booking.vehicle_type = plan.vehicle_type.id, plan.vehicle_type
    db.flush()
    if moved:
        route_line.forget(leg.id)

    more = change.passenger_count is not None and change.passenger_count > booking.passenger_count
    if more:
        trip_issues.set_passenger_count(db, leg, change.passenger_count, actor_id=actor_id)
    changed_trip = moved or new_vehicle or leg.pickup_at != old["pickup_at"]
    if changed_trip:
        for x in _open_legs(booking) if new_vehicle else [leg]:
            leg_changes.after_change(db, x, actor_id=actor_id, now=now, ip=ip)
        trip_updates.to_customer(db, leg, "booking_changed", pickup_at=leg_changes.local(leg.pickup_at))
    issue = trip_issues.open_issue(db, leg.id, trip_issues.EXTRA_PASSENGERS)
    if issue is not None and plan.vehicle_type.capacity >= (issue.passenger_count or 0):
        trip_issues.close(issue, "done", actor_id=actor_id, now=now)
    activity.record(db, booking.id, "booking.changed_by_staff", leg_id=leg.id,
                    data={"old_pickup_at": old["pickup_at"].isoformat(), "pickup_at": leg.pickup_at.isoformat(),
                          "vehicle_type": booking.vehicle_type.code, "address_changed": moved})
    # Adres metni denetim kaydına yazılmaz (kişisel veri); bölge yeterli.
    audit.record(db, actor_id=actor_id, action="booking.change", entity_type="booking", entity_id=booking.id,
                 changes={"leg_id": leg.id, "old": old, "pickup_at": leg.pickup_at,
                          "pickup_region": leg.pickup_region_id, "dropoff_region": leg.dropoff_region_id,
                          "vehicle_type": booking.vehicle_type.code, "address_changed": moved,
                          "difference": plan.preview.difference, "charged": charge_amount, "reason": reason[:255]},
                 ip=ip)
    if charge_amount is not None and charge_amount > 0:
        charges.create_change(db, leg, charge_amount, actor_id=actor_id, now=now, ip=ip,
                              weights=plan.preview.by_leg if new_vehicle else None)
    db.flush()
    return leg
