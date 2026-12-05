"""K-94: U-ETDS bildirimi için rezervasyon ön süresi 2 saat ve ilgili ayarlar; rezervasyonda yolcu kimlikleri
(U-ETDS yolcu listesi), şifreli saklama ve süreli silme."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, text

from app.models import Booking, BookingPassenger, SystemSetting
from app.services import booking_rules, jobs, passengers, system_settings
from tests.conftest import booking_body, future, otp_login, passenger_list, random_phone, region_id, staff_headers

API = "/api/v1"


def test_stored_setting_below_legal_floor_is_ignored(db):
    row = db.scalar(select(SystemSetting).where(SystemSetting.key == "scheduled_min_lead_hours"))
    if row is None:
        row = SystemSetting(key="scheduled_min_lead_hours", value=1)
        db.add(row)
    old = row.value
    row.value = 1
    db.commit()
    try:
        assert booking_rules.min_lead_hours(db) == 2
    finally:
        row.value = old
        db.commit()


def test_admin_rejects_lead_setting_below_two(client, db):
    admin = staff_headers(client, db, ["admin"])
    r = client.put(f"{API}/admin/settings/scheduled_min_lead_hours", headers=admin, json={"value": 1})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_setting_value"


def test_uetds_settings_defaults_and_ranges(client, db):
    assert system_settings.get(db, "uetds_submit_before_minutes") == 120
    assert system_settings.get(db, "unassigned_alarm_hours") == 3
    admin = staff_headers(client, db, ["admin"])
    for key, bad in (("uetds_submit_before_minutes", 59), ("uetds_submit_before_minutes", 1441),
                     ("unassigned_alarm_hours", 1), ("unassigned_alarm_hours", 25)):
        r = client.put(f"{API}/admin/settings/{key}", headers=admin, json={"value": bad})
        assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_setting_value", (key, bad)


# --- Yolcu kimlikleri --------------------------------------------------------


def _err(r) -> str:
    return r.json()["error"]["code"]


def _book(client, headers, **extra):
    return client.post(f"{API}/me/bookings", headers=headers, json=booking_body(client, **extra))


def _passenger_rows(db, code: str) -> int:
    b = db.scalar(select(Booking).where(Booking.booking_code == code))
    return db.scalar(select(func.count()).select_from(BookingPassenger).where(BookingPassenger.booking_id == b.id))


def test_is_valid_tc():
    assert passengers.is_valid_tc("10000000146")
    assert not passengers.is_valid_tc("12345678901")
    assert not passengers.is_valid_tc("00000000146")  # ilk hane 0 olamaz
    assert not passengers.is_valid_tc("1000000014")  # 10 hane
    assert not passengers.is_valid_tc("1000000014a")


def test_passenger_list_must_match_count(client):
    headers = otp_login(client, random_phone())
    r = _book(client, headers, passengers=passenger_list(1))  # yolcu sayısı 2
    assert r.status_code == 400 and _err(r) == "passenger_list_mismatch", r.text
    body = booking_body(client)
    del body["passengers"]
    r = client.post(f"{API}/me/bookings", headers=headers, json=body)
    assert r.status_code == 400 and _err(r) == "passenger_list_mismatch", r.text


def test_invalid_tc_rejected(client, db):
    headers = otp_login(client, random_phone())
    bad = passenger_list(2)
    bad[0].update(nationality="TR", id_number="12345678901", gender="E")
    r = _book(client, headers, passengers=bad)
    assert r.status_code == 400 and _err(r) == "invalid_tc_number", r.text

    good = passenger_list(2)
    good[0].update(nationality="TR", id_number="10000000146", gender="E")
    r = _book(client, headers, passengers=good)
    assert r.status_code == 201, r.text
    b = db.scalar(select(Booking).where(Booking.booking_code == r.json()["booking_code"]))
    rows = list(db.scalars(select(BookingPassenger).where(BookingPassenger.booking_id == b.id)
                           .order_by(BookingPassenger.position)))
    assert [p.position for p in rows] == [1, 2]
    assert rows[0].id_number == "10000000146" and rows[0].nationality == "TR" and rows[0].gender == "E"


def test_foreign_passport_accepted(client):
    headers = otp_login(client, random_phone())
    ok = passenger_list(2)
    ok[0].update(nationality="DE", id_number="C01X00T47")
    assert _book(client, headers, passengers=ok).status_code == 201

    short = passenger_list(2)
    short[1].update(id_number="AB1")
    r = _book(client, headers, passengers=short)
    assert r.status_code == 400 and _err(r) == "invalid_passport_number", r.text
    symbol = passenger_list(2)
    symbol[1].update(id_number="C01-X00T47")
    r = _book(client, headers, passengers=symbol)
    assert r.status_code == 400 and _err(r) == "invalid_passport_number", r.text


def test_passenger_fields_validated(client):
    headers = otp_login(client, random_phone())
    for change in ({"gender": "M"}, {"nationality": "de"}, {"first_name": ""}):
        bad = passenger_list(2)
        bad[0].update(change)
        assert _book(client, headers, passengers=bad).status_code == 422, change


def test_passengers_stored_encrypted(client, db):
    headers = otp_login(client, random_phone())
    r = _book(client, headers)
    assert r.status_code == 201, r.text
    b = db.scalar(select(Booking).where(Booking.booking_code == r.json()["booking_code"]))
    raw = db.execute(text("select first_name, last_name, id_number from booking_passengers where booking_id = :id"),
                     {"id": b.id}).all()
    assert len(raw) == 2
    for first, last, id_number in raw:
        assert "Anna" not in first and "Schmidt" not in last and "C01X" not in id_number


def test_passenger_purge_after_24h(client, db):
    headers = otp_login(client, random_phone())
    r = _book(client, headers, round_trip=True)
    assert r.status_code == 201, r.text
    code = r.json()["booking_code"]
    b = db.scalar(select(Booking).where(Booking.booking_code == code))
    last_pickup = max(leg.pickup_at for leg in b.legs)
    assert {p.purge_at for p in db.scalars(select(BookingPassenger).where(BookingPassenger.booking_id == b.id))} \
        == {last_pickup + timedelta(hours=24)}

    jobs.purge_passenger_identities(db, last_pickup + timedelta(hours=24) - timedelta(minutes=1))
    db.commit()
    assert _passenger_rows(db, code) == 2
    assert jobs.purge_passenger_identities(db, last_pickup + timedelta(hours=24, minutes=1)) >= 2
    db.commit()
    assert _passenger_rows(db, code) == 0
    assert jobs.purge_passenger_identities in jobs.ALL_JOBS


def test_cancel_moves_passenger_purge(client, db):
    headers = otp_login(client, random_phone())
    r = _book(client, headers)
    code = r.json()["booking_code"]
    r = client.post(f"{API}/me/bookings/{code}/cancel", headers=headers, json={"reason": "plan değişti"})
    assert r.status_code == 200, r.text
    db.expire_all()
    b = db.scalar(select(Booking).where(Booking.booking_code == code))
    purge = {p.purge_at for p in db.scalars(select(BookingPassenger).where(BookingPassenger.booking_id == b.id))}
    assert purge == {b.cancelled_at + timedelta(hours=24)}


def test_purge_at_for():
    now = datetime(2026, 12, 5, 10, tzinfo=timezone.utc)

    class _Leg:
        def __init__(self, at):
            self.pickup_at = at

    class _B:
        legs = [_Leg(now), _Leg(now + timedelta(days=5))]
        cancelled_at = None

    assert passengers.purge_at_for(_B()) == now + timedelta(days=5, hours=24)
    _B.cancelled_at = now + timedelta(hours=1)
    assert passengers.purge_at_for(_B()) == now + timedelta(hours=25)


def _admin_body(client, ops, customer_id: str, **extra) -> dict:
    trip = {
        "pickup": {"region_id": region_id(client, "ayt")},
        "dropoff": {"region_id": region_id(client, "kemer"), "address": "Otel Örnek, Kemer"},
        "pickup_at": future(72), "passenger_count": 2, "luggage_count": 1, "country_code": "DE",
    }
    quotes = client.post(f"{API}/admin/quotes", headers=ops, json=trip)
    assert quotes.status_code == 200, quotes.text
    minivan = next(q for q in quotes.json() if q["vehicle_type_code"] == "minivan")
    body = {**trip, "vehicle_type_code": "minivan", "customer_id": customer_id, "channel": "whatsapp",
            "consent_confirmed": True, "expected_total": minivan["quote"]["total"],
            "passenger_name": "Hans Müller", "locale": "de"}
    body.update(extra)
    return body


def test_admin_manual_booking_requires_passengers(client, db):
    ops = staff_headers(client, db, ["operasyon"])
    c = client.post(f"{API}/admin/customers", headers=ops, json={
        "phone": random_phone(), "full_name": "Hans Müller", "country_code": "DE", "locale": "de"}).json()
    r = client.post(f"{API}/admin/bookings", headers=ops, json=_admin_body(client, ops, c["id"]))
    assert r.status_code == 400 and _err(r) == "passenger_list_mismatch", r.text
    r = client.post(f"{API}/admin/bookings", headers=ops,
                    json=_admin_body(client, ops, c["id"], passengers=passenger_list(2)))
    assert r.status_code == 201, r.text


def _daily_body(client, **extra) -> dict:
    body = {"pickup": {"region_id": region_id(client, "kemer"), "address": "Otel Örnek, Kemer"},
            "vehicle_type_code": "minivan", "start_at": future(72), "days": 2, "package": "tam",
            "passenger_count": 3, "luggage_count": 2}
    q = client.post(f"{API}/daily-quotes", json=body)
    assert q.status_code == 200, q.text
    body.update(expected_total=q.json()["total"], passenger_name="Anna Schmidt", accept_disclosure=True,
                accept_distance_sales=True, locale="de")
    body.update(extra)
    return body


def test_daily_booking_requires_passengers(client, db):
    headers = otp_login(client, random_phone())
    r = client.post(f"{API}/me/daily-bookings", headers=headers, json=_daily_body(client))
    assert r.status_code == 400 and _err(r) == "passenger_list_mismatch", r.text
    r = client.post(f"{API}/me/daily-bookings", headers=headers,
                    json=_daily_body(client, passengers=passenger_list(3)))
    assert r.status_code == 201, r.text
    assert _passenger_rows(db, r.json()["booking_code"]) == 3

    ops = staff_headers(client, db, ["operasyon"])
    c = client.post(f"{API}/admin/customers", headers=ops, json={
        "phone": random_phone(), "full_name": "Hans Müller", "country_code": "DE", "locale": "de"}).json()
    admin_daily = {**_daily_body(client), "customer_id": c["id"], "channel": "telefon", "consent_confirmed": True}
    r = client.post(f"{API}/admin/daily-bookings", headers=ops, json=admin_daily)
    assert r.status_code == 400 and _err(r) == "passenger_list_mismatch", r.text
    r = client.post(f"{API}/admin/daily-bookings", headers=ops, json={**admin_daily, "passengers": passenger_list(3)})
    assert r.status_code == 201, r.text


def test_export_masks_id_number_and_anonymize_deletes(client, db):
    from app.models import Customer, User
    from app.security.crypto import blind_index
    from app.services import privacy

    phone = f"+49151{uuid.uuid4().int % 10**8:08d}"
    headers = otp_login(client, phone)
    r = _book(client, headers)
    assert r.status_code == 201, r.text
    code = r.json()["booking_code"]
    c = db.scalar(select(Customer).join(User, User.id == Customer.user_id).where(User.phone_hash == blind_index(phone)))
    admin = staff_headers(client, db, ["admin"])
    r = client.get(f"{API}/admin/customers/{c.id}/export", headers=admin)
    assert r.status_code == 200, r.text
    b = next(b for b in json.loads(r.content)["bookings"] if b["booking_code"] == code)
    assert [p["last_name"] for p in b["passengers"]] == ["Schmidt0", "Schmidt1"]
    assert b["passengers"][0]["nationality"] == "DE" and b["passengers"][0]["id_number"] == "*******T47"
    assert "C01X000T47" not in r.content.decode()

    client.post(f"{API}/me/bookings/{code}/cancel", headers=headers, json={"reason": "x"})
    db.expire_all()
    c = db.get(Customer, c.id)
    privacy.anonymize_customer(db, c, datetime.now(timezone.utc))
    db.commit()
    assert _passenger_rows(db, code) == 0
