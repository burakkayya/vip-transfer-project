"""Ortak istek/yanıt modelleri. Tutarlar JSON'da metin olarak döner (kuruş kaybı olmasın)."""

from __future__ import annotations

import re
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, field_validator, model_validator

from app import packages
from app.config import get_settings
from app.models import Booking, BookingLeg
from app.models.enums import (
    BookingStatus,
    DailyPackage,
    ServiceType,
    BookingType,
    Currency,
    LegStatus,
    RegionType,
)
from app.security.crypto import normalize_phone
from app.services import cash, route_line
from app.services.passengers import PassengerInput, missing_count

MoneyStr = Annotated[Decimal, PlainSerializer(lambda v: f"{v:.2f}", return_type=str)]
# K-77: on iki dil. Arapça sağdan sola yazılır; zh basitleştirilmiş Çincedir.
SUPPORTED_LOCALES = ("tr", "en", "de", "es", "ru", "fr", "ar", "zh", "ja", "it", "pt", "ko")


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class PhoneIn(BaseModel):
    # API-09: E.164 en çok 16 karakter; boşluk, tire ve parantezle yazılmış biçime pay bırakılır.
    phone: str = Field(max_length=40)

    @field_validator("phone")
    @classmethod
    def _phone(cls, v: str) -> str:
        return normalize_phone(v)


def _locale(v: str) -> str:
    v = v.lower()[:2]
    return v if v in SUPPORTED_LOCALES else "en"


# API-09: alış zamanı makul aralıkta olmalı. Alt sınır anlık işin "şimdi" alışına pay bırakır (rezervasyon
# servisi anlık işte en çok 5 dk geçmişi, planlı işte en az scheduled_min_lead_hours ileriyi ayrıca denetler);
# üst sınır booking_max_advance_days. Uç değerler (9999 yılı) böylece hesaplamada OverflowError/500 üretmez.
PICKUP_PAST_TOLERANCE = timedelta(minutes=15)
DB_INT_MAX = 2_147_483_647  # PostgreSQL integer (bölge kimliği)


def validate_pickup_window(v: datetime | None) -> datetime | None:
    """Saat dilimli ve [şimdi - 15 dk, şimdi + booking_max_advance_days] aralığında olmalı. Başka giriş
    modelleri (ör. admin teklif formu) da aynı kuralı bu fonksiyonla uygulayabilir."""
    if v is None:
        return v
    if v.tzinfo is None:
        raise ValueError("saat dilimi belirtilmeli (ör. 2026-06-01T10:00:00+03:00)")
    now = datetime.now(timezone.utc)
    if v < now - PICKUP_PAST_TOLERANCE:
        raise ValueError("alış zamanı geçmişte olamaz")
    max_days = get_settings().booking_max_advance_days
    if v > now + timedelta(days=max_days):
        raise ValueError(f"alış zamanı en fazla {max_days} gün ileri olabilir")
    return v


# --- Katalog -----------------------------------------------------------------


class RegionOut(ORM):
    id: int
    code: str
    province: str
    name: str
    type: RegionType
    iata_code: str | None
    latitude: Decimal
    longitude: Decimal


class VehicleTypeOut(ORM):
    id: int
    code: str
    name: str
    capacity: int
    luggage_capacity: int


# --- Fiyat teklifi -----------------------------------------------------------


class PlaceIn(BaseModel):
    """Nokta iki yoldan biriyle verilir:
    - `place_token`: adres aramasından gelen imzalı jeton (bölge ve koordinat backend'de çözülür),
    - `region_id`: doğrudan ilçe veya havalimanı seçimi (ilçe merkezi kullanılır).
    `address` her iki durumda sürücüye gösterilecek açıklamadır (otel adı, oda no vb.).
    `lat`/`lng` geriye uyumluluk için kabul edilir ama yok sayılır (K-58: fiyat gerçek noktadan
    hesaplandığından koordinat yalnızca imzalı adres jetonundan gelir)."""

    region_id: int | None = Field(default=None, ge=1, le=DB_INT_MAX)
    place_token: str | None = Field(default=None, max_length=2000)
    lat: Decimal | None = Field(default=None, ge=-90, le=90)
    lng: Decimal | None = Field(default=None, ge=-180, le=180)
    address: str | None = Field(default=None, max_length=300)

    @model_validator(mode="after")
    def _one_source(self) -> "PlaceIn":
        if self.region_id is None and not self.place_token:
            raise ValueError("region_id veya place_token gerekli")
        return self


class PlaceSuggestionOut(BaseModel):
    place_id: str
    title: str
    subtitle: str


