"""Fiyat teklifi: veritabanındaki geçerli kuralları yükler, mesafeyi hesaplar,
saf `app.pricing` fonksiyonlarıyla fiyatı üretir."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from functools import lru_cache

import redis
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app import pricing
from app.config import get_settings
from app.currency import convert_eur_price, currency_for_country
from app.errors import DomainError, NotFound, ServiceUnavailable, TooManyRequests
from app.models import (
    DailyRate,
    ExchangeRate,
    PricingRule,
    Region,
    RoundTripDiscount,
    VehicleType,
)
from app.models.enums import Currency, DailyPackage, ServiceType
from app.pricing import round_up_to_step
from app.providers.routing import Point, Route, RoutingProvider, haversine_km
from app.services import booking_rules, system_settings

log = logging.getLogger(__name__)

@dataclass(frozen=True)
class Place:
    region_id: int
    lat: Decimal | None = None
    lng: Decimal | None = None
    address: str | None = None


@dataclass(frozen=True)
class QuoteInput:
    pickup: Place
    dropoff: Place
    vehicle_type_code: str
    pickup_at: datetime
    return_pickup_at: datetime | None
    passenger_count: int
    luggage_count: int
    country_code: str | None
    with_guarantee: bool = False


@dataclass(frozen=True)
class LegPlan:
    pickup_region: Region
    dropoff_region: Region
    pickup: Place
    dropoff: Place
    pickup_at: datetime
    distance_km: Decimal
    duration_minutes: int
    price: Decimal  # müşteri para biriminde
    route_polyline: str | None = None
    price_eur: Decimal | None = None  # Standart paket her zaman EUR (K-95)


@dataclass(frozen=True)
class Quote:
    vehicle_type: VehicleType
    legs: tuple[LegPlan, ...]
    price_eur: Decimal
    price: Decimal  # yolculuk ücreti, müşteri para biriminde
    guarantee_fee: Decimal
    total: Decimal
    currency: Currency
    pricing_rule: PricingRule
    discount: RoundTripDiscount | None
    exchange_rate: ExchangeRate | None
    # K-29 günlük kiralama: her gün bir bacak; transferde boş.
    service_type: ServiceType = ServiceType.TRANSFER
    daily_rate: DailyRate | None = None
    daily_package: DailyPackage | None = None

    @property
    def is_round_trip(self) -> bool:
        return self.service_type is ServiceType.TRANSFER and len(self.legs) == 2


def _active_at(model, at: datetime):
    return (
        model.is_active.is_(True),
        model.valid_from <= at,
        or_(model.valid_to.is_(None), model.valid_to > at),
    )


def active_pricing_rule(db: Session, vehicle_type_id: int, at: datetime) -> PricingRule:
    rule = db.scalar(
        select(PricingRule)
        .where(PricingRule.vehicle_type_id == vehicle_type_id, *_active_at(PricingRule, at))
        .order_by(PricingRule.valid_from.desc(), PricingRule.id.desc())
        .limit(1)
    )
    if rule is None:
        raise ServiceUnavailable("bu araç tipi için fiyat kuralı tanımlı değil")
    return rule


def active_round_trip_discount(db: Session, at: datetime) -> RoundTripDiscount | None:
    return db.scalar(
        select(RoundTripDiscount)
        .where(*_active_at(RoundTripDiscount, at))
        .order_by(RoundTripDiscount.valid_from.desc(), RoundTripDiscount.id.desc())
        .limit(1)
    )


def latest_exchange_rate(db: Session, at: datetime) -> ExchangeRate | None:
    return db.scalar(
        select(ExchangeRate)
        .where(ExchangeRate.quote == "TRY", ExchangeRate.valid_from <= at)
        .order_by(ExchangeRate.valid_from.desc())
        .limit(1)
    )


def _region(db: Session, region_id: int) -> Region:
    region = db.get(Region, region_id)
    if region is None or not region.is_active:
        raise NotFound("bölge hizmet alanında değil", code="region_not_served")
    return region


def _point(place: Place, region: Region) -> Point:
    if place.lat is None or place.lng is None:
        return Point(region.latitude, region.longitude)
    point = Point(place.lat, place.lng)
    max_km = get_settings().region_max_radius_km
    if haversine_km(point, Point(region.latitude, region.longitude)) > max_km:
        raise DomainError("adres seçilen bölgenin dışında", code="address_outside_region")
    return point


# Alış ve bırakış bundan yakınsa aynı nokta sayılır.
SAME_PLACE_KM = Decimal("0.3")


def _price_route(router: RoutingProvider, origin: Point, destination: Point) -> Route:
    """Fiyat mesafesi müşterinin seçtiği gerçek noktalar arasındaki karayolu mesafesidir (K-58).
    Yalnızca ilçe veya havalimanı seçildiyse o bölgenin merkezi kullanılır."""
    return router.route(origin, destination)


@lru_cache
def _redis() -> redis.Redis:
    # REV-B-2: zaman aşımı olmadan yavaş/düşük Redis kimliksiz teklif ucunu asılı bırakır.
    s = get_settings()
    return redis.Redis.from_url(
        s.redis_url,
        socket_connect_timeout=s.redis_socket_timeout_seconds,
        socket_timeout=s.redis_socket_timeout_seconds,
    )


def _bump(key: str) -> int:
    """Dakikalık sayacı artırır. Redis hatasında 0 döner (fail-open): rezervasyon akışı Redis arızasında
    durmaz; maliyet koruması o süre için devre dışı kalır ve loglanır."""
    try:
        pipe = _redis().pipeline()
        pipe.incr(key)
        pipe.expire(key, 70)
        return int(pipe.execute()[0])
    except redis.RedisError as exc:
        log.warning("teklif hız sınırı sayacına ulaşılamadı, sınır uygulanmadı: %s", type(exc).__name__)
        return 0


def _minute() -> str:
    return f"{datetime.now(timezone.utc):%Y%m%d%H%M}"


def check_rate_limit(ip: str) -> None:
    """MON-03: kimliksiz teklif ve rota önizlemesi ücretli Routes API'ye gider. IP başına ve küresel
    dakikalık sınır; ikisi de aşılınca 429. (IP, `ClientIp` bağımlılığından gelir.)"""
    s = get_settings()
    minute = _minute()
    if _bump(f"quotes_rl:ip:{ip}:{minute}") > s.quotes_rate_limit_per_minute:
        raise TooManyRequests("çok fazla fiyat sorgusu, lütfen biraz bekleyin")
    if _bump(f"quotes_rl:all:{minute}") > s.quotes_global_rate_limit_per_minute:
        raise TooManyRequests("fiyat servisi şu an yoğun, lütfen biraz sonra tekrar deneyin")


def check_user_rate_limit(user_id: object) -> None:
    """F1-5 kalanı: kimlikli rezervasyon oluşturma da teklifi yeniden hesaplar (Routes API). Kullanıcı başına
    aynı dakikalık sınır. Küresel sayaca eklenmez: kimliksiz trafik dolduğunda ödeme yapacak müşteri
    rezervasyon oluşturmaya devam edebilsin."""
    if _bump(f"quotes_rl:user:{user_id}:{_minute()}") > get_settings().quotes_rate_limit_per_minute:
        raise TooManyRequests("çok fazla fiyat sorgusu, lütfen biraz bekleyin")


def preview_route(db: Session, pickup: Place, dropoff: Place, *, router: RoutingProvider) -> Route:
    """Fiyatsız rota önizlemesi: noktalar teklifle aynı kurallarla çözülür ve doğrulanır."""
    origin = _point(pickup, _region(db, pickup.region_id))
    destination = _point(dropoff, _region(db, dropoff.region_id))
    if haversine_km(origin, destination) < SAME_PLACE_KM:
        raise DomainError("alış ve bırakış noktası aynı olamaz", code="same_place")
    return _price_route(router, origin, destination)


def _convert(amount_eur: Decimal, currency: Currency, rate: ExchangeRate | None, step: Decimal) -> Decimal:
    return convert_eur_price(amount_eur, currency, rate.rate if rate else None, step)


@dataclass(frozen=True)
class LegQuote:
    pickup_region: Region
    dropoff_region: Region
    distance_km: Decimal
    duration_minutes: int
    price: Decimal


def quote_leg(db: Session, vt: VehicleType, pickup: Place, dropoff: Place, currency: Currency, *,
              router: RoutingProvider, now: datetime) -> LegQuote:
    """K-103: tek yolculuğun güncel tek yön fiyatı ve mesafesi (personel değişikliği; ön süre denetlenmez)."""
    pickup_region, dropoff_region = _region(db, pickup.region_id), _region(db, dropoff.region_id)
    origin, destination = _point(pickup, pickup_region), _point(dropoff, dropoff_region)
    if haversine_km(origin, destination) < SAME_PLACE_KM:
        raise DomainError("alış ve bırakış noktası aynı olamaz", code="same_place")
    route = _price_route(router, origin, destination)
    rule = active_pricing_rule(db, vt.id, now)
    eur = pricing.quote_legs([route.distance_km], pricing.PricingRule(
        base_price_per_km=rule.base_price_per_km, minimum_price=rule.minimum_price,
        rounding_step=rule.rounding_step, vehicle_multiplier=vt.price_multiplier)).total
    rate = latest_exchange_rate(db, now) if currency is Currency.TRY else None
    if currency is Currency.TRY and rate is None:
        raise ServiceUnavailable("TRY kuru tanımlı değil")
    price = _convert(eur, currency, rate, Decimal(str(system_settings.get(db, "try_rounding_step"))))
    return LegQuote(pickup_region, dropoff_region, route.distance_km, route.duration_minutes, price)


def build_quote(
    db: Session, req: QuoteInput, *, router: RoutingProvider, now: datetime
) -> Quote:
    vt = db.scalar(select(VehicleType).where(VehicleType.code == req.vehicle_type_code))
    if vt is None or not vt.is_active:
        raise NotFound("araç tipi bulunamadı", code="vehicle_type_not_found")
    if req.passenger_count > vt.capacity:
        raise DomainError("yolcu sayısı araç kapasitesini aşıyor", code="capacity_exceeded")
    if req.luggage_count > vt.luggage_capacity:
        raise DomainError("bagaj sayısı araç kapasitesini aşıyor", code="luggage_exceeded")
    if not booking_rules.instant_allowed():
        booking_rules.check_pickup_lead(db, req.pickup_at, now)  # K-91: uygunsuz saat için fiyat gösterilmez
    pickup_region = _region(db, req.pickup.region_id)
    dropoff_region = _region(db, req.dropoff.region_id)
    origin = _point(req.pickup, pickup_region)
    destination = _point(req.dropoff, dropoff_region)
    if haversine_km(origin, destination) < SAME_PLACE_KM:
        raise DomainError("alış ve bırakış noktası aynı olamaz", code="same_place")

    outbound = _price_route(router, origin, destination)
    routes = [outbound]
    if req.return_pickup_at is not None:
        earliest_return = req.pickup_at + timedelta(minutes=outbound.duration_minutes)
        if req.return_pickup_at < earliest_return:
            raise DomainError("dönüş saati gidiş varışından önce olamaz", code="invalid_return_time")
        routes.append(_price_route(router, destination, origin))

    rule = active_pricing_rule(db, vt.id, now)
    discount = active_round_trip_discount(db, now) if len(routes) == 2 else None
    domain_rule = pricing.PricingRule(
        base_price_per_km=rule.base_price_per_km,
        minimum_price=rule.minimum_price,
        rounding_step=rule.rounding_step,
        vehicle_multiplier=vt.price_multiplier,
    )
    domain_discount = (
        pricing.RoundTripDiscount(pricing.DiscountType(discount.type.value), discount.value)
        if discount
        else None
    )
    legs_eur = pricing.quote_legs([r.distance_km for r in routes], domain_rule, domain_discount)

    currency = currency_for_country(req.country_code)
    rate = latest_exchange_rate(db, now) if currency is Currency.TRY else None
    if currency is Currency.TRY and rate is None:
        raise ServiceUnavailable("TRY kuru tanımlı değil")
    try_step = Decimal(str(system_settings.get(db, "try_rounding_step")))
    price = _convert(legs_eur.total, currency, rate, try_step)
    # Bacak payları müşteri para biriminde aynı oranla dağıtılır; kuruş farkı son bacakta.
    leg_prices = [
        (price * p / legs_eur.total).quantize(Decimal("0.01")) for p in legs_eur.leg_prices[:-1]
    ]
    leg_prices.append(price - sum(leg_prices, Decimal("0")))

    s = get_settings()
    guarantee_fee = Decimal("0")
    if req.with_guarantee:
        if not s.guarantee_enabled:
            raise DomainError("tam iade garantisi şu an satışta değil", code="guarantee_unavailable")
        guarantee_fee = _convert(s.guarantee_fee_eur, currency, rate, try_step)
        if currency is Currency.EUR:
            guarantee_fee = round_up_to_step(guarantee_fee, Decimal("5"))

    places = [(req.pickup, req.dropoff, pickup_region, dropoff_region, req.pickup_at)]
    if req.return_pickup_at is not None:
        places.append((req.dropoff, req.pickup, dropoff_region, pickup_region, req.return_pickup_at))
    legs = tuple(
        LegPlan(
            pickup_region=pr,
            dropoff_region=dr,
            pickup=pp,
            dropoff=dp,
            pickup_at=at,
            distance_km=route.distance_km,
            duration_minutes=route.duration_minutes,
            price=leg_price,
            route_polyline=route.polyline,
            price_eur=leg_eur,
        )
        for (pp, dp, pr, dr, at), route, leg_price, leg_eur in zip(places, routes, leg_prices, legs_eur.leg_prices)
    )
    return Quote(
        vehicle_type=vt,
        legs=legs,
        price_eur=legs_eur.total,
        price=price,
        guarantee_fee=guarantee_fee,
        total=price + guarantee_fee,
        currency=currency,
        pricing_rule=rule,
        discount=discount,
        exchange_rate=rate,
    )
