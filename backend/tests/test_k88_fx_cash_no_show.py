"""K-88: müşteri fiyatı TCMB efektif satış, hakediş TCMB alış kuru; nakit işte "yolcu gelmedi" kararını operasyon verir."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from app.errors import ServiceUnavailable
from app.models import BookingLeg, DriverLedger, ExchangeRate
from app.models.enums import Currency, LegStatus
from app.providers import fx
from app.services import dispatch, jobs
from tests.conftest import staff_headers
from tests.test_api_driver_admin import onboard_driver
from tests.test_cash_by_driver import _CREATED, _cash_booking  # noqa: F401  (temizlik fikstürü aynı listeyi kullanır)
from tests.test_cash_by_driver import _cleanup_open_jobs  # noqa: F401

API = "/api/v1"
XML = ('<Tarih_Date><Currency CurrencyCode="EUR"><ForexBuying>47.1000</ForexBuying><ForexSelling>47.3000</ForexSelling>'
       '<BanknoteBuying>47.0000</BanknoteBuying><BanknoteSelling>47.4500</BanknoteSelling></Currency></Tarih_Date>')


def test_tcmb_rates_customer_banknote_selling_driver_forex_buying():
    r = fx.parse_tcmb_rates(XML)
    assert (r.selling, r.buying) == (D("47.4500"), D("47.1000"))
    assert fx.parse_tcmb_eur_try(XML) == D("47.4500")
    # Alış kuru yayımlanmazsa satış kuru yine okunur (müşteri fiyatı güncel kalır).
    only_selling = fx.parse_tcmb_rates(
        '<Tarih_Date><Currency CurrencyCode="EUR"><ForexSelling>47</ForexSelling></Currency></Tarih_Date>')
    assert (only_selling.selling, only_selling.buying) == (D("47"), None)
    with pytest.raises(ServiceUnavailable):
        fx.parse_tcmb_rates('<Tarih_Date><Currency CurrencyCode="EUR"><ForexBuying>47</ForexBuying></Currency></Tarih_Date>')


def test_refresh_stores_both_rates(db, monkeypatch):
    monkeypatch.setattr(fx, "fetch_rates", lambda: fx.TcmbRates(selling=D("61.2345"), buying=D("60.1000")))
    now = datetime.now(timezone.utc) + timedelta(seconds=1)
    assert jobs.refresh_exchange_rate(db, now) == 1
    db.flush()
    assert jobs.refresh_exchange_rate(db, now + timedelta(seconds=1)) == 0  # değişmedi
    row = db.scalar(select(ExchangeRate).where(ExchangeRate.rate == D("61.2345")))
    assert row.buying_rate == D("60.1000") and row.payout_rate == D("60.1000")
    # Alış kuru yayımlanmadığında satış güncellenir, alış son bilinen değerde kalır.
    monkeypatch.setattr(fx, "fetch_rates", lambda: fx.TcmbRates(selling=D("62.0000"), buying=None))
    assert jobs.refresh_exchange_rate(db, now + timedelta(seconds=2)) == 1
    db.flush()
    assert db.scalar(select(ExchangeRate).where(ExchangeRate.rate == D("62.0000"))).buying_rate == D("60.1000")
    db.rollback()


def test_refresh_opens_new_row_when_last_has_no_buying_rate(db, monkeypatch):
    now = datetime.now(timezone.utc) + timedelta(seconds=3)
    db.add(ExchangeRate(rate=D("63.0000"), buying_rate=None, source="tcmb", valid_from=now))
    db.flush()
    monkeypatch.setattr(fx, "fetch_rates", lambda: fx.TcmbRates(selling=D("63.0000"), buying=D("62.5000")))
    assert jobs.refresh_exchange_rate(db, now + timedelta(seconds=1)) == 1  # migration sonrası ilk çalışma
    db.rollback()


def test_payout_rate_falls_back_to_customer_rate_for_old_rows():
    assert ExchangeRate(rate=D("50"), buying_rate=None).payout_rate == D("50")


def test_manual_rate_requires_buying_not_above_selling(client, db):
    fin = staff_headers(client, db, ["muhasebe"])
    r = client.post(f"{API}/admin/exchange-rates", headers=fin, json={"rate": "50", "buying_rate": "51",
                                                                     "valid_from": "2020-01-01T00:00:00Z"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_rate"
    r = client.post(f"{API}/admin/exchange-rates", headers=fin, json={"rate": "50", "valid_from": "2020-01-01T00:00:00Z"})
    assert r.status_code == 422


def _accepted_cash_leg(client, db, ops):
    driver, _ = onboard_driver(client, ops)
    out = _cash_booking(client, ops, hours_ahead=2.5)
    job = next(j for j in client.get(f"{API}/driver/jobs", headers=driver).json()
               if j["booking_code"] == out["booking"]["booking_code"])
    assert client.post(f"{API}/driver/jobs/{job['leg_id']}/accept", headers=driver).status_code == 200
    return db.get(BookingLeg, job["leg_id"])


def test_eur_payout_uses_buying_rate(client, db):
    ops = staff_headers(client, db, ["operasyon"])
    leg = _accepted_cash_leg(client, db, ops)
    now = datetime.now(timezone.utc) + timedelta(seconds=5)
    db.add(ExchangeRate(rate=D("50.0000"), buying_rate=D("48.0000"), source="test", valid_from=now))
    leg.booking.cash_by_driver = False  # kartla ödenmiş iş gibi hakediş oluşsun
    leg.booking.currency = Currency.EUR
    leg.status = LegStatus.COMPLETED
    dispatch._on_leg_finished(db, leg, now + timedelta(seconds=1))
    db.flush()
    entry = db.scalar(select(DriverLedger).where(DriverLedger.booking_leg_id == leg.id))
    assert entry.net_amount_try == (entry.net_amount * D("48")).quantize(D("0.01"))
    db.rollback()


def _no_show(db, leg):
    now = datetime.now(timezone.utc)
    leg.status = LegStatus.COMPLETED
    leg.no_show_at = now
    dispatch._on_leg_finished(db, leg, now, no_show=True)
    db.commit()


def test_operations_pays_driver_on_cash_no_show(client, db):
    ops = staff_headers(client, db, ["operasyon"])
    leg = _accepted_cash_leg(client, db, ops)
    _no_show(db, leg)
    pending = client.get(f"{API}/admin/cash-no-shows", headers=ops).json()
    row = next(r for r in pending if r["leg_id"] == str(leg.id))
    share = D(row["driver_share"])
    assert row["resolution"] is None and share > 0

    url = f"{API}/admin/cash-no-shows/{leg.id}"
    r = client.post(url, headers=ops, json={"decision": "pay", "amount": str(share + 1), "reason": "bekleme kanıtlı, konum doğru"})
    assert r.json()["error"]["code"] == "amount_too_high"
    r = client.post(url, headers=ops, json={"decision": "pay", "reason": "bekleme kanıtlı, konum doğru"})
    assert r.json()["error"]["code"] == "amount_required"
    half = (share / 2).quantize(D("0.01"))
    r = client.post(url, headers=ops, json={"decision": "pay", "amount": str(half), "reason": "bekleme kanıtlı, konum doğru"})
    assert r.status_code == 200 and r.json()["resolution"] == "paid"
    db.expire_all()
    entry = db.scalar(select(DriverLedger).where(DriverLedger.booking_leg_id == leg.id, DriverLedger.kind == "no_show"))
    assert (entry.net_amount, entry.commission_amount) == (half, D("0"))
    # Karar bir kez verilir; listeden düşer.
    r = client.post(url, headers=ops, json={"decision": "reject", "reason": "ikinci karar denemesi"})
    assert r.status_code == 409
    assert all(r["leg_id"] != str(leg.id) for r in client.get(f"{API}/admin/cash-no-shows", headers=ops).json())
    done = client.get(f"{API}/admin/cash-no-shows", headers=ops, params={"resolved": "true"}).json()
    assert next(r for r in done if r["leg_id"] == str(leg.id))["paid_amount"] == f"{half:.2f}"


def test_operations_rejects_cash_no_show_and_support_cannot_decide(client, db):
    ops = staff_headers(client, db, ["operasyon"])
    leg = _accepted_cash_leg(client, db, ops)
    _no_show(db, leg)
    url = f"{API}/admin/cash-no-shows/{leg.id}"
    support = staff_headers(client, db, ["destek"])
    assert client.post(url, headers=support, json={"decision": "reject", "reason": "sürücü geç kalmış"}).status_code == 403
    r = client.post(url, headers=ops, json={"decision": "reject", "reason": "sürücü alış noktasına gitmemiş"})
    assert r.status_code == 200 and r.json()["resolution"] == "rejected"
    db.expire_all()
    assert db.scalar(select(DriverLedger.id).where(DriverLedger.booking_leg_id == leg.id)) is None


def test_eur_cash_no_show_payment_uses_no_show_time_buying_rate(client, db):
    ops = staff_headers(client, db, ["operasyon"])
    leg = _accepted_cash_leg(client, db, ops)
    leg.booking.currency = Currency.EUR
    no_show_at = datetime.now(timezone.utc) + timedelta(seconds=5)
    db.add(ExchangeRate(rate=D("50.0000"), buying_rate=D("48.0000"), source="test", valid_from=no_show_at))
    leg.status = LegStatus.COMPLETED
    leg.no_show_at = no_show_at + timedelta(seconds=1)
    dispatch._on_leg_finished(db, leg, leg.no_show_at, no_show=True)
    # Karardan önce yeni kur yayımlanır; ödeme yolcu gelmedi anının kuruyla yapılmalı.
    db.add(ExchangeRate(rate=D("55.0000"), buying_rate=D("53.0000"), source="test", valid_from=no_show_at + timedelta(seconds=2)))
    db.commit()
    r = client.post(f"{API}/admin/cash-no-shows/{leg.id}", headers=ops,
                    json={"decision": "pay", "amount": "10.00", "reason": "bekleme kanıtlı, konum doğru"})
    assert r.status_code == 200, r.text
    db.expire_all()
    entry = db.scalar(select(DriverLedger).where(DriverLedger.booking_leg_id == leg.id, DriverLedger.kind == "no_show"))
    assert entry.net_amount_try == D("480.00")
    # Hakediş ödemesine girer.
    fin = staff_headers(client, db, ["muhasebe"])
    rows = client.get(f"{API}/admin/ledger", headers=fin, params={"driver_id": str(entry.driver_id)}).json()
    assert next(x for x in rows if x["id"] == str(entry.id))["kind"] == "no_show"
