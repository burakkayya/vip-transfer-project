"""Admin: genel panel, rezervasyonlar, eşleştirme (ekran 2-4)."""

from __future__ import annotations

import uuid
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import func, select

from app import commission
from app.api.admin import manual_bookings
from app.api.admin import common
from app.api.admin.changes import charge_out
from app.api.admin.common import Page, page
from app.api.deps import ClientIp, DbSession, Now, OpsOrFinance, OpsOrSupport, OpsStaff
from app.api.schemas import BookingOut, MoneyStr, PassengerIn
from app.errors import Conflict, NotFound
from app.localtime import LOCAL_TZ
from app.models import (
    AuditLog, Booking, BookingLeg, Coupon, DispatchOffer, Driver, DriverLedger, DriverReceivable, Payment, TripEvent, TripIssue,
    UetdsSubmission,
)
from app.models.enums import BookingSource, BookingStatus, LegStatus, PaymentStatus, RoleCode, ServiceType, TripEventType
from app.providers.routing import Point, haversine_km
from app.providers.payments import get_payment_provider
from app.security.crypto import mask_phone
from app.services import audit, bookings, daily_rental, dispatch, eta, live_location, passengers, ratings, trip_issues, uetds

router = APIRouter(tags=["admin:operations"])


@router.get("/dashboard")
def dashboard(staff: OpsOrSupport, db: DbSession, now: Now):
    today = now.astimezone(LOCAL_TZ).date()
    start = datetime.combine(today, time.min, LOCAL_TZ)
    end = start + timedelta(days=1)
    todays_legs = list(
        db.scalars(
            select(BookingLeg)
            .join(Booking)
            .where(BookingLeg.pickup_at >= start, BookingLeg.pickup_at < end,
                   Booking.status != BookingStatus.CANCELLED)
            .order_by(BookingLeg.pickup_at)
        )
    )
    status_counts = dict(db.execute(select(Booking.status, func.count()).group_by(Booking.status)).all())
    payment_counts = dict(
        db.execute(
            select(Payment.status, func.count())
            .where(Payment.created_at >= start - timedelta(days=7))
            .group_by(Payment.status)
        ).all()
    )
    live = []
    for leg in todays_legs:
        loc = live_location.for_booking(leg.booking) if leg.status in live_location.TRACKABLE else None
        if loc:
            live.append({"booking_code": leg.booking.booking_code, **loc})
    return {
        "today": today.isoformat(),
        "todays_trips": [
            {"booking_code": leg.booking.booking_code, "leg_id": str(leg.id), "pickup_at": leg.pickup_at,
             "pickup": leg.pickup_region.name, "dropoff": leg.dropoff_region.name, "status": leg.status.value,
             "driver": leg.driver.full_name if leg.driver else None}
            for leg in todays_legs
        ],
        "open_dispatch": dispatch.pending_leg_count(db, now),
        "booking_status_counts": {k.value: v for k, v in status_counts.items()},
        "payment_status_counts_7d": {k.value: v for k, v in payment_counts.items()},
        "live_locations": live,
    }


class AdminBookingRow(BaseModel):
    id: uuid.UUID
    booking_code: str
    status: BookingStatus
    booking_type: str
    pickup_at: datetime
    route: str
    total_amount: MoneyStr
    currency: str
    customer_phone: str
    created_at: datetime
    source: str = "musteri"
    channel: str | None = None
    service_type: str = "transfer"  # K-29
    days: int = 1
    partner_name: str | None = None  # K-96


