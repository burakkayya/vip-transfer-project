"""K-89: sürücü web paneli — hakediş dökümü ve Excel indirme."""

from __future__ import annotations

import io
import zipfile
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D

from sqlalchemy import select

from app import xlsx
from app.models import AuditLog, BookingLeg, Driver, DriverLedger, DriverPayout
from app.models.enums import DriverStatus, LedgerStatus, LegStatus, PayoutStatus
from app.services import dispatch
from tests.conftest import otp_login, random_phone, staff_headers
from tests.test_api_driver_admin import onboard_driver
from tests.test_cash_by_driver import _CREATED, _cash_booking  # noqa: F401  (temizlik fikstürü aynı listeyi kullanır)
from tests.test_cash_by_driver import _cleanup_open_jobs  # noqa: F401

API = "/api/v1"


def _finished_leg(client, db):
    """Kabul edilip tamamlanan bir iş; sürücüye hakediş satırı oluşur. (sürücü başlıkları, bacak, kayıt) döner."""
    ops = staff_headers(client, db, ["operasyon"])
    driver, _ = onboard_driver(client, ops)
    out = _cash_booking(client, ops, hours_ahead=2.5)
    job = next(j for j in client.get(f"{API}/driver/jobs", headers=driver).json()
               if j["booking_code"] == out["booking"]["booking_code"])
    assert client.post(f"{API}/driver/jobs/{job['leg_id']}/accept", headers=driver).status_code == 200
    leg = db.get(BookingLeg, job["leg_id"])
    leg.booking.cash_by_driver = False  # kartla ödenmiş iş gibi hakediş oluşsun
    leg.status = LegStatus.COMPLETED
    dispatch._on_leg_finished(db, leg, datetime.now(timezone.utc))
    db.commit()
    entry = db.scalar(select(DriverLedger).where(DriverLedger.booking_leg_id == leg.id))
    return driver, leg, entry


def test_statement_lists_entries_payouts_and_totals(client, db):
    driver, leg, entry = _finished_leg(client, db)
    entry.net_amount_try = entry.net_amount_try or D("1234.50")
    payout = DriverPayout(driver_id=entry.driver_id, total_try=entry.net_amount_try, status=PayoutStatus.PAID,
                          provider_ref="DEKONT-42", paid_at=datetime.now(timezone.utc))
    db.add(payout)
    db.flush()
    entry.payout_id, entry.status = payout.id, LedgerStatus.PAID
    db.commit()

    r = client.get(f"{API}/driver/statement", headers=driver)
    assert r.status_code == 200, r.text
    data = r.json()
    row = next(e for e in data["entries"] if e["id"] == str(entry.id))
    assert row["booking_code"] == leg.booking.booking_code and row["kind"] == "trip" and row["status"] == "odendi"
    assert row["route"] and "→" in row["route"] and row["paid_at"]
    assert data["payouts"][0]["reference"] == "DEKONT-42" and data["payouts"][0]["entry_count"] == 1
    assert D(data["totals"]["paid_try"]) == entry.net_amount_try and data["totals"]["count"] == 1
    # Dönem dışında kalan iş listelenmez.
    old = client.get(f"{API}/driver/statement", headers=driver,
                     params={"date_from": "2020-01-01", "date_to": "2020-01-31"}).json()
    assert old["entries"] == [] and old["payouts"] == []


def test_statement_rejects_bad_range(client, db):
    headers = otp_login(client, random_phone(), purpose="driver", country_code=None)
    assert client.post(f"{API}/driver/register", headers=headers, json={"full_name": "Ali Veli"}).status_code == 201
    for params in ({"date_from": "2026-02-01", "date_to": "2026-01-01"}, {"date_from": "2024-01-01", "date_to": "2025-06-01"}):
        r = client.get(f"{API}/driver/statement", headers=headers, params=params)
        assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_range"


