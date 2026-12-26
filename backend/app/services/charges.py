"""K-103 ek ödemeler: günlük kiralamada paket aşımı ve personelin yaptığı değişikliğin fiyat farkı.

- Aşım gün bitince hesaplanır ve personel onayını bekler; onaylanınca müşteriye ödeme bağlantısı gider.
- Değişiklik farkını personel girer; onay beklemeden müşteriye gider.
- Ödeme bahşiş gibi ayrı bir tahsilattır (`Payment.purpose="charge"`), rezervasyonun kendi ödemesine karışmaz.
- Komisyon rezervasyon oranıyla alınır, kalanı yolculuk tamamlanınca şoförün hakedişine eklenir (`kind="extra"`).
- Rezervasyon ya da yolculuk iptal olursa ödenmemiş istek kapanır; ödenmiş değişiklik farkı aynı oranla iade edilir.
"""

from __future__ import annotations

import logging
import secrets
import uuid
from datetime import datetime, timedelta
from decimal import ROUND_DOWN, Decimal

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.commission import split
from app.errors import Conflict, DomainError, NotFound
from app.models import (
    Booking, BookingCharge, BookingChargeShare, BookingLeg, Customer, DriverLedger, Invoice, Payment, Refund,
)
from app.models.enums import Currency, LedgerStatus, LegStatus, PaymentStatus
from app.providers.payments import Checkout, CheckoutRequest, PaymentProvider
from app.services import activity, audit, trip_updates
from app.services.quotes import latest_exchange_rate

log = logging.getLogger(__name__)

OVERAGE, CHANGE = "daily_overage", "change_difference"
WAITING, OPEN, PAID, CANCELLED, REFUNDED = "onay_bekliyor", "odeme_bekliyor", "odendi", "iptal", "iade"
MESSAGE = {OVERAGE: "overage_charge", CHANGE: "change_charge"}
MAX_EUR, MAX_TRY = Decimal("2000"), Decimal("100000")
# payments.CHECKOUT_REUSE_WINDOW ile aynı mantık: aynı anda tek canlı ödeme sayfası.
REUSE_WINDOW = timedelta(minutes=31)


def _check_amount(amount: Decimal, currency: Currency) -> Decimal:
    amount = amount.quantize(Decimal("0.01"))
    limit = MAX_TRY if currency is Currency.TRY else MAX_EUR
    if not 0 < amount <= limit:
        raise DomainError("ek ödeme tutarı geçersiz", code="invalid_charge_amount", details={"max": str(limit)})
    return amount


def awaiting_approval(db: Session, limit: int) -> list[BookingCharge]:
    return list(db.scalars(select(BookingCharge).where(BookingCharge.status == WAITING)
                           .order_by(BookingCharge.created_at).limit(limit)))


def _lock(db: Session, charge_id: uuid.UUID) -> BookingCharge:
    charge = db.scalar(select(BookingCharge).where(BookingCharge.id == charge_id)
                       .with_for_update(of=BookingCharge).execution_options(populate_existing=True))
    if charge is None:
        raise NotFound("ek ödeme bulunamadı")
    return charge


def _ask_customer(db: Session, charge: BookingCharge) -> None:
    leg = db.get(BookingLeg, charge.booking_leg_id)
    trip_updates.to_customer(db, leg, MESSAGE[charge.kind], amount=f"{charge.amount:.2f} {charge.currency.value}")