@router.get("/bookings", response_model=list[AdminBookingRow])
def list_bookings(
    staff: OpsOrSupport,
    db: DbSession,
    p: Annotated[Page, Depends(page)],
    status: BookingStatus | None = None,
    code: str | None = None,
    source: BookingSource | None = None,
    service_type: ServiceType | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
):
    q = select(Booking)
    if status:
        q = q.where(Booking.status == status)
    if code:
        q = q.where(Booking.booking_code == code.upper())
    if source:
        q = q.where(Booking.source == source)
    if service_type:
        q = q.where(Booking.service_type == service_type)
    if date_from or date_to:
        q = q.join(BookingLeg, (BookingLeg.booking_id == Booking.id) & (BookingLeg.leg_order == 1))
        if date_from:
            q = q.where(BookingLeg.pickup_at >= datetime.combine(date_from, time.min, LOCAL_TZ))
        if date_to:
            q = q.where(BookingLeg.pickup_at < datetime.combine(date_to + timedelta(days=1), time.min, LOCAL_TZ))
    rows = db.scalars(q.order_by(Booking.created_at.desc()).limit(p.limit).offset(p.offset))
    return [
        AdminBookingRow(
            id=b.id, booking_code=b.booking_code, status=b.status, booking_type=b.booking_type.value,
            pickup_at=b.first_pickup_at,
            # K-29 günlük kiralamada bırakış yok (gün boyu): yalnızca başlangıç bölgesi.
            route=(b.legs[0].pickup_region.name if b.is_daily
                   else f"{b.legs[0].pickup_region.name} → {b.legs[0].dropoff_region.name}"),
            total_amount=b.total_amount, currency=b.currency.value,
            # Müşteri hassas alanları admin panelinde maskeli (ekran 14).
            customer_phone=mask_phone(b.customer.user.phone or ""), created_at=b.created_at,
            source=b.source.value, channel=b.channel.value if b.channel else None,
            service_type=b.service_type.value, days=len(b.legs) if b.is_daily else 1,
            partner_name=b.partner.name if b.partner else None,
        )
        for b in rows
    ]


def _booking(db, booking_id: uuid.UUID) -> Booking:
    b = db.get(Booking, booking_id)
    if b is None:
        raise NotFound("rezervasyon bulunamadı")
    return b


def _event_out(e: TripEvent, leg, see_coords: bool) -> dict:
    out = {"leg_id": str(e.booking_leg_id), "event": e.event_type.value, "at": e.occurred_at,
           "distance_m": None, "lat": None, "lng": None}
    if e.latitude is not None and e.longitude is not None and leg is not None:
        point = Point(e.latitude, e.longitude)
        target = eta.dropoff_point(leg) if e.event_type is TripEventType.FINISHED else eta.pickup_point(leg)
        out["distance_m"] = int(haversine_km(point, target) * 1000)
        if see_coords:
            out["lat"], out["lng"] = str(e.latitude), str(e.longitude)
    return out


def _day_usage(db, b: Booking) -> list[dict] | None:
    if not b.is_daily:
        return None
    out = []
    for leg in sorted(b.legs, key=lambda x: x.leg_order):
        u = daily_rental.day_usage(db, b, leg)
        if u is None:
            return None
        out.append({"leg_id": str(leg.id), "day": leg.leg_order, "status": leg.status.value,
                    "minutes_used": u.minutes_used, "km_used": u.km_used, "extra_hours": u.extra_hours,
                    "extra_km": u.extra_km, "extra_amount": f"{u.extra_amount:.2f}", "currency": b.currency.value,
                    "reported_at": leg.day_reported_at})
    return out


def _uetds_out(db, b: Booking) -> list[dict]:
    """K-94: bacak başına U-ETDS durumu. `error` zaten maskeli (yer tutucu iletisi gösterilmez)."""
    subs = {s.booking_leg_id: s for s in db.scalars(
        select(UetdsSubmission).where(UetdsSubmission.booking_leg_id.in_([leg.id for leg in b.legs])))}
    out = []
    for leg in b.legs:
        sub = subs.get(leg.id)
        status = uetds.leg_status(db, leg)
        error = sub.last_error if sub is not None and status == "hata" and sub.last_error != uetds.IN_FLIGHT else None
        out.append({"leg_id": str(leg.id), "status": status, "error": error,
                    "trip_ref": sub.trip_ref if sub is not None else None,
                    "resolvable": status == "hata" and uetds.needs_check(sub)})
    return out


def _mask_id(no: str) -> str:
    # Kısa (en çok 4 hane) numara hiç gösterilmez; aksi halde yalnızca son 3 hane.
    return "*" * len(no) if len(no) <= 4 else "*" * (len(no) - 3) + no[-3:]


def _passengers_out(b: Booking) -> list[dict]:
    return [{"position": p.position, "first_name": p.first_name, "last_name": p.last_name,
             "nationality": p.nationality, "gender": p.gender, "id_number": _mask_id(p.id_number)}
            for p in sorted(b.passengers, key=lambda x: x.position)]


def _coupon_code(db, b: Booking) -> str | None:
    coupon = db.get(Coupon, b.coupon_id) if b.coupon_id else None
    return coupon.code if coupon else None


