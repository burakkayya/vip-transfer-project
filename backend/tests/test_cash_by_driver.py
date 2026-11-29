"""Manuel rezervasyonda sürücüye nakit ödeme (2026-11-29 kullanıcı kararı: şirket payını sürücü öder).

Yolcu tutarın tamamını sürücüye verir; hakediş kaydı oluşmaz, şirket payı "sürücüden alınacak" olarak
yazılır ve finans dekont numarasıyla kapatır.
"""

from __future__ import annotations

from decimal import Decimal as D

import pytest
from sqlalchemy import select

from app.models import Booking, DriverLedger, DriverReceivable, Invoice, Payment
from tests.conftest import staff_headers
from tests.test_admin_manual_booking import _booking_body, _new_customer
from tests.test_api_driver_admin import onboard_driver

API = "/api/v1"
_CREATED: list[str] = []


@pytest.fixture(autouse=True)
def _cleanup_open_jobs(db):
    """Test veritabanı oturum boyunca birikir; iş havuzu alış saatine göre ilk 50 işi gösterir (POOL_LIMIT).
    Bu dosyanın açık bıraktığı onaylı nakit işler sonraki testlerin işlerini havuzdan itmesin."""
    yield
    from app.models import BookingLeg
    from app.models.enums import BookingStatus, LegStatus
    db.rollback()
    for b in db.scalars(select(Booking).where(Booking.booking_code.in_(_CREATED))):
        for leg in db.scalars(select(BookingLeg).where(BookingLeg.booking_id == b.id)):
            if leg.status in (LegStatus.PENDING, LegStatus.ASSIGNED):
                leg.status = LegStatus.CANCELLED
        if b.status in (BookingStatus.CONFIRMED, BookingStatus.ASSIGNED):
            b.status = BookingStatus.CANCELLED
    db.commit()
    _CREATED.clear()


def _cash_booking(client, ops, hours_ahead: float = 72) -> dict:
    c = _new_customer(client, ops)
    r = client.post(f"{API}/admin/bookings", headers=ops, json=_booking_body(
        client, ops, c["id"], hours_ahead=hours_ahead, cash_by_driver=True, send_sms=False))
    assert r.status_code == 201, r.text
    _CREATED.append(r.json()["booking"]["booking_code"])
    return r.json()


def _finish(client, db, driver, leg_id):
    from datetime import datetime, timedelta, timezone

    from app.models import TripEvent
    from app.models.enums import TripEventType
    for event in ("yola_cikti", "vardi", "basladi"):
        r = client.post(f"{API}/driver/trips/{leg_id}/events", headers=driver, json={"event": event})
        assert r.status_code == 200, r.text
    # En kısa yolculuk süresi kuralı: başlangıç bir saat öncesine alınır.
    ev = db.scalar(select(TripEvent).where(TripEvent.booking_leg_id == leg_id,
                                           TripEvent.event_type == TripEventType.STARTED))
    ev.occurred_at = datetime.now(timezone.utc) - timedelta(hours=1)
    db.commit()
    kemer = next(x for x in client.get(f"{API}/regions").json() if x["code"] == "kemer")
    r = client.post(f"{API}/driver/trips/{leg_id}/events", headers=driver,
                    json={"event": "bitti", "lat": float(kemer["latitude"]), "lng": float(kemer["longitude"])})
    assert r.status_code == 200, r.text


def test_cash_booking_is_confirmed_without_payment_and_tells_customer(client, db):
    ops = staff_headers(client, db, ["operasyon"])
    out = _cash_booking(client, ops)
    assert out["booking"]["status"] == "onaylandi"
    assert out["manual"]["cash_by_driver"] is True
    assert "in bar" in out["manual"]["share_text"]  # müşteri dili Almanca
    b = db.get(Booking, out["booking"]["id"])
    assert db.scalar(select(Payment.id).where(Payment.booking_id == b.id)) is None
    # Fatura kuyruğu tahsilatta (yolculuk bitince) açılır.
    assert db.scalar(select(Invoice.id).where(Invoice.booking_id == b.id)) is None


def test_cash_rejected_with_payment_or_round_trip(client, db):
    ops = staff_headers(client, db, ["operasyon"])
    c = _new_customer(client, ops)
    body = _booking_body(client, ops, c["id"], cash_by_driver=True)
    r = client.post(f"{API}/admin/bookings", headers=ops, json={
        **body, "payment": {"method": "nakit", "amount": body["expected_total"], "reference": "M-1"}})
    assert r.status_code == 422
    from tests.conftest import future
    trip = {k: body[k] for k in ("pickup", "dropoff", "pickup_at", "passenger_count", "luggage_count", "country_code")}
    trip["return_pickup_at"] = future(80)
    quotes = client.post(f"{API}/admin/quotes", headers=ops, json=trip).json()
    total = next(q for q in quotes if q["vehicle_type_code"] == "minivan")["quote"]["total"]
    r = client.post(f"{API}/admin/bookings", headers=ops, json={**body, **trip, "expected_total": total})
    assert r.json()["error"]["code"] == "cash_by_driver_one_way"


