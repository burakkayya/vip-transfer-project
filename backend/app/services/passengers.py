"""K-94: rezervasyondaki yolcu kimlikleri (U-ETDS yolcu listesi).

Yolcu sayısı kadar kayıt zorunludur. Uyruk `TR` ise kimlik no algoritması geçerli 11 haneli TC kimlik no, değilse
5-20 karakter harf ve rakamdan oluşan pasaport no olmalıdır. Kayıtlar şifreli tutulur ve son bacağın alışından
24 saat sonra (iptalde iptalden 24 saat sonra) silinir (jobs.purge_passenger_identities).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.errors import Conflict, DomainError
from app.models.enums import BookingStatus

if TYPE_CHECKING:
    from app.models import Booking

PURGE_AFTER = timedelta(hours=24)
_EDITABLE = (BookingStatus.PENDING_PAYMENT, BookingStatus.CONFIRMED, BookingStatus.ASSIGNED,
             BookingStatus.IN_PROGRESS)
_PASSPORT_RE = re.compile(r"^[A-Z0-9]{5,20}$")


@dataclass(frozen=True)
class PassengerInput:
    first_name: str
    last_name: str
    nationality: str  # ISO-3166 alpha-2
    gender: str  # E | K
    id_number: str


def is_valid_tc(no: str) -> bool:
    """TC kimlik no: 11 hane, ilk hane 0 değil; 10. hane = ((tekler × 7) − çiftler) mod 10,
    11. hane = ilk 10 hanenin toplamı mod 10."""
    if len(no) != 11 or not no.isascii() or not no.isdigit() or no[0] == "0":
        return False
    d = [int(c) for c in no]
    odd = d[0] + d[2] + d[4] + d[6] + d[8]
    even = d[1] + d[3] + d[5] + d[7]
    if (odd * 7 - even) % 10 != d[9]:
        return False
    return sum(d[:10]) % 10 == d[10]


def validate_passengers(items: list[PassengerInput], passenger_count: int) -> None:
    if len(items) != passenger_count:
        raise DomainError("yolcu sayısı kadar yolcu kimliği girilmeli", code="passenger_list_mismatch",
                          details={"expected": passenger_count, "given": len(items)})
    for index, p in enumerate(items, start=1):
        if p.nationality == "TR":
            if not is_valid_tc(p.id_number):
                raise DomainError("TC kimlik numarası geçersiz", code="invalid_tc_number",
                                  details={"position": index})
        elif not _PASSPORT_RE.match(p.id_number):
            raise DomainError("pasaport numarası 5-20 harf ve rakam olmalı", code="invalid_passport_number",
                              details={"position": index})


@dataclass(frozen=True)
class PassengerPatch:
    """Düzeltilen yolcu (`position` 1'den): `id_number` None ise kayıtlı numara korunur (personel yalnızca son 3 haneyi görür)."""

    position: int
    first_name: str
    last_name: str
    nationality: str
    gender: str
    id_number: str | None


_FIELDS = ("first_name", "last_name", "nationality", "gender", "id_number")


def correct_passengers(db: Session, booking: Booking, items: list[PassengerPatch], *, actor_id, ip: str | None,
                       now: datetime) -> bool:
    """Personel düzeltmesi: yalnızca verilen yolcular değişir (başka personelin diğer yolcudaki düzeltmesi geri
    alınmasın). Bildirilmiş ya da hatalı U-ETDS kayıtları yeni listeyle kuyruğa alınır; döner: alındı mı. Denetim kaydına yalnızca sıra ve alan adları yazılır.
    Çağıran commit eder."""
    from app.models import BookingPassenger
    from app.services import audit, bookings, uetds

    bookings.lock_booking(db, booking)
    purge_at = purge_at_for(booking, now)
    if booking.status not in _EDITABLE or purge_at <= now:
        raise Conflict("bu rezervasyonun yolcu kimlikleri artık değiştirilemez", code="passengers_not_editable")
    rows = {p.position: p for p in db.scalars(
        select(BookingPassenger).where(BookingPassenger.booking_id == booking.id)
        .with_for_update(of=BookingPassenger).execution_options(populate_existing=True))}
    current = {pos: PassengerInput(*(getattr(row, f) for f in _FIELDS)) for pos, row in rows.items()}
    last = max(item.position for item in items)
    if last > booking.passenger_count:
        raise DomainError("yolcu sayısını aşan yolcu sırası", code="passenger_list_mismatch",
                          details={"expected": booking.passenger_count, "given": last})
    for item in items:
        position, row, id_number = item.position, rows.get(item.position), item.id_number
        if id_number is None:
            if row is None or row.nationality != item.nationality:
                raise DomainError("yolcunun kimlik numarası girilmeli", code="passenger_id_required",
                                  details={"position": position})
            id_number = row.id_number
        current[position] = PassengerInput(item.first_name, item.last_name, item.nationality, item.gender, id_number)
    merged = [current[position] for position in sorted(current)]
    validate_passengers(merged, booking.passenger_count)

    changes = []
    for position, p in enumerate(merged, start=1):
        row = rows.get(position)
        fields = [f for f in _FIELDS if row is None or getattr(row, f) != getattr(p, f)]
        if not fields:
            continue
        if row is None:
            row = BookingPassenger(booking_id=booking.id, position=position, purge_at=purge_at)
            db.add(row)
        for f in fields:
            setattr(row, f, getattr(p, f))
        changes.append({"position": position, "fields": fields})
    if not changes:
        return False
    db.flush()
    db.expire(booking, ["passengers"])
    resubmitted = uetds.queue_passenger_change(db, booking, now)
    audit.record(db, actor_id=actor_id, action="booking.passengers_corrected", entity_type="booking",
                 entity_id=booking.id, changes={"passengers": changes}, ip=ip)
    return resubmitted


def missing_count(booking: Booking) -> int:
    """K-103: yolcu sayısı sonradan arttıysa kimliği girilmemiş yolcu sayısı (yolculuk bitince ve iptalde 0)."""
    from app.models.enums import LegStatus

    if booking.status not in _EDITABLE[1:] or all(
            leg.status in (LegStatus.COMPLETED, LegStatus.CANCELLED) for leg in booking.legs):
        return 0
    return max(booking.passenger_count - len(booking.passengers), 0)


def add_passengers(db: Session, booking: Booking, items: list[PassengerInput], *, actor_id, ip: str | None,
                   now: datetime) -> None:
    """K-103: müşteri, sonradan artan yolcuların kimliklerini ekler (kayıtlı yolcular değişmez). Çağıran commit eder."""
    from app.models import BookingPassenger
    from app.services import audit, bookings, uetds

    bookings.lock_booking(db, booking)
    db.expire(booking, ["passengers"])
    missing = missing_count(booking)
    if missing == 0:
        raise Conflict("eklenecek yolcu yok", code="no_missing_passengers")
    validate_passengers(items, missing)
    purge_at, first = purge_at_for(booking, now), len(booking.passengers) + 1
    for position, p in enumerate(items, start=first):
        booking.passengers.append(BookingPassenger(position=position, purge_at=purge_at,
                                                   **{f: getattr(p, f) for f in _FIELDS}))
    db.flush()
    uetds.queue_passenger_change(db, booking, now)
    audit.record(db, actor_id=actor_id, action="booking.passengers_added", entity_type="booking",
                 entity_id=booking.id, changes={"count": len(items)}, ip=ip)


def purge_at_for(booking: Booking, now: datetime) -> datetime:
    """Yolcu kimliğinin silineceği an: iptal edildiyse iptalden, değilse iptal edilmemiş son bacağın alışından
    24 saat sonra (günlük kiralamada iptal edilen gün sayılmaz). Bütün bacaklar iptalse `now`'dan 24 saat sonra."""
    from app.models.enums import LegStatus

    if booking.cancelled_at is not None:
        return booking.cancelled_at + PURGE_AFTER
    open_pickups = [leg.pickup_at for leg in booking.legs if leg.status is not LegStatus.CANCELLED]
    if not open_pickups:
        return now + PURGE_AFTER
    return max(open_pickups) + PURGE_AFTER


def reschedule_purge(db: Session, booking: Booking, now: datetime) -> None:
    """Rezervasyon iptal edildiğinde (ya da tarihi değiştiğinde) silme anını yeniden hesaplar."""
    from app.models import BookingPassenger

    db.execute(update(BookingPassenger).where(BookingPassenger.booking_id == booking.id)
               .values(purge_at=purge_at_for(booking, now)).execution_options(synchronize_session="fetch"))


def mask_id_number(no: str) -> str:
    """KVKK dökümü ve ekranlar için: yalnızca son 3 hane görünür."""
    return "*" * max(len(no) - 3, 0) + no[-3:]
