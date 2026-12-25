"""Rezervasyon ve eşleştirme."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    JSON,
    CheckConstraint,
    ForeignKey,
    Index,
    Numeric,
    SmallInteger,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, Money, Rate, created_at, str_enum, uuid_pk
from app.models.customer import Customer
from app.models.enums import (
    BookingChannel,
    BookingSource,
    BookingStatus,
    BookingType,
    Currency,
    DailyPackage,
    FlightDirection,
    LegStatus,
    OfferStatus,
    ServiceType,
    TripEventType,
)
from app.models.fleet import Driver, Vehicle, VehicleType
from app.models.partner import Partner, PartnerUser
from app.models.pricing import DailyRate, ExchangeRate, Region
from app.security.crypto import EncryptedString

if TYPE_CHECKING:
    from app.models.finance import BookingCharge, Coupon


class Booking(Base):
    """Fiyat, kur, komisyon oranı ve iptal politikası rezervasyon anında dondurulur."""

    __tablename__ = "bookings"
    __table_args__ = (
        CheckConstraint("passenger_count > 0", name="positive_passengers"),
        CheckConstraint("luggage_count >= 0", name="non_negative_luggage"),
        CheckConstraint("payment_plan IN ('full', 'standard', 'plus')", name="payment_plan_values"),
        CheckConstraint("cancel_source IS NULL OR cancel_source IN ('customer', 'company')",
                        name="cancel_source_values"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    booking_code: Mapped[str] = mapped_column(String(12), unique=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("customers.id"), index=True)
    booking_type: Mapped[BookingType] = mapped_column(str_enum(BookingType))
    # K-29: transfer ya da şoförlü günlük kiralama. Günlük kiralamada her gün bir bacaktır (alış = bırakış =
    # başlangıç noktası, süre paket saatidir); fiyat dondurulmuş günlük fiyat sürümünden gelir.
    service_type: Mapped[ServiceType] = mapped_column(
        str_enum(ServiceType, 10), default=ServiceType.TRANSFER, server_default=ServiceType.TRANSFER.value
    )
    daily_rate_id: Mapped[int | None] = mapped_column(ForeignKey("daily_rates.id"))
    daily_package: Mapped[DailyPackage | None] = mapped_column(str_enum(DailyPackage, 6))
    status: Mapped[BookingStatus] = mapped_column(
        str_enum(BookingStatus), default=BookingStatus.PENDING_PAYMENT, index=True
    )
    vehicle_type_id: Mapped[int] = mapped_column(ForeignKey("vehicle_types.id"))
    passenger_count: Mapped[int]
    luggage_count: Mapped[int] = mapped_column(default=0)
    is_round_trip: Mapped[bool] = mapped_column(default=False)
    passenger_name: Mapped[str] = mapped_column(EncryptedString)
    note: Mapped[str | None] = mapped_column(EncryptedString)
    locale: Mapped[str] = mapped_column(String(5), default="tr")
    # K-62 ekstralar: çocuk koltuğu sayısı, yolda market molası.
    child_seat_count: Mapped[int] = mapped_column(SmallInteger, default=0, server_default="0")
    market_stop: Mapped[bool] = mapped_column(default=False, server_default="false")
    # K-62 girişsiz takip bağlantısı; müşteri paylaşınca oluşur, kaldırınca silinir.
    share_token: Mapped[str | None] = mapped_column(String(64), unique=True)

    # Dondurulmuş fiyatlandırma girdileri
    pricing_rule_id: Mapped[int] = mapped_column(ForeignKey("pricing_rules.id"))
    round_trip_discount_id: Mapped[int | None] = mapped_column(
        ForeignKey("round_trip_discounts.id")
    )
    cancellation_policy_id: Mapped[int] = mapped_column(
        ForeignKey("cancellation_policies.id")
    )
    commission_rule_id: Mapped[int] = mapped_column(ForeignKey("commission_rules.id"))
    commission_rate: Mapped[Decimal] = mapped_column(Rate)
    exchange_rate_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("exchange_rates.id")
    )

    # Tutarlar: quoted_price yolculuk ücreti, guarantee_fee garanti, total_amount tahsil edilen.
    price_eur: Mapped[Decimal] = mapped_column(Money)
    quoted_price: Mapped[Decimal] = mapped_column(Money)
    guarantee_fee: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))
    total_amount: Mapped[Decimal] = mapped_column(Money)
    currency: Mapped[Currency] = mapped_column(str_enum(Currency))
    quoted_at: Mapped[datetime]

    cancelled_at: Mapped[datetime | None]
    cancel_reason: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = created_at()

    # K-54 admin girişi: kaynak, kanal, oluşturan personel; ödeme son anı (boşsa pending_payment_minutes);
    # fiyat elle değiştirildiyse sistemin hesapladığı tutar ve gerekçe.
    source: Mapped[BookingSource] = mapped_column(
        str_enum(BookingSource, 16), default=BookingSource.CUSTOMER, server_default=BookingSource.CUSTOMER.value,
        index=True,
    )
    channel: Mapped[BookingChannel | None] = mapped_column(str_enum(BookingChannel, 16))
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    payment_due_at: Mapped[datetime | None]
    system_total_amount: Mapped[Decimal | None] = mapped_column(Money)
    price_override_reason: Mapped[str | None] = mapped_column(String(500))
    # Manuel rezervasyon: yolcu yolculukta sürücüye nakit öder; şirket payını sürücü sonra şirkete öder
    # (driver_receivables, 2026-11-29 kullanıcı kararı). Yalnızca tek yön transfer.
    cash_by_driver: Mapped[bool] = mapped_column(default=False, server_default="false")

    # K-95, K-104 ödeme paketi: "standard" (kapora kartla, kalan şoföre EUR nakit), "plus" (tamamı kartla, esnek iptal)
    # ya da "full" (paketler kapalıyken ve personel girişinde). total_amount = card_amount + cash_amount;
    # card_amount boşsa tamamı kartladır. plan_fee Plus farkı, discount_amount kupon indirimi (şirket payından).
    payment_plan: Mapped[str] = mapped_column(String(10), default="full", server_default="full")
    plan_fee: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"), server_default="0")
    discount_amount: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"), server_default="0")
    card_amount: Mapped[Decimal | None] = mapped_column(Money)
    cash_amount: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"), server_default="0")
    coupon_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("coupons.id", ondelete="SET NULL", use_alter=True))
    # Senaryo 55: personel iptalinin kaynağı, "customer" (müşteri istedi) ya da "company" (bizden kaynaklandı).
    cancel_source: Mapped[str | None] = mapped_column(String(10))

    # K-96: otelin yaptığı rezervasyon. total_amount otelin bize ödediği, partner_sale_amount misafire söylediği fiyattır;
    # ikisi de misafire gösterilmez.
    partner_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("partners.id"), index=True)
    partner_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("partner_users.id"))
    partner_markup_rate: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
    partner_sale_amount: Mapped[Decimal | None] = mapped_column(Money)

    customer: Mapped[Customer] = relationship(lazy="joined")
    partner: Mapped[Partner | None] = relationship()
    partner_user: Mapped[PartnerUser | None] = relationship()
    vehicle_type: Mapped[VehicleType] = relationship(lazy="joined")
    daily_rate: Mapped[DailyRate | None] = relationship(lazy="select")
    exchange_rate: Mapped[ExchangeRate | None] = relationship(lazy="select")
    legs: Mapped[list[BookingLeg]] = relationship(
        back_populates="booking",
        lazy="selectin",
        order_by="BookingLeg.leg_order",
        cascade="all, delete-orphan",
    )
    # K-94: U-ETDS yolcu listesi (yolcu sayısı kadar kayıt); yalnızca gerektiğinde yüklenir.
    passengers: Mapped[list[BookingPassenger]] = relationship(
        back_populates="booking",
        lazy="select",
        order_by="BookingPassenger.position",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    # K-103: sonradan eklenen ödemeler (paket aşımı, değişiklik farkı).
    charges: Mapped[list[BookingCharge]] = relationship(
        lazy="selectin", order_by="BookingCharge.created_at", cascade="all, delete-orphan", passive_deletes=True,
    )

    # K-98: bu rezervasyonun verdiği kuponlar (dönüş ya da özür kuponu).
    coupons: Mapped[list[Coupon]] = relationship(
        lazy="selectin", order_by="Coupon.created_at", foreign_keys="Coupon.source_booking_id", passive_deletes=True,
    )

    @property
    def is_daily(self) -> bool:
        return self.service_type is ServiceType.DAILY

    @property
    def has_guarantee(self) -> bool:
        return self.guarantee_fee > 0

    @property
    def first_pickup_at(self) -> datetime:
        return self.legs[0].pickup_at


class BookingLeg(Base):
    __tablename__ = "booking_legs"
    __table_args__ = (
        UniqueConstraint("booking_id", "leg_order"),
        CheckConstraint("day_km_used IS NULL OR (day_km_used >= 0 AND day_km_used <= 3000)", name="day_km_used_range"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    booking_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("bookings.id", ondelete="CASCADE"), index=True
    )
    leg_order: Mapped[int]
    status: Mapped[LegStatus] = mapped_column(
        str_enum(LegStatus), default=LegStatus.PENDING, index=True
    )
    pickup_region_id: Mapped[int] = mapped_column(ForeignKey("regions.id"))
    dropoff_region_id: Mapped[int] = mapped_column(ForeignKey("regions.id"))
    pickup_address: Mapped[str | None] = mapped_column(EncryptedString)
    dropoff_address: Mapped[str | None] = mapped_column(EncryptedString)
    pickup_lat: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    pickup_lng: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    dropoff_lat: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    dropoff_lng: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    pickup_at: Mapped[datetime] = mapped_column(index=True)
    distance_km: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    duration_minutes: Mapped[int | None]
    leg_price: Mapped[Decimal] = mapped_column(Money)
    # K-95: bacağın kartla ödenen (iade tabanı) ve şoföre nakit ödenecek kısmı. Boşsa leg_price ve nakit yok.
    card_amount: Mapped[Decimal | None] = mapped_column(Money)
    cash_amount: Mapped[Decimal | None] = mapped_column(Money)

    driver_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("drivers.id"), index=True)
    vehicle_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("vehicles.id"))
    assigned_at: Mapped[datetime | None]
    # K-62 yolcunun tek dokunuşla bildirdiği durum (indi, bagajda, çıkıyor) ve zamanı.
    passenger_status: Mapped[str | None] = mapped_column(String(12))
    passenger_status_at: Mapped[datetime | None]
    # K-62 bir kez gönderilen müşteri bildirimleri: buluşma rehberi, sürücü kartı.
    meeting_guide_sent_at: Mapped[datetime | None]
    driver_card_sent_at: Mapped[datetime | None]
    # K-63 kanıtlı bekleme: sürücünün "Vardım" anı ve "Yolcu gelmedi" kaydı.
    arrived_at: Mapped[datetime | None]
    no_show_at: Mapped[datetime | None]
    # K-88: nakit işte yolcu gelmediğinde operasyon kararı: "paid" (sürücüye ödeme) ya da "rejected".
    cash_no_show_resolution: Mapped[str | None] = mapped_column(String(10))
    cash_no_show_resolved_at: Mapped[datetime | None]
    cash_no_show_resolved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    # K-79 günlük kiralama: sürücünün gün sonunda beyan ettiği km (aşım bilgisi için; tahsil edilmez).
    day_km_used: Mapped[int | None]
    day_reported_at: Mapped[datetime | None]
    # K-94: atanmamış iş alarmının (U-ETDS bildirimi sürücü/araç ister) gönderildiği an; tekrar alarm gitmez.
    unassigned_alarm_at: Mapped[datetime | None]
    # K-101: yolcu araçtayken şoför değiştiyse yeni şoförün yolcuyu alacağı nokta (arıza yeri) ve an.
    relay_lat: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    relay_lng: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    relay_at: Mapped[datetime | None]
    # Önceki şoför(ler)e yazılan net pay; bacağın hakedişinden düşülür (driver_ledger kind="relay").
    relay_share: Mapped[Decimal | None] = mapped_column(Money)
    # K-102: uçuşu iptal olduğu için saatini değiştiren müşterinin ilk alış saati; iptal kademesi buna göre kalır.
    refund_pickup_at: Mapped[datetime | None]
    # K-99 boş dönüş: bu iş, şoförün hangi işinin dönüşüne verildi ve şoför payının ne kadarı ödenir (ör. 0,5).
    empty_leg_source_leg_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("booking_legs.id", ondelete="SET NULL"), index=True)
    empty_leg_rate: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))

    booking: Mapped[Booking] = relationship(back_populates="legs")
    pickup_region: Mapped[Region] = relationship(foreign_keys=[pickup_region_id], lazy="joined")
    dropoff_region: Mapped[Region] = relationship(foreign_keys=[dropoff_region_id], lazy="joined")
    driver: Mapped[Driver | None] = relationship(lazy="joined")
    vehicle: Mapped[Vehicle | None] = relationship(lazy="joined")
    flight: Mapped[FlightInfo | None] = relationship(
        back_populates="leg", lazy="selectin", cascade="all, delete-orphan", uselist=False
    )


class BookingPassenger(Base):
    """K-94: U-ETDS yolcu listesi için yolcu kimliği. Ad, soyad ve kimlik no şifreli tutulur; son bacağın
    alışından 24 saat sonra (iptalde iptalden 24 saat sonra) silinir (`purge_at`, jobs.purge_passenger_identities).
    Uyruk ISO-3166 alpha-2; `TR` ise kimlik no TC kimlik no, değilse pasaport no. Cinsiyet `E` ya da `K`."""

    __tablename__ = "booking_passengers"
    __table_args__ = (UniqueConstraint("booking_id", "position"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    booking_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("bookings.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(SmallInteger)
    first_name: Mapped[str] = mapped_column(EncryptedString)
    last_name: Mapped[str] = mapped_column(EncryptedString)
    nationality: Mapped[str] = mapped_column(String(2))
    gender: Mapped[str] = mapped_column(String(1))
    id_number: Mapped[str] = mapped_column(EncryptedString)
    purge_at: Mapped[datetime] = mapped_column(index=True)

    booking: Mapped[Booking] = relationship(back_populates="passengers")


class UetdsSubmission(Base):
    """K-94: bacağın U-ETDS (Ulaştırma Elektronik Takip ve Denetim Sistemi) bildirimi.

    status: gonderildi | hata (yeniden denenecek, `next_attempt_at`) | iptal (bildirim iptal edildi).
    `trip_ref` bakanlığın sefer referansıdır; sürücü veya araç değişirse bildirim güncellenir."""

    __tablename__ = "uetds_submissions"
    __table_args__ = (
        CheckConstraint("status IN ('gonderildi', 'hata', 'iptal')", name="status_values"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    booking_leg_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("booking_legs.id", ondelete="CASCADE"), unique=True
    )
    status: Mapped[str] = mapped_column(String(12))
    trip_ref: Mapped[str | None] = mapped_column(String(64))
    driver_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("drivers.id"))
    vehicle_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("vehicles.id"))
    # Son hatanın alındığı atama: bacak sonradan başka sürücü/araca atanırsa hata kaydı yeniden denenir (0030).
    error_driver_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("drivers.id"))
    error_vehicle_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("vehicles.id"))
    attempts: Mapped[int] = mapped_column(SmallInteger, default=0, server_default="0")
    last_error: Mapped[str | None] = mapped_column(String(300))
    next_attempt_at: Mapped[datetime | None] = mapped_column(index=True)
    submitted_at: Mapped[datetime | None]
    # K-102: bildirimden sonra yolculuğun saati ya da adresi değişti (eski sefer kapatılıp yenisi açılır).
    stale: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())

    leg: Mapped[BookingLeg] = relationship(lazy="joined")


class FlightInfo(Base):
    """K-18: yolculuktan 24 saat sonra silinir (purge_at, zamanlanmış görev)."""

    __tablename__ = "flight_infos"

    id: Mapped[uuid.UUID] = uuid_pk()
    booking_leg_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("booking_legs.id", ondelete="CASCADE"), unique=True
    )
    flight_no: Mapped[str] = mapped_column(String(10))
    direction: Mapped[FlightDirection] = mapped_column(str_enum(FlightDirection))
    scheduled_at: Mapped[datetime | None]
    estimated_at: Mapped[datetime | None]
    # K-60: uçuş takibi. status sade durum (providers.flights), checked_at son sorgu,
    # provider_scheduled_at sağlayıcının planlanan inişi (scheduled_at müşterinin girdiği değer kalır),
    # notified_at sürücüye bildirilen son tahmini iniş (aynı kayma için tekrar bildirim gitmez),
    # check_count uçuş başına sorgu, miss_count art arda "bulunamadı".
    status: Mapped[str | None] = mapped_column(String(20))
    checked_at: Mapped[datetime | None]
    provider_scheduled_at: Mapped[datetime | None]
    notified_at: Mapped[datetime | None]
    check_count: Mapped[int] = mapped_column(SmallInteger, default=0, server_default="0")
    miss_count: Mapped[int] = mapped_column(SmallInteger, default=0, server_default="0")
    actual_at: Mapped[datetime | None]
    purge_at: Mapped[datetime] = mapped_column(index=True)

    leg: Mapped[BookingLeg] = relationship(back_populates="flight")


class DispatchOffer(Base):
    __tablename__ = "dispatch_offers"
    __table_args__ = (UniqueConstraint("booking_leg_id", "driver_id"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    booking_leg_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("booking_legs.id", ondelete="CASCADE"), index=True
    )
    driver_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("drivers.id"), index=True)
    status: Mapped[OfferStatus] = mapped_column(str_enum(OfferStatus), default=OfferStatus.SENT)
    offered_at: Mapped[datetime] = created_at()
    expires_at: Mapped[datetime]
    responded_at: Mapped[datetime | None]

    leg: Mapped[BookingLeg] = relationship(lazy="joined")


class EmptyLegOptin(Base):
    """K-99: şoförün, bir işinin dönüşünü yarım hakedişle doldurma onayı ve dönmek istediği bölge."""

    __tablename__ = "empty_leg_optins"
    __table_args__ = (
        UniqueConstraint("booking_leg_id", "driver_id"),
        Index("ix_empty_leg_optins_open", "driver_id", postgresql_where=text("withdrawn_at IS NULL")),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    booking_leg_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("booking_legs.id", ondelete="CASCADE"))
    driver_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("drivers.id"))
    home_region_id: Mapped[int] = mapped_column(ForeignKey("regions.id"))
    created_at: Mapped[datetime] = created_at()
    withdrawn_at: Mapped[datetime | None]


class TripEvent(Base):
    __tablename__ = "trip_events"
    # K-55: müşteri bitirişleri listesi bitiş olaylarını zamana göre sıralar.
    __table_args__ = (Index("ix_trip_events_type_occurred", "event_type", "occurred_at"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    booking_leg_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("booking_legs.id", ondelete="CASCADE"), index=True
    )
    event_type: Mapped[TripEventType] = mapped_column(str_enum(TripEventType))
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    occurred_at: Mapped[datetime] = created_at()
    # K-63: sürücünün olay anındaki konumu (kanıt; vardım, yolcu gelmedi, bitti).
    latitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    longitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))


class TripMessage(Base):
    """Müşteri ile sürücü arasındaki yolculuk sohbeti (K-50).

    Yalnızca bacağa atanmış sürücü ile rezervasyon sahibi yazışır; telefon numarası paylaşılmaz.
    Metin kişisel veri içerebileceği için şifreli tutulur; yolculuktan 30 gün sonra silinir.
    """

    __tablename__ = "trip_messages"
    __table_args__ = (Index("ix_trip_messages_leg_created", "booking_leg_id", "created_at"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    booking_leg_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("booking_legs.id", ondelete="CASCADE"))
    sender: Mapped[str] = mapped_column(String(10))  # customer | driver
    # Sürücü mesajında gönderen sürücü (K-55); 0006 öncesi mesajlarda boş.
    driver_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("drivers.id"))
    body: Mapped[str] = mapped_column(EncryptedString)
    # K-62 otomatik çeviri: alıcının diline çevrilmiş metin (çeviri kapalıysa ya da aynı dilse boş).
    translated_body: Mapped[str | None] = mapped_column(EncryptedString)
    translated_lang: Mapped[str | None] = mapped_column(String(5))
    created_at: Mapped[datetime] = created_at()
    read_at: Mapped[datetime | None]


class TripUpdate(Base):
    """Uygulama içi bildirim akışı (sürücü kabul etti, yolda, yaklaşıyor, yeni mesaj...).

    Uygulama bu akışı yoklayıp yerel bildirim gösterir; push sağlayıcısı (FCM) açıkken aynı
    metin push olarak da gider. Metin şablondan, gönderim anında alıcının dilinde üretilir.
    """

    __tablename__ = "trip_updates"
    __table_args__ = (Index("ix_trip_updates_recipient_created", "recipient_type", "recipient_id", "created_at"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    # Boş: bir yolculuğa bağlı olmayan bildirim (K-101 belge süresi uyarısı).
    booking_leg_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("booking_legs.id", ondelete="CASCADE"), index=True)
    recipient_type: Mapped[str] = mapped_column(String(10))  # customer | driver
    recipient_id: Mapped[uuid.UUID]
    code: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(String(500))
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = created_at()


class LegAlert(Base):
    """K-101: bacak başına bir kez verilen uyarı (gecikme, bitirilmeyen yolculuk, yeni iş, çakışma). Şoför
    değişince şoföre özgü uyarılar silinir, yeni şoför için yeniden verilir (services/ops_watch.py)."""

    __tablename__ = "leg_alerts"
    __table_args__ = (UniqueConstraint("booking_leg_id", "code"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    booking_leg_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("booking_legs.id", ondelete="CASCADE"))
    code: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[datetime] = created_at()


class TripIssue(Base):
    """K-101/K-103: şoförün bir iş için personele ilettiği bildirim.

    kind: breakdown | accident | delay | other (sorun) | release_request (işi bırakma isteği) |
    extra_passengers (alışta fazla yolcu). Konum yalnızca sorunda, yeni şoförün gideceği yer için tutulur."""

    __tablename__ = "trip_issues"
    __table_args__ = (
        CheckConstraint("status IN ('open', 'resolved')", name="status_values"),
        CheckConstraint("kind IN ('breakdown', 'accident', 'delay', 'other', 'release_request', "
                        "'extra_passengers')", name="kind_values"),
        Index("uq_trip_issues_one_open", "booking_leg_id", "kind", unique=True,
              postgresql_where=text("status = 'open'")),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    booking_leg_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("booking_legs.id", ondelete="CASCADE"), index=True)
    driver_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("drivers.id"))
    kind: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str | None] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(EncryptedString)
    passenger_count: Mapped[int | None] = mapped_column(SmallInteger)
    latitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    longitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    status: Mapped[str] = mapped_column(String(10), default="open", server_default="open")
    resolution: Mapped[str | None] = mapped_column(String(20))
    resolution_note: Mapped[str | None] = mapped_column(EncryptedString)
    resolved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    resolved_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = created_at()

    leg: Mapped[BookingLeg] = relationship(lazy="joined")
    driver: Mapped[Driver] = relationship(lazy="joined")


class MeetingGuide(Base):
    """K-62 havalimanı buluşma rehberi: terminal başına fotoğraflı adımlar, müşterinin dilinde.

    `steps`: [{"texts": {"tr": "...", "en": "...", ...}, "photo_key": "..." | null}, ...]
    """

    __tablename__ = "meeting_guides"
    __table_args__ = (UniqueConstraint("region_id", "terminal"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    region_id: Mapped[int] = mapped_column(ForeignKey("regions.id"), index=True)
    terminal: Mapped[str] = mapped_column(String(40), default="", server_default="")
    steps: Mapped[list] = mapped_column(JSON, default=list)
    is_active: Mapped[bool] = mapped_column(default=True, server_default="true")
    updated_at: Mapped[datetime] = created_at()
    # K-97 buluşma noktası. `point_checked_at` boşken nokta yalnızca panelde görünür.
    point_lat: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    point_lng: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    point_label: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    driver_note: Mapped[str] = mapped_column(String(300), default="", server_default="")
    point_checked_at: Mapped[datetime | None]

    region: Mapped[Region] = relationship(lazy="joined")

    @property
    def point_visible(self) -> bool:
        return self.point_lat is not None and self.point_lng is not None and self.point_checked_at is not None


class TripRating(Base):
    """K-62 yolculuk sonrası puan ve isteğe bağlı bahşiş. Bahşişin tamamı sürücüye gider."""

    __tablename__ = "trip_ratings"
    __table_args__ = (CheckConstraint("stars between 1 and 5", name="stars_range"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    booking_leg_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("booking_legs.id", ondelete="CASCADE"), unique=True
    )
    driver_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("drivers.id"), index=True)
    stars: Mapped[int] = mapped_column(SmallInteger)
    comment: Mapped[str | None] = mapped_column(EncryptedString)
    tip_amount: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"), server_default="0")
    currency: Mapped[Currency] = mapped_column(str_enum(Currency))
    # yok | beklemede | odendi | basarisiz
    tip_status: Mapped[str] = mapped_column(String(12), default="yok", server_default="yok")
    tip_payment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("payments.id"), index=True)
    created_at: Mapped[datetime] = created_at()
