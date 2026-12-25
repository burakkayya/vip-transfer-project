"""K-102: müşterinin rezervasyonunda yapabildiği değişiklikler (uçuş numarası; uçuşu iptal olduysa yeni alış saati)
ve uygulamanın gösterdiği bildirimlerin onayı."""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter
from pydantic import AwareDatetime, BaseModel, Field

from app.api.customer import _own_booking
from app.api.deps import ClientIp, CurrentCustomer, DbSession, Now
from app.api.schemas import FLIGHT_NO, BookingOut, CheckoutOut, PassengerIn
from app.providers.payments import get_payment_provider
from app.services import charges, customer_alerts, leg_changes, passengers, quotes

router = APIRouter(prefix="/me", tags=["customer"])


class LegFlightIn(BaseModel):
    flight_no: str = Field(pattern=FLIGHT_NO)
    scheduled_at: datetime | None = None


class RescheduleIn(BaseModel):
    pickup_at: AwareDatetime
    flight_no: str | None = Field(default=None, pattern=FLIGHT_NO)


class UpdatesAckIn(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=100)


@router.put("/bookings/{code}/legs/{leg_id}/flight", response_model=BookingOut)
def set_flight(code: str, leg_id: uuid.UUID, body: LegFlightIn, customer: CurrentCustomer, db: DbSession,
               ip: ClientIp):
    booking = _own_booking(db, customer, code)
    quotes.check_user_rate_limit(customer.user_id)
    leg_changes.set_flight(db, booking, leg_id, body.flight_no, body.scheduled_at, actor_id=customer.user_id, ip=ip)
    db.commit()
    return BookingOut.build(booking, with_route=True)


@router.post("/bookings/{code}/legs/{leg_id}/reschedule", response_model=BookingOut)
def reschedule(code: str, leg_id: uuid.UUID, body: RescheduleIn, customer: CurrentCustomer, db: DbSession,
               ip: ClientIp, now: Now):
    """Uçuşu iptal olan müşteri yeni alış saatini (ve varsa yeni uçuş numarasını) bildirir."""
    booking = _own_booking(db, customer, code)
    quotes.check_user_rate_limit(customer.user_id)
    leg_changes.reschedule_after_cancelled_flight(db, booking, leg_id, body.pickup_at, body.flight_no,
                                                  actor_id=customer.user_id, now=now, ip=ip)
    db.commit()
    return BookingOut.build(booking, with_route=True)


class ExtraPassengersIn(BaseModel):
    passengers: list[PassengerIn] = Field(min_length=1, max_length=50)


@router.post("/bookings/{code}/passengers", response_model=BookingOut)
def add_passengers(code: str, body: ExtraPassengersIn, customer: CurrentCustomer, db: DbSession, ip: ClientIp,
                   now: Now):
    """K-103: kişi sayısı sonradan arttıysa eksik yolcuların kimliklerini müşteri girer."""
    booking = _own_booking(db, customer, code)
    passengers.add_passengers(db, booking, [p.to_input() for p in body.passengers], actor_id=customer.user_id, ip=ip,
                              now=now)
    db.commit()
    return BookingOut.build(booking, with_route=True)


@router.post("/bookings/{code}/charges/{charge_id}/payments", response_model=CheckoutOut)
def pay_charge(code: str, charge_id: uuid.UUID, customer: CurrentCustomer, db: DbSession, ip: ClientIp, now: Now):
    """K-103: paket aşımı ya da değişiklik farkı için kart ödeme sayfası."""
    booking = _own_booking(db, customer, code)
    payment, checkout = charges.start_payment(db, booking, customer, charge_id, get_payment_provider(), user_ip=ip,
                                              now=now)
    db.commit()
    return CheckoutOut(payment_id=payment.id, iframe_url=checkout.iframe_url, amount=payment.amount,
                       currency=payment.currency)


@router.post("/updates/ack", status_code=204)
def ack_updates(body: UpdatesAckIn, customer: CurrentCustomer, db: DbSession):
    """Uygulama bildirimi gösterdi: aynı içerik WhatsApp/SMS ile ayrıca gönderilmez."""
    customer_alerts.confirm_push(db, customer.id, body.ids)
    db.commit()
