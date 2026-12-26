"""K-98 dönüş kuponu, özür kuponu ve personel iptalinde kaynak (senaryo 55, 71)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal as D

import pytest
from sqlalchemy import select, update

from app.models import Booking, BookingLeg, Coupon, OutboundMessage, Payment, Refund, TripUpdate
from app.services import coupons, jobs, system_settings
from tests.conftest import booking_body, otp_login, pay, random_phone
from tests.test_api_driver_admin import ops  # noqa: F401 - fikstür

API = "/api/v1"


@pytest.fixture(autouse=True)
def packages_on(monkeypatch):
    monkeypatch.setitem(system_settings.DEFAULTS, "payment_packages_enabled", True)


def _b(db, code) -> Booking:
    db.expire_all()
    return db.scalar(select(Booking).where(Booking.booking_code == code))


def _quote(client, body, coupon=None):
    keys = ("pickup", "dropoff", "vehicle_type_code", "pickup_at", "return_pickup_at", "passenger_count",
            "luggage_count", "country_code")
    payload = {k: body[k] for k in keys if k in body}
    if coupon:
        payload["coupon_code"] = coupon
    return client.post(f"{API}/quotes", json=payload)


def _book(client, customer, plan="plus", coupon=None, paid=True, **kw):
    body = booking_body(client, **kw)
    q = _quote(client, body, coupon)
    assert q.status_code == 200, q.text
    pkg = next(p for p in q.json()["packages"] if p["code"] == plan)
    body.update(payment_plan=plan, expected_total=pkg["total"])
    if coupon:
        body["coupon_code"] = coupon
    r = client.post(f"{API}/me/bookings", headers=customer, json=body)
    if r.status_code != 201:
        return r, None
    code = r.json()["booking_code"]
    if paid:
        pay(client, customer, code)
    return r, code


def _paid_ago(db, code, hours):
    db.execute(update(Payment).where(Payment.booking_id == _b(db, code).id)
               .values(paid_at=datetime.now(timezone.utc) - timedelta(hours=hours)))
    db.commit()


def _issue(db):
    jobs.issue_return_coupons(db, datetime.now(timezone.utc))
    db.commit()


def _coupon(db, customer_code, kind="return"):
    return db.scalar(select(Coupon).where(Coupon.source_booking_id == _b(db, customer_code).id, Coupon.kind == kind))


def _source_with_coupon(client, db, customer=None):
    customer = customer or otp_login(client, random_phone())
    _, code = _book(client, customer)
    _paid_ago(db, code, 4)
    _issue(db)
    return customer, code, _coupon(db, code)


# --- Dönüş kuponu ----------------------------------------------------------------------------


def test_one_way_transfer_gets_return_coupon_three_hours_after_confirmation(client, db):
    customer = otp_login(client, random_phone())
    _, code = _book(client, customer)
    _paid_ago(db, code, 2)
    _issue(db)
    assert _coupon(db, code) is None
    _paid_ago(db, code, 4)
    _issue(db)
    _issue(db)  # tekrar çalışınca ikinci kupon oluşmaz
    b = _b(db, code)
    assert len(list(db.scalars(select(Coupon).where(Coupon.source_booking_id == b.id)))) == 1
    c = _coupon(db, code)
    assert c.percent == 5 and c.valid_until == b.legs[0].pickup_at + timedelta(days=30)
    shown = client.get(f"{API}/me/bookings/{code}", headers=customer).json()["coupons"]
    assert shown[0]["code"] == c.code and shown[0]["kind"] == "return" and shown[0]["used"] is False
    # Pazarlama izni yok: ileti gitmez.
    assert db.scalar(select(TripUpdate).join(BookingLeg, TripUpdate.booking_leg_id == BookingLeg.id)
                     .where(BookingLeg.booking_id == b.id, TripUpdate.code == "return_coupon")) is None


def test_return_coupon_message_needs_marketing_consent(client, db):
    customer = otp_login(client, random_phone())
    body = booking_body(client)
    pkg = next(p for p in _quote(client, body).json()["packages"] if p["code"] == "plus")
    r = client.post(f"{API}/me/bookings", headers=customer,
                    json={**body, "payment_plan": "plus", "expected_total": pkg["total"], "accept_marketing": True})
    code = r.json()["booking_code"]
    pay(client, customer, code)
    _paid_ago(db, code, 4)
    _issue(db)
    c = _coupon(db, code)
    msg = db.scalar(select(TripUpdate).join(BookingLeg, TripUpdate.booking_leg_id == BookingLeg.id)
                    .where(BookingLeg.booking_id == _b(db, code).id, TripUpdate.code == "return_coupon"))
    assert msg is not None and c.code in msg.body
    # İzin geri çekilince sonraki kuponda ileti gitmez.
    client.post(f"{API}/me/consents", headers=customer,
                json={"consent_type": "pazarlama", "accepted": False, "version": "1.0"})
    assert coupons.marketing_allowed(db, _b(db, code).customer_id) is False


def test_round_trip_gets_no_return_coupon(client, db):
    customer = otp_login(client, random_phone())
    _, code = _book(client, customer, round_trip=True)
    _paid_ago(db, code, 4)
    _issue(db)
    assert _coupon(db, code) is None


@pytest.mark.parametrize("plan", ["standard", "plus"])
def test_coupon_discount_comes_from_card_part_only(client, db, plan):
    customer, _, c = _source_with_coupon(client, db)
    body = booking_body(client)
    plain = next(p for p in _quote(client, body).json()["packages"] if p["code"] == plan)
    cut = next(p for p in _quote(client, body, c.code).json()["packages"] if p["code"] == plan)
    discount = (D(plain["total"]) * 5 / 100).quantize(D("0.01"))
    assert D(cut["discount"]) == discount and D(cut["total"]) == D(plain["total"]) - discount
    assert cut["cash_amount"] == plain["cash_amount"]
    _, code = _book(client, customer, plan, c.code)
    b = _b(db, code)
    assert b.discount_amount == discount and b.card_amount == D(cut["card_amount"])
    assert sum(leg.card_amount for leg in b.legs) == b.card_amount
    assert db.get(Coupon, c.id).used_booking_id == b.id
    r, _ = _book(client, customer, plan)  # kodsuz sorun yok
    assert r.status_code == 201
    r = _quote(client, body, c.code)
    assert r.status_code == 400 and r.json()["error"]["code"] == "coupon_used"


def test_coupon_belongs_to_its_customer_and_expires(client, db):
    _, _, c = _source_with_coupon(client, db)
    other = otp_login(client, random_phone())
    r, _ = _book(client, other, "plus", c.code)
    assert r.status_code == 400 and r.json()["error"]["code"] == "coupon_not_yours"
    db.get(Coupon, c.id).valid_until = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()
    r = _quote(client, booking_body(client), c.code)
    assert r.status_code == 400 and r.json()["error"]["code"] == "coupon_expired"
    r = _quote(client, booking_body(client), "YOKYOKYO")
    assert r.status_code == 400 and r.json()["error"]["code"] == "coupon_invalid"


def test_unpaid_booking_gives_the_coupon_back(client, db):
    customer, _, c = _source_with_coupon(client, db)
    _, code = _book(client, customer, "plus", c.code, paid=False)
    assert db.get(Coupon, c.id, populate_existing=True).used_booking_id is not None
    client.post(f"{API}/me/bookings/{code}/cancel", headers=customer, json={})
    db.expire_all()
    assert db.get(Coupon, c.id).used_booking_id is None
    _, code = _book(client, customer, "plus", c.code, paid=False)
    db.execute(update(Booking).where(Booking.booking_code == code)
               .values(created_at=datetime.now(timezone.utc) - timedelta(hours=3)))
    db.commit()
    jobs.cancel_unpaid_bookings(db, datetime.now(timezone.utc))
    db.commit()
    db.expire_all()
    assert db.get(Coupon, c.id).used_booking_id is None


def test_cancelling_the_source_voids_unused_coupon_and_customer_cancel_burns_used_one(client, db):
    customer, source, c = _source_with_coupon(client, db)
    client.post(f"{API}/me/bookings/{source}/cancel", headers=customer, json={})
    r = _quote(client, booking_body(client), c.code)
    assert r.status_code == 400 and r.json()["error"]["code"] == "coupon_invalid"
    customer, _, c = _source_with_coupon(client, db)
    _, code = _book(client, customer, "plus", c.code)
    client.post(f"{API}/me/bookings/{code}/cancel", headers=customer, json={})
    db.expire_all()
    assert db.get(Coupon, c.id).used_booking_id is not None


# --- 55 personel iptali --------------------------------------------------------------------------


def _messages(db, code):
    db.expire_all()
    return list(db.scalars(select(TripUpdate).join(BookingLeg, TripUpdate.booking_leg_id == BookingLeg.id)
                           .join(Booking).where(Booking.booking_code == code,
                                                TripUpdate.recipient_type == "customer")
                           .order_by(TripUpdate.created_at)))


def _refund(db, code):
    return db.scalar(select(Refund).join(Refund.payment).where(Payment.booking_id == _b(db, code).id))


def test_staff_cancel_at_customer_request_tells_refund_without_reason(client, db, ops):  # noqa: F811
    customer = otp_login(client, random_phone())
    _, code = _book(client, customer, hours_ahead=72)
    r = client.post(f"{API}/admin/bookings/{_b(db, code).id}/cancel", headers=ops,
                    json={"reason": "iç not: müşteri aradı", "source": "customer"})
    assert r.status_code == 200, r.text
    b = _b(db, code)
    msg = _messages(db, code)[-1]
    assert b.cancel_source == "customer" and msg.code == "booking_cancelled"
    assert f"{_refund(db, code).amount:.2f}" in msg.body and "iç not" not in msg.body
    assert _coupon(db, code, "apology") is None


def test_company_cancel_refunds_all_gives_apology_coupon_and_returns_used_one(client, db, ops):  # noqa: F811
    customer, _, used = _source_with_coupon(client, db)
    _, code = _book(client, customer, "plus", used.code, hours_ahead=5)
    r = client.post(f"{API}/admin/bookings/{_b(db, code).id}/cancel", headers=ops,
                    json={"reason": "araç yok", "source": "company"})
    assert r.status_code == 200, r.text
    b = _b(db, code)
    assert _refund(db, code).amount == b.card_amount  # bizim kaynaklı: politika değil tam iade
    c = _coupon(db, code, "apology")
    msg = _messages(db, code)[-1]
    assert c.percent == 5 and c.code in msg.body and msg.code == "booking_cancelled_by_us"
    assert db.get(Coupon, used.id).used_booking_id is None
    assert _book(client, customer, "standard", c.code)[0].status_code == 201


def test_customer_with_no_refund_is_told_so(client, db, ops):  # noqa: F811
    customer = otp_login(client, random_phone())
    _, code = _book(client, customer, hours_ahead=5)
    client.post(f"{API}/admin/bookings/{_b(db, code).id}/cancel", headers=ops,
                json={"reason": "müşteri aradı", "source": "customer"})
    msg = _messages(db, code)[-1]
    assert "0.00" not in msg.body and _refund(db, code) is None


def test_leg_cancel_by_company_also_apologises(client, db, ops):  # noqa: F811
    customer = otp_login(client, random_phone())
    _, code = _book(client, customer, "standard", round_trip=True)
    b = _b(db, code)
    back = b.legs[1]
    r = client.post(f"{API}/admin/bookings/{b.id}/legs/{back.id}/cancel", headers=ops,
                    json={"reason": "araç yok", "source": "company"})
    assert r.status_code == 200, r.text
    assert _refund(db, code).amount == back.card_amount
    assert _coupon(db, code, "apology") is not None
    assert db.scalar(select(OutboundMessage).where(OutboundMessage.booking_leg_id == back.id)) is not None
