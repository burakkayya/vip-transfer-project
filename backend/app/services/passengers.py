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

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.errors import DomainError

if TYPE_CHECKING:
    from app.models import Booking

PURGE_AFTER = timedelta(hours=24)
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