def _cash_to_return(db, leg_ids: list[uuid.UUID]) -> list[dict]:
    """K-95: iptal edilen günün, şoföre önceden verilmiş nakdi. Müşteriye elden ya da havaleyle geri verilir."""
    rows = db.execute(
        select(DriverReceivable, Driver.full_name).join(Driver, Driver.id == DriverReceivable.driver_id)
        .join(BookingLeg, BookingLeg.id == DriverReceivable.booking_leg_id)
        .where(DriverReceivable.booking_leg_id.in_(leg_ids), BookingLeg.status == LegStatus.CANCELLED)
        .order_by(BookingLeg.leg_order))
    return [{"leg_id": str(r.booking_leg_id), "driver_name": name, "amount": f"{r.collected_amount:.2f}",
             "currency": r.currency.value, "status": r.status.value} for r, name in rows]


def _record_view(db: DbSession, b: Booking, staff_id: uuid.UUID, ip: str | None, now: datetime) -> None:
    """PRIV-07: detay yolcu adı ve adres içerir; kimin baktığı yazılır. Sayfa yenilemeleri kaydı şişirmesin diye
    aynı kişi aynı rezervasyon için saatte bir kez."""
    seen = db.scalar(select(AuditLog.id).where(
        AuditLog.entity_type == "booking", AuditLog.entity_id == str(b.id), AuditLog.action == "booking.view",
        AuditLog.actor_id == staff_id, AuditLog.created_at > now - timedelta(hours=1)).limit(1))
    if seen is None:
        audit.record(db, actor_id=staff_id, action="booking.view", entity_type="booking", entity_id=b.id, ip=ip)
        db.commit()


