"""Rezervasyon oluşturma, iptal ve iade."""

from __future__ import annotations

import dataclasses
import logging
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from typing import TYPE_CHECKING

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app import cancellation, commission, packages
from app.errors import Conflict, DomainError, Forbidden, NotFound, ServiceUnavailable
from app.models import (
    Booking,
    BookingLeg,
    BookingPassenger,
    CancellationPolicy,
    CommissionRule,
    Consent,
    Customer,
    DispatchOffer,
    DriverLedger,
    FlightInfo,
    Payment,
    Refund,
    RoundTripDiscount,
)
from app.models.enums import (
    BookingChannel,
    BookingSource,
    BookingStatus,
    BookingType,
    ConsentType,
    DiscountType,
    FlightDirection,
    LedgerStatus,
    LegStatus,
    OfferStatus,
    PaymentProviderCode,
    PaymentStatus,
    RefundStatus,
    RegionType,
    ServiceType,
)
from app.providers.payments import PaymentProvider, RefundResult
from app.localtime import LOCAL_TZ
from app.services import activity, audit, booking_rules, cash, charges, coupons, incidents, system_settings
from app.services import trip_updates
from app.services import passengers as passenger_ids
from app.services import empty_legs, uetds
from app.services.package_quotes import Package
from app.services.passengers import PassengerInput
from app.services.quotes import Quote

if TYPE_CHECKING:
    from app.services.partners import PartnerEntry

log = logging.getLogger(__name__)

# Kod alfabesinde karışabilecek karakterler yok (0/O, 1/I/L).
_CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
# Yolculuk hiç tamamlanmazsa uçuş verisinin en geç silineceği süre.
FLIGHT_PURGE_FALLBACK = timedelta(hours=48)
FLIGHT_PURGE_AFTER_TRIP = timedelta(hours=24)


@dataclass(frozen=True)
class FlightInput:
    leg_order: int
    flight_no: str
    scheduled_at: datetime | None


@dataclass(frozen=True)
class AdminEntry:
    """K-54: admin'in WhatsApp, telefon vb. kanaldan aldığı rezervasyon."""

    staff_id: uuid.UUID
    channel: BookingChannel
    payment_due_at: datetime
    # Boşsa sistem fiyatı. Doluysa toplam tutar (müşteri para biriminde) bu olur, gerekçe zorunludur.
    override_total: Decimal | None = None
    override_reason: str | None = None
    # BIZ-04: admin rolü sınır dışı fiyat girebilir; operasyon personeli giremez.
    may_exceed_override_limit: bool = False


def check_override_limit(db: Session, system_total: Decimal, override_total: Decimal, *, allowed: bool) -> None:
    """BIZ-04 (K-81): ezilen toplam, sistem toplamının `price_override_min_percent` ile
    `price_override_max_percent` yüzdesi arasında olmalı."""
    lo = int(system_settings.get(db, "price_override_min_percent"))
    hi = int(system_settings.get(db, "price_override_max_percent"))
    percent = override_total * 100 / system_total
    if allowed or lo <= percent <= hi:
        return
    raise DomainError(
        "fiyat sistem fiyatına göre izin verilen aralığın dışında; yalnızca admin girebilir",
        code="override_out_of_range",
        details={
            "min_percent": lo, "max_percent": hi,
            "min_total": str((system_total * lo / 100).quantize(Decimal("0.01"), rounding=ROUND_CEILING)),
            "max_total": str((system_total * hi / 100).quantize(Decimal("0.01"), rounding=ROUND_FLOOR)),
        },
    )


def override_quote(quote: Quote, total: Decimal) -> Quote:
    """Toplamı elle verilen tutara çeker. Bacak payları ve EUR karşılığı aynı oranla ölçeklenir;
    garanti ücreti değişmez. Kuruş farkı son bacakta."""
    price = total - quote.guarantee_fee
    if price <= 0:
        raise DomainError("fiyat garanti ücretinden büyük olmalı", code="invalid_price_override")
    ratio = price / quote.price
    shares = [(leg.price * ratio).quantize(Decimal("0.01")) for leg in quote.legs[:-1]]
    shares.append(price - sum(shares, Decimal("0")))
    legs = tuple(dataclasses.replace(leg, price=share) for leg, share in zip(quote.legs, shares))
    price_eur = price if quote.currency.value == "EUR" else (quote.price_eur * ratio).quantize(Decimal("0.01"))
    return dataclasses.replace(quote, legs=legs, price=price, price_eur=price_eur, total=total)


def new_booking_code() -> str:
    return "GA" + "".join(secrets.choice(_CODE_ALPHABET) for _ in range(6))


def active_cancellation_policy(db: Session, at: datetime, plan: str = packages.FULL) -> CancellationPolicy:
    """K-104: Plus paketinin kendi politikası vardır; diğerleri genel politikayı (`plan` boş) kullanır."""
    own = CancellationPolicy.plan == plan if plan == packages.PLUS else CancellationPolicy.plan.is_(None)
    policy = db.scalar(
        select(CancellationPolicy)
        .where(CancellationPolicy.is_active.is_(True), CancellationPolicy.valid_from <= at, own)
        .order_by(CancellationPolicy.valid_from.desc(), CancellationPolicy.id.desc())
        .limit(1)
    )
    if policy is None:
        raise ServiceUnavailable("iptal politikası tanımlı değil")
    return policy


def resolve_commission(
    db: Session, vehicle_type_id: int, region_id: int, at: datetime
) -> CommissionRule:
    rules = list(
        db.scalars(
            select(CommissionRule).where(
                CommissionRule.is_active.is_(True),
                CommissionRule.valid_from <= at,
                or_(CommissionRule.valid_to.is_(None), CommissionRule.valid_to > at),
            )
        )
    )
    candidates = [
        commission.CommissionCandidate(r.id, r.scope, r.scope_ref_id, r.rate) for r in rules
    ]
    try:
        chosen = commission.select_rule(candidates, vehicle_type_id, region_id)
    except LookupError as exc:
        raise ServiceUnavailable("komisyon kuralı tanımlı değil") from exc
    return next(r for r in rules if r.id == chosen.rule_id)


def flight_direction(leg: BookingLeg) -> FlightDirection:
    if leg.pickup_region.type is RegionType.AIRPORT:
        return FlightDirection.ARRIVAL
    return FlightDirection.DEPARTURE


