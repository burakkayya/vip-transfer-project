"""K-96: otel/villa partnerleri ve kullanıcıları."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, ForeignKey, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, created_at, uuid_pk
from app.models.identity import User
from app.security.crypto import EncryptedString

MANAGER, RECEPTION = "manager", "reception"
ACTIVE, DISABLED = "aktif", "pasif"


class Partner(Base):
    """Misafirine kendi fiyatıyla transfer satan otel ya da villa. Bize kart fiyatını öder; payını misafirden alır."""

    __tablename__ = "partners"
    __table_args__ = (
        CheckConstraint("kind IN ('otel', 'villa')", name="kind_values"),
        CheckConstraint("status IN ('aktif', 'pasif')", name="status_values"),
        CheckConstraint("markup_rate >= 0 AND markup_rate <= 1", name="markup_range"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(10), default=ACTIVE, server_default=ACTIVE)
    # Misafir fiyatı = bize ödenen x (1 + oran). Rezervasyonda dondurulur.
    markup_rate: Mapped[Decimal] = mapped_column(Numeric(4, 3), default=Decimal("0.10"), server_default="0.10")
    contact_phone: Mapped[str] = mapped_column(EncryptedString)
    contact_email: Mapped[str] = mapped_column(EncryptedString)
    billing_title: Mapped[str | None] = mapped_column(String(200))
    tax_office: Mapped[str | None] = mapped_column(String(100))
    # Şahıs işletmesinde T.C. kimlik numarasıdır.
    tax_number: Mapped[str | None] = mapped_column(EncryptedString)
    billing_address: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = created_at()

    users: Mapped[list[PartnerUser]] = relationship(back_populates="partner", order_by="PartnerUser.created_at")


class PartnerUser(Base):
    __tablename__ = "partner_users"
    __table_args__ = (CheckConstraint("role IN ('manager', 'reception')", name="role_values"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    partner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("partners.id"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), unique=True)
    role: Mapped[str] = mapped_column(String(12))
    full_name: Mapped[str] = mapped_column(EncryptedString)
    created_at: Mapped[datetime] = created_at()

    partner: Mapped[Partner] = relationship(back_populates="users", lazy="joined")
    user: Mapped[User] = relationship(lazy="joined")
