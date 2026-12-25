"""K-102 müşteri haberleri: push onaylanmazsa WhatsApp/SMS, iptal ve yönlendirilen uçuş, yeni saat ya da uçuş
numarası, eksik uçuş numarası hatırlatması."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.localtime import LOCAL_TZ
from app.models import BookingLeg, FlightInfo, Incident, IncidentOccurrence, OutboundMessage, UetdsSubmission
from app.models.enums import LegStatus
from app.providers import flights as fl
from app.services import customer_alerts, flight_tracking, jobs, ops_watch, uetds
from tests.conftest import booking_body, otp_login, pay, random_phone, region_id
from tests.test_api_driver_admin import onboard_driver, ops  # noqa: F401 - fikstür
from tests.test_flights import _booking, _customer_updates, _fresh_budget  # noqa: F401 - fikstür
from tests.test_k92_contact import whatsapp_on  # noqa: F401 - fikstür
from tests.test_k101_operations import _clean_pool  # noqa: F401 - fikstür
from tests.test_trips import _updates
from tests.trip_clock import make_due

API = "/api/v1"


def _now():
    return datetime.now(timezone.utc)


def _leg(db, leg_id) -> BookingLeg:
    db.expire_all()
    return db.get(BookingLeg, uuid.UUID(str(leg_id)))


def _alarms(db, code, leg_id):
    db.expire_all()
    rows = db.scalars(select(IncidentOccurrence).join(Incident).where(Incident.code == code)).all()
    return [r for r in rows if str(leg_id) in str(r.context)]


# --- 15 çevrimdışı müşteri ------------------------------------------------------------------


def _app_customer(client, ops_headers):
    driver, _ = onboard_driver(client, ops_headers, online=False)
    phone = random_phone()
    customer = otp_login(client, phone)
    token = "fcm-" + uuid.uuid4().hex * 2
    assert client.post(f"{API}/me/push-token", headers=customer, json={"token": token}).status_code == 204
    code = client.post(f"{API}/me/bookings", headers=customer,
                       json=booking_body(client, hours_ahead=6)).json()["booking_code"]
    pay(client, customer, code)
    job = next(j for j in client.get(f"{API}/driver/jobs", headers=driver).json() if j["booking_code"] == code)
    assert client.post(f"{API}/driver/jobs/{job['leg_id']}/accept", headers=driver).status_code == 200
    customer_alerts.drain()
    return customer, phone, job["leg_id"]


def _messages(db, leg_id):
    customer_alerts.drain()
    db.expire_all()
    return db.scalars(select(OutboundMessage).where(OutboundMessage.booking_leg_id == uuid.UUID(leg_id))).all()


def test_unconfirmed_push_goes_to_whatsapp_then_sms(client, db, ops, whatsapp_on, sms_outbox):
    _, phone, leg_id = _app_customer(client, ops)
    now = _now()
    assert [m.status for m in _messages(db, leg_id)] == ["push_wait"]
    jobs.whatsapp_sms_fallback(db, now + timedelta(minutes=2))
    db.commit()
    assert not [m for m in whatsapp_on.outbox if m["phone"] == phone]

    jobs.whatsapp_sms_fallback(db, now + timedelta(minutes=6))
    db.commit()
    assert [m["template"] for m in whatsapp_on.outbox if m["phone"] == phone] == ["gt_driver_assigned"]
    assert not [t for p, t in sms_outbox if p == phone and "Mehmet" in t]  # SMS süresi WhatsApp'tan sonra başlar

    jobs.whatsapp_sms_fallback(db, now + timedelta(minutes=12))
    db.commit()
    assert len([t for p, t in sms_outbox if p == phone and "Mehmet" in t]) == 1


def test_confirmed_push_sends_nothing_else(client, db, ops, whatsapp_on, sms_outbox):
    customer, phone, leg_id = _app_customer(client, ops)
    update = next(u for u in client.get(f"{API}/me/updates", headers=customer).json()
                  if u["code"] == "driver_assigned")
    other = otp_login(client, random_phone())
    assert client.post(f"{API}/me/updates/ack", headers=other, json={"ids": [update["id"]]}).status_code == 204
    assert len(_messages(db, leg_id)) == 1  # başkasının onayı sayılmaz
    assert client.post(f"{API}/me/updates/ack", headers=customer, json={"ids": [update["id"]]}).status_code == 204
    jobs.whatsapp_sms_fallback(db, _now() + timedelta(minutes=30))
    db.commit()
    assert _messages(db, leg_id) == []
    assert not [m for m in whatsapp_on.outbox if m["phone"] == phone]


def test_failed_push_goes_to_whatsapp_at_once(client, db, ops, whatsapp_on, monkeypatch):
    from app.providers import push
    from app.services import push_outbox

    class Broken:
        def send(self, *a, **k):
            raise push.PushTokenInvalid("kayıtlı değil")

    monkeypatch.setattr(push_outbox, "get_push_sender", lambda: Broken())
    _, phone, leg_id = _app_customer(client, ops)
    push_outbox.drain()
    customer_alerts.drain()
    assert [m["template"] for m in whatsapp_on.outbox if m["phone"] == phone] == ["gt_driver_assigned"]


# --- 26, 27 uçuş iptali ve yönlendirme ---------------------------------------------------------


def _with_status(client, db, ops, flight_no, status, **kw):
    b = _booking(client, ops, flight_no, **kw)
    sched = b.pickup - timedelta(minutes=30)
    flight_tracking.refresh_flights(db, _now(), fl.FakeFlights(
        {flight_no.upper().replace(" ", ""): [fl.FlightStatus(status, sched, sched)]}))
    return b


def test_cancelled_flight_tells_customer_and_staff(client, db, ops):
    b = _with_status(client, db, ops, "TK2601", fl.CANCELLED)
    assert len(_customer_updates(client, b, "flight_cancelled_customer")) == 1
    assert len(_alarms(db, "flight_cancelled", b.leg_id)) == 1
    leg = client.get(f"{API}/me/bookings/{b.code}", headers=b.customer).json()["legs"][0]
    assert leg["can_reschedule"] is True
    # Uçuşu iptal olan yolcuya "şoförünüz gecikiyor" denmez.
    make_due(db, b.leg_id, -1)
    ops_watch.run(db, _now())
    assert "driver_late" not in _updates(client, b.customer)


def test_diverted_flight_tells_customer_and_alarms_staff(client, db, ops):
    b = _with_status(client, db, ops, "TK2701", fl.DIVERTED)
    assert len(_customer_updates(client, b, "flight_diverted_customer")) == 1
    [row] = _alarms(db, "flight_diverted", b.leg_id)
    assert db.get(Incident, row.incident_id).level == "critical"
    assert client.get(f"{API}/me/bookings/{b.code}", headers=b.customer).json()["legs"][0]["can_reschedule"] is False


def _reschedule(client, b, **body):
    return client.post(f"{API}/me/bookings/{b.code}/legs/{b.leg_id}/reschedule", headers=b.customer, json=body)


def test_customer_moves_pickup_after_cancelled_flight(client, db, ops):
    b = _with_status(client, db, ops, "TK2602", fl.CANCELLED)
    new = b.pickup + timedelta(hours=26)
    early = _reschedule(client, b, pickup_at=(_now() + timedelta(hours=1)).isoformat())
    assert early.status_code == 400 and early.json()["error"]["code"] == "lead_time_too_short"
    late = _reschedule(client, b, pickup_at=(b.pickup + timedelta(days=20)).isoformat())
    assert late.status_code == 400 and late.json()["error"]["code"] == "reschedule_too_late"

    r = _reschedule(client, b, pickup_at=new.isoformat(), flight_no="tk 2609")
    assert r.status_code == 200, r.text
    leg = r.json()["legs"][0]
    assert datetime.fromisoformat(leg["pickup_at"].replace("Z", "+00:00")) == new
    assert leg["flight"]["flight_no"] == "TK2609" and leg["flight"]["status"] is None
    assert leg["driver"] is not None and leg["can_reschedule"] is False
    assert "job_changed" in _updates(client, b.driver, "driver")
    # Tam iade yolu açılmaz: iptal kademesi ilk alış saatine göre kalır.
    q = client.get(f"{API}/me/bookings/{b.code}/cancellation", headers=b.customer).json()
    assert q["refund_percent"] == 0
    again = _reschedule(client, b, pickup_at=(new + timedelta(hours=5)).isoformat())
    assert again.status_code == 409 and again.json()["error"]["code"] == "reschedule_not_allowed"


def test_reschedule_needs_cancelled_flight(client, db, ops):
    b = _booking(client, ops, "TK2603")
    r = _reschedule(client, b, pickup_at=(b.pickup + timedelta(hours=5)).isoformat())
    assert r.status_code == 409 and r.json()["error"]["code"] == "reschedule_not_allowed"


def test_reschedule_into_drivers_other_job_returns_leg_to_pool(client, db, ops):
    b = _with_status(client, db, ops, "TK2604", fl.CANCELLED)
    other_customer = otp_login(client, random_phone())
    code = client.post(f"{API}/me/bookings", headers=other_customer,
                       json=booking_body(client, hours_ahead=30)).json()["booking_code"]
    pay(client, other_customer, code)
    job = next(j for j in client.get(f"{API}/driver/jobs", headers=b.driver).json() if j["booking_code"] == code)
    assert client.post(f"{API}/driver/jobs/{job['leg_id']}/accept", headers=b.driver).status_code == 200

    r = _reschedule(client, b, pickup_at=(_now() + timedelta(hours=30)).isoformat())
    assert r.status_code == 200, r.text
    assert r.json()["legs"][0]["driver"] is None
    assert _leg(db, b.leg_id).status is LegStatus.PENDING
    assert "job_reassigned" in _updates(client, b.driver, "driver")


def test_new_flight_number_alone_restarts_tracking(client, db, ops):
    b = _with_status(client, db, ops, "TK2605", fl.CANCELLED)
    r = client.put(f"{API}/me/bookings/{b.code}/legs/{b.leg_id}/flight", headers=b.customer,
                   json={"flight_no": "PC 2005"})
    assert r.status_code == 200, r.text
    fi = db.scalar(select(FlightInfo).where(FlightInfo.booking_leg_id == uuid.UUID(b.leg_id))
                   .execution_options(populate_existing=True))
    assert (fi.flight_no, fi.status, fi.checked_at, fi.check_count) == ("PC2005", None, None, 0)
    assert "flight_changed" in _updates(client, b.driver, "driver")


def test_rescheduled_trip_closes_sent_uetds_and_opens_new_one_in_time(client, db, ops, monkeypatch):
    from app.providers import uetds as provider

    fake = provider.reset_fake_uetds()
    monkeypatch.setattr(uetds, "get_uetds_provider", lambda: fake)
    b = _with_status(client, db, ops, "TK2606", fl.CANCELLED)
    leg = _leg(db, b.leg_id)
    leg.driver.national_id = "10000000146"
    db.commit()
    make_due(db, b.leg_id, 100)
    uetds.submit_due(db, _now())
    sub = db.scalar(select(UetdsSubmission).where(UetdsSubmission.booking_leg_id == leg.id))
    assert sub.status == uetds.SENT
    new = _now() + timedelta(hours=20)
    assert _reschedule(client, b, pickup_at=new.isoformat()).status_code == 200
    db.expire_all()
    uetds.submit_due(db, _now() + timedelta(seconds=5))
    db.expire_all()
    assert db.get(UetdsSubmission, sub.id).status == uetds.CANCELLED
    uetds.submit_due(db, new - timedelta(minutes=90))
    db.expire_all()
    assert db.get(UetdsSubmission, sub.id).status == uetds.SENT


# --- 29 uçuş numarası ------------------------------------------------------------------------


def _airport_booking(client, db, hours_ahead):
    customer = otp_login(client, random_phone())
    code = client.post(f"{API}/me/bookings", headers=customer,
                       json=booking_body(client, hours_ahead=hours_ahead)).json()["booking_code"]
    pay(client, customer, code)
    leg = client.get(f"{API}/me/bookings/{code}", headers=customer).json()["legs"][0]
    row = _leg(db, leg["id"])
    row.booking.created_at = _now() - timedelta(hours=5)
    db.commit()
    return customer, code, leg


def test_missing_flight_number_is_reminded_a_day_before_and_added_later(client, db, ops):
    customer, code, leg = _airport_booking(client, db, 40)
    assert leg["can_set_flight"] is True and leg["flight"] is None
    noon = _now().astimezone(LOCAL_TZ).replace(hour=12, minute=0) + timedelta(days=1)
    row = _leg(db, leg["id"])
    row.pickup_at = noon + timedelta(hours=30)
    db.commit()
    ops_watch.run(db, noon)
    assert "flight_no_missing" not in _updates(client, customer)
    ops_watch.run(db, noon + timedelta(hours=7))
    ops_watch.run(db, noon + timedelta(hours=8))
    assert _updates(client, customer).count("flight_no_missing") == 1

    url = f"{API}/me/bookings/{code}/legs/{leg['id']}/flight"
    assert client.put(url, headers=customer, json={"flight_no": "!!"}).status_code == 422
    r = client.put(url, headers=customer, json={"flight_no": "xq 801"})
    assert r.status_code == 200 and r.json()["legs"][0]["flight"]["flight_no"] == "XQ801"
    stranger = otp_login(client, random_phone())
    assert client.put(url, headers=stranger, json={"flight_no": "XQ802"}).status_code == 404


def test_flight_number_not_offered_without_airport_or_after_start(client, db, ops):
    customer, code, leg = _airport_booking(client, db, 40)
    row = _leg(db, leg["id"])
    row.status = LegStatus.STARTED
    db.commit()
    url = f"{API}/me/bookings/{code}/legs/{leg['id']}/flight"
    r = client.put(url, headers=customer, json={"flight_no": "XQ801"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "flight_not_editable"