def create_booking(
    db: Session,
    *,
    customer: Customer,
    quote: Quote,
    expected_total: Decimal,
    booking_type: BookingType,
    passenger_name: str,
    passenger_count: int,
    passengers: list[PassengerInput],
    luggage_count: int,
    note: str | None,
    flights: list[FlightInput],
    locale: str,
    ip: str | None,
    now: datetime,
    admin: AdminEntry | None = None,
    child_seat_count: int = 0,
    market_stop: bool = False,
    package: Package | None = None,
    coupon_code: str | None = None,
    accept_marketing: bool = False,
    partner: PartnerEntry | None = None,
) -> Booking:
    """`package`: müşterinin seçtiği paket (K-104). Personel girişinde boştur: tek fiyat, tamamı."""
    if package is not None:
        quote = package.quote
    total = package.amounts.total if package is not None else quote.total
    if total != expected_total:
        raise Conflict(
            "fiyat değişti, lütfen yeni fiyatı onaylayın",
            code="price_changed",
            details={"total": str(total), "currency": quote.currency.value},
        )
    # Kupon satırı kilitlenir: aynı kod iki rezervasyonda birden kullanılamaz.
    coupon = coupons.find(db, coupon_code, now, customer_id=customer.id, lock=True) if coupon_code else None
    if child_seat_count > passenger_count:
        raise DomainError("çocuk koltuğu sayısı yolcu sayısını geçemez", code="child_seats_exceed_passengers")
    passenger_ids.validate_passengers(passengers, passenger_count)  # K-94 U-ETDS yolcu listesi
    system_total = quote.total
    if admin is not None and admin.override_total is not None and admin.override_total != quote.total:
        if not (admin.override_reason and admin.override_reason.strip()):
            raise DomainError("fiyat değişikliği için gerekçe yazılmalı", code="override_reason_required")
        check_override_limit(db, quote.total, admin.override_total, allowed=admin.may_exceed_override_limit)
        quote = override_quote(quote, admin.override_total)
    first_pickup = quote.legs[0].pickup_at
    daily = quote.service_type is ServiceType.DAILY
    if daily:
        # K-29: günlük kiralama yalnızca planlıdır; sürücü planlaması için daha uzun ön süre.
        if booking_type is not BookingType.SCHEDULED:
            raise DomainError("günlük kiralama yalnızca planlı yapılır", code="daily_must_be_scheduled")
        if flights:
            raise DomainError("günlük kiralamada uçuş bilgisi alınmaz", code="invalid_flight_leg")
        if market_stop:
            raise DomainError("günlük kiralamada market molası seçilmez", code="invalid_extra")
        if admin is None:
            from app.services import daily_rental

            daily_rental.check_lead_time(db, first_pickup, now)
    elif booking_type is BookingType.SCHEDULED:
        booking_rules.check_pickup_lead(db, first_pickup, now)  # K-91: en az 1 saat önceden
    elif not booking_rules.instant_allowed():
        # K-91: mevzuat gereği anlık çağırma yoktur.
        raise DomainError("anlık çağırma yapılamaz; rezervasyon en az 1 saat önceden yapılmalı",
                          code="instant_not_allowed", details={"hours": booking_rules.min_lead_hours(db)})
    elif first_pickup > now + timedelta(minutes=30) or first_pickup < now - timedelta(minutes=5):
        raise DomainError("anlık rezervasyonda alış zamanı şimdi olmalı", code="invalid_instant_time")

    plan_code = package.code if package is not None else packages.FULL
    policy = active_cancellation_policy(db, now, plan_code)
    commission_rule = resolve_commission(
        db, quote.vehicle_type.id, quote.legs[0].pickup_region.id, now
    )

    code = new_booking_code()
    while db.scalar(select(Booking.id).where(Booking.booking_code == code)):
        code = new_booking_code()

    booking = Booking(
        id=uuid.uuid4(),
        booking_code=code,
        customer_id=customer.id,
        booking_type=booking_type,
        status=BookingStatus.PENDING_PAYMENT,
        vehicle_type_id=quote.vehicle_type.id,
        passenger_count=passenger_count,
        luggage_count=luggage_count,
        child_seat_count=child_seat_count,
        market_stop=market_stop,
        is_round_trip=quote.is_round_trip,
        passenger_name=passenger_name,
        note=note,
        locale=locale,
        pricing_rule_id=quote.pricing_rule.id,
        round_trip_discount_id=quote.discount.id if quote.discount else None,
        cancellation_policy_id=policy.id,
        commission_rule_id=commission_rule.id,
        commission_rate=commission_rule.rate,
        exchange_rate_id=quote.exchange_rate.id if quote.exchange_rate else None,
        price_eur=quote.price_eur,
        quoted_price=quote.price,
        guarantee_fee=quote.guarantee_fee,
        total_amount=quote.total if package is None else package.amounts.total,
        payment_plan=plan_code,
        currency=quote.currency,
        quoted_at=now,
        service_type=quote.service_type,
        daily_rate_id=quote.daily_rate.id if quote.daily_rate else None,
        daily_package=quote.daily_package,
    )
    if admin is not None:
        booking.source = BookingSource.ADMIN
        booking.channel = admin.channel
        booking.created_by_id = admin.staff_id
        booking.payment_due_at = admin.payment_due_at
        if quote.total != system_total:
            booking.system_total_amount = system_total
            booking.price_override_reason = admin.override_reason.strip()[:500]
    if partner is not None:
        booking.source = BookingSource.PARTNER
        booking.partner = partner.member.partner
        booking.partner_user = partner.member
        booking.created_by_id = partner.member.user_id
        booking.partner_markup_rate = partner.member.partner.markup_rate
        booking.partner_sale_amount = partner.sale_amount
    for order, plan in enumerate(quote.legs, start=1):
        booking.legs.append(
            BookingLeg(
                leg_order=order,
                pickup_region_id=plan.pickup_region.id,
                dropoff_region_id=plan.dropoff_region.id,
                pickup_region=plan.pickup_region,
                dropoff_region=plan.dropoff_region,
                pickup_address=plan.pickup.address,
                dropoff_address=plan.dropoff.address,
                pickup_lat=plan.pickup.lat,
                pickup_lng=plan.pickup.lng,
                dropoff_lat=plan.dropoff.lat,
                dropoff_lng=plan.dropoff.lng,
                pickup_at=plan.pickup_at,
                distance_km=plan.distance_km,
                duration_minutes=plan.duration_minutes,
                leg_price=plan.price,
            )
        )
    if package is not None and (plan_code != packages.FULL or package.amounts.discount):
        a = package.amounts
        booking.plan_fee, booking.discount_amount = a.plan_fee, a.discount
        booking.card_amount, booking.cash_amount = a.card, a.cash
        for leg, card, in_cash in zip(booking.legs, a.leg_cards, a.leg_cash):
            leg.card_amount, leg.cash_amount = card, in_cash if plan_code == packages.STANDARD else None
    for f in flights:
        if not 1 <= f.leg_order <= len(booking.legs):
            raise DomainError("uçuş bilgisi geçersiz bacağa ait", code="invalid_flight_leg")
        leg = booking.legs[f.leg_order - 1]
        leg.flight = FlightInfo(
            flight_no=f.flight_no.upper().replace(" ", ""),
            direction=flight_direction(leg),
            scheduled_at=f.scheduled_at,
            purge_at=leg.pickup_at + FLIGHT_PURGE_FALLBACK,
        )
    purge_at = passenger_ids.purge_at_for(booking, now)
    for position, p in enumerate(passengers, start=1):
        booking.passengers.append(BookingPassenger(
            position=position, first_name=p.first_name, last_name=p.last_name, nationality=p.nationality,
            gender=p.gender, id_number=p.id_number, purge_at=purge_at,
        ))
    db.add(booking)

    # Her rezervasyonda aydınlatma metni ve mesafeli satış ön bilgilendirmesi onayı kaydedilir.
    for consent_type, key in (
        (ConsentType.DISCLOSURE, "kvkk_disclosure_version"),
        (ConsentType.DISTANCE_SALES, "distance_sales_version"),
    ):
        if partner is not None and consent_type is ConsentType.DISTANCE_SALES:
            continue  # K-96: alıcı oteldir; misafire yalnızca aydınlatma metni iletilir
        db.add(
            Consent(
                customer_id=customer.id,
                consent_type=consent_type,
                version=str(system_settings.get(db, key)),
                # Admin girişinde personelin IP'si müşterinin onayı gibi kaydedilmez.
                ip=ip if admin is None and partner is None else None,
            )
        )
    if accept_marketing:
        db.add(Consent(customer_id=customer.id, consent_type=ConsentType.MARKETING, ip=ip,
                       version=str(system_settings.get(db, "kvkk_disclosure_version"))))
    db.flush()
    if coupon is not None:
        coupons.reserve(coupon, booking, now)
        db.flush()
    changes: dict = {
        "booking_code": booking.booking_code,
        "total": booking.total_amount,
        "currency": booking.currency,
    }
    if plan_code != packages.FULL or booking.discount_amount:
        changes.update(payment_plan=plan_code, card=booking.card_amount, cash=booking.cash_amount,
                       discount=booking.discount_amount, coupon=coupon.code if coupon else None)
    if daily:
        changes.update(service_type=booking.service_type, daily_package=booking.daily_package,
                       days=len(booking.legs))
    if partner is not None:
        changes.update(source=BookingSource.PARTNER, partner=partner.member.partner.name, customer_id=customer.id,
                       sale=partner.sale_amount)
    if admin is not None:
        # Admin girişinde onaylar müşteriden kanal üzerinden alınmıştır; kanal ve fiyat farkı denetimde durur.
        changes.update(source=BookingSource.ADMIN, channel=admin.channel, customer_id=customer.id)
        if booking.system_total_amount is not None:
            changes.update(system_total=booking.system_total_amount, override_reason=booking.price_override_reason)
    actor_id = (admin.staff_id if admin is not None else partner.member.user_id if partner is not None
                else customer.user_id)
    audit.record(
        db,
        actor_id=actor_id,
        action="booking.admin_create" if admin is not None else
        "booking.partner_create" if partner is not None else "booking.create",
        entity_type="booking",
        entity_id=booking.id,
        changes=changes,
        ip=ip,
    )
    activity.record(
        db, booking, "booking.created",
        actor_type="staff" if admin is not None else "partner" if partner is not None else "customer",
        actor_id=actor_id,
        data={"source": booking.source.value if booking.source else None, "type": booking_type.value,
              "legs": len(booking.legs), "total": booking.total_amount, "currency": booking.currency,
              "channel": admin.channel if admin is not None else None},
    )
    return booking


