"""Admin: şikâyet incelemesi (K-55).

- Yolculuk sohbeti (K-50) personel tarafından yalnızca gerekçe yazılarak açılır; her açılış gerekçesiyle denetim
  kaydına düşer. Mesajlar yolculuktan 30 gün sonra silindiği için daha eski sohbet boş döner.
- Nakit işte yolcu gelmedi (K-88): para alınmadığından hakediş oluşmaz; operasyon sürücüye ödeme ya da ret kararı verir.
- Müşterinin kendisinin bitirdiği yolculuklar (K-48) planlanan ve gerçekleşen süreyle listelenir; erken bitiş
  ve sürücü/yolcu anlaşmazlıkları buradan incelenir.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import func, or_, select
from sqlalchemy.orm import aliased, contains_eager

from app import commission, packages
from app.api.admin.common import Page, page
from app.api.deps import ClientIp, DbSession, Now, OpsOrSupport, OpsStaff
from app.errors import Conflict, DomainError, NotFound
from app.localtime import LOCAL_TZ
from app.models import (
    Booking,
    BookingLeg,
    Driver,
    DriverLedger,
    TripEvent,
    TripMessage,
    User,
)
from app.models.enums import Currency, TripEventType, UserKind
from app.services import audit
from app.services.messages import RETENTION
from app.services.quotes import latest_exchange_rate

router = APIRouter(tags=["admin:trip-review"])


class ChatViewIn(BaseModel):
    # Şikâyet veya talep referansı; denetim kaydına yazılır (KVKK: amaçla sınırlı erişim).
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=300)]


@router.post("/bookings/{booking_id}/messages")
def view_chat(booking_id: uuid.UUID, body: ChatViewIn, staff: OpsOrSupport, db: DbSession, ip: ClientIp):
    """Rezervasyonun tüm bacaklarındaki müşteri–sürücü yazışması. Okundu bilgisi değişmez (personel okuması
    karşı tarafa "okundu" göstermez)."""
    b = db.get(Booking, booking_id)
    if b is None:
        raise NotFound("rezervasyon bulunamadı")
    legs = {leg.id: leg for leg in b.legs}
    rows = list(db.scalars(
        select(TripMessage).where(TripMessage.booking_leg_id.in_(legs.keys()))
        .order_by(TripMessage.created_at).limit(2000)
    ))
    # Mesajı yazan sürücü (iş devredildiyse bacağın şimdiki sürücüsünden farklı olabilir).
    senders = {d.id: d.full_name for d in db.scalars(
        select(Driver).where(Driver.id.in_({m.driver_id for m in rows if m.driver_id})))}
    audit.record(db, actor_id=staff.id, action="booking.chat_view", entity_type="booking", entity_id=b.id,
                 changes={"reason": body.reason, "message_count": len(rows)}, ip=ip)
    db.commit()
    return {
        "retention_days": RETENTION.days,
        "legs": [
            {
                "leg_id": str(leg.id),
                "leg_order": leg.leg_order,
                "status": leg.status.value,
                "driver_name": leg.driver.full_name if leg.driver else None,
                "passenger_name": b.passenger_name,
            }
            for leg in b.legs
        ],
        "messages": [
            {"id": str(m.id), "leg_id": str(m.booking_leg_id), "sender": m.sender, "body": m.body,
             "created_at": m.created_at, "read_at": m.read_at,
             "driver_name": senders.get(m.driver_id) if m.sender == "driver" else None}
            for m in rows
        ],
    }


@router.get("/trips/customer-finished")
def customer_finished(
    staff: OpsOrSupport,
    db: DbSession,
    p: Annotated[Page, Depends(page)],
    date_from: date | None = None,
    date_to: date | None = None,
    early: bool = False,
):
    """K-48: yolculuğu müşterinin bitirdiği bacaklar (bitti olayının aktörü müşteri), en yeni önce.
    `early=true`: yalnızca planlanan sürenin yarısından kısa bitenler (sayfalamadan önce veritabanında süzülür)."""
    finished = aliased(TripEvent)
    q = (
        select(BookingLeg, finished.occurred_at, Booking.booking_code)
        .join(Booking, Booking.id == BookingLeg.booking_id)
        .join(finished, (finished.booking_leg_id == BookingLeg.id) & (finished.event_type == TripEventType.FINISHED))
        .join(User, User.id == finished.actor_id)
        .where(User.kind == UserKind.CUSTOMER)
    )
    if early:
        started_ev = aliased(TripEvent)
        q = q.join(
            started_ev,
            (started_ev.booking_leg_id == BookingLeg.id) & (started_ev.event_type == TripEventType.STARTED),
        ).where(
            BookingLeg.duration_minutes.is_not(None),
            func.extract("epoch", finished.occurred_at - started_ev.occurred_at) / 60
            < BookingLeg.duration_minutes / 2.0,
        )
    if date_from:
        q = q.where(finished.occurred_at >= datetime.combine(date_from, time.min, LOCAL_TZ))
    if date_to:
        q = q.where(finished.occurred_at < datetime.combine(date_to + timedelta(days=1), time.min, LOCAL_TZ))
    rows = db.execute(q.order_by(finished.occurred_at.desc()).limit(p.limit).offset(p.offset)).all()

    started = dict(db.execute(
        select(TripEvent.booking_leg_id, TripEvent.occurred_at).where(
            TripEvent.booking_leg_id.in_([leg.id for leg, _, _ in rows]),
            TripEvent.event_type == TripEventType.STARTED,
        )
    ).all()) if rows else {}

    out = []
    for leg, finished_at, booking_code in rows:
        start = started.get(leg.id)
        actual = round((finished_at - start).total_seconds() / 60) if start else None
        out.append({
            "booking_id": str(leg.booking_id),
            "booking_code": booking_code,
            "leg_id": str(leg.id),
            "leg_order": leg.leg_order,
            "route": f"{leg.pickup_region.name} → {leg.dropoff_region.name}",
            "pickup_at": leg.pickup_at,
            "started_at": start,
            "finished_at": finished_at,
            "planned_minutes": leg.duration_minutes,
            "actual_minutes": actual,
            # Planlanan sürenin yarısından kısa bittiyse erken bitiş olarak işaretlenir.
            "early": bool(actual is not None and leg.duration_minutes and actual < leg.duration_minutes / 2),
            "distance_km": f"{leg.distance_km:.1f}",
            "driver_name": leg.driver.full_name if leg.driver else None,
        })
    return out


# --- K-88: nakit işte "yolcu gelmedi" kararı -------------------------------------------------------------------

NO_SHOW_KIND = "no_show"  # driver_ledger.kind (bacak başına tek kayıt)


@router.get("/cash-no-shows")
def list_cash_no_shows(staff: OpsStaff, db: DbSession, p: Annotated[Page, Depends(page)], resolved: bool = False):
    """Sürücüye nakit ödenecek işte yolcu gelmedi: para alınmadığı için hakediş oluşmaz, operasyon karar verir.
    `resolved=false`: karar bekleyenler (eskiden yeniye), `true`: karar verilenler (yeniden eskiye)."""
    q = (select(BookingLeg).join(Booking, Booking.id == BookingLeg.booking_id)
         .where(or_(Booking.cash_by_driver.is_(True), Booking.payment_plan == packages.STANDARD),
                BookingLeg.no_show_at.is_not(None)))
    if resolved:
        q = q.where(BookingLeg.cash_no_show_resolution.is_not(None)).order_by(BookingLeg.cash_no_show_resolved_at.desc())
    else:
        q = q.where(BookingLeg.cash_no_show_resolution.is_(None)).order_by(BookingLeg.no_show_at)
    legs = list(db.scalars(q.options(contains_eager(BookingLeg.booking)).limit(p.limit).offset(p.offset)))
    paid = {e.booking_leg_id: e for e in db.scalars(select(DriverLedger).where(
        DriverLedger.booking_leg_id.in_([leg.id for leg in legs]), DriverLedger.kind == NO_SHOW_KIND))} if legs else {}
    out = []
    for leg in legs:
        b = leg.booking
        share = _no_show_cap(leg)
        entry = paid.get(leg.id)
        out.append({
            "leg_id": str(leg.id),
            "booking_id": str(b.id),
            "booking_code": b.booking_code,
            "leg_order": leg.leg_order,
            "route": f"{leg.pickup_region.name} → {leg.dropoff_region.name}",
            "pickup_at": leg.pickup_at,
            "arrived_at": leg.arrived_at,
            "no_show_at": leg.no_show_at,
            "driver_name": leg.driver.full_name if leg.driver else None,
            "total_amount": f"{(leg.cash_amount if leg.cash_amount is not None else b.total_amount):.2f}",
            # K-95: Standart pakette kapora şirkettedir; şoföre en çok o kadar ödenir.
            "deposit": f"{leg.card_amount:.2f}" if leg.cash_amount is not None else None,
            "currency": b.currency.value,
            "driver_share": f"{share:.2f}",
            "resolution": leg.cash_no_show_resolution,
            "resolved_at": leg.cash_no_show_resolved_at,
            "paid_amount": f"{entry.net_amount:.2f}" if entry else None,
        })
    return out


def _no_show_cap(leg: BookingLeg) -> Decimal:
    """Şoföre ödenebilecek en çok tutar: işteki payı; Standart pakette yanan kaporayı aşamaz (K-95)."""
    share = commission.leg_split(leg).net
    return min(share, leg.card_amount) if leg.cash_amount is not None else share


class CashNoShowDecisionIn(BaseModel):
    decision: Literal["pay", "reject"]
    # Sürücüye ödenecek tutar (rezervasyon para biriminde); en çok sürücünün bu işteki payı.
    amount: Decimal | None = Field(default=None, gt=0, max_digits=10, decimal_places=2)
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=300)]


@router.post("/cash-no-shows/{leg_id}")
def decide_cash_no_show(leg_id: uuid.UUID, body: CashNoShowDecisionIn, staff: OpsStaff, db: DbSession,
                        ip: ClientIp, now: Now):
    """Operasyon olay konumlarına ve bekleme süresine bakıp karar verir. Ödeme sürücü hakedişine eklenir
    (komisyonsuz; EUR işte yolcu gelmedi anındaki TCMB alış kuruyla TL'ye çevrilir). Karar bir kez verilir."""
    # Yalnızca bacak satırı kilitlenir (joined yüklenen sürücü ilişkisi outer join; FOR UPDATE ona uygulanamaz).
    leg = db.scalar(select(BookingLeg).where(BookingLeg.id == leg_id).with_for_update(of=BookingLeg)
                    .execution_options(populate_existing=True))
    if leg is None or not packages.pays_driver_cash(leg.booking) or leg.no_show_at is None:
        raise NotFound("nakit işte yolcu gelmedi kaydı bulunamadı")
    if leg.cash_no_show_resolution is not None:
        raise Conflict("bu iş için karar verilmiş", code="already_resolved")
    if leg.driver_id is None:
        raise Conflict("işte sürücü yok", code="no_driver")
    b = leg.booking
    changes: dict = {"decision": body.decision, "reason": body.reason}
    if body.decision == "pay":
        share = _no_show_cap(leg)
        if body.amount is None:
            raise DomainError("ödenecek tutar gerekli", code="amount_required")
        if body.amount > share:
            raise DomainError(f"tutar sürücünün bu işteki payını ({share:.2f}) aşamaz", code="amount_too_high")
        if b.currency is Currency.TRY:
            net_try = body.amount
        else:
            # K-88: iş bittiği andaki (yolcu gelmedi kaydı) TCMB alış kuru; karar günü değil.
            rate = latest_exchange_rate(db, leg.no_show_at)
            net_try = (body.amount * rate.payout_rate).quantize(Decimal("0.01")) if rate else None
        db.add(DriverLedger(driver_id=leg.driver_id, booking_leg_id=leg.id, gross_amount=body.amount,
                            commission_amount=Decimal(0), net_amount=body.amount, currency=b.currency,
                            net_amount_try=net_try, kind=NO_SHOW_KIND))
        changes.update(amount=body.amount, currency=b.currency)
    leg.cash_no_show_resolution = "paid" if body.decision == "pay" else "rejected"
    leg.cash_no_show_resolved_at = now
    leg.cash_no_show_resolved_by = staff.id
    audit.record(db, actor_id=staff.id, action="booking_leg.cash_no_show_decision", entity_type="booking_leg",
                 entity_id=leg.id, changes=changes, ip=ip)
    db.commit()
    return {"ok": True, "resolution": leg.cash_no_show_resolution}