def test_statement_xlsx_download(client, db):
    driver, leg, entry = _finished_leg(client, db)
    r = client.get(f"{API}/driver/statement.xlsx", headers=driver)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    assert "attachment" in r.headers["content-disposition"] and r.headers["cache-control"] == "no-store"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert z.testzip() is None
    workbook = z.read("xl/workbook.xml").decode()
    assert all(name in workbook for name in ("Özet", "Hakedişler", "Ödemeler", "Nakit işler"))
    sheet = z.read("xl/worksheets/sheet2.xml").decode()
    assert leg.booking.booking_code in sheet and "Yolculuk" in sheet
    driver_row = db.get(Driver, entry.driver_id)
    assert db.scalar(select(AuditLog).where(AuditLog.action == "driver.statement_export",
                                            AuditLog.entity_id == str(driver_row.id))) is not None


def test_suspended_driver_can_still_see_statement(client, db):
    driver, _, entry = _finished_leg(client, db)
    d = db.get(Driver, entry.driver_id)
    d.status = DriverStatus.SUSPENDED
    db.commit()
    assert client.get(f"{API}/driver/statement", headers=driver).status_code == 200
    assert client.get(f"{API}/driver/statement.xlsx", headers=driver).status_code == 200
    assert client.get(f"{API}/driver/earnings", headers=driver).status_code == 200
    assert client.get(f"{API}/driver/trips", headers=driver).json()["error"]["code"] == "driver_suspended"


def test_statement_requires_driver(client, db):
    customer = otp_login(client, random_phone())
    assert client.get(f"{API}/driver/statement", headers=customer).status_code == 403
    assert client.get(f"{API}/driver/statement").status_code == 401


def test_xlsx_text_is_never_a_formula():
    data = xlsx.write([xlsx.Sheet("Deneme/1", [["Başlık"], ["=HYPERLINK(\"http://x\")", D("12.50"), None, "a\x01b<&>"]])])
    z = zipfile.ZipFile(io.BytesIO(data))
    sheet = z.read("xl/worksheets/sheet1.xml").decode()
    assert "<f>" not in sheet and 't="inlineStr"' in sheet and 's="2"><v>12.50</v>' in sheet
    assert "ab&lt;&amp;&gt;" in sheet  # kontrol karakteri atılır, XML kaçışlı
    assert 'name="Deneme 1"' in z.read("xl/workbook.xml").decode()


def test_statement_never_shows_another_drivers_rows(client, db):
    _, _, mine = _finished_leg(client, db)
    other, _, theirs = _finished_leg(client, db)
    db.add(DriverPayout(driver_id=mine.driver_id, total_try=D("10"), status=PayoutStatus.PAID, provider_ref="BENIM",
                        paid_at=datetime.now(timezone.utc)))
    db.commit()
    data = client.get(f"{API}/driver/statement", headers=other).json()
    ids = {e["id"] for e in data["entries"]}
    assert str(theirs.id) in ids and str(mine.id) not in ids
    assert all(p["reference"] != "BENIM" for p in data["payouts"])


def test_statement_period_uses_istanbul_days(client, db):
    """23:30 UTC = ertesi gün 02:30 İstanbul: kayıt yerel güne göre döneme girer."""
    driver, _, entry = _finished_leg(client, db)
    entry.created_at = datetime(2026, 3, 9, 23, 30, tzinfo=timezone.utc)  # İstanbul: 10 Mart 02:30
    entry.net_amount_try = None  # kur bekleyen satır
    db.commit()
    day9 = client.get(f"{API}/driver/statement", headers=driver, params={"date_from": "2026-03-09", "date_to": "2026-03-09"}).json()
    day10 = client.get(f"{API}/driver/statement", headers=driver, params={"date_from": "2026-03-10", "date_to": "2026-03-10"}).json()
    assert day9["entries"] == [] and [e["id"] for e in day10["entries"]] == [str(entry.id)]
    assert day10["totals"]["pending_rate_count"] == 1 and day10["totals"]["net_try"] == "0.00"