class PlaceOut(BaseModel):
    place_token: str
    address: str
    lat: Decimal
    lng: Decimal
    region: "RegionOut"


class QuoteIn(BaseModel):
    pickup: PlaceIn
    dropoff: PlaceIn
    vehicle_type_code: str = Field(max_length=30)  # vehicle_types.code String(30)
    pickup_at: datetime
    return_pickup_at: datetime | None = None
    passenger_count: int = Field(ge=1, le=50)
    luggage_count: int = Field(default=0, ge=0, le=50)
    country_code: str | None = Field(default=None, min_length=2, max_length=2, pattern=r"^[A-Za-z]{2}$")
    with_guarantee: bool = False
    coupon_code: str | None = Field(default=None, min_length=4, max_length=20)  # K-98

    @field_validator("pickup_at", "return_pickup_at")
    @classmethod
    def _aware(cls, v: datetime | None) -> datetime | None:
        return validate_pickup_window(v)


class DailyQuoteIn(BaseModel):
    """K-29 günlük kiralama teklifi: başlangıç noktası, ilk günün başlangıcı, gün sayısı, paket."""

    pickup: PlaceIn
    vehicle_type_code: str = Field(max_length=30)
    start_at: datetime
    days: int = Field(ge=1, le=14)
    package: DailyPackage = DailyPackage.FULL
    passenger_count: int = Field(ge=1, le=50)
    luggage_count: int = Field(default=0, ge=0, le=50)
    country_code: str | None = Field(default=None, min_length=2, max_length=2, pattern=r"^[A-Za-z]{2}$")
    coupon_code: str | None = Field(default=None, min_length=4, max_length=20)  # K-98

    @field_validator("start_at")
    @classmethod
    def _aware(cls, v: datetime) -> datetime:
        return validate_pickup_window(v)


class DailyDayOut(BaseModel):
    day: int
    start_at: datetime
    price: MoneyStr


class DailyQuoteOut(BaseModel):
    vehicle_type_code: str
    package: DailyPackage
    days: int
    hours_per_day: int
    km_per_day: int
    day_price: MoneyStr
    price: MoneyStr
    total: MoneyStr
    currency: Currency
    extra_hour_price: MoneyStr
    extra_km_price: MoneyStr
    schedule: list[DailyDayOut]
    packages: list["PackageOut"] = []


_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


class PassengerIn(BaseModel):
    """K-94 U-ETDS yolcu kimliği. Kimlik no biçimi uyruğa göre serviste denetlenir (passengers.validate_passengers):
    `TR` ise TC kimlik no, değilse pasaport no."""

    first_name: str = Field(min_length=1, max_length=60)
    last_name: str = Field(min_length=1, max_length=60)
    nationality: str = Field(pattern=r"^[A-Z]{2}$")  # ISO-3166 alpha-2
    gender: Literal["E", "K"]
    id_number: str = Field(max_length=32)

    @field_validator("first_name", "last_name")
    @classmethod
    def _strip_name(cls, v: str) -> str:
        if _CONTROL_CHARS.search(v):  # U-ETDS XML'inde geçersiz karakter
            raise ValueError("kontrol karakteri içeremez")
        v = " ".join(v.split())
        if not v:
            raise ValueError("boş olamaz")
        return v

    @field_validator("id_number")
    @classmethod
    def _norm_id(cls, v: str | None) -> str | None:
        return v.replace(" ", "").upper() if v is not None else None

    def to_input(self) -> PassengerInput:
        return PassengerInput(self.first_name, self.last_name, self.nationality, self.gender, self.id_number)


class DailyBookingCreateIn(DailyQuoteIn):
    expected_total: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    passenger_name: str = Field(min_length=2, max_length=120)
    # K-94: yolcu sayısı kadar kimlik (eksikse servis passenger_list_mismatch döner).
    passengers: list[PassengerIn] = Field(default_factory=list, max_length=50)
    # Gün planı (gidilecek yerler, ara duraklar): sürücü kabulden sonra görür.
    note: str | None = Field(default=None, max_length=500)
    locale: str = Field(default="tr", max_length=10)
    child_seat_count: int = Field(default=0, ge=0, le=4)
    payment_plan: Literal["standard", "plus", "full"] | None = None  # K-104
    accept_marketing: bool = False
    accept_disclosure: bool
    accept_distance_sales: bool

    @field_validator("locale")
    @classmethod
    def _norm_locale(cls, v: str) -> str:
        return _locale(v)