def sync_overage(db: Session, leg: BookingLeg) -> BookingCharge | None:
    """Biten günün aşımını onay bekleyen kayda yazar (km sonradan girilince ya da düzeltilince yenilenir).
    Personelin karar verdiği kayıt değişmez. Yeni kayıt oluştuysa döner (çağıran commit'ten sonra haber verir)."""
    from app.services import daily_rental

    booking = leg.booking
    if not booking.is_daily or leg.status is not LegStatus.COMPLETED or leg.no_show_at is not None:
        return None
    usage = daily_rental.day_usage(db, booking, leg)
    if usage is None:
        return None
    charge = db.scalar(select(BookingCharge).where(BookingCharge.booking_leg_id == leg.id,
                                                   BookingCharge.kind == OVERAGE).with_for_update(of=BookingCharge))
    if charge is not None and charge.status != WAITING:
        return None
    if usage.extra_amount <= 0:
        if charge is not None:
            booking.charges.remove(charge)
        return None
    created = charge is None
    if charge is None:
        charge = BookingCharge(booking_id=booking.id, booking_leg_id=leg.id, kind=OVERAGE, status=WAITING,
                               currency=booking.currency, amount=usage.extra_amount)
        booking.charges.append(charge)
    charge.amount, charge.extra_hours, charge.extra_km = usage.extra_amount, usage.extra_hours, usage.extra_km
    db.flush()
    return charge if created else None


def _split_by_weight(amount: Decimal, weights: dict[uuid.UUID, Decimal]) -> dict[uuid.UUID, Decimal]:
    """Tutarı yolculukların kendi farkı oranında böler; kuruş artığı son yolculuğa kalır."""
    if min(weights.values()) <= 0:
        weights = {leg_id: Decimal(1) for leg_id in weights}
    total, left, out = sum(weights.values()), amount, {}
    for leg_id, weight in weights.items():
        out[leg_id] = (amount * weight / total).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
        left -= out[leg_id]
    out[leg_id] += left
    return {k: v for k, v in out.items() if v > 0}


def create_change(db: Session, leg: BookingLeg, amount: Decimal, *, actor_id: uuid.UUID, now: datetime,
                  ip: str | None, weights: dict[uuid.UUID, Decimal] | None = None) -> BookingCharge:
    """`weights`: fark birden çok yolculuğu kapsıyorsa (araç tipi) yolculuk → o yolculuğun kendi farkı."""
    booking = leg.booking
    if booking.partner_id is not None:
        raise Conflict("fark misafirden istenmez; tutarı otelle görüşün", code="partner_booking")
    charge = BookingCharge(booking_id=booking.id, booking_leg_id=leg.id, kind=CHANGE, status=OPEN,
                           currency=booking.currency, amount=_check_amount(amount, booking.currency),
                           approved_by=actor_id, approved_at=now)
    if weights is not None and len(weights) > 1:
        charge.shares = [BookingChargeShare(booking_leg_id=leg_id, amount=part)
                         for leg_id, part in _split_by_weight(charge.amount, weights).items()]
    booking.charges.append(charge)
    db.flush()
    audit.record(db, actor_id=actor_id, action="charge.create", entity_type="booking_charge", entity_id=charge.id,
                 changes={"booking_code": booking.booking_code, "kind": CHANGE, "amount": charge.amount,
                          "currency": booking.currency}, ip=ip)
    _ask_customer(db, charge)
    return charge


def approve(db: Session, charge_id: uuid.UUID, *, amount: Decimal | None, actor_id: uuid.UUID, now: datetime,
            ip: str | None) -> BookingCharge:
    """Aşımı onaylar; personel tutarı düşürebilir ya da düzeltebilir. Müşteriye ödeme haberi gider."""
    charge = _lock(db, charge_id)
    if charge.status != WAITING:
        raise Conflict("bu aşım için karar verilmiş", code="charge_already_decided")
    old = charge.amount
    if amount is not None:
        charge.amount = _check_amount(amount, charge.currency)
    charge.status, charge.approved_by, charge.approved_at = OPEN, actor_id, now
    audit.record(db, actor_id=actor_id, action="charge.approve", entity_type="booking_charge", entity_id=charge.id,
                 changes={"amount": charge.amount, "calculated": old, "currency": charge.currency}, ip=ip)
    activity.record(db, charge.booking_id, "charge.approved", leg_id=charge.booking_leg_id,
                    data={"kind": charge.kind, "amount": charge.amount, "currency": charge.currency})
    db.flush()
    _ask_customer(db, charge)
    return charge