@router.get("/bookings/{booking_id}")
def booking_detail(booking_id: uuid.UUID, staff: OpsOrSupport, db: DbSession, ip: ClientIp, now: Now):
    b = _booking(db, booking_id)
    _record_view(db, b, staff.id, ip, now)
    leg_ids = [leg.id for leg in b.legs]
    legs_by_id = {leg.id: leg for leg in b.legs}
    see_coords = bool(staff.user.role_codes & {RoleCode.OPERATIONS.value, RoleCode.ADMIN.value})
    events = db.scalars(select(TripEvent).where(TripEvent.booking_leg_id.in_(leg_ids)).order_by(TripEvent.occurred_at))
    offers = db.scalars(select(DispatchOffer).where(DispatchOffer.booking_leg_id.in_(leg_ids)))
    pays = list(db.scalars(select(Payment).where(Payment.booking_id == b.id).order_by(Payment.created_at)))
    earnings = db.scalars(select(DriverLedger).where(DriverLedger.booking_leg_id.in_(leg_ids))
                          .order_by(DriverLedger.created_at))
    return {
        "booking": BookingOut.build(b, for_staff=True),
        "customer_phone": mask_phone(b.customer.user.phone or ""),
        # K-96: otelin adı, iletişimi ve misafire söylediği fiyat (iptal ve değişiklikte otel aranır).
        "partner": {"id": str(b.partner.id), "name": b.partner.name, "contact_phone": b.partner.contact_phone,
                    "contact_email": b.partner.contact_email, "sale_amount": f"{b.partner_sale_amount:.2f}",
                    "booked_by": b.partner_user.full_name if b.partner_user else None} if b.partner else None,
        "commission_rate": str(b.commission_rate),
        # K-99: boş dönüş işi (bacak → şoförün aldığı hakediş oranı).
        "empty_legs": {str(leg.id): f"{leg.empty_leg_rate:.2f}" for leg in b.legs if leg.empty_leg_source_leg_id},
        "price_eur": f"{b.price_eur:.2f}",
        "cancel_reason": b.cancel_reason,
        "cancel_source": b.cancel_source,
        "coupon_used": _coupon_code(db, b),
        "uetds": _uetds_out(db, b),
        # K-94: U-ETDS yolcu listesi (24 saat sonra silinir); kimlik no yalnızca son 3 hane.
        "passengers": _passengers_out(b),
        "customer_id": str(b.customer_id),
        "customer_name": (b.customer.full_name[:1] + "***") if b.customer.full_name else None,
        # K-54: kaynak, kanal, ödeme son anı, fiyat değişikliği, ödeme bağlantısı ve paylaşım metni.
        "manual": manual_bookings.manual_info(b),
        # K-63: olay anındaki sürücü konumu (kanıtlı bekleme, yolcu gelmedi). Herkes alış/varışa uzaklığı görür;
        # kesin koordinat yalnızca operasyon ve admin rolünde.
        "events": [_event_out(e, legs_by_id.get(e.booking_leg_id), see_coords) for e in events],
        "offers": [{"leg_id": str(o.booking_leg_id), "driver_id": str(o.driver_id), "status": o.status.value,
                    "offered_at": o.offered_at} for o in offers],
        "payments": [
            {"id": str(x.id), "provider": x.provider.value, "merchant_oid": x.merchant_oid,
             "amount": f"{x.amount:.2f}", "currency": x.currency.value, "status": x.status.value,
             "paid_at": x.paid_at, "manual_method": x.manual_method.value if x.manual_method else None,
             "provider_ref": x.provider_ref, "note": x.note, "purpose": x.purpose,
             "refundable": f"{bookings.refundable_amount(db, x):.2f}"
             if x.status in (PaymentStatus.PAID, PaymentStatus.PARTIALLY_REFUNDED) else "0.00",
             "refunds": [{"id": str(r.id), "amount": f"{r.amount:.2f}", "percent": r.refund_percent,
                          "status": r.status.value, "reason": r.reason} for r in x.refunds]}
            for x in pays
        ],
        # K-57: elle iade bu ödemeden yapılır (en yeni ödenmiş ödeme); arayüz yalnız bunu gösterir.
        # K-103: ek ödemeler (onay bekleyen aşım, ödeme bekleyen ya da ödenmiş fark).
        "charges": [charge_out(c) for c in b.charges],
        "cash_to_return": _cash_to_return(db, leg_ids),
        "missing_passengers": passengers.missing_count(b),
        "refund_target": (
            {"payment_id": str(rp.id), "refundable": f"{bookings.refundable_amount(db, rp):.2f}",
             "currency": rp.currency.value}
            if (rp := bookings.paid_payment(db, b)) is not None else None
        ),
        # K-57: bacakların sürücü hakedişleri (admin iptal edebilir).
        # K-79: günlük kiralamada gün başına kullanım (saat olaylardan, km sürücü beyanı) ve bilgi amaçlı aşım.
        "day_usage": _day_usage(db, b),
        "earnings": [
            {"id": str(e.id), "leg_id": str(e.booking_leg_id), "driver_id": str(e.driver_id), "kind": e.kind,
             "net": f"{e.net_amount:.2f}", "currency": e.currency.value,
             "net_try": f"{e.net_amount_try:.2f}" if e.net_amount_try is not None else None,
             "status": e.status.value, "in_payout": e.payout_id is not None}
            for e in earnings
        ],
    }


class PassengerCorrectionIn(PassengerIn):
    position: int = Field(ge=1, le=50)
    # Boşsa kayıtlı numara korunur (ekranda yalnızca son 3 hane görünür).
    id_number: str | None = Field(default=None, max_length=32)


class PassengersIn(BaseModel):
    """Yalnızca düzeltilen yolcular."""

    passengers: list[PassengerCorrectionIn] = Field(min_length=1, max_length=50)

    @field_validator("passengers")
    @classmethod
    def _unique_positions(cls, v: list[PassengerCorrectionIn]):
        if len({p.position for p in v}) != len(v):
            raise ValueError("aynı yolcu birden çok kez verilemez")
        return v


@router.put("/bookings/{booking_id}/passengers")
def correct_passengers(booking_id: uuid.UUID, body: PassengersIn, staff: OpsStaff, db: DbSession, ip: ClientIp,
                       now: Now):
    """K-94: yolcu kimliklerini düzeltir (ör. bakanlığın reddettiği pasaport no); U-ETDS bildirimi yenilenir."""
    b = _booking(db, booking_id)
    resubmitted = passengers.correct_passengers(
        db, b, [passengers.PassengerPatch(p.position, p.first_name, p.last_name, p.nationality, p.gender,
                                           p.id_number) for p in body.passengers], actor_id=staff.id, ip=ip, now=now)
    db.commit()
    return {"resubmitted": resubmitted, "passengers": _passengers_out(b)}


class AdminCancelIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)
    # Boşsa politika uygulanır; dolu ise iade oranını ezer (ör. operasyonel iptalde %100).
    refund_percent: int | None = Field(default=None, ge=0, le=100)
    # K-57: bacakların bekleyen sürücü hakedişleri de iptal edilsin mi.
    cancel_driver_earnings: bool = False
    # Senaryo 55: müşteri mi istedi, bizden mi kaynaklandı. Boşsa müşteriye bildirim gitmez.
    source: Literal["customer", "company"] | None = None


@router.post("/bookings/{booking_id}/cancel", response_model=BookingOut)
def cancel_booking(booking_id: uuid.UUID, body: AdminCancelIn, staff: OpsStaff, db: DbSession, ip: ClientIp, now: Now):
    """Personel iptali (K-57): yolculuk başlamış olsa da iptal edilir, sürücüye bildirim gider."""
    b = _booking(db, booking_id)
    bookings.cancel_booking(db, b, provider=get_payment_provider(), actor_id=staff.id, reason=body.reason,
                            now=now, ip=ip, override_refund_percent=body.refund_percent, by_staff=True,
                            cancel_driver_earnings=body.cancel_driver_earnings, source=body.source)
    db.commit()
    return BookingOut.build(b, for_staff=True)


class AdminDayCancelIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)
    refund_percent: int | None = Field(default=None, ge=0, le=100)
    source: Literal["customer", "company"] | None = None


@router.get("/bookings/{booking_id}/legs/{leg_id}/cancellation")
@router.get("/bookings/{booking_id}/days/{leg_id}/cancellation")
def day_cancellation_preview(booking_id: uuid.UUID, leg_id: uuid.UUID, staff: OpsOrSupport, db: DbSession, now: Now):
    """K-79: günlük kiralamada tek günün politika iadesi."""
    b = _booking(db, booking_id)
    q = bookings.day_refund_quote(db, b, bookings.daily_leg(b, leg_id), now)
    return {**q.__dict__, "refund_amount": f"{q.refund_amount:.2f}", "hours_left": f"{q.hours_left:.2f}",
            "discount_removed": f"{q.discount_removed:.2f}", "currency": b.currency.value}


@router.post("/bookings/{booking_id}/legs/{leg_id}/cancel", response_model=BookingOut)
@router.post("/bookings/{booking_id}/days/{leg_id}/cancel", response_model=BookingOut)
def cancel_day(booking_id: uuid.UUID, leg_id: uuid.UUID, body: AdminDayCancelIn, staff: OpsStaff, db: DbSession,
               ip: ClientIp, now: Now):
    """K-79: tek günü iptal eder; iade oranı boşsa politika uygulanır."""
    b = _booking(db, booking_id)
    bookings.cancel_day(db, b, leg_id, provider=get_payment_provider(), actor_id=staff.id, reason=body.reason,
                        now=now, ip=ip, by_staff=True, override_refund_percent=body.refund_percent,
                        source=body.source)
    db.commit()
    db.refresh(b)
    return BookingOut.build(b, for_staff=True)