def test_driver_collects_cash_and_owes_company_share(client, db):
    ops = staff_headers(client, db, ["operasyon"])
    driver, _ = onboard_driver(client, ops)
    out = _cash_booking(client, ops, hours_ahead=2.5)  # yola çıkış alıştan en çok 3 saat önce
    code, total = out["booking"]["booking_code"], D(out["booking"]["total_amount"])

    job = next(j for j in client.get(f"{API}/driver/jobs", headers=driver).json() if j["booking_code"] == code)
    assert D(job["cash_to_collect"]) == total
    r = client.post(f"{API}/driver/jobs/{job['leg_id']}/accept", headers=driver)
    assert r.status_code == 200, r.text
    assert D(r.json()["cash_to_collect"]) == total
    net = D(r.json()["driver_amount"])
    # Alışı yaklaştır (yola çıkış/başlatma süre kuralları).
    from datetime import datetime, timedelta, timezone

    from app.models import BookingLeg
    leg = db.get(BookingLeg, job["leg_id"])
    leg.pickup_at = datetime.now(timezone.utc) + timedelta(minutes=10)
    db.commit()
    _finish(client, db, driver, job["leg_id"])

    db.expire_all()
    b = db.scalar(select(Booking).where(Booking.booking_code == code))
    leg_id = b.legs[0].id
    # Hakediş (ödenecek) oluşmaz; sürücü parayı elinde tutar.
    assert db.scalar(select(DriverLedger.id).where(DriverLedger.booking_leg_id == leg_id)) is None
    rec = db.scalar(select(DriverReceivable).where(DriverReceivable.booking_leg_id == leg_id))
    assert (rec.collected_amount, rec.amount, rec.status.value) == (total, total - net, "acik")
    payment = db.scalar(select(Payment).where(Payment.booking_id == b.id))
    assert (payment.status.value, payment.manual_method.value, payment.amount) == ("odendi", "surucu_nakit", total)
    assert db.scalar(select(Invoice.id).where(Invoice.booking_id == b.id)) is not None

    earnings = client.get(f"{API}/driver/earnings", headers=driver).json()
    assert D(earnings["owed"][b.currency.value]) >= total - net
    assert any(e["leg_id"] == str(leg_id) for e in earnings["owed_entries"])

    # Finans: dekontsuz kapatılmaz; kapatınca açık listeden düşer, ikinci kapatma reddedilir.
    finance = staff_headers(client, db, ["muhasebe"])
    open_rows = client.get(f"{API}/admin/receivables", headers=finance).json()
    row = next(x for x in open_rows if x["booking_code"] == code)
    assert D(row["amount"]) == total - net
    assert client.post(f"{API}/admin/receivables/{row['id']}/close", headers=finance,
                       json={"reference": ""}).status_code == 422
    assert client.post(f"{API}/admin/receivables/{row['id']}/close", headers=ops,
                       json={"reference": "D-1"}).status_code == 403
    r = client.post(f"{API}/admin/receivables/{row['id']}/close", headers=finance,
                    json={"reference": "DEKONT-77"})
    assert r.status_code == 200, r.text
    assert code not in {x["booking_code"] for x in
                        client.get(f"{API}/admin/receivables?status=acik", headers=finance).json()}
    again = client.post(f"{API}/admin/receivables/{row['id']}/close", headers=finance,
                        json={"reference": "DEKONT-77"})
    assert again.json()["error"]["code"] == "receivable_not_open"
    owed_after = client.get(f"{API}/driver/earnings", headers=driver).json()["owed_entries"]
    assert all(e["leg_id"] != str(leg_id) for e in owed_after)


