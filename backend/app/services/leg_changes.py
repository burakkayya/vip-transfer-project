"""K-102, K-103: rezervasyondaki yolculuğun sonradan değişmesi.

Müşteri: havalimanı yolculuğuna uçuş numarası ekler ya da değiştirir. Saatini yalnızca uçuşu iptal olduysa
değiştirebilir; ücret iadesi doğmaz ve iptal kademesi ilk alış saatine göre kalır (`refund_pickup_at`). Diğer
değişiklikleri personel yapar (`services/booking_changes.py`).

Saat ya da adres değişince `after_change` ortak sonuçları işler: şoför yeni zamana uygunsa işte kalır ve haber alır,
uygun değilse iş havuza döner; bir kez verilen uyarılar sıfırlanır; U-ETDS bildirimi ve silme anları yenilenir.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.errors import Conflict, DomainError, NotFound
from app.localtime import LOCAL_TZ
from app.models import Booking, BookingLeg, FlightInfo, LegAlert
from app.models.enums import BookingStatus, LegStatus, RegionType, ServiceType
from app.providers import flights as fl
from app.services import activity, audit, booking_rules, bookings, dispatch, trip_updates, uetds
from app.services import passengers as passenger_ids

NOT_STARTED = (LegStatus.PENDING, LegStatus.ASSIGNED)
FLIGHT_EDITABLE = (*NOT_STARTED, LegStatus.EN_ROUTE)
LIVE_BOOKING = (BookingStatus.CONFIRMED, BookingStatus.ASSIGNED, BookingStatus.IN_PROGRESS)
# Uçuşu iptal olan müşteri alışını ilk saatinden en çok bu kadar ileri alabilir.
RESCHEDULE_WITHIN = timedelta(days=14)


def local(at: datetime) -> str:
    return at.astimezone(LOCAL_TZ).strftime("%d.%m %H:%M")


def leg_of(booking: Booking, leg_id: uuid.UUID) -> BookingLeg:
    leg = next((x for x in booking.legs if x.id == leg_id), None)
    if leg is None:
        raise NotFound("yolculuk bulunamadı")
    return leg


def can_set_flight(leg: BookingLeg) -> bool:
    return (leg.booking.service_type is ServiceType.TRANSFER and leg.booking.status in LIVE_BOOKING
            and leg.status in FLIGHT_EDITABLE
            and RegionType.AIRPORT in (leg.pickup_region.type, leg.dropoff_region.type))


def can_reschedule(leg: BookingLeg) -> bool:
    return (leg.booking.service_type is ServiceType.TRANSFER and leg.booking.status in LIVE_BOOKING
            and leg.status in NOT_STARTED and leg.flight is not None and leg.flight.status == fl.CANCELLED)


def _write_flight(leg: BookingLeg, flight_no: str, scheduled_at: datetime | None) -> None:
    """Yeni numara takibi baştan başlatır (eski uçuşun durumu ve tahmini kalmaz)."""
    fi = leg.flight
    if fi is None:
        fi = leg.flight = FlightInfo(flight_no=flight_no, direction=bookings.flight_direction(leg),
                                     purge_at=leg.pickup_at + bookings.FLIGHT_PURGE_FALLBACK)
    fi.flight_no = flight_no
    fi.scheduled_at = scheduled_at
    fi.estimated_at = fi.provider_scheduled_at = fi.notified_at = fi.actual_at = fi.checked_at = None
    fi.status = None
    fi.check_count = fi.miss_count = 0
    fi.purge_at = leg.pickup_at + bookings.FLIGHT_PURGE_FALLBACK


def set_flight(db: Session, booking: Booking, leg_id: uuid.UUID, flight_no: str, scheduled_at: datetime | None,
               *, actor_id: uuid.UUID, ip: str | None) -> BookingLeg:
    bookings.lock_booking(db, booking)
    leg = leg_of(booking, leg_id)
    if not can_set_flight(leg):
        raise Conflict("bu yolculuğun uçuş bilgisi değiştirilemez", code="flight_not_editable")
    flight_no = flight_no.upper().replace(" ", "")
    if leg.flight is not None and leg.flight.flight_no == flight_no and leg.flight.scheduled_at == scheduled_at:
        return leg
    _write_flight(leg, flight_no, scheduled_at)
    trip_updates.to_driver(db, leg, "flight_changed", pickup_at=local(leg.pickup_at))
    # K-31: numara geçmişe ve denetim kaydına yazılmaz (yolculuktan sonra silinir).
    activity.record(db, booking.id, "flight.changed", leg_id=leg.id)
    audit.record(db, actor_id=actor_id, action="booking_leg.flight", entity_type="booking_leg", entity_id=leg.id,
                 changes={}, ip=ip)
    db.flush()
    return leg


def check_leg_order(booking: Booking, leg: BookingLeg, pickup_at: datetime) -> None:
    """Gidiş-dönüşte dönüş alışı gidişin varışından önce olamaz (iptal edilen yolculuk sayılmaz)."""
    for other in booking.legs:
        if other.id == leg.id or other.status is LegStatus.CANCELLED:
            continue
        first, first_at, second_at = ((leg, pickup_at, other.pickup_at) if leg.leg_order < other.leg_order
                                      else (other, other.pickup_at, pickup_at))
        if second_at < first_at + timedelta(minutes=first.duration_minutes or 0):
            raise DomainError("dönüş saati gidiş varışından önce olamaz", code="invalid_return_time")


def after_change(db: Session, leg: BookingLeg, *, actor_id: uuid.UUID, now: datetime, ip: str | None) -> None:
    """Saat, adres ya da araç tipi değişti (yola çıkılmamış yolculuk; satırlar kilitli). Şoför kalır ya da havuza."""
    booking = leg.booking
    db.execute(delete(LegAlert).where(LegAlert.booking_leg_id == leg.id))
    leg.unassigned_alarm_at = None
    leg.meeting_guide_sent_at = None
    leg.passenger_status = leg.passenger_status_at = None
    if leg.flight is not None:
        leg.flight.purge_at = leg.pickup_at + bookings.FLIGHT_PURGE_FALLBACK
    passenger_ids.reschedule_purge(db, booking, now)
    db.flush()
    if leg.driver_id is not None:
        fits = any(c.vehicle.id == leg.vehicle_id for c in dispatch.eligible_candidates(
            db, leg, require_online=False, now=now, driver_id=leg.driver_id, per_vehicle=True))
        if fits:
            leg.driver_card_sent_at = None
            uetds.queue_trip_change(db, leg, now)
            trip_updates.to_driver(db, leg, "job_changed", pickup_at=local(leg.pickup_at))
        else:
            dispatch.release_leg(db, leg, actor_id=actor_id, now=now, ip=ip, reason="yolculuk değişti")
    db.flush()


def reschedule_after_cancelled_flight(
    db: Session, booking: Booking, leg_id: uuid.UUID, pickup_at: datetime, flight_no: str | None, *,
    actor_id: uuid.UUID, now: datetime, ip: str | None,
) -> BookingLeg:
    bookings.lock_booking(db, booking)
    leg = leg_of(booking, leg_id)
    if not can_reschedule(leg):
        raise Conflict("alış saati yalnızca uçuşunuz iptal olduysa değiştirilebilir", code="reschedule_not_allowed")
    booking_rules.check_pickup_lead(db, pickup_at, now)
    original = leg.refund_pickup_at or leg.pickup_at
    if pickup_at > original + RESCHEDULE_WITHIN:
        raise DomainError("yeni alış, ilk alış saatinizden en çok 14 gün sonra olabilir", code="reschedule_too_late",
                          details={"latest": (original + RESCHEDULE_WITHIN).isoformat()})
    check_leg_order(booking, leg, pickup_at)
    old = leg.pickup_at
    leg.refund_pickup_at = original
    leg.pickup_at = pickup_at
    if flight_no:
        _write_flight(leg, flight_no.upper().replace(" ", ""), None)
    else:
        leg.flight = None  # iptal olan uçuş artık bu yolculuğun değil; yeni numara sonradan eklenir
    after_change(db, leg, actor_id=actor_id, now=now, ip=ip)
    activity.record(db, booking.id, "leg.rescheduled", leg_id=leg.id,
                    data={"old_pickup_at": old.isoformat(), "pickup_at": pickup_at.isoformat()})
    audit.record(db, actor_id=actor_id, action="booking_leg.reschedule", entity_type="booking_leg", entity_id=leg.id,
                 changes={"old_pickup_at": old, "pickup_at": pickup_at, "reason": "uçuş iptal"}, ip=ip)
    db.flush()
    return leg