# --- İptal ve iade -----------------------------------------------------------

CANCELLABLE = {BookingStatus.PENDING_PAYMENT, BookingStatus.CONFIRMED, BookingStatus.ASSIGNED}
# Personel (K-57) yolculuk başlamış olsa da iptal edebilir; tamamlanmış yolculukta iptal yoktur,
# para iadesi ve hakediş iptali ayrı işlemlerdir.
STAFF_CANCELLABLE = CANCELLABLE | {BookingStatus.IN_PROGRESS}


def pending_until(booking: Booking, minutes: int) -> datetime:
    return booking.created_at + timedelta(minutes=minutes)


def paid_payment(db: Session, booking: Booking, *, lock: bool = False) -> Payment | None:
    """Rezervasyonun iade edilebilir (ödenmiş) ödemesi; birden fazlaysa en yenisi.
    `lock`: iade tutarı denetimi eşzamanlı iadelerle yarışmasın diye satır kilitlenir."""
    q = (
        select(Payment)
        .where(
            Payment.booking_id == booking.id,
            Payment.purpose == "booking",  # K-62: bahşiş iade hesabına girmez
            Payment.status.in_([PaymentStatus.PAID, PaymentStatus.PARTIALLY_REFUNDED]),
        )
        .order_by(Payment.created_at.desc())
        .limit(1)
    )
    return db.scalar(q.with_for_update(of=Payment) if lock else q)


def lock_booking(db: Session, booking: Booking) -> None:
    """Rezervasyonu ve bacaklarını satır kilidiyle tazeler (sürücü olayıyla aynı sıra: önce bacaklar,
    sonra rezervasyon; kilitlenme döngüsü oluşmasın)."""
    legs = list(db.scalars(
        select(BookingLeg).where(BookingLeg.booking_id == booking.id).order_by(BookingLeg.id).with_for_update(of=BookingLeg)
    ))
    db.scalar(select(Booking).where(Booking.id == booking.id).with_for_update(of=Booking))
    for leg in legs:
        db.refresh(leg)
    db.refresh(booking)


def refund_pickup(leg: BookingLeg) -> datetime:
    """İptal kademesinin dayandığı alış saati. K-102: uçuşu iptal olduğu için saatini kendisi ileri alan müşteride ilk
    saat geçerli kalır (saat değiştirerek tam iadeye dönülmesin)."""
    return min(leg.pickup_at, leg.refund_pickup_at) if leg.refund_pickup_at else leg.pickup_at


def has_separate_trips(booking: Booking) -> bool:
    """Yolculukları tek tek iptal edilebilen rezervasyon: günlük kiralama ve gidiş-dönüş transfer."""
    return booking.is_daily or booking.is_round_trip


