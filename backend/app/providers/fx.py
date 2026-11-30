"""EUR/TRY kur kaynağı: TCMB günlük kurları (K-33, kur elle girilmez).

TCMB `today.xml` yalnızca iş günleri yayımlanır; hafta sonu/tatilde son yayın kalır.
K-88: müşteri TL fiyatı `BanknoteSelling` (efektif satış), sürücü hakedişi `ForexBuying` (döviz alış) ile
hesaplanır. Efektif satış yayımlanmamışsa (boş) döviz satış kuruna düşülür.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

import httpx
from defusedxml import DefusedXmlException
from defusedxml.ElementTree import ParseError, fromstring

from app.errors import ServiceUnavailable

TCMB_URL = "https://www.tcmb.gov.tr/kurlar/today.xml"


@dataclass(frozen=True)
class TcmbRates:
    selling: Decimal  # müşteri fiyatı: efektif satış (yoksa döviz satış)
    buying: Decimal | None  # hakediş: döviz alış (yayımlanmadıysa None)


def _num(root, tag: str) -> Decimal | None:
    node = root.find(f"./Currency[@CurrencyCode='EUR']/{tag}")
    text = (node.text or "").strip() if node is not None else ""
    if not text:
        return None
    value = Decimal(text)
    return value if value > 0 else None


def parse_tcmb_rates(xml_text: str) -> TcmbRates:
    """Bandit B314: dış kaynaktan gelen XML defusedxml ile ayrıştırılır; DTD içi varlık (entity), dış varlık
    ve "billion laughs" genişlemesi reddedilir. Varlıksız DOCTYPE satırı (kaynak eklerse) kabul edilir; kur
    güncellemesi bu yüzden durmasın."""
    try:
        root = fromstring(xml_text)
        selling = _num(root, "BanknoteSelling") or _num(root, "ForexSelling")
        buying = _num(root, "ForexBuying")
    except (ParseError, DefusedXmlException, InvalidOperation) as exc:
        raise ServiceUnavailable("TCMB kur verisi okunamadı") from exc
    if selling is None:
        raise ServiceUnavailable("TCMB kur verisinde EUR bulunamadı")
    return TcmbRates(selling=selling, buying=buying)


def parse_tcmb_eur_try(xml_text: str) -> Decimal:
    """Müşteri fiyatında kullanılan kur (efektif satış)."""
    return parse_tcmb_rates(xml_text).selling


def fetch_rates(url: str = TCMB_URL) -> TcmbRates:
    try:
        resp = httpx.get(url, timeout=10)
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        raise ServiceUnavailable("TCMB kuruna ulaşılamadı") from exc
    return parse_tcmb_rates(resp.text)