class AdminRefundIn(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    reason: str = Field(min_length=3, max_length=255)


@router.post("/bookings/{booking_id}/refund")
def refund_booking(booking_id: uuid.UUID, body: AdminRefundIn, staff: OpsOrFinance, db: DbSession, ip: ClientIp):
    """Müşteriye elle para iadesi (K-57), rezervasyonun durumundan bağımsız."""
    b = _booking(db, booking_id)
    refund = bookings.staff_refund(db, b, provider=get_payment_provider(), actor_id=staff.id,
                                   amount=body.amount, reason=body.reason, ip=ip)
    db.commit()
    return {"id": str(refund.id), "amount": f"{refund.amount:.2f}", "status": refund.status.value}


class TipRefundIn(BaseModel):
    reason: str = Field(min_length=3, max_length=255)


@router.post("/bookings/{booking_id}/tip-refund")
def refund_tip(booking_id: uuid.UUID, body: TipRefundIn, staff: OpsOrFinance, db: DbSession, ip: ClientIp):
    """K-81: ödenmiş bahşişin tam iadesi; sürücünün bekleyen bahşiş hakedişi iptal edilir."""
    b = _booking(db, booking_id)
    refund = ratings.staff_tip_refund(db, b, provider=get_payment_provider(), actor_id=staff.id,
                                      reason=body.reason, ip=ip)
    db.commit()
    return {"id": str(refund.id), "amount": f"{refund.amount:.2f}", "status": refund.status.value}


class LedgerCancelIn(BaseModel):
    reason: str = Field(min_length=3, max_length=255)


@router.post("/ledger/{entry_id}/cancel")
def cancel_earning(entry_id: uuid.UUID, body: LedgerCancelIn, staff: OpsOrFinance, db: DbSession, ip: ClientIp):
    """Sürücü hakedişini iptal eder (K-57). Ödenmiş hakediş iptal edilemez."""
    entry = db.get(DriverLedger, entry_id)
    if entry is None:
        raise NotFound("hakediş bulunamadı")
    bookings.cancel_ledger_entry(db, entry, actor_id=staff.id, reason=body.reason, ip=ip)
    db.commit()
    return {"id": str(entry.id), "status": entry.status.value}


# --- Eşleştirme --------------------------------------------------------------


@router.get("/dispatch/pending")
def pending(staff: OpsStaff, db: DbSession, now: Now):
    return [
        {"leg_id": str(leg.id), "booking_code": leg.booking.booking_code,
         "booking_type": leg.booking.booking_type.value, "pickup_at": leg.pickup_at,
         "pickup": leg.pickup_region.name, "dropoff": leg.dropoff_region.name,
         "vehicle_type": leg.booking.vehicle_type.code, "passengers": leg.booking.passenger_count}
        for leg in dispatch.pending_legs(db, now, limit=common.MAX_LIST)
    ]


@router.get("/dispatch/pending/count")
def pending_count(staff: OpsStaff, db: DbSession, now: Now):
    """REV-C-7: eşleştirme bekleyen işlerin toplamı ve liste sınırı; liste kesildiyse admin ekranı bunu gösterir."""
    return {"total": dispatch.pending_leg_count(db, now), "limit": common.MAX_LIST}


def _leg(db, leg_id: uuid.UUID) -> BookingLeg:
    leg = db.get(BookingLeg, leg_id)
    if leg is None:
        raise NotFound("bacak bulunamadı")
    return leg


@router.get("/dispatch/legs/{leg_id}/candidates")
def candidates(leg_id: uuid.UUID, staff: OpsStaff, db: DbSession, now: Now):
    leg = _leg(db, leg_id)
    return [
        {"driver_id": str(c.driver.id), "driver_name": c.driver.full_name, "is_online": c.driver.is_online,
         "vehicle_id": str(c.vehicle.id), "plate": c.vehicle.plate, "vehicle": f"{c.vehicle.brand} {c.vehicle.model}"}
        for c in dispatch.eligible_candidates(db, leg, require_online=False, now=now)
    ]


class AssignIn(BaseModel):
    driver_id: uuid.UUID
    vehicle_id: uuid.UUID | None = None


@router.post("/dispatch/legs/{leg_id}/assign", status_code=204)
def assign(leg_id: uuid.UUID, body: AssignIn, staff: OpsStaff, db: DbSession, ip: ClientIp, now: Now):
    leg = _leg(db, leg_id)
    dispatch.manual_assign(db, leg, body.driver_id, body.vehicle_id, actor_id=staff.id, now=now, ip=ip)
    db.commit()


@router.get("/dispatch/bookings/{booking_id}/candidates")
def booking_candidates(booking_id: uuid.UUID, staff: OpsStaff, db: DbSession, now: Now):
    """K-79: günlük kiralamanın açık günlerinin hepsine uygun sürücüler (toplu atama için)."""
    b = _booking(db, booking_id)
    return [
        {"driver_id": str(c.driver.id), "driver_name": c.driver.full_name, "is_online": c.driver.is_online,
         "vehicle_id": str(c.vehicle.id), "plate": c.vehicle.plate, "vehicle": f"{c.vehicle.brand} {c.vehicle.model}"}
        for c in dispatch.booking_candidates(db, b, now)
    ]


@router.post("/dispatch/bookings/{booking_id}/assign-all")
def assign_all(booking_id: uuid.UUID, body: AssignIn, staff: OpsStaff, db: DbSession, ip: ClientIp, now: Now):
    """K-79: günlük kiralamanın açık günlerinin tümünü tek sürücüye atar (ya hepsi ya hiçbiri)."""
    b = _booking(db, booking_id)
    legs = dispatch.assign_all_days(db, b, body.driver_id, body.vehicle_id, actor_id=staff.id, now=now, ip=ip)
    db.commit()
    return {"assigned_days": [leg.leg_order for leg in legs]}


@router.post("/dispatch/legs/{leg_id}/offer")
def send_offers(leg_id: uuid.UUID, staff: OpsStaff, db: DbSession, now: Now):
    leg = _leg(db, leg_id)
    sent = dispatch.offer_leg(db, leg, now=now)
    db.commit()
    return {"sent": sent}


@router.get("/dispatch/legs/{leg_id}/replacement")
def replacement_info(leg_id: uuid.UUID, staff: OpsStaff, db: DbSession, now: Now):
    """K-101: yoldaki işin şoförünü değiştirme formu için şoför kazancı, konum durumu ve uygun şoförler."""
    leg = _leg(db, leg_id)
    if leg.driver_id is None or leg.status not in dispatch.REPLACEABLE:
        raise Conflict("yalnızca yoldaki işin şoförü bu yolla değiştirilir", code="leg_not_replaceable")
    return {"booking_code": leg.booking.booking_code, "status": leg.status.value, "driver_name": leg.driver.full_name,
            "net": str(commission.leg_split(leg).net), "currency": leg.booking.currency.value,
            "location_known": dispatch.relay_point(db, leg) is not None,
            "candidates": [c for c in candidates(leg_id, staff, db, now) if c["driver_id"] != str(leg.driver_id)]}


class ReplaceDriverIn(AssignIn):
    reason: str = Field(min_length=3, max_length=500)
    # Yolcu araçtaysa zorunlu: önceki şoföre ödenecek net pay (rezervasyon para biriminde, 0 olabilir).
    previous_driver_share: Decimal | None = Field(default=None, ge=0, max_digits=10, decimal_places=2)
    lat: Decimal | None = Field(default=None, ge=-90, le=90)
    lng: Decimal | None = Field(default=None, ge=-180, le=180)


@router.post("/dispatch/legs/{leg_id}/replace-driver")
def replace_driver(leg_id: uuid.UUID, body: ReplaceDriverIn, staff: OpsStaff, db: DbSession, ip: ClientIp, now: Now):
    """K-101: yoldaki işi (yolcu araçta olsa da) başka şoföre verir."""
    leg = _leg(db, leg_id)
    at = Point(body.lat, body.lng) if body.lat is not None and body.lng is not None else None
    dispatch.replace_driver(db, leg, body.driver_id, body.vehicle_id, actor_id=staff.id, reason=body.reason, now=now,
                            ip=ip, previous_share=body.previous_driver_share, at=at)
    db.commit()
    return {"leg_id": str(leg.id), "status": leg.status.value}


def _issue_out(i: TripIssue) -> dict:
    leg = i.leg
    return {"id": str(i.id), "kind": i.kind, "reason": i.reason, "note": i.note, "created_at": i.created_at,
            "passenger_count": i.passenger_count, "lat": str(i.latitude) if i.latitude is not None else None,
            "lng": str(i.longitude) if i.longitude is not None else None, "driver_id": str(i.driver_id),
            "driver_name": i.driver.full_name, "leg_id": str(leg.id), "leg_status": leg.status.value,
            "booking_id": str(leg.booking_id), "booking_code": leg.booking.booking_code, "pickup_at": leg.pickup_at,
            "pickup": leg.pickup_region.name, "dropoff": leg.dropoff_region.name}


@router.get("/trip-issues")
def list_trip_issues(staff: OpsStaff, db: DbSession):
    """K-101: şoförlerin açık bildirimleri (sorun, işi bırakma isteği, fazla yolcu)."""
    return [_issue_out(i) for i in trip_issues.open_issues(db, common.MAX_LIST)]


class IssueResolveIn(BaseModel):
    action: Literal["done", "reject", "release_to_pool"]
    note: str | None = Field(default=None, max_length=500)


@router.post("/trip-issues/{issue_id}/resolve")
def resolve_trip_issue(issue_id: uuid.UUID, body: IssueResolveIn, staff: OpsStaff, db: DbSession, ip: ClientIp,
                       now: Now):
    issue = trip_issues.resolve(db, issue_id, action=body.action, note=body.note, actor_id=staff.id, now=now, ip=ip)
    db.commit()
    return {"id": str(issue.id), "status": issue.status, "resolution": issue.resolution}


class ForceAdvanceIn(BaseModel):
    event: TripEventType
    # Gerekçe zorunlu; denetim kaydına yazılır.
    reason: str = Field(min_length=10, max_length=500)

    @field_validator("reason")
    @classmethod
    def _reason_not_blank(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 10:
            raise ValueError("gerekçe en az 10 karakter olmalı")
        return v


@router.post("/dispatch/legs/{leg_id}/force-advance")
def force_advance(leg_id: uuid.UUID, body: ForceAdvanceIn, staff: OpsStaff, db: DbSession, ip: ClientIp, now: Now):
    """REV-B-5: sürücü zaman/konum kontrollerine takılıp kilitlendiğinde operasyonun çıkış yolu. Yalnızca admin ve
    operasyon. Zaman/konum kontrollerini atlar, durum makinesi sırasını atlamaz; gerekçe denetim kaydına yazılır."""
    leg = db.get(BookingLeg, leg_id, with_for_update={"of": BookingLeg})
    if leg is None:
        raise NotFound("bacak bulunamadı")
    db.refresh(leg)
    dispatch.force_advance(db, leg, body.event, actor_id=staff.id, reason=body.reason, now=now, ip=ip)
    db.commit()
    if leg.status is LegStatus.COMPLETED:
        live_location.clear(leg)
    return {"leg_id": str(leg.id), "status": leg.status.value}


@router.post("/legs/{leg_id}/uetds/retry")
def uetds_retry(leg_id: uuid.UUID, staff: OpsStaff, db: DbSession, ip: ClientIp, now: Now):
    """K-94: U-ETDS bildirimini elle yeniden dene; kayıt sonraki dakikalık çalıştırmada işlenir."""
    leg = _leg(db, leg_id)
    # Yalnızca hatalı bildirim yeniden denenir (gönderilmiş, iptal, bekleyen, kayıtsız ve ilk gönderim sürerken değil).
    if uetds.leg_status(db, leg) != "hata" or uetds.request_retry(db, leg.id, now) is None:
        raise Conflict("yalnızca hata durumundaki U-ETDS bildirimi yeniden denenebilir", code="uetds_not_retryable")
    audit.record(db, actor_id=staff.id, action="uetds.retry", entity_type="booking_leg", entity_id=leg.id, ip=ip)
    db.commit()
    return {"leg_id": str(leg.id), "status": uetds.leg_status(db, leg)}


class UetdsResolveIn(BaseModel):
    """Personelin U-ETDS ekranında gördüğü: açık seferin referansı ya da sefer bulunmadığı onayı (biri zorunlu)."""

    trip_ref: str | None = Field(default=None, pattern=r"^[A-Za-z0-9-]{1,64}$")
    not_found: bool = False

    @model_validator(mode="after")
    def _exactly_one(self):
        if (self.trip_ref is not None) == self.not_found:
            raise ValueError("sefer referansı ya da sefer bulunmadığı onayı verilmeli")
        return self


@router.post("/legs/{leg_id}/uetds/resolve")
def uetds_resolve(leg_id: uuid.UUID, body: UetdsResolveIn, staff: OpsStaff, db: DbSession, ip: ClientIp, now: Now):
    """K-94: sonucu belirsiz U-ETDS bildirimini elle sonuçlandırır (çift sefer açılmasın)."""
    leg = _leg(db, leg_id)
    previous = db.scalar(select(UetdsSubmission.trip_ref).where(UetdsSubmission.booking_leg_id == leg.id))
    uetds.resolve(db, leg.id, body.trip_ref, now)
    audit.record(db, actor_id=staff.id, action="uetds.resolve", entity_type="booking_leg", entity_id=leg.id, ip=ip,
                 changes={"trip_ref": body.trip_ref, "not_found": body.not_found,
                          "previous_trip_ref": previous})
    db.commit()
    return {"leg_id": str(leg.id), "status": uetds.leg_status(db, leg)}


@router.get("/drivers/online")
def online_drivers(staff: OpsStaff, db: DbSession):
    rows = db.scalars(select(Driver).where(Driver.is_online.is_(True)).order_by(Driver.full_name)
                      .limit(common.MAX_LIST))
    return [{"id": str(d.id), "full_name": d.full_name} for d in rows]