def refund_quote(db: Session, booking: Booking, now: datetime) -> cancellation.RefundQuote:
    policy = db.get(CancellationPolicy, booking.cancellation_policy_id)
    tiers = [cancellation.Tier(t.hours_before_pickup, t.refund_percent) for t in policy.tiers]
    if booking.status is BookingStatus.PENDING_PAYMENT or booking.cash_by_driver:
        # Ödeme alınmadıysa (ya da yolcu sürücüye nakit ödeyecekse, K-84) iade edilecek bir şey yok.
        return cancellation.RefundQuote(Decimal("0"), 0, Decimal("0.00"), False)
    if has_separate_trips(booking):
        # K-29, K-103: günler ve gidiş-dönüşün yolculukları kendi saatine göre K-14 kademesiyle iade edilir; başlamış,
        # biten ve iptal edilmiş olanlar iade edilmez.
        open_legs = [leg for leg in booking.legs if leg.status in DAY_OPEN]
        quotes = [cancellation.quote_refund(packages.leg_card(leg), refund_pickup(leg), now, tiers,
                                            booking.has_guarantee) for leg in open_legs]
        amount = sum((q.refund_amount for q in quotes), Decimal("0.00"))
        base = sum((packages.leg_card(leg) for leg in (booking.legs if booking.is_daily else open_legs)), Decimal("0.00"))
        percent = (quotes[0].refund_percent if not booking.is_daily and len({q.refund_percent for q in quotes}) == 1
                   else int((amount * 100 / base).to_integral_value()) if base else 0)
        hours_left = quotes[0].hours_left if quotes else Decimal("0.00")
        return cancellation.RefundQuote(hours_left, percent, amount, any(q.guarantee_applied for q in quotes))
    return cancellation.quote_refund(
        _card_price(booking), min(refund_pickup(leg) for leg in booking.legs), now, tiers, booking.has_guarantee
    )


def _card_price(booking: Booking) -> Decimal:
    """Garanti ücreti hariç kartla ödenen tutar: Standart pakette kapora, Plus'ta paket fiyatı (K-95)."""
    if booking.card_amount is None:
        return booking.quoted_price
    return sum((packages.leg_card(leg) for leg in booking.legs), Decimal("0.00"))


def _tell_cancelled(db: Session, leg: BookingLeg, source: str, amount: Decimal, *, actor_id: uuid.UUID,
                    now: datetime) -> None:
    """Senaryo 55: personel iptalini müşteriye bildirir. İç gerekçe yazılmaz. Bizden kaynaklandıysa özür kuponu."""
    booking = leg.booking
    money = f"{amount:.2f} {booking.currency.value}"
    pickup_at = leg.pickup_at.astimezone(LOCAL_TZ).strftime("%d.%m.%Y %H:%M")
    if booking.partner_id is not None:
        # K-96: misafir fiyatı otele ödedi; bizden tutar, iade ya da kupon bilgisi gitmez.
        trip_updates.to_customer(db, leg, "booking_cancelled_by_us" if source == COMPANY else "booking_cancelled",
                                 text_key="booking_cancelled_partner", pickup_at=pickup_at, partner=booking.partner.name)
        return
    coupon = coupons.apology(db, booking, now, actor_id) if source == COMPANY else None
    if coupon is not None:
        trip_updates.to_customer(db, leg, "booking_cancelled_by_us", pickup_at=pickup_at, amount=money,
                                 percent=coupon.percent, coupon=coupon.code)
    elif source == COMPANY:
        trip_updates.to_customer(db, leg, "booking_cancelled_by_us", text_key="booking_cancelled_by_us_plain",
                                 pickup_at=pickup_at, amount=money)
    elif amount > 0:
        trip_updates.to_customer(db, leg, "booking_cancelled", pickup_at=pickup_at, amount=money)
    else:
        trip_updates.to_customer(db, leg, "booking_cancelled", text_key="booking_cancelled_norefund",
                                 pickup_at=pickup_at)


# Personel iptalinin kaynağı (senaryo 55).
CUSTOMER_REQUEST, COMPANY = "customer", "company"


