"""K-103: personelin rezervasyon değişikliği ve ek ödemeler (günlük aşım onayı, değişiklik farkı)."""

from __future__ import annotations

import uuid
from decimal import Decimal

from fastapi import APIRouter
from pydantic import AwareDatetime, BaseModel, Field

from app.api.admin import common
from app.api.deps import ClientIp, DbSession, Now, OpsOrFinance, OpsStaff
from app.api.public import to_place
from app.api.schemas import BookingOut, PlaceIn
from app.errors import NotFound
from app.models import Booking, BookingCharge, BookingLeg
from app.providers.payments import get_payment_provider
from app.providers.routing import get_routing
from app.services import booking_changes, charges

router = APIRouter()


class ChangeIn(BaseModel):
    pickup_at: AwareDatetime | None = None
    pickup: PlaceIn | None = None
    dropoff: PlaceIn | None = None
    vehicle_type_code: str | None = Field(default=None, max_length=20)
    passenger_count: int | None = Field(default=None, ge=1, le=60)

    def to_change(self, db) -> booking_changes.Change:
        return booking_changes.Change(
            pickup_at=self.pickup_at, pickup=to_place(db, self.pickup) if self.pickup else None,
            dropoff=to_place(db, self.dropoff) if self.dropoff else None,
            vehicle_type_code=self.vehicle_type_code, passenger_count=self.passenger_count)


class ChangeApplyIn(ChangeIn):
    reason: str = Field(min_length=3, max_length=255)
    # Müşteriden istenecek fark; boşsa fiyat aynı kalır.
    charge_amount: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=2)


def _booking(db, booking_id: uuid.UUID) -> Booking:
    booking = db.get(Booking, booking_id)
    if booking is None:
        raise NotFound("rezervasyon bulunamadı")
    return booking


@router.post("/bookings/{booking_id}/legs/{leg_id}/change/preview")
def preview_change(booking_id: uuid.UUID, leg_id: uuid.UUID, body: ChangeIn, staff: OpsStaff, db: DbSession, now: Now):
    booking = _booking(db, booking_id)
    p = booking_changes.preview(db, booking, leg_id, body.to_change(db), router=get_routing(), now=now)
    return {"old_price": f"{p.old_price:.2f}", "new_price": f"{p.new_price:.2f}",
            "difference": f"{p.difference:.2f}", "currency": booking.currency.value}


@router.post("/bookings/{booking_id}/legs/{leg_id}/change", response_model=BookingOut)
def apply_change(booking_id: uuid.UUID, leg_id: uuid.UUID, body: ChangeApplyIn, staff: OpsStaff, db: DbSession,
                 ip: ClientIp, now: Now):
    booking = _booking(db, booking_id)
    booking_changes.apply(db, booking, leg_id, body.to_change(db), charge_amount=body.charge_amount,
                          reason=body.reason.strip(), router=get_routing(), actor_id=staff.id, now=now, ip=ip)
    db.commit()
    db.refresh(booking)
    return BookingOut.build(booking, for_staff=True)


def charge_out(c: BookingCharge, leg: BookingLeg | None = None) -> dict:
    out = {"id": str(c.id), "leg_id": str(c.booking_leg_id), "kind": c.kind, "status": c.status,
           "amount": f"{c.amount:.2f}", "currency": c.currency.value, "extra_hours": c.extra_hours,
           "extra_km": c.extra_km, "note": c.note, "created_at": c.created_at, "paid_at": c.paid_at}
    if leg is not None:
        out.update(booking_id=str(leg.booking_id), booking_code=leg.booking.booking_code, day=leg.leg_order,
                   pickup_at=leg.pickup_at, km_reported=leg.day_km_used is not None)
    return out


@router.get("/charges/pending")
def pending_charges(staff: OpsStaff, db: DbSession):
    """Personel onayı bekleyen günlük kiralama aşımları."""
    return [charge_out(c, db.get(BookingLeg, c.booking_leg_id))
            for c in charges.awaiting_approval(db, common.MAX_LIST)]


class ChargeApproveIn(BaseModel):
    # Boşsa hesaplanan tutar onaylanır.
    amount: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=2)


class ChargeReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=255)


@router.post("/charges/{charge_id}/approve")
def approve_charge(charge_id: uuid.UUID, body: ChargeApproveIn, staff: OpsStaff, db: DbSession, ip: ClientIp, now: Now):
    charge = charges.approve(db, charge_id, amount=body.amount, actor_id=staff.id, now=now, ip=ip)
    db.commit()
    return charge_out(charge)


@router.post("/charges/{charge_id}/cancel")
def cancel_charge(charge_id: uuid.UUID, body: ChargeReasonIn, staff: OpsStaff, db: DbSession, ip: ClientIp, now: Now):
    charge = charges.cancel(db, charge_id, reason=body.reason, actor_id=staff.id, now=now, ip=ip)
    db.commit()
    return charge_out(charge)


@router.post("/charges/{charge_id}/refund")
def refund_charge(charge_id: uuid.UUID, body: ChargeReasonIn, staff: OpsOrFinance, db: DbSession, ip: ClientIp):
    charge = charges.staff_refund(db, charge_id, reason=body.reason, provider=get_payment_provider(),
                                  actor_id=staff.id, ip=ip)
    db.commit()
    return charge_out(charge)