class DailyInfoOut(BaseModel):
    """Rezervasyondaki günlük kiralama koşulları (dondurulan fiyat sürümünden, rezervasyon para biriminde)."""

    package: DailyPackage
    days: int
    hours_per_day: int
    km_per_day: int
    extra_hour_price: MoneyStr
    extra_km_price: MoneyStr

    @classmethod
    def of(cls, b: Booking) -> "DailyInfoOut | None":
        if b.service_type is not ServiceType.DAILY or b.daily_rate is None or b.daily_package is None:
            return None
        from app.services import daily_rental

        hours, km, _ = daily_rental.package_limits(b.daily_rate, b.daily_package)
        return cls(
            package=b.daily_package,
            days=len(b.legs),
            hours_per_day=hours,
            km_per_day=km,
            extra_hour_price=daily_rental.extra_price(b.daily_rate.extra_hour_price, b.currency, b.exchange_rate),
            extra_km_price=daily_rental.extra_price(b.daily_rate.extra_km_price, b.currency, b.exchange_rate),
        )


class RoutePreviewIn(BaseModel):
    pickup: PlaceIn
    dropoff: PlaceIn


class RoutePreviewOut(BaseModel):
    distance_km: Decimal
    duration_minutes: int
    route_polyline: str | None = None  # Google encoded polyline (hassasiyet 5)


class QuoteLegOut(BaseModel):
    pickup_region_id: int
    dropoff_region_id: int
    pickup_at: datetime
    distance_km: Decimal
    duration_minutes: int
    price: MoneyStr
    route_polyline: str | None = None  # Google encoded polyline (hassasiyet 5), harita önizlemesi


class PackageOut(BaseModel):
    """K-104 satın alınabilir paket. `full`: paketler kapalıyken tek fiyat."""

    code: str
    total: MoneyStr
    card_amount: MoneyStr
    cash_amount: MoneyStr
    plan_fee: MoneyStr
    discount: MoneyStr
    currency: Currency

    @classmethod
    def of(cls, p) -> "PackageOut":
        a = p.amounts
        return cls(code=p.code, total=a.total, card_amount=a.card, cash_amount=a.cash, plan_fee=a.plan_fee,
                   discount=a.discount, currency=p.quote.currency)


class QuoteOut(BaseModel):
    vehicle_type_code: str
    is_round_trip: bool
    legs: list[QuoteLegOut]
    price: MoneyStr
    guarantee_fee: MoneyStr
    total: MoneyStr
    currency: Currency
    guarantee_available: bool
    packages: list[PackageOut] = []


# --- Rezervasyon -------------------------------------------------------------


FLIGHT_NO = r"^[A-Za-z0-9]{2,3}\s?\d{1,5}[A-Za-z]?$"


class FlightIn(BaseModel):
    leg_order: int = Field(ge=1, le=2)
    flight_no: str = Field(pattern=FLIGHT_NO)
    scheduled_at: datetime | None = None


class BookingCreateIn(QuoteIn):
    booking_type: BookingType = BookingType.SCHEDULED
    # API-09: müşterinin onayladığı toplam; sonlu, negatif değil, en çok 10 tam + 2 ondalık basamak.
    expected_total: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    passenger_name: str = Field(min_length=2, max_length=120)
    # K-94: yolcu sayısı kadar kimlik (eksikse servis passenger_list_mismatch döner).
    passengers: list[PassengerIn] = Field(default_factory=list, max_length=50)
    note: str | None = Field(default=None, max_length=500)
    flights: list[FlightIn] = Field(default_factory=list, max_length=2)
    locale: str = Field(default="tr", max_length=10)
    # K-62 ekstralar
    child_seat_count: int = Field(default=0, ge=0, le=4)
    market_stop: bool = False
    payment_plan: Literal["standard", "plus", "full"] | None = None  # K-104
    accept_marketing: bool = False  # isteğe bağlı pazarlama izni (K-98 dönüş kuponu iletisi)
    # Ekran 5: KVKK aydınlatma ve mesafeli satış ön bilgilendirmesi onayı zorunlu.
    accept_disclosure: bool
    accept_distance_sales: bool

    @field_validator("locale")
    @classmethod
    def _norm_locale(cls, v: str) -> str:
        return _locale(v)


class FlightOut(ORM):
    flight_no: str
    direction: str
    scheduled_at: datetime | None
    estimated_at: datetime | None
    status: str | None = None  # K-60: planlandi, rotarli, havada, indi, iptal, yonlendirildi, bilinmiyor