def cancel_booking(
    db: Session,
    booking: Booking,
    *,
    provider: PaymentProvider,
    actor_id: uuid.UUID,
    reason: str,
    now: datetime,
    ip: str | None,
    override_refund_percent: int | None = None,
    by_staff: bool = False,
    cancel_driver_earnings: bool = False,
    source: str | None = None,
) -> Refund | None:
    """İptal eder ve politikaya göre iade başlatır. Yalnızca personel iade oranını ezebilir,
    başlamış yolculuğu iptal edebilir ve bacakların bekleyen sürücü hakedişlerini iptal edebilir.
    `source` (yalnızca personel): iptalin kaynağı; müşteriye ona göre bildirim gider. Bizden kaynaklandıysa oran
    verilmedikçe tamamı iade edilir ve özür kuponu verilir."""
    if source == COMPANY and override_refund_percent is None:
        override_refund_percent = 100
    # Sürücünün aynı anda yolculuğu bitirmesiyle veya eşzamanlı iadeyle yarışmasın (K-57).
    lock_booking(db, booking)
    if booking.status not in (STAFF_CANCELLABLE if by_staff else CANCELLABLE):
        raise Conflict("bu rezervasyon iptal edilemez", code="not_cancellable")
    if not by_staff:
        cash.check_not_collected(booking)
    quote = refund_quote(db, booking, now)
    percent = quote.refund_percent
    amount = quote.refund_amount
    if override_refund_percent is not None:
        if not 0 <= override_refund_percent <= 100:
            raise DomainError("iade oranı 0-100 arasında olmalı")
        percent = override_refund_percent
        # K-80: günlükte oran yalnızca açık (başlamamış) günlerin payına uygulanır; iptal veya iade edilmiş
        # günler tabana girmez (aksi halde son gün iptalinde fazla iade olur). Gidiş-dönüşte biten yolculuk girmez.
        card = packages.leg_card
        base = (sum((card(leg) for leg in booking.legs if leg.status in (LegStatus.PENDING, LegStatus.ASSIGNED)),
                    Decimal("0")) if booking.is_daily
                else sum((card(leg) for leg in booking.legs
                          if leg.status not in (LegStatus.CANCELLED, LegStatus.COMPLETED)),
                         Decimal("0")) if booking.is_round_trip else _card_price(booking))
        amount = (base * percent / Decimal(100)).quantize(Decimal("0.01"))
    charge_percents = {leg.id: percent if override_refund_percent is not None
                       else _leg_refund(db, booking, leg, now).refund_percent
                       for leg in booking.legs if leg.status not in (LegStatus.COMPLETED, LegStatus.CANCELLED)}

    coupons.on_booking_cancelled(db, booking, now, give_back=source == COMPANY
                                 or booking.status is BookingStatus.PENDING_PAYMENT)
    first_open = next((leg for leg in booking.legs
                       if leg.status not in (LegStatus.COMPLETED, LegStatus.CANCELLED)), booking.legs[0])
    unpaid_partner = booking.partner_id is not None and booking.status is BookingStatus.PENDING_PAYMENT
    booking.status = BookingStatus.CANCELLED
    booking.cancelled_at = now
    booking.cancel_reason = reason[:500]
    booking.cancel_source = source
    cash.return_collected(db, booking, [leg for leg in booking.legs
                                        if leg.status not in (LegStatus.COMPLETED, LegStatus.CANCELLED)])
    for leg in booking.legs:
        if leg.status is LegStatus.COMPLETED:
            continue  # gidiş-dönüşte tamamlanmış bacak tamamlanmış kalır (hakedişi ayrıca iptal edilebilir)
        was_assigned = leg.driver_id is not None and leg.status is not LegStatus.CANCELLED
        leg.status = LegStatus.CANCELLED
        if leg.flight is not None:
            leg.flight.purge_at = now  # PRIV-10: iptalde uçuş verisi beklemeden silinir (saatlik iş)
        if was_assigned:
            trip_updates.to_driver(db, leg, "trip_cancelled",
                                   pickup_at=leg.pickup_at.astimezone(LOCAL_TZ).strftime("%d.%m %H:%M"))
            empty_legs.source_lost(db, leg, leg.driver, now)  # K-99
    passenger_ids.reschedule_purge(db, booking, now)  # K-94: yolcu kimlikleri iptalden 24 saat sonra silinir
    # K-94: iptal edilen bacakların gönderilmiş U-ETDS seferi iptal edilir (dakikalık görev); tamamlanan bacak kalır.
    uetds.queue_cancel(db, [leg for leg in booking.legs if leg.status is LegStatus.CANCELLED], now)
    for offer in db.scalars(
        select(DispatchOffer).where(
            DispatchOffer.booking_leg_id.in_([leg.id for leg in booking.legs]),
            DispatchOffer.status == OfferStatus.SENT,
        )
    ):
        offer.status = OfferStatus.WITHDRAWN

    # K-103: ödenmemiş ek ödeme istekleri kapanır, ödenmiş değişiklik farkı aynı oranla iade edilir.
    charge_refunds = charges.on_legs_cancelled(db, charge_percents, reason, actor_id)
    refund = None
    payment = paid_payment(db, booking, lock=True)
    if payment is not None:
        # Daha önce elle iade yapıldıysa iptal iadesi kalan tutarı aşmaz (iptal engellenmez).
        amount = min(amount, refundable_amount(db, payment))
    if payment is not None and amount > 0:
        refund = Refund(
            payment_id=payment.id,
            amount=amount,
            reason=reason[:255],
            policy_id=booking.cancellation_policy_id,
            refund_percent=percent,
            created_by=actor_id,
        )
        db.add(refund)
        db.flush()
    cancelled_earnings = 0
    if cancel_driver_earnings:
        for entry in db.scalars(
            select(DriverLedger).where(DriverLedger.booking_leg_id.in_([leg.id for leg in booking.legs]),
                                       DriverLedger.kind == "trip")
        ):
            # Ödeme kaydına girmiş hakediş iptali engellemez, olduğu gibi kalır (muhasebe çözer).
            if entry.status is LedgerStatus.PENDING and entry.payout_id is None:
                cancel_ledger_entry(db, entry, actor_id=actor_id, reason=reason, ip=ip)
                cancelled_earnings += 1
    if source is not None and not unpaid_partner:  # misafir ödenmemiş otel kaydını hiç görmedi
        refunded = (refund.amount if refund else Decimal("0")) + charges.refund_total(charge_refunds)
        _tell_cancelled(db, first_open, source, refunded, actor_id=actor_id, now=now)
    audit.record(
        db,
        actor_id=actor_id,
        action="booking.cancel",
        entity_type="booking",
        entity_id=booking.id,
        changes={
            "refund_percent": percent,
            "refund_amount": amount,
            "override": override_refund_percent is not None,
            "cancelled_earnings": cancelled_earnings,
            "source": source,
        },
        ip=ip,
    )
    if refund is not None:
        # BIZ-03: iptal, hakediş iptali, denetim kaydı ve PENDING iade birlikte commit edilir; sağlayıcı
        # ancak bundan sonra çağrılır. Böylece commit hatası iadeyi tekrarlatmaz (rezervasyon iptal kalır).
        execute_refund(db, refund, payment, provider)
    charges.execute_refunds(db, charge_refunds, provider)
    return refund


DAY_CANCELLABLE = {BookingStatus.CONFIRMED, BookingStatus.ASSIGNED, BookingStatus.IN_PROGRESS}
DAY_OPEN = (LegStatus.PENDING, LegStatus.ASSIGNED)


def daily_leg(booking: Booking, leg_id: uuid.UUID) -> BookingLeg:
    """Tek başına iptal edilebilen yolculuk: günlük kiralamanın günü ya da gidiş-dönüşün bir yönü (K-103)."""
    if not has_separate_trips(booking):
        raise DomainError("tek yolculuk iptali yalnızca günlük kiralamada ve gidiş-dönüşte yapılır", code="not_daily")
    leg = next((leg for leg in booking.legs if leg.id == leg_id), None)
    if leg is None:
        raise NotFound("gün bulunamadı")
    return leg


def day_refund_quote(db: Session, booking: Booking, leg: BookingLeg, now: datetime) -> cancellation.RefundQuote:
    """K-79: tek günün iadesi, o günün başlangıcına göre K-14 kademesiyle (tam iptaldeki gün hesabıyla aynı).
    K-103: gidiş-dönüşün bir yönü iptal edilirse kalan yolculuğun gidiş-dönüş indirimi iadeden düşülür."""
    if booking.status is BookingStatus.PENDING_PAYMENT or leg.status not in DAY_OPEN:
        return cancellation.RefundQuote(Decimal("0"), 0, Decimal("0.00"), False)
    quote = _leg_refund(db, booking, leg, now)
    removed = min(_kept_discount(db, booking, leg), quote.refund_amount)
    return dataclasses.replace(quote, refund_amount=quote.refund_amount - removed, discount_removed=removed)


def _leg_refund(db: Session, booking: Booking, leg: BookingLeg, now: datetime) -> cancellation.RefundQuote:
    policy = db.get(CancellationPolicy, booking.cancellation_policy_id)
    tiers = [cancellation.Tier(t.hours_before_pickup, t.refund_percent) for t in policy.tiers]
    return cancellation.quote_refund(packages.leg_card(leg), refund_pickup(leg), now, tiers, booking.has_guarantee)


