"""Ödeme, iade, finans. Kart verisi tutulmaz, yalnızca sağlayıcı referansları (K-17)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import JSON, CheckConstraint, ForeignKey, Index, SmallInteger, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, Money, created_at, str_enum, uuid_pk
from app.models.enums import (
    Currency,
    InvoiceStatus,
    LedgerStatus,
    ManualPaymentMethod,
    PaymentProviderCode,
    PaymentStatus,
    PayoutStatus,
    ReceivableStatus,
    RefundStatus,
)


class Payment(Base):
    __tablename__ = "payments"

    id: Mapped[uuid.UUID] = uuid_pk()
    booking_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("bookings.id"), index=True)
    provider: Mapped[PaymentProviderCode] = mapped_column(str_enum(PaymentProviderCode))
    # Sağlayıcıya gönderilen sipariş numarası (PayTR merchant_oid).
    merchant_oid: Mapped[str] = mapped_column(String(64), unique=True)
    provider_ref: Mapped[str | None] = mapped_column(String(100))
    amount: Mapped[Decimal] = mapped_column(Money)
    currency: Mapped[Currency] = mapped_column(str_enum(Currency))
    status: Mapped[PaymentStatus] = mapped_column(
        str_enum(PaymentStatus), default=PaymentStatus.PENDING
    )
    failure_reason: Mapped[str | None] = mapped_column(String(255))
    # Sağlayıcı ödeme sayfası adresi: açık ödeme süresi içinde yeniden kullanılır (çift ödeme önlemi, K-46).
    checkout_url: Mapped[str | None] = mapped_column(String(1000))
    paid_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = created_at()
    # Elle tahsilat (K-54): yöntem, kaydeden personel ve not. Dekont veya POS referansı provider_ref'te.
    manual_method: Mapped[ManualPaymentMethod | None] = mapped_column(str_enum(ManualPaymentMethod, 16))
    recorded_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    note: Mapped[str | None] = mapped_column(String(500))
    # K-62: "booking" rezervasyon tahsilatı, "tip" yolculuk sonrası bahşiş (iade/iptal hesabına girmez).
    # K-103: "charge" ek ödeme (BookingCharge). K-95: "cash" Standart pakette şoförün aldığı nakit (kart iadesine girmez).
    purpose: Mapped[str] = mapped_column(String(10), default="booking", server_default="booking")

    refunds: Mapped[list[Refund]] = relationship(back_populates="payment", lazy="selectin")

    @property
    def refunded_amount(self) -> Decimal:
        return sum(
            (r.amount for r in self.refunds if r.status is not RefundStatus.FAILED),
            Decimal("0"),
        )


class PaymentWebhook(Base):
    __tablename__ = "payment_webhooks"

    id: Mapped[uuid.UUID] = uuid_pk()
    provider: Mapped[PaymentProviderCode] = mapped_column(str_enum(PaymentProviderCode))
    event_type: Mapped[str] = mapped_column(String(50))
    merchant_oid: Mapped[str | None] = mapped_column(String(64), index=True)
    raw_payload: Mapped[dict] = mapped_column(JSON)  # maskelenmiş
    signature_valid: Mapped[bool]
    received_at: Mapped[datetime] = created_at()
    processed_at: Mapped[datetime | None]


class Refund(Base):
    __tablename__ = "refunds"

    id: Mapped[uuid.UUID] = uuid_pk()
    payment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("payments.id"), index=True)
    amount: Mapped[Decimal] = mapped_column(Money)
    reason: Mapped[str] = mapped_column(String(255))
    policy_id: Mapped[int | None] = mapped_column(ForeignKey("cancellation_policies.id"))
    refund_percent: Mapped[int]
    status: Mapped[RefundStatus] = mapped_column(
        str_enum(RefundStatus), default=RefundStatus.PENDING
    )
    provider_ref: Mapped[str | None] = mapped_column(String(100))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = created_at()

    payment: Mapped[Payment] = relationship(back_populates="refunds")


class DriverLedger(Base):
    """Sürücü hakedişi. Sürücüye TL ödenir (odeme.md)."""

    __tablename__ = "driver_ledger"
    # K-62: bacak başına bir yolculuk hakedişi ve bir bahşiş kaydı.
    __table_args__ = (UniqueConstraint("booking_leg_id", "kind", name="uq_driver_ledger_leg_kind"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    driver_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("drivers.id"), index=True)
    booking_leg_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("booking_legs.id"))
    gross_amount: Mapped[Decimal] = mapped_column(Money)
    commission_amount: Mapped[Decimal] = mapped_column(Money)
    net_amount: Mapped[Decimal] = mapped_column(Money)
    currency: Mapped[Currency] = mapped_column(str_enum(Currency))
    net_amount_try: Mapped[Decimal | None] = mapped_column(Money)
    status: Mapped[LedgerStatus] = mapped_column(
        str_enum(LedgerStatus), default=LedgerStatus.PENDING
    )
    payout_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("driver_payouts.id"))
    kind: Mapped[str] = mapped_column(String(10), default="trip", server_default="trip")
    created_at: Mapped[datetime] = created_at()


class Coupon(Base):
    """K-98: müşteriye bağlı, tek kullanımlık indirim kodu. `return` tek yön transfere dönüş kuponu, `apology` bizim
    kaynaklı iptalde özür kuponu. `used_booking_id` rezervasyon açılınca dolar (services/coupons.py)."""

    __tablename__ = "coupons"
    __table_args__ = (
        CheckConstraint("kind IN ('return', 'apology')", name="kind_values"),
        CheckConstraint("percent BETWEEN 1 AND 50", name="percent_range"),
        Index("uq_coupons_one_return", "source_booking_id", unique=True, postgresql_where=text("kind = 'return'")),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    code: Mapped[str] = mapped_column(String(12), unique=True)
    kind: Mapped[str] = mapped_column(String(10))
    percent: Mapped[int] = mapped_column(SmallInteger)
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"), index=True)
    source_booking_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("bookings.id", ondelete="CASCADE"),
                                                                index=True)
    valid_until: Mapped[datetime]
    used_booking_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("bookings.id", ondelete="SET NULL"),
                                                              index=True)
    used_at: Mapped[datetime | None]
    voided_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = created_at()


class DriverReceivable(Base):
    """Sürücüden alınacak: nakit tahsil edilen işte şirket payı (tahsil edilen - sürücü hakedişi).

    Hakedişten düşülmez; sürücü şirkete öder, finans dekont numarasıyla kapatır (2026-11-29 kullanıcı kararı).
    """

    __tablename__ = "driver_receivables"
    __table_args__ = (UniqueConstraint("booking_leg_id", name="uq_driver_receivable_leg"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    driver_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("drivers.id"), index=True)
    booking_leg_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("booking_legs.id"))
    collected_amount: Mapped[Decimal] = mapped_column(Money)
    amount: Mapped[Decimal] = mapped_column(Money)
    currency: Mapped[Currency] = mapped_column(str_enum(Currency))
    status: Mapped[ReceivableStatus] = mapped_column(str_enum(ReceivableStatus), default=ReceivableStatus.OPEN)
    reference: Mapped[str | None] = mapped_column(String(100))
    closed_at: Mapped[datetime | None]
    closed_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = created_at()


class DriverPayout(Base):
    __tablename__ = "driver_payouts"

    id: Mapped[uuid.UUID] = uuid_pk()
    driver_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("drivers.id"), index=True)
    total_try: Mapped[Decimal] = mapped_column(Money)
    provider_ref: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[PayoutStatus] = mapped_column(
        str_enum(PayoutStatus), default=PayoutStatus.PENDING
    )
    paid_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = created_at()


class Invoice(Base):
    __tablename__ = "invoices"

    id: Mapped[uuid.UUID] = uuid_pk()
    booking_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("bookings.id"), index=True)
    type: Mapped[str] = mapped_column(String(20), default="e-arsiv")
    gib_ref: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[InvoiceStatus] = mapped_column(
        str_enum(InvoiceStatus), default=InvoiceStatus.PENDING
    )
    issued_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = created_at()
    # K-103: ek ödemenin faturası (boşsa rezervasyonun kendi faturası).
    charge_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("booking_charges.id"))


class BookingChargeShare(Base):
    """Birden çok yolculuğu kapsayan farkın (araç tipi değişikliği) yolculuk payı: iade ve şoför payı buna göredir."""

    __tablename__ = "booking_charge_shares"

    charge_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("booking_charges.id", ondelete="CASCADE"), primary_key=True)
    booking_leg_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("booking_legs.id", ondelete="CASCADE"),
                                                      primary_key=True, index=True)
    amount: Mapped[Decimal] = mapped_column(Money)
    ledger_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("driver_ledger.id"))


class BookingCharge(Base):
    """K-103: rezervasyona sonradan eklenen ödeme (günlük kiralamada paket aşımı, değişikliğin fiyat farkı)."""

    __tablename__ = "booking_charges"
    __table_args__ = (
        CheckConstraint("kind IN ('daily_overage', 'change_difference')", name="kind_values"),
        CheckConstraint("status IN ('onay_bekliyor', 'odeme_bekliyor', 'odendi', 'iptal', 'iade')",
                        name="status_values"),
        CheckConstraint("amount > 0", name="positive_amount"),
        Index("uq_booking_charges_one_overage", "booking_leg_id", unique=True,
              postgresql_where=text("kind = 'daily_overage'")),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    booking_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("bookings.id", ondelete="CASCADE"), index=True)
    booking_leg_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("booking_legs.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(16))
    amount: Mapped[Decimal] = mapped_column(Money)
    currency: Mapped[Currency] = mapped_column(str_enum(Currency))
    # Aşımın dökümü (yalnızca günlük kiralama).
    extra_hours: Mapped[int | None]
    extra_km: Mapped[int | None]
    note: Mapped[str | None] = mapped_column(String(500))
    # Son açılan ödeme; ödendiyse tahsilatın kendisi.
    payment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("payments.id"), index=True)
    ledger_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("driver_ledger.id"))
    approved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None]
    paid_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = created_at()

    # Boşsa ek ödemenin tamamı `booking_leg_id` yolculuğunundur.
    shares: Mapped[list[BookingChargeShare]] = relationship(cascade="all, delete-orphan")