def cancel(db: Session, charge_id: uuid.UUID, *, reason: str, actor_id: uuid.UUID, now: datetime,
           ip: str | None) -> BookingCharge:
    charge = _lock(db, charge_id)
    if charge.status not in (WAITING, OPEN):
        raise Conflict("ödenmiş ya da kapanmış ek ödeme iptal edilemez", code="charge_not_open")
    charge.status, charge.note = CANCELLED, reason[:500]
    audit.record(db, actor_id=actor_id, action="charge.cancel", entity_type="booking_charge", entity_id=charge.id,
                 changes={"amount": charge.amount, "reason": reason[:255]}, ip=ip)
    db.flush()
    return charge


def start_payment(db: Session, booking: Booking, customer: Customer, charge_id: uuid.UUID, provider: PaymentProvider,
                  *, user_ip: str, now: datetime) -> tuple[Payment, Checkout]:
    charge = _lock(db, charge_id)
    if charge.booking_id != booking.id:
        raise NotFound("ek ödeme bulunamadı")
    if charge.status != OPEN:
        raise Conflict("bu ek ödeme için ödeme beklenmiyor", code="payment_not_expected")
    if charge.payment_id is not None:
        live = db.get(Payment, charge.payment_id)
        if (live is not None and live.status is PaymentStatus.PENDING and live.checkout_url
                and live.amount == charge.amount and live.created_at > now - REUSE_WINDOW):
            return live, Checkout(iframe_url=live.checkout_url)
    payment = Payment(booking_id=booking.id, provider=provider.code,
                      merchant_oid=f"{booking.booking_code}E{secrets.token_hex(4).upper()}",
                      amount=charge.amount, currency=charge.currency, purpose="charge")
    db.add(payment)
    db.flush()
    checkout = provider.create_checkout(CheckoutRequest(
        merchant_oid=payment.merchant_oid, amount=payment.amount, currency=payment.currency,
        email=customer.email or f"{booking.booking_code.lower()}@musteri.getawaytransfers.com",
        customer_name=booking.passenger_name, customer_phone=customer.user.phone or "", user_ip=user_ip,
        description=f"Ek ödeme {booking.booking_code}", locale=booking.locale, purpose="charge"))
    payment.checkout_url = checkout.iframe_url
    charge.payment_id = payment.id
    return payment, checkout


def _new_refund(db: Session, payment: Payment, amount: Decimal, percent: int, reason: str,
                actor_id: uuid.UUID | None = None) -> Refund:
    refund = Refund(payment_id=payment.id, amount=amount, refund_percent=percent, reason=reason[:255],
                    created_by=actor_id)
    db.add(refund)
    db.flush()
    return refund


def on_result(db: Session, payment: Payment, provider: PaymentProvider, *, paid: bool, now: datetime) -> None:
    """Ödeme bildirimi. `merchant_oid` sahibi ek ödeme, eski sayfadan ödense de `booking_id` üzerinden bulunur;
    kapanmış ya da zaten ödenmiş istek için gelen para tamamen iade edilir."""
    charge = db.scalar(select(BookingCharge).where(BookingCharge.payment_id == payment.id)
                       .with_for_update(of=BookingCharge).execution_options(populate_existing=True))
    if not paid:
        return  # istek açık kalır, müşteri yeniden dener
    if charge is None:
        # Eski sayfa ödendi: aynı rezervasyonda aynı tutarlı açık istek varsa onun ödemesi sayılır.
        charge = db.scalar(select(BookingCharge).where(
            BookingCharge.booking_id == payment.booking_id, BookingCharge.status == OPEN,
            BookingCharge.amount == payment.amount, BookingCharge.currency == payment.currency,
        ).order_by(BookingCharge.created_at).limit(1).with_for_update(of=BookingCharge))
    if charge is None or charge.status != OPEN:
        log.error("beklenmeyen ek ödeme iade ediliyor: %s", payment.merchant_oid)
        refund = _new_refund(db, payment, payment.amount, 100, "ek ödeme isteği kapalı ya da zaten ödenmiş")
        execute_refunds(db, [(refund, payment)], provider)
        return
    charge.status, charge.paid_at, charge.payment_id = PAID, now, payment.id
    # Açık kalan eski sayfadan, tutar düşmeden önceki (bir yolculuğu iptal edilmiş) fark ödendiyse fazlası iade edilir.
    extra = payment.amount - charge.amount
    excess = _new_refund(db, payment, extra, 100, "iptal edilen yolculuğun fark payı") if extra > 0 else None
    db.add(Invoice(booking_id=charge.booking_id, charge_id=charge.id))
    activity.record(db, charge.booking_id, "charge.paid", actor_type="system", leg_id=charge.booking_leg_id,
                    data={"kind": charge.kind, "amount": charge.amount, "currency": charge.currency})
    db.flush()
    for leg_id in _shares(charge):
        post_driver_shares(db, db.get(BookingLeg, leg_id), now)
    if excess is not None:
        execute_refunds(db, [(excess, payment)], provider)


