"""Fiyat teklifinden satın alınabilir paketler (K-95, K-104). Hesap `app.packages`te."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from app import packages
from app.config import get_settings
from app.errors import Conflict, DomainError
from app.models.enums import Currency
from app.pricing import round_up_to_step
from app.services import system_settings
from app.services.quotes import Quote

EUR_STEP = Decimal("5")


@dataclass(frozen=True)
class Package:
    code: str
    quote: Quote  # paketin para birimindeki teklif (Standart her zaman EUR)
    amounts: packages.Amounts


def enabled(db: Session) -> bool:
    return bool(system_settings.get(db, "payment_packages_enabled"))


def _in_eur(quote: Quote) -> Quote:
    if quote.currency is Currency.EUR:
        return quote
    legs = tuple(dataclasses.replace(leg, price=leg.price_eur) for leg in quote.legs)
    fee = round_up_to_step(get_settings().guarantee_fee_eur, EUR_STEP) if quote.guarantee_fee else Decimal("0")
    return dataclasses.replace(quote, legs=legs, price=quote.price_eur, guarantee_fee=fee,
                               total=quote.price_eur + fee, currency=Currency.EUR, exchange_rate=None)


def _package(db: Session, code: str, quote: Quote, now: datetime, coupon_percent: int) -> Package:
    from app.services.bookings import resolve_commission

    rate = resolve_commission(db, quote.vehicle_type.id, quote.legs[0].pickup_region.id, now).rate
    if code == packages.STANDARD:
        quote = _in_eur(quote)
    step = (EUR_STEP if quote.currency is Currency.EUR
            else Decimal(str(system_settings.get(db, "try_rounding_step"))))
    return Package(code, quote, packages.amounts(code, [leg.price for leg in quote.legs], commission_rate=rate, step=step,
                                                 guarantee_fee=quote.guarantee_fee, coupon_percent=coupon_percent))


def options(db: Session, quote: Quote, now: datetime, coupon_percent: int = 0) -> list[Package]:
    codes = (packages.STANDARD, packages.PLUS) if enabled(db) else (packages.FULL,)
    return [_package(db, code, quote, now, coupon_percent) for code in codes]


def partner(db: Session, quote: Quote, now: datetime) -> Package:
    """K-96: otel her zaman Plus paketinin EUR fiyatını kartla öder (paketler müşteriye kapalıyken de)."""
    return _package(db, packages.PLUS, _in_eur(quote), now, 0)


def select(db: Session, quote: Quote, plan: str | None, now: datetime, coupon_percent: int = 0) -> Package:
    """Müşterinin seçtiği paket. Paketler açıkken seçim zorunludur; kapalıyken yalnızca tek fiyat geçerlidir."""
    if enabled(db):
        if plan is None:
            raise DomainError("ödeme paketi seçilmeli", code="payment_plan_required")
        if plan == packages.FULL:
            raise Conflict("bu ödeme seçeneği artık yok, lütfen paket seçin", code="package_unavailable")
    elif plan not in (None, packages.FULL):
        raise Conflict("bu paket şu an satışta değil", code="package_unavailable")
    return _package(db, plan or packages.FULL, quote, now, coupon_percent)