class DriverBrief(BaseModel):
    """Müşteriye gösterilen sürücü bilgisi: ad, araç, renk, diller ve fotoğraf var mı (K-62 sürücü kartı)."""

    first_name: str
    vehicle: str
    plate: str
    color: str | None = None
    languages: list[str] = []
    has_photo: bool = False

    @classmethod
    def of(cls, leg: BookingLeg) -> "DriverBrief | None":
        if leg.driver is None or leg.vehicle is None:
            return None
        return cls(
            first_name=leg.driver.full_name.split()[0],
            vehicle=f"{leg.vehicle.brand} {leg.vehicle.model}",
            plate=leg.vehicle.plate,
            color=leg.vehicle.color,
            languages=leg.driver.language_list,
            has_photo=leg.driver.photo_visible,
        )


class BookingLegOut(BaseModel):
    id: uuid.UUID
    leg_order: int
    status: LegStatus
    pickup_region: RegionOut
    dropoff_region: RegionOut
    pickup_address: str | None
    dropoff_address: str | None
    pickup_at: datetime
    distance_km: Decimal
    duration_minutes: int | None
    flight: FlightOut | None
    driver: DriverBrief | None
    route_polyline: str | None = None
    passenger_status: str | None = None
    # K-92 maskeli arama: düğme gösterilsin mi ve hangi andan itibaren açılır (sürücü atanmışsa).
    call_available: bool = False
    call_opens_at: datetime | None = None
    # K-102: uçuş numarası eklenebilir/değiştirilebilir; uçuş iptal olduysa yeni alış saati seçilebilir.
    can_set_flight: bool = False
    can_reschedule: bool = False
    # K-95: Standart pakette bu yolculukta şoföre ödenecek nakit.
    cash_amount: MoneyStr | None = None

    @classmethod
    def build(cls, leg: BookingLeg, with_route: bool = False) -> "BookingLegOut":
        from app.services import calls, leg_changes

        now = datetime.now(timezone.utc)
        return cls(
            call_available=calls.available(leg, now),
            call_opens_at=calls.opens_at_for_client(leg),
            can_set_flight=leg_changes.can_set_flight(leg),
            can_reschedule=leg_changes.can_reschedule(leg),
            id=leg.id,
            leg_order=leg.leg_order,
            status=leg.status,
            pickup_region=RegionOut.model_validate(leg.pickup_region),
            dropoff_region=RegionOut.model_validate(leg.dropoff_region),
            pickup_address=leg.pickup_address,
            dropoff_address=leg.dropoff_address,
            pickup_at=leg.pickup_at,
            distance_km=leg.distance_km,
            duration_minutes=leg.duration_minutes,
            flight=FlightOut.model_validate(leg.flight) if leg.flight else None,
            driver=DriverBrief.of(leg),
            route_polyline=route_line.route_polyline(leg) if with_route else None,
            passenger_status=leg.passenger_status,
            cash_amount=leg.cash_amount,
        )


class CouponOut(BaseModel):
    """K-98: rezervasyonun verdiği kupon. `return` dönüş kuponu, `apology` özür kuponu."""

    code: str
    kind: str
    percent: int
    valid_until: datetime
    used: bool

    @classmethod
    def of(cls, c) -> "CouponOut":
        return cls(code=c.code, kind=c.kind, percent=c.percent, valid_until=c.valid_until,
                   used=c.used_booking_id is not None)


class BookingChargeOut(ORM):
    """K-103: müşterinin gördüğü ek ödeme (paket aşımı ya da değişiklik farkı)."""

    id: uuid.UUID
    booking_leg_id: uuid.UUID
    kind: str
    status: str
    amount: MoneyStr
    currency: Currency
    extra_hours: int | None
    extra_km: int | None
    payable: bool = False

    @classmethod
    def of(cls, c) -> "BookingChargeOut":
        out = cls.model_validate(c)
        out.payable = c.status == "odeme_bekliyor"
        return out