def _shares(charge: BookingCharge) -> dict[uuid.UUID, Decimal]:
    return {s.booking_leg_id: s.amount for s in charge.shares} or {charge.booking_leg_id: charge.amount}


def _touching(leg_ids: list[uuid.UUID]):
    """Verilen yolculuklardan birini kapsayan ek ödemeler (paylıysa payı, değilse kendisi)."""
    return or_(BookingCharge.shares.any(BookingChargeShare.booking_leg_id.in_(leg_ids)),
               BookingCharge.booking_leg_id.in_(leg_ids) & ~BookingCharge.shares.any())


def post_driver_shares(db: Session, leg: BookingLeg, now: datetime) -> None:
    """Tamamlanan yolculuğun ödenmiş ek ödemelerini şoförün hakedişine yazar (her ek ödeme bir kez)."""
    if leg.status is not LegStatus.COMPLETED or leg.driver_id is None or leg.no_show_at is not None:
        return
    rows = db.scalars(select(BookingCharge).where(
        _touching([leg.id]), BookingCharge.status == PAID, BookingCharge.ledger_id.is_(None),
    ).order_by(BookingCharge.created_at).with_for_update(of=BookingCharge)).all()
    if not rows:
        return
    used = set(db.scalars(select(DriverLedger.kind).where(DriverLedger.booking_leg_id == leg.id,
                                                          DriverLedger.kind.like("extra%"))))
    booking = leg.booking
    for charge in rows:
        # Paylı ek ödemede her yolculuğun şoförü kendi payını alır; kayıt payın üstünde tutulur.
        part = next((s for s in charge.shares if s.booking_leg_id == leg.id), None)
        if part is not None and part.ledger_id is not None:
            continue
        parts = split(part.amount if part is not None else charge.amount, booking.commission_rate)
        if charge.currency is Currency.TRY:
            net_try = parts.net
        else:
            fx = latest_exchange_rate(db, now)
            net_try = (parts.net * fx.payout_rate).quantize(Decimal("0.01")) if fx else None
        # Bacak başına her türden tek kayıt olabilir (uq_driver_ledger_leg_kind): ikincisi extra2, extra3...
        n = 1
        while (kind := "extra" if n == 1 else f"extra{n}") in used:
            n += 1
        used.add(kind)
        entry = DriverLedger(driver_id=leg.driver_id, booking_leg_id=leg.id, gross_amount=parts.gross,
                             commission_amount=parts.commission, net_amount=parts.net, currency=charge.currency,
                             net_amount_try=net_try, kind=kind)
        db.add(entry)
        db.flush()
        (part if part is not None else charge).ledger_id = entry.id


