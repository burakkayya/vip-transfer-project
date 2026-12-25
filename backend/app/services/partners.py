"""K-96: otel/villa partner paneli.

Otel, sistemde Plus paketinin fiyatını kendi kartıyla öder ve misafire bunun üzerine payını koyduğu fiyatı söyler;
misafirin parası platformdan geçmez. Misafir (yolcu) rezervasyonu görür ama tutar görmez, iptal edemez.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import ROUND_CEILING, Decimal

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.errors import Conflict, DomainError, NotFound, TooManyRequests, Unauthorized
from app.localtime import LOCAL_TZ
from app.models import Booking, Customer, Partner, PartnerUser, Payment, User
from app.models.enums import BookingStatus, LegStatus, PaymentStatus, UserKind, UserStatus
from app.models.partner import ACTIVE, DISABLED, MANAGER
from app.security.crypto import blind_index, normalize_email, normalize_phone
from app.security.passwords import hash_password
from app.services import audit, auth, bookings, quotes

COLLECTED = (PaymentStatus.PAID, PaymentStatus.PARTIALLY_REFUNDED, PaymentStatus.REFUNDED)
ZERO = Decimal("0.00")
MAX_ADDS_PER_MINUTE = 10


@dataclass(frozen=True)
class PartnerEntry:
    """Rezervasyonu açan otel kullanıcısı ve o andaki fiyatı."""

    member: PartnerUser
    sale_amount: Decimal


def sale_price(cost: Decimal, rate: Decimal) -> Decimal:
    """Misafir fiyatı: tam sayıya yukarı yuvarlanır (nakit tahsil edilir)."""
    return (cost * (1 + rate)).to_integral_value(rounding=ROUND_CEILING).quantize(Decimal("0.01"))


# --- Hesaplar ---------------------------------------------------------------------


def phone_or_error(value: str) -> str:
    try:
        return normalize_phone(value)
    except ValueError as exc:
        raise DomainError(str(exc), code="invalid_phone") from exc


def add_user(db: Session, partner: Partner, *, full_name: str, email: str, password: str, role: str,
             actor_id: uuid.UUID, ip: str | None) -> PartnerUser:
    email = normalize_email(email)
    if db.scalar(select(exists().where(User.email_hash == blind_index(email)))):
        raise Conflict("bu e-posta ile kullanıcı var", code="email_taken")
    user = User(kind=UserKind.PARTNER, email=email, email_hash=blind_index(email), password_hash=hash_password(password),
                must_change_password=True)
    db.add(user)
    db.flush()
    member = PartnerUser(partner=partner, user=user, role=role, full_name=full_name.strip())
    db.add(member)
    db.flush()
    audit.record(db, actor_id=actor_id, action="partner_user.create", entity_type="partner", entity_id=partner.id,
                 changes={"user_id": user.id, "role": role}, ip=ip)
    return member


def check_add_limit(manager: PartnerUser) -> None:
    """Hesap açma ucu, kayıtlı adresleri yoklamak için kullanılamasın."""
    if quotes._bump(f"partner_users:{manager.id}:{quotes._minute()}") > MAX_ADDS_PER_MINUTE:
        raise TooManyRequests("çok fazla deneme, lütfen biraz bekleyin")


def member_of(db: Session, partner_id: uuid.UUID, member_id: uuid.UUID) -> PartnerUser:
    member = db.get(PartnerUser, member_id)
    if member is None or member.partner_id != partner_id:
        raise NotFound("kullanıcı bulunamadı")
    return member


def set_active(db: Session, member: PartnerUser, active: bool, *, actor_id: uuid.UUID, ip: str | None) -> None:
    if not active and member.role == MANAGER:
        others = [m for m in member.partner.users if m.id != member.id and m.role == MANAGER
                  and m.user.status is UserStatus.ACTIVE]
        if not others:
            raise Conflict("otelin en az bir etkin yöneticisi olmalı", code="last_manager")
    member.user.status = UserStatus.ACTIVE if active else UserStatus.DISABLED
    if not active:
        auth.revoke_all_sessions(db, member.user_id)
    audit.record(db, actor_id=actor_id, action="partner_user.update", entity_type="partner", entity_id=member.partner_id,
                 changes={"user_id": member.user_id, "active": active}, ip=ip)


def reset_password(db: Session, member: PartnerUser, password: str, *, actor_id: uuid.UUID, ip: str | None) -> None:
    """Yeni geçici parola; açık oturumlar kapanır, ilk girişte kendi parolasını belirler."""
    user = member.user
    user.password_hash = hash_password(password)
    user.must_change_password = True
    user.failed_login_count, user.failed_login_started_at, user.locked_until = 0, None, None
    auth.revoke_all_sessions(db, user.id)
    audit.record(db, actor_id=actor_id, action="partner_user.reset_password", entity_type="partner",
                 entity_id=member.partner_id, changes={"user_id": user.id}, ip=ip)


def set_status(db: Session, partner: Partner, status: str) -> None:
    partner.status = status
    if status == DISABLED:
        for member in partner.users:
            auth.revoke_all_sessions(db, member.user_id)


def login(db: Session, email: str, password: str, *, ip: str | None, device_info: str | None) -> auth.TokenPair:
    """E-posta ve parola (2FA yok, kullanıcı kararı); kaba kuvvet kilidi personel girişiyle aynıdır (K-64)."""
    user = auth.password_step(db, UserKind.PARTNER, email, password, ip)
    member = db.scalar(select(PartnerUser).where(PartnerUser.user_id == user.id))
    if member is None or member.partner.status != ACTIVE:
        audit.record(db, actor_id=user.id, action="partner.login_blocked", entity_type="user", entity_id=user.id,
                     changes={"reason": "partner_disabled"}, ip=ip)
        raise Unauthorized(auth.LOGIN_FAILED)
    user.failed_login_count, user.failed_login_started_at = 0, None
    auth.clear_ip_failures(user.id, ip)
    pair = auth.issue_session(db, user, device_info=device_info, ip=ip)
    audit.record(db, actor_id=user.id, action="partner.login", entity_type="user", entity_id=user.id, ip=ip)
    return pair


# --- Misafir ----------------------------------------------------------------------


def guest_for(db: Session, phone: str, name: str, locale: str) -> Customer:
    """Misafirin hesabı: telefonla bulunur, yoksa doğrulanmamış olarak açılır. Var olan hesap değiştirilmez."""
    customer = db.scalar(select(Customer).join(User, User.id == Customer.user_id)
                         .where(User.kind == UserKind.CUSTOMER, User.phone_hash == blind_index(phone)))
    if customer is not None and customer.deleted_at is None:
        return customer
    return auth.create_customer_by_staff(db, phone, full_name=name, email=None, country_code=None, locale=locale)


def guest_visible():
    """Misafir, otelin ödemediği rezervasyonu görmez (SQL koşulu)."""
    paid = exists().where(Payment.booking_id == Booking.id, Payment.purpose == "booking", Payment.status.in_(COLLECTED))
    return Booking.partner_id.is_(None) | ((Booking.status != BookingStatus.PENDING_PAYMENT) & paid)


# --- Rezervasyonlar ve döküm ------------------------------------------------------


def visible_bookings(member: PartnerUser):
    q = select(Booking).where(Booking.partner_id == member.partner_id)
    return q if member.role == MANAGER else q.where(Booking.partner_user_id == member.id)


def booking_for(db: Session, member: PartnerUser, code: str) -> Booking:
    booking = db.scalar(visible_bookings(member).where(Booking.booking_code == code.upper()))
    if booking is None:
        raise NotFound("rezervasyon bulunamadı")
    return booking


def collected(db: Session, booking: Booking) -> tuple[Decimal, Decimal]:
    """Otelin kartından çekilen ve iade edilen tutar."""
    paid = refunded = ZERO
    for p in db.scalars(select(Payment).where(Payment.booking_id == booking.id, Payment.purpose == "booking",
                                              Payment.status.in_(COLLECTED))):
        paid += p.amount
        refunded += p.amount - bookings.refundable_amount(db, p)
    return paid, refunded


def sold(booking: Booking) -> Decimal:
    """Otelin misafire sattığı tutar. İptalde sıfır; yalnız bir yön iptalse kalan yönün payı."""
    if booking.status is BookingStatus.CANCELLED:
        return ZERO
    total = sum((leg.leg_price for leg in booking.legs), ZERO)
    kept = sum((leg.leg_price for leg in booking.legs if leg.status is not LegStatus.CANCELLED), ZERO)
    if not total or kept == total:
        return booking.partner_sale_amount
    return (booking.partner_sale_amount * kept / total).quantize(Decimal("0.01"))


def month_range(month: str) -> tuple[datetime, datetime]:
    year, number = (int(x) for x in month.split("-"))
    start = datetime(year, number, 1, tzinfo=LOCAL_TZ)
    end = (start + timedelta(days=32)).replace(day=1)
    return start, end


def paid_in(db: Session, partner_id: uuid.UUID, month: str) -> list[tuple[Booking, datetime]]:
    start, end = month_range(month)
    return [(b, at) for b, at in db.execute(
        select(Booking, Payment.paid_at).join(Payment, Payment.booking_id == Booking.id)
        .where(Booking.partner_id == partner_id, Payment.purpose == "booking", Payment.status.in_(COLLECTED),
               Payment.paid_at >= start, Payment.paid_at < end).order_by(Payment.paid_at)).unique()]


