"""Standart ve Plus paketi (K-95, K-104): tutar hesabı. Saf fonksiyonlar, I/O yok.

P = formülün normal fiyatı.
- Standart: toplam P. Şirket payı (komisyon) şimdi kartla, şoför payı yolculukta şoföre nakit; ikisi de
  müşterinin para biriminde (K-105).
- Plus: toplam P x 1,10 (adıma yukarı yuvarlanır), tamamı kartla. Fark paket ücretidir: 24 saate kadar tam iade ve
  uzun ücretsiz bekleme.
- full: paketler kapalıyken ve personel girişinde; toplam P, tamamı kartla (ya da personelin seçtiği yolla).

Kupon indirimi (K-98) paket toplamından hesaplanır ve yalnızca kart kısmından düşer; şoför payı değişmez.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from app import commission
from app.pricing import round_up_to_step

FULL, STANDARD, PLUS = "full", "standard", "plus"
PLUS_RATE = Decimal("0.10")
CENT = Decimal("0.01")
ZERO = Decimal("0.00")
# Kuponlu kaporada kartla çekilecek en az tutar.
MIN_CARD = Decimal("1.00")


@dataclass(frozen=True)
class Amounts:
    total: Decimal
    card: Decimal  # şimdi kartla (garanti ücreti dahil)
    cash: Decimal  # yolculukta şoföre
    plan_fee: Decimal
    discount: Decimal
    leg_cards: tuple[Decimal, ...]
    leg_cash: tuple[Decimal, ...]


def spread(amount: Decimal, weights: list[Decimal]) -> list[Decimal]:
    """Tutarı ağırlıklara göre dağıtır; kuruş farkı son paya yazılır."""
    total = sum(weights, ZERO)
    shares = [(amount * w / total).quantize(CENT) for w in weights[:-1]]
    return [*shares, amount - sum(shares, ZERO)]


def amounts(code: str, leg_prices: list[Decimal], *, commission_rate: Decimal, step: Decimal,
            guarantee_fee: Decimal = ZERO, coupon_percent: int = 0) -> Amounts:
    price = sum(leg_prices, ZERO)
    fee, cash = ZERO, [ZERO] * len(leg_prices)
    if code == STANDARD:
        parts = [commission.split(p, commission_rate) for p in leg_prices]
        cards, cash = [p.commission for p in parts], [p.net for p in parts]
    elif code == PLUS:
        package = round_up_to_step(price * (1 + PLUS_RATE), step)
        fee = package - price
        cards = spread(package, leg_prices)
    else:
        cards = list(leg_prices)
    card = sum(cards, ZERO)
    discount = ((price + fee) * coupon_percent / 100).quantize(CENT, rounding=ROUND_HALF_UP)
    discount = max(min(discount, card - MIN_CARD), ZERO)
    if discount:
        cards = [c - d for c, d in zip(cards, spread(discount, cards))]
    return Amounts(total=price + fee - discount + guarantee_fee, card=card - discount + guarantee_fee,
                   cash=sum(cash, ZERO), plan_fee=fee, discount=discount, leg_cards=tuple(cards),
                   leg_cash=tuple(cash))


def leg_card(leg) -> Decimal:
    """Bacak için kartla ödenen tutar (iade tabanı). Paketten önceki kayıtlarda ve personel girişinde bacak fiyatı."""
    return leg.card_amount if leg.card_amount is not None else leg.leg_price


def payable(booking) -> Decimal:
    """Rezervasyon için kartla istenecek tutar."""
    return booking.card_amount if booking.card_amount is not None else booking.total_amount


def pays_driver_cash(booking) -> bool:
    """Yolcu şoföre nakit veriyor: Standart paket ya da personelin "sürücüye nakit" kaydı (K-84)."""
    return booking.cash_by_driver or booking.payment_plan == STANDARD