def _kept_discount(db: Session, booking: Booking, leg: BookingLeg) -> Decimal:
    """Diğer yolculuğun fiyatındaki gidiş-dönüş indirimi (`leg` iptal edilince o yolculuk tek yön olur)."""
    if not booking.is_round_trip or booking.round_trip_discount_id is None:
        return Decimal("0.00")
    # Standart pakette indirim normal fiyattan (nakit dahil), diğerlerinde kartla ödenen paket fiyatından hesaplanır.
    standard = booking.payment_plan == packages.STANDARD
    kept = sum((x.leg_price if standard else packages.leg_card(x)
                for x in booking.legs if x.id != leg.id and x.status is not LegStatus.CANCELLED), Decimal("0.00"))
    discount = db.get(RoundTripDiscount, booking.round_trip_discount_id)
    if discount.type is DiscountType.PERCENT:
        ratio = discount.value / (Decimal(100) - discount.value) if discount.value < 100 else Decimal("0")
    else:
        ratio = discount.value / booking.price_eur if booking.price_eur else Decimal("0")
    return (kept * ratio).quantize(Decimal("0.01"))


def _add_removed_discount(booking: Booking, kept: BookingLeg, removed: Decimal) -> None:
    if kept.card_amount is None:
        kept.leg_price += removed
        return
    if booking.payment_plan != packages.STANDARD:
        # Plus: şoför payının tabanı normal fiyattır; indirim paket fiyatından geri alındığı için orana bölünür.
        kept.leg_price += (removed * kept.leg_price / kept.card_amount).quantize(Decimal("0.01"))
    # Standart pakette şoföre ödenecek nakit değişmez, indirim kaporadan geri alınmıştır.
    kept.card_amount += removed


def cancel_day(
    db: Session,
    booking: Booking,
    leg_id: uuid.UUID,
    *,
    provider: PaymentProvider,
    actor_id: uuid.UUID,
    reason: str,
    now: datetime,
    ip: str | None,
    by_staff: bool = False,
    override_refund_percent: int | None = None,
    source: str | None = None,
) -> Refund | None:
    """K-79: günlük kiralamada tek bir günü iptal eder ve o günün payını politikaya göre iade eder.
    Açık başka gün kalmıyorsa (ve hiç tamamlanan gün yoksa) rezervasyonun tamamı iptal edilir."""
    from app.services.dispatch import _refresh_booking_status

    if source == COMPANY and override_refund_percent is None:
        override_refund_percent = 100
    daily_leg(booking, leg_id)
    lock_booking(db, booking)
    leg = daily_leg(booking, leg_id)
    if booking.status not in DAY_CANCELLABLE:
        raise Conflict("bu rezervasyonda gün iptal edilemez", code="not_cancellable")
    if leg.status not in DAY_OPEN:
        raise Conflict("bu yolculuk başladı, tamamlandı ya da zaten iptal edildi",
                       code="day_not_cancellable" if booking.is_daily else "leg_not_cancellable")
    if not by_staff:
        cash.check_not_collected(booking)
    others = [x for x in booking.legs if x.id != leg.id and x.status is not LegStatus.CANCELLED]
    if not others:
        return cancel_booking(db, booking, provider=provider, actor_id=actor_id, reason=reason, now=now, ip=ip,
                              override_refund_percent=override_refund_percent, by_staff=by_staff, source=source)

    quote = day_refund_quote(db, booking, leg, now)
    percent, amount = quote.refund_percent, quote.refund_amount
    if override_refund_percent is not None:
        if not by_staff:
            raise Forbidden("iade oranını yalnızca personel değiştirebilir")
        percent = override_refund_percent
        amount = (packages.leg_card(leg) * percent / Decimal(100)).quantize(Decimal("0.01"))
    elif quote.discount_removed > 0:
        # Düşülen indirim kalan yolculuğun fiyatına döner: sonradan iptalinde taban ve şoför payı tek yön fiyatıdır.
        kept = next((x for x in others if x.status is not LegStatus.COMPLETED), None)
        if kept is not None:
            _add_removed_discount(booking, kept, quote.discount_removed)

    was_assigned = leg.driver_id is not None
    cash.return_collected(db, booking, [leg])
    leg.status = LegStatus.CANCELLED
    if leg.flight is not None:
        leg.flight.purge_at = now  # PRIV-10
    if was_assigned:
        trip_updates.to_driver(db, leg, "trip_cancelled",
                               pickup_at=leg.pickup_at.astimezone(LOCAL_TZ).strftime("%d.%m %H:%M"))
        empty_legs.source_lost(db, leg, leg.driver, now)  # K-99
    for offer in db.scalars(select(DispatchOffer).where(DispatchOffer.booking_leg_id == leg.id,
                                                        DispatchOffer.status == OfferStatus.SENT)):
        offer.status = OfferStatus.WITHDRAWN
    _refresh_booking_status(booking)
    passenger_ids.reschedule_purge(db, booking, now)  # K-94: silme anı kalan günlerin son alışına göre
    uetds.queue_cancel(db, [leg], now)  # K-94: o günün gönderilmiş U-ETDS seferi iptal edilir

    charge_refunds = charges.on_legs_cancelled(db, {leg.id: percent}, reason, actor_id)
    refund = None
    payment = paid_payment(db, booking, lock=True)
    if payment is not None:
        amount = min(amount, refundable_amount(db, payment))
    if payment is not None and amount > 0:
        refund = Refund(payment_id=payment.id, amount=amount, reason=reason[:255],
                        policy_id=booking.cancellation_policy_id, refund_percent=percent, created_by=actor_id)
        db.add(refund)
        db.flush()
    if source is not None:
        refunded = (refund.amount if refund else Decimal("0")) + charges.refund_total(charge_refunds)
        _tell_cancelled(db, leg, source, refunded, actor_id=actor_id, now=now)
    audit.record(
        db, actor_id=actor_id, action="booking.cancel_day", entity_type="booking", entity_id=booking.id,
        changes={"leg_id": leg.id, "leg_order": leg.leg_order, "refund_percent": percent, "refund_amount": amount,
                 "override": override_refund_percent is not None, "reason": reason[:255], "source": source},
        ip=ip,
    )
    if refund is not None:
        execute_refund(db, refund, payment, provider)  # BIZ-03 ile aynı sıra: kayıtlar önce, sağlayıcı sonra
    charges.execute_refunds(db, charge_refunds, provider)
    return refund