def test_cancelled_cash_booking_has_no_refund(client, db):
    ops = staff_headers(client, db, ["operasyon"])
    out = _cash_booking(client, ops)
    r = client.post(f"{API}/admin/bookings/{out['booking']['id']}/cancel", headers=ops,
                    json={"reason": "müşteri vazgeçti"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "iptal"
    from app.models import Refund
    assert db.scalar(select(Refund.id).join(Payment).where(Payment.booking_id == out["booking"]["id"])) is None


def test_cash_booking_cancellation_preview_shows_no_refund(client, db):
    from tests.conftest import otp_login, random_phone
    ops = staff_headers(client, db, ["operasyon"])
    phone = random_phone()
    c = _new_customer(client, ops, phone=phone)
    r = client.post(f"{API}/admin/bookings", headers=ops,
                    json=_booking_body(client, ops, c["id"], cash_by_driver=True, send_sms=False))
    code = r.json()["booking"]["booking_code"]
    _CREATED.append(code)
    customer = otp_login(client, phone)
    preview = client.get(f"{API}/me/bookings/{code}/cancellation", headers=customer).json()
    assert D(preview["refund_amount"]) == 0  # müşteri hiç ödemedi


def test_manual_payment_cannot_be_recorded_as_driver_cash(client, db):
    ops = staff_headers(client, db, ["operasyon"])
    c = _new_customer(client, ops)
    body = _booking_body(client, ops, c["id"], send_sms=False)
    r = client.post(f"{API}/admin/bookings", headers=ops, json={
        **body, "payment": {"method": "surucu_nakit", "amount": body["expected_total"], "reference": "X-1"}})
    assert r.json()["error"]["code"] == "invalid_payment_method"


def test_no_show_on_cash_job_creates_no_records(client, db):
    from datetime import datetime, timezone

    from app.models import AuditLog, BookingLeg
    from app.models.enums import LegStatus
    from app.services import dispatch
    ops = staff_headers(client, db, ["operasyon"])
    driver, _ = onboard_driver(client, ops)
    out = _cash_booking(client, ops, hours_ahead=2.5)
    job = next(j for j in client.get(f"{API}/driver/jobs", headers=driver).json()
               if j["booking_code"] == out["booking"]["booking_code"])
    assert client.post(f"{API}/driver/jobs/{job['leg_id']}/accept", headers=driver).status_code == 200
    leg = db.get(BookingLeg, job["leg_id"])
    leg.status = LegStatus.COMPLETED
    dispatch._on_leg_finished(db, leg, datetime.now(timezone.utc), no_show=True)
    db.commit()
    assert db.scalar(select(DriverReceivable.id).where(DriverReceivable.booking_leg_id == leg.id)) is None
    assert db.scalar(select(Payment.id).where(Payment.booking_id == leg.booking_id)) is None
    assert db.scalar(select(AuditLog.id).where(AuditLog.action == "payment.driver_cash_not_collected",
                                               AuditLog.entity_id == str(leg.id))) is not None


def test_finance_cancels_receivable_when_cash_not_collected(client, db):
    from app.models.enums import InvoiceStatus
    ops = staff_headers(client, db, ["operasyon"])
    driver, _ = onboard_driver(client, ops)
    out = _cash_booking(client, ops, hours_ahead=2.5)
    code = out["booking"]["booking_code"]
    job = next(j for j in client.get(f"{API}/driver/jobs", headers=driver).json() if j["booking_code"] == code)
    assert client.post(f"{API}/driver/jobs/{job['leg_id']}/accept", headers=driver).status_code == 200
    from datetime import datetime, timedelta, timezone

    from app.models import BookingLeg
    leg = db.get(BookingLeg, job["leg_id"])
    leg.pickup_at = datetime.now(timezone.utc) + timedelta(minutes=10)
    db.commit()
    _finish(client, db, driver, job["leg_id"])
    finance = staff_headers(client, db, ["muhasebe"])
    row = next(x for x in client.get(f"{API}/admin/receivables", headers=finance).json() if x["booking_code"] == code)
    assert client.post(f"{API}/admin/receivables/{row['id']}/cancel", headers=finance,
                       json={"reason": "x"}).status_code == 422  # gerekçe zorunlu
    r = client.post(f"{API}/admin/receivables/{row['id']}/cancel", headers=finance,
                    json={"reason": "yolcu ödemeden ayrıldı"})
    assert r.status_code == 200, r.text
    db.expire_all()
    rec = db.get(DriverReceivable, row["id"])
    assert rec.status.value == "iptal"
    b = db.scalar(select(Booking).where(Booking.booking_code == code))
    pay = db.scalar(select(Payment).where(Payment.booking_id == b.id))
    assert pay.status.value == "iade_edildi"
    inv = db.scalar(select(Invoice).where(Invoice.booking_id == b.id))
    assert inv.status is InvoiceStatus.CANCELLED
    # "Tümü" (durum süzgeci yok) kapanan ve iptal edilen kayıtları da listeler.
    assert any(x["id"] == row["id"] for x in client.get(f"{API}/admin/receivables", headers=finance).json())
    assert not any(x["id"] == row["id"] for x in
                   client.get(f"{API}/admin/receivables?status=acik", headers=finance).json())
