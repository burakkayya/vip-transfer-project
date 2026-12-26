"""K-101: dakikalık operasyon nöbeti. Her uyarı bacak başına bir kez verilir (`leg_alerts`).

- Gecikme: alışa `depart_reminder_minutes` kala yola çıkmamış şoföre hatırlatma, `depart_alarm_minutes` kala
  personele alarm, alış saati geçince müşteriye "şoförünüz gecikiyor".
- Bitirilmeyen yolculuk: tahmini varıştan sonra şoföre hatırlatma, sonra personele alarm (otomatik kapatma yok).
- Şoförü olmayan iş: `unassigned_early_alarm_hours` kala erken alarm (ikincisi `uetds.alarm_unassigned`). Müşteriye
  otomatik mesaj gitmez.
- Rötar çakışması: geciken uçuş şoförün sonraki işine yetişmesini engelliyorsa şoföre ve personele uyarı.
- Yeni iş: havuza düşen planlı iş uygun şoförlere bildirilir; gece yalnızca acil olan, kalanı sabah.

Alış anı uçuşa göre kayar (`driver_tools.expected_at`): uçağı rötarlı yolcunun şoförü geç kalmış sayılmaz.
Personel alarmları commit'ten sonra verilir (olay kaydı ayrı bağlantıda yazılır, işlem kilidini beklemesin).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import exists, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app import commission
from app.localtime import LOCAL_TZ
from app.models import Booking, BookingCharge, BookingLeg, DispatchOffer, FlightInfo, LegAlert, Region, TripEvent
from app.models.enums import (
    BookingStatus,
    BookingType,
    FlightDirection,
    LegStatus,
    OfferStatus,
    RegionType,
    ServiceType,
    TripEventType,
)
from app.providers import flights as fl
from app.services import charges, dispatch, driver_tools, eta, incidents, system_settings, trip_updates

ACTIVE_BOOKING = (BookingStatus.CONFIRMED, BookingStatus.ASSIGNED, BookingStatus.IN_PROGRESS)
# Alıştan bu kadar sonrasına dek bakılır (çalışmamış bir görevden kalan eski işler için uyarı yağmaz).
LOOKBACK = timedelta(hours=6)
QUIET_FROM, QUIET_UNTIL = 23, 7  # yerel saat
BATCH = 200


@dataclass
class _Alarms:
    items: list[dict] = field(default_factory=list)

    def add(self, code: str, title: str, leg: BookingLeg, *, level: str = "error", **context) -> None:
        self.items.append({"code": code, "title": title, "level": level, "booking_id": leg.booking_id,
                           "location": str(leg.id),
                           "context": {"leg_id": leg.id, "booking_code": leg.booking.booking_code, **context}})

    def send(self) -> None:
        for item in self.items:
            incidents.alarm(item.pop("code"), item.pop("title"), kind="operations", **item)


def once(db: Session, leg_id: uuid.UUID, code: str) -> bool:
    """Uyarı bu bacak için ilk kez veriliyorsa kaydeder ve True döner (eşzamanlı çalışmada tek kazanan)."""
    return db.execute(insert(LegAlert).values(id=uuid.uuid4(), booking_leg_id=leg_id, code=code)
                      .on_conflict_do_nothing().returning(LegAlert.id)).first() is not None


def is_quiet(now: datetime) -> bool:
    hour = now.astimezone(LOCAL_TZ).hour
    return hour >= QUIET_FROM or hour < QUIET_UNTIL


def _minutes(db: Session, key: str) -> timedelta:
    return timedelta(minutes=system_settings.get(db, key))


def _without_alert(code: str):
    return ~exists().where(LegAlert.booking_leg_id == BookingLeg.id, LegAlert.code == code)


def _late_departures(db: Session, now: datetime, alarms: _Alarms) -> int:
    remind, alarm = _minutes(db, "depart_reminder_minutes"), _minutes(db, "depart_alarm_minutes")
    legs = db.scalars(
        select(BookingLeg).join(Booking, Booking.id == BookingLeg.booking_id)
        .where(Booking.status.in_(ACTIVE_BOOKING), BookingLeg.status == LegStatus.ASSIGNED,
               BookingLeg.driver_id.is_not(None), BookingLeg.relay_at.is_(None),
               BookingLeg.pickup_at <= now + remind, BookingLeg.pickup_at > now - LOOKBACK,
               _without_alert("driver_late"))
        .order_by(BookingLeg.pickup_at).limit(BATCH))
    count = 0
    for leg in legs:
        if leg.flight is not None and leg.flight.status in (fl.CANCELLED, fl.DIVERTED):
            continue  # K-102: yolcu bu saatte gelmiyor; personele uçuş alarmı verildi
        left = driver_tools.expected_at(leg) - now
        if left <= remind and left > timedelta(0) and once(db, leg.id, "depart_reminder"):
            trip_updates.to_driver(db, leg, "depart_reminder", minutes=max(1, int(left.total_seconds() // 60)),
                                   pickup_at=leg.pickup_at.astimezone(LOCAL_TZ).strftime("%H:%M"))
            count += 1
        if left <= alarm and once(db, leg.id, "driver_not_departed"):
            alarms.add("driver_not_departed", "Şoför hâlâ yola çıkmadı", leg, driver_id=leg.driver_id,
                       pickup_at=leg.pickup_at)
            count += 1
        if left <= timedelta(0) and once(db, leg.id, "driver_late"):
            trip_updates.to_customer(db, leg, "driver_late")
            count += 1
    return count


def _unassigned(db: Session, now: datetime, alarms: _Alarms) -> int:
    early = timedelta(hours=system_settings.get(db, "unassigned_early_alarm_hours"))
    late = timedelta(hours=system_settings.get(db, "unassigned_alarm_hours"))
    legs = db.scalars(
        select(BookingLeg).join(Booking, Booking.id == BookingLeg.booking_id)
        .where(Booking.status.in_(ACTIVE_BOOKING), BookingLeg.status == LegStatus.PENDING,
               BookingLeg.driver_id.is_(None), BookingLeg.pickup_at <= now + early,
               BookingLeg.pickup_at > now + late, _without_alert("leg_unassigned_early"))
        .order_by(BookingLeg.pickup_at).limit(BATCH))
    count = 0
    for leg in legs:
        if once(db, leg.id, "leg_unassigned_early"):
            alarms.add("leg_unassigned_early", "Yaklaşan işin şoförü yok", leg, level="warning",
                       pickup_at=leg.pickup_at)
            count += 1
    return count


def _unfinished(db: Session, now: datetime, alarms: _Alarms) -> int:
    remind, alarm = _minutes(db, "finish_reminder_minutes"), _minutes(db, "finish_alarm_minutes")
    started = (select(TripEvent.booking_leg_id, func.max(TripEvent.occurred_at).label("at"))
               .where(TripEvent.event_type == TripEventType.STARTED).group_by(TripEvent.booking_leg_id).subquery())
    rows = db.execute(
        select(BookingLeg, started.c.at).join(started, started.c.booking_leg_id == BookingLeg.id)
        .where(BookingLeg.status == LegStatus.STARTED, BookingLeg.driver_id.is_not(None),
               started.c.at <= now - remind, _without_alert("trip_not_finished"))
        .order_by(started.c.at).limit(BATCH)).all()
    count = 0
    for leg, at in rows:
        over = now - (at + timedelta(minutes=dispatch.planned_minutes(leg)))
        if over >= remind and once(db, leg.id, "finish_reminder"):
            trip_updates.to_driver(db, leg, "finish_reminder")
            count += 1
        if over >= alarm and once(db, leg.id, "trip_not_finished"):
            alarms.add("trip_not_finished", "Yolculuk bitirilmedi", leg, driver_id=leg.driver_id, started_at=at)
            count += 1
    return count


def _overages(db: Session, alarms: _Alarms) -> int:
    """K-103: hesaplanan günlük aşım personel onayı bekliyor (gün başına bir kez haber verilir)."""
    legs = db.scalars(select(BookingLeg).join(BookingCharge, BookingCharge.booking_leg_id == BookingLeg.id)
                      .where(BookingCharge.status == charges.WAITING, _without_alert("overage_pending")).limit(BATCH))
    count = 0
    for leg in legs:
        if once(db, leg.id, "overage_pending"):
            alarms.add("overage_pending", "Günlük kiralama aşımı onay bekliyor", leg, level="warning")
            count += 1
    return count


def _flight_clashes(db: Session, now: datetime, alarms: _Alarms) -> int:
    """Rötarlı uçuşun yolcusunu bekleyen şoför sonraki işine yetişemeyecekse bir kez uyarır (işlem yapmaz)."""
    legs = db.scalars(
        select(BookingLeg).join(FlightInfo, FlightInfo.booking_leg_id == BookingLeg.id)
        .where(BookingLeg.driver_id.is_not(None),
               BookingLeg.status.in_((LegStatus.ASSIGNED, LegStatus.EN_ROUTE, LegStatus.ARRIVED)),
               FlightInfo.direction == FlightDirection.ARRIVAL, FlightInfo.estimated_at.is_not(None),
               FlightInfo.estimated_at > BookingLeg.pickup_at - timedelta(hours=1),
               BookingLeg.pickup_at > now - timedelta(hours=24), BookingLeg.pickup_at < now + timedelta(hours=24))
        .limit(BATCH)).all()
    count = 0
    for leg in legs:
        start = driver_tools.expected_at(leg)
        if start <= leg.pickup_at:
            continue
        following = db.scalar(
            select(BookingLeg).where(BookingLeg.driver_id == leg.driver_id, BookingLeg.id != leg.id,
                                     BookingLeg.status == LegStatus.ASSIGNED, BookingLeg.pickup_at > leg.pickup_at)
            .order_by(BookingLeg.pickup_at).limit(1))
        if following is None:
            continue
        done = start + timedelta(minutes=dispatch.planned_minutes(leg))
        drive = timedelta(minutes=eta.estimate_minutes(eta.dropoff_point(leg), eta.pickup_point(following)))
        if done + drive <= driver_tools.expected_at(following):
            continue
        if once(db, following.id, "job_clash"):
            time = following.pickup_at.astimezone(LOCAL_TZ).strftime("%H:%M")
            trip_updates.to_driver(db, following, "job_clash", time=time)
            alarms.add("driver_job_clash", "Rötar nedeniyle şoför sonraki işine yetişemeyebilir", following,
                       driver_id=leg.driver_id, delayed_leg_id=leg.id, delayed_booking=leg.booking.booking_code)
            count += 1
    return count


def _new_jobs(db: Session, now: datetime) -> int:
    """Havuzdaki planlı işi uygun şoförlere bir kez bildirir. Anlık işte teklif zaten gider (`offer_leg`)."""
    q = (select(BookingLeg).join(Booking, Booking.id == BookingLeg.booking_id)
         .where(Booking.status.in_(ACTIVE_BOOKING), Booking.booking_type == BookingType.SCHEDULED,
                BookingLeg.status == LegStatus.PENDING, BookingLeg.driver_id.is_(None),
                BookingLeg.pickup_at > now, _without_alert("new_job")))
    if is_quiet(now):
        q = q.where(BookingLeg.pickup_at <= now + timedelta(hours=system_settings.get(db, "new_job_urgent_hours")))
    count = 0
    for leg in db.scalars(q.order_by(BookingLeg.pickup_at).limit(BATCH)):
        if not once(db, leg.id, "new_job"):
            continue
        booking = leg.booking
        if booking.is_daily and any(other.leg_order < leg.leg_order and other.status is LegStatus.PENDING
                                    and other.driver_id is None for other in booking.legs):
            continue  # günlük kiralamada bütün günler için tek bildirim (ilk açık gün üzerinden)
        declined = set(db.scalars(select(DispatchOffer.driver_id).where(
            DispatchOffer.booking_leg_id == leg.id, DispatchOffer.status == OfferStatus.REJECTED)))
        for c in dispatch.eligible_candidates(db, leg, require_online=False, now=now):
            if c.driver.id in declined:
                continue
            trip_updates.to_driver(db, leg, "new_job", driver=c.driver,
                                   pickup_at=leg.pickup_at.astimezone(LOCAL_TZ).strftime("%d.%m %H:%M"),
                                   amount=f"{commission.leg_split(leg).net:.2f}", currency=booking.currency.value)
            count += 1
    return count


def _missing_flight_no(db: Session, now: datetime) -> int:
    """K-102: havalimanından alışa bir gün kala uçuş numarası yoksa müşteriye bir kez hatırlatır (gece beklenir).
    Rezervasyonu yeni yapan müşteri uyarıyı ekranda gördüğü için hemen ileti almaz."""
    if is_quiet(now):
        return 0
    legs = db.scalars(
        select(BookingLeg).join(Booking, Booking.id == BookingLeg.booking_id)
        .join(Region, Region.id == BookingLeg.pickup_region_id)
        .where(Booking.status.in_(ACTIVE_BOOKING), Booking.service_type == ServiceType.TRANSFER,
               Booking.created_at <= now - timedelta(hours=2), Region.type == RegionType.AIRPORT,
               BookingLeg.status.in_((LegStatus.PENDING, LegStatus.ASSIGNED)),
               BookingLeg.pickup_at <= now + timedelta(hours=24), BookingLeg.pickup_at > now + timedelta(hours=1),
               ~exists().where(FlightInfo.booking_leg_id == BookingLeg.id), _without_alert("flight_no_missing"))
        .order_by(BookingLeg.pickup_at).limit(BATCH))
    count = 0
    for leg in legs:
        if once(db, leg.id, "flight_no_missing"):
            trip_updates.to_customer(db, leg, "flight_no_missing")
            count += 1
    return count


def run(db: Session, now: datetime) -> int:
    alarms = _Alarms()
    count = (_late_departures(db, now, alarms) + _unassigned(db, now, alarms) + _unfinished(db, now, alarms)
             + _flight_clashes(db, now, alarms) + _overages(db, alarms) + _new_jobs(db, now) + _missing_flight_no(db, now))
    db.commit()
    alarms.send()
    return count
