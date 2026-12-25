"""K-101: şoförün iş için personele ilettiği bildirimler ve işi bırakması.

- "Sorun yaşıyorum" (arıza, kaza, gecikme, diğer): personele anında alarm; konum, yeni şoförün gideceği yer için
  saklanır. Aynı türde açık bildirim varsa not ve konum güncellenir, ikinci alarm verilmez.
- İşi bırakma: alışa `driver_free_release_hours` saatten fazla varsa iş hemen havuza döner; azsa personele istek
  gider (kabul: havuza döner ya da başka şoföre verilir; ret: şoföre "iş sizde kalıyor").

Alarm, bildirimin commit'inden sonra verilir (`alarm`, çağıran uç commit eder).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session, object_session

from app.errors import Conflict, DomainError, NotFound
from app.localtime import LOCAL_TZ
from app.models import Booking, BookingLeg, Driver, TripIssue
from app.models.enums import LegStatus
from app.services import activity, audit, dispatch, incidents, system_settings, trip_updates

PROBLEM_KINDS = ("breakdown", "accident", "delay", "other")
RELEASE_REQUEST = "release_request"
EXTRA_PASSENGERS = "extra_passengers"
RELEASE_REASONS = ("vehicle", "health", "schedule", "other")
KIND_TITLES = {
    "breakdown": "Şoför arıza bildirdi", "accident": "Şoför kaza bildirdi", "delay": "Şoför gecikeceğini bildirdi",
    "other": "Şoför sorun bildirdi", RELEASE_REQUEST: "Şoför işi bırakmak istiyor",
    EXTRA_PASSENGERS: "Alışta fazla yolcu var",
}
CRITICAL_KINDS = ("breakdown", "accident")


def _own_leg(db: Session, driver: Driver, leg_id: uuid.UUID) -> BookingLeg:
    leg = db.get(BookingLeg, leg_id, with_for_update={"of": BookingLeg}, populate_existing=True)
    if leg is None or leg.driver_id != driver.id:
        raise NotFound("yolculuk bulunamadı")
    return leg


def has_open_release(leg: BookingLeg) -> bool:
    db = object_session(leg)
    return leg.status is LegStatus.ASSIGNED and db is not None and open_issue(db, leg.id, RELEASE_REQUEST) is not None


def open_issue(db: Session, leg_id: uuid.UUID, kind: str) -> TripIssue | None:
    return db.scalar(select(TripIssue).where(TripIssue.booking_leg_id == leg_id, TripIssue.kind == kind,
                                             TripIssue.status == "open"))


def report(db: Session, driver: Driver, leg_id: uuid.UUID, *, kind: str, note: str | None,
           lat: Decimal | None, lng: Decimal | None) -> tuple[TripIssue, bool]:
    """(bildirim, yeni mi) döner."""
    if kind not in PROBLEM_KINDS:
        raise DomainError("bilinmeyen sorun türü", code="invalid_issue_kind")
    leg = _own_leg(db, driver, leg_id)
    if leg.status not in dispatch.ACTIVE_LEG_STATUSES:
        raise Conflict("bu yolculuk için bildirim yapılamaz", code="trip_not_active")
    note = (note or "").strip()[:500] or None
    issue = open_issue(db, leg.id, kind)
    created = issue is None
    if issue is None:
        issue = TripIssue(booking_leg_id=leg.id, driver_id=driver.id, kind=kind, note=note, latitude=lat, longitude=lng)
        db.add(issue)
        activity.record(db, leg.booking_id, "leg.issue_reported", leg_id=leg.id, data={"kind": kind})
    else:
        issue.note = note or issue.note
        if lat is not None and lng is not None:
            issue.latitude, issue.longitude = lat, lng
    db.flush()
    return issue, created


def alarm(issue: TripIssue) -> None:
    leg = issue.leg
    incidents.alarm("driver_issue", KIND_TITLES[issue.kind], kind="operations",
                    level="critical" if issue.kind in CRITICAL_KINDS else "error", booking_id=leg.booking_id,
                    location=str(issue.id), context={"leg_id": leg.id, "issue_id": issue.id, "issue_kind": issue.kind,
                                                     "booking_code": leg.booking.booking_code})


def release(db: Session, driver: Driver, leg_id: uuid.UUID, *, reason: str, note: str | None, now: datetime,
            ip: str | None) -> TripIssue | None:
    """Şoför işi bırakır. Dönüş None: iş havuza döndü; aksi halde personele giden istek."""
    if reason not in RELEASE_REASONS:
        raise DomainError("bilinmeyen gerekçe", code="invalid_release_reason")
    leg = _own_leg(db, driver, leg_id)
    if leg.status is not LegStatus.ASSIGNED or leg.relay_at is not None:
        raise Conflict("yola çıkılan iş bırakılamaz; sorununuzu bildirin", code="trip_started")
    free = timedelta(hours=system_settings.get(db, "driver_free_release_hours"))
    if leg.pickup_at - now > free:
        dispatch.release_leg(db, leg, actor_id=driver.user_id, now=now, ip=ip, reason=reason, by_driver=True)
        return None
    if open_issue(db, leg.id, RELEASE_REQUEST) is not None:
        raise Conflict("isteğiniz operasyona iletildi, yanıt bekleniyor", code="issue_already_open")
    issue = TripIssue(booking_leg_id=leg.id, driver_id=driver.id, kind=RELEASE_REQUEST, reason=reason,
                      note=(note or "").strip()[:500] or None)
    db.add(issue)
    activity.record(db, leg.booking_id, "leg.release_requested", leg_id=leg.id, data={"reason": reason})
    db.flush()
    return issue


def report_passengers(db: Session, driver: Driver, leg_id: uuid.UUID, count: int) -> tuple[bool, TripIssue | None]:
    """K-103: alışta yolcu fazla çıktı. Araca sığıyorsa kişi sayısı güncellenir ve kimlik formu müşteriye gider;
    sığmıyorsa personele bildirilir. Dönüş: (sığıyor mu, yeni açılan bildirim)."""
    leg = _own_leg(db, driver, leg_id)
    booking = leg.booking
    if leg.status not in dispatch.ACTIVE_LEG_STATUSES:
        raise Conflict("bu yolculuk için bildirim yapılamaz", code="trip_not_active")
    db.refresh(booking, with_for_update={"of": Booking}, attribute_names=["passenger_count", "status"])
    if count <= booking.passenger_count:
        raise DomainError("kişi sayısı rezervasyondakinden fazla olmalı", code="not_more_passengers",
                          details={"current": booking.passenger_count})
    if count <= booking.vehicle_type.capacity:
        set_passenger_count(db, leg, count, actor_id=driver.user_id)
        return True, None
    issue = open_issue(db, leg.id, EXTRA_PASSENGERS)
    created = issue is None
    if issue is None:
        issue = TripIssue(booking_leg_id=leg.id, driver_id=driver.id, kind=EXTRA_PASSENGERS)
        db.add(issue)
        activity.record(db, booking.id, "leg.issue_reported", leg_id=leg.id, data={"kind": EXTRA_PASSENGERS})
    issue.passenger_count = count
    db.flush()
    return False, issue if created else None


def set_passenger_count(db: Session, leg: BookingLeg, count: int, *, actor_id: uuid.UUID) -> None:
    """Kişi sayısını artırır (ek ücret yok) ve eksik yolcuların kimlik formunu müşteriye gönderir."""
    booking = leg.booking
    old, booking.passenger_count = booking.passenger_count, count
    activity.record(db, booking.id, "booking.passenger_count", leg_id=leg.id, data={"old": old, "count": count})
    audit.record(db, actor_id=actor_id, action="booking.passenger_count", entity_type="booking",
                 entity_id=booking.id, changes={"old": old, "count": count})
    db.flush()
    trip_updates.to_customer(db, leg, "extra_passengers_form", count=count)


def close(issue: TripIssue, resolution: str, *, actor_id: uuid.UUID | None, now: datetime,
          note: str | None = None) -> None:
    issue.status, issue.resolution, issue.resolved_by, issue.resolved_at = "resolved", resolution, actor_id, now
    issue.resolution_note = (note or "").strip()[:500] or None


def close_for_driver(db: Session, leg: BookingLeg, driver_id: uuid.UUID, resolution: str, *,
                     actor_id: uuid.UUID | None, now: datetime) -> None:
    """Şoför işten ayrılınca onun açık sorun ve bırakma bildirimleri kapanır (fazla yolcu bildirimi kalır)."""
    for issue in db.scalars(select(TripIssue).where(TripIssue.booking_leg_id == leg.id, TripIssue.status == "open",
                                                    TripIssue.driver_id == driver_id,
                                                    TripIssue.kind != EXTRA_PASSENGERS)):
        close(issue, resolution, actor_id=actor_id, now=now)


def open_issues(db: Session, limit: int) -> list[TripIssue]:
    return list(db.scalars(select(TripIssue).where(TripIssue.status == "open")
                           .order_by(TripIssue.created_at).limit(limit)))


def resolve(db: Session, issue_id: uuid.UUID, *, action: str, note: str | None, actor_id: uuid.UUID, now: datetime,
            ip: str | None) -> TripIssue:
    """action: done (kapat) | reject (bırakma isteği reddi) | release_to_pool (iş havuza döner)."""
    issue = db.get(TripIssue, issue_id)
    if issue is None:
        raise NotFound("bildirim bulunamadı")
    leg = db.get(BookingLeg, issue.booking_leg_id, with_for_update={"of": BookingLeg}, populate_existing=True)
    db.refresh(issue)
    if issue.status != "open":
        raise Conflict("bildirim zaten kapatıldı", code="issue_closed")
    if action == "release_to_pool":
        if leg.driver_id != issue.driver_id or leg.status is not LegStatus.ASSIGNED or leg.relay_at is not None:
            raise Conflict("yalnızca yola çıkılmamış iş havuza döner; yoldaki işi başka şoföre verin",
                           code="leg_not_releasable")
        dispatch.release_leg(db, leg, actor_id=actor_id, now=now, ip=ip, reason=issue.reason or issue.kind)
    elif action == "reject":
        if issue.kind != RELEASE_REQUEST:
            raise DomainError("yalnızca bırakma isteği reddedilir", code="invalid_issue_action")
        if leg.driver_id == issue.driver_id:
            trip_updates.to_driver(db, leg, "release_rejected",
                                   pickup_at=leg.pickup_at.astimezone(LOCAL_TZ).strftime("%d.%m %H:%M"))
    if issue.status == "open":
        close(issue, action, actor_id=actor_id, now=now, note=note)
    audit.record(db, actor_id=actor_id, action="trip_issue.resolve", entity_type="trip_issue", entity_id=issue.id,
                 changes={"kind": issue.kind, "action": action, "leg_id": leg.id}, ip=ip)
    return issue