class BookingOut(BaseModel):
    id: uuid.UUID
    booking_code: str
    booking_type: BookingType
    status: BookingStatus
    vehicle_type: VehicleTypeOut
    passenger_name: str
    passenger_count: int
    luggage_count: int
    child_seat_count: int = 0
    market_stop: bool = False
    is_round_trip: bool
    note: str | None
    quoted_price: MoneyStr
    guarantee_fee: MoneyStr
    total_amount: MoneyStr
    currency: Currency
    created_at: datetime
    cancelled_at: datetime | None
    legs: list[BookingLegOut]
    share_active: bool = False
    # Ödeme bekleyen rezervasyonun otomatik iptal anı (admin girişinde rezervasyona yazılı süre, diğerlerinde
    # `pending_payment_minutes` ayarı). Diğer durumlarda boş. İstemci "… saatine kadar ödeyin" gösterir.
    payment_due_at: datetime | None = None
    # K-29: hizmet türü ve günlük kiralama koşulları (transferde None).
    service_type: ServiceType = ServiceType.TRANSFER
    daily: DailyInfoOut | None = None
    # Manuel rezervasyon: ödeme yolculukta sürücüye nakit (2026-11-29).
    cash_by_driver: bool = False
    # K-103: kimlik bilgisi girilmemiş yolcu sayısı (yolculuk sürerken) ve ek ödemeler.
    missing_passengers: int = 0
    charges: list[BookingChargeOut] = []
    # K-95, K-104: paket ve tutarları (kartla ödenen, şoföre nakit ödenecek, Plus farkı, kupon indirimi).
    payment_plan: str = "full"
    card_amount: MoneyStr = Decimal("0.00")
    cash_amount: MoneyStr = Decimal("0.00")
    plan_fee: MoneyStr = Decimal("0.00")
    discount_amount: MoneyStr = Decimal("0.00")
    coupons: list[CouponOut] = []
    # K-96: rezervasyonu otel yaptıysa adı; fiyat ve iptal için misafir otele yönlendirilir.
    partner_name: str | None = None

    @classmethod
    def build(cls, b: Booking, with_route: bool = False, pending_minutes: int | None = None, *,
              for_staff: bool = False) -> "BookingOut":
        out = cls._build(b, with_route, pending_minutes)
        if b.partner_id is None:
            return out
        out.partner_name = b.partner.name
        if not for_staff:  # otelin alış fiyatı misafire hiçbir yanıtta gitmez
            zero = Decimal("0.00")
            out = out.model_copy(update=dict.fromkeys(
                ("quoted_price", "guarantee_fee", "total_amount", "card_amount", "cash_amount", "plan_fee",
                 "discount_amount"), zero) | {"charges": [], "coupons": [], "payment_plan": "full"})
        return out

    @classmethod
    def _build(cls, b: Booking, with_route: bool, pending_minutes: int | None) -> "BookingOut":
        due = None
        if b.status is BookingStatus.PENDING_PAYMENT:
            if b.payment_due_at is not None:
                due = b.payment_due_at
            elif pending_minutes is not None and b.created_at is not None:
                due = b.created_at + timedelta(minutes=pending_minutes)
        return cls(
            payment_due_at=due,
            cash_by_driver=b.cash_by_driver,
            missing_passengers=missing_count(b),
            charges=[BookingChargeOut.of(c) for c in b.charges if c.status in ("odeme_bekliyor", "odendi", "iade")],
            payment_plan=b.payment_plan,
            card_amount=Decimal("0") if b.cash_by_driver else packages.payable(b),
            cash_amount=b.total_amount if b.cash_by_driver else cash.remaining(b),
            plan_fee=b.plan_fee,
            discount_amount=b.discount_amount,
            coupons=[CouponOut.of(c) for c in b.coupons if c.voided_at is None],
            service_type=b.service_type,
            daily=DailyInfoOut.of(b),
            id=b.id,
            booking_code=b.booking_code,
            booking_type=b.booking_type,
            status=b.status,
            vehicle_type=VehicleTypeOut.model_validate(b.vehicle_type),
            passenger_name=b.passenger_name,
            passenger_count=b.passenger_count,
            luggage_count=b.luggage_count,
            child_seat_count=b.child_seat_count,
            market_stop=b.market_stop,
            is_round_trip=b.is_round_trip,
            note=b.note,
            quoted_price=b.quoted_price,
            guarantee_fee=b.guarantee_fee,
            total_amount=b.total_amount,
            currency=b.currency,
            created_at=b.created_at,
            cancelled_at=b.cancelled_at,
            legs=[BookingLegOut.build(leg, with_route) for leg in b.legs],
            share_active=b.share_token is not None,
        )


class RefundQuoteOut(BaseModel):
    hours_left: Decimal
    refund_percent: int
    refund_amount: MoneyStr
    guarantee_applied: bool
    # K-103: yalnızca bir yönü iptal edilen gidiş-dönüşte iadeden düşülen indirim.
    discount_removed: MoneyStr = Decimal("0.00")
    currency: Currency


class CancelIn(BaseModel):
    reason: str = Field(default="müşteri iptali", max_length=500)


class CheckoutOut(BaseModel):
    payment_id: uuid.UUID
    iframe_url: str
    amount: MoneyStr
    currency: Currency


class DateRange(BaseModel):
    valid_from: datetime
    valid_to: datetime | None = None


class DocumentOut(ORM):
    id: uuid.UUID
    owner_type: str
    owner_id: uuid.UUID
    doc_type: str
    content_type: str
    valid_until: date | None
    status: str
    created_at: datetime
