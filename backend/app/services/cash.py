"""Şoföre nakit (K-84 personel girişi, K-95 Standart paket): kim ne kadar alır ve yolculuk sonu hesabı.

Standart pakette bacağın nakdi o bacağın şoför payına eşittir; şirket payı kaporayla alınmıştır. Bu yüzden olağan
durumda ne hakediş ne alacak oluşur. Günlük kiralamada bütün günlerin nakdi ilk gün, bütün günleri yapan şoföre
verilir; sonraki bir gün başka şoföre geçerse yeni şoföre hakediş, nakdi alan şoföre alacak yazılır.
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import func, select

from app import commission, packages
from app.errors import Conflict
from app.models import Booking, BookingLeg, DriverLedger, DriverReceivable, Payment
from app.models.enums import LegStatus, ManualPaymentMethod, PaymentProviderCode, PaymentStatus

ZERO = Decimal("0.00")
ON_BOARD = (LegStatus.STARTED, LegStatus.COMPLETED)


def _standard(booking: Booking) -> bool:
    return booking.payment_plan == packages.STANDARD


def _open(booking: Booking) -> list[BookingLeg]:
    return sorted((leg for leg in booking.legs if leg.status is not LegStatus.CANCELLED), key=lambda x: x.leg_order)


def collecting_leg(booking: Booking) -> BookingLeg | None:
    """Günlük kiralamada nakdin tamamının verildiği gün: iptal edilmemiş, yolcunun geldiği ilk gün."""
    return next((leg for leg in _open(booking) if leg.no_show_at is None), None)


def to_collect(leg: BookingLeg) -> Decimal | None:
    """Şoförün bu yolculukta yolcudan alacağı nakit; nakit yoksa None."""
    booking = leg.booking
    if booking.cash_by_driver:
        return booking.total_amount
    if not _standard(booking):
        return None
    if not booking.is_daily:
        return leg.cash_amount
    first = collecting_leg(booking)
    if first is None or first.id != leg.id:
        return None
    return sum((x.cash_amount or ZERO for x in _open(booking) if x.leg_order >= leg.leg_order), ZERO)


def remaining(booking: Booking) -> Decimal:
    """Müşterinin şoföre ödeyeceği toplam nakit (iptal edilen yolculuklar hariç)."""
    if not _standard(booking):
        return ZERO
    if booking.status.value == "iptal":
        return booking.cash_amount
    return sum((leg.cash_amount or ZERO for leg in _open(booking)), ZERO)


def day_cash_collected(booking: Booking) -> bool:
    """Günlük Standart: ilk gün başladıysa kalan günlerin nakdi şoföre verilmiştir."""
    first = collecting_leg(booking) if _standard(booking) and booking.is_daily else None
    return first is not None and first.status in ON_BOARD


def check_not_collected(booking: Booking) -> None:
    """Kalan günlerin nakdi ilk gün şoföre verildiyse müşteri kendisi iptal edemez; personel şoförle birlikte çözer."""
    if day_cash_collected(booking):
        raise Conflict("kalan günlerin nakit ödemesi şoföre verildi; iptal için bize ulaşın", code="day_cash_collected")


def held_by_driver(leg: BookingLeg) -> bool:
    """Günlük Standart'ta bu günün nakdi önceki bir gün şoföre verildi mi?"""
    booking = leg.booking
    return day_cash_collected(booking) and collecting_leg(booking).leg_order < leg.leg_order


def return_collected(db, booking: Booking, legs: list[BookingLeg]) -> None:
    """İptal edilecek günlerin nakdi şoföre verilmişse şoföre alacak yazar; müşteriye dönecek nakit budur. Bacaklar
    iptal edilmeden önce çağrılır."""
    if not day_cash_collected(booking):
        return
    holder = collecting_leg(booking).driver_id
    for leg in legs:
        if leg.cash_amount:
            _receivable(db, leg, holder, leg.cash_amount, leg.cash_amount)


def _returned(db, booking: Booking) -> Decimal:
    return db.scalar(select(func.coalesce(func.sum(DriverReceivable.collected_amount), 0)).join(
        BookingLeg, BookingLeg.id == DriverReceivable.booking_leg_id).where(
        BookingLeg.booking_id == booking.id, BookingLeg.status == LegStatus.CANCELLED))


def single_driver_required(booking: Booking) -> bool:
    """K-95: günlük Standart'ta nakit ilk gün verildiği için bütün günler tek şoföre gider. İlk gün başladıktan sonra
    personel kalan günü başka şoföre verebilir (hastalık, arıza)."""
    return booking.is_daily and _standard(booking) and not day_cash_collected(booking)


def settle(db, leg: BookingLeg, now, net_try) -> None:
    """Standart pakette biten yolculuk. `net_try(tutar)`: rezervasyonun para birimindeki tutarın TL karşılığı."""
    booking = leg.booking
    split = commission.leg_split(leg)
    due = to_collect(leg)
    if due:
        if booking.is_daily:
            due += _returned(db, booking)  # ilk gün sürerken iptal edilen günlerin nakdi de alınmıştı
        db.add(Payment(
            booking_id=booking.id, provider=PaymentProviderCode.MANUAL,
            merchant_oid=f"{booking.booking_code}N{leg.id.hex[:8].upper()}", amount=due, currency=booking.currency,
            status=PaymentStatus.PAID, paid_at=now, manual_method=ManualPaymentMethod.DRIVER_CASH, purpose="cash",
            note="sürücü yolcudan nakit tahsil etti",
        ))
    own = leg.cash_amount or ZERO
    first = collecting_leg(booking) if booking.is_daily else leg
    holder = first.driver_id if first is not None else leg.driver_id
    if holder != leg.driver_id:
        _receivable(db, leg, holder, own, own)
        _earning(db, leg, split, split.net, net_try)
    elif own > split.net:  # yolda şoför değiştiyse (K-101) önceki şoförün payını nakdi alan şirkete öder
        _receivable(db, leg, holder, own, own - split.net)
    elif own < split.net:
        _earning(db, leg, split, split.net - own, net_try)


def _receivable(db, leg: BookingLeg, driver_id, collected: Decimal, amount: Decimal) -> None:
    db.add(DriverReceivable(driver_id=driver_id, booking_leg_id=leg.id, collected_amount=collected, amount=amount,
                            currency=leg.booking.currency))


def _earning(db, leg: BookingLeg, split, net: Decimal, net_try) -> None:
    db.add(DriverLedger(driver_id=leg.driver_id, booking_leg_id=leg.id, gross_amount=net + split.commission,
                        commission_amount=split.commission, net_amount=net, currency=leg.booking.currency,
                        net_amount_try=net_try(net)))
