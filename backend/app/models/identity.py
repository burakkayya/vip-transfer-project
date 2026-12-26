"""Kimlik ve yetki: users, roles, user_roles, sessions, otp_challenges."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, Column, ForeignKey, Index, SmallInteger, String, Table, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, created_at, str_enum, uuid_pk
from app.models.enums import OtpPurpose, RoleCode, UserKind, UserStatus
from app.security.crypto import BlindIndex, EncryptedString

user_roles = Table(
    "user_roles",
    Base.metadata,
    Column("user_id", ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("role_id", ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True),
)


class User(Base):
    """Giriş yapan her kişi. Müşteri ve sürücü telefonla (OTP), personel e-posta+parola+2FA ile girer."""

    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("kind", "phone_hash", name="uq_users_kind_phone_hash"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    kind: Mapped[UserKind] = mapped_column(str_enum(UserKind))
    email: Mapped[str | None] = mapped_column(EncryptedString)
    email_hash: Mapped[str | None] = mapped_column(BlindIndex, unique=True)
    phone: Mapped[str | None] = mapped_column(EncryptedString)
    phone_hash: Mapped[str | None] = mapped_column(BlindIndex, index=True)
    password_hash: Mapped[str | None] = mapped_column(String(255))
    two_factor_secret: Mapped[str | None] = mapped_column(EncryptedString)
    two_factor_enabled: Mapped[bool] = mapped_column(default=False)
    status: Mapped[UserStatus] = mapped_column(
        str_enum(UserStatus), default=UserStatus.ACTIVE
    )
    last_login_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = created_at()
    # AUTH-01 / AUTH-07: personel girişi kaba kuvvet koruması.
    failed_login_count: Mapped[int] = mapped_column(SmallInteger, default=0, server_default="0")
    failed_login_started_at: Mapped[datetime | None]
    locked_until: Mapped[datetime | None]
    # Yalnızca son verilen MFA ara jetonu geçerlidir (jti); başarı ya da deneme hakkı bitince boşalır.
    mfa_jti: Mapped[uuid.UUID | None]
    mfa_attempts: Mapped[int] = mapped_column(SmallInteger, default=0, server_default="0")
    # Son kabul edilen TOTP zaman adımı; aynı ya da eski adımın kodu tekrar kabul edilmez.
    totp_last_step: Mapped[int | None] = mapped_column(BigInteger)
    # SEC-WEB-1: admin panelinden açılan personel geçici parolayla girer; parolasını değiştirene kadar
    # personel uçları 403 password_change_required döner.
    must_change_password: Mapped[bool] = mapped_column(default=False, server_default="false")
    # Geçici parolanın son geçerlilik anı (K-106); kendi parolasını belirleyince boşalır.
    temp_password_expires_at: Mapped[datetime | None]

    roles: Mapped[list[Role]] = relationship(secondary=user_roles, lazy="selectin")

    @property
    def role_codes(self) -> set[str]:
        return {r.code.value for r in self.roles}


class Role(Base):
    __tablename__ = "roles"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[RoleCode] = mapped_column(str_enum(RoleCode), unique=True)
    name: Mapped[str] = mapped_column(String(100))


class AuthSession(Base):
    __tablename__ = "sessions"

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    refresh_token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    # AUTH-08: bir önceki (döndürülmüş) jetonun özeti ve dönüş zamanı; eski jeton tekrar gelirse
    # oturum ailesi iptal edilir.
    previous_refresh_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    rotated_at: Mapped[datetime | None]
    device_info: Mapped[str | None] = mapped_column(String(255))
    ip: Mapped[str | None] = mapped_column(String(45))
    expires_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = created_at()

    user: Mapped[User] = relationship(lazy="joined")


class OtpChallenge(Base):
    """SMS ile gönderilen tek kullanımlık kod. Kodun kendisi değil, HMAC özeti saklanır."""

    __tablename__ = "otp_challenges"
    # AUTH-04: IP başına ve küresel saatlik sayım için.
    __table_args__ = (
        Index("ix_otp_challenges_ip_created_at", "ip", "created_at"),
        Index("ix_otp_challenges_created_at", "created_at"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    phone_hash: Mapped[str] = mapped_column(BlindIndex, index=True)
    purpose: Mapped[OtpPurpose] = mapped_column(str_enum(OtpPurpose))
    code_hash: Mapped[str] = mapped_column(String(64))
    attempts: Mapped[int] = mapped_column(default=0)
    expires_at: Mapped[datetime]
    consumed_at: Mapped[datetime | None]
    ip: Mapped[str | None] = mapped_column(String(45))
    created_at: Mapped[datetime] = created_at()
