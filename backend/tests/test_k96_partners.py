"""K-96: otel/villa partner paneli. Otel kendi fiyatıyla satar, kart fiyatını bize öder; misafir fiyat görmez."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from app import commission
from app.models import AuditLog, Booking, BookingLeg, Consent, Notification, Payment, TripUpdate, User
from app.models.enums import BookingSource, BookingStatus, ConsentType, UserKind
from app.services import data_export
from tests.conftest import future, otp_login, passenger_list, random_phone, region_id, staff_headers
from tests.test_api_driver_admin import ops  # noqa: F401 - fikstür

API = "/api/v1"
TEMP, OWN = "gecici parola 123", "otelin kendi parolasi"


@pytest.fixture
def admin(client, db):
    return staff_headers(client, db, ["admin"])


def _email():
    return f"otel-{uuid.uuid4().hex[:8]}@example.com"


def _partner(client, admin, **over):
    email = _email()
    body = {"name": "Deniz Otel", "kind": "otel", "markup_rate": "0.10", "contact_phone": random_phone(),
            "contact_email": email, "manager_name": "Ayşe Yönetici", "manager_email": email,
            "manager_password": TEMP, **over}
    r = client.post(f"{API}/admin/partners", headers=admin, json=body)
    assert r.status_code == 201, r.text
    return r.json(), email


def _login(client, email, password):
    return client.post(f"{API}/auth/partner/login", json={"email": email, "password": password})


def _headers(client, email, temp=TEMP, own=OWN):
    r = _login(client, email, temp)
    assert r.status_code == 200, r.text
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    r = client.post(f"{API}/partner/password", headers=h, json={"current_password": temp, "new_password": own})
    assert r.status_code == 204, r.text
    return h


@pytest.fixture
def hotel(client, admin):
    row, email = _partner(client, admin)
    return {"id": row["id"], "email": email, "h": _headers(client, email)}


def _receptionist(client, hotel, name="Mert Resepsiyon"):
    email = _email()
    r = client.post(f"{API}/partner/users", headers=hotel["h"],
                    json={"full_name": name, "email": email, "password": TEMP, "role": "reception"})
    assert r.status_code == 201, r.text
    return r.json()["id"], email, _headers(client, email)


def _trip(client, **over):
    return {"pickup": {"region_id": region_id(client, "kemer"), "address": "Deniz Otel, Kemer"},
            "dropoff": {"region_id": region_id(client, "ayt")},
            "pickup_at": future(72), "passenger_count": 2, "luggage_count": 2, **over}


def _quote(client, h, body, code="minivan"):
    r = client.post(f"{API}/partner/quotes", headers=h, json=body)
    assert r.status_code == 200, r.text
    return next(x for x in r.json() if x["vehicle_type_code"] == code)


def _book(client, h, *, phone=None, **over):
    body = _trip(client, **over)
    q = _quote(client, h, body)
    phone = phone or random_phone()
    r = client.post(f"{API}/partner/bookings", headers=h, json={
        **body, "vehicle_type_code": "minivan", "expected_total": q["cost"], "guest_name": "Anna Schmidt",
        "guest_phone": phone, "locale": "en", "passengers": passenger_list(2), "guest_informed": True})
    return r, phone, q


def _pay(client, h, code):
    r = client.post(f"{API}/partner/bookings/{code}/payments", headers=h)
    assert r.status_code == 200, r.text
    oid = r.json()["iframe_url"].rsplit("/", 1)[1]
    assert client.post(f"{API}/payments/fake/{oid}/complete", data={"status": "success"}).status_code == 200


def _b(db, code) -> Booking:
    db.expire_all()
    return db.scalar(select(Booking).where(Booking.booking_code == code))


# --- Hesap ve giriş -----------------------------------------------------------


def test_only_admin_opens_hotel_accounts(client, db, admin):
    body = {"name": "X Otel", "kind": "otel", "manager_name": "A B", "manager_email": _email(),
            "manager_password": TEMP, "contact_phone": random_phone(), "contact_email": _email()}
    assert client.post(f"{API}/admin/partners", headers=staff_headers(client, db, ["operasyon"]),
                       json=body).status_code == 403
    row, email = _partner(client, admin)
    assert row["markup_rate"] == "0.10" and row["status"] == "aktif"
    # Aynı e-posta ikinci kez kullanılamaz.
    r = client.post(f"{API}/admin/partners", headers=admin, json={**body, "manager_email": email})
    assert r.status_code == 409 and r.json()["error"]["code"] == "email_taken"


def test_first_login_requires_own_password(client, admin):
    _row, email = _partner(client, admin)
    h = {"Authorization": f"Bearer {_login(client, email, TEMP).json()['access_token']}"}
    r = client.get(f"{API}/partner/me", headers=h)
    assert r.status_code == 403 and r.json()["error"]["code"] == "password_change_required"
    h = _headers(client, email)
    me = client.get(f"{API}/partner/me", headers=h).json()
    assert me["partner_name"] == "Deniz Otel" and me["role"] == "manager" and me["full_name"] == "Ayşe Yönetici"


def test_wrong_password_locks_like_staff_and_staff_cannot_use_partner_login(client, db, admin):
    _row, email = _partner(client, admin)
    for _ in range(10):  # personel girişiyle aynı eşik
        assert _login(client, email, "yanlis parola 1").status_code == 401
    assert _login(client, email, TEMP).status_code == 401  # kilitli; yanıt aynı
    staff_email = db.scalar(select(User).where(User.kind == UserKind.STAFF)).email
    assert _login(client, staff_email, "correct horse battery").status_code == 401
    # Otel hesabı personel girişinden de giremez.
    _row, other = _partner(client, admin)
    assert client.post(f"{API}/auth/staff/login", json={"email": other, "password": TEMP}).status_code == 401


def test_partner_token_opens_nothing_else(client, hotel):
    for path in ("/me/bookings", "/driver/me", "/admin/bookings"):
        assert client.get(f"{API}{path}", headers=hotel["h"]).status_code == 403


def test_disabled_hotel_is_locked_out_at_once(client, admin, hotel):
    r = client.patch(f"{API}/admin/partners/{hotel['id']}", headers=admin, json={"status": "pasif"})
    assert r.status_code == 200, r.text
    assert client.get(f"{API}/partner/me", headers=hotel["h"]).status_code in (401, 403)
    assert _login(client, hotel["email"], OWN).status_code == 401


def test_reception_cannot_manage(client, hotel):
    uid, _email_, h = _receptionist(client, hotel)
    assert client.get(f"{API}/partner/users", headers=h).status_code == 403
    assert client.get(f"{API}/partner/statement", headers=h).status_code == 403
    assert client.patch(f"{API}/partner/users/{uid}", headers=hotel["h"], json={"active": False}).status_code == 200
    assert client.get(f"{API}/partner/me", headers=h).status_code in (401, 403)
    # Yönetici kendini kapatamaz.
    me = next(u for u in client.get(f"{API}/partner/users", headers=hotel["h"]).json() if u["role"] == "manager")
    assert client.patch(f"{API}/partner/users/{me['id']}", headers=hotel["h"], json={"active": False}).status_code == 409


def test_manager_cannot_touch_another_hotels_staff(client, admin, hotel):
    _row, email = _partner(client, admin)
    other = {"h": _headers(client, email)}
    uid, *_ = _receptionist(client, other)
    assert client.patch(f"{API}/partner/users/{uid}", headers=hotel["h"], json={"active": False}).status_code == 404


# --- Fiyat ve rezervasyon -----------------------------------------------------


def test_quote_shows_cost_sale_and_earning(client, hotel):
    body = _trip(client)
    normal = D(client.post(f"{API}/quotes", json={**body, "vehicle_type_code": "minivan"}).json()["total"])
    q = _quote(client, hotel["h"], body)
    assert D(q["cost"]) >= normal * D("1.10") and D(q["cost"]) < normal * D("1.10") + 5
    assert D(q["sale_price"]) >= D(q["cost"]) * D("1.10")
    assert D(q["sale_price"]) == D(q["sale_price"]).to_integral_value()
    assert D(q["earning"]) == D(q["sale_price"]) - D(q["cost"]) and q["currency"] == "EUR"


def test_hotel_books_pays_and_guest_never_sees_price(client, db, admin, hotel):
    r, phone, q = _book(client, hotel["h"])
    assert r.status_code == 201, r.text
    code = r.json()["booking_code"]
    b = _b(db, code)
    assert b.source is BookingSource.PARTNER and str(b.partner_id) == hotel["id"]
    assert b.partner_markup_rate == D("0.10") and b.partner_sale_amount == D(q["sale_price"])
    assert b.total_amount == D(q["cost"]) and b.payment_plan == "plus"
    guest = otp_login(client, phone)
    # Ödenmemiş kayıt misafire görünmez.
    assert client.get(f"{API}/me/bookings", headers=guest).json() == []
    assert client.get(f"{API}/me/bookings/{code}", headers=guest).status_code == 404
    _pay(client, hotel["h"], code)
    b = _b(db, code)
    assert b.status is BookingStatus.CONFIRMED
    text = client.get(f"{API}/me/bookings/{code}", headers=guest).text
    shown = client.get(f"{API}/me/bookings/{code}", headers=guest).json()
    assert shown["partner_name"] == "Deniz Otel" and shown["total_amount"] == "0.00"
    assert str(b.total_amount) not in text and str(b.partner_sale_amount) not in text and str(b.quoted_price) not in text
    # Şoför hakedişi normal fiyattan.
    leg = b.legs[0]
    assert commission.leg_split(leg).net == (leg.leg_price * D("0.75")).quantize(D("0.01"))
    # Misafir fiyatla ilgili hiçbir şey yapamaz; iptal otelden.
    for path in ("cancel", "payments"):
        r = client.post(f"{API}/me/bookings/{code}/{path}", headers=guest, json={})
        assert r.status_code == 409 and r.json()["error"]["code"] == "partner_booking", path
    assert client.get(f"{API}/me/bookings/{code}/cancellation", headers=guest).status_code == 409


def test_guest_data_export_hides_the_net_price(client, db, hotel):
    r, _phone, q = _book(client, hotel["h"])
    code = r.json()["booking_code"]
    _pay(client, hotel["h"], code)
    b = _b(db, code)
    out = str(data_export.build_customer_export(db, b.customer, datetime.now(timezone.utc)))
    assert code in out and str(b.total_amount) not in out and "Deniz Otel" in out


def test_guest_gets_the_confirmation_and_only_disclosure_is_recorded(client, db, hotel):
    r, _phone, _q = _book(client, hotel["h"])
    code = r.json()["booking_code"]
    b = _b(db, code)
    kinds = {c.consent_type for c in db.scalars(select(Consent).where(Consent.customer_id == b.customer_id))}
    assert ConsentType.DISCLOSURE in kinds and ConsentType.DISTANCE_SALES not in kinds
    _pay(client, hotel["h"], code)
    sent = [n.template_code for n in db.scalars(select(Notification).where(Notification.recipient_id == b.customer_id))]
    assert "booking_confirmed" in sent and "booking_created_admin" not in sent


def test_price_change_guest_phone_and_information_are_checked(client, hotel):
    body = _trip(client)
    base = {**body, "vehicle_type_code": "minivan", "expected_total": "1.00", "guest_name": "Anna Schmidt",
            "guest_phone": random_phone(), "passengers": passenger_list(2), "guest_informed": True}
    r = client.post(f"{API}/partner/bookings", headers=hotel["h"], json=base)
    assert r.status_code == 409 and r.json()["error"]["code"] == "price_changed"
    assert client.post(f"{API}/partner/bookings", headers=hotel["h"],
                       json={**base, "guest_phone": "12"}).status_code in (400, 422)
    r = client.post(f"{API}/partner/bookings", headers=hotel["h"], json={**base, "guest_informed": False})
    assert r.status_code == 400 and r.json()["error"]["code"] == "consent_required"


def test_existing_guest_account_is_reused_and_untouched(client, db, hotel):
    phone = random_phone()
    otp_login(client, phone)
    r, _p, _q = _book(client, hotel["h"], phone=phone)
    first = _b(db, r.json()["booking_code"]).customer
    assert first.verified_at is not None and first.user.phone == phone
    r2, _p, _q = _book(client, hotel["h"], phone=phone)
    assert _b(db, r2.json()["booking_code"]).customer_id == first.id


def test_markup_change_does_not_touch_old_bookings(client, db, admin, hotel):
    r, _p, q = _book(client, hotel["h"])
    client.patch(f"{API}/admin/partners/{hotel['id']}", headers=admin, json={"markup_rate": "0.20"})
    assert _b(db, r.json()["booking_code"]).partner_sale_amount == D(q["sale_price"])
    q2 = _quote(client, hotel["h"], _trip(client))
    assert D(q2["cost"]) == D(q["cost"]) and D(q2["sale_price"]) > D(q["sale_price"])


# --- Görünürlük, iptal, döküm -------------------------------------------------


def test_reception_sees_own_bookings_manager_sees_all(client, hotel):
    _uid, _e, h = _receptionist(client, hotel)
    mine = _book(client, h)[0].json()["booking_code"]
    bosses = _book(client, hotel["h"])[0].json()["booking_code"]
    codes = {b["booking_code"] for b in client.get(f"{API}/partner/bookings", headers=h).json()}
    assert mine in codes and bosses not in codes
    assert client.get(f"{API}/partner/bookings/{bosses}", headers=h).status_code == 404
    rows = client.get(f"{API}/partner/bookings", headers=hotel["h"]).json()
    assert {mine, bosses} <= {b["booking_code"] for b in rows}
    assert next(b for b in rows if b["booking_code"] == mine)["created_by"] == "Mert Resepsiyon"


def test_other_hotel_cannot_open_the_booking(client, admin, hotel):
    code = _book(client, hotel["h"])[0].json()["booking_code"]
    _row, email = _partner(client, admin)
    h = _headers(client, email)
    assert client.get(f"{API}/partner/bookings/{code}", headers=h).status_code == 404
    assert client.post(f"{API}/partner/bookings/{code}/cancel", headers=h, json={}).status_code == 404


def test_hotel_cancels_and_refund_goes_to_its_card(client, db, hotel):
    code = _book(client, hotel["h"])[0].json()["booking_code"]
    _pay(client, hotel["h"], code)
    preview = client.get(f"{API}/partner/bookings/{code}/cancellation", headers=hotel["h"]).json()
    assert preview["refund_percent"] == 100
    r = client.post(f"{API}/partner/bookings/{code}/cancel", headers=hotel["h"], json={"reason": "misafir vazgeçti"})
    assert r.status_code == 200 and r.json()["status"] == "iptal"
    b = _b(db, code)
    p = db.scalar(select(Payment).where(Payment.booking_id == b.id))
    assert sum(x.amount for x in p.refunds) == b.total_amount
    log = db.scalar(select(AuditLog).where(AuditLog.entity_id == str(b.id), AuditLog.action == "booking.cancel"))
    assert log.actor_id == b.partner_user.user_id
    # Misafire iptal iletisi gider, içinde tutar yoktur.
    msg = db.scalar(select(TripUpdate).where(TripUpdate.booking_leg_id == b.legs[0].id,
                                             TripUpdate.code == "booking_cancelled"))
    assert msg is not None and str(b.total_amount) not in msg.body


def test_staff_cancel_tells_guest_without_amount_or_coupon(client, db, admin, hotel):
    code = _book(client, hotel["h"])[0].json()["booking_code"]
    _pay(client, hotel["h"], code)
    b = _b(db, code)
    r = client.post(f"{API}/admin/bookings/{b.id}/cancel", headers=admin, json={"reason": "araç arızası", "source": "company"})
    assert r.status_code == 200, r.text
    msg = db.scalar(select(TripUpdate).where(TripUpdate.booking_leg_id == b.legs[0].id,
                                             TripUpdate.code == "booking_cancelled_by_us"))
    assert msg is not None and str(b.total_amount) not in msg.body
    assert _b(db, code).coupons == []


def test_monthly_statement(client, db, hotel):
    paid = _book(client, hotel["h"])
    code = paid[0].json()["booking_code"]
    _pay(client, hotel["h"], code)
    _book(client, hotel["h"])  # ödenmemiş: döküme girmez
    gone = _book(client, hotel["h"])[0].json()["booking_code"]
    _pay(client, hotel["h"], gone)
    client.post(f"{API}/partner/bookings/{gone}/cancel", headers=hotel["h"], json={})
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    s = client.get(f"{API}/partner/statement?month={month}", headers=hotel["h"]).json()
    q = paid[2]
    assert {r["booking_code"] for r in s["rows"]} == {code, gone}
    total = next(t for t in s["totals"] if t["currency"] == "EUR")
    assert D(total["paid"]) == D(q["cost"]) and D(total["sold"]) == D(q["sale_price"])
    assert D(total["earning"]) == D(q["earning"])
    assert client.get(f"{API}/partner/statement?month=2026-13", headers=hotel["h"]).status_code == 422


def test_admin_sees_the_channel(client, db, admin, ops, hotel):
    code = _book(client, hotel["h"])[0].json()["booking_code"]
    rows = client.get(f"{API}/admin/bookings?source=partner&code={code}", headers=admin).json()
    assert rows[0]["booking_code"] == code and rows[0]["partner_name"] == "Deniz Otel"
    d = client.get(f"{API}/admin/bookings/{rows[0]['id']}", headers=admin).json()
    assert d["partner"]["name"] == "Deniz Otel" and D(d["booking"]["total_amount"]) > 0
    listed = next(p for p in client.get(f"{API}/admin/partners", headers=ops).json() if p["id"] == hotel["id"])
    assert listed["users"][0]["role"] == "manager"


def test_text_staff_paste_to_the_guest_has_no_price_or_payment_link(client, db, admin, hotel):
    code = _book(client, hotel["h"])[0].json()["booking_code"]
    b = _b(db, code)

    def text():
        manual = client.get(f"{API}/admin/bookings/{b.id}", headers=admin).json()["manual"]
        return manual["share_text"], manual["pay_url"]

    # Ödenmeden misafir kaydı göremez: gönderilecek metin ve ödeme SMS'i yok.
    assert text() == ("", None)
    r = client.post(f"{API}/admin/bookings/{b.id}/resend-sms", headers=admin)
    assert r.status_code == 409 and r.json()["error"]["code"] == "partner_booking"
    _pay(client, hotel["h"], code)
    shown, pay_url = text()
    assert code in shown and pay_url is None and shown.rstrip().endswith(code)
    for amount in (b.total_amount, b.partner_sale_amount):
        assert f"{amount:.2f}" not in shown
    assert "EUR" not in shown


def test_admin_resets_a_partner_password(client, admin, hotel):
    user = next(p for p in client.get(f"{API}/admin/partners", headers=admin).json() if p["id"] == hotel["id"])["users"][0]
    r = client.post(f"{API}/admin/partners/{hotel['id']}/users/{user['id']}/password", headers=admin,
                    json={"password": "yeni gecici parola"})
    assert r.status_code == 204, r.text
    assert client.get(f"{API}/partner/me", headers=hotel["h"]).status_code == 401  # oturumları kapandı
    r = _login(client, hotel["email"], "yeni gecici parola")
    assert r.status_code == 200


def test_payer_details_sent_to_the_bank_are_the_hotels(client, db, hotel, monkeypatch):
    from app.providers import payments as providers

    seen = {}
    real = providers.FakeProvider.create_checkout
    monkeypatch.setattr(providers.FakeProvider, "create_checkout",
                        lambda self, req: seen.update(req=req) or real(self, req))
    r, phone, _q = _book(client, hotel["h"])
    client.post(f"{API}/partner/bookings/{r.json()['booking_code']}/payments", headers=hotel["h"])
    assert seen["req"].customer_name == "Deniz Otel" and seen["req"].customer_phone != phone
    assert seen["req"].email == hotel["email"] and seen["req"].purpose == "partner"


# --- İnceleme düzeltmeleri ---------------------------------------------------------------


def test_unpaid_hotel_booking_is_not_in_the_guest_export(client, db, hotel):
    r, _phone, _q = _book(client, hotel["h"])
    code = r.json()["booking_code"]
    out = str(data_export.build_customer_export(db, _b(db, code).customer, datetime.now(timezone.utc)))
    assert code not in out and "Deniz Otel" not in out


def test_billing_details_stay_out_of_the_audit_log(client, db, admin, hotel):
    from sqlalchemy import text

    from app.models import AuditLog, Partner

    number = "10000000146"
    r = client.patch(f"{API}/admin/partners/{hotel['id']}", headers=admin, json={
        "tax_number": number, "billing_title": "Ayşe Örnek", "billing_address": "Kemer Mah. 5", "markup_rate": "0.12"})
    assert r.status_code == 200 and r.json()["tax_number"] == number
    log = db.scalars(select(AuditLog).where(AuditLog.action == "partner.update").order_by(AuditLog.created_at.desc())).first()
    seen = str(log.changes)
    assert number not in seen and "Ayşe" not in seen and "Kemer Mah" not in seen and "0.12" in seen
    raw = db.scalar(text("SELECT tax_number FROM partners WHERE id = :i"), {"i": hotel["id"]})
    assert number not in raw and db.get(Partner, uuid.UUID(hotel["id"])).tax_number == number


def test_hotel_manager_cannot_probe_other_accounts(client, admin, hotel):
    _other, taken = _partner(client, admin, name="Başka Otel")
    body = {"full_name": "Deneme Kişi", "email": taken, "password": TEMP, "role": "reception"}
    r = client.post(f"{API}/partner/users", headers=hotel["h"], json=body)
    assert r.status_code == 409 and r.json()["error"]["code"] == "email_unavailable"
    # Admin gerçek nedeni görür.
    r = client.post(f"{API}/admin/partners/{hotel['id']}/users", headers=admin, json=body)
    assert r.status_code == 409 and r.json()["error"]["code"] == "email_taken"


def test_hotel_user_creation_is_limited(client, hotel):
    codes = [client.post(f"{API}/partner/users", headers=hotel["h"], json={
        "full_name": "Deneme Kişi", "email": hotel["email"], "password": TEMP, "role": "reception"}).status_code
        for _ in range(11)]
    assert codes[0] == 409 and codes[-1] == 429
