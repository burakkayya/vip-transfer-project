"""K-92 müşteri ve sürücü iletişim kanalları: uygulaması olmayan müşteriye WhatsApp/SMS bildirimi ve maskeli arama."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import ForeignKey, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, created_at, uuid_pk
from app.security.crypto import EncryptedString


class OutboundMessage(Base):
    """Uygulama bildirimi alamayan müşteriye giden WhatsApp ya da SMS iletisi ve teslim durumu.

    WhatsApp teslim edilemezse (Netgsm bildirimi "failed") ya da süresinde teslim bilgisi gelmezse aynı içerik bir kez
    SMS ile gider (`sms_text` şifreli saklanır, 30 gün sonra satır silinir; retention.py).
    """

    __tablename__ = "outbound_messages"
    __table_args__ = (Index("ix_outbound_messages_pending", "channel", "status", "created_at"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"), index=True)
    booking_leg_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("booking_legs.id", ondelete="SET NULL"))
    code: Mapped[str] = mapped_column(String(50))
    channel: Mapped[str] = mapped_column(String(10))  # whatsapp | sms
    template: Mapped[str | None] = mapped_column(String(80))
    # Sağlayıcının ileti kimliği (Netgsm yanıtındaki data.id); teslim bildirimi bununla eşlenir.
    provider_message_id: Mapped[str | None] = mapped_column(String(120), index=True)
    # K-102: uygulaması olan müşteriye giden push (trip_updates.id). Uygulama onaylarsa satır silinir, onaylamazsa
    # içerik WhatsApp/SMS ile gider. Yabancı anahtar yok: satırlar ayrı temizlenir.
    trip_update_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    # Numaranın kör dizini: bildirimde kimlik eşleşmezse alıcı numarasıyla son iletiye bağlanır. Numara açık yazılmaz.
    phone_index: Mapped[str] = mapped_column(String(64), index=True)
    # push_wait (push onayı bekleniyor) | queued (commit sonrası gönderilecek) | sending | sent | delivered | read | failed
    status: Mapped[str] = mapped_column(String(12))
    error: Mapped[str | None] = mapped_column(String(255))
    sms_text: Mapped[str | None] = mapped_column(EncryptedString)
    # WhatsApp şablon dili ve değişkenleri (JSON, şifreli; sürücü adı ve plaka içerir).
    payload: Mapped[str | None] = mapped_column(EncryptedString)
    sms_fallback_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class CallSession(Base):
    """Maskeli arama isteği (Netgsm Netsantral çağrı bağlama). İki tarafın numarası saklanmaz; kim, hangi iş için,
    ne zaman aradı ve sağlayıcı sonucu tutulur (kötüye kullanım ve şikâyet incelemesi; 180 gün, retention.py)."""

    __tablename__ = "call_sessions"
    __table_args__ = (Index("ix_call_sessions_leg_initiator", "booking_leg_id", "initiator", "created_at"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    booking_leg_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("booking_legs.id", ondelete="CASCADE"))
    initiator: Mapped[str] = mapped_column(String(10))  # customer | driver
    initiator_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(12))  # started | failed
    provider_ref: Mapped[str | None] = mapped_column(String(120))
    error: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = created_at()