def refundable_amount(db: Session, payment: Payment) -> Decimal:
    """Ödemeden henüz iade edilmemiş (veya iadesi sürmeyen) tutar."""
    used = db.scalar(
        select(func.coalesce(func.sum(Refund.amount), 0)).where(
            Refund.payment_id == payment.id, Refund.status != RefundStatus.FAILED
        )
    )
    return max(payment.amount - Decimal(used), Decimal("0"))


def staff_refund(
    db: Session,
    booking: Booking,
    *,
    provider: PaymentProvider,
    actor_id: uuid.UUID,
    amount: Decimal,
    reason: str,
    ip: str | None,
) -> Refund:
    """Personelin elle başlattığı para iadesi (K-57): iptalden bağımsız, tamamlanmış yolculukta da.
    Tutar, ödemenin kalan iade edilebilir kısmını aşamaz."""
    payment = paid_payment(db, booking, lock=True)
    if payment is None:
        raise Conflict("bu rezervasyonda iade edilebilecek ödeme yok", code="no_refundable_payment")
    amount = amount.quantize(Decimal("0.01"))
    if amount <= 0:
        raise DomainError("iade tutarı sıfırdan büyük olmalı", code="invalid_refund_amount")
    if amount > refundable_amount(db, payment):
        raise Conflict("iade tutarı kalan iade edilebilir tutarı aşıyor", code="refund_exceeds_payment")
    price = _card_price(booking)
    base = price if price > 0 else payment.amount
    percent = min(100, int((amount * 100 / base).to_integral_value()))
    refund = Refund(payment_id=payment.id, amount=amount, reason=reason[:255],
                    policy_id=None, refund_percent=percent, created_by=actor_id)
    db.add(refund)
    db.flush()
    execute_refund(db, refund, payment, provider)
    audit.record(db, actor_id=actor_id, action="booking.refund", entity_type="booking", entity_id=booking.id,
                 changes={"amount": amount, "percent": percent, "status": refund.status.value, "reason": reason[:255]},
                 ip=ip)
    return refund


def cancel_ledger_entry(
    db: Session, entry: DriverLedger, *, actor_id: uuid.UUID, reason: str, ip: str | None
) -> None:
    """Sürücü hakedişini iptal eder (K-57). Yalnızca henüz ödeme kaydına girmemiş bekleyen hakediş
    iptal edilir: ödeme kaydı oluşturulduysa banka dosyası dışa aktarılmış olabilir, tutar sessizce
    değişmesin diye iptal reddedilir (muhasebe önce kaydı çözer)."""
    locked = db.scalar(select(DriverLedger).where(DriverLedger.id == entry.id).with_for_update(of=DriverLedger))
    if locked is not None:
        db.refresh(entry)
    if entry.status is LedgerStatus.CANCELLED:
        raise Conflict("hakediş zaten iptal edilmiş", code="ledger_already_cancelled")
    if entry.status is LedgerStatus.PAID:
        raise Conflict("ödenmiş hakediş iptal edilemez", code="ledger_paid")
    if entry.payout_id is not None:
        raise Conflict("hakediş bir ödeme kaydında; ödeme kaydı oluşturulduktan sonra iptal edilemez",
                       code="ledger_in_payout")
    entry.status = LedgerStatus.CANCELLED
    audit.record(db, actor_id=actor_id, action="ledger.cancel", entity_type="driver_ledger", entity_id=entry.id,
                 changes={"net_amount": entry.net_amount, "currency": entry.currency.value, "reason": reason[:255]},
                 ip=ip)


def refund_reference(refund: Refund) -> str:
    """Sağlayıcıya gönderilen benzersiz iade referansı (harf ve rakam). Tekrar denemede değişmez."""
    return "R" + refund.id.hex.upper()


def execute_refund(db: Session, refund: Refund, payment: Payment, provider: PaymentProvider) -> None:
    """Sağlayıcıda iadeyi çalıştırır (outbox, BIZ-03). Çağıran ödeme satırını kilitlemiş olmalıdır.

    1. Kalan tutar denetlenir, iade PENDING olarak (çağıranın bekleyen değişiklikleriyle birlikte) commit
       edilir; kilitler bırakılır.
    2. Sağlayıcı DB kilidi ve açık işlem olmadan, iade kaydına özel referansla çağrılır.
    3. Sonuç ayrı bir işlemde, ödeme ve iade satırları yeniden kilitlenerek yazılır ve commit edilir.
       Zaman aşımı gibi belirsiz sonuçta kayıt UNKNOWN kalır (FAILED değil): tutar kalan iade edilebilir
       tutardan düşülmeye devam eder, tekrar deneme aynı kaydı aynı referansla sürdürür.
    Başarısızsa kayıt 'basarisiz' kalır, admin tekrar dener."""
    others = db.scalar(
        select(func.coalesce(func.sum(Refund.amount), 0)).where(
            Refund.payment_id == payment.id,
            Refund.id != refund.id,
            Refund.status != RefundStatus.FAILED,
        )
    )
    if others + refund.amount > payment.amount:
        raise Conflict("iade tutarı ödenen tutarı aşıyor", code="refund_exceeds_payment")
    if payment.provider is PaymentProviderCode.MANUAL:
        # Elle tahsilatın iadesi de elle yapılır (havale, nakit): kayıt beklemede kalır, muhasebe
        # parayı iade edip `complete_manual_refund` ile kapatır (K-54).
        refund.status = RefundStatus.PENDING
        return
    refund.status = RefundStatus.PENDING
    refund_id, payment_id = refund.id, payment.id
    merchant_oid, amount, reference = payment.merchant_oid, refund.amount, refund_reference(refund)
    db.commit()

    try:
        result = provider.refund(merchant_oid, amount, reference=reference)
    except Exception:  # noqa: BLE001 - sağlayıcı istisnası iadeyi belirsiz bırakır, isteği düşürmez
        log.exception("iade sağlayıcı çağrısı beklenmeyen hata verdi: refund=%s", refund_id)
        result = RefundResult(ok=False, unknown=True, error="beklenmeyen sağlayıcı hatası")
        incidents.alarm("refund_provider_exception", "İade sağlayıcı çağrısı beklenmeyen hata verdi",
                        kind="refund", level="critical", context={"refund_id": refund_id})

    # Kilit sırası diğer iade yollarıyla aynı: önce ödeme, sonra iade.
    db.scalar(select(Payment).where(Payment.id == payment_id).with_for_update(of=Payment)
              .execution_options(populate_existing=True))
    db.scalar(select(Refund).where(Refund.id == refund_id).with_for_update(of=Refund)
              .execution_options(populate_existing=True))
    if result.ok:
        refund.status = RefundStatus.COMPLETED
        refund.provider_ref = (result.provider_ref or None) and str(result.provider_ref)[:100]
        _settle_payment_status(db, payment)
    elif result.unknown:
        refund.status = RefundStatus.UNKNOWN
        refund.reason = f"{refund.reason[:150]} | belirsiz: {result.error}"[:255]
        log.error("iade sonucu belirsiz, mutabakat gerekli: refund=%s", refund_id)
    else:
        refund.status = RefundStatus.FAILED
        refund.reason = f"{refund.reason[:150]} | hata: {result.error}"[:255]
    booking_id, final_status = payment.booking_id, refund.status
    db.commit()
    if final_status in (RefundStatus.UNKNOWN, RefundStatus.FAILED):
        incidents.alarm(f"refund_{final_status.value}", "İade tamamlanamadı; mutabakat ya da yeniden deneme gerekli",
                        kind="refund", level="critical", booking_id=booking_id, context={"refund_id": refund_id})


