"""K-96: otel/villa partner paneli uçları (partners.getawaytransfers.com)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Header, Query
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import select

from app.api.auth import TokenOut, _tokens
from app.api.customer import _pending_minutes
from app.api.deps import ClientIp, CurrentPrincipal, DbSession, Now, PartnerManager, PartnerMember
from app.api.public import to_quote_input
from app.api.schemas import (
    BookingLegOut, CancelIn, CheckoutOut, FlightIn, MoneyStr, PassengerIn, PlaceIn, QuoteIn, RefundQuoteOut, _locale,
    validate_pickup_window,
)
from app.errors import Conflict, DomainError, Forbidden, Unauthorized
from app.localtime import LOCAL_TZ
from app.models import Booking, PartnerUser, VehicleType
from app.models.enums import BookingStatus, BookingType, Currency, UserKind, UserStatus
from app.models.partner import RECEPTION
from app.providers.payments import get_payment_provider
from app.providers.routing import get_routing
from app.services import auth, bookings, package_quotes, partners, payments, quotes

login_router = APIRouter(prefix="/auth", tags=["auth"])
router = APIRouter(prefix="/partner", tags=["partner"])


class PartnerLoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=200)


@login_router.post("/partner/login", response_model=TokenOut)
def login(body: PartnerLoginIn, db: DbSession, ip: ClientIp,
          user_agent: Annotated[str | None, Header()] = None):
    try:
        pair = partners.login(db, body.email, body.password, ip=ip, device_info=user_agent)
    except Unauthorized:
        db.commit()  # başarısız deneme sayacı ve denetim kaydı kalıcı olsun
        raise
    db.commit()
    return _tokens(pair)


class PasswordIn(BaseModel):
    current_password: str = Field(max_length=200)
    new_password: str = Field(min_length=12, max_length=200)


@router.post("/password", status_code=204)
def change_password(body: PasswordIn, principal: CurrentPrincipal, db: DbSession, ip: ClientIp):
    """Geçici parolayla giren kullanıcı da kullanabilir."""
    if principal.user.kind is not UserKind.PARTNER:
        raise Forbidden("otel hesabı gerekli")
    auth.change_staff_password(db, principal.user, body.current_password, body.new_password, ip)
    auth.revoke_other_sessions(db, principal.user.id, keep=principal.session_id)
    db.commit()


class MeOut(BaseModel):
    id: uuid.UUID
    partner_name: str
    partner_kind: str
    role: str
    full_name: str
    markup_rate: str


@router.get("/me", response_model=MeOut)
def me(member: PartnerMember):
    return MeOut(id=member.id, partner_name=member.partner.name, partner_kind=member.partner.kind, role=member.role,
                 full_name=member.full_name, markup_rate=f"{member.partner.markup_rate:.2f}")


# --- Fiyat ------------------------------------------------------------------------


class PartnerQuoteIn(BaseModel):
    pickup: PlaceIn
    dropoff: PlaceIn
    pickup_at: datetime
    return_pickup_at: datetime | None = None
    passenger_count: int = Field(ge=1, le=50)
    luggage_count: int = Field(default=0, ge=0, le=50)

    @field_validator("pickup_at", "return_pickup_at")
    @classmethod
    def _aware(cls, v: datetime | None) -> datetime | None:
        return validate_pickup_window(v)


class PartnerQuoteOut(BaseModel):
    vehicle_type_code: str
    vehicle_name: str
    capacity: int
    # Kapasiteye uymayan araçta fiyat yoktur.
    error: str | None = None
    cost: MoneyStr | None = None
    sale_price: MoneyStr | None = None
    earning: MoneyStr | None = None
    currency: Currency = Currency.EUR


def _priced(db, member: PartnerUser, body: PartnerQuoteIn, code: str, now) -> package_quotes.Package:
    req = to_quote_input(db, QuoteIn(**body.model_dump(include=set(PartnerQuoteIn.model_fields)),
                                     vehicle_type_code=code))
    return package_quotes.partner(db, quotes.build_quote(db, req, router=get_routing(), now=now), now)


@router.post("/quotes", response_model=list[PartnerQuoteOut])
def partner_quotes(body: PartnerQuoteIn, member: PartnerMember, db: DbSession, now: Now):
    quotes.check_user_rate_limit(member.user_id)
    out = []
    for vt in db.scalars(select(VehicleType).where(VehicleType.is_active.is_(True)).order_by(VehicleType.capacity)):
        row = PartnerQuoteOut(vehicle_type_code=vt.code, vehicle_name=vt.name, capacity=vt.capacity)
        try:
            cost = _priced(db, member, body, vt.code, now).amounts.total
        except DomainError as exc:
            if exc.code not in ("capacity_exceeded", "luggage_exceeded"):
                raise
            row.error = exc.code
        else:
            sale = partners.sale_price(cost, member.partner.markup_rate)
            row.cost, row.sale_price, row.earning = cost, sale, sale - cost
        out.append(row)
    return out


# --- Rezervasyon ------------------------------------------------------------------


class PartnerBookingIn(PartnerQuoteIn):
    vehicle_type_code: str = Field(max_length=30)
    expected_total: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    guest_name: str = Field(min_length=2, max_length=120)
    guest_phone: str = Field(min_length=6, max_length=20)
    passengers: list[PassengerIn] = Field(default_factory=list, max_length=50)
    note: str | None = Field(default=None, max_length=500)
    flights: list[FlightIn] = Field(default_factory=list, max_length=2)
    locale: str = Field(default="en", max_length=10)
    child_seat_count: int = Field(default=0, ge=0, le=4)
    # Otel, aydınlatma metnini misafire iletti (kimlik ve telefon bize aktarılıyor).
    guest_informed: bool

    @field_validator("locale")
    @classmethod
    def _norm_locale(cls, v: str) -> str:
        return _locale(v)


class PartnerBookingOut(BaseModel):
    booking_code: str
    status: BookingStatus
    created_at: datetime
    created_by: str | None
    payment_due_at: datetime | None
    guest_name: str
    guest_phone: str | None
    vehicle_name: str
    passenger_count: int
    luggage_count: int
    is_round_trip: bool
    note: str | None
    cost: MoneyStr
    sale_price: MoneyStr
    earning: MoneyStr
    refunded: MoneyStr
    currency: Currency
    cancellable: bool
    legs: list[BookingLegOut]

    @classmethod
    def of(cls, db, b: Booking) -> "PartnerBookingOut":
        due = None
        if b.status is BookingStatus.PENDING_PAYMENT:
            due = b.payment_due_at or bookings.pending_until(b, _pending_minutes(db))
        return cls(
            booking_code=b.booking_code, status=b.status, created_at=b.created_at,
            created_by=b.partner_user.full_name if b.partner_user else None, payment_due_at=due,
            guest_name=b.passenger_name, guest_phone=b.customer.user.phone, vehicle_name=b.vehicle_type.name,
            passenger_count=b.passenger_count, luggage_count=b.luggage_count, is_round_trip=b.is_round_trip, note=b.note,
            cost=b.total_amount, sale_price=b.partner_sale_amount, earning=b.partner_sale_amount - b.total_amount,
            refunded=partners.collected(db, b)[1], currency=b.currency, cancellable=b.status in bookings.CANCELLABLE,
            legs=[BookingLegOut.build(leg) for leg in b.legs])


@router.post("/bookings", response_model=PartnerBookingOut, status_code=201)
def create_booking(body: PartnerBookingIn, member: PartnerMember, db: DbSession, ip: ClientIp, now: Now):
    if not body.guest_informed:
        raise DomainError("aydınlatma metni misafire iletilmeli", code="consent_required")
    quotes.check_user_rate_limit(member.user_id)
    phone = partners.phone_or_error(body.guest_phone)
    package = _priced(db, member, body, body.vehicle_type_code, now)
    customer = partners.guest_for(db, phone, body.guest_name.strip(), body.locale)
    booking = bookings.create_booking(
        db, customer=customer, quote=package.quote, package=package, expected_total=body.expected_total,
        booking_type=BookingType.SCHEDULED, passenger_name=body.guest_name.strip(),
        passenger_count=body.passenger_count, passengers=[p.to_input() for p in body.passengers],
        luggage_count=body.luggage_count, note=body.note,
        flights=[bookings.FlightInput(f.leg_order, f.flight_no, f.scheduled_at) for f in body.flights],
        locale=body.locale, ip=ip, now=now, child_seat_count=body.child_seat_count,
        partner=partners.PartnerEntry(
            member, partners.sale_price(package.amounts.total, member.partner.markup_rate)),
    )
    db.commit()
    return PartnerBookingOut.of(db, booking)


@router.get("/bookings", response_model=list[PartnerBookingOut])
def list_bookings(member: PartnerMember, db: DbSession, status: BookingStatus | None = None,
                  limit: int = Query(default=50, ge=1, le=100), offset: int = Query(default=0, ge=0, le=10_000)):
    q = partners.visible_bookings(member)
    if status is not None:
        q = q.where(Booking.status == status)
    rows = db.scalars(q.order_by(Booking.created_at.desc(), Booking.id).limit(limit).offset(offset))
    return [PartnerBookingOut.of(db, b) for b in rows]


@router.get("/bookings/{code}", response_model=PartnerBookingOut)
def get_booking(code: str, member: PartnerMember, db: DbSession):
    return PartnerBookingOut.of(db, partners.booking_for(db, member, code))


@router.post("/bookings/{code}/payments", response_model=CheckoutOut)
def start_payment(code: str, member: PartnerMember, db: DbSession, ip: ClientIp):
    booking = partners.booking_for(db, member, code)
    payment, checkout = payments.start_payment(db, booking, booking.customer, get_payment_provider(), user_ip=ip)
    db.commit()
    return CheckoutOut(payment_id=payment.id, iframe_url=checkout.iframe_url, amount=payment.amount,
                       currency=payment.currency)


@router.get("/bookings/{code}/cancellation", response_model=RefundQuoteOut)
def cancellation_preview(code: str, member: PartnerMember, db: DbSession, now: Now):
    booking = partners.booking_for(db, member, code)
    return RefundQuoteOut(**bookings.refund_quote(db, booking, now).__dict__, currency=booking.currency)


@router.post("/bookings/{code}/cancel", response_model=PartnerBookingOut)
def cancel(code: str, body: CancelIn, member: PartnerMember, db: DbSession, ip: ClientIp, now: Now):
    booking = partners.booking_for(db, member, code)
    bookings.cancel_booking(db, booking, provider=get_payment_provider(), actor_id=member.user_id, reason=body.reason,
                            now=now, ip=ip, source=bookings.CUSTOMER_REQUEST)
    db.commit()
    return PartnerBookingOut.of(db, booking)


# --- Yönetici: döküm ve personel --------------------------------------------------


class StatementRow(BaseModel):
    booking_code: str
    status: BookingStatus
    paid_at: datetime
    pickup_at: datetime
    route: str
    guest_name: str
    created_by: str | None
    paid: MoneyStr  # iade düşülmüş
    sold: MoneyStr
    earning: MoneyStr
    currency: Currency


class StatementTotal(BaseModel):
    currency: Currency
    paid: MoneyStr
    sold: MoneyStr
    earning: MoneyStr


class StatementOut(BaseModel):
    month: str
    rows: list[StatementRow]
    totals: list[StatementTotal]


@router.get("/statement", response_model=StatementOut)
def statement(manager: PartnerManager, db: DbSession, now: Now,
              month: Annotated[str | None, Query(pattern=r"^20\d{2}-(0[1-9]|1[0-2])$")] = None):
    month = month or now.astimezone(LOCAL_TZ).strftime("%Y-%m")
    rows, totals = [], {}
    for b, paid_at in partners.paid_in(db, manager.partner_id, month):
        paid, refunded = partners.collected(db, b)
        net, sale = paid - refunded, partners.sold(b)
        rows.append(StatementRow(
            booking_code=b.booking_code, status=b.status, paid_at=paid_at, pickup_at=b.first_pickup_at,
            route=f"{b.legs[0].pickup_region.name} → {b.legs[0].dropoff_region.name}", guest_name=b.passenger_name,
            created_by=b.partner_user.full_name if b.partner_user else None, paid=net, sold=sale, earning=sale - net,
            currency=b.currency))
        t = totals.setdefault(b.currency, [Decimal("0.00"), Decimal("0.00")])
        t[0] += net
        t[1] += sale
    return StatementOut(month=month, rows=rows, totals=[
        StatementTotal(currency=c, paid=p, sold=s, earning=s - p) for c, (p, s) in totals.items()])


class PartnerUserOut(BaseModel):
    id: uuid.UUID
    full_name: str
    email: str
    role: str
    active: bool
    must_change_password: bool
    last_login_at: datetime | None

    @classmethod
    def of(cls, m: PartnerUser) -> "PartnerUserOut":
        return cls(id=m.id, full_name=m.full_name, email=m.user.email or "", role=m.role,
                   active=m.user.status is UserStatus.ACTIVE, must_change_password=m.user.must_change_password,
                   last_login_at=m.user.last_login_at)


class PartnerUserIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(min_length=12, max_length=200)
    role: Literal["manager", "reception"] = RECEPTION


class ActiveIn(BaseModel):
    active: bool


class NewPasswordIn(BaseModel):
    password: str = Field(min_length=12, max_length=200)


@router.get("/users", response_model=list[PartnerUserOut])
def list_users(manager: PartnerManager):
    return [PartnerUserOut.of(m) for m in manager.partner.users]


@router.post("/users", response_model=PartnerUserOut, status_code=201)
def add_user(body: PartnerUserIn, manager: PartnerManager, db: DbSession, ip: ClientIp):
    partners.check_add_limit(manager)
    try:
        member = partners.add_user(db, manager.partner, full_name=body.full_name, email=body.email,
                                   password=body.password, role=body.role, actor_id=manager.user_id, ip=ip)
    except Conflict as exc:
        # Otel, adresin başka bir otelin ya da personelin hesabı olduğunu öğrenmez.
        raise Conflict("bu e-posta kullanılamıyor; başka bir adres yazın ya da bize ulaşın",
                       code="email_unavailable") from exc
    db.commit()
    return PartnerUserOut.of(member)


@router.patch("/users/{member_id}", response_model=PartnerUserOut)
def update_user(member_id: uuid.UUID, body: ActiveIn, manager: PartnerManager, db: DbSession, ip: ClientIp):
    member = partners.member_of(db, manager.partner_id, member_id)
    partners.set_active(db, member, body.active, actor_id=manager.user_id, ip=ip)
    db.commit()
    return PartnerUserOut.of(member)


@router.post("/users/{member_id}/password", status_code=204)
def reset_password(member_id: uuid.UUID, body: NewPasswordIn, manager: PartnerManager, db: DbSession, ip: ClientIp):
    member = partners.member_of(db, manager.partner_id, member_id)
    if member.id == manager.id:
        raise DomainError("kendi parolanızı Hesap sayfasından değiştirin", code="use_own_password_change")
    partners.reset_password(db, member, body.password, actor_id=manager.user_id, ip=ip)
    db.commit()