def on_legs_cancelled(db: Session, percents: dict[uuid.UUID, int], reason: str,
                      actor_id: uuid.UUID) -> list[tuple[Refund, Payment]]:
    """İptal edilen yolculukların (bacak → iade oranı) ek ödemeleri: ödenmemiş istek kapanır, ödenmiş değişiklik farkı
    için iade kaydı açılır. Çağıran sağlayıcıyı kendi kayıtlarından sonra `execute_refunds` ile çağırır (BIZ-03)."""
    from app.services import bookings

    out: list[tuple[Refund, Payment]] = []
    if not percents:
        return out
    for charge in db.scalars(select(BookingCharge).where(_touching(list(percents)))
                             .order_by(BookingCharge.created_at).with_for_update(of=BookingCharge)).all():
        shares = _shares(charge)
        gone = {leg_id: part for leg_id, part in shares.items() if leg_id in percents}
        kept = [leg_id for leg_id in shares if leg_id not in percents
                and db.get(BookingLeg, leg_id).status is not LegStatus.CANCELLED]
        if charge.status in (WAITING, OPEN):
            if not kept:
                charge.status, charge.note = CANCELLED, "yolculuk iptal edildi"
                continue
            # Kalan yolculukların payı ödenmeyi bekler.
            charge.shares = [s for s in charge.shares if s.booking_leg_id not in gone]
            charge.amount -= sum(gone.values())
            if charge.booking_leg_id in gone:
                charge.booking_leg_id = kept[0]
        elif charge.status == PAID and charge.kind == CHANGE:
            payment = db.scalar(select(Payment).where(Payment.id == charge.payment_id).with_for_update(of=Payment))
            due = sum((part * percents[leg_id] / Decimal(100) for leg_id, part in gone.items()), Decimal("0"))
            amount = min(due.quantize(Decimal("0.01"), rounding=ROUND_DOWN), bookings.refundable_amount(db, payment))
            if amount > 0:
                if not kept:
                    charge.status = REFUNDED
                percent = max(percents[leg_id] for leg_id in gone)
                out.append((_new_refund(db, payment, amount, percent, reason, actor_id), payment))
    db.flush()
    return out


def refund_total(items: list[tuple[Refund, Payment]]) -> Decimal:
    return sum((refund.amount for refund, _ in items), Decimal("0"))


def execute_refunds(db: Session, items: list[tuple[Refund, Payment]], provider: PaymentProvider) -> None:
    from app.services import bookings

    for refund, payment in items:
        db.scalar(select(Payment).where(Payment.id == payment.id).with_for_update(of=Payment)
                  .execution_options(populate_existing=True))
        bookings.execute_refund(db, refund, payment, provider)


def staff_refund(db: Session, charge_id: uuid.UUID, *, reason: str, provider: PaymentProvider, actor_id: uuid.UUID,
                 ip: str | None) -> BookingCharge:
    """Personel ödenmiş ek ödemeyi tam iade eder; şoförün bekleyen payı iptal olur (bahşiş iadesiyle aynı kural)."""
    from app.services import bookings

    charge = _lock(db, charge_id)
    if charge.status != PAID:
        raise Conflict("yalnızca ödenmiş ek ödeme iade edilir", code="charge_not_paid")
    payment = db.scalar(select(Payment).where(Payment.id == charge.payment_id).with_for_update(of=Payment))
    ledger_ids = [x for x in (charge.ledger_id, *(s.ledger_id for s in charge.shares)) if x is not None]
    entries = list(db.scalars(select(DriverLedger).where(DriverLedger.id.in_(ledger_ids))
                              .with_for_update(of=DriverLedger))) if ledger_ids else []
    if any(entry.status is LedgerStatus.PAID or entry.payout_id is not None for entry in entries):
        raise Conflict("ek ödemenin şoför payı ödendi ya da ödeme kaydına girdi; iade edilemez",
                       code="charge_paid_out")
    amount = bookings.refundable_amount(db, payment)
    for entry in entries:
        entry.status = LedgerStatus.CANCELLED
    charge.status, charge.note = REFUNDED, reason[:500]
    audit.record(db, actor_id=actor_id, action="charge.refund", entity_type="booking_charge", entity_id=charge.id,
                 changes={"amount": amount, "currency": charge.currency, "reason": reason[:255]}, ip=ip)
    if amount > 0:
        execute_refunds(db, [(_new_refund(db, payment, amount, 100, reason, actor_id), payment)], provider)
    return charge