RETRYABLE_REFUND = {RefundStatus.FAILED, RefundStatus.UNKNOWN}


def _lock_refund(db: Session, refund_id: uuid.UUID) -> tuple[Refund, Payment]:
    """Kilit sırası diğer iade yollarıyla aynı: önce ödeme, sonra iade."""
    refund = db.get(Refund, refund_id)
    if refund is None:
        raise NotFound("iade bulunamadı")
    payment = db.scalar(select(Payment).where(Payment.id == refund.payment_id).with_for_update(of=Payment)
                        .execution_options(populate_existing=True))
    db.scalar(select(Refund).where(Refund.id == refund_id).with_for_update(of=Refund)
              .execution_options(populate_existing=True))
    return refund, payment


def retry_refund(
    db: Session, refund_id: uuid.UUID, provider: PaymentProvider, *, is_admin: bool = False, reconciled: bool = False
) -> tuple[Refund, RefundStatus]:
    """Başarısız ya da belirsiz iadeyi aynı kayıtla yeniden dener (BIZ-03); yeni iade açılmaz.
    Ödeme satırı kilitlenir ve kalan tutar yeniden denetlenir (eşzamanlı elle iadeyle yarışmasın).

    REV-A-6: PayTR'de iade durum sorgusu yok ve `reference_no` tekilliği doğrulanmadı; belirsiz iadeyi
    körlemesine yeniden göndermek çift iade riskidir. Belirsiz iade yalnızca admin tarafından ve PayTR
    panelinden iadenin gerçekleşmediği doğrulandıktan sonra (`reconciled`) yeniden denenir."""
    refund, payment = _lock_refund(db, refund_id)
    if refund.status not in RETRYABLE_REFUND:
        raise Conflict("yalnızca başarısız veya belirsiz iade tekrar denenebilir", code="refund_not_retryable")
    if payment.provider is PaymentProviderCode.MANUAL:
        raise Conflict("elle tahsilatın iadesi elle kapatılır", code="manual_payment")
    if refund.status is RefundStatus.UNKNOWN:
        if not is_admin:
            raise Forbidden("belirsiz iadeyi yalnızca admin yeniden deneyebilir", code="admin_required")
        if not reconciled:
            raise Conflict("belirsiz iade, PayTR panelinden gerçekleşmediği doğrulanmadan yeniden denenemez",
                           code="reconciliation_required")
    previous = refund.status
    execute_refund(db, refund, payment, provider)
    return refund, previous


def mark_unknown_refund_completed(
    db: Session, refund_id: uuid.UUID, *, reference: str | None
) -> tuple[Refund, RefundStatus]:
    """REV-A-6: belirsiz iade PayTR panelinde gerçekleşmiş görünüyorsa sağlayıcı yeniden çağrılmadan
    tamamlandı işaretlenir (admin, mutabakat sonrası). Denetim kaydını çağıran yazar.

    K-74: reddedilmiş tahsilatın (FAILED ödeme) başarısız otomatik iadesi de bu yolla kapatılır; muhasebe
    parayı PayTR panelinden iade ettiyse rezervasyon incelemeden çıkar. Ödenmiş ödemenin başarısız iadesi
    kapatılamaz (o yeniden denenir)."""
    refund, payment = _lock_refund(db, refund_id)
    previous = refund.status
    rejected_charge_failed = previous is RefundStatus.FAILED and payment.status is PaymentStatus.FAILED
    if previous is not RefundStatus.UNKNOWN and not rejected_charge_failed:
        raise Conflict("yalnızca belirsiz iade elle tamamlandı işaretlenir", code="refund_not_unknown")
    if payment.provider is PaymentProviderCode.MANUAL:
        raise Conflict("elle tahsilatın iadesi elle kapatılır", code="manual_payment")
    if previous is RefundStatus.FAILED:
        # Başarısız kayıt tutardan düşülmüyordu; kapatılmadan önce başka canlı iade olmadığı denetlenir.
        others = db.scalar(
            select(func.coalesce(func.sum(Refund.amount), 0)).where(
                Refund.payment_id == payment.id, Refund.id != refund.id, Refund.status != RefundStatus.FAILED
            )
        )
        if others + refund.amount > payment.amount:
            raise Conflict("iade tutarı ödenen tutarı aşıyor", code="refund_exceeds_payment")
    refund.status = RefundStatus.COMPLETED
    if reference:
        refund.provider_ref = reference[:100]
    _settle_payment_status(db, payment)
    return refund, previous


def _settle_payment_status(db: Session, payment: Payment) -> None:
    db.flush()
    db.refresh(payment)
    if payment.status is PaymentStatus.FAILED:
        # K-74: reddedilmiş tahsilatın iadesi; ödeme hiç kabul edilmedi, FAILED kalır (ödenmiş sayılmaz).
        return
    completed = sum(
        (r.amount for r in payment.refunds if r.status is RefundStatus.COMPLETED), Decimal("0")
    )
    payment.status = (
        PaymentStatus.REFUNDED if completed >= payment.amount else PaymentStatus.PARTIALLY_REFUNDED
    )


def complete_manual_refund(db: Session, refund: Refund, *, reference: str) -> None:
    """Elle tahsilatın iadesi yapıldı (K-54): muhasebe havale/nakit iadesini kaydeder."""
    payment = refund.payment
    if payment.provider is not PaymentProviderCode.MANUAL:
        raise Conflict("yalnızca elle tahsilatın iadesi elle kapatılır", code="not_manual_payment")
    if refund.status is not RefundStatus.PENDING:
        raise Conflict("iade beklemede değil", code="refund_not_pending")
    refund.status = RefundStatus.COMPLETED
    refund.provider_ref = reference[:100]
    _settle_payment_status(db, payment)
